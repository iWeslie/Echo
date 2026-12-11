"""Silent reproduction of Breeze "超长音" (held syllables, long silent tails).

Streams the 4 review presets plus a set of “原来是这样” / filler sentences through a
disposable source engine on --data (the app's /v1/tts/stream path: continuous lanes,
original 8-bit weights, all 16 codebooks) for every seed, writes one WAV per
preset/seed with sentence spans, then runs Tools/breeze_long_detect.py.
Environment variables (e.g. VOICEDOCK_BREEZE_HOLD_GUARD=0) pass through to the
engine, so the same command compares fixes on identical sentences.

  Engine/.venv/bin/python Tools/breeze_long_eval.py --label before --output Artifacts/qa/breeze-long-2026-11/runs/before
  ... --metrics   also scores CAM++ similarity / ASR errors with Tools/voice_metrics.py
"""
import argparse
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Tools'))
from qwen_stream_bench import Engine, SCRIPTS, STATION, write_wav  # noqa: E402
import breeze_long_detect as detect  # noqa: E402

# Probe-only (never used by the app): record every sentence's 16-codebook frames in
# creation order, which is sentence order, to <output>/codes.jsonl.
DUMP = '''
import itertools, json as _json, voicedock.codec_pipeline as _CP
_Base, _count, _path = _CP.CodecPipeline, itertools.count(), {path!r}
class _Recording(_Base):
    def __init__(self, *a, **k):
        super().__init__(*a, **k); self._vd_codes, self._vd_n = [], next(_count)
    def submit(self, packet):
        self._vd_codes += packet.reshape(16, -1).T.tolist(); return super().submit(packet)
    def finish(self, *a, **k):
        if self._vd_codes:
            with open(_path, 'a') as f: f.write(_json.dumps(dict(n=self._vd_n, codes=self._vd_codes)) + chr(10))
        return super().finish(*a, **k)
_CP.CodecPipeline = _Recording
'''

YUANLAI = dict(id='yuanlai', sentences=[
    '嗯，我想想……哈哈，原来是这样！那我们就按这个来吧。',
    '原来是这样。',
    '啊？原来是这样啊！',
    '哦，原来是这样，我还以为你忘了呢。',
    '原来是这样，那我就放心了。',
    '嗯……原来是这样啊。',
    '原来如此，难怪他一直不说话。',
    '哇，原来是这样做的！',
])


