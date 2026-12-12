"""Lazy MLX adapters; one executor owns all Metal work."""

import asyncio
import concurrent.futures
import gc
import inspect
import os
import threading
import time
from pathlib import Path
import numpy as np
from .store import ROOT

os.environ.setdefault("HF_HOME", str(ROOT / "models" / "huggingface"))
# size_gb is what the pinned revision downloads, in decimal gigabytes: the first-run guide
# adds these up to say how much is still to come.
CATALOG = [
    dict(id="separator", name="Mel-Band RoFormer · 人声分离", role="separation", repo="Pragmaticl/music-source-separation-training-model", revision="194fa007221abd441c6cb3022ce3ae7bfb46d6a5", size_gb=1.01),
    dict(
        id="llm-local",
        name="Qwen3 · 4B Instruct · 4bit",
        role="llm",
        repo="mlx-community/Qwen3-4B-Instruct-2507-4bit",
        size_gb=2.28,
    ),
    dict(
        id="asr-standard",
        name="Qwen3 ASR · 1.7B",
        role="asr",
        repo="mlx-community/Qwen3-ASR-1.7B-8bit",
        size_gb=2.47,
    ),
    dict(
        id="asr-light",
        name="Qwen3 ASR · 0.6B",
        role="asr",
        repo="mlx-community/Qwen3-ASR-0.6B-8bit",
        size_gb=1.01,
    ),
    # Recognition models for English, read through mlx-audio (asr_general). Each is pinned to
    # one revision; only weights, configuration and tokenizer files are downloaded.
    dict(
        id="asr-parakeet-en", name="Parakeet TDT · 0.6B v2 · English", role="asr", backend="parakeet",
        repo="mlx-community/parakeet-tdt-0.6b-v2", revision="8ae155301e23d820d82aa60d24817c900e69e487",
        size_gb=2.47, languages=["en"],
    ),
    dict(
        id="asr-whisper-turbo", name="Whisper · Large v3 Turbo", role="asr", backend="whisper",
        repo="mlx-community/whisper-large-v3-turbo-asr-fp16", revision="624c19c9af5603fa73b83bce14d4aeea96156d18",
        size_gb=1.62, languages=["en", "multilingual"],
    ),
    dict(
        id="asr-whisper-large", name="Whisper · Large v3", role="asr", backend="whisper",
        repo="mlx-community/whisper-large-v3-asr-fp16", revision="f4b9d561e7f1a5c0587726ff7ff03da2cc80fcf9",
        size_gb=3.09, languages=["en", "multilingual"],
    ),
    dict(
        id="tts-standard",
        name="Qwen3 TTS · 0.6B",
        role="tts",
        repo="mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit",
        size_gb=1.99,
    ),
    dict(
        id="tts-light",
        name="Qwen3 TTS · 0.6B · 4bit",
        role="tts",
        repo="mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit",
        size_gb=1.71,
    ),
    dict(
        id="tts-quality",
        name="Qwen3 TTS · 1.7B",
        role="tts",
        repo="mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit",
        size_gb=3.10,
    ),
    dict(
        id="tts-breeze", name="Breeze TTS 2 · 8bit", role="tts",
        repo="mlx-community/Breeze-TTS-2-mlx-8bit",
        revision="c6e4a2ff6ab9afba68b7853de802273ffe23fb49", size_gb=4.60,
        backend="breeze", capabilities=["clone", "direction", "design", "vocal_events", "streaming"],
    ),
    dict(
        id="aligner",
        name="Qwen3 · 词级对齐",
        role="aligner",
        repo="mlx-community/Qwen3-ForcedAligner-0.6B-8bit",
        size_gb=1.28,
    ),
    dict(
        id="vad",
        name="Silero · 语音活动检测",
        role="vad",
        repo="snakers4/silero-vad",
        size_gb=0.003,
    ),
    dict(
        id="speaker",
        name="CAM++ · 中英声纹",
        role="speaker",
        repo="FunAudioLLM/Fun-CosyVoice3-0.5B-2512",
        size_gb=0.028,
    ),
    dict(
        id="overlap", name="Pyannote · 多人重叠检测", role="overlap",
        repo="onnx-community/pyannote-segmentation-3.0", size_gb=0.006,
    ),
]
REVISIONS = {'mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit': 'e7dd0585652209fa0d7783659aad4e8a324de11c', 'mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit': '0d6bb6fe33f92d47a507e23b9148940e8366ab5b', 'mlx-community/Qwen3-ASR-1.7B-8bit': 'a8379a2e2f9e313c9292cdf1af4055ab56d50d55', 'mlx-community/Qwen3-4B-Instruct-2507-4bit': '50d427756c6b1b2fe0c0a10f67fbda1fc8e82c1b', 'mlx-community/Qwen3-ASR-0.6B-8bit': '89e96d92ba34aca20b3e29fb10cc284097d1219f', 'mlx-community/Qwen3-ForcedAligner-0.6B-8bit': '0e1a68e91d815300c7c9754b2a7639378b23db15', 'mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit': '50f45ef0047cde7e84c2ef04326acb8ada2436a7'}
for item in CATALOG:
    if item["repo"] in REVISIONS: item["revision"] = REVISIONS[item["repo"]]

