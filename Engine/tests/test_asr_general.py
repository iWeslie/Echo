"""English recognition models read through mlx-audio: catalogue, loading route and the
window decoder that stands in for a streaming one. No weights are loaded here; the model
is a stand-in that answers with the words its audio length allows."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from echo import asr_general, asr_language
from echo.models import CATALOG, Models

RATE = asr_general.SAMPLE_RATE
ENGLISH = [item for item in CATALOG if item["role"] == "asr" and item.get("backend")]


class Spoken:
    """Says one more word of the sentence for every second of audio it is given."""
    backend = "parakeet"

    def __init__(self, sentence, flicker=None):
        self.words, self.flicker, self.calls = sentence.split(), flicker or {}, []

    def transcribe(self, audio, hint="", english=True):
        self.calls.append((len(audio), hint, english))
        words = self.words[:len(audio) // RATE]
        if words and len(words) in self.flicker:
            words = words[:-1] + [self.flicker[len(words)]]
        return " ".join(words)


def seconds(count):
    return np.zeros(int(count * RATE), dtype=np.float32)


def test_three_english_models_are_offered_and_pinned():
    assert [item["id"] for item in ENGLISH] == ["asr-parakeet-en", "asr-whisper-turbo", "asr-granite-ctc"]
    for item in ENGLISH:
        assert item["role"] == "asr"
        assert item["backend"] in asr_general.MODEL_TYPES
        assert len(item["revision"]) == 40 and set(item["revision"]) <= set("0123456789abcdef")
        assert "en" in item["languages"]
        assert 0.5 < item["size_gb"] < 4
        assert not any("㐀" <= c <= "鿿" for c in item["name"])
    # The two Qwen sizes stay first, so an existing choice and the default do not move.
    assert [item["id"] for item in CATALOG if item["role"] == "asr"][:2] == ["asr-standard", "asr-light"]


def test_downloads_take_weights_and_text_files_but_never_scripts(monkeypatch, tmp_path):
    import huggingface_hub
    seen = {}

    def fake(repo, **options):
        seen.update(repo=repo, **options)
        return str(tmp_path)

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fake)
    models = Models()
    models.download_source = "modelscope"  # Not on that list: still fetched from the publisher.
    assert models.download("asr-granite-ctc") == str(tmp_path)
    entry = models.entry("asr-granite-ctc")
    assert seen["repo"] == entry["repo"] and seen["revision"] == entry["revision"]
    assert seen["endpoint"] == "https://huggingface.co" and seen["token"] is False
    import fnmatch
    allowed = lambda name: any(fnmatch.fnmatch(name, pattern) for pattern in seen["allow_patterns"])
    assert all(allowed(name) for name in ["config.json", "model.safetensors", "tokenizer.json", "tokenizer.model", "vocab.txt"])
    assert not any(allowed(name) for name in ["modeling_ctc_conformer.py", "granite_encoder.py", "model.sig", "run.sh"])
    assert models.states["asr-granite-ctc"] == "installed"


def test_an_english_model_loads_through_its_own_route_and_replaces_the_previous_one(monkeypatch, tmp_path):
    models = Models()
    models.paths["asr-parakeet-en"] = str(tmp_path)
    models.loaded["asr-standard"] = object()
    loaded = {}
    monkeypatch.setattr(asr_general, "load", lambda path, backend: loaded.setdefault("model", SimpleNamespace(backend=backend, path=str(path))))
    monkeypatch.setattr("echo.memory_usage.configure_cache", lambda: None)
    models.load("asr-parakeet-en")
    assert models.active_asr == "asr-parakeet-en"
    assert models.loaded["asr-parakeet-en"].backend == "parakeet"
    assert "asr-standard" not in models.loaded
    assert models.states["asr-parakeet-en"] == "loaded"


def test_a_downloaded_english_model_is_found_again_after_a_restart(monkeypatch, tmp_path):
    """Only part of the repository is on disk, so the lookup asks for that same part."""
    import huggingface_hub
    seen = {}

    def fake(repo, **options):
        seen.update(repo=repo, **options)
        return str(tmp_path)

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fake)
    monkeypatch.setattr(asr_general, "load", lambda path, backend: SimpleNamespace(backend=backend, path=str(path)))
    monkeypatch.setattr("echo.memory_usage.configure_cache", lambda: None)
    models = Models()  # A new engine process: no path remembered from the download.
    models.load("asr-parakeet-en")
    assert seen["local_files_only"] is True
    assert seen["allow_patterns"] == asr_general.DOWNLOAD_PATTERNS
    assert models.loaded["asr-parakeet-en"].path == str(tmp_path)


def test_each_family_is_named_to_the_loader(monkeypatch):
    import mlx_audio.stt.utils as utils
    calls = []
    monkeypatch.setattr(utils, "load_model", lambda path, **options: calls.append((path, options)) or object())
    for backend in asr_general.MODEL_TYPES:
        assert asr_general.load("/models/x", backend).backend == backend
    assert [options["model_type"] for _, options in calls] == ["parakeet", "whisper", "granite_speech5_ctc"]


def test_each_family_is_called_the_way_its_generate_expects():
    import mlx.core as mx
    seen = []

    def generate(audio, **options):
        seen.append((type(audio), options))
        return SimpleNamespace(text="  hello   world \n")

    raw = SimpleNamespace(generate=generate)
    assert asr_general.GeneralASRModel(raw, "parakeet").transcribe(seconds(2)) == "hello world"
    assert seen[-1] == (mx.array, {})
    asr_general.GeneralASRModel(raw, "parakeet").transcribe(seconds(31))
    assert seen[-1][1] == {"chunk_duration": 30.0}
    asr_general.GeneralASRModel(raw, "whisper").transcribe(seconds(2), "Echo Qwen", english=True)
    assert seen[-1] == (np.ndarray, dict(verbose=False, language="en", initial_prompt="Echo Qwen", word_timestamps=False))
    asr_general.GeneralASRModel(raw, "whisper").transcribe(seconds(2), "", english=False)
    assert seen[-1][1]["language"] is None and seen[-1][1]["initial_prompt"] is None
    before = len(seen)
    assert asr_general.GeneralASRModel(raw, "granite-ctc").transcribe(seconds(65)) == "hello world hello world hello world"
    assert len(seen) - before == 3 and seen[-1] == (np.ndarray, {})
    # Nothing worth reading: no model call at all.
    assert asr_general.GeneralASRModel(raw, "whisper").transcribe(seconds(0.05)) == ""
    assert len(seen) - before == 3


def test_the_installed_models_take_the_arguments_this_code_passes():
    """Read the installed mlx-audio signatures, so an upgrade that renames one fails here."""
    import inspect
    from mlx_audio.stt.models.granite_speech5_ctc.granite_speech5 import Model as Granite
    from mlx_audio.stt.models.parakeet.parakeet import Model as Parakeet
    from mlx_audio.stt.models.whisper.whisper import Model as Whisper
    from mlx_audio.stt.utils import MODEL_REMAPPING
    assert "chunk_duration" in inspect.signature(Parakeet.generate).parameters
    whisper = inspect.signature(Whisper.generate).parameters
    assert {"language", "initial_prompt", "word_timestamps", "verbose"} <= set(whisper)
    assert "audio" in inspect.signature(Granite.generate).parameters
    assert MODEL_REMAPPING["parakeet"] == "parakeet" and MODEL_REMAPPING["granite_speech5_ctc"] == "granite_speech5_ctc"


def test_words_two_readings_agree_on_are_the_stable_part():
    assert asr_general.agreed_prefix("", "the quick") == 0
    assert asr_general.agreed_prefix("the quick brown", "the quick brow fox") == len("the quick")
    assert asr_general.agreed_prefix("the quick", "the quick brown") == len("the quick")
    assert asr_general.agreed_prefix("a b", "c d") == 0


def test_live_text_grows_and_only_repeated_words_become_stable():
    model = Spoken("the quick brown fox jumps", flicker={2: "quack"})
    decoder = asr_general.WindowDecoder(model, "hint", english=True)
    partials = []
    decoder.partial_callback = lambda text, stable: partials.append((text, stable))
    # Less than one refresh of new audio: nothing is read yet, nothing is lost.
    assert decoder.feed(seconds(0.4)) == ("", "")
    assert decoder.pending_samples == int(0.4 * RATE) and model.calls == []
    assert decoder.feed(seconds(0.6)) == ("the", "")
    assert decoder.feed(seconds(1)) == ("the quack", "the")       # A wrong last word is shown, not kept.
    assert decoder.feed(seconds(1)) == ("the quick brown", "the")  # The correction is not stable until repeated.
    assert decoder.feed(seconds(1)) == ("the quick brown fox", "the quick brown")
    assert partials[-1] == ("the quick brown fox", len("the quick brown"))
    assert all(call[1:] == ("hint", True) for call in model.calls)
    text, metrics = decoder.finish()
    assert text == "the quick brown fox"
    assert metrics["backend"] == "parakeet" and metrics["window_readings"] == 5 and metrics["audio_ms"] == 4000


def test_release_reads_everything_that_was_captured():
    model = Spoken("one two three four")
    decoder = asr_general.WindowDecoder(model)
    decoder.feed(seconds(1))
    decoder.finalizing = True
    assert decoder.feed(seconds(0.3), True)[0] == "one"
    decoder.feed(seconds(2.7), True)
    text, _ = decoder.finish()
    assert text == "one two three four"
    assert model.calls[-1][0] == 4 * RATE  # The final reading covers the whole phrase.


def test_a_phrase_longer_than_one_window_keeps_its_text_until_the_final_reading():
    model = Spoken(" ".join(f"w{i}" for i in range(40)))
    decoder = asr_general.WindowDecoder(model)
    shown, _ = decoder.feed(seconds(29), True)
    assert len(shown.split()) == 29
    calls = len(model.calls)
    assert decoder.feed(seconds(3), True)[0] == shown  # Past the window: no partial reading.
    assert len(model.calls) == calls and decoder.pending_samples == 0
    text, _ = decoder.finish()
    assert len(text.split()) == 32 and model.calls[-1][0] == 32 * RATE


def test_refresh_slows_down_to_what_the_model_can_keep_up_with():
    decoder = asr_general.WindowDecoder(Spoken("a b c"))
    assert decoder.next_feed_samples == int(asr_general.REFRESH_SECONDS * RATE)
    decoder.last_ms = 2000
    assert decoder.next_feed_samples == 3 * RATE


def test_transcribe_routes_by_model_kind_and_passes_the_language(monkeypatch):
    models = Models()
    model = Spoken("hello there")
    models.loaded["asr-parakeet-en"] = model
    models.active_asr = "asr-parakeet-en"
    monkeypatch.setattr(asr_language, "_selected", "en")
    assert models.transcribe(seconds(2), {"hotwords": ["Echo"]}) == "hello there"
    assert model.calls[-1] == (2 * RATE, "Echo", True)
    monkeypatch.setattr(asr_language, "_selected", "zh")
    models.transcribe(seconds(1))
    assert model.calls[-1][2] is False


def test_recognition_language_names_what_qwen_is_told():
    assert asr_language.forced_language() == "Chinese"
    try:
        asr_language.select("en")
        assert asr_language.selected() == "en" and asr_language.forced_language() == "English"
        with pytest.raises(ValueError):
            asr_language.select("fr")
        assert asr_language.selected() == "en"
    finally:
        asr_language.select("zh")


def test_live_decoder_picks_the_window_decoder_for_an_english_model(monkeypatch):
    from echo import asr
    model = Spoken("hi")
    monkeypatch.setattr(asr.models, "load", lambda mid: None)
    monkeypatch.setattr(asr.models, "loaded", {"asr-parakeet-en": model})
    monkeypatch.setattr(asr.models, "active_asr", "asr-parakeet-en")
    monkeypatch.setattr(asr_language, "_selected", "en")
    decoder = asr.live_decoder({"hotwords": ["Echo", "Qwen"]})
    assert isinstance(decoder, asr_general.WindowDecoder)
    assert decoder.hint == "Echo Qwen" and decoder.english is True
    # A Qwen model keeps its own streaming decoder.
    made = []
    monkeypatch.setattr(asr, "Decoder", lambda context: made.append(context) or "qwen")
    monkeypatch.setattr(asr.models, "active_asr", "asr-standard")
    assert asr.live_decoder({"a": 1}) == "qwen" and made == [{"a": 1}]
