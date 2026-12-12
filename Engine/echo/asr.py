"""Bounded streaming ASR with acoustic block and decoder-prefix cache reuse."""

import asyncio
import contextlib
import json
import os
import threading
import time
import tempfile
from functools import partial
import numpy as np
from .models import models, compute, context_hint
from . import store
from .asr_language import forced_language, SnapshotGuard, supported, DecodeBudgetExceeded
from .context_worker_client import worker as correction_worker
from .scheduling import speech_call, SpeechPriority, SpeechResidency, SPEECH_RESIDENCY_IDLE_SECONDS
from .asr_acceleration import DecodePacing, VerifiedStreamingModel
from .process_activity import ProcessActivity

speech_memory = SpeechResidency()


async def voice_compute(function, *arguments, priority=None):
    return await compute(speech_call, function, arguments, priority)

# The decoder itself keeps a 30 s rolling window with silence-aware boundaries.
# Bound saved refinement audio separately, without restarting live ASR every 28 s.
MAX_STREAM_CHUNK_SAMPLES = 120 * 16000
MAX_REFINEMENT_SECONDS = 2.5
VOICE_ONSET_PREROLL_SAMPLES = 8000  # 500 ms, all captured inside this hold.


class StreamingVAD:
    """Silero's actual recurrent ONNX model, accepting arbitrary 20 ms packets."""

    def __init__(self, session=None):
        if session is None:
            models.load("vad")
            session = models.loaded["vad"]
        self.session = session
        self.state = np.zeros((2, 1, 128), dtype=np.float32)
        self.context = np.zeros((1, 64), dtype=np.float32)
        self.pending = np.empty(0, dtype=np.float32)
        self.speech_samples = 0
        self.silence_samples = 0
        self.seen_speech = False
        self.probability = 0.0

    def feed(self, audio):
        self.pending = np.concatenate([self.pending, audio])
        while len(self.pending) >= 512:
            block, self.pending = self.pending[:512].reshape(1, -1), self.pending[512:]
            output, self.state = self.session.run(None, dict(
                input=np.concatenate([self.context, block], axis=1), state=self.state,
                sr=np.array(16000, dtype=np.int64),
            ))
            self.context = block[:, -64:]
            self.probability = float(output[0][0])
            if self.probability >= 0.5:
                self.speech_samples += 512
                self.silence_samples = 0
                self.seen_speech = True
            else:
                self.silence_samples += 512
                self.speech_samples = 0
        return self.probability

    @property
    def endpoint(self):
        return self.seen_speech and self.silence_samples >= 9600

    @property
    def barge_in(self):
        return self.speech_samples >= 4800


def live_decoder(context):
    """The decoder for one dictation phrase, by the kind of model in use."""
    if not models.entry(models.active_asr).get('backend'):
        return Decoder(context)
    from .asr_general import WindowDecoder
    from .asr_language import selected
    models.load(models.active_asr)
    return WindowDecoder(models.loaded[models.active_asr], context_hint(context), english=selected() == 'en')


