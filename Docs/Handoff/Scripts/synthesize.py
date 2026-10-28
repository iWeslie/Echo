"""Stream original local VoiceDock PCM to a new WAV. Never play sound or edit live data."""
import argparse,asyncio,contextlib,json,os,sys,time,wave
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'VoiceDock';APP=SOURCE/'outputs/VoiceDock.app'
RESOURCES=APP/'Contents/Resources'

def arguments():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-root',type=Path,required=True)
    p.add_argument('--text',required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--voice-id',default='voice_8aac2ca47ee940c0')
    p.add_argument('--model',choices=['tts-breeze','tts-quality','tts-standard','tts-light'],default='tts-breeze')
    a=p.parse_args();a.data_root=a.data_root.expanduser().resolve();a.output=a.output.expanduser().resolve()
    live=Path.home()/'Library/Application Support/VoiceDock'
    if a.data_root==live.resolve():p.error('Use restore_data.py and a disposable data directory')
    if not (a.data_root/'history.sqlite').exists():p.error('Restore the data snapshot first')
    if not a.text.strip() or len(a.text)>1000:p.error('Use 1–1000 characters')
    if a.output.exists() or a.output.with_suffix('.partial.wav').exists() or a.output.with_suffix('.json').exists():p.error('Choose a new output name')
    return a

async def run(a):
    import httpx
    from voicedock_client import VoiceDock
    env=dict(os.environ,PYTHONPATH=os.pathsep.join([str(SOURCE/'engine'),str(RESOURCES/'PythonPackages')]),
        VOICEDOCK_DATA=str(a.data_root),HF_HOME=str(a.data_root/'models/huggingface'),HF_HUB_OFFLINE='1',
        TRANSFORMERS_OFFLINE='1',PYTHONDONTWRITEBYTECODE='1',VOICEDOCK_PARENT_PID=str(os.getpid()),
        PATH=str(RESOURCES/'Bin')+os.pathsep+os.environ.get('PATH',''))
    env.pop('VOICEDOCK_ROBOT_TOKEN',None)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    partial=a.output.with_suffix('.partial.wav')
    # The handshake stays in a private pipe and is never written to the report.
    child=await asyncio.create_subprocess_exec(str(RESOURCES/'Runtime/bin/python3.12'),'-m','voicedock',
        env=env,cwd=SOURCE/'engine',stdout=asyncio.subprocess.PIPE)
    begun=time.perf_counter();events=[];packets=0;samples=0;first=None
    try:
        hello=json.loads(await asyncio.wait_for(child.stdout.readline(),30))
        base='http://127.0.0.1:'+str(hello['port']);token=hello['token']
        async with httpx.AsyncClient(base_url=base,headers={'Authorization':'Bearer '+token},timeout=180) as http:
            for _ in range(100):
                try:(await http.get('/v1/health')).raise_for_status();break
                except httpx.HTTPError:await asyncio.sleep(.1)
            response=await http.post('/v1/config',json={'tts_model':a.model});response.raise_for_status()
        async def event(value):
            events.append({k:v for k,v in value.items() if k not in ['token','authorization']})
        client=VoiceDock(base,token,a.voice_id,on_event=event,play_on='robot')
        options=dict(mode='direction',emotion='reference') if a.model=='tts-breeze' else None
        prepared=await client.prepare_voice(preview_text=a.text,breeze=options)
        async def text():
            for character in a.text:
                yield character
                await asyncio.sleep(.02)
        streaming=time.perf_counter()
        with wave.open(str(partial),'wb') as wav:
            wav.setparams((1,2,24000,0,'NONE','not compressed'))
            async for pcm in client.stream_say(text(),breeze=options):
                if first is None:first=(time.perf_counter()-streaming)*1000
                wav.writeframesraw(pcm);packets+=1;samples+=len(pcm)//2
        if not samples:raise RuntimeError('No PCM generated')
        partial.rename(a.output)
        report=dict(model=a.model,voice_id=a.voice_id,audio_s=samples/24000,packets=packets,first_packet_ms=first,
            total_s=time.perf_counter()-begun,prepared=prepared,events=events,audio_played=False,
            scope='Streaming PCM received and written immediately; no speaker, microphone or external editor')
        a.output.with_suffix('.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps({k:v for k,v in report.items() if k not in ['events','prepared']},ensure_ascii=False,indent=2))
    finally:
        if child.returncode is None:child.terminate()
        try:await asyncio.wait_for(child.wait(),20)
        except asyncio.TimeoutError:child.kill();await child.wait()
        partial.unlink(missing_ok=True)

if __name__=='__main__':
    a=arguments()
    sys.path[:0]=[str(RESOURCES/'PythonPackages'),str(SOURCE/'sdk/python')]
    asyncio.run(asyncio.wait_for(run(a),300))
