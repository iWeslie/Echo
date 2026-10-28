"""Compare uncached video preparation, using an isolated project and read-only input.

The legacy branch retains the exact pre-optimization commands. Neither branch
starts speech analysis, OCR, voice training, or changes the user's project.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--variant", choices=["legacy", "current"], required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    os.environ.update(VOICEDOCK_DATA=str(args.output / "data"),
                      VOICEDOCK_FFMPEG=str(ROOT / "Build/ffmpeg-runtime/bin/ffmpeg"),
                      VOICEDOCK_FFPROBE=str(ROOT / "Build/ffmpeg-runtime/bin/ffprobe"))
    sys.path.insert(0, str(ROOT / "Engine"))
    from voicedock import store, studio, video_studio as video, waveform
    report = dict(variant=args.variant, source=str(args.source.resolve()),
                  started_at=store.now(), phases={})

    def save():
        (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))

    def timed(name, fn):
        start = time.perf_counter()
        result = fn()
        report["phases"][name] = time.perf_counter() - start
        save()
        print(json.dumps({name: report["phases"][name]}), flush=True)
        return result

    pid = store.create_project("Isolated video import benchmark")["id"]
    start = time.perf_counter()
    item = timed("probe", lambda: studio.add_media(pid, str(args.source)))
    mid = item["id"]
    folder = store.ROOT / "projects" / pid / "media" / mid
    report.update(project_id=pid, media_id=mid, folder=str(folder),
                  duration_s=float(item["data"]["format"]["duration"]),
                  source_fingerprint=item["data"]["fingerprint"])
    studio._LOCAL.job = dict(log=[], cancel=False)
    if args.variant == "legacy":
        info = item["data"]
        def audio():
            studio.run([studio.FFMPEG, "-y", "-v", "error", "-i", str(args.source),
                        "-map", f"0:a:{info.get('audio_stream', 0)}", "-vn", "-ac", "1", "-ar", "16000", str(folder / "analysis.partial.flac"),
                        "-map", f"0:a:{info.get('audio_stream', 0)}", "-vn", "-ac", "1", "-ar", "44100", str(folder / "master.partial.wav")])
            (folder / "analysis.partial.flac").replace(folder / "analysis.flac")
            (folder / "master.partial.wav").replace(folder / "master.wav")
        def proxy():
            studio.run([studio.FFMPEG, "-y", "-v", "error", "-i", str(args.source),
                        "-map", "0:v:0", "-map", f"0:a:{info.get('audio_stream', 0)}",
                        "-vf", "scale=-2:480", "-c:v", "h264_videotoolbox", "-b:v", "1000k", "-c:a", "aac", str(folder / "proxy.partial.mp4")])
            (folder / "proxy.partial.mp4").replace(folder / "proxy.mp4")
        timed("audio", audio)
        timed("preview", proxy)
        timed("waveform", lambda: waveform.build(folder))
    else:
        timed("prepare", lambda: video.prepare(pid, mid, studio._LOCAL.job))
        report["preparation"] = json.loads((folder / "preparation.json").read_text())
    report.update(total_s=time.perf_counter() - start, completed_at=store.now(),
                  analysis_sha256=hashlib.sha256((folder / "analysis.flac").read_bytes()).hexdigest(),
                  derived_bytes=sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()),
                  status=video.status(pid, mid))
    save()
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
