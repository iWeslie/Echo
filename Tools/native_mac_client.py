"""Native integration-test client; private credentials arrive only over stdin."""
import asyncio
import json
import sys
import wave
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'SDK/Python'))
from voicedock_client import VoiceDock

async def main():
    config=json.load(sys.stdin)
    records=[]
    for encoding in ['pcm_s16le','opus']:
        events=[]
        client=VoiceDock(config['base'],config['token'],voice_id=config['voice'],robot=True,audio_format=encoding,on_event=events.append)
        audio=await client.say('你好，这是在 Mac 上播放的本地接口验收。')
        assert not audio
        assert any(event['type']=='ready' and event.get('play_on')=='mac' for event in events)
        assert events[-1]['type']=='done', {'event_types':[event['type'] for event in events], 'last':events[-1]}
        say_events=[event['type'] for event in events]
        events.clear()
        async def question(): yield '请只回答一句：本地机器人已经连接。'
        received=bytearray();reply=[]
        async for value in client.converse(question()):
            if isinstance(value,bytes): received.extend(value)
            elif value['type']=='llm_delta': reply.append(value.get('delta',''))
        assert not received and reply
        assert events[-1]['type']=='turn_done'
        records.append(dict(format=encoding,played_on='mac',pcm_returned=len(audio)+len(received),say_events=say_events,conversation_events=[event['type'] for event in events],reply=''.join(reply)))
        events.clear()
        reference=Path(__file__).resolve().parents[1]/'Artifacts/qa/reference16.wav'
        with wave.open(str(reference),'rb') as source:
            assert source.getframerate()==16000 and source.getnchannels()==1 and source.getsampwidth()==2
            pcm=source.readframes(source.getnframes())
        async def microphone():
            for offset in range(0,len(pcm),640):
                yield pcm[offset:offset+640].ljust(640,b"\0")
                await asyncio.sleep(0.02)
            for _ in range(100):
                yield b"\0"*640
                await asyncio.sleep(0.02)
        received=bytearray();spoken=[]
        async for value in client.converse(microphone()):
            if isinstance(value,bytes): received.extend(value)
            elif value['type']=='llm_delta': spoken.append(value.get('delta',''))
        user=next(event for event in events if event['type']=='user_final')
        assert user.get('text') and spoken and not received
        assert events[-1]['type']=='turn_done'
        records.append(dict(format=encoding,input='paced_system_recording',played_on='mac',recognized=user['text'],turn_id=user['turn_id'],reply=''.join(spoken),events=[event['type'] for event in events]))
    print(json.dumps(records,ensure_ascii=False))
asyncio.run(main())
