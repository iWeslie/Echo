"""Guard against Breeze running on after its text: "超长音".

Breeze samples one first-codebook token per 80 ms frame (12.5 Hz); the end of
a sentence is only the end token winning that sample. Measured on weslie2
(Artifacts/qa/breeze-long-2026-11): some sentences, once their words are
spoken, keep looping on voiced codes (a hum or drawn-out syllable for
seconds) or on silence codes before the end token finally wins, e.g. a 3 s
sentence that became 12 s. A text-length budget, as CosyVoice's
max_token_text_ratio and similar length limits do, counters exactly that:
once a sentence has produced 1.5x the frames its text needs plus 1.5 s, the
end token's logit is raised by `step` per further frame, so the model stops at
its next natural end instead of running on. Nothing is cut: speech still ends
only where the model samples the end token. Normal sentences (median 1.3x
their estimate) never reach the budget, so their codes stay bit-identical.

Repetition-aware redraw (VALL-E 2) was tried and rejected: the loops alternate
between several silence codes, so redrawing one only selected another, while
it changed 52 of 280 normal sentences.

VOICEDOCK_BREEZE_HOLD_GUARD=0 turns the guard off (previous behaviour).
"""
import os
import re

FRAME_RATE = 12.5
# 0.20 s per syllable is the natural rate of the 167 confirmed clips.
SECONDS_PER_SYLLABLE = 0.21


def _number(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return float(default)


def enabled():
    return os.environ.get('VOICEDOCK_BREEZE_HOLD_GUARD', '1') == '1'


def syllables(text):
    han = len(re.findall(r'[一-鿿]', text))
    digits = len(re.findall(r'[0-9]', text))
    latin = sum(len(word) if word.isupper() else max(1, round(len(word) / 3))
                for word in re.findall(r'[A-Za-z]+', text))
    return han + digits + latin


class HoldGuard:
    """Per-sentence state: `bias(frames)` before sampling the first codebook."""

    def __init__(self, text, on=None):
        self.on = enabled() if on is None else on
        expected = max(1, syllables(text)) * SECONDS_PER_SYLLABLE * FRAME_RATE
        # Budget: 1.5x the natural length plus 1.5 s (short exclamations, fillers,
        # sound actions such as [笑] legitimately run long).
        self.budget = round(_number('VOICEDOCK_BREEZE_EOS_RATIO', 1.5) * expected
                            + _number('VOICEDOCK_BREEZE_EOS_SLACK_S', 1.5) * FRAME_RATE)
        self.step = _number('VOICEDOCK_BREEZE_EOS_STEP', 0.5)
        self.biased = 0

    def bias(self, frames):
        """Additive logit for the end token before frame `frames` (0 if none)."""
        if not self.on or frames < self.budget:
            return 0.0
        self.biased += 1
        return self.step * (frames - self.budget + 1)

    def metrics(self):
        return dict(on=self.on, budget_frames=self.budget, eos_biased_frames=self.biased)


def end_bias(logits, eos, value):
    """Return `logits` with `value` added to the end token (MLX, no sync)."""
    if not value:
        return logits
    import mlx.core as mx
    width = logits.shape[-1]
    offset = mx.where(mx.arange(width) == eos, mx.array(value, logits.dtype), mx.array(0, logits.dtype))
    return logits + offset