# Each file is checked against AUXILIARY_SHA256, so each URL names an exact commit:
# a branch name would break every new installation the day upstream replaces the file
# (silero-vad's master did, with v6.3). silero_vad.onnx is the v6.2.1 file.
AUXILIARY = {
    "overlap": (
        "segmentation-3.0.onnx",
        "https://huggingface.co/onnx-community/pyannote-segmentation-3.0/resolve/733a93b6473d019a773298e08cefa686894b1854/onnx/model.onnx",
    ),
    "vad": (
        "silero_vad.onnx",
        "https://raw.githubusercontent.com/snakers4/silero-vad/7e30209a3e901f9842f81b225f3e93d8199902b1/src/silero_vad/data/silero_vad.onnx",
    ),
    "speaker": (
        "campplus.onnx",
        "https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512/resolve/29e01c4e8d000f4bcd70751be16fa94bf3d85a18/campplus.onnx",
    ),
}
AUXILIARY_SHA256 = {'silero_vad.onnx': '1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3', 'segmentation-3.0.onnx': '057ee564753071c0b09b5b611648b50ac188d50846bff5f01e9f7bbf1591ea25', 'campplus.onnx': 'a6ac6a63997761ae2997373e2ee1c47040854b4b759ea41ec48e4e42df0f4d73'}

EXECUTOR = concurrent.futures.ThreadPoolExecutor(
    max_workers=1, thread_name_prefix="echo-metal"
)
class InteractiveUsers:
    """A second session cannot clear another session's foreground reservation."""

    def __init__(self):
        self.lock = threading.Lock()
        self.count = 0

    def set(self):
        with self.lock:
            self.count += 1

    def clear(self):
        with self.lock:
            self.count = max(0, self.count - 1)

    def is_set(self):
        with self.lock:
            return self.count > 0


INTERACTIVE = InteractiveUsers()


async def compute(fn, *args):
    future = asyncio.get_running_loop().run_in_executor(EXECUTOR, fn, *args)
    try:
        return await asyncio.shield(future)
    except asyncio.CancelledError:
        # A Metal generator must finish its current step on its owning thread.
        # Cancelling the asyncio wrapper must not abandon live MLX stream contexts.
        while not future.done():
            try:
                await asyncio.shield(future)
            except asyncio.CancelledError:
                continue
        raise


def download_endpoint(value):
    from urllib.parse import urlsplit, urlunsplit
    value = str(value or "https://huggingface.co").strip().rstrip("/")
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("下载源需要不含凭据、查询参数或片段的 HTTPS 地址")
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))


