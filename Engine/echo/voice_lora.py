"""Voice-bound, reversible LoRA preview on the serial TTS owner.

Base projections remain untouched. Switching voice removes every wrapper and
invalidates the compiled streaming runtime; reference caches have an adapter
namespace even when two voice records contain identical reference PCM.
"""
import hashlib
import json
from pathlib import Path
from . import store
from .voice_training_data import review_digest,require_training_ready


RECIPE=dict(rank=4,scale=2,last_layers=4,targets=['q_proj','v_proj'],seed=7301)


from . import confirmed_material


def configuration(reference,transcript,model_id,revision):
    reference=Path(reference).resolve()
    try: relative=reference.relative_to((store.ROOT/'voices').resolve())
    except ValueError:return None
    if len(relative.parts)<3:return None
    vid=relative.parts[0]
    try:voice=store.voice(vid)
    except ValueError:return None
    option=voice.get('fine_tune') or {}
    if not option.get('enabled'):return None
    if option.get('status') not in ('preview','accepted'):raise ValueError('音色微调状态无效')
    folder=store.ROOT/'voices'/vid
    if not any(reference==(folder/r['audio']).resolve() and transcript==r['text'] for r in voice['references']):
        raise ValueError('微调参考录音或原文与当前音色不一致')
    manifest_path=folder/'adapter/manifest.json';weights=folder/'adapter/adapter.safetensors'
    if not 0<manifest_path.stat().st_size<262144 or not 0<weights.stat().st_size<4*1048576:
        raise ValueError('音色微调文件异常')
    manifest=json.loads(manifest_path.read_text())
    if manifest.get('model')!=model_id:raise ValueError('此微调音色需要使用训练时的高质量语音合成档位')
    digest=hashlib.sha256(weights.read_bytes()).hexdigest()
    review_path=folder/'source-review.json'
    review=json.loads(review_path.read_text()) if review_path.exists() else None
    require_training_ready(review)
    binding=manifest.get('source_binding',{})
    if (manifest.get('error') or manifest.get('voice_id')!=vid or manifest.get('revision')!=revision
        or manifest.get('reference_sha256')!=hashlib.sha256(reference.read_bytes()).hexdigest()
        or manifest.get('adapter_sha256')!=digest or option.get('sha256')!=digest
        or manifest.get('lora')!=RECIPE or manifest.get('validation_improved') is not True
        or not manifest.get('frozen_adapted_bases_unchanged') or not manifest.get('reference_unchanged')
        # An assembled reference (assembled_reference.py) has no studio anchor clip; its
        # provenance was proven per clip when the dataset was prepared.
        or (not binding.get('anchor_clip_id') and binding.get('kind')!='assembled')
        or binding.get('project_id')!=(voice.get('source') or {}).get('project_id')
        or (manifest.get('material_sha256') is not None
            and manifest['material_sha256']!=confirmed_material.digest(confirmed_material.load(folder)))
        or min(binding.get('target_correlation',0),binding.get('reference_correlation',0))<.995
        or review is None or manifest.get('source_review_sha256')!=review_digest(review)):
        raise ValueError('微调权重不匹配当前音色、基座或最新素材审核，已停止合成')
    identity=hashlib.sha256(json.dumps([vid,model_id,revision,digest,review_digest(review)]).encode()).hexdigest()
    return dict(identity=identity,voice_id=vid,sha256=digest,weights=weights,status=option['status'])


def restore(model):
    changed=bool(getattr(model,'_vd_voice_adapter_key',None))
    for parent,name,base in getattr(model,'_vd_voice_adapter_originals',[]):setattr(parent,name,base)
    model._vd_voice_adapter_originals=[]
    model._vd_voice_adapter_key=None
    model._vd_voice_adapter_voice_id=None
    model._vd_voice_adapter_sha256=None
    return changed


def select(model,reference,transcript,model_id,revision):
    option=configuration(reference,transcript,model_id,revision)
    key=option['identity'] if option else None
    if getattr(model,'_vd_voice_adapter_key',None)==key:return False,key
    changed=restore(model)
    if option is None:return changed,None
    import mlx.core as mx
    from mlx.utils import tree_flatten
    from mlx_lm.tuner.lora import LoRALinear
    talker=model.talker
    if len(talker.model.layers)!=28:raise ValueError('微调基座结构与训练记录不一致')
    weights=mx.load(str(option['weights']));pending=[];expected={}
    talker.freeze()
    for index in range(24,28):
        parent=talker.model.layers[index].self_attn
        for name in RECIPE['targets']:
            base=getattr(parent,name)
            wrapper=LoRALinear.from_base(base,r=4,dropout=0,scale=2);wrapper.linear.freeze()
            prefix=f'model.layers.{index}.self_attn.{name}.'
            parameters=dict(tree_flatten(wrapper.trainable_parameters()))
            expected.update({prefix+k:v.shape for k,v in parameters.items()})
            pending.append((parent,name,base,wrapper,prefix,parameters))
    if set(weights)!=set(expected) or any(weights[k].shape!=shape for k,shape in expected.items()):
        raise ValueError('微调张量名称或形状不匹配，未应用权重')
    # Validate and materialize every tensor before attaching any projection.
    for _,_,_,wrapper,prefix,parameters in pending:
        wrapper.load_weights([(name,weights[prefix+name]) for name in parameters],strict=False)
        mx.eval(wrapper.trainable_parameters())
    for parent,name,base,wrapper,_,_ in pending:setattr(parent,name,wrapper)
    model._vd_voice_adapter_originals=[(parent,name,base) for parent,name,base,_,_,_ in pending]
    model._vd_voice_adapter_key=key
    model._vd_voice_adapter_voice_id=option['voice_id']
    model._vd_voice_adapter_sha256=option['sha256']
    return True,key
