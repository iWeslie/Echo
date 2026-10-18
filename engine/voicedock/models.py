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


class Models:
    def __init__(self):
        self.loaded = {}
        self.paths = {}
        self.states = {}
        self.progress = {}
        self.active_asr = "asr-standard"
        self.active_tts = "tts-standard"
        self.active_llm = "llm-local"
        self.last_tts = time.monotonic()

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
                cache.exists()
                and any(cache.glob("*/config.json"))
                and any(cache.glob("*/*.safetensors"))
            )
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
                if getattr(self, "unit", "") != "B" or "Downloading bytes" not in getattr(self, "desc", ""):
                    return
                data = dict(downloaded_bytes=int(self.n), total_bytes=int(self.total or 0))
                owner.progress[mid] = data
                if progress:
                    progress(data)

        self.states[mid] = "downloading"
        try:
            if mid in AUXILIARY:
                import urllib.request

                name, url = AUXILIARY[mid]
                path = ROOT / "models" / "auxiliary" / name
                path.parent.mkdir(exist_ok=True)
                partial = path.with_suffix(".partial")
                def report(block, size, total):
                    data = dict(downloaded_bytes=min(block*size, total) if total > 0 else block*size, total_bytes=max(0, total))
                    self.progress[mid] = data
                    if progress:
                        progress(data)
                urllib.request.urlretrieve(url, partial, reporthook=report)
                if mid == "overlap":
                    import hashlib
                    if hashlib.sha256(partial.read_bytes()).hexdigest() != "057ee564753071c0b09b5b611648b50ac188d50846bff5f01e9f7bbf1591ea25":
                        raise ValueError("重叠检测模型校验失败，请重新下载")
                partial.replace(path)
                self.paths[mid] = str(path)
            else:
                self.paths[mid] = snapshot_download(self.entry(mid)["repo"], tqdm_class=DownloadProgress)
            self.states[mid] = "installed"
        except Exception:
            self.states[mid] = "error"
            raise
        return self.paths[mid]

    def load(self, mid):
        if mid in self.loaded:
            return
        self.states[mid] = "loading"
        try:
            entry = self.entry(mid)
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

            path = self.paths.get(mid) or snapshot_download(
                entry["repo"], local_files_only=True
            )
            self.paths[mid] = str(path)
            if entry["role"] == "asr":
                from mlx_qwen3_asr.load_models import load_model as load_asr

                self.active_asr = mid
                load_model = lambda p: load_asr(p)[0]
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
        self.loaded.pop(mid, None)
        self.states.pop(mid, None)
        gc.collect()
        try:
            import mlx.core as mx

            mx.clear_cache()
        except ImportError:
            pass

    def transcribe(self, audio, context=None):
        from mlx_qwen3_asr import transcribe

        self.load(self.active_asr)
        model = self.loaded[self.active_asr]
        context = context or {}
        hint = context_hint(context)
        result = transcribe(audio, model=model, context=hint, max_new_tokens=512)
        return result.text.strip()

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
        self.load(self.active_tts)
        model = self.loaded[self.active_tts]
        self.last_tts = time.monotonic()
        args = dict(text=text, ref_audio=str(reference), ref_text=ref_text)
        parameters = inspect.signature(model.generate).parameters
        if "stream" in parameters:
            args["stream"] = True
        if "streaming_interval" in parameters:
            args["streaming_interval"] = float(
                os.environ.get("VOICEDOCK_TTS_CHUNK_S", "0.48")
            )
        # Upstream Qwen Base accepts a speed parameter but does not apply it.
        # Apply a stateful pitch-preserving time stretch to streamed output instead.
        tempo = None
        if speed != 1:
            from .tempo import StreamingTempo
            tempo = StreamingTempo(speed, output, cancelled or threading.Event())
        try:
            for result in model.generate(**args):
                if cancelled and cancelled.is_set():
                    break
                audio = np.asarray(result.audio, dtype=np.float32).reshape(-1)
                (tempo.feed if tempo else output)(audio, int(getattr(result, "sample_rate", 24000)))
        finally:
            if tempo:
                tempo.close()
        self.last_tts = time.monotonic()


models = Models()


def context_hint(context):
    if not isinstance(context, dict):
        return str(context)[:300]
    words = context.get("hotwords", [])
    parts = [" ".join(str(w)[:80] for w in words[:100]), str(context.get("app", "")),
             str(context.get("window_title", "")), str(context.get("before_text", ""))[-200:],
             " ".join(str(x) for x in context.get("recent", [])[:3])]
    return " ".join(p for p in parts if p).strip()[:300]
