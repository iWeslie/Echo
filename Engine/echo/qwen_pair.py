"""Two independent, full-precision Qwen sentences on the serial model owner.

Never merge target sentences or decoder histories. The current sentence is
published immediately; only future PCM is retained in a bounded ordered sink.
This candidate is opt-in until speaker/listening and native playback gates pass.
"""
import hashlib
import re
import time
import weakref
import numpy as np
from .paired_pcm import OrderedPairPCM
from .qwen_stream import FrameCache
from .qwen_sampling import first_codebook
from .speech_packets import PacketSchedule
from .speech_onset import SpeechOnset


class PairUnavailable(ValueError):
    """An optional precondition failed before any target audio was published."""


class QwenPair:
    def __init__(self, runtime):
        self.runtime = weakref.ref(runtime)
        self.compiled = None
        self.warmed = set()
        self.base_key = None

    def clear(self):
        self.compiled = None
        self.warmed.clear()
        self.base_key = None

    def _plans(self, texts, reference, transcript, cancelled):
        runtime = self.runtime()
        plans = []
        if len(texts) != 2 or any(not text for text in texts):
            raise PairUnavailable('Exactly two complete sentences are required')
        for text in texts:
            if cancelled.is_set():
                return None
            language = 'Chinese' if re.search(r'[\u3400-\u9fff]', text) else 'auto'
            if not runtime.prepare_prompt(text, reference, transcript, language):
                raise PairUnavailable('Sentence is too large for bounded pair planning')
            plans.append(runtime.prompt_cache[runtime._prompt_key(text, language)])
        if self.base_key != runtime.base_key:
            self.warmed.clear()
            self.base_key = runtime.base_key
        return plans

    def _residual(self):
        if self.compiled is not None:
            return self.compiled
        runtime = self.runtime()
        mx, talker = runtime.mx, runtime.owner().talker
        groups = runtime.owner().config.talker_config.num_code_groups
        def residual(hidden, first, keys):
            cache = [FrameCache(mx) for _ in talker.code_predictor.model.layers]
            codes = [first]
            for group in range(groups-1):
                embed = talker.get_input_embeddings()(first) if group == 0 else talker.code_predictor.codec_embedding[group-1](codes[-1])
                inputs = mx.concatenate([hidden, embed], axis=1) if group == 0 else embed
                values, _, _ = talker.code_predictor(inputs, cache=cache, generation_step=group)
                values = values[:, -1, :]/.9
                mask = mx.argpartition(-values, kth=49, axis=-1)[..., 50:]
                values = mx.put_along_axis(values, mask, mx.array(-float('inf'), values.dtype), axis=-1)
                pairs = [mx.random.split(key) for key in keys]
                keys = tuple(pair[0] for pair in pairs)
                codes.append(mx.concatenate([mx.random.categorical(values[b:b+1], key=pairs[b][1])[:, None] for b in range(2)]))
            embedding = talker.get_input_embeddings()(first)
            for group, code in enumerate(codes[1:]):
                embedding = embedding+talker.code_predictor.codec_embedding[group](code)
            return mx.concatenate(codes, axis=1), embedding, keys
        self.compiled = mx.compile(residual)
        return self.compiled

    def _cache(self, plans):
        runtime = self.runtime()
        mx, talker = runtime.mx, runtime.owner().talker
        lengths = [p['states'][0][0].shape[2] for p in plans]
        longest = max(lengths)
        cache = talker.make_cache()
        for layer, item in enumerate(cache):
            item.state = tuple(mx.concatenate([
                mx.pad(p['states'][layer][j], [(0, 0), (0, 0), (0, longest-lengths[b]), (0, 0)])
                for b, p in enumerate(plans)], axis=0) for j in (0, 1))
        return cache

    def _decoder(self, raw):
        runtime = self.runtime()
        mx = runtime.mx
        runtime._restore_decoder(raw)
        for module, field, value in runtime.reference['decoder'][0]:
            if value.shape[0] != 1:
                raise RuntimeError('Original decoder reference must have one speaker')
            setattr(module, field, mx.repeat(value, 2, axis=0))
        for item in raw._transformer_cache:
            item.state = tuple(mx.repeat(value, 2, axis=0) for value in item.state)

    def _position(self, lengths, step, dtype):
        mx = self.runtime().mx
        longest = max(lengths)
        prefix = mx.arange(longest)[None, :] < mx.array(lengths)[:, None]
        valid = mx.concatenate([prefix, mx.ones((2, step), mx.bool_)], axis=1)
        return (mx.array(lengths, mx.int32)[:, None]+step-1,
                mx.where(valid[:, None, None, :], 0., -float('inf')).astype(dtype))

    def prepare(self, texts, reference, transcript, cancelled, seed):
        started = time.perf_counter()
        plans = self._plans(texts, reference, transcript, cancelled)
        if plans is None:
            return dict(prepared=False)
        runtime = self.runtime()
        mx, model = runtime.mx, runtime.owner()
        if model.sample_rate != 24000 or model.config.talker_config.num_code_groups != 16:
            raise PairUnavailable('当前双句接口要求完整16组声音码与24kHz输出')
        lengths = tuple(p['states'][0][0].shape[2] for p in plans)
        shape = (lengths, str(plans[0]['hidden'].dtype))
        warmed = shape in self.warmed
        if not warmed:
            hidden = mx.concatenate([p['hidden'] for p in plans], axis=0)
            key = mx.random.key(seed)
            mx.eval(self._residual()(mx.zeros_like(hidden), mx.zeros((2, 1), mx.int32), (key, key)))
            cache = self._cache(plans)
            for step in (1, 2, 3):
                if cancelled.is_set():
                    return dict(prepared=False)
                positions, mask = self._position(lengths, step, hidden.dtype)
                mx.eval(model.talker(mx.zeros_like(hidden), cache=cache, position_ids=positions, mask=mask))
            if lengths[0] == lengths[1]:
                cache = self._cache(plans)
                for _ in range(3):
                    if cancelled.is_set():
                        return dict(prepared=False)
                    mx.eval(model.talker(mx.zeros_like(hidden), cache=cache))
            raw = model.speech_tokenizer.decoder.reset_streaming_state.__self__
            try:
                for count in (1, 2, 3):
                    if cancelled.is_set():
                        return dict(prepared=False)
                    self._decoder(raw)
                    codes = mx.repeat(runtime.reference['codes'][..., :count], 2, axis=0)
                    codes = mx.transpose(mx.contiguous(mx.transpose(codes, (0, 2, 1))), (0, 2, 1))
                    mx.eval(raw.streaming_step(codes))
            finally:
                raw.reset_streaming_state()
            if len(self.warmed) >= 32:
                self.warmed.pop()
            self.warmed.add(shape)
        return dict(prepared=True, shape_cache_hit=warmed, pair_prepare_ms=round((time.perf_counter()-started)*1000, 2))

    def generate(self, texts, reference, transcript, output, cancelled, seed):
        began = time.perf_counter()
        preparation = self.prepare(texts, reference, transcript, cancelled, seed)
        if not preparation['prepared'] or cancelled.is_set():
            return dict(cancelled=True, lanes=[])
        plans = self._plans(texts, reference, transcript, cancelled)
        if plans is None:
            return dict(cancelled=True, lanes=[])
        runtime = self.runtime()
        mx, model = runtime.mx, runtime.owner()
        talker, cfg = model.talker, model.config.talker_config
        lengths = [p['states'][0][0].shape[2] for p in plans]
        cache = self._cache(plans)
        raw = model.speech_tokenizer.decoder.reset_streaming_state.__self__
        self._decoder(raw)
        logits = mx.concatenate([p['logits'] for p in plans], axis=0)
        hidden = mx.concatenate([p['hidden'] for p in plans], axis=0)
        pad = mx.repeat(runtime.reference['pad'], 2, axis=0)
        key = mx.random.key(seed)
        keys = (key, key)
        residual = self._residual()
        done, generated, code_rows = [False, False], [[], []], [[], []]
        pending, active_frames = [], []
        suppress = [i for i in range(cfg.vocab_size-1024, cfg.vocab_size) if i != cfg.codec_eos_token_id]
        onsets = [SpeechOnset(), SpeechOnset()]
        samples, first = [0, 0], [None, None]
        schedule = PacketSchedule()
        def publish(lane, wave, rate):
            if first[lane] is None:
                first[lane] = (time.perf_counter()-began)*1000
            output(lane, wave, rate)
        order = OrderedPairPCM(publish, cancelled)
        def emit():
            start = time.perf_counter()
            wave = raw.streaming_step(mx.transpose(mx.stack(pending, axis=1), (0, 2, 1))).squeeze(1)
            mx.eval(wave)
            now = time.perf_counter()
            for lane in range(2):
                count = sum(pair[lane] for pair in active_frames)
                if count:
                    packet = np.asarray(wave[lane, :count*1920]).copy()
                    if packet.ndim != 1 or len(packet) != count*1920 or not np.all(np.isfinite(packet)):
                        raise ValueError('合成音频格式异常；未播放损坏的音频')
                    samples[lane] += packet.size
                    onsets[lane].feed(packet, (now-began)*1000)
                    order.emit(lane, packet, 24000)
            schedule.sent(wave.shape[1], now, (now-start)*1000)
            pending.clear()
            active_frames.clear()
        try:
            for step in range(4096):
                if cancelled.is_set():
                    break
                start = time.perf_counter()
                if step:
                    if lengths[0] == lengths[1]:
                        logits, hidden = talker(emb, cache=cache)
                    else:
                        positions, mask = self._position(lengths, step, emb.dtype)
                        logits, hidden = talker(emb, cache=cache, position_ids=positions, mask=mask)
                pairs = [first_codebook(mx, logits[b:b+1], generated[b], suppress, keys[b]) for b in range(2)]
                first_codes = mx.concatenate([p[0] for p in pairs])
                keys = tuple(p[1] for p in pairs)
                codes, codec, keys = residual(hidden[:, -1:, :], first_codes, keys)
                emb = codec+pad
                mx.eval(codes, emb, first_codes, keys)
                tokens = first_codes[:, 0].tolist()
                active = []
                for b in range(2):
                    done[b] |= tokens[b] == cfg.codec_eos_token_id
                    active.append(not done[b])
                    if not done[b]:
                        generated[b].append(tokens[b])
                        code_rows[b].append(codes[b:b+1])
                if not all(done):
                    pending.append(mx.where(mx.array(active)[:, None], codes, mx.zeros_like(codes)))
                    active_frames.append(active)
                schedule.computed((time.perf_counter()-start)*1000)
                finished = [b for b in range(2) if done[b] and not order.finished[b]]
                if pending and (finished or schedule.ready(len(pending), time.perf_counter())):
                    emit()
                for b in finished:
                    if not samples[b] and not cancelled.is_set():
                        raise ValueError('本次合成没有生成声音，请检查参考录音与文字')
                    order.finish(b)
                if all(done):
                    break
            else:
                raise ValueError('合成达到长度上限但没有自然结束，请分段重试')
            if pending and not cancelled.is_set():
                emit()
            lanes = []
            for b in range(2):
                digest = None
                if code_rows[b] and not cancelled.is_set():
                    codes = mx.concatenate(code_rows[b], axis=0).astype(mx.uint16)
                    digest = hashlib.sha256(np.asarray(codes).tobytes()).hexdigest()
                lanes.append(dict(samples=samples[b], first_delivery_ms=first[b],
                    codes_sha256=digest, **onsets[b].metrics()))
            return dict(preparation=preparation, lanes=lanes, cancelled=cancelled.is_set(),
                num_codebooks=cfg.num_code_groups, reference_tokens=int(runtime.reference['codes'].shape[-1]),
                future_pcm_peak_bytes=order.peak_bytes, elapsed_ms=round((time.perf_counter()-began)*1000, 2))
        finally:
            raw.reset_streaming_state()
            order.clear()
