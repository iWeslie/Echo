"""Opt-in actual local clone test. Does not change voice records or preferences.

engine/.venv/bin/python tools/tts_readout_acceptance.py --voice-id voice_...
Outputs PCM WAVs, exact-repeat checks, audio-health and timing measurements.
Requires local MLX models and a Metal-capable session; no network downloads.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Engine"))
os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1")

SHORT = "构建13，已解锁。我们先检查声音的稳定性，再核对每一句的停顿。确认没有问题之后，就可以继续下一项测试。"
LONG = "你好，今天我们来确认这段声音是否稳定。首先检查开头的音色，然后仔细听一听中间的停顿。构建十三，已解锁。这个编号需要连着读，后面的状态需要稍作停顿。现在请注意，接下来的内容非常重要！我们要保留自然的高低起伏，也要保证每一个字都清晰。最后，再检查这一长段话的后半部分，确认声音没有变低沉，没有沙哑，也没有漏掉最后一句。全部检查结束，我们就可以继续下一步了。"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voice-id", required=True)
    parser.add_argument("--reference-index", type=int, default=0)
    parser.add_argument("--model", choices=["tts-light", "tts-standard", "tts-quality"], default="tts-quality")
    parser.add_argument("--output", type=Path, default=ROOT / "Artifacts/qa/tts-readout-acceptance")
    parser.add_argument("--transcribe", action="store_true", help="Also run the local ASR as a secondary content check")
    args = parser.parse_args()
    import numpy as np
    import soundfile as sf
    import mlx.core as mx
    from voicedock.models import models
    from voicedock import store
    from voicedock.tts import SpeechSplitter, POLICY
    voice = store.voice(args.voice_id)
    reference = voice["references"][args.reference_index]
    audio = store.ROOT / "voices" / voice["id"] / reference["audio"]
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    models.active_tts = args.model
    mx.set_cache_limit(256 * 1048576)
    result = dict(policy=POLICY, model=args.model, reference_sha256=hashlib.sha256(audio.read_bytes()).hexdigest(),
                  scope="Actual local model and generated audio; does not evaluate subjective emotion or actual speaker output", cases=[])
    try:
        for name, text in [("repeat-a", SHORT), ("repeat-b", SHORT), ("long", LONG)]:
            chunks, metrics, first = [], [], []
            start = time.monotonic()
            def output(wave, rate):
                assert rate == 24000 and np.isfinite(wave).all()
                if not first:
                    first.append((time.monotonic() - start) * 1000)
                chunks.append(wave.copy())
            for phrase in SpeechSplitter().feed(text, final=True):
                metadata = models.synthesize(phrase, audio, reference["text"], output, threading.Event())
                assert metadata["reference_conditioned"] and metadata["reference_tokens"] > 0
                metrics.append(dict(text=phrase, **metadata))
            wave = np.concatenate(chunks)
            sf.write(out / (name + ".wav"), wave, 24000, subtype="PCM_16")
            record = dict(name=name, source_text=text, seconds=len(wave)/24000, first_ms=first[0],
                          elapsed_s=time.monotonic()-start, float_sha256=hashlib.sha256(wave.tobytes()).hexdigest(), phrases=metrics)
            result["cases"].append(record)
            (out / "acceptance.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
            print(name, round(record["seconds"], 2), "seconds generated", flush=True)
        result["exact_repeat_match"] = result["cases"][0]["float_sha256"] == result["cases"][1]["float_sha256"]
        assert result["exact_repeat_match"]
        models.unload(args.model)
        if args.transcribe:
            from scipy.signal import resample_poly
            for row in result["cases"][::2]:
                wave, rate = sf.read(out / (row["name"] + ".wav"))
                row["asr_transcript"] = models.transcribe(resample_poly(wave, 16000, rate).astype(np.float32))
        result["passed"] = True
    finally:
        for key in list(models.loaded):
            models.unload(key)
        (out / "acceptance.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
