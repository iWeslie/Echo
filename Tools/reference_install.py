"""Add a cleaned copy of a voice's reference recording as a new, labeled reference.

The original stays where it is (and keeps its index, so the Breeze/Qwen fine-tunes
bound to references[0] keep working); the cleaned copy is appended with a display
label and its provenance (source file and SHA256, method, processed span). The
original gets a label too, so the two are told apart in the app. Re-running with
the same file is a no-op. --text/--sources install audio that is not derived from an
existing reference (e.g. confirmed clips joined into one reference); --drop LABEL takes
entries with that label out of the list (files stay on disk).
--make-default also disables both fine-tunes (records kept, `enabled: false`,
`disabled_reason`), because their manifests are bound to the old reference and the
engine refuses to synthesize with a mismatched adapter. --replaces LABEL takes an earlier cleaned copy with that
label out of the list (its audio file stays on disk, its entry is recorded in the new
one's `replaces`). --make-default moves the new copy to index 0 instead, which disables
both fine-tunes until they are retrained on it.

  Engine/.venv/bin/python Tools/reference_install.py --data Assets --voice-id voice_8aac2ca47ee940c0 \
      --audio Artifacts/qa/reference-denoise-2026-11/adaptive-harmonic.wav \
      --label "新版 · 去噪（2026-11-03）" --original-label "旧版 · 原始（1.4–2.5 秒有风声）" \
      --method "..." --span 1.25 2.55
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--audio', type=Path, required=True)
    parser.add_argument('--source-index', type=int, default=0, help='reference the cleaned copy was made from')
    parser.add_argument('--label', required=True)
    parser.add_argument('--original-label')
    parser.add_argument('--method', default='')
    parser.add_argument('--span', type=float, nargs=2, help='seconds that were processed')
    parser.add_argument('--replaces', help='label of an earlier cleaned copy to take out of the list')
    parser.add_argument('--text', help='transcript (default: the source reference text)')
    parser.add_argument('--sources', help='JSON list describing where the audio came from')
    parser.add_argument('--drop', action='append', default=[], help='label of a reference to take out of the list')
    parser.add_argument('--make-default', action='store_true')
    args = parser.parse_args()
    os.environ['VOICEDOCK_DATA'] = str(args.data.resolve())
    sys.path.insert(0, str(ROOT / 'Engine'))
    from voicedock import store
    import soundfile as sf
    voice = store.voice(args.voice_id)
    folder = store.ROOT / 'voices' / voice['id']
    source = voice['references'][args.source_index]
    source_sha = hashlib.sha256((folder / source['audio']).read_bytes()).hexdigest()
    data = args.audio.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    info = sf.info(args.audio)
    if info.samplerate != 24000 or info.channels != 1:
        raise SystemExit('reference must be 24 kHz mono')
    existing = [r for r in voice['references']
                if (folder / r['audio']).exists() and hashlib.sha256((folder / r['audio']).read_bytes()).hexdigest() == sha]
    if existing:
        entry = existing[0]
    else:
        relative = f'ref/{store.uid("reference")}.wav'
        shutil.copy2(args.audio, folder / relative)
        entry = dict(audio=relative, text=args.text or source['text'], emotion=source.get('emotion', 'calm'),
                     duration_s=round(info.frames / info.samplerate, 3), label=args.label)
        stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
        if args.sources:
            entry['sources'] = dict(clips=json.loads(args.sources), method=args.method, sha256=sha, created_at=stamp)
        else:
            entry['derived_from'] = dict(audio=source['audio'], sha256=source_sha, method=args.method,
                                         span_s=args.span, sha256_after=sha, created_at=stamp)
        voice['references'].append(entry)
    entry['label'] = args.label
    if args.replaces:
        old = [r for r in voice['references'] if r is not entry and r.get('label') == args.replaces]
        if old and old[0] is voice['references'][0]:
            raise SystemExit('refusing to drop references[0]; the fine-tunes are bound to it')
        for r in old:
            voice['references'].remove(r)
            entry.setdefault('replaces', []).append(r)
    if args.original_label:
        source['label'] = args.original_label
    for label in args.drop:
        for r in [r for r in voice['references'] if r is not entry and r.get('label') == label]:
            voice['references'].remove(r)
    if args.make_default and voice['references'][0] is not entry:
        voice['references'].remove(entry)
        voice['references'].insert(0, entry)
    if args.make_default:
        for key in ('fine_tune', 'breeze_fine_tune'):
            if voice.get(key) and voice[key].get('enabled'):
                voice[key]['enabled'] = False
                voice[key]['disabled_reason'] = 'reference_changed: retrain on ' + entry['audio']
    (folder / 'voice.json').write_text(json.dumps(voice, ensure_ascii=False, indent=2))
    store.save_voice(voice)
    print(json.dumps([dict(index=i, audio=r['audio'], label=r.get('label'), duration_s=r['duration_s'])
                      for i, r in enumerate(voice['references'])], ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