class Decoder:
    def __init__(self, context):
        from mlx_qwen3_asr.streaming import init_streaming

        models.load(models.active_asr)
        self.model = models.loaded[models.active_asr]
        self.state = init_streaming(
            model=models.paths[models.active_asr], context=context_hint(context), language=forced_language(),
            chunk_size_sec=0.32, max_context_sec=30,
            endpoint_min_chunk_sec=0.2, unfixed_token_num=8,
            unfixed_chunk_num=2, finalization_mode="latency",
        )
        self.language_guard = SnapshotGuard()
        self.pacing = DecodePacing()
        self.partial_callback = None
        self.forward_commits = 0
        self.finalizing = False
        self.full_tail_reviews = self.fast_tail_reviews = 0
        self.replay = VerifiedStreamingModel(self.model, self.state) if getattr(self.model, 'supports_verified_replay', False) else None
        if self.replay is not None:
            self.model = self.replay

    def _text(self):
        raw = self.state.text
        text = self.language_guard.accept(raw)
        if not supported(raw):
            # Reopen the current audio window on the next normal batch instead
            # of letting rejected tokens become a permanent decoder prefix.
            committed = self.state.committed_text
            self.state._window_raw_ids = []
            self.state._window_chunk_id = 0
            self.state._window_language = forced_language()
            self.state.window_text = text[len(committed):] if text.startswith(committed) else ""
            self.state.stable_text = committed
            self.state.text = text
        return text, self.state.stable_text

    def feed(self, audio, catch_up=False):
        from mlx_qwen3_asr.streaming import feed_audio

        # Keep the first words fast, then amortize repeated window decoding so
        # long uninterrupted speech does not accumulate a growing audio queue.
        # feed_audio retains any partial batch; no input samples are discarded.
        self.state.chunk_size_samples = self.pacing.chunk_samples
        state = self.state
        near_commit = (len(state.audio_accum) + len(state.buffer) + len(audio)
                       >= state.max_context_samples - state.commit_lookback_samples)
        # A shorter live refresh must not permanently freeze its earlier words.
        # Reopen eight tokens every third refresh, at window onset/commit and
        # for the captured final tail. The model retains the full 30 s window.
        full_review = (getattr(self, 'finalizing', False) or state._window_chunk_id < 6
                       or state.chunk_id % 3 == 0 or near_commit)
        state.unfixed_token_num = 8 if full_review else 4
        counter = 'full_tail_reviews' if full_review else 'fast_tail_reviews'
        setattr(self, counter, getattr(self, counter, 0) + 1)
        if catch_up:
            # Skip stale intermediate hypotheses, never audio. Encode the full
            # retained prefix plus every queued sample in one refresh.
            self.state.chunk_size_samples = max(1, len(self.state.buffer) + len(audio))
        began, previous_chunk = time.monotonic(), self.state.chunk_id
        if self.replay is not None: self.replay.on_partial = self.partial_callback
        try:
            forward = self._forward_commit_input(audio)
            if forward is None:
                self.state = feed_audio(audio, self.state, model=self.model)
            else:
                from mlx_qwen3_asr.streaming import _commit_window
                # Finalize at an already captured pause before crossing the
                # context limit. No previously decoded audio is truncated, so
                # the old suffix does not need a second large rollback pass.
                self.state.chunk_size_samples = len(self.state.buffer) + forward
                self.state = feed_audio(audio[:forward], self.state, model=self.model)
                _commit_window(self.state)
                self.state.stable_text = self.state.text
                self.state._commit_silence_events += 1
                self.forward_commits += 1
                if len(audio) > forward:
                    self.state.chunk_size_samples = len(audio) - forward
                    self.state = feed_audio(audio[forward:], self.state, model=self.model)
        finally:
            if self.replay is not None:
                self.replay.on_partial = None
                self.replay.clear_replay()
        if self.state.chunk_id > previous_chunk:
            self.pacing.observe((time.monotonic() - began) * 1000 / (self.state.chunk_id-previous_chunk))
        return self._text()

    def _forward_commit_input(self, audio):
        """Locate the upstream pause boundary ahead of decoded audio, if any."""
        from copy import copy
        state = self.state
        maximum = getattr(state,'max_context_samples',0)
        if not maximum or not getattr(state,'commit_at_silence',False): return None
        from mlx_qwen3_asr.streaming import _select_commit_boundary
        old,buffered = len(state.audio_accum),len(state.buffer)
        if old+buffered+len(audio) < maximum-state.commit_lookback_samples: return None
        probe = copy(state)
        probe.audio_accum = np.concatenate([state.audio_accum,state.buffer,audio])[:maximum]
        cut = _select_commit_boundary(probe)
        # A past boundary requires the upstream accuracy-preserving rollback.
        # Returning the end means no suitable pause was found. Leave both paths
        # unchanged; only a genuine forward pause can take this shortcut.
        if not old+buffered < cut < len(probe.audio_accum): return None
        return cut-old-buffered

    @property
    def pending_samples(self):
        return len(self.state.buffer)

    @property
    def next_feed_samples(self):
        # A 480 ms target must not be rounded up by a 320 ms transport tick.
        return max(1, self.pacing.chunk_samples - len(self.state.buffer))

    def refinement_draft(self):
        # A committed rolling window may contain only the last few seconds of
        # this segment. Never offer it as a candidate for the entire recording.
        if self.replay is None or getattr(self.state, 'committed_text', None) != '':
            return ()
        tokens = getattr(self.state, '_window_raw_ids', ())
        return tuple(tokens) if isinstance(tokens, (list, tuple)) and 2 <= len(tokens) <= 32 else ()

    def finish(self):
        from mlx_qwen3_asr.streaming import finish_streaming, streaming_metrics, _decode_and_update

        try:
            short_last_refresh = self.state.unfixed_token_num < 8
            self.state.unfixed_token_num = 8
            if short_last_refresh and not len(self.state.buffer) and len(self.state.audio_accum):
                # Even an exactly aligned stop must reopen the complete mutable
                # tail. Usually finish_chunk already does this with pending PCM.
                _decode_and_update(self.state, self.model)
                self.state.chunk_id += 1
            self.state = finish_streaming(self.state, model=self.model)
        finally:
            if self.replay is not None: self.replay.clear_replay()
        text, _ = self._text()
        return text, dict(streaming_metrics(self.state), language_rejected_updates=self.language_guard.rejected,
                          forward_window_commits=self.forward_commits,
                          full_tail_review_batches=getattr(self, 'full_tail_reviews', 0),
                          fast_tail_review_batches=getattr(self, 'fast_tail_reviews', 0),
                          **(self.replay.metrics() if self.replay else {}))


