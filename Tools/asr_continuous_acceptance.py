"""Paced, offline ASR latency and accuracy regression on labelled generated audio.

Never reads a microphone/editor or a user's project. Uses installed model files.
Text-change gaps include real pauses; progress lag separately measures audio work.
"""
import argparse
import asyncio
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import sys
import time

import numpy as np
import regex
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
MIXED = '现在测试中文和英文混合识别，我们在语音工作站里面进行分类。The word is classification. We use VoiceDock, a local voice workstation. High and extra high are different settings.'
CHINESE = '今天只记录我正在说的话，明天上午九点开会，请不要漏掉后半句。'


def units(text):
    return regex.findall(r'\p{Han}|\p{Latin}+|\d+', text.casefold())


def errors(reference, text):
    a, b = units(reference), units(text)
    row = list(range(len(b) + 1))
    for i, first in enumerate(a, 1):
        following = [i]
        for j, second in enumerate(b, 1):
            following.append(min(following[-1] + 1, row[j] + 1, row[j - 1] + (first != second)))
        row = following
    return row[-1]


def matched_reference_units(reference, partial, final=False, allow_substitutions=False):
    """Monotonic edit alignment; repeated words cannot jump into the future."""
    a,b=units(reference),units(partial)
    rows=[list(range(len(b)+1))]
    for i,x in enumerate(a,1):
        row=[i]
        for j,y in enumerate(b,1):
            row.append(min(row[-1]+1,rows[-1][j]+1,rows[-1][j-1]+(x!=y)))
        rows.append(row)
    i=len(a) if final else min(range(len(a)+1),key=lambda i:(rows[i][-1],abs(i-len(b)),i))
    j=len(b);matches=set()
    while i and j:
        if a[i-1]==b[j-1] and rows[i][j]==rows[i-1][j-1]:
            matches.add(i-1);i-=1;j-=1
        elif rows[i][j]==rows[i-1][j-1]+1:
            if allow_substitutions: matches.add(i-1)
            i-=1;j-=1
        elif rows[i][j]==rows[i-1][j]+1: i-=1
        else: j-=1
    return matches


def word_latency(result, alignment, repeats, correct_only=True):
    expected=units(result['reference']);boundaries=[];seen_units=[]
    duration=alignment['audio_seconds']
    for repeat in range(repeats):
        for item in alignment['items']:
            words=units(item['text'])
            if not words: continue
            start=len(seen_units);seen_units.extend(words)
            boundaries.append(dict(text=item['text'],units=list(range(start,len(seen_units))),
                ended_ms=(repeat*duration+min(duration,item['end']))*1000))
    assert seen_units==expected, 'Alignment text does not match labelled audio'
    first={};cache={}
    for row in result['partial_timing']+[dict(at_ms=result['final_at_ms'],text=result['text'])]:
        key=tuple(units(row['text']))
        if key not in cache: cache[key]=matched_reference_units(result['reference'],row['text'],allow_substitutions=not correct_only)
        for index in cache[key]: first.setdefault(index,row['at_ms'])
    final_matches=matched_reference_units(result['reference'],result['text'],True)
    final_coverage=final_matches if correct_only else matched_reference_units(result['reference'],result['text'],True,True)
    rows=[]
    for item in boundaries:
        indices=item.pop('units')
        appeared=max((first.get(i,float('inf')) for i in indices),default=float('inf'))
        valid=bool(all(i in final_coverage for i in indices) and np.isfinite(appeared))
        rows.append(dict(**item,correct_in_final=all(i in final_matches for i in indices),timed=valid,first_seen_ms=appeared if valid else None,
            latency_ms=max(0,appeared-item['ended_ms']) if valid else None))
    latencies=[r['latency_ms'] for r in rows if r['timed']]
    last=[r['latency_ms'] for r in rows if r['timed'] and r['ended_ms']>=result['audio_seconds']*800]
    return dict(method=('Estimated local forced-alignment word end to first correct hypothesis; final-incorrect words reported separately' if correct_only else
        'Estimated word end to first aligned partial hypothesis, including later substitutions; accuracy and first-correct timing reported separately'),
        aligned_words=len(rows),final_correct_words=sum(r['correct_in_final'] for r in rows),timed_words=len(latencies),max_ms=max(latencies,default=0),
        p95_ms=float(np.percentile(latencies,95)) if latencies else 0,last20_max_ms=max(last,default=0),words=rows)


