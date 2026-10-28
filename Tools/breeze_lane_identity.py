"""Silent real-model check: continuous Breeze lanes reproduce every sentence's
original single-sentence acoustic codes, with sentences arriving over time."""
import argparse, json, os, sys, threading, time
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', USE_TORCH='0')

PASSAGE = ['现在先生成草稿，再继续修改。', '请保持同一个人的声音，每一句都要清楚、自然。', '接下来继续检查长时间播放。',
           '这一段会连续输出中文，也会保留 VoiceDock 和 workspace 这些英文词。', '句号后面需要自然停顿。',
           '整个过程都应该使用原来的声音，直到最后一句播放结束。']


def run(args):
    import numpy as np
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from voicedock.breeze_pair import WAIT
    args.output.mkdir(parents=True, exist_ok=False)
    voice = store.voice(args.voice_id); ref = voice['references'][0]
    reference = store.ROOT/'voices'/voice['id']/ref['audio']
    options = validate(dict(mode='direction', emotion='reference'))
    models.active_tts = 'tts-breeze'
    models.prepare_tts(reference, ref['text'], args.text[0], options=options)
    rt = models._breeze_runtime(); cpu = rt.cpu_codec
    report = dict(audio_played=False, voice_id=args.voice_id, texts=args.text, cases=[])
    try:
        ordinary = []
        for text in args.text:
            chunks = []
            meta = models.synthesize(text, reference, ref['text'], lambda audio, rate: chunks.append(audio.copy()),
                                     threading.Event(), options=options)
            ordinary.append((meta, np.concatenate(chunks)))
        rt.cpu_codec = cpu
        if args.cancel_after:
            # Cancel a stream mid-sentence; the following full streams must be unaffected.
            stop, heard = threading.Event(), []
            timer = threading.Timer(args.cancel_after, stop.set); timer.start()
            texts = iter(args.text)
            cancelled_result = models.synthesize_stream(lambda block: next(texts, None), reference, ref['text'],
                lambda seq, audio, rate: heard.append(audio.size), stop, options=options)
            timer.cancel()
            report['cancelled_first'] = dict(cancelled=cancelled_result.get('cancelled'), samples_heard=sum(heard),
                                             cancel_after_s=args.cancel_after)
            print(json.dumps(report['cancelled_first']), flush=True)
        for trial, cps in enumerate(args.cps):
            arrivals, waves, began = [], [[] for _ in args.text], time.perf_counter()
            # Sentence k becomes available once its characters have "arrived" at cps.
            due = np.cumsum([len(text) for text in args.text]) / cps if cps else np.zeros(len(args.text))
            given = [0]
            def source(block):
                while True:
                    if given[0] >= len(args.text):
                        return None
                    if time.perf_counter() - began >= due[given[0]]:
                        given[0] += 1
                        return args.text[given[0]-1]
                    if not block:
                        return WAIT
                    time.sleep(.005)
            def output(seq, audio, rate):
                assert rate == 24000 and np.isfinite(audio).all()
                assert not arrivals or seq >= arrivals[-1][1]
                arrivals.append(((time.perf_counter()-began)*1000, seq, audio.size))
                waves[seq].append(audio.copy())
            result = models.synthesize_stream(source, reference, ref['text'], output, threading.Event(), options=options)
            elapsed = time.perf_counter() - began
            quality = []
            for seq, (meta, expected) in enumerate(ordinary):
                value = np.concatenate(waves[seq])
                same = result['sentences'][seq]['codes_sha256'] == meta['codes_sha256']
                n = min(len(value), len(expected))
                difference = value[:n].astype(np.float64) - expected[:n].astype(np.float64)
                snr = float(10*np.log10(np.sum(expected[:n].astype(np.float64)**2)/max(np.sum(difference**2), 1e-30)))
                quality.append(dict(same_codes=same, samples=len(value), expected_samples=len(expected), snr_db=round(snr, 2)))
            times = np.asarray([a[0] for a in arrivals]); sizes = np.asarray([a[2] for a in arrivals]) / 24
            required = float(np.max(times - times[0] - np.concatenate([[0], np.cumsum(sizes[:-1])])))
            row = dict(trial=trial, text_cps=cps, elapsed_s=round(elapsed, 3), audio_s=result['audio_s'],
                       rtf=round(result['rtf'], 4), first_ms=round(float(times[0]), 1),
                       required_initial_buffer_ms=round(required, 1), all_codes_identical=all(q['same_codes'] for q in quality),
                       quality=quality, batched_steps=result['batched_steps'], single_steps=result['single_steps'],
                       lane_joins=result['lane_joins'], maximum_lookahead_bytes=result['maximum_lookahead_bytes'])
            report['cases'].append(row)
            (args.output/'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
            print(json.dumps({k: v for k, v in row.items() if k != 'quality'}, ensure_ascii=False), flush=True)
        report['complete'] = True
        (args.output/'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    finally:
        for mid in list(models.loaded):
            models.unload(mid)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--voice-id', default='voice_8aac2ca47ee940c0')
    parser.add_argument('--text', nargs='+', default=PASSAGE)
    parser.add_argument('--cps', nargs='+', type=float, default=[20, 0],
                        help='text arrival rates per trial; 0 means every sentence is available at once')
    parser.add_argument('--cancel-after', type=float, default=0, help='first run one stream cancelled after this many seconds')
    args = parser.parse_args()
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease = SpeechResidency(); lease.acquire(6144)
    try:
        with ProcessActivity():
            SpeechPriority(live_quality=0x21).run(run, (args,))
    finally:
        generation = lease.release()
        if generation is not None:
            lease.restore_if_idle(generation)
