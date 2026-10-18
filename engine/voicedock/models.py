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
]
AUXILIARY = {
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
INTERACTIVE = threading.Event()


async def compute(fn, *args):
    return await asyncio.get_running_loop().run_in_executor(EXECUTOR, fn, *args)


class Models:
    def __init__(self):
        self.loaded = {}
        self.paths = {}
        self.states = {}
        self.active_asr = "asr-standard"
        self.active_tts = "tts-standard"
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
                )
            )
        return out

    def download(self, mid):
        from huggingface_hub import snapshot_download

        self.states[mid] = "downloading"
        try:
            if mid in AUXILIARY:
                import urllib.request

                name, url = AUXILIARY[mid]
                path = ROOT / "models" / "auxiliary" / name
                path.parent.mkdir(exist_ok=True)
                partial = path.with_suffix(".partial")
                urllib.request.urlretrieve(url, partial)
                partial.replace(path)
                self.paths[mid] = str(path)
            else:
                self.paths[mid] = snapshot_download(self.entry(mid)["repo"])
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
            if entry["role"] in ["asr", "aligner"]:
                from mlx_audio.stt.utils import load_model

                if entry["role"] == "asr":
                    self.active_asr = mid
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
        self.load(self.active_asr)
        model = self.loaded[self.active_asr]
        kwargs = dict(max_tokens=512)
        context = context or {}
        if isinstance(context, dict):
            kwargs["hotwords"] = context.get("hotwords", [])
            kwargs["system_prompt"] = str(context.get("before_text", ""))[-300:] or None
        result = model.generate(audio, **kwargs)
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
        if "speed" in parameters:
            args["speed"] = speed
        for result in model.generate(**args):
            if cancelled and cancelled.is_set():
                break
            audio = np.asarray(result.audio, dtype=np.float32).reshape(-1)
            output(audio, int(getattr(result, "sample_rate", 24000)))
        self.last_tts = time.monotonic()


models = Models()
