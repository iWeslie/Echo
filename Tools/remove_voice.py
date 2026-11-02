"""Remove one voice from a data root without deleting anything: folder and DB row go to the Trash.

Used to retire the old `weslie` (voice_a52c36d55dfd4c54). Before touching anything it checks
that every human exclusion the voice handed down is already copied into the voices that
reference it (`inherited_exclusions_from_voice` in their source-review.json), so their
adapters keep validating. It then saves a provenance copy of the old review next to each
inheriting voice (this does not change their digest-bound source-review.json), backs up
history.sqlite into the Trash folder, moves the voice folder there, deletes the DB row,
and re-validates the inheriting voices' Breeze and Qwen adapters.

Quit the app (and any engine using this data root) first.
  Engine/.venv/bin/python Tools/remove_voice.py --data Assets --voice-id voice_a52c36d55dfd4c54
"""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]


def main(args):
    data = args.data.resolve()
    os.environ['VOICEDOCK_DATA'] = str(data)
    sys.path.insert(0, str(ROOT / 'Engine'))
    voices = data / 'voices'
    old = voices / args.voice_id
    if not old.is_dir():
        raise SystemExit(f'{old} does not exist')
    key = lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False)
    old_review = json.loads((old / 'source-review.json').read_text()) if (old / 'source-review.json').exists() else {}
    heirs = []
    for folder in voices.iterdir():
        review_file = folder / 'source-review.json'
        if folder == old or not review_file.exists():
            continue
        review = json.loads(review_file.read_text())
        if review.get('inherited_exclusions_from_voice') == args.voice_id:
            missing = {key(x) for x in old_review.get('excluded_sources', [])} - {key(x) for x in review.get('excluded_sources', [])}
            if missing:
                raise SystemExit(f'{folder.name} does not yet contain {len(missing)} inherited exclusions; not removing')
            heirs.append((folder, hashlib.sha256(review_file.read_bytes()).hexdigest()))
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    trash = Path.home() / '.Trash' / f'VoiceDock-{data.name}-{args.voice_id}-{stamp}'
    trash.mkdir(parents=True)
    for folder, _ in heirs:
        provenance = folder / f'inherited-review-{args.voice_id}.json'
        if not provenance.exists() and old_review:
            shutil.copy2(old / 'source-review.json', provenance)
    shutil.copy2(data / 'history.sqlite', trash / 'history.sqlite.before')
    db = sqlite3.connect(data / 'history.sqlite')
    row = db.execute('SELECT data FROM voices WHERE id=?', (args.voice_id,)).fetchone()
    if row:
        (trash / 'voices-row.json').write_text(row[0])
    shutil.move(str(old), str(trash / args.voice_id))
    db.execute('DELETE FROM voices WHERE id=?', (args.voice_id,))
    db.commit()
    check = db.execute('PRAGMA quick_check').fetchone()[0]
    remaining = [r[0] for r in db.execute('SELECT id FROM voices')]
    db.close()
    from voicedock import store, breeze_lora, voice_lora
    from voicedock.models import models
    adapters = {}
    for folder, before in heirs:
        voice = store.voice(folder.name)
        ref = folder / voice['references'][0]['audio']
        result = dict(review_unchanged=hashlib.sha256((folder / 'source-review.json').read_bytes()).hexdigest() == before)
        if voice.get('breeze_fine_tune'):
            result['breeze'] = breeze_lora.configuration(ref, voice['references'][0]['text'])['sha256']
        if voice.get('fine_tune'):
            model = voice['fine_tune'].get('base_model', 'tts-quality')
            result['qwen'] = voice_lora.configuration(ref, voice['references'][0]['text'], model,
                                                      models.entry(model).get('revision'))['sha256']
        adapters[folder.name] = result
    report = dict(removed=args.voice_id, data=str(data), trash=str(trash), db_quick_check=check,
                  voices_left=remaining, heirs=adapters)
    (trash / 'removal-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--voice-id', required=True)
    main(parser.parse_args())
