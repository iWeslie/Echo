"""Import user-confirmed original clips (e.g. weslie2-station-167) as a voice's confirmed material.

Writes voices/<voice>/confirmed-material.json plus an archived copy of each clip under
voices/<voice>/confirmed-material/ in the chosen data root (Build/TestData by default; the
installed data root only when its owner runs this with --data Assets). Every source file is
checked against the SHA256 recorded when the user confirmed it. Nothing else in the voice
(reference, source-review.json, Qwen/Breeze adapters) is modified.

Transcript check: the subtitle text is kept when it agrees with either the collection's
original ASR or a fresh Qwen3-ASR pass. When the two ASR passes agree with each other but
not with the subtitle (a truncated subtitle), the ASR text is used. Otherwise the clip keeps
its subtitle and is listed under `text_unresolved` in the report for listening review;
pass --drop-unresolved to leave those out of training instead.

  Engine/.venv/bin/python Tools/import_confirmed_material.py --asr-cache Artifacts/qa/weslie2-breeze-2026-11/station-asr.json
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
STATION = Path('/Users/iweslie/Documents/Him/Eilik/private/station-tts/samples/weslie2-station-167')


def normalized(text):
    return ''.join(c.casefold() for c in text if c.isalnum())


def clip_path(folder, clip):
    # wav44k/ files are named by clip id (s0000.wav etc. are the 22.05 kHz copies).
    return folder / 'wav44k' / (clip['id'] + '.wav')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def fresh_asr(clips, folder, cache):
    if cache and cache.exists():
        return json.loads(cache.read_text())
    sys.path.insert(0, str(ROOT / 'Tools'))
    from voice_metrics import load16
    from voicedock.models import models
    models.load('asr-standard')
    result = {clip['file']: models.transcribe(load16(clip_path(folder, clip))) for clip in clips}
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    return result


def main(args):
    os.environ['VOICEDOCK_DATA'] = str(args.data.resolve())
    os.environ.setdefault('HF_HUB_OFFLINE', '1')
    sys.path.insert(0, str(ROOT / 'Engine'))
    from voicedock import store
    from voicedock import confirmed_material
    voice = store.voice(args.voice_id)
    folder = store.ROOT / 'voices' / voice['id']
    reference = folder / voice['references'][0]['audio']
    collection = json.loads((args.source / 'clips.json').read_text())
    clips = collection['clips']
    if len(clips) != collection['count']:
        raise SystemExit('clips.json count mismatch')
    for clip in clips:
        if sha(clip_path(args.source, clip)) != clip['sha256_44k']:
            raise SystemExit(f'{clip["file"]}: SHA256 differs from the confirmed file')
    heard = fresh_asr(clips, args.source, args.asr_cache)
    sources, decisions, unresolved = [], [], []
    for clip in clips:
        subtitle, old, new = clip['text'], clip.get('asr', ''), heard[clip['file']]
        if normalized(subtitle) in (normalized(old), normalized(new)):
            text, basis = subtitle, 'subtitle_confirmed_by_asr'
        elif normalized(old) == normalized(new) and normalized(new):
            text, basis = old, 'two_asr_passes_agree_subtitle_differs'
        else:
            text, basis = subtitle, 'unresolved'
            unresolved.append(dict(file=clip['file'], subtitle=subtitle, asr=old, asr_fresh=new))
            if args.drop_unresolved:
                continue
        if basis != 'subtitle_confirmed_by_asr':
            decisions.append(dict(file=clip['file'], subtitle=subtitle, asr=old, asr_fresh=new, used=text, basis=basis))
        name = clip['sha256_44k'][:24] + '.wav'
        sources.append(dict(
            id='station167:' + Path(clip['file']).stem, origin_id=clip['id'], media=clip['media'],
            audio=f'{confirmed_material.FOLDER}/{name}', text=text, text_basis=basis, subtitle=subtitle,
            seconds=clip['seconds'], sha256=clip['sha256_44k'], original_file=clip['file'],
            confirmation_round=clip['reviewed'], **confirmed_material.REQUIRED,
            confirmation_basis='用户在 VoiceDock 原声素材审核中两轮听选保留（2026-10-29）；'
                               '2026-11-02 用户明确要求用这批原声重新训练 weslie2 的 Breeze 适配器'))
    record = dict(schema=1, voice_id=voice['id'], reference_sha256=sha(reference),
                  collection=dict(name=args.source.name, source=collection['source'],
                                  clips_json_sha256=sha(args.source / 'clips.json'),
                                  total_seconds=collection['total_seconds'], count=collection['count']),
                  imported_at=datetime.now(timezone.utc).isoformat(timespec='seconds'), sources=sources)
    report = dict(voice_id=voice['id'], data=str(store.ROOT), sources=len(sources), text_decisions=decisions,
                  text_unresolved=unresolved, dry_run=args.dry_run)
    if not args.dry_run:
        target = folder / confirmed_material.RECORD
        if target.exists():
            raise SystemExit(f'{target} exists; move it to the Trash first if it should be replaced')
        archive = folder / confirmed_material.FOLDER
        archive.mkdir(exist_ok=True)
        for clip in clips:
            destination = archive / (clip['sha256_44k'][:24] + '.wav')
            if not destination.exists():
                shutil.copy2(clip_path(args.source, clip), destination)
        confirmed_material.validate(record, folder, voice['id'], record['reference_sha256'])
        temporary = target.with_suffix('.tmp')
        temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n')
        temporary.replace(target)
        report['record_sha256'] = confirmed_material.digest(record)
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', type=Path, default=ROOT / 'Build/TestData')
    parser.add_argument('--voice-id', default='voice_8aac2ca47ee940c0')
    parser.add_argument('--source', type=Path, default=STATION)
    parser.add_argument('--asr-cache', type=Path, help='reuse/save the fresh ASR pass (JSON)')
    parser.add_argument('--drop-unresolved', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--report', type=Path)
    main(parser.parse_args())
