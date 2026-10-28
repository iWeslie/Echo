"""Offline MLX language model. Every decode step yields the Metal executor."""

import asyncio
import os
import time
from .models import models, compute

_generation_lock = asyncio.Lock()


class ReplyCache:
    def __init__(self):
        self.model = None
        self.cache = None
        self.tokens = []
        self.reused_tokens = 0

    def trim(self):
        if self.cache:
            from mlx_lm.models.cache import trim_prompt_cache
            offset = self.cache[0].offset
            if offset > len(self.tokens):
                trim_prompt_cache(self.cache, offset - len(self.tokens))


def _begin(messages, system, max_tokens, state):
    from mlx_lm import stream_generate
    from mlx_lm.sample_utils import make_sampler
    from mlx_lm.models.cache import make_prompt_cache, trim_prompt_cache, can_trim_prompt_cache
    from mlx_lm.utils import common_prefix_len

    models.load(models.active_llm)
    models.last_llm = time.monotonic()
    model, tokenizer = models.loaded[models.active_llm]
    # Bound conversation context before tokenization; no network or remote code.
    history = [dict(role=x["role"], content=str(x["content"])[-3000:]) for x in messages[-20:]]
    while sum(len(x["content"]) for x in history) > 8000 and len(history) > 1:
        history.pop(0)
    if history and history[0]["role"] != "user":
        history.pop(0)
    prompt = tokenizer.apply_chat_template(
        [dict(role="system", content=system), *history],
        tokenize=True, add_generation_prompt=True, enable_thinking=False,
    )
    if state.model is not model or state.cache is None or not can_trim_prompt_cache(state.cache):
        state.model, state.cache, state.tokens = model, make_prompt_cache(model), []
    shared = min(common_prefix_len(state.tokens, prompt), max(0, len(prompt) - 1))
    offset = state.cache[0].offset
    shared = min(shared, offset)
    if offset > shared:
        trim_prompt_cache(state.cache, offset - shared)
    state.reused_tokens = shared
    state.tokens = prompt
    return stream_generate(
        model, tokenizer, prompt[shared:], max_tokens=max_tokens, prompt_cache=state.cache,
        sampler=make_sampler(temp=0), prefill_step_size=512,
    )


def _step(iterator):
    # StopIteration must not cross an asyncio Future.
    item = next(iterator, None)
    return item.text if item is not None else None


def _end(iterator, state):
    import types
    # mlx-lm wraps generate_step in a generator expression. Explicitly close
    # nested generators here so their mx.stream context exits on the Metal thread.
    seen = set()

    def close(gen):
        if id(gen) in seen:
            return
        seen.add(id(gen))
        frame = gen.gi_frame
        if frame:
            for item in list(frame.f_locals.values()):
                if isinstance(item, types.GeneratorType):
                    close(item)
        gen.close()

    close(iterator)
    state.trim()
    from .memory_usage import trim_cache
    trim_cache()


async def stream_reply(messages, system, cancelled, max_tokens=256, cache=None):
    async with _generation_lock:
        if cancelled.is_set():
            return
        state = cache or ReplyCache()
        # Hand ownership to the foreground engine before loading the same LLM.
        # A later correction reuses this instance instead of duplicating weights.
        if not os.getenv('VOICEDOCK_CORRECTION_MODEL') and models.active_llm not in models.loaded:
            from .context_worker_client import worker
            models.main_llm_loading = True
            try:
                await worker.close()
                if cancelled.is_set():
                    return
                iterator = await compute(_begin, messages, system, max_tokens, state)
            finally: models.main_llm_loading = False
        else:
            iterator = await compute(_begin, messages, system, max_tokens, state)
        try:
            while not cancelled.is_set():
                delta = await compute(_step, iterator)
                if delta is None:
                    break
                if delta and not cancelled.is_set():
                    yield delta
        finally:
            closer = asyncio.create_task(compute(_end, iterator, state))
            while not closer.done():
                try:
                    await asyncio.shield(closer)
                except asyncio.CancelledError:
                    continue
            closer.result()


async def tidy(text, cancelled):
    system = "整理语音转写：只修正标点、明显错字和口头重复。保留原意、语言和专有名词，不回答问题。只输出整理后的原文。"
    result = ""
    async for delta in stream_reply([dict(role="user", content=text)], system, cancelled, 512):
        result += delta
    return result.strip() or text
