"""Low-priority offline correction model; parent communicates over private pipes."""
import asyncio
import json
import os
import sys
import threading


async def serve_requests(readline, generate, emit):
    """Keep reading cancellation while the single model generation is running."""
    incoming = asyncio.Queue(maxsize=8)
    active = None
    cancelled = set()

    async def receive():
        nonlocal active
        try:
            while line := await readline():
                try:
                    payload = json.loads(line)
                    if not isinstance(payload, dict):
                        continue
                    if 'cancel' in payload:
                        identifier = payload['cancel']
                        if active and active[0] == identifier:
                            active[1].set()
                        elif len(cancelled) < 8:
                            cancelled.add(identifier)
                    elif 'id' in payload:
                        await incoming.put(payload)
                except (ValueError, TypeError):
                    continue
        finally:
            if active:
                active[1].set()
            await incoming.put(None)

    receiver = asyncio.create_task(receive())
    try:
        while (payload := await incoming.get()) is not None:
            identifier = payload['id']
            token = threading.Event()
            active = (identifier, token)
            if identifier in cancelled:
                cancelled.discard(identifier)
                token.set()
            try:
                result = await generate(str(payload.get('text',''))[-900:], token) if not token.is_set() else {'response':'{"edits":[]}'}
                emit(dict(id=identifier, **result))
            except BrokenPipeError:
                return
            except Exception:
                emit(dict(id=identifier,response='{"edits":[]}'))
            finally:
                active = None
    finally:
        if active:
            active[1].set()
        receiver.cancel()
        await asyncio.gather(receiver, return_exceptions=True)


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
    async def generate(text, cancelled):
        response = ''
        async for delta in llm.stream_reply(
            [dict(role='user',content=json.dumps({'transcript':text},ensure_ascii=False))],
            correction.SYSTEM,cancelled,128,cache):
            if cancelled.is_set():
                break
            response += delta
        return dict(response=response if not cancelled.is_set() else '{"edits":[]}',memory_mb=resident_mb(0))
    await serve_requests(lambda: asyncio.to_thread(sys.stdin.buffer.readline), generate,
        lambda result: print(json.dumps(result,ensure_ascii=False),flush=True))


if __name__ == '__main__':
    asyncio.run(main())
