"""Silently render the emotion × filler list as a grid listening-review run.

Reads VoiceDock/Resources/BreezeFillers.json (the same list the 高级试听 panel shows),
starts a disposable source engine on Build/TestData, loads Breeze, and synthesizes every line
(1–3 s each) for each seed with the voice's Breeze adapter, emotion preset and the group's
instruction. Clips are written back to back (0.3 s apart) into one audio.wav with a run.json
whose `source` is "grid", so the 听感复核 page opens it as a grid of capsules grouped by
emotion. Nothing is played. Afterwards Tools/voice_metrics.py scores each clip (speaker
similarity to the 167-clip centroid, ASR transcript), saved as metrics.json beside the run.

  Engine/.venv/bin/python Tools/breeze_filler_generate.py --seeds 42 7
"""
import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Tools'))
from qwen_stream_bench import Engine, RATE, STATION  # noqa: E402

FILLERS = ROOT / 'VoiceDock/Resources/BreezeFillers.json'
GAP = 0.3
QA = ROOT / 'Artifacts/qa/breeze-fillers-2026-11'


def trim(audio, keep=0.15, floor_dbfs=-50.0, text=''):
    """Drop silence beyond `keep` seconds at either end (20 ms RMS frames under floor_dbfs).

    Only silent edges are removed, so the grid plays what the app would play: noise and
    pauses inside the clip are the engine's job (SilenceCap), not this tool's. `text` is
    accepted for callers and unused.
    """
    import numpy as np
    x = np.frombuffer(audio, dtype='<i2').astype(np.float32) / 32768
    frame = RATE // 50
    count = len(x) // frame
    if count == 0:
        return audio, 0.0, 0.0
    rms = np.sqrt(np.mean(x[:count * frame].reshape(count, frame) ** 2, axis=1) + 1e-12)
    loud = np.flatnonzero(20 * np.log10(rms) > floor_dbfs)
    if len(loud) == 0:
        return audio, 0.0, 0.0
    start = max(0, loud[0] * frame - round(keep * RATE))
    end = min(len(x), (loud[-1] + 1) * frame + round(keep * RATE))
    return audio[start * 2:end * 2], start / RATE, (len(x) - end) / RATE


def retrim(folder):
    """Rebuild an existing grid run with trimmed clips (same order, labels and marks keys)."""
    record = json.loads((folder / 'run.json').read_text())
    with wave.open(str(folder / 'audio.wav'), 'rb') as file:
        pcm = file.readframes(file.getnframes())
    out, silence = bytearray(), b'\x00\x00' * round(GAP * RATE)
    for sentence in record['sentences']:
        clip = pcm[round(sentence['start'] * RATE) * 2:round(sentence['end'] * RATE) * 2]
        clip, head, tail = trim(clip, text=sentence.get('text', ''))
        start = len(out) / 2 / RATE
        out.extend(clip)
        sentence.update(start=round(start, 4), end=round(len(out) / 2 / RATE, 4),
                        trimmed_s=[round(head, 3), round(tail, 3)])
        out.extend(silence)
    with wave.open(str(folder / 'audio.wav'), 'wb') as file:
        file.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        file.writeframes(bytes(out))
    record['trimmed'] = dict(keep_s=0.15, floor_dbfs=-50)
    (folder / 'run.json').write_text(json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True))
    return record


