"""Offline ASR replay with generated fixtures, not microphone or editor acceptance."""
import asyncio
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'Engine'))

class Socket:
    def __init__(self): self.queue=asyncio.Queue()
    async def receive(self): return await self.queue.get()

class Events:
    def __init__(self): self.items=[]
    async def send(self,kind,**data): self.items.append((time.monotonic(),kind,data))

async def trial(name,audio,context,*,two_pass=False,expect_speech=True):
    from voicedock import asr
    ws,events=Socket(),Events()
    pcm=(np.clip(audio,-1,1)*32767).astype('<i2').tobytes()
    began=time.monotonic()
    async def produce():
        for offset in range(0,len(pcm),640):
            await asyncio.sleep(max(0,began+offset/32000-time.monotonic()))
            await ws.queue.put({'bytes':pcm[offset:offset+640]})
        await ws.queue.put({'text':'{"type":"stop"}'})
    producer=asyncio.create_task(produce())
    try:
        await asyncio.wait_for(asr.session(ws,events,dict(context=context,two_pass=two_pass),
            dict(history_enabled=False,cleanup_enabled=False)),len(audio)/16000+60)
    finally:
        producer.cancel();await asyncio.gather(producer,return_exceptions=True)
    final=next(d for _,k,d in events.items if k=='final')
    texts=[d['text'] for _,k,d in events.items if k in ['partial','final']]
    forbidden='qwenmlxswiftuivoicedock'
    normalize=lambda t:''.join(c for c in t.casefold() if c.isalnum())
    report=dict(name=name,audio_seconds=len(audio)/16000,generated_fixture=True,
        text=final['text'],speech_detected=final['speech_detected'],
        context_metadata_echo=any(forbidden in normalize(t) for t in texts),
        first_partial_ms=next(((t-began)*1000 for t,k,d in events.items if k=='partial' and d['text']),None),
        partials=sum(k=='partial' for _,k,_ in events.items),two_pass=two_pass)
    print(json.dumps(report,ensure_ascii=False),flush=True)
    assert not report['context_metadata_echo'],report
    if expect_speech:assert report['speech_detected'] and final['text'],report
    else:assert not final['text'] and not any(texts),report
    return report

async def run(vocabulary_only=False):
    from voicedock import asr
    chinese,rate=sf.read(ROOT/'Artifacts/qa/asr-prompt-chinese16.wav',dtype='float32')
    mixed,sr=sf.read(ROOT/'Artifacts/qa/context-mixed16.wav',dtype='float32')
    assert rate==sr==16000 and len(chinese)>16000
    await asr.compute(asr.prepare)
    demo=dict(app='WeChat',hotwords=['Qwen','MLX','SwiftUI','VoiceDock'])
    cases=[]
    if vocabulary_only:
        cases.append(await trial('chinese_with_explicit_vocabulary',chinese,demo))
        cases.append(await trial('mixed_language_with_spoken_vocabulary',mixed,
            dict(app='WeChat',hotwords=['VoiceDock','classification']),two_pass=True))
        (ROOT/'Artifacts/qa/asr-prompt-vocabulary-real-model.json').write_text(
            json.dumps(dict(scope=__doc__,microphone_test=False,external_editor_test=False,
                tests_partial_and_final_hint_echo=True,trials=cases),ensure_ascii=False,indent=2)+'\n')
        return
    cases.append(await trial('silence_with_old_hints',np.zeros(16000,np.float32),demo,expect_speech=False))
    cases.append(await trial('audible_noise_with_old_hints',np.random.default_rng(19).normal(0,.009,32000).astype(np.float32),demo,expect_speech=False))
    cases.append(await trial('chinese_without_demo_hints',chinese,dict(app='WeChat'),two_pass=True))
    cases.append(await trial('chinese_with_explicit_vocabulary',chinese,demo))
    cases.append(await trial('mixed_language_technical_speech',mixed,dict(app='WeChat',hotwords=['Siri Glass','classification']),two_pass=True))
    for case in cases[2:4]:
        assert '今天' in case['text'] and '后半句' in case['text'],case
    report=dict(scope=__doc__,microphone_test=False,external_editor_test=False,personal_accuracy_test=False,
        speech_source='macOS installed offline Chinese voice and existing labelled generated mixed-language fixture',trials=cases)
    (ROOT/'Artifacts/qa/asr-prompt-real-model.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--vocabulary-only',action='store_true');args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='voicedock-prompt-acceptance-') as temp:
        data=Path(temp);(data/'models').symlink_to((Path(__file__).resolve().parents[1]/'Build/TestData')/'models',target_is_directory=True)
        os.environ.update(VOICEDOCK_DATA=str(data),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
        asyncio.run(run(args.vocabulary_only))
