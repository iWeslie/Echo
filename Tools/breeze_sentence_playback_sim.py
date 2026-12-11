"""Silent check of 高级试听 playback: live streaming vs. sentence-by-sentence.

Streams texts through a disposable source engine on --data (the app's
/v1/tts/stream path with final=true, as AppState.synthesizeBySentence sends),
records the arrival time of every PCM packet and event, then replays both
playback policies on that timeline (nothing is played):

- live: the previous 高级试听 path (AppState.synthesize + PCMPlaybackSink).
  Playback starts startup_buffer_ms after the first packet (playback_plan, else
  the sink's 600-800 ms); a packet arriving after the audio clock reached it
  is an underrun. Underruns inside a sentence are the audible stutter.
- sentence: SentencePCMGate + AudioPlayback.enqueueSentence. A sentence starts
  at max(previous end, the moment it is complete); it can never stall inside,
  only wait between sentences.

  Engine/.venv/bin/python Tools/breeze_sentence_playback_sim.py --output Artifacts/qa/breeze-sentence-playback-2026-11/sim
"""
import argparse
import asyncio
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Tools'))
from qwen_stream_bench import Engine, SCRIPTS  # noqa: E402

DEFAULT_TEXT = '嗯，我想想……哈哈，原来是这样！那我们就按这个来吧。'


async def record(engine, voice_id, text, breeze):
    """[(t_ms, 'pcm', bytes) | (t_ms, 'event', dict)] with t from the start message."""
    from websockets.asyncio.client import connect
    timeline = []
    async with connect(f'ws://127.0.0.1:{engine.port}/v1/tts/stream', additional_headers=engine.headers,
                       max_size=8 * 1024 * 1024, ping_interval=None) as ws:
        began = time.monotonic()
        await ws.send(json.dumps(dict(type='start', voice_id=voice_id, sample_rate=24000,
                                      split='sentence', speed=1.0, breeze=breeze)))
        await ws.send(json.dumps(dict(type='text', delta=text, final=True)))
        await ws.send(json.dumps(dict(type='end')))
        async for message in ws:
            now = (time.monotonic() - began) * 1000
            if isinstance(message, bytes):
                timeline.append((now, 'pcm', len(message)))
                continue
            event = json.loads(message)
            event.pop('synthesis', None)
            timeline.append((now, 'event', event))
            if event.get('type') in ('done', 'cancelled', 'error'):
                break
    return timeline


def live(timeline):
    """Old path: one audio clock, packets in order; underruns per sentence row."""
    plan = next((e['startup_buffer_ms'] for _, kind, e in timeline
                 if kind == 'event' and e.get('type') == 'playback_plan'), 800.0)
    row, clock, stalls = -1, None, []
    for t, kind, value in timeline:
        if kind == 'event':
            if value.get('type') == 'segment':
                row += 1
            continue
        if clock is None:
            clock = t + plan
            first = clock
        elif t > clock:
            stalls.append(dict(row=max(row, 0), at_ms=round(clock), stall_ms=round(t - clock)))
            clock = t
        clock += value / 48
    inside = [s for s in stalls if s['stall_ms'] >= 20]
    return dict(startup_buffer_ms=plan, first_sound_ms=round(first), end_ms=round(clock),
                stutters=len(inside), stutter_ms=sum(s['stall_ms'] for s in inside),
                rows_with_stutter=sorted({s['row'] for s in inside}), stalls=inside)


def sentence(timeline):
    """New path: release a sentence whole when complete, play back to back."""
    rows, open_row, open_index, pending, released = 0, None, None, 0, []

    def close(t):
        nonlocal open_row, open_index, pending
        if open_row is not None and pending >= 2:
            released.append((t, open_row, pending / 48))
        open_row, open_index, pending = None, None, 0
    for t, kind, value in timeline:
        if kind == 'pcm':
            pending += value
            continue
        kind = value.get('type')
        if kind == 'segment':
            close(t)
            open_row, open_index, rows = rows, value.get('index'), rows + 1
        elif kind == 'segment_done' and open_row is not None and value.get('index') in (None, open_index):
            close(t)
        elif kind == 'done':
            close(t)
    clock, gaps, plays = None, [], []
    for t, row, length in released:
        start = t if clock is None else max(clock, t)
        if clock is not None and start > clock:
            gaps.append(dict(before_row=row, wait_ms=round(start - clock)))
        plays.append(dict(row=row, ready_ms=round(t), start_ms=round(start), length_ms=round(length)))
        clock = start + length
    return dict(first_sound_ms=plays[0]['start_ms'] if plays else None, end_ms=round(clock or 0),
                stutters=0, waits=len(gaps), wait_ms=sum(g['wait_ms'] for g in gaps), gaps=gaps, plays=plays)


async def run(args):
    texts = [dict(id='default', text=DEFAULT_TEXT)]
    for script in json.loads(SCRIPTS.read_text()):
        if not args.presets or script['id'] in args.presets:
            texts.append(dict(id=script['id'], text=''.join(script['sentences'])))
    args.output.mkdir(parents=True, exist_ok=False)
    results = []
    async with Engine(args.data, args.output / 'engine-stderr.log') as engine:
        await engine.use_tts('tts-breeze')
        options = dict(mode=args.mode, emotion=args.emotion, use_adapter=True, seed=args.seed)
        await engine.post('/v1/tts/prepare', voice_id=args.voice_id, preview_text=DEFAULT_TEXT, breeze=options)
        for item in texts:
            timeline = await record(engine, args.voice_id, item['text'], options)
            audio = sum(v for _, k, v in timeline if k == 'pcm') / 48
            result = dict(id=item['id'], sentences=sum(1 for _, k, e in timeline if k == 'event' and e.get('type') == 'segment'),
                          audio_ms=round(audio), generation_ms=round(timeline[-1][0]),
                          rtf=round(timeline[-1][0] / max(audio, 1), 3),
                          live=live(timeline), sentence=sentence(timeline))
            results.append(result)
            (args.output / f'{item["id"]}.timeline.json').write_text(json.dumps(
                [[round(t, 1), k, v] for t, k, v in timeline], ensure_ascii=False))
            print(json.dumps(dict(id=result['id'], rtf=result['rtf'], sentences=result['sentences'],
                                  live_stutters=result['live']['stutters'], live_stutter_ms=result['live']['stutter_ms'],
                                  sentence_waits=result['sentence']['waits'], sentence_wait_ms=result['sentence']['wait_ms'],
                                  first_live=result['live']['first_sound_ms'], first_sentence=result['sentence']['first_sound_ms']),
                             ensure_ascii=False), flush=True)
    (args.output / 'summary.json').write_text(json.dumps(dict(
        data=str(args.data.resolve()), voice_id=args.voice_id, options=options, results=results),
        ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', type=Path, default=ROOT / 'Build/TestData')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--voice-id', default='voice_8aac2ca47ee940c0')
    parser.add_argument('--presets', nargs='*', help='subset of preset ids (default: all)')
    parser.add_argument('--mode', default='direction')
    parser.add_argument('--emotion', default='reference')
    parser.add_argument('--seed', type=int, default=42)
    asyncio.run(run(parser.parse_args()))
