"""Strict voice/model-bound Breeze LoRA; Qwen adapters never enter this path."""
import hashlib
import json
from pathlib import Path
from . import store
from .breeze_options import MODEL_ID, REVISION, ACTIVATION_POLICY
from .voice_lora import restore
from .voice_training_data import review_digest, require_training_ready
from . import confirmed_material

RECIPE = dict(rank=4, scale=2, main_layers=8, depth_layers=2,
              targets=['q_proj', 'v_proj'], seed=8849)


def projections(model):
    for prefix, layers, count in [('backbone_model.layers', model.backbone_model.layers, RECIPE['main_layers']),
                                  ('depth_decoder.model.layers', model.depth_decoder.model.layers, RECIPE['depth_layers'])]:
        for index in range(len(layers)-count, len(layers)):
            for name in RECIPE['targets']:
                yield f'{prefix}.{index}.self_attn.{name}', layers[index].self_attn, name


def configuration(reference, transcript, enabled=True):
    if reference is None or not enabled:
        return None
    reference = Path(reference).resolve()
    try:
        relative = reference.relative_to((store.ROOT/'voices').resolve())
    except ValueError:
        return None
    if len(relative.parts) < 3:
        return None
    voice = store.voice(relative.parts[0])
    canonical = store.ROOT/'voices'/voice['id']/voice['references'][0]['audio']
    if reference != canonical.resolve():
        # An alternate delivery reference is still usable for zero-shot
        # cloning, but must not inherit an adapter bound to another recording.
        return None
    option = voice.get('breeze_fine_tune') or {}
    if not option.get('enabled'):
        return None
    identity_sha = option.get('sha256', '')
    if len(identity_sha) != 64 or any(char not in '0123456789abcdef' for char in identity_sha):
        raise ValueError('Breeze 微调摘要无效')
    folder = store.ROOT/'voices'/voice['id']
    adapter = folder/'breeze/adapters'/identity_sha
    manifest_file, weights = adapter/'manifest.json', adapter/'adapter.safetensors'
    if not 0 < manifest_file.stat().st_size < 262144 or not 0 < weights.stat().st_size < 8*1048576:
        raise ValueError('Breeze 微调文件异常')
    manifest = json.loads(manifest_file.read_text())
    digest = hashlib.sha256(weights.read_bytes()).hexdigest()
    review_file = folder/'source-review.json'
    review = json.loads(review_file.read_text()) if review_file.exists() else None
    require_training_ready(review)
    if (manifest.get('model') != MODEL_ID or manifest.get('revision') != REVISION
            or manifest.get('activation_policy') != ACTIVATION_POLICY
            or manifest.get('voice_id') != voice['id'] or manifest.get('lora') != RECIPE
            or manifest.get('reference_sha256') != hashlib.sha256(reference.read_bytes()).hexdigest()
            or manifest.get('reference_text') != transcript
            or manifest.get('source_review_sha256') != (review_digest(review) if review else None)
            or manifest.get('adapter_sha256') != digest or option.get('sha256') != digest
            or not manifest.get('validation_improved') or not manifest.get('frozen_bases_unchanged')
            or manifest.get('error') or not manifest.get('reference_unchanged')
            or manifest.get('codebooks') != 16 or manifest.get('validation_clips', 0) < 1
            # Adapters trained on confirmed extra material are bound to that record's
            # exact version; adapters that predate the record never read it.
            or (manifest.get('material_sha256') is not None
                and manifest['material_sha256'] != confirmed_material.digest(confirmed_material.load(folder)))):
        raise ValueError('Breeze 微调与当前音色、模型版本或审核素材不匹配，请重新训练')
    return dict(voice_id=voice['id'], sha256=digest, weights=weights,
                identity=voice['id']+':breeze:'+digest)


def select(model, reference, transcript, enabled=True):
    option = configuration(reference, transcript, enabled)
    key = option['identity'] if option else None
    if getattr(model, '_vd_voice_adapter_key', None) == key:
        return False, option
    changed = restore(model)
    if option is None:
        return changed, None
    import mlx.core as mx
    import numpy as np
    from mlx.utils import tree_flatten
    from mlx_lm.tuner.lora import LoRALinear
    weights = mx.load(str(option['weights']))
    pending, expected = [], {}
    model.freeze()
    for prefix, parent, name in projections(model):
        base = getattr(parent, name)
        wrapper = LoRALinear.from_base(base, r=RECIPE['rank'], dropout=0, scale=RECIPE['scale'])
        wrapper.linear.freeze()
        for field, parameter in tree_flatten(wrapper.trainable_parameters()):
            full = prefix+'.'+field
            expected[full] = parameter.shape
        pending.append((parent, name, base, wrapper, prefix))
    if set(expected) != set(weights) or any(weights[key].shape != shape for key, shape in expected.items()):
        raise ValueError('Breeze 微调张量结构不匹配')
    if any(not np.all(np.isfinite(np.asarray(value))) for value in weights.values()):
        raise ValueError('Breeze 微调权重不是有限数值')
    for parent, name, base, wrapper, prefix in pending:
        wrapper.load_weights([(key.removeprefix(prefix+'.'), value) for key, value in weights.items()
                              if key.startswith(prefix+'.')], strict=False)
        mx.eval(wrapper.trainable_parameters())
    for parent, name, base, wrapper, prefix in pending:
        setattr(parent, name, wrapper)
    model._vd_voice_adapter_originals = [(parent, name, base) for parent, name, base, _, _ in pending]
    model._vd_voice_adapter_key = key
    model._vd_voice_adapter_voice_id = option['voice_id']
    model._vd_voice_adapter_sha256 = option['sha256']
    return True, option
