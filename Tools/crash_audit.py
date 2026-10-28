"""Summarize local VoiceDock macOS crash reports without copying private payloads."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def binary_uuids(app):
    binary = Path(app) / "Contents/MacOS/VoiceDock"
    if not binary.exists():
        return []
    output = subprocess.check_output(["xcrun", "dwarfdump", "--uuid", str(binary)], text=True)
    return [value.lower() for value in re.findall(r"UUID: ([0-9a-f-]+)", output, re.IGNORECASE)]


def summarize(path, installed, candidate):
    text = path.read_text()
    report = json.loads(text.split("\n", 1)[1])
    images = report.get("usedImages", [])
    triggered = next((t for t in report.get("threads", []) if t.get("triggered")), {})
    frames = triggered.get("frames", []) + report.get("lastExceptionBacktrace", [])
    symbols = "\n".join(str(frame.get("symbol", "")) for frame in frames)
    modules = {images[f["imageIndex"]].get("name", "") for f in frames if f.get("imageIndex", -1) in range(len(images))}
    if "CAMetalLayerSetMetalLinkToken" in symbols or "WaveDisplayLoop" in symbols:
        kind = "siri_display_teardown"
    elif "AudioCapture.prepare" in symbols:
        kind = "audio_callback_executor"
    elif "HotkeyService.start" in symbols:
        kind = "hotkey_callback_executor"
    elif "_AVKit_SwiftUI" in modules:
        kind = "video_player_bridge"
    elif "_postWindowNeedsUpdateConstraints" in symbols:
        kind = "window_constraint_cycle"
    else:
        kind = "unclassified"
    uuids = [im.get("uuid", "").lower() for im in images if im.get("name", "").startswith("VoiceDock")]
    return dict(report=path.name, captured_at=report.get("captureTime"),
                exception=report.get("exception", {}).get("type"), category=kind,
                test_process=any(im.get("name") == "VoiceDockTests" for im in images),
                matches_installed_binary=bool(set(uuids) & set(installed)),
                matches_candidate_binary=bool(set(uuids) & set(candidate)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path.home()/"Library/Logs/DiagnosticReports")
    parser.add_argument("--installed", type=Path, default=Path("/Applications/VoiceDock.app"))
    parser.add_argument("--candidate", type=Path, default=ROOT/"Build/VoiceDock.app")
    parser.add_argument("--out", type=Path, default=ROOT/"Artifacts/qa/crash-audit.json")
    args = parser.parse_args()
    installed, candidate = binary_uuids(args.installed), binary_uuids(args.candidate)
    records, failures = [], []
    for path in sorted(args.reports.rglob("VoiceDock*.ips")):
        try:
            records.append(summarize(path, installed, candidate))
        except (OSError, ValueError, KeyError, IndexError) as error:
            failures.append(dict(report=path.name, error=type(error).__name__))
    result = dict(audited_at=datetime.now(timezone.utc).isoformat(),
                  installed_binary_uuids=installed, candidate_binary_uuids=candidate,
                  reports=records, count=len(records), categories=dict(Counter(r["category"] for r in records)),
                  matching_installed_count=sum(r["matches_installed_binary"] for r in records),
                  matching_candidate_count=sum(r["matches_candidate_binary"] for r in records),
                  raw_reports_or_audio_copied=False, failures=failures,
                  limitation="Absence of a matching report does not prove absence of crashes or forced termination.")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n")
    print(json.dumps({k: result[k] for k in ["count", "categories", "matching_installed_count", "matching_candidate_count", "failures"]}))


if __name__ == "__main__":
    main()