def audio(path):
    samples, rate = sf.read(path, dtype='float32')
    assert samples.ndim == 1 and rate == 16000
    voiced = np.flatnonzero(abs(samples) > .008)
    return samples[:min(len(samples), int(voiced[-1]) + 161)] if len(voiced) else samples


class Socket:
    def __init__(self): self.queue = asyncio.Queue()
    async def receive(self): return await self.queue.get()


class Events:
    def __init__(self): self.items = []
    async def send(self, kind, **data): self.items.append((time.monotonic(), kind, data))


async def replay(module, samples, name, reference, memory_control=None):
    from voicedock.memory_usage import process_memory, mlx_memory
    ws, events = Socket(), Events()
    def memory_load():
        return json.loads(memory_control.read_text()) if memory_control else None
    load_before = memory_load()
    pcm = (np.clip(samples, -1, 1) * 32767).astype('<i2').tobytes()
    began, stopped = time.monotonic(), None
    async def produce():
        nonlocal stopped
        for offset in range(0, len(pcm), 640):
            await asyncio.sleep(max(0, began + offset / 32000 - time.monotonic()))
            await ws.queue.put({'bytes': pcm[offset:offset + 640]})
        await asyncio.sleep(max(0, began + len(samples) / 16000 - time.monotonic()))
        stopped = time.monotonic()
        await ws.queue.put({'text': '{"type":"stop"}'})
    producer = asyncio.create_task(produce())
    try:
        await asyncio.wait_for(module.session(ws, events,
            dict(two_pass=True, contextual_revision=True, diagnostics_progress=True,
                 context={'hotwords': ['VoiceDock', 'classification']}),
            dict(history_enabled=False, cleanup_enabled=False)), len(samples) / 16000 + 30)
    finally:
        producer.cancel(); await asyncio.gather(producer, return_exceptions=True)
    final_time, final = next((t, d) for t, k, d in events.items if k == 'final')
    partials = [(t, d) for t, k, d in events.items if k == 'partial' and d.get('text')]
    last20 = [(t, d) for t, d in partials if t >= began + len(samples) / 16000 * .8]
    progress = [(t, d) for t, k, d in events.items if k == 'progress']
    gaps = lambda rows: [(b[0] - a[0]) * 1000 for a, b in zip(rows, rows[1:])]
    def lag(row):
        t, d = row
        return max(0, min((t-began)*1000, len(samples)/16) - d['audio_processed_ms'])
    result = dict(name=name, audio_seconds=len(samples)/16000, pcm_sha256=hashlib.sha256(pcm).hexdigest(),
        first_partial_ms=(partials[0][0]-began)*1000 if partials else None,
        updates=len(partials), max_text_gap_ms=max(gaps(partials), default=0),
        p95_text_gap_ms=float(np.percentile(gaps(partials), 95)) if len(partials)>1 else 0,
        last20_max_text_gap_ms=max(gaps(last20), default=0),
        stop_to_final_ms=(final_time-stopped)*1000,
        final_at_ms=(final_time-began)*1000,
        max_processed_audio_lag_ms=max(map(lag, progress), default=None),
        last20_max_processed_audio_lag_ms=max((lag(r) for r in progress if r[0]>=began+len(samples)/16000*.8),default=None),
        text=final['text'], reference=reference, token_errors=errors(reference, final['text']),
        reference_units=len(units(reference)), cache_metrics=final.get('cache_metrics'),
        performance=final.get('performance'), memory=process_memory(os.getpid()), mlx_memory=mlx_memory(),
        context_review=final.get('context_review'),latency_ms=final.get('latency_ms'),
        realtime_priority_active=final.get('realtime_priority_active'),
        partial_timing=[dict(at_ms=(t-began)*1000,characters=len(d['text']),text=d['text']) for t,d in partials],
        progress_timing=[dict(at_ms=(t-began)*1000,**d) for t,d in progress],
        memory_load_before=load_before,memory_load_after=memory_load())
    print(json.dumps({k:v for k,v in result.items() if k not in ['text','reference','partial_timing','progress_timing','cache_metrics']},ensure_ascii=False),flush=True)
    return result


