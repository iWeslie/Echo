"""Install a Breeze adapter trained on Build/TestData into another data root (e.g. Assets) in one step.

Copies, byte for byte, the voice's confirmed-material record and archived clips the adapter
was trained on (verified against the adapter manifest's material_sha256), then publishes the
adapter through the engine's own `breeze_training.install`, which re-checks the model
revision, reference recording, source review digest, material digest and weights before
switching the voice's `breeze_fine_tune` (the previous adapter folder is kept). Nothing
is installed if any check fails. Quit the app first.

  Engine/.venv/bin/python Tools/install_breeze_adapter.py --data Assets \\
      --training Build/TestData/voices/voice_8aac2ca47ee940c0/breeze/runs/<run>/training
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]


def main(args):
    target = args.data.resolve()
    training = args.training.resolve()
    manifest = json.loads((training / 'manifest.json').read_text())
    vid = manifest['voice_id']
    source_voice = training.parents[3] if training.parent.parent.name == 'runs' else None
    os.environ['VOICEDOCK_DATA'] = str(target)
    sys.path.insert(0, str(ROOT / 'Engine'))
    from voicedock import confirmed_material as cm
    from voicedock import breeze_training, store
    folder = store.ROOT / 'voices' / vid
    if manifest.get('material_sha256'):
        origin = args.material_from.resolve() if args.material_from else source_voice
        if origin is None:
            raise SystemExit('pass --material-from <source voice folder>')
        record = cm.load(origin)
        if cm.digest(record) != manifest['material_sha256']:
            raise SystemExit('source confirmed-material.json does not match the adapter manifest')
        existing = cm.load(folder)
        if existing is not None and cm.digest(existing) != manifest['material_sha256']:
            raise SystemExit(f'{folder / cm.RECORD} differs from the trained record; move it to the Trash first')
        (folder / cm.FOLDER).mkdir(exist_ok=True)
        for item in record['sources']:
            destination = folder / item['audio']
            if not destination.exists() or hashlib.sha256(destination.read_bytes()).hexdigest() != item['sha256']:
                shutil.copy2(origin / item['audio'], destination)
        if existing is None:
            shutil.copy2(origin / cm.RECORD, folder / cm.RECORD)
        cm.validate(cm.load(folder), folder, vid, record['reference_sha256'])
    result = breeze_training.install(vid, training)
    print(json.dumps(dict(data=str(target), voice_id=vid, breeze_fine_tune=result,
                          material_sha256=manifest.get('material_sha256')), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--training', type=Path, required=True, help='breeze/runs/<run>/training folder')
    parser.add_argument('--material-from', type=Path, help='voice folder holding the trained confirmed-material record')
    main(parser.parse_args())
