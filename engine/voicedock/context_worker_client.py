"""One engine-owned process. Warming or cancelling it never blocks ASR's executor."""
import asyncio
from contextlib import asynccontextmanager
import json
import os
import sys
import threading
import time
from pathlib import Path
from .models import models
from .memory_usage import available_memory_mb, system_memory_pressure_level, plan_cache_budget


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
        self.memory_pressure = False
        self.system_pressure_limited = False
        self.latency_limited = False
        self.healthy_decodes = 0
        self.pause_task = None
        self.memory_budget_limited = False
        self.last_memory_check = 0
        self.main_cancellations = set()
        self.speech_sessions = 0

    @property
    def realtime_limited(self):
        return self.speech_sessions > 0 or self.memory_pressure or self.system_pressure_limited or self.memory_budget_limited or self.latency_limited or time.monotonic() < self.cooldown_until

    @asynccontextmanager
    async def speech_scope(self):
        """Release optional correction weights; never disable the user's setting.

        This also prevents an unfinished startup warm-up from respawning while
        foreground speech owns the GPU. The next ASR session may prepare again.
        """
        self.speech_sessions += 1
        try:
            if self.speech_sessions == 1:
                await self.close()
            yield
        finally:
            self.speech_sessions -= 1

    def pause_review(self):
        if self.pause_task is None or self.pause_task.done():
            self.pause_task = asyncio.create_task(self.close())

    def check_memory_budget(self, force=False):
        now = time.monotonic()
        if not force and now - self.last_memory_check < 1:
            return
        self.last_memory_check = now
        pressure = system_memory_pressure_level()
        if pressure in (2,4):
            self.system_pressure_limited = True
            self.pause_review()
        elif pressure == 1 and self.system_pressure_limited:
            self.system_pressure_limited = False
            self.cooldown_until = max(self.cooldown_until, now + 15)
        available = available_memory_mb()
        plan_cache_budget(available,pressure)
        if available is not None and available < 3072:
            self.memory_budget_limited = True
            self.cooldown_until = max(self.cooldown_until, now + 30)
            self.pause_review()
        elif available is not None and available >= 6144 and now >= self.cooldown_until:
            self.memory_budget_limited = False

    def note_decode(self, elapsed_ms, audio_ms, backlog_packets):
        self.check_memory_budget()
        # Optional review cannot compete with an ASR stream falling behind.
        # Yield before a large review prefill turns a nearly occupied speech
        # lane into a visible stall. Review remains available with real slack;
        # the acoustic target, context and precision are never reduced.
        if elapsed_ms > max(180, audio_ms * .7) and backlog_packets >= 8:
            self.latency_limited = True
            self.healthy_decodes = 0
            self.cooldown_until = max(self.cooldown_until, time.monotonic() + 30)
            self.pause_review()
            return True
        if elapsed_ms < max(160, audio_ms * .7) and backlog_packets < 8:
            self.healthy_decodes += 1
            if self.healthy_decodes >= 8 and time.monotonic() >= self.cooldown_until:
                self.latency_limited = False
        else:
            self.healthy_decodes = 0
        return self.realtime_limited

    async def set_memory_pressure(self, elevated):
        was_pressured = self.memory_pressure
        self.memory_pressure = elevated
        if elevated:
            self.healthy_decodes = 0
            await self.close()
        elif was_pressured:
            # A normal notification is not permission to immediately compete
            # with the next first word: wait for a short quiet recovery period.
            self.cooldown_until = max(self.cooldown_until, time.monotonic() + 15)

    async def prepare(self):
        self.check_memory_budget()
        if not self.enabled or self.realtime_limited:
            return False
        self.last_request = time.monotonic()
        while models.main_llm_loading:
            if not self.enabled or self.realtime_limited:
                return False
            await asyncio.sleep(0.01)
        if not self.enabled or self.realtime_limited:
            return False
        if models.active_llm in models.loaded:
            if self.process or (self.start_task and not self.start_task.done()):
                await self.close()
            return True
        if self.process and self.model_id != models.active_llm:
            await self.close()
        if not self.enabled or self.realtime_limited:
            return False
        if self.ready and self.process and self.process.returncode is None:
            return True
        available = available_memory_mb()
        if available is not None and available < 6144:
            self.cooldown_until = max(self.cooldown_until,time.monotonic()+15)
            return False
        if self.start_task is None or self.start_task.done():
            self.start_task = asyncio.create_task(self.start())
        return await asyncio.shield(self.start_task)

    async def start(self):
        from .context_correction import cached_model_available
        if not self.enabled or self.realtime_limited or not cached_model_available():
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
        if not await self.prepare() or self.realtime_limited or not self.enabled:
            raise RuntimeError('Local correction model is not ready')
        if models.active_llm in models.loaded:
            from . import llm, context_correction
            result = ''
            cancelled = threading.Event()
            self.main_cancellations.add(cancelled)
            try:
                async for delta in llm.stream_reply(
                    [dict(role='user',content=json.dumps({'transcript':text[-900:]},ensure_ascii=False))],
                    context_correction.SYSTEM,cancelled,128):
                    result += delta
            finally:
                cancelled.set()
                self.main_cancellations.discard(cancelled)
            return result
        async with self.lock:
            process = self.process
            if self.realtime_limited or process is None or process.returncode is not None:
                raise RuntimeError('Local correction is paused for realtime input')
            self.request_id += 1
            identifier = self.request_id
            process.stdin.write((json.dumps({'id':identifier,'text':text[-900:]},ensure_ascii=False)+'\n').encode())
            await process.stdin.drain()
            try:
                while line := await process.stdout.readline():
                    try:
                        response = json.loads(line)
                    except ValueError:
                        continue
                    # A prior session may have cancelled its wait. Never use its reply.
                    if isinstance(response,dict) and response.get('id') == identifier:
                        self.memory_mb = response.get('memory_mb',self.memory_mb)
                        return str(response.get('response',''))
            except asyncio.CancelledError:
                # Cancel the GPU generation too, rather than just its reader.
                if process.returncode is None and process.stdin:
                    try:
                        process.stdin.write((json.dumps({'cancel':identifier})+'\n').encode())
                        await process.stdin.drain()
                    except (OSError, RuntimeError, ValueError):
                        pass
                raise
            self.ready = False
            return '{"edits":[]}'

    async def close(self):
        for token in self.main_cancellations:
            token.set()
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
