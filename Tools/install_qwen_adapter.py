"""Install a Qwen (tts-quality) voice adapter trained by Tools/tts_voice_dataset_train.py.

Checks the training report (validation improved, no error, frozen bases unchanged,
reference unchanged, reference SHA256 equal to the voice's current references[0]),
moves the voice's current adapter/ folder aside to adapter-previous-<sha12>/ (kept),
writes the new adapter.safetensors + manifest.json (the training report plus
installed fields), switches voice.fine_tune to it and then runs the engine's own
voice_lora.configuration against the current reference. If that refuses, the previous
adapter folder and fine_tune record are restored. Quit the app first.

  Engine/.venv/bin/python Tools/install_qwen_adapter.py --data Build/TestData \\
      --training Artifacts/qa/weslie2-newref-2026-11/qwen-training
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
    parser.add_argument('--training', type=Path, required=True)
    args = parser.parse_args()
    os.environ['VOICEDOCK_DATA'] = str(args.data.resolve())
    sys.path.insert(0, str(ROOT / 'Engine'))
    from voicedock import store
    from voicedock.voice_lora import configuration
    from voicedock.models import models
    report = json.loads((args.training / 'acceptance.json').read_text())
    weights = args.training / 'adapter.safetensors'
    digest = hashlib.sha256(weights.read_bytes()).hexdigest()
    voice = store.voice(report['voice_id'])
    folder = store.ROOT / 'voices' / voice['id']
    reference = voice['references'][0]
    if (report.get('error') or not report.get('validation_improved') or not report.get('frozen_adapted_bases_unchanged')
            or not report.get('reference_unchanged') or report.get('adapter_sha256') != digest
            or report.get('reference_sha256') != hashlib.sha256((folder / reference['audio']).read_bytes()).hexdigest()):
        raise SystemExit('training report does not qualify for installation')
    adapter = folder / 'adapter'
    previous_record = voice.get('fine_tune')
    backup = None
    if adapter.exists():
        old = hashlib.sha256((adapter / 'adapter.safetensors').read_bytes()).hexdigest()[:12]
        backup = folder / f'adapter-previous-{old}'
        if backup.exists():
            raise SystemExit(f'{backup} already exists')
        adapter.rename(backup)
    adapter.mkdir()
    shutil.copyfile(weights, adapter / 'adapter.safetensors')
    stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
    (adapter / 'manifest.json').write_text(json.dumps(dict(report, installed=True, enabled_as_preview_at=stamp,
                                                           human_identity_accepted=False), ensure_ascii=False, indent=2))
    voice['fine_tune'] = dict(enabled=True, status='preview', base_model=report.get('model', 'tts-quality'),
                              sha256=digest, trained_at=stamp, training_clips=report.get('training_clips'),
                              validation_clips=report.get('validation_clips'),
                              reviewed_seconds=report.get('reviewed_seconds'), human_identity_accepted=False)
    voice['mode'] = 'local_lora_preview'
    store.save_voice(voice)
    try:
        configuration(folder / reference['audio'], reference['text'], report.get('model', 'tts-quality'),
                      models.entry(report.get('model', 'tts-quality'))['revision'])
    except Exception:
        shutil.rmtree(adapter)
        if backup is not None:
            backup.rename(adapter)
        voice['fine_tune'] = previous_record
        store.save_voice(voice)
        raise
    (folder / 'voice.json').write_text(json.dumps(voice, ensure_ascii=False, indent=2))
    print(json.dumps(dict(data=str(store.ROOT), fine_tune=voice['fine_tune'],
                          previous_adapter=str(backup) if backup else None), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
