"""Real independent loopback listeners and SDK PCM/Opus inference, no external network."""
import asyncio
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import numpy as np
import soundfile as sf

ROOT=Path(__file__).resolve().parents[1]
os.environ.update(VOICEDOCK_DATA=str(ROOT/'Build/TestData'),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',VOICEDOCK_ROBOT_TOKEN=secrets.token_urlsafe(32))
sys.path[:0]=[str(ROOT/'Engine'),str(ROOT/'SDK/Python')]
blocked=[]
def audit(event,args):
    if event=='socket.connect' and isinstance(args[1],tuple) and args[1][0] not in ['127.0.0.1','::1','localhost']:
        blocked.append(args[1][0]); raise RuntimeError('External network prohibited')
sys.addaudithook(audit)
import httpx
import uvicorn
from voicedock.server import app, TOKEN
from voicedock.bridge import robot_app
from voicedock_client import VoiceDock

async def main():
    listeners=[]; tasks=[]; sockets=[]
    for application in [app,robot_app]:
        sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(128);sockets.append(sock)
        listener=uvicorn.Server(uvicorn.Config(application,log_level='warning',access_log=False))
        listeners.append(listener);tasks.append(asyncio.create_task(listener.serve(sockets=[sock])))
    try:
        while not all(listener.started for listener in listeners):
            if any(t.done() for t in tasks): await asyncio.gather(*tasks)
            await asyncio.sleep(0.02)
        base='http://127.0.0.1:'+str(sockets[1].getsockname()[1])
        voice=json.loads((ROOT/'Build/TestData/qa-state.json').read_text())['voice']
        report=dict(external_connections=blocked,cases=[])
        async with httpx.AsyncClient() as http:
            r=await http.get(base+'/v1/health',headers={'Authorization':'Bearer '+TOKEN})
            assert r.status_code==404
        for format in ['pcm_s16le','opus']:
            events=[]
            sdk=VoiceDock(base,os.environ['VOICEDOCK_ROBOT_TOKEN'],voice_id=voice,robot=True,audio_format=format,play_on="robot",on_event=events.append)
            pcm=await sdk.say('你好，这是本地机器人接口验收。')
            assert len(pcm)>24000
            sf.write(ROOT/f'Artifacts/qa/robot-{format}.wav',np.frombuffer(pcm,dtype='<i2'),24000,subtype='PCM_16')
            assert any(e['type']=='ready' and e['format']==format for e in events)
            x,rate=sf.read(ROOT/'Artifacts/qa/reference16.wav',dtype='int16');assert rate==16000
            async def audio():
                raw=x.astype('<i2').tobytes()
                for i in range(0,len(raw),640): yield raw[i:i+640]
            heard=[]
            async for event in sdk.listen(audio(),context={'hotwords':['VoiceDock']}):
                if event['type']=='final': heard.append(event['text'])
            assert heard and 'VoiceDock' in heard[0],heard
            reply=[]; output=bytearray()
            async def question(): yield '请只回答一句：本地接口已连接。'
            async for event in sdk.converse(question()):
                if isinstance(event,bytes): output.extend(event)
                elif event['type']=='llm_delta': reply.append(event.get('delta',''))
            assert len(output)>24000 and reply
            case=dict(format=format,say_pcm_bytes=len(pcm),recognized=heard[0],reply=''.join(reply),conversation_pcm_bytes=len(output))
            report['cases'].append(case);print(json.dumps(case,ensure_ascii=False),flush=True)
        assert not blocked
        (ROOT/'Artifacts/qa/robot-acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print('PASS: isolated robot authentication, PCM/Opus say/listen/converse',flush=True)
    finally:
        for listener in listeners: listener.should_exit=True
        await asyncio.gather(*tasks,return_exceptions=True)
        for sock in sockets: sock.close()
asyncio.run(main())
