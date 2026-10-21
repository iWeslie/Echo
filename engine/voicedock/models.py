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
CATALOG = [
    dict(id="separator", name="Mel-Band RoFormer · 人声分离", role="separation", repo="Pragmaticl/music-source-separation-training-model", revision="194fa007221abd441c6cb3022ce3ae7bfb46d6a5", size_gb=1.01),
    dict(
        id="llm-local",
        name="Qwen3 · 4B Instruct · 4bit",
        role="llm",
        repo="mlx-community/Qwen3-4B-Instruct-2507-4bit",
        size_gb=2.3,
    ),
    dict(
        id="asr-standard",
        name="Qwen3 ASR · 1.7B",
        role="asr",
        repo="mlx-community/Qwen3-ASR-1.7B-8bit",
        size_gb=1.9,
    ),
    dict(
        id="asr-light",
        name="Qwen3 ASR · 0.6B",
        role="asr",
        repo="mlx-community/Qwen3-ASR-0.6B-8bit",
        size_gb=0.7,
    ),
    dict(
        id="tts-standard",
        name="Qwen3 TTS · 0.6B",
        role="tts",
        repo="mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit",
        size_gb=1.9,
    ),
    dict(
        id="tts-light",
        name="Qwen3 TTS · 0.6B · 4bit",
        role="tts",
        repo="mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit",
        size_gb=1.2,
    ),
    dict(
        id="tts-quality",
        name="Qwen3 TTS · 1.7B",
        role="tts",
        repo="mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit",
        size_gb=3.0,
    ),
    dict(
        id="aligner",
        name="Qwen3 · 词级对齐",
        role="aligner",
        repo="mlx-community/Qwen3-ForcedAligner-0.6B-8bit",
        size_gb=0.7,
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

AUXILIARY = {
    "overlap": (
        "segmentation-3.0.onnx",
        "https://huggingface.co/onnx-community/pyannote-segmentation-3.0/resolve/733a93b6473d019a773298e08cefa686894b1854/onnx/model.onnx",
    ),
    "vad": (
        "silero_vad.onnx",
        "https://raw.githubusercontent.com/snakers4/silero-vad/master/src/silero_vad/data/silero_vad.onnx",
    ),
    "speaker": (
        "campplus.onnx",
        "https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512/resolve/main/campplus.onnx",
    ),
}
AUXILIARY_SHA256 = {'silero_vad.onnx': '1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3', 'segmentation-3.0.onnx': '057ee564753071c0b09b5b611648b50ac188d50846bff5f01e9f7bbf1591ea25', 'campplus.onnx': 'a6ac6a63997761ae2997373e2ee1c47040854b4b759ea41ec48e4e42df0f4d73'}

EXECUTOR = concurrent.futures.ThreadPoolExecutor(
    max_workers=1, thread_name_prefix="voicedock-metal"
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
            if item['repo'].startswith('mlx-community/'):
                from .downloads import local_path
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
            def update(self, n=1):
                result = super().update(n)
                self.report()
                return result

            def refresh(self, *args, **kwargs):
                result = super().refresh(*args, **kwargs)
                self.report()
                return result

            def report(self):
                if getattr(self, "unit", "") not in ["B", "iB"]:
                    return
                data = dict(downloaded_bytes=int(self.n), total_bytes=int(self.total or 0))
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
                if self.download_source == 'modelscope':
                    from .downloads import snapshot
                    def source_progress(data):
                        self.progress[mid] = data
                        if progress: progress(data)
                    self.paths[mid] = snapshot(ROOT, mid, source_progress)
                else:
                    self.paths[mid] = snapshot_download(self.entry(mid)["repo"], revision=self.entry(mid)["revision"], tqdm_class=DownloadProgress, endpoint=self.download_endpoint, token=False)
            self.states[mid] = "installed"
        except Exception:
            self.states[mid] = "error"
            raise
        return self.paths[mid]

    def load(self, mid):
        if mid in self.loaded:
            return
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

            from .downloads import local_path
            alternative = local_path(ROOT, mid)
            path = self.paths.get(mid) or (str(alternative) if (alternative / '.verified.json').exists() else snapshot_download(
                entry["repo"], revision=entry["revision"], local_files_only=True
            ))
            self.paths[mid] = str(path)
            if entry["role"] == "asr":
                from mlx_qwen3_asr.load_models import load_model as load_asr

                self.active_asr = mid
                from .asr_language import BilingualASRModel
                load_model = lambda p: BilingualASRModel(load_asr(p)[0],p)
            elif entry["role"] == "aligner":
                from mlx_audio.stt.utils import load_model
            elif entry["role"] == "llm":
                from mlx_lm import load as load_model

                self.active_llm = mid
            else:
                from mlx_audio.tts.utils import load_model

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

    def transcribe(self, audio, context=None, deadline=None, cancelled=None):
        from mlx_qwen3_asr import transcribe

        self.load(self.active_asr)
        model = self.loaded[self.active_asr]
        context = context or {}
        hint = context_hint(context)
        from .asr_language import FORCED_LANGUAGE, supported
        from contextlib import nullcontext
        budget = getattr(model, 'decode_budget', None)
        with budget(deadline, cancelled) if budget else nullcontext():
            result = transcribe(audio, model=model, context=hint, language=FORCED_LANGUAGE, max_new_tokens=512)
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

    def synthesize(self, text, reference, ref_text, output, cancelled=None, speed=1.0):
        from .tts import POLICY, readout_seed, reference_stream, repeatable, speech_text
        from contextlib import nullcontext
        import mlx.core as mx

        if cancelled and cancelled.is_set():
            return {}
        if not 0.5 <= speed <= 2:
            raise ValueError("语速须在 0.5–2 倍之间")
        text = speech_text(text)
        if not text:
            raise ValueError("没有可朗读的文字")
        self.load(self.active_tts)
        model = self.loaded[self.active_tts]
        runtime = None
        if getattr(model, "talker", None) is not None:
            from .qwen_stream import QwenStream
            runtime = self.tts_streams.get(self.active_tts)
            if runtime is None:
                runtime = self.tts_streams[self.active_tts] = QwenStream(model, mx)
        self.last_tts = time.monotonic()
        seed = readout_seed(text, reference, ref_text, self.active_tts)
        args = dict(text=text, ref_audio=str(reference), ref_text=ref_text)
        parameters = inspect.signature(model.generate).parameters
        if "stream" in parameters:
            args["stream"] = True
        if "streaming_interval" in parameters:
            args["streaming_interval"] = float(
                os.environ.get("VOICEDOCK_TTS_CHUNK_S", "0.48")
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
            with repeatable(mx, seed), context as conditioning:
                if runtime:
                    generator = runtime.generate(text, reference, ref_text, args.get("lang_code", "auto"), cancelled)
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
        return dict(policy=POLICY, seed=seed,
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
