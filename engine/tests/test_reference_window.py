import hashlib
import numpy as np
import soundfile as sf
import pytest
from voicedock.reference_window import choose, prepare


TEXT = "今天来测试这个声音，明天接着说。"
WORDS = [dict(text="今天来测试这个声音", start=.16, end=2.72),
         dict(text="明天接着说", start=2.96, end=6.64)]


def test_only_complete_aligned_phrase_inside_a_pause_is_selected():
    assert choose(WORDS, TEXT, 7.2) == dict(frames=36, text="今天来测试这个声音，")
    assert choose(WORDS, "不同的文字", 7.2) is None
    assert choose(WORDS, TEXT, 3.5) is None
    assert choose([dict(WORDS[0], end=2.9), WORDS[1]], TEXT, 7.2) is None
    assert choose([dict(WORDS[0], end=3.1), WORDS[1]], TEXT, 7.2) is None


@pytest.mark.parametrize("bad", [float('nan'), float('inf'), -1])
def test_invalid_alignment_cannot_be_used_as_a_cut_point(bad):
    assert choose([dict(WORDS[0], start=bad), WORDS[1]], TEXT, 7.2) is None


def test_derived_manifest_is_reused_and_original_reference_is_unchanged(tmp_path):
    audio = tmp_path / "ref.wav"
    sf.write(audio, np.zeros(7*24000, np.float32), 24000)
    original = hashlib.sha256(audio.read_bytes()).digest()
    calls = []
    def align(samples, text):
        calls.append(text)
        return WORDS
    folder = tmp_path / "cache"
    first = prepare(audio, TEXT, align, folder, "revision1")
    second = prepare(audio, TEXT, align, folder, "revision1", allow_compute=False)
    assert first == second == dict(frames=36, text="今天来测试这个声音，")
    assert calls == [TEXT]
    assert hashlib.sha256(audio.read_bytes()).digest() == original
    assert prepare(audio, TEXT, align, folder, "revision2", allow_compute=False) is None
