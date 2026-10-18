"""Low-priority offline correction model; parent communicates over private pipes."""
import asyncio
import json
import os
import sys
import threading


async def main():
    try:
        os.nice(10)
    except OSError:
        pass
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    def offline(event, values):
        if event == 'socket.connect' and isinstance(values[1],tuple):
            raise RuntimeError('Context correction is offline')
    sys.addaudithook(offline)
    from . import context_correction as correction, llm
    from .models import compute, models
    from .diagnostics import resident_mb
    models.active_llm = os.environ.get('VOICEDOCK_CORRECTION_MODEL','llm-local')
    ready = await compute(correction.prepare)
    print(json.dumps({'ready':ready,'memory_mb':resident_mb(0)}),flush=True)
    if not ready:
        return
    cache = llm.ReplyCache()
    while line := await asyncio.to_thread(sys.stdin.buffer.readline):
        request_id = None
        try:
            payload = json.loads(line)
            request_id = payload['id']
            text = str(payload['text'])[-900:]
            response = ''
            async for delta in llm.stream_reply(
                [dict(role='user',content=json.dumps({'transcript':text},ensure_ascii=False))],
                correction.SYSTEM,threading.Event(),128,cache):
                response += delta
            print(json.dumps({'id':request_id,'response':response,'memory_mb':resident_mb(0)},ensure_ascii=False),flush=True)
        except BrokenPipeError:
            return
        except Exception:
            print(json.dumps({'id':request_id,'response':'{"edits":[]}'}),flush=True)


if __name__ == '__main__':
    asyncio.run(main())
