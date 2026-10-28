"""One bounded, non-pickle reference-condition cache per installed model.

Contains only conditions derived from the user's reference, never target text
or generated utterances. Atomic replacement keeps loaded mappings immutable.
An absent, incompatible or damaged cache is optional and gets recomputed.
"""
import json
import os
from pathlib import Path
import tempfile
from safetensors import SafetensorError

LIMIT = 64 * 1048576


def restore(mx, path, key, decoder):
    if path is None:
        return None
    path = Path(path)
    try:
        if not 0 < path.stat().st_size <= LIMIT:
            return None
        arrays, metadata = mx.load(path, return_metadata=True)
        if metadata.get("identity") != key or sum(x.nbytes for x in arrays.values()) > LIMIT:
            return None
        manifest = json.loads(metadata["layout"])
        modules = dict(decoder.named_modules())
        buffers = []
        for i, (module, attr) in enumerate(manifest["buffers"]):
            if attr not in ("_buffer", "_overflow") or not hasattr(modules[module], attr):
                return None
            buffers.append((modules[module], attr, arrays[f"b{i}"]))
        lengths = manifest["caches"]
        if len(lengths) != len(decoder.pre_transformer.make_cache()):
            return None
        states = [tuple(arrays[f"c{i}_{j}"] for j in range(n)) for i, n in enumerate(lengths)]
        names = ("codes", "text", "codec", "prefix", "eos", "pad", "bos", "speaker")
        result = {name: arrays[name] for name in names}
        if result["codes"].ndim != 3 or result["codes"].shape[:2] != (1, 16):
            return None
        if any(result[name].ndim != 3 or result[name].shape[0] != 1 for name in names[1:]):
            return None
        mx.eval(list(arrays.values()))
        result["decoder"] = (buffers, states)
        return result
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError, IndexError, SafetensorError):
        return None


def save(mx, path, key, decoder, reference):
    if path is None:
        return
    temporary = None
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        arrays = {name: value for name, value in reference.items() if name != "decoder"}
        names = {id(module): name for name, module in decoder.named_modules()}
        buffers, caches = reference["decoder"]
        layout = dict(buffers=[(names[id(module)], attr) for module, attr, _ in buffers],
                      caches=[len(state) for state in caches])
        arrays.update({f"b{i}": value for i, (_, _, value) in enumerate(buffers)})
        arrays.update({f"c{i}_{j}": value for i, state in enumerate(caches) for j, value in enumerate(state)})
        if sum(x.nbytes for x in arrays.values()) > LIMIT:
            return
        fd, temporary = tempfile.mkstemp(prefix=".reference-", suffix=".safetensors", dir=path.parent)
        os.close(fd)
        mx.save_safetensors(temporary, arrays, metadata=dict(identity=key, layout=json.dumps(layout)))
        os.replace(temporary, path)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError):
        pass
    finally:
        if temporary is not None:
            try:
                Path(temporary).unlink(missing_ok=True)
            except OSError:
                pass