_warmed_asr = None

def prepare():
    """Warm cached local weights and Metal kernels before the first utterance."""
    global _warmed_asr
    mid = models.active_asr
    installed = next((x for x in models.catalog() if x["id"] == mid), {})
    if installed.get("state") not in ["installed", "loaded"]:
        return {"prepared": False, "reason": "model_not_installed"}
    models.load(mid)
    identity = (mid, id(models.loaded[mid]))
    if _warmed_asr != identity:
        models.load("vad")
        decoder = live_decoder({})
        decoder.feed(np.zeros(5120, dtype=np.float32))
        if hasattr(models.loaded[mid], 'backend'):
            decoder.finish()  # A window model reads only when asked; read once to warm it.
        del decoder
        from .memory_usage import trim_cache
        trim_cache()
        _warmed_asr = identity
    return {"prepared": True, "model": mid}


def join_text(prefix, suffix):
    if prefix and suffix and prefix[-1:].isascii() and suffix[:1].isascii():
        return prefix.rstrip() + " " + suffix.lstrip()
    return prefix + suffix


class AccuracyCancellation:
    """Pressure cancels optional work without discarding the live transcript."""
    def __init__(self, session_cancelled):
        self.session_cancelled = session_cancelled

    def is_set(self):
        return self.session_cancelled.is_set() or correction_worker.realtime_limited


async def session(ws, events, start, config):
    # The GUI's hold activity does not cover this separate helper process.
    # Keep the active recognition session eligible for realtime scheduling,
    # including its cancellation/error cleanup, without an idle assertion.
    with ProcessActivity():
        return await _session(ws, events, start, config)


