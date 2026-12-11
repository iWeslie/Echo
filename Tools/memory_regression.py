"""Real local model memory regression on synthetic fixtures, never user audio."""
import argparse
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import numpy as np
import soundfile as sf

ROOT=Path(__file__).resolve().parents[1]

async def run(args):
    source=Path(args.source).resolve()
    sys.path.insert(0,str(source/'Engine'))
    os.environ['PYTHONPATH']=str(source/'Engine')
    with tempfile.TemporaryDirectory(prefix='voicedock-memory-regression-') as tmp:
        root=Path(tmp)
        (root/'models').symlink_to(Path(args.models).expanduser().resolve())
        os.environ.update(VOICEDOCK_DATA=tmp,VOICEDOCK_PARENT_PID='0',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
        from voicedock import asr,llm
        from voicedock.context_worker_client import worker
        assert Path(asr.__file__).resolve().is_relative_to(source)
        spec=importlib.util.spec_from_file_location('probe_memory',ROOT/'Engine/voicedock/memory_usage.py')
        memory=importlib.util.module_from_spec(spec);spec.loader.exec_module(memory)
        samples=[];phase='load';started=time.monotonic()
        async def sample():
            while True:
                processes=[memory.process_memory(os.getpid())]
                if worker.process and worker.process.returncode is None:
                    processes.append(memory.process_memory(worker.process.pid))
                processes=[p for p in processes if p]
                try:mx=memory.mlx_memory()
                except AttributeError:mx={}
                samples.append(dict(seconds=time.monotonic()-started,phase=phase,
                    total_mb=round(sum(p['footprint_mb'] for p in processes),2),processes=processes,mlx=mx))
                await asyncio.sleep(.25)
        sampler=asyncio.create_task(sample())
        class Socket:
            def __init__(self):self.queue=asyncio.Queue()
            async def receive(self):return await self.queue.get()
        class Events:
            def __init__(self):self.events=[]
            async def send(self,kind,**data):self.events.append((time.monotonic(),kind,data))
        async def trial(name,audio):
            nonlocal phase
            phase=name;began=time.monotonic();stopped=None
            ws,events=Socket(),Events()
            pcm=(np.clip(audio,-1,1)*32767).astype('<i2').tobytes()
            async def produce():
                nonlocal stopped
                for offset in range(0,len(pcm),640):
                    await asyncio.sleep(max(0,began+offset/32000-time.monotonic()))
                    await ws.queue.put({'bytes':pcm[offset:offset+640]})
                await asyncio.sleep(max(0,began+len(audio)/16000-time.monotonic()))
                stopped=time.monotonic();await ws.queue.put({'text':'{"type":"stop"}'})
            producer=asyncio.create_task(produce())
            try:
                await asyncio.wait_for(asr.session(ws,events,dict(two_pass=True,contextual_revision=True,
                    remove_fillers=True,context={'hotwords':['VoiceDock','classification']}),
                    dict(history_enabled=False,cleanup_enabled=False)),len(audio)/16000+60)
            finally:
                producer.cancel();await asyncio.gather(producer,return_exceptions=True)
            updates=[(t,d) for t,k,d in events.events if k=='partial' and d.get('text')]
            final=next(d for t,k,d in events.events if k=='final')
            result=dict(name=name,audio_seconds=len(audio)/16000,
                first_partial_ms=(updates[0][0]-began)*1000 if updates else None,
                max_partial_gap_ms=max(((b[0]-a[0])*1000 for a,b in zip(updates,updates[1:])),default=0),
                stop_to_complete_ms=(time.monotonic()-stopped)*1000,updates=len(updates),
                text=final['text'],refinement_budget_exhausted=final.get('refinement_budget_exhausted'),
                backend_latency_ms=final.get('latency_ms'))
            print(json.dumps({k:v for k,v in result.items() if k!='text'}),flush=True)
            return result
        trials=[]
        try:
            await asr.compute(asr.prepare)
            assert await worker.prepare()
            phase='warm_idle';await asyncio.sleep(1)
            mixed,rate=sf.read(ROOT/'Artifacts/qa/context-mixed16.wav',dtype='float32')
            short,sr=sf.read(ROOT/'Artifacts/qa/reference16.wav',dtype='float32')
            assert rate==sr==16000
            spoken=np.flatnonzero(abs(short)>.001)
            short=short[max(0,spoken[0]-160):min(len(short),spoken[-1]+160)]
            trials.append(await trial('mixed',mixed))
            trials.append(await trial('long_14',np.tile(short,14)))
            phase='foreground_llm'
            tidy=await llm.tidy('呃，今天我们使用 VoiceDock 测试本地语音，然后，然后继续工作。',threading.Event())
            child_after_tidy=worker.process.pid if worker.process and worker.process.returncode is None else None
            phase='shared_correction'
            correction=await worker.request('我们使用 VoiceDog 这个语音输入软件，它的正式英文名称是 VoiceDock。')
            phase='finished_idle';await asyncio.sleep(2)
            report=dict(label=args.label,source=str(source),scope=__doc__,
                total_peak_mb=max(s['total_mb'] for s in samples),
                last_total_mb=samples[-1]['total_mb'],
                maximum_engine_cache_mb=max((s['mlx'].get('cache_mb',0) for s in samples),default=0),
                correction_child_after_foreground_llm=child_after_tidy,
                correction_child_after_shared_request=worker.process.pid if worker.process and worker.process.returncode is None else None,
                tidy_characters=len(tidy),correction_response_json_valid=isinstance(json.loads(correction),dict),
                trials=trials,samples=samples,microphone_test=False,editor_test=False,personal_accuracy_test=False)
            Path(args.output).write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
            print(json.dumps({k:v for k,v in report.items() if k not in ['trials','samples']}),flush=True)
        finally:
            sampler.cancel();await asyncio.gather(sampler,return_exceptions=True)
            await worker.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',default=str(ROOT))
    parser.add_argument('--models',default=str((Path(__file__).resolve().parents[1]/'Build/TestData')/'models'))
    parser.add_argument('--label',required=True)
    parser.add_argument('--output',required=True)
    asyncio.run(run(parser.parse_args()))
