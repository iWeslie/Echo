import json
from types import SimpleNamespace
import numpy as np
import pytest
from safetensors import safe_open
from safetensors.numpy import load_file, save_file
from voicedock import qwen_reference as cache


class MX:
    eval = staticmethod(lambda *args: None)
    save_safetensors = staticmethod(lambda path, arrays, metadata: save_file(arrays, path, metadata=metadata))

    @staticmethod
    def load(path, return_metadata=False):
        with safe_open(path, framework="numpy") as file:
            return load_file(path), file.metadata()


def fixture():
    conv = SimpleNamespace(_buffer=None, _overflow=None)
    decoder = SimpleNamespace(named_modules=lambda: [("conv", conv)],
        pre_transformer=SimpleNamespace(make_cache=lambda: [None]))
    reference = dict(codes=np.ones((1, 16, 90), np.int32),
        **{name: np.ones((1, 2, 4), np.float32) for name in ("text", "codec", "prefix", "eos", "pad", "bos", "speaker")},
        decoder=([(conv, "_buffer", np.arange(5, dtype=np.float32))],
                 [(np.ones((1, 1, 3, 4), np.float32), np.ones((1, 1, 3, 4), np.float32))]))
    return decoder, reference


def test_reference_cache_round_trip_binds_to_new_decoder_and_exact_identity(tmp_path):
    path = tmp_path / "reference.safetensors"
    decoder, ref = fixture()
    cache.save(MX, path, "voice-model-language-revision", decoder, ref)
    fresh, _ = fixture()
    restored = cache.restore(MX, path, "voice-model-language-revision", fresh)
    assert restored is not None
    assert restored["decoder"][0][0][0] is dict(fresh.named_modules())["conv"]
    for name in ("codes", "text", "codec", "prefix", "eos", "pad"):
        np.testing.assert_array_equal(ref[name], restored[name])
    np.testing.assert_array_equal(restored["decoder"][0][0][2], np.arange(5))
    assert cache.restore(MX, path, "changed-reference-or-model", fresh) is None
    assert not list(tmp_path.glob(".reference-*"))


@pytest.mark.parametrize("damage", ["broken-file", "missing-tensor", "unknown-module", "invalid-attribute", "cache-count", "code-shape"])
def test_invalid_reference_cache_recomputes_instead_of_reusing(damage, tmp_path):
    path = tmp_path / "reference.safetensors"
    decoder, ref = fixture()
    cache.save(MX, path, "key", decoder, ref)
    if damage == "broken-file":
        path.write_bytes(b"not a tensor file")
    else:
        tensors, metadata = MX.load(path)
        layout = json.loads(metadata["layout"])
        if damage == "missing-tensor": tensors.pop("eos")
        if damage == "unknown-module": layout["buffers"][0][0] = "removed"
        if damage == "invalid-attribute": layout["buffers"][0][1] = "other"
        if damage == "cache-count": layout["caches"] = []
        if damage == "code-shape": tensors["codes"] = np.zeros((1, 2, 4), np.int32)
        metadata["layout"] = json.dumps(layout)
        save_file(tensors, path, metadata=metadata)
    assert cache.restore(MX, path, "key", decoder) is None


def test_cache_is_optional_and_bounded(tmp_path, monkeypatch):
    decoder, ref = fixture()
    assert cache.restore(MX, tmp_path / "absent", "key", decoder) is None
    assert cache.restore(MX, None, "key", decoder) is None
    monkeypatch.setattr(cache, "LIMIT", 1)
    path = tmp_path / "reference.safetensors"
    cache.save(MX, path, "key", decoder, ref)
    assert not path.exists()
