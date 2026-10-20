"""Bounded streaming ASR with acoustic block and decoder-prefix cache reuse."""

import asyncio
import contextlib
import json
import threading
import time
import tempfile
import numpy as np
from .models import models, compute, context_hint
from . import store
from .asr_language import FORCED_LANGUAGE, SnapshotGuard, supported, DecodeBudgetExceeded
from .context_worker_client import worker as correction_worker
from .scheduling import speech_call, SpeechResidency, SPEECH_RESIDENCY_IDLE_SECONDS

speech_memory = SpeechResidency()


async def voice_compute(function, *arguments):
    return await compute(speech_call, function, arguments)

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


class Decoder:
    def __init__(self, context):
        from mlx_qwen3_asr.streaming import init_streaming

        models.load(models.active_asr)
        self.model = models.loaded[models.active_asr]
        self.state = init_streaming(
            model=models.paths[models.active_asr], context=context_hint(context), language=FORCED_LANGUAGE,
            chunk_size_sec=0.32, max_context_sec=30,
            endpoint_min_chunk_sec=0.2, unfixed_token_num=2,
            unfixed_chunk_num=2, finalization_mode="latency",
        )
        self.language_guard = SnapshotGuard()

    def _text(self):
        raw = self.state.text
        text = self.language_guard.accept(raw)
        if not supported(raw):
            # Reopen the current audio window on the next normal batch instead
            # of letting rejected tokens become a permanent decoder prefix.
            committed = self.state.committed_text
            self.state._window_raw_ids = []
            self.state._window_chunk_id = 0
            self.state._window_language = FORCED_LANGUAGE
            self.state.window_text = text[len(committed):] if text.startswith(committed) else ""
            self.state.stable_text = committed
            self.state.text = text
        return text, self.state.stable_text

    def feed(self, audio, catch_up=False):
        from mlx_qwen3_asr.streaming import feed_audio

        # Keep the first words fast, then amortize repeated window decoding so
        # long uninterrupted speech does not accumulate a growing audio queue.
        # feed_audio retains any partial batch; no input samples are discarded.
        if self.state.chunk_id >= 8 or (self.state.chunk_id >= 1 and correction_worker.realtime_limited):
            self.state.chunk_size_samples = 10240
        else:
            self.state.chunk_size_samples = 5120
        if catch_up:
            # Skip stale intermediate hypotheses, never audio. Encode the full
            # retained prefix plus every queued sample in one refresh.
            self.state.chunk_size_samples = max(self.state.chunk_size_samples, len(self.state.buffer) + len(audio))
        self.state = feed_audio(audio, self.state, model=self.model)
        return self._text()

    def finish(self):
        from mlx_qwen3_asr.streaming import finish_streaming, streaming_metrics

        self.state = finish_streaming(self.state, model=self.model)
        text, _ = self._text()
        return text, dict(streaming_metrics(self.state), language_rejected_updates=self.language_guard.rejected)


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
        decoder = Decoder({})
        decoder.feed(np.zeros(5120, dtype=np.float32))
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
    context = start.get("context", {})
    if not isinstance(context, dict):
        raise ValueError("context 必须是对象")
    if not isinstance(start.get('bounded_refinement', True), bool):
        raise ValueError('bounded_refinement 必须是布尔值')
    remove_fillers = start.get('remove_fillers', True)
    if not isinstance(remove_fillers, bool):
        raise ValueError('remove_fillers 必须是布尔值')
    if start.get("sample_rate", 16000) != 16000 or start.get("format", "pcm_s16le") != "pcm_s16le":
        raise ValueError("ASR 需要 16kHz 单声道 PCM16")
    inbox = asyncio.Queue(maxsize=64)
    queued_audio_bytes = 0
    cancelled = threading.Event()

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
                    await inbox.put(frame)
                elif message.get("text"):
                    kind = json.loads(message["text"]).get("type")
                    if kind in ["cancel", "stop"]:
                        if kind == "cancel":
                            cancelled.set()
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
    refinement_audio = tempfile.TemporaryFile(prefix="voicedock-asr-refine-")
    refinement_chunks = []

    async def measured_voice(function, *arguments):
        nonlocal max_owner_wait_ms
        submitted = time.monotonic()
        def run():
            nonlocal max_owner_wait_ms
            max_owner_wait_ms = max(max_owner_wait_ms, (time.monotonic()-submitted)*1000)
            return function(*arguments)
        return await voice_compute(run)

    async def finish_chunk():
        nonlocal decoder, committed, audio_parts, sample_count, second_pass_ms, pending, last_text
        nonlocal max_finish_ms, max_decode_ms
        if decoder is None:
            audio_parts, sample_count = [], 0
            return
        if len(pending):
            began = time.monotonic()
            await measured_voice(decoder.feed, pending)
            max_decode_ms = max(max_decode_ms, (time.monotonic()-began)*1000)
            pending = np.empty(0, dtype=np.float32)
        began = time.monotonic()
        text, cache_metrics = await measured_voice(decoder.finish)
        max_finish_ms = max(max_finish_ms, (time.monotonic()-began)*1000)
        metrics.append(cache_metrics)
        if start.get("two_pass", True) and audio_parts and not cancelled.is_set() and not latency_constrained and not correction_worker.realtime_limited:
            offset = refinement_audio.tell()
            await asyncio.to_thread(np.save, refinement_audio, np.concatenate(audio_parts))
            refinement_chunks.append((len(committed_parts), offset))
        committed_parts.append(text)
        committed = join_text(committed, text)
        last_text = committed
        decoder, audio_parts, sample_count = None, [], 0

    receiver = asyncio.create_task(receive())
    residency_acquired = False
    input_stopped = False
    deferred_packet = None
    try:
        # compute drains submitted owner work before rethrowing cancellation.
        # Pair its lease even if cancellation arrives during acquisition.
        residency_acquired = True
        await voice_compute(speech_memory.acquire)
        if corrector:
            await corrector.begin()
        while not cancelled.is_set():
            if input_stopped:
                break
            max_inbox_packets = max(max_inbox_packets, inbox.qsize())
            if deferred_packet is not None:
                packet, deferred_packet = deferred_packet, None
            else:
                packet = await inbox.get()
            if isinstance(packet, Exception):
                raise packet
            if packet is None:
                break
            queued_audio_bytes -= len(packet)
            catch_up = False
            # Packets may contain several adjacent native capture frames. Use
            # retained audio duration, not transport packet count, for catch-up.
            if not start.get('auto_endpoint',False) and queued_audio_bytes >= 10240 and (latency_constrained or correction_worker.realtime_limited):
                packets, queued_bytes = [packet], len(packet)
                while not inbox.empty() and queued_bytes < 40960:
                    queued = inbox.get_nowait()
                    if isinstance(queued,Exception):
                        raise queued
                    if queued is None:
                        input_stopped = True
                        break
                    if queued_bytes + len(queued) > 40960:
                        deferred_packet = queued
                        break
                    queued_audio_bytes -= len(queued)
                    packets.append(queued)
                    queued_bytes += len(queued)
                if len(packets) > 1:
                    coalesced_audio_packets += len(packets)-1
                    packet = b''.join(packets)
                    catch_up = True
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
                decoder = await measured_voice(Decoder, context)
                max_decoder_init_ms = max(max_decoder_init_ms, (time.monotonic()-began)*1000)
                if len(onset_audio):
                    audio = np.concatenate([onset_audio, audio])
                    onset_audio = np.empty(0, dtype=np.float32)
            audio_parts.append(audio)
            sample_count += len(audio)
            pending = np.concatenate([pending, audio])
            if len(pending) >= 5120:
                decode_began = time.monotonic()
                if catch_up:
                    text, stable = await measured_voice(decoder.feed, pending, True)
                else:
                    text, stable = await measured_voice(decoder.feed, pending)
                elapsed_ms = (time.monotonic() - decode_began) * 1000
                max_decode_ms = max(max_decode_ms, elapsed_ms)
                latency_constrained |= correction_worker.note_decode(elapsed_ms, len(pending) / 16, (queued_audio_bytes + 639) // 640)
                pending = np.empty(0, dtype=np.float32)
                whole = join_text(committed, text)
                if whole != last_text:
                    await publish(whole, len(join_text(committed, stable)))
                    last_text = whole
            endpoint = vad is not None and vad.endpoint and sample_count >= 8000
            if endpoint or sample_count >= MAX_STREAM_CHUNK_SAMPLES:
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
        await finish_chunk()
        latency_constrained |= correction_worker.realtime_limited
        raw_text = language_guard.accept(committed)
        # Always publish the completed streaming hypothesis before slower
        # accuracy passes. Pausing mid-utterance must not stall the next words.
        if committed != last_text or refinement_chunks:
            await publish(committed, len(committed))
            last_text = committed
        refinement_deadline = time.monotonic() + MAX_REFINEMENT_SECONDS if start.get('bounded_refinement',True) else None
        for index, offset in refinement_chunks:
            if latency_constrained or correction_worker.realtime_limited:
                refinement_skipped_for_latency = True
                break
            if cancelled.is_set():
                return
            began = time.monotonic()
            refinement_audio.seek(offset)
            audio = await asyncio.to_thread(np.load, refinement_audio, allow_pickle=False)
            if accuracy_cancelled.is_set():
                latency_constrained |= correction_worker.realtime_limited
                refinement_skipped_for_latency = True
                break
            try:
                refined = await compute(models.transcribe, audio, context, refinement_deadline, accuracy_cancelled)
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
                              speech_residency_mb=speech_memory.limit/1048576),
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