class Models:
    def __init__(self):
        self.download_endpoint = "https://huggingface.co"
        self.download_source = "huggingface"
        self.loaded = {}
        self.tts_streams = {}
        self.paths = {}
        self.states = {}
        self.progress = {}
        self.active_asr = "asr-standard"
        self.active_tts = "tts-standard"
        self.active_llm = "llm-local"
        self.last_tts = time.monotonic()
        self.last_llm = time.monotonic()
        self.main_llm_loading = False

    def entry(self, mid):
        return next(x for x in CATALOG if x["id"] == mid)

    def catalog(self):
        out = []
        for item in CATALOG:
            cache = (
                ROOT
                / "models"
                / "huggingface"
                / "hub"
                / ("models--" + item["repo"].replace("/", "--"))
                / "snapshots"
            )
            installed = (
                (cache / item.get("revision", "")).exists()
                and (cache / item.get("revision", "") / "config.json").exists()
                and any((cache / item.get("revision", "")).glob("*.safetensors"))
            )
            from .downloads import local_path, mirrored
            if mirrored(item['id']):
                alternative = local_path(ROOT, item['id'])
                installed = installed or (alternative / '.verified.json').exists()
            if item["id"] == "separator":
                from .separation import MODEL
                installed = (ROOT / "models/separation" / MODEL).exists()
            if item["id"] in AUXILIARY:
                installed = (
                    ROOT / "models" / "auxiliary" / AUXILIARY[item["id"]][0]
                ).exists()
            out.append(
                dict(
                    item,
                    state=self.states.get(
                        item["id"],
                        "loaded"
                        if item["id"] in self.loaded
                        else "installed"
                        if installed
                        else "missing",
                    ),
                    **self.progress.get(item["id"], {}),
                )
            )
        return out

    def download(self, mid, progress=None):
        from huggingface_hub import snapshot_download
        from huggingface_hub.utils import tqdm

        owner = self

        class DownloadProgress(tqdm):
            def __init__(self, *args, **kwargs):
                # huggingface_hub lets tqdm switch itself off when stderr is not a terminal,
                # and a bar that is off counts nothing. The engine never has a terminal, so
                # the bytes are counted here. Of the hub's two byte bars only the one for
                # bytes written to disk is reported; the network one runs beside it.
                self.reports = kwargs.get("unit") in ("B", "iB") and not str(kwargs.get("name") or "").endswith(".transfer")
                self.counted = int(kwargs.get("initial") or 0)
                super().__init__(*args, **kwargs)

            def update(self, n=1):
                result = super().update(n)
                self.counted += int(n or 0)
                self.report()
                return result

            def refresh(self, *args, **kwargs):
                result = super().refresh(*args, **kwargs)
                self.report()
                return result

            def report(self):
                if not getattr(self, "reports", False):
                    return
                data = dict(downloaded_bytes=self.counted, total_bytes=int(self.total or 0))
                owner.progress[mid] = data
                if progress:
                    progress(data)

        self.states[mid] = "downloading"
        try:
            if mid == "separator":
                from .separation import download
                self.paths[mid] = download(ROOT / "models/separation", progress, DownloadProgress, endpoint=self.download_endpoint if self.download_source == 'huggingface' else 'https://huggingface.co')
            elif mid in AUXILIARY:
                import urllib.request

                name, url = AUXILIARY[mid]
                if self.download_source == 'huggingface' and url.startswith("https://huggingface.co/"):
                    url = self.download_endpoint + url.removeprefix("https://huggingface.co")
                path = ROOT / "models" / "auxiliary" / name
                path.parent.mkdir(exist_ok=True)
                partial = path.with_suffix(".partial")
                def report(block, size, total):
                    data = dict(downloaded_bytes=min(block*size, total) if total > 0 else block*size, total_bytes=max(0, total))
                    self.progress[mid] = data
                    if progress:
                        progress(data)
                urllib.request.urlretrieve(url, partial, reporthook=report)
                import hashlib
                with partial.open("rb") as source:
                    if hashlib.file_digest(source, "sha256").hexdigest() != AUXILIARY_SHA256[name]:
                        partial.unlink(missing_ok=True)
                        raise ValueError("本地模型校验失败，请重试下载已验证版本")
                partial.replace(path)
                self.paths[mid] = str(path)
            else:
                from .downloads import mirrored
                if self.download_source == 'modelscope' and mirrored(mid):
                    from .downloads import snapshot
                    def source_progress(data):
                        self.progress[mid] = data
                        if progress: progress(data)
                    self.paths[mid] = snapshot(ROOT, mid, source_progress)
                else:
                    # ModelScope carries the seven main models; every other one comes from its
                    # publisher on Hugging Face, or the mirror set for it.
                    endpoint = self.download_endpoint if self.download_source == 'huggingface' else 'https://huggingface.co'
                    files = {}
                    if self.entry(mid).get("backend") in ("parakeet", "whisper"):
                        from .asr_general import DOWNLOAD_PATTERNS
                        files = dict(allow_patterns=DOWNLOAD_PATTERNS)
                    self.paths[mid] = snapshot_download(self.entry(mid)["repo"], revision=self.entry(mid)["revision"], tqdm_class=DownloadProgress, endpoint=endpoint, token=False, **files)
            self.states[mid] = "installed"
        except Exception:
            self.states[mid] = "error"
            raise
        return self.paths[mid]

    def load(self, mid):
        if mid in self.loaded:
            return
        if mid != 'separator' and mid not in self.paths:
            # Loading never downloads. Without this the person reads the library's own
            # sentence about cached snapshot folders, or a file path from ONNX Runtime.
            item = next(x for x in self.catalog() if x['id'] == mid)
            if item['state'] in ('missing', 'downloading'):
                raise ValueError(f'还没有下载模型“{item["name"]}”，请在“设置 > 模型”里下载。')
        if mid not in AUXILIARY and mid != 'separator':
            from .memory_usage import configure_cache
            configure_cache()
        self.states[mid] = "loading"
        try:
            entry = self.entry(mid)
            if mid == "separator":
                raise ValueError("人声分离模型在工作室处理时自动加载，完成后自动释放")
            if mid in AUXILIARY:
                import onnxruntime as ort

                ort.disable_telemetry_events()
                options = ort.SessionOptions()
                options.intra_op_num_threads = 2
                self.loaded[mid] = ort.InferenceSession(
                    str(ROOT / "models" / "auxiliary" / AUXILIARY[mid][0]),
                    sess_options=options,
                    providers=["CPUExecutionProvider"],
                )
                self.states[mid] = "loaded"
                return
            # Offline load only. Download must be an explicit separate operation.
            from huggingface_hub import snapshot_download

            from .downloads import local_path, manifest, mirrored
            alternative = local_path(ROOT, mid) if mirrored(mid) else None
            required = {'allow_patterns': list(manifest(mid)['files'])} if mid == 'tts-breeze' else {}
            if entry.get("backend") in ("parakeet", "whisper"):
                # Only part of the repository was downloaded; ask for the same part, or the
                # snapshot is refused as incomplete.
                from .asr_general import DOWNLOAD_PATTERNS
                required = {'allow_patterns': DOWNLOAD_PATTERNS}
            path = self.paths.get(mid) or (str(alternative) if alternative and (alternative / '.verified.json').exists() else snapshot_download(
                entry["repo"], revision=entry["revision"], local_files_only=True, **required
            ))
            self.paths[mid] = str(path)
            if entry["role"] == "asr" and entry.get("backend"):
                from .asr_general import load as load_general

                self.active_asr = mid
                load_model = lambda p: load_general(p, entry["backend"])
            elif entry["role"] == "asr":
                from mlx_qwen3_asr.load_models import load_model as load_asr

                self.active_asr = mid
                from .asr_language import BilingualASRModel
                load_model = lambda p: BilingualASRModel(load_asr(p)[0],p)
            elif entry["role"] == "aligner":
                from mlx_audio.stt.utils import load_model
            elif entry["role"] == "llm":
                from mlx_lm import load as load_model

                self.active_llm = mid
            elif mid == 'tts-breeze':
                from .breeze_stream import load_model
                self.active_tts = mid
            else:
                from .qwen_loader import load_model

                self.active_tts = mid
            for old in list(self.loaded):
                if self.entry(old)["role"] == entry["role"]:
                    self.unload(old)
            self.loaded[mid] = load_model(path)
            self.states[mid] = "loaded"
        except Exception:
            self.states[mid] = "error"
            raise

    def unload(self, mid):
        stream = self.tts_streams.pop(mid, None)
        if stream is not None:
            stream.clear()
        self.loaded.pop(mid, None)
        self.states.pop(mid, None)
        gc.collect()
        try:
            import mlx.core as mx

            mx.clear_cache()
        except ImportError:
            pass

    def transcribe(self, audio, context=None, deadline=None, cancelled=None, *, draft_ids=None):
        from mlx_qwen3_asr import transcribe

        self.load(self.active_asr)
        model = self.loaded[self.active_asr]
        context = context or {}
        hint = context_hint(context)
        from .asr_language import forced_language, selected, supported
        if hasattr(model, 'backend'):
            text = model.transcribe(audio, hint, english=selected() == 'en')
            return text if supported(text) else ""
        from contextlib import nullcontext
        budget = getattr(model, 'decode_budget', None)
        if draft_ids is not None:
            from .asr_acceleration import VerifiedRefinementModel
            model = VerifiedRefinementModel.wrap(model, draft_ids)
        with budget(deadline, cancelled) if budget else nullcontext():
            result = transcribe(audio, model=model, context=hint, language=forced_language(), max_new_tokens=512)
        if getattr(result, 'truncated', False):
            raise ValueError('本段识别未完整结束，保留实时识别结果')
        return result.text.strip() if supported(result.text) else ""

    def align(self, audio, text):
        self.load("aligner")
        result = self.loaded["aligner"].generate(
            audio,
            text=text,
            language="Chinese"
            if any("\u3400" <= c <= "\u9fff" for c in text)
            else "English",
        )
        items = getattr(result, "items", result)
        return [
            dict(text=x.text, start=float(x.start_time), end=float(x.end_time))
            for x in items
        ]

    def _tts_runtime(self, reference, ref_text, *, base_only=False):
        import mlx.core as mx
        from importlib.metadata import version
        from .qwen_stream import QwenStream
        from .reference_window import prepare
        from .memory_usage import system_memory_pressure_level
        model = self.loaded[self.active_tts]
        if getattr(model, "talker", None) is None:
            return None
        from .voice_lora import select, restore
        try:
            if base_only:
                # Offline retraining must begin at the pinned base, even when
                # this voice already has an enabled preview. Never train a
                # nested LoRA or treat the previous preview as the baseline.
                changed,adapter_identity=restore(model),None
            else:
                changed,adapter_identity=select(model,reference,ref_text,self.active_tts,self.entry(self.active_tts)['revision'])
        except Exception:
            previous=self.tts_streams.pop(self.active_tts,None)
            if previous is not None:previous.clear()
            raise
        if changed:
            previous=self.tts_streams.pop(self.active_tts,None)
            if previous is not None:previous.clear()
        had_aligner = "aligner" in self.loaded
        try:
            window = prepare(reference, ref_text, self.align, ROOT / "cache/tts-reference/windows",
                self.entry("aligner")["revision"], allow_compute=system_memory_pressure_level() in (None, 1))
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            window = None  # Full, verified reference remains the safe fallback.
        finally:
            if not had_aligner and "aligner" in self.loaded:
                self.unload("aligner")
        runtime = self.tts_streams.get(self.active_tts)
        if runtime is None:
            identity = ":".join((self.active_tts, self.entry(self.active_tts)["revision"],
                                 version("mlx"), version("mlx-audio")))
            namespace=self.active_tts
            if adapter_identity:
                identity+=':voice-lora:'+adapter_identity
                namespace+='-'+adapter_identity[:16]
            runtime = self.tts_streams[self.active_tts] = QwenStream(model, mx,
                ROOT / "cache/tts-reference" / namespace / "reference.safetensors", identity, window)
        runtime.window = window
        return runtime

    def prepare_tts(self, reference, ref_text, prompts=(), cancelled=None, options=None, complete_preview=False):
        """Warm conditions/kernels only. No utterance or PCM is sent or saved."""
        import mlx.core as mx
        from .tts import readout_seed
        if cancelled is not None and cancelled.is_set():
            return dict(prepared=False, deferred=True)
        start = time.perf_counter()
        cold = self.active_tts not in self.loaded
        load_started = time.perf_counter()
        self.load(self.active_tts)
        load_ms = (time.perf_counter()-load_started)*1000
        if self.active_tts == 'tts-breeze':
            result = self._breeze_runtime().prepare(reference, ref_text, options, cancelled, prompts,
                complete_preview=complete_preview)
            self.last_tts = time.monotonic()
            return dict(result, model=self.active_tts, cold=cold, load_ms=round(load_ms, 2),
                        prepare_ms=round((time.perf_counter()-start)*1000, 2))
        runtime = self._tts_runtime(reference, ref_text)
        if runtime is None:
            return dict(prepared=False)
        source = None
        for language in ("auto", "Chinese"):
            if cancelled is not None and cancelled.is_set():
                return dict(prepared=False, deferred=True)
            runtime.prepare(reference, ref_text, language)
            source = source or runtime.reference_source
        model = self.loaded[self.active_tts]
        if not getattr(runtime, "kernels_ready", False):
            hidden = mx.zeros((1, 1, model.config.talker_config.hidden_size), runtime.reference['prefix'].dtype)
            value = hidden
            logits = mx.zeros((1, 1, model.config.talker_config.vocab_size), hidden.dtype)
            # Cached-prefix attention uses an explicit rectangular mask, unlike
            # reference preparation's uncached causal attention. Warm that
            # actual path too; dummy target states are discarded immediately.
            for states in runtime.prefix_variants.values():
                for length in (32, 64, 66):
                    if cancelled is not None and cancelled.is_set():
                        return dict(prepared=False, deferred=True)
                    cache = model.talker.make_cache()
                    for item, state in zip(cache, states):
                        item.state = tuple(mx.array(value) for value in state)
                    prompt = mx.zeros((1, length, hidden.shape[-1]), hidden.dtype)
                    logits, value = runtime._prefill(prompt, cache)
                    mx.eval(logits, value, [item.state for item in cache])
                    runtime.keep_workspace(cache)
                # Ordinary frame generation has one query and no causal mask.
                # Prefill-only warming misses its GEMV/attention specializations
                # and can defer their first compilation until after audio starts.
                if cancelled is not None and cancelled.is_set():
                    return dict(prepared=False, deferred=True)
                logits, value = model.talker(hidden, cache=cache)
                mx.eval(logits, value, [item.state for item in cache])
                runtime.keep_workspace(cache)
            if cancelled is not None and cancelled.is_set():
                return dict(prepared=False, deferred=True)
            key = mx.random.key(readout_seed("", reference, ref_text, self.active_tts))
            raw = model.speech_tokenizer.decoder.reset_streaming_state.__self__
            try:
                # Warm the same lazy CP -> codec graph and tensor layout as a
                # live first packet. Separate reference-code slices have a
                # different stride and miss this path. Conditions here contain
                # only the reference plus zero placeholders, never target text.
                runtime._restore_decoder(raw)
                cfg = model.config.talker_config
                from .qwen_sampling import first_codebook
                first, key = first_codebook(mx, logits, [],
                    [i for i in range(cfg.vocab_size-1024, cfg.vocab_size)
                     if i != cfg.codec_eos_token_id], key)
                codes, codec, next_key = runtime._residual()(value[:, -1:, :], first, key)
                is_eos = first[0, 0] == cfg.codec_eos_token_id
                safe_codes = mx.where(is_eos, mx.zeros_like(codes), codes)
                wave = raw.streaming_step(safe_codes[:, :, None])
                mx.eval(codec + runtime.reference['pad'], codes,
                        is_eos, next_key, wave)
                for count in (1, 2, 3):
                    if cancelled is not None and cancelled.is_set():
                        return dict(prepared=False, deferred=True)
                    runtime._restore_decoder(raw)
                    # Live multi-frame packets are time-major stacks transposed
                    # to NQT; reproduce that layout rather than a strided slice.
                    codes = mx.transpose(mx.contiguous(mx.transpose(
                        runtime.reference['codes'][..., :count], (0, 2, 1))), (0, 2, 1))
                    mx.eval(raw.streaming_step(codes))
            finally:
                raw.reset_streaming_state()
            runtime.kernels_ready = True
        from .tts import model_text
        import re
        prepared_prompts = 0
        # A bounded LRU must preserve the beginning of the preview, not the
        # final sentences. Full-reference plans can fill 96 MiB with a handful
        # of entries; ordinary forward warming evicted the very first reply.
        for prompt in reversed(prompts[:16]):
            if cancelled is not None and cancelled.is_set():
                break  # A live Fn/Play request takes the next model-owner slot.
            text = model_text(prompt)
            if text:
                language = "Chinese" if re.search(r"[\u3400-\u9fff]", text) else "auto"
                prepared_prompts += int(runtime.prepare_prompt(text, reference, ref_text, language))
        self.last_tts = time.monotonic()
        return dict(prepared=True, model=self.active_tts, prepare_ms=round((time.perf_counter()-start)*1000, 2),
                    cold=cold, load_ms=round(load_ms, 2), reference_source=source,
                    context_frames=int(runtime.reference['codes'].shape[-1]),
                    prepared_prompts=prepared_prompts, prompt_cache_mb=round(runtime.prompt_bytes/1048576, 2),
                    kv_workspace_mb=round(runtime.workspace_bytes/1048576, 2))

    def _tts_pair(self, reference, ref_text, options=None):
        from .qwen_pair import QwenPair, PairUnavailable
        if self.active_tts == 'tts-breeze':
            from .breeze_pair import BreezePair
            from .breeze_options import validate
            self.load(self.active_tts)
            runtime = self._breeze_runtime()
            runtime._select_adapter(reference, ref_text, validate(options))
            if runtime.pair_runtime is None:
                runtime.pair_runtime = BreezePair(runtime)
            return runtime.pair_runtime
        self.load(self.active_tts)
        runtime = self._tts_runtime(reference, ref_text)
        if runtime is None:
            raise PairUnavailable('当前模型不支持已验证的双句接口')
        if runtime.pair_runtime is None:
            runtime.pair_runtime = QwenPair(runtime)
        return runtime.pair_runtime

    def prepare_tts_pair(self, reference, ref_text, texts, cancelled=None, options=None):
        from .tts import model_text, readout_seed
        cancelled = cancelled or threading.Event()
        if cancelled.is_set():
            return dict(prepared=False)
        try:
            if self.active_tts == 'tts-breeze':
                return self._tts_pair(reference, ref_text, options).prepare(
                    texts, reference, ref_text, cancelled, options)
            return self._tts_pair(reference, ref_text).prepare(
                [model_text(text) for text in texts], reference, ref_text,
                cancelled, readout_seed('', reference, ref_text, self.active_tts))
        finally:
            self.last_tts = time.monotonic()

    def synthesize_pair(self, texts, reference, ref_text, output, cancelled=None, options=None):
        from .tts import model_text, readout_seed, POLICY
        cancelled = cancelled or threading.Event()
        if cancelled.is_set():
            return dict(cancelled=True, lanes=[])
        try:
            if self.active_tts == 'tts-breeze':
                return self._tts_pair(reference, ref_text, options).generate(
                    texts, reference, ref_text, output, cancelled, options)
            result = self._tts_pair(reference, ref_text).generate(
                [model_text(text) for text in texts], reference, ref_text, output, cancelled,
                readout_seed('', reference, ref_text, self.active_tts))
            return dict(policy=POLICY+'-pair-candidate', **result)
        finally:
            self.last_tts = time.monotonic()

    def synthesize_stream(self, source, reference, ref_text, output, cancelled=None, options=None):
        cancelled = cancelled or threading.Event()
        try:
            return self._tts_pair(reference, ref_text, options).generate_stream(
                source, reference, ref_text, output, cancelled, options)
        finally:
            self.last_tts = time.monotonic()

    def _breeze_runtime(self):
        from .breeze_stream import BreezeStream
        runtime = self.tts_streams.get(self.active_tts)
        if runtime is None:
            runtime = self.tts_streams[self.active_tts] = BreezeStream(
                self.loaded[self.active_tts], ROOT, self.entry(self.active_tts)['revision'])
        return runtime

    def synthesize(self, text, reference, ref_text, output, cancelled=None, speed=1.0, options=None):
        if self.active_tts == 'tts-breeze':
            started = time.perf_counter()
            self.load(self.active_tts)
            load_ms = (time.perf_counter()-started)*1000
            try:
                return dict(self._breeze_runtime().generate(text, reference, ref_text, output,
                            cancelled, speed, options), load_ms=round(load_ms, 2))
            finally:
                self.last_tts = time.monotonic()
        from .tts import POLICY, readout_seed, reference_stream, repeatable, model_text
        from contextlib import nullcontext
        import mlx.core as mx

        if cancelled and cancelled.is_set():
            return {}
        if not 0.5 <= speed <= 2:
            raise ValueError("语速须在 0.5–2 倍之间")
        text = model_text(text)
        if not text:
            raise ValueError("没有可朗读的文字")
        load_started = time.perf_counter()
        from .speech_onset import SpeechOnset
        onset = SpeechOnset()
        self.load(self.active_tts)
        load_ms = (time.perf_counter() - load_started) * 1000
        model = self.loaded[self.active_tts]
        planning_started = time.perf_counter()
        runtime = self._tts_runtime(reference, ref_text)
        planning_ms = (time.perf_counter()-planning_started)*1000
        self.last_tts = time.monotonic()
        seed = readout_seed(text, reference, ref_text, self.active_tts)
        args = dict(text=text, ref_audio=str(reference), ref_text=ref_text)
        parameters = inspect.signature(model.generate).parameters
        if "stream" in parameters:
            args["stream"] = True
        if "streaming_interval" in parameters:
            args["streaming_interval"] = float(
                os.environ.get("ECHO_TTS_CHUNK_S", "0.48")
            )
        if "lang_code" in parameters:
            import re
            args["lang_code"] = "Chinese" if re.search(r"[\u3400-\u9fff]", text) else "auto"
        # Upstream Qwen Base accepts a speed parameter but does not apply it.
        # Apply a stateful pitch-preserving time stretch to streamed output instead.
        tempo = None
        if speed != 1:
            from .tempo import StreamingTempo
            tempo = StreamingTempo(speed, output, cancelled or threading.Event())
        samples, energy, peak, chunks = 0, 0.0, 0.0, 0
        chunk_levels = []
        try:
            context = nullcontext({}) if runtime else reference_stream(model, mx)
            with (nullcontext() if runtime else repeatable(mx, seed)), context as conditioning:
                if runtime:
                    generator = runtime.generate(text, reference, ref_text, args.get("lang_code", "auto"), cancelled, seed=seed)
                else:
                    generator = model.generate(**args)
                try:
                    for result in generator:
                        if cancelled and cancelled.is_set():
                            break
                        audio = np.asarray(result.audio, dtype=np.float32)
                        rate = int(getattr(result, "sample_rate", 24000))
                        if rate != 24000 or audio.ndim != 1 or not np.all(np.isfinite(audio)):
                            raise ValueError("合成音频格式异常；未播放损坏的音频")
                        if not audio.size:
                            continue
                        onset.feed(audio, (time.perf_counter()-load_started)*1000)
                        samples += audio.size
                        energy += float(np.sum(audio.astype(np.float64) ** 2))
                        peak = max(peak, float(np.max(np.abs(audio), initial=0)))
                        if len(chunk_levels) < 256:
                            chunk_levels.append(round(float(20 * np.log10(np.sqrt(np.mean(audio ** 2)) + 1e-9)), 2))
                        chunks += 1
                        (tempo.feed if tempo else output)(audio, rate)
                finally:
                    generator.close()
                if runtime and runtime.reference is not None:
                    conditioning["primed_tokens"] = int(runtime.reference["codes"].shape[-1])
                    conditioning["cache_hit"] = runtime.cache_hit
            if not samples and not (cancelled and cancelled.is_set()):
                raise ValueError("本次合成没有生成声音，请检查参考录音与文字")
        finally:
            if tempo:
                tempo.close()
            self.last_tts = time.monotonic()
        return dict(policy=POLICY, seed=seed, **onset.metrics(),
                    voice_adapter_sha256=getattr(model,'_vd_voice_adapter_sha256',None),
                    voice_adapter_voice_id=getattr(model,'_vd_voice_adapter_voice_id',None),
                    load_ms=round(load_ms, 2),
                    reference_plan_ms=round(planning_ms, 2),
                    timings={k: round(v, 2) if isinstance(v, (int, float)) else v
                             for k, v in runtime.timings.items()} if runtime else {},
                    reference_source=runtime.reference_source if runtime else "upstream",
                    codes_sha256=runtime.codes_digest if runtime else None,
                    prompt_cache_hit=runtime.prompt_hit if runtime else False,
                    kv_workspace_reused=runtime.workspace_reused if runtime else False,
                    reference_cache_hit=conditioning.get("cache_hit", False),
                    reference_conditioned=conditioning.get("primed_tokens", 0) > 0,
                    reference_tokens=conditioning.get("primed_tokens", 0),
                    samples=samples, chunks=chunks, peak=peak,
                    rms=float(np.sqrt(energy / max(samples, 1))), chunk_rms_db=chunk_levels)


models = Models()


def context_hint(context):
    if not isinstance(context, dict):
        return ""
    words = context.get("hotwords", [])
    if not isinstance(words, list): words = []
    recent = context.get("recent", [])
    if not isinstance(recent, list): recent = []
    before = context.get("before_text", "")
    if not isinstance(before, str): before = ""
    # Application/window names describe the destination, not the sound. Never
    # prime the acoustic decoder to recite those metadata fields as speech.
    parts = [" ".join(w.strip()[:80] for w in words[:100] if isinstance(w,str) and w.strip()),
             before[-200:],
             " ".join(x for x in recent[:3] if isinstance(x,str))]
    return " ".join(p for p in parts if p).strip()[:300]