async def _session(ws, events, start, config):
    context = start.get("context", {})
    if not isinstance(context, dict):
        raise ValueError("context 必须是对象")
    if not isinstance(start.get('bounded_refinement', True), bool):
        raise ValueError('bounded_refinement 必须是布尔值')
    remove_fillers = start.get('remove_fillers', True)
    if not isinstance(remove_fillers, bool):
        raise ValueError('remove_fillers 必须是布尔值')
    progress_enabled = start.get('diagnostics_progress', False)
    if not isinstance(progress_enabled, bool):
        raise ValueError('diagnostics_progress 必须是布尔值')
    if start.get("sample_rate", 16000) != 16000 or start.get("format", "pcm_s16le") != "pcm_s16le":
        raise ValueError("ASR 需要 16kHz 单声道 PCM16")
    # Short visual submissions lead while held. A received stop immediately
    # donates priority to the in-flight decode, not just the next queued call.
    speech_priority = SpeechPriority(live_quality=0x21 if start.get('auto_endpoint', False) else 0x19)
    inbox = asyncio.Queue(maxsize=64)
    queued_audio_bytes = 0
    cancelled = threading.Event()
    stop_received = threading.Event()

    async def receive():
        nonlocal queued_audio_bytes
        try:
            while True:
                message = await ws.receive()
                if message.get("type") == "websocket.disconnect":
                    cancelled.set()
                    await inbox.put(None)
                    return
                frame = message.get("bytes")
                if frame is not None:
                    if len(frame) % 2 or len(frame) > 32000:
                        await inbox.put(ValueError("PCM16 数据包须为偶数字节，且不超过 1 秒"))
                        return
                    queued_audio_bytes += len(frame)
                    # A batched native send is still inspected at 20 ms
                    # boundaries. Queue storage and catch-up stay bounded by
                    # audio duration, independent of transport packet size.
                    for offset in range(0,len(frame),640):
                        await inbox.put(frame[offset:offset+640])
                elif message.get("text"):
                    kind = json.loads(message["text"]).get("type")
                    if kind in ["cancel", "stop"]:
                        if kind == "cancel":
                            cancelled.set()
                        else:
                            stop_received.set()
                            speech_priority.begin_finishing()
                        await inbox.put(None)
                        return
        except Exception as e:
            await inbox.put(e)

    contextual = bool(start.get("contextual_revision", False)) and not start.get("auto_endpoint", False)
    await events.send("ready", sample_rate=16000, backend="mlx-qwen3-asr-cached", window_seconds=30,
                      contextual_revision=contextual, languages=["zh", "en"], language_policy="zh-en")
    decoder = None
    vad = None
    audio_parts = []
    sample_count = 0
    last_text = ""
    committed = ""
    pending = np.empty(0, dtype=np.float32)
    queued_work_pending = False
    pending_packets = 0
    onset_audio = np.empty(0, dtype=np.float32)
    speech_detected = False
    second_pass_ms = 0.0
    refinement_failures = 0
    cleanup_failed = False
    cleanup_deferred = False
    cleaned_updates = 0
    refinement_budget_exhausted = False
    max_decode_ms = 0.0
    max_finish_ms = 0.0
    max_decoder_init_ms = 0.0
    max_owner_wait_ms = 0.0
    first_decode_observation = {}
    max_inbox_packets = 0
    coalesced_audio_packets = 0
    correction_worker.check_memory_budget(force=True)
    latency_constrained = correction_worker.realtime_limited
    accuracy_cancelled = AccuracyCancellation(cancelled)
    refinement_skipped_for_latency = False
    metrics = []
    committed_parts = []
    total_samples = 0
    language_guard = SnapshotGuard()
    from .context_correction import ContextCorrector
    from .dictation_cleanup import clean_disfluencies, clean_snapshot
    class CleanEvents:
        async def send(self, kind, **data):
            nonlocal cleaned_updates
            if kind == 'partial' and remove_fillers:
                original = data['text']
                data['text'], data['stable_len'] = clean_snapshot(original, data.get('stable_len',0))
                if data['text'] != original: cleaned_updates += 1
            await events.send(kind, **data)
    output_events = CleanEvents()
    corrector = ContextCorrector(output_events, cancelled) if contextual else None

    async def publish(text, stable_len, review=False):
        text = language_guard.accept(text)
        if corrector:
            await corrector.update(text, total_samples, force=review)
        else:
            await output_events.send("partial", text=text, stable_len=stable_len)

    # Keep long sessions bounded in memory. These private temporary recordings
    # are deleted on finalization, errors and cancellation.
    refinement_audio = tempfile.TemporaryFile(prefix="echo-asr-refine-")
    refinement_chunks = []

    async def measured_voice(function, *arguments):
        nonlocal max_owner_wait_ms
        submitted = time.monotonic()
        def run():
            nonlocal max_owner_wait_ms
            max_owner_wait_ms = max(max_owner_wait_ms, (time.monotonic()-submitted)*1000)
            if getattr(function, '__name__', '') == 'feed' and not first_decode_observation:
                from .memory_usage import process_memory
                before = process_memory(os.getpid())
                began = time.monotonic()
                try:
                    return function(*arguments)
                finally:
                    after = process_memory(os.getpid())
                    first_decode_observation['first_decode_ms'] = (time.monotonic()-began)*1000
                    if before is not None and after is not None:
                        first_decode_observation['first_decode_pageins'] = max(0,after.get('pageins',0)-before.get('pageins',0))
                        first_decode_observation['first_decode_disk_read_mb'] = max(0,after.get('disk_read_bytes',0)-before.get('disk_read_bytes',0))/1048576
            return function(*arguments)
        return await voice_compute(run, priority=speech_priority)

    async def feed_live(audio, catch_up=False):
        """Publish actual target-model tokens while the owner keeps decoding.

        The single-slot mailbox coalesces obsolete snapshots, never audio or
        final results. All event sends, cleanup and context patches stay on the
        session's event loop, in order, and finish before finalization proceeds.
        """
        nonlocal last_text
        loop = asyncio.get_running_loop()
        updates = asyncio.Queue(maxsize=1)
        active = True
        current_decoder, prefix = decoder, committed
        def offer(text, stable_length):
            if active and not cancelled.is_set():
                if updates.full(): updates.get_nowait()
                updates.put_nowait((text, stable_length))
        def notify(text, stable_length):
            loop.call_soon_threadsafe(offer, text, stable_length)
        async def pump():
            nonlocal last_text
            while True:
                item = await updates.get()
                if item is None: return
                text, stable_length = item
                if not supported(text): continue
                whole = join_text(prefix, text)
                if whole != last_text:
                    await publish(whole, len(join_text(prefix, text[:stable_length])))
                    last_text = whole
        publisher = asyncio.create_task(pump())
        current_decoder.partial_callback = notify
        try:
            result = await measured_voice(current_decoder.feed, audio, *([True] if catch_up else []))
            # Process callbacks already scheduled by the owner before placing
            # the sentinel, so the last real token cannot be overtaken.
            await asyncio.sleep(0)
            active = False
            if publisher.done(): await publisher
            await updates.put(None)
            await publisher
            return result
        finally:
            active = False
            current_decoder.partial_callback = None
            if not publisher.done(): publisher.cancel()
            await asyncio.gather(publisher, return_exceptions=True)

    async def finish_chunk(*, last=False):
        nonlocal decoder, committed, audio_parts, sample_count, second_pass_ms, pending, last_text
        nonlocal max_finish_ms, max_decode_ms
        nonlocal queued_work_pending, pending_packets, coalesced_audio_packets
        if decoder is None:
            audio_parts, sample_count = [], 0
            return
        decoder.finalizing = True
        if len(pending):
            began = time.monotonic()
            # Stop owns the complete retained tail. Process it in one refresh:
            # an ordinary small batch can otherwise decode once here and once
            # more in finish() for the few samples left over from that batch.
            await feed_live(pending, True)
            if queued_work_pending and not start.get('auto_endpoint',False):
                coalesced_audio_packets += max(0,pending_packets-1)
            max_decode_ms = max(max_decode_ms, (time.monotonic()-began)*1000)
            pending = np.empty(0, dtype=np.float32)
        began = time.monotonic()
        text, cache_metrics = await measured_voice(decoder.finish)
        max_finish_ms = max(max_finish_ms, (time.monotonic()-began)*1000)
        metrics.append(cache_metrics)
        if start.get("two_pass", True) and audio_parts and not cancelled.is_set() and not latency_constrained and not correction_worker.realtime_limited:
            # Keep the last phrase in memory for immediate review. Earlier
            # phrases still spill to disk, keeping long holds bounded.
            block = np.concatenate(audio_parts)
            offset = None
            if not last:
                offset = refinement_audio.tell()
                await asyncio.to_thread(np.save, refinement_audio, block)
                block = None
            draft = decoder.refinement_draft() if hasattr(decoder, 'refinement_draft') else ()
            refinement_chunks.append((len(committed_parts), offset, block, draft))
        committed_parts.append(text)
        committed = join_text(committed, text)
        last_text = committed
        decoder, audio_parts, sample_count = None, [], 0
        queued_work_pending = False
        pending_packets = 0

    receiver = asyncio.create_task(receive())
    residency_acquired = False
    try:
        # compute drains submitted owner work before rethrowing cancellation.
        # Pair its lease even if cancellation arrives during acquisition.
        residency_acquired = True
        await voice_compute(speech_memory.acquire, priority=speech_priority)
        if corrector:
            await corrector.begin()
        while not cancelled.is_set():
            max_inbox_packets = max(max_inbox_packets, inbox.qsize())
            packet = await inbox.get()
            if isinstance(packet, Exception):
                raise packet
            if packet is None:
                break
            queued_audio_bytes -= len(packet)
            queued_work_pending |= queued_audio_bytes >= 5120
            audio = np.frombuffer(packet, dtype="<i2").astype(np.float32) / 32768
            total_samples += len(audio)
            rms = float(np.sqrt(np.mean(audio * audio))) if len(audio) else 0
            if vad is None and rms > 0.0002:
                vad = await asyncio.to_thread(StreamingVAD)
            if vad:
                vad.feed(audio)
                speech_detected |= vad.seen_speech
            if decoder is None:
                if vad is None or not vad.seen_speech:
                    # Loud fan/keyboard/background noise is not speech. Keep
                    # only a small onset buffer so VAD latency cannot eat the
                    # beginning of a quiet word or capture anything before Fn.
                    onset_audio = np.concatenate([onset_audio, audio])[-VOICE_ONSET_PREROLL_SAMPLES:]
                    continue
                began = time.monotonic()
                decoder = await measured_voice(live_decoder, context)
                max_decoder_init_ms = max(max_decoder_init_ms, (time.monotonic()-began)*1000)
                if len(onset_audio):
                    audio = np.concatenate([onset_audio, audio])
                    onset_audio = np.empty(0, dtype=np.float32)
            audio_parts.append(audio)
            sample_count += len(audio)
            pending = np.concatenate([pending, audio])
            pending_packets += 1
            required = getattr(decoder, 'next_feed_samples', 5120)
            # Inspect every packet with VAD before combining model work. A
            # byte-level merge can swallow an entire pause and its endpoint.
            # Drain already waiting audio once, rather than decode stale
            # intermediate batches or wait idle for a larger planned batch.
            draining = queued_work_pending and not start.get('auto_endpoint',False)
            ready = (len(pending) >= required if not draining else
                len(pending) >= 5120 and (queued_audio_bytes == 0 or len(pending) > 20160 or (vad and vad.endpoint)))
            # Once stop has arrived, input is closed. Let VAD see every
            # queued packet, but decode the pending tail just once. A pause
            # or a segment boundary still calls finish_chunk below.
            if stop_received.is_set() and queued_audio_bytes and not start.get("auto_endpoint", False):
                ready = False
            endpoint = vad is not None and vad.endpoint and sample_count >= 8000
            at_boundary = endpoint or sample_count >= MAX_STREAM_CHUNK_SAMPLES
            if ready:
                decode_began = time.monotonic()
                # The receiver can see release while the owner is decoding.
                # Drain its remaining PCM with the complete mutable-tail review
                # now, rather than doing a short review and then repeating it
                # in finish(). No samples or accuracy checks are skipped.
                # The last packet of a segment has the same full review
                # requirement as a stop, even during a longer recording.
                finishing = at_boundary or (stop_received.is_set() and not start.get('auto_endpoint', False))
                if finishing:
                    decoder.finalizing = True
                if finishing or draining or (not start.get('auto_endpoint', False) and len(pending) >= required * 2):
                    text, stable = await feed_live(pending, True)
                else:
                    text, stable = await feed_live(pending)
                elapsed_ms = (time.monotonic() - decode_began) * 1000
                max_decode_ms = max(max_decode_ms, elapsed_ms)
                latency_constrained |= correction_worker.note_decode(elapsed_ms, len(pending) / 16, (queued_audio_bytes + 639) // 640)
                pending = np.empty(0, dtype=np.float32)
                if draining: coalesced_audio_packets += max(0,pending_packets-1)
                queued_work_pending = False
                pending_packets = 0
                if progress_enabled:
                    await events.send('progress', audio_processed_ms=(total_samples-getattr(decoder,'pending_samples',0))/16,
                                      audio_received_ms=total_samples/16, decode_ms=elapsed_ms,
                                      queued_audio_ms=queued_audio_bytes/32)
                whole = join_text(committed, text)
                if whole != last_text:
                    await publish(whole, len(join_text(committed, stable)))
                    last_text = whole
            if at_boundary:
                await finish_chunk()
                await publish(committed, len(committed), review=True)
                if endpoint and start.get("auto_endpoint", False):
                    break
                if vad:
                    vad.seen_speech = False
        if cancelled.is_set():
            return
        then = time.monotonic()
        if corrector:
            await corrector.stop()
        await finish_chunk(last=True)
        latency_constrained |= correction_worker.realtime_limited
        raw_text = language_guard.accept(committed)
        # Always publish the completed streaming hypothesis before slower
        # accuracy passes. Pausing mid-utterance must not stall the next words.
        if committed != last_text or refinement_chunks:
            await publish(committed, len(committed))
            last_text = committed
        refinement_deadline = time.monotonic() + MAX_REFINEMENT_SECONDS if start.get('bounded_refinement',True) else None
        for index, offset, audio, draft in refinement_chunks:
            if latency_constrained or correction_worker.realtime_limited:
                refinement_skipped_for_latency = True
                break
            if cancelled.is_set():
                return
            began = time.monotonic()
            if offset is not None:
                refinement_audio.seek(offset)
                audio = await asyncio.to_thread(np.load, refinement_audio, allow_pickle=False)
            if accuracy_cancelled.is_set():
                latency_constrained |= correction_worker.realtime_limited
                refinement_skipped_for_latency = True
                break
            try:
                transcribe = partial(models.transcribe, draft_ids=draft) if draft else models.transcribe
                refined = await measured_voice(transcribe, audio, context, refinement_deadline, accuracy_cancelled)
            except DecodeBudgetExceeded:
                if correction_worker.realtime_limited:
                    latency_constrained = refinement_skipped_for_latency = True
                else:
                    refinement_budget_exhausted = True
                break
            except Exception:
                # An optional accuracy pass must not discard a completed live
                # transcript or prevent the native session from finishing.
                refinement_failures += 1
                continue
            finally:
                second_pass_ms += (time.monotonic() - began) * 1000
            if accuracy_cancelled.is_set():
                latency_constrained |= correction_worker.realtime_limited
                refinement_skipped_for_latency = True
                break
            if not supported(refined):
                language_guard.accept(refined)
                refinement_failures += 1
                continue
            committed_parts[index] = refined or committed_parts[index]
            updated = ""
            for part in committed_parts:
                updated = join_text(updated, part)
            committed = updated
            if committed != last_text:
                await publish(committed, len(committed))
                last_text = committed
        if corrector:
            committed = corrector.apply(committed)
        committed = language_guard.accept(committed)
        latency_constrained |= correction_worker.realtime_limited
        if cancelled.is_set():
            return
        cleanup_deferred = bool(config.get('cleanup_enabled') and committed and
            (latency_constrained or models.active_llm not in models.loaded))
        if config.get("cleanup_enabled") and committed and not cleanup_deferred:
            from .llm import tidy
            try:
                cleaned = await tidy(committed, accuracy_cancelled)
                if not accuracy_cancelled.is_set():
                    committed = language_guard.accept(cleaned)
                else:
                    cleanup_deferred = True
            except Exception:
                if accuracy_cancelled.is_set():
                    cleanup_deferred = True
                else:
                    cleanup_failed = True
        latency_constrained |= correction_worker.realtime_limited
        if cancelled.is_set():
            return
        tail_ms = (time.monotonic() - then) * 1000
        before_cleanup = len(committed)
        if remove_fillers: committed = clean_disfluencies(committed)
        await events.send("final", text=committed, raw_text=raw_text, cache_metrics=metrics,
                          latency_ms=dict(tail=tail_ms, second_pass=second_pass_ms),
                          refinement_failures=refinement_failures, cleanup_failed=cleanup_failed,
                          cleanup_deferred=cleanup_deferred,
                          refinement_budget_exhausted=refinement_budget_exhausted,
                          realtime_priority_active=latency_constrained,
                          refinement_skipped_for_latency=refinement_skipped_for_latency or (latency_constrained and start.get('two_pass',True)),
                          speech_detected=bool(speech_detected),
                          filler_cleanup_enabled=remove_fillers,
                          filler_cleanup_updates=cleaned_updates,
                          filler_removed_characters=before_cleanup-len(committed),
                          performance=dict(max_decode_ms=max_decode_ms,max_inbox_packets=max_inbox_packets,coalesced_audio_packets=coalesced_audio_packets,
                              max_finish_ms=max_finish_ms,max_decoder_init_ms=max_decoder_init_ms,max_owner_wait_ms=max_owner_wait_ms,
                              speech_residency_mb=speech_memory.limit/1048576,
                              idle_asr_retained=bool(speech_memory.idle_asr), **first_decode_observation),
                          language_policy=dict(allowed=["zh","en"],rejected_updates=language_guard.rejected+sum(m.get("language_rejected_updates",0) for m in metrics)),
                          context_corrections=corrector.accepted if corrector else 0,
                          context_review=corrector.metrics() if corrector else None)
        if config["history_enabled"] and committed:
            with store.connect() as db:
                db.execute("INSERT INTO history(id,text,app,created_at,latency,raw_text) VALUES(?,?,?,?,?,?)", (
                    store.uid("dictation"), committed, context.get("app", ""), store.now(), tail_ms, raw_text,
                ))
    finally:
        cancelled.set()
        if corrector:
            await corrector.stop()
        receiver.cancel()
        await asyncio.gather(receiver, return_exceptions=True)
        refinement_audio.close()
        decoder = None
        audio_parts.clear()
        pending = np.empty(0, dtype=np.float32)
        if residency_acquired:
            loop = asyncio.get_running_loop()
            def release_residency():
                generation = speech_memory.release()
                if generation is not None:
                    def arm_restore():
                        loop.call_later(SPEECH_RESIDENCY_IDLE_SECONDS, lambda: asyncio.create_task(
                            compute(speech_memory.restore_if_idle, generation)))
                    loop.call_soon_threadsafe(arm_restore)
            await compute(release_residency)
        # Decoder/audio references are released above and Metal's reusable
        # cache is already bounded. A full gc/cache sweep after every hold can
        # block the next utterance on the single Metal owner thread.