async def run(args):
    spec = json.loads(FILLERS.read_text())
    groups = [g for g in spec['groups'] if not args.group or g['id'] in args.group]
    stamp = datetime.now()
    rid = 'review_' + stamp.strftime('%Y%m%d-%H%M%S') + '_fillers'
    folder = (args.output or args.data / 'voice-reviews') / rid
    folder.mkdir(parents=True, exist_ok=False)
    QA.mkdir(parents=True, exist_ok=True)
    pcm, sentences, failures = bytearray(), [], []
    silence = b'\x00\x00' * round(GAP * RATE)
    async with Engine(args.data, QA / (rid + '-engine.log')) as engine:
        await engine.use_tts('tts-breeze')
        voice = next(v for v in (await engine.client.get(engine.url + '/v1/voices')).raise_for_status().json()
                     if v['id'] == args.voice_id)
        base = dict(mode='direction', seed=args.seeds[0], use_adapter=True, max_audio_seconds=8)
        await engine.post('/v1/tts/prepare', voice_id=voice['id'], preview_text='嗯，我想想。', breeze=base)
        for group in groups:
            instruction = ' '.join(x for x in (group['instruction'], spec['filler_hint']) if x)
            for line in group['lines']:
                for seed in args.seeds:
                    options = dict(base, emotion=group['emotion'], instruction=instruction, seed=seed)
                    try:
                        audio, packets, spans, events, elapsed = await engine.stream(voice['id'], line['text'], breeze=options)
                    except RuntimeError as error:
                        failures.append(dict(group=group['id'], text=line['text'], seed=seed, error=str(error)))
                        continue
                    raw_seconds = len(audio) / 2 / RATE
                    audio, head, tail = trim(audio, text=line['text'])
                    start = len(pcm) / 2 / RATE
                    pcm.extend(audio)
                    end = len(pcm) / 2 / RATE
                    pcm.extend(silence)
                    sentences.append(dict(index=len(sentences), text=line['text'], start=round(start, 4), end=round(end, 4),
                                          group=group['id'], label=line['text'].rstrip('。！？!?') + (f' ·{args.seeds.index(seed) + 1}' if len(args.seeds) > 1 else ''),
                                          filler=line['filler'],
                                          seed=seed, emotion=group['emotion'], instruction=instruction,
                                          raw_seconds=round(raw_seconds, 3), trimmed_s=[round(head, 3), round(tail, 3)]))
                    print(json.dumps(dict(group=group['id'], text=line['text'], seed=seed, seconds=round(end - start, 2),
                                          elapsed=round(elapsed, 2)), ensure_ascii=False), flush=True)
    with wave.open(str(folder / 'audio.wav'), 'wb') as file:
        file.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        file.writeframes(bytes(pcm))
    adapter = (voice.get('breeze_fine_tune') or {}).get('sha256')
    record = dict(trimmed=dict(keep_s=0.15, floor_dbfs=-50), id=rid, title='语气词 · 情绪网格', preset='fillers', voice_id=voice['id'], voice_name=voice['name'],
                  model='tts-breeze', seed=args.seeds[0], created_at=stamp.astimezone(timezone.utc).isoformat(timespec='seconds'),
                  sample_rate=RATE, audio='audio.wav', source='grid', sentences=sentences,
                  groups=[dict(id=g['id'], name=g['name']) for g in groups],
                  breeze_adapter_sha256=adapter, seeds=args.seeds)
    (folder / 'run.json').write_text(json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True))
    items = [dict(id=str(s['index']), group=s['group'], audio=str(folder / 'audio.wav'), start=s['start'], end=s['end'],
                  text=s['text']) for s in sentences]
    (QA / (rid + '-metrics-input.json')).write_text(json.dumps(
        dict(reference=None, centroid=str(args.centroid), items=items), ensure_ascii=False))
    summary = dict(id=rid, folder=str(folder), clips=len(sentences), failures=failures,
                   seconds=[round(s['end'] - s['start'], 2) for s in sentences])
    print(json.dumps(summary, ensure_ascii=False))
    return folder, rid


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', type=Path, default=ROOT / 'Build/TestData')
    parser.add_argument('--output', type=Path, help='parent folder for the run (default <data>/voice-reviews)')
    parser.add_argument('--voice-id', default='voice_8aac2ca47ee940c0')
    parser.add_argument('--seeds', type=int, nargs='+', default=[42, 7])
    parser.add_argument('--group', action='append', help='only this group id (repeatable)')
    parser.add_argument('--centroid', type=Path, default=STATION)
    parser.add_argument('--retrim', type=Path, help='only trim the silent edges of an existing grid run folder')
    args = parser.parse_args()
    if args.retrim:
        record = retrim(args.retrim)
        print(json.dumps([round(s['end'] - s['start'], 2) for s in record['sentences']]))
        raise SystemExit
    folder, rid = asyncio.run(run(args))
    # Metrics files stay outside the run folder: the app owns run.json/audio.wav/marks.json.
    subprocess.run([sys.executable, str(ROOT / 'Tools/voice_metrics.py'), '--data', str(args.data),
                    '--input', str(QA / (rid + '-metrics-input.json')),
                    '--output', str(QA / (rid + '-metrics.json'))], check=True)
