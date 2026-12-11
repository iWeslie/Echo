"""Re-bind a voice's training records to its new (assembled) reference recording.

source-review.json (the user's exclusions and target-role confirmations) and
confirmed-material.json (the user-confirmed extra clips) are bound to the reference's
SHA256, so training refuses to start after the reference changes. When the user
replaces the reference on purpose, this carries both records over unchanged except for
`reference_sha256`, appending the old value to `reference_history` (with time and
reason) and keeping a .before-rebind copy. It also fills in each references[0]
`sources.clips[].material_id` and `sources.gap_s`, then checks the result with
assembled_reference.binding, so the reference's provenance is proven before training.

  Engine/.venv/bin/python Tools/reference_rebind.py --data Build/TestData --reason "..."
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
    parser.add_argument('--voice-id', default='voice_8aac2ca47ee940c0')
    parser.add_argument('--gap', type=float, default=.4, help='silence between assembled clips (s)')
    parser.add_argument('--reason', required=True)
    args = parser.parse_args()
    os.environ['VOICEDOCK_DATA'] = str(args.data.resolve())
    sys.path.insert(0, str(ROOT / 'Engine'))
    from voicedock import store, confirmed_material, assembled_reference
    from voicedock.voice_training_data import review_exclusions, review_confirmations
    voice = store.voice(args.voice_id)
    folder = store.ROOT / 'voices' / voice['id']
    reference = voice['references'][0]
    new_sha = hashlib.sha256((folder / reference['audio']).read_bytes()).hexdigest()
    stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
    changed = {}
    for name in ('source-review.json', confirmed_material.RECORD):
        path = folder / name
        if not path.exists():
            continue
        record = json.loads(path.read_text())
        if record.get('reference_sha256') == new_sha:
            changed[name] = 'already bound'
            continue
        backup = path.with_name(path.name + '.before-rebind')
        if not backup.exists():
            shutil.copy2(path, backup)
        record.setdefault('reference_history', []).append(dict(
            reference_sha256=record.get('reference_sha256'), replaced_at=stamp, reason=args.reason,
            new_reference_sha256=new_sha, new_reference_audio=reference['audio']))
        record['reference_sha256'] = new_sha
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2))
        changed[name] = 'rebound'
    sources = reference.get('sources')
    if sources and sources.get('clips'):
        material = confirmed_material.load(folder)
        if material is None:
            raise SystemExit('assembled reference needs confirmed-material.json (Tools/import_confirmed_material.py)')
        by_stem = {s['id'].split(':', 1)[-1]: s for s in material['sources']}
        for clip in sources['clips']:
            stem = Path(clip['file']).stem
            source = by_stem.get(stem)
            if source is None:
                raise SystemExit(f'{clip["file"]} is not in the confirmed material')
            clip['material_id'] = source['id']
        sources['gap_s'] = args.gap
        (folder / 'voice.json').write_text(json.dumps(voice, ensure_ascii=False, indent=2))
        store.save_voice(voice)
        result = assembled_reference.binding(voice, folder)
    else:
        result = None
    review = json.loads((folder / 'source-review.json').read_text())
    pid = (voice.get('source') or {}).get('project_id')
    review_exclusions(review, voice['id'], pid, new_sha)
    confirmations = review_confirmations(review, voice['id'], pid, new_sha)
    print(json.dumps(dict(data=str(store.ROOT), reference=reference['audio'], reference_sha256=new_sha, records=changed,
                          binding=result, exclusions=len(review['excluded_sources']),
                          confirmations=None if confirmations is None else len(confirmations)), ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
