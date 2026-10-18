"""One engine-owned process. Warming or cancelling it never blocks ASR's executor."""
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from .models import models


class CorrectionWorker:
    def __init__(self):
        self.process = None
        self.start_task = None
        self.ready = False
        self.request_id = 0
        self.lock = asyncio.Lock()
        self.enabled = True
        self.cooldown_until = 0
        self.last_request = time.monotonic()
        self.memory_mb = 0
        self.model_id = None
        self.idle_released = False

    async def prepare(self):
        if not self.enabled or time.monotonic() < self.cooldown_until:
            return False
        self.last_request = time.monotonic()
        while models.main_llm_loading:
            await asyncio.sleep(0.01)
        if models.active_llm in models.loaded:
            if self.process or (self.start_task and not self.start_task.done()):
                await self.close()
            return True
        if self.process and self.model_id != models.active_llm:
            await self.close()
        if self.ready and self.process and self.process.returncode is None:
            return True
        if self.start_task is None or self.start_task.done():
            self.start_task = asyncio.create_task(self.start())
        return await asyncio.shield(self.start_task)

    async def start(self):
        from .context_correction import cached_model_available
        if not cached_model_available():
            return False
        self.model_id = models.active_llm
        self.idle_released = False
        env = dict(os.environ,HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',
                   VOICEDOCK_CORRECTION_MODEL=self.model_id)
        try:
            self.process = await asyncio.create_subprocess_exec(
                sys.executable,'-m','voicedock.context_worker',env=env,
                cwd=Path(__file__).resolve().parent.parent,
                stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
            async with asyncio.timeout(30):
                while line := await self.process.stdout.readline():
                    try:
                        data = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(data,dict) and 'ready' in data:
                        self.ready = data['ready'] is True
                        self.memory_mb = data.get('memory_mb',0)
                        return self.ready
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        self.ready = False
        self.cooldown_until = time.monotonic() + 30
        process, self.process = self.process, None
        if process and process.returncode is None:
            process.terminate()
            await process.wait()
        return False

    async def request(self, text):
        self.last_request = time.monotonic()
        if not await self.prepare():
            raise RuntimeError('Local correction model is not ready')
        if models.active_llm in models.loaded:
            from . import llm, context_correction
            import threading
            result = ''
            async for delta in llm.stream_reply(
                [dict(role='user',content=json.dumps({'transcript':text[-900:]},ensure_ascii=False))],
                context_correction.SYSTEM,threading.Event(),128):
                result += delta
            return result
        async with self.lock:
            self.request_id += 1
            identifier = self.request_id
            self.process.stdin.write((json.dumps({'id':identifier,'text':text[-900:]},ensure_ascii=False)+'\n').encode())
            await self.process.stdin.drain()
            while line := await self.process.stdout.readline():
                try:
                    response = json.loads(line)
                except ValueError:
                    continue
                # A prior session may have cancelled its wait. Never use its reply.
                if isinstance(response,dict) and response.get('id') == identifier:
                    self.memory_mb = response.get('memory_mb',self.memory_mb)
                    return str(response.get('response',''))
            self.ready = False
            return '{"edits":[]}'

    async def close(self):
        self.ready = False
        self.memory_mb = 0
        self.model_id = None
        if self.start_task and not self.start_task.done():
            self.start_task.cancel()
            await asyncio.gather(self.start_task,return_exceptions=True)
        process, self.process = self.process, None
        if process and process.returncode is None:
            if process.stdin:
                process.stdin.close()
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(process.wait(),2)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()


worker = CorrectionWorker()