async def run(args):
    scripts = [s for s in json.loads(SCRIPTS.read_text()) if not args.presets or s['id'] in args.presets]
    if not args.presets or 'yuanlai' in args.presets:
        scripts.append(YUANLAI)
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    items, cases = [], []
    prelude = DUMP.format(path=str((out / 'codes.jsonl').resolve())) if args.dump_codes else ''
    async with Engine(args.data, out / 'engine-stderr.log', prelude) as engine:
        await engine.use_tts('tts-breeze')
        voice = next(v for v in (await engine.client.get(engine.url + '/v1/voices')).raise_for_status().json()
                     if v['id'] == args.voice_id)
        reference = args.data.resolve() / 'voices' / voice['id'] / voice['references'][0]['audio']
        options = dict(mode='direction', emotion='reference', use_adapter=True, seed=args.seeds[0])
        if args.emotion:
            options['emotion'] = args.emotion
        if args.repetition_penalty is not None:
            options['repetition_penalty'] = args.repetition_penalty
        await engine.post('/v1/tts/prepare', voice_id=voice['id'], preview_text=scripts[0]['sentences'][0], breeze=options)
        for seed in args.seeds:
            for script in scripts:
                began = time.monotonic()
                if args.single:
                    # Each sentence on its own stream (scalar path, as typing one sentence).
                    pcm, packets, spans, events, elapsed = bytearray(), [], [], [], 0.0
                    for sentence in script['sentences']:
                        part, more, parts, ev, took = await engine.stream(
                            voice['id'], sentence, breeze=dict(options, seed=seed))
                        offset = len(pcm) / 48000
                        spans += [dict(x, start=x['start'] + offset, end=x['end'] + offset) for x in parts]
                        pcm += part; packets += more; events += ev; elapsed += took
                    pcm = bytes(pcm)
                else:
                    pcm, packets, spans, events, elapsed = await engine.stream(
                        voice['id'], ''.join(script['sentences']), breeze=dict(options, seed=seed))
                name = f'{script["id"]}-seed{seed}'
                write_wav(out / f'{name}.wav', pcm)
                duration = len(pcm) / 48000
                done = [e for e in events if e['type'] == 'segment_done']
                case = dict(name=name, seed=seed, preset=script['id'], duration_s=round(duration, 2),
                            elapsed_s=round(elapsed, 2), rtf=round(elapsed / max(duration, .001), 3),
                            sentences=len(spans), expected=len(script['sentences']),
                            guard=[x.get('hold_guard') for e in done for x in ((e.get('synthesis') or {}).get('sentences') or [e.get('synthesis') or {}])][-len(spans):])
                cases.append(case)
                print(json.dumps({k: v for k, v in case.items() if k != 'guard'}, ensure_ascii=False), flush=True)
                for index, span in enumerate(spans):
                    items.append(dict(id=f'{name}#{index}', group=script['id'], seed=seed, audio=str(out / f'{name}.wav'),
                                      start=span['start'], end=span['end'], text=span['text']))
        voice_record = dict(breeze_fine_tune=voice.get('breeze_fine_tune'))
    (out / 'stream.json').write_text(json.dumps(dict(label=args.label, data=str(args.data.resolve()),
        voice_id=args.voice_id, seeds=args.seeds, repetition_penalty=args.repetition_penalty,
        env={k: v for k, v in __import__('os').environ.items() if k.startswith('VOICEDOCK_BREEZE')},
        **voice_record, cases=cases), ensure_ascii=False, indent=2))
    (out / 'metrics-input.json').write_text(json.dumps(
        dict(reference=str(reference), centroid=str(args.centroid), items=items), ensure_ascii=False, indent=2))


def score(args):
    items = json.loads((args.output / 'metrics-input.json').read_text())['items']
    results = []
    for item in items:
        wave, rate = detect.load(item['audio'], item['start'], item['end'])
        results.append(dict(id=item['id'], group=item['group'], seed=item['seed'], text=item['text'],
                            **detect.analyze(wave, rate, item['text'])))
    report = dict(summary=detect.summarize(results),
                  groups={g: detect.summarize([r for r in results if r['group'] == g])
                          for g in dict.fromkeys(r['group'] for r in results)},
                  items=results)
    (args.output / 'long.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report['summary'], ensure_ascii=False))
    for r in results:
        if r['flags']:
            print(' ', r['id'], r['flags'], 'held', r['held_s'], '@', r['held_at_s'], 'tail', r['trailing_s'],
                  'speech', r['speech_s'], '/', r['expected_s'], r['text'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', type=Path, default=ROOT / 'Build/TestData')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--label', required=True)
    parser.add_argument('--voice-id', default='voice_8aac2ca47ee940c0')
    parser.add_argument('--seeds', type=int, nargs='+', default=[42, 7])
    parser.add_argument('--presets', nargs='*', help='subset of preset ids (default: all + yuanlai)')
    parser.add_argument('--centroid', type=Path, default=STATION)
    parser.add_argument('--score-only', action='store_true')
    parser.add_argument('--repetition-penalty', type=float, help='Breeze option (default: engine default 1.0)')
    parser.add_argument('--single', action='store_true', help='one stream per sentence (scalar path)')
    parser.add_argument('--emotion', help='Breeze emotion preset (adds a direction instruction, scalar path)')
    parser.add_argument('--dump-codes', action='store_true', help='probe: save generated codec frames')
    parser.add_argument('--metrics', action='store_true', help='also run voice_metrics.py (CAM++, ASR)')
    args = parser.parse_args()
    if not args.score_only:
        asyncio.run(run(args))
    score(args)
    if args.metrics:
        subprocess.run([sys.executable, str(ROOT / 'Tools/voice_metrics.py'), '--data', str(args.data),
                        '--input', str(args.output / 'metrics-input.json'), '--output', str(args.output / 'metrics.json')],
                       check=True)