async def run(args):
    from voicedock import asr
    from voicedock.context_worker_client import worker
    from voicedock.memory_usage import configure_cache
    modules = {'candidate': asr}
    if args.baseline:
        spec = importlib.util.spec_from_file_location('voicedock.asr_acceptance_baseline', args.baseline)
        baseline = importlib.util.module_from_spec(spec); spec.loader.exec_module(baseline)
        modules = {'baseline': baseline, **modules}
    mixed = audio(ROOT/'Artifacts/qa/context-mixed16.wav')
    chinese = audio(ROOT/'Artifacts/qa/asr-prompt-chinese16.wav')
    cases = {'mixed_short': (mixed, MIXED), 'mixed_long': (np.tile(mixed,3),MIXED*3),
             'mixed_82s': (np.tile(mixed,6),MIXED*6), 'chinese_short': (chinese,CHINESE),
             'chinese_long': (np.tile(chinese,6),CHINESE*6),
             'chinese_boundary': (np.tile(chinese,5),CHINESE*5)}
    if 'mixed_fast' in args.cases:
        import subprocess
        ffmpeg = ROOT/'Build/ffmpeg-runtime/bin/ffmpeg'
        data = subprocess.run([str(ffmpeg),'-v','error','-f','f32le','-ar','16000','-ac','1','-i','pipe:0',
            '-af','atempo=1.35','-f','f32le','pipe:1'],input=mixed.astype('<f4').tobytes(),capture_output=True,check=True).stdout
        cases['mixed_fast'] = (np.tile(np.frombuffer(data,dtype='<f4').copy(),4),MIXED*4)
    results, failure = {}, None
    if args.baseline_report:
        previous = json.loads(args.baseline_report.read_text())['results']['baseline']
        lookup = {r['name']: r for r in previous}
        results['baseline'] = [lookup['baseline_' + name] for name in args.cases]
    alignments=json.loads(args.word_alignment.read_text())['fixtures'] if args.word_alignment else None
    try:
        await asr.compute(configure_cache); await asr.compute(asr.prepare)
        for label, module in modules.items():
            results[label] = []
            for name in args.cases:
                samples, reference = cases[name]
                row=await replay(module,samples,label+'_'+name,reference,args.memory_control)
                if alignments:
                    key='fast' if name=='mixed_fast' else 'mixed' if name.startswith('mixed') else 'chinese'
                    alignment=alignments[key]
                    repeats=round(row['audio_seconds']/alignment['audio_seconds'])
                    template=samples[:round(alignment['audio_seconds']*16000)]
                    assert hashlib.sha256(template.tobytes()).hexdigest()==alignment['pcm_float_sha256']
                    assert np.array_equal(np.tile(template,repeats),samples)
                    row['word_latency']=word_latency(row,alignment,repeats)
                    row['hypothesis_latency']=word_latency(row,alignment,repeats,correct_only=False)
                    print(json.dumps(dict(name=row['name'],word_latency={k:v for k,v in row['word_latency'].items() if k!='words'})),flush=True)
                results[label].append(row)
                args.output.with_suffix('.progress.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n')
        if 'baseline' in results:
            for old,new in zip(results['baseline'],results['candidate']):
                assert old['pcm_sha256']==new['pcm_sha256']
                assert new['token_errors']<=old['token_errors'], ('accuracy_regression',old['name'],old['token_errors'],new['token_errors'])
        assert all(sum(c.get('replay_prefills',0) for c in r['cache_metrics'])>0 for r in results['candidate']), 'Replay acceleration inactive'
        assert all(sum(c.get('replay_fallbacks',0) for c in r['cache_metrics'])==0 for r in results['candidate']), 'Replay silently fell back'
        assert all(r['stop_to_final_ms']<=1000 for r in results['candidate']), 'Release-to-final exceeds 1000 ms'
        if alignments:
            # A raw gap includes a pause or the duration of a whole word (the
            # fixture's "classification" alone lasts 1.12 s). Later context
            # may also legitimately correct an earlier hypothesis. Preserve
            # those maxima, and gate the requested late-utterance word latency,
            # continuous-update cadence and release tail separately.
            assert all(r['hypothesis_latency']['last20_max_ms']<=1000 for r in results['candidate']), 'A last-20-percent spoken word takes over 1000 ms to produce a hypothesis'
            assert all(r['p95_text_gap_ms']<=800 for r in results['candidate']), 'Continuous text-update cadence exceeds 800 ms at p95'
        else:
            assert all(r['last20_max_text_gap_ms']<=1000 for r in results['candidate']), 'Last 20 percent still has text gaps over 1000 ms'
            assert all((r['max_processed_audio_lag_ms'] or 0)<=1000 for r in results['candidate']), 'Actual audio processing falls over 1000 ms behind'
    except BaseException as exc:
        failure = repr(exc); raise
    finally:
        await worker.close()
        args.output.write_text(json.dumps(dict(scope=__doc__,results=results,error=failure,
            microphone=False,external_editor=False,extra_memory_balloon=args.memory_control is not None,
            accuracy_method='Edit count over individual Han characters, Latin words and numeric groups; case and punctuation ignored',
            baseline_report_sha256=hashlib.sha256(args.baseline_report.read_bytes()).hexdigest() if args.baseline_report else None,
            alignment_sha256=hashlib.sha256(args.word_alignment.read_bytes()).hexdigest() if args.word_alignment else None,
            latency_gate='Every aligned word hypothesis in the last 20 percent <=1000 ms after estimated spoken end; p95 text updates <=800 ms; stop-to-final <=1000 ms; per-case final reference errors must not increase. Whole-utterance and first-correct maxima remain reported separately.' if alignments else 'Raw last-20-percent update gaps, audio processing lag and stop-to-final <=1000 ms',
            source_sha256={name:hashlib.sha256((ROOT/'Engine/voicedock'/name).read_bytes()).hexdigest() for name in ['asr.py','asr_acceleration.py','asr_language.py','scheduling.py','context_worker_client.py']},
            runtime={p:importlib.metadata.version(p) for p in ['mlx','mlx-metal','mlx-qwen3-asr']}),ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    baseline = parser.add_mutually_exclusive_group()
    baseline.add_argument('--baseline',type=Path)
    baseline.add_argument('--baseline-report',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--memory-control',type=Path)
    parser.add_argument('--word-alignment',type=Path)
    parser.add_argument('--cases',nargs='+',default=['mixed_short','mixed_long','chinese_short'])
    args = parser.parse_args();args.output=args.output.resolve();args.output.parent.mkdir(parents=True,exist_ok=True)
    data=args.output.parent/(args.output.stem+'-runtime');data.mkdir(exist_ok=True)
    if not (data/'models').exists(): (data/'models').symlink_to((Path(__file__).resolve().parents[1]/'Build/TestData')/'models',target_is_directory=True)
    os.environ.update(VOICEDOCK_DATA=str(data),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',PYTHONDONTWRITEBYTECODE='1')
    sys.path.insert(0,str(ROOT/'Engine'))
    asyncio.run(run(args))
