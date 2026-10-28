"""QA-only local proposal distillation. The complete original verifies speech.

This tool never installs a checkpoint, changes a voice record, plays sound,
or uses synthesized sound as identity training data. Its private reduced model
only proposes codec IDs; it must not be connected directly to an audio codec.
"""
import argparse,copy,gc,hashlib,json,os,random,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def write_json(path,value):
    path=Path(path);temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n');temporary.replace(path)


def save_tensors(path,values):
    import mlx.core as mx
    path=Path(path);temporary=path.with_name(path.stem+'-pending.safetensors')
    mx.save_safetensors(str(temporary),values);temporary.replace(path)


def slot(warning_minimum=6144):
    from voicedock import store
    from voicedock.memory_usage import available_memory_mb,system_memory_pressure_level
    status=store.ROOT/'dictation-status.json'
    if status.exists():
        current=json.loads(status.read_text())
        if current.get('stage') not in ('idle','finished','cancelled','error'):
            raise InterruptedError('Actual Fn dictation takes priority; proposal work deferred')
    available,pressure=available_memory_mb(),system_memory_pressure_level()
    minimum=warning_minimum if pressure==2 else 4096
    if pressure not in (1,2) or available is None or available<minimum:
        raise InterruptedError(f'Proposal work deferred at pressure={pressure}, available_mb={available}')


def call(function,*arguments):
    from voicedock.scheduling import SpeechPriority
    slot();value=SpeechPriority(live_quality=0x11).run(function,arguments);slot();return value


def origin(args):
    from voicedock import store
    from voicedock.breeze_training import validate_dataset
    from voicedock.breeze_lora import configuration
    from voicedock.breeze_options import MODEL_ID,REVISION
    from voicedock.downloads import local_path,manifest as model_manifest
    from voicedock.models import models
    from huggingface_hub import snapshot_download
    manifest=json.loads((args.dataset/'dataset.json').read_text());validate_dataset(manifest,args.dataset)
    voice=store.voice(manifest['voice_id']);ref=voice['references'][0]
    reference=store.ROOT/'voices'/voice['id']/ref['audio']
    adapter=configuration(reference,ref['text'])
    identity=dict(model=MODEL_ID,revision=REVISION,voice_id=voice['id'],reference_sha256=hashlib.sha256(reference.read_bytes()).hexdigest(),adapter_sha256=adapter['sha256'] if adapter else None,dataset_sha256=hashlib.sha256((args.dataset/'dataset.json').read_bytes()).hexdigest())
    alternative=local_path(store.ROOT,MODEL_ID)
    model_path=alternative if (alternative/'.verified.json').exists() else Path(snapshot_download(models.entry(MODEL_ID)['repo'],revision=REVISION,local_files_only=True,allow_patterns=list(model_manifest(MODEL_ID)['files'])))
    return manifest,reference,ref['text'],identity,model_path


def teacher_scores(model,states,codes,feature_layers=()):
    import mlx.core as mx
    from mlx_audio.lm.models.base import create_attention_mask
    depth=model.depth_decoder.model
    ids=codes[:,:-1]+mx.arange(15)*depth.vocab_size
    embeds=depth.embed_tokens(ids).astype(states.dtype)
    if depth.backbone_hidden_state_projector is not None:
        states=depth.backbone_hidden_state_projector(states)
    value=depth.inputs_embeds_projector(mx.concatenate([states[:,None,:],embeds],axis=1))
    mask=create_attention_mask(value,None)
    traces=[]
    for index,layer in enumerate(depth.layers):
        value=layer(value,mask,None)
        if index in feature_layers:traces.append(value)
    value=depth.norm(value)[:,1:,:]
    logits=mx.matmul(value.transpose(1,0,2),model.depth_decoder.codebooks_head.weight).transpose(1,0,2)
    return (logits,mx.stack(traces,axis=1)) if feature_layers else logits


def feature_name(row,layers):
    return row['id']+'-trace-'+'-'.join(map(str,layers))+'.safetensors'


def features(args):
    import mlx.core as mx
    from voicedock.breeze_stream import load_model
    from voicedock.breeze_lora import select
    manifest,reference,transcript,identity,path=origin(args)
    assert json.loads((args.cache/'identity.json').read_text())==identity
    model=None
    try:
        model=call(load_model,path,'training');call(select,model,reference,transcript)
        for index,row in enumerate(manifest['samples']):
            target=args.cache/feature_name(row,args.layers)
            if target.exists():continue
            data=mx.load(str(args.cache/(row['id']+'-teacher.safetensors')));parts=[]
            for offset in range(0,data['hidden'].shape[0],8):
                def one():
                    _,result=teacher_scores(model,data['hidden'][offset:offset+8],data['codes'][offset:offset+8],args.layers);mx.eval(result);return result
                parts.append(call(one))
            save_tensors(target,dict(features=mx.concatenate(parts,axis=0)))
            print(json.dumps({'stage':'features','done':index+1,'total':len(manifest['samples'])}),flush=True)
        origin(args)
    finally:
        model=None;gc.collect();mx.clear_cache()


def prepare(args):
    import mlx.core as mx
    from voicedock.breeze_stream import load_model,BreezeStream
    from voicedock.breeze_lora import select
    from voicedock import store
    manifest,reference,transcript,identity,path=origin(args)
    args.cache.mkdir(parents=True,exist_ok=True)
    info_file=args.cache/'identity.json'
    if info_file.exists():assert json.loads(info_file.read_text())==identity,'Proposal cache binding changed'
    else:write_json(info_file,identity)
    model=runtime=None
    try:
        missing=[row for row in manifest['samples'] if not (args.cache/(row['id']+'-encoded.safetensors')).exists()]
        if missing:
            model=call(load_model,path,'encoding');runtime=BreezeStream(model,store.ROOT,identity['revision'])
            for index,row in enumerate(missing):
                def encode():
                    codes=model._encode_reference(str(args.dataset/row['audio']))
                    prompt=runtime._prompt(row['text'],reference,transcript,'',None)
                    mx.eval(codes,prompt)
                    assert codes.shape[2]==16 and 1<=codes.shape[1]<=150
                    save_tensors(args.cache/(row['id']+'-encoded.safetensors'),dict(codes=codes,prompt=prompt))
                call(encode);print(json.dumps({'stage':'encoding','done':index+1,'remaining':len(missing)}),flush=True)
            runtime.clear();runtime=model=None;gc.collect();mx.clear_cache()
        missing=[row for row in manifest['samples'] if not (args.cache/(row['id']+'-teacher.safetensors')).exists()]
        if missing:
            model=call(load_model,path,'training');call(select,model,reference,transcript)
            for index,row in enumerate(missing):
                encoded=mx.load(str(args.cache/(row['id']+'-encoded.safetensors')))
                prompt,codes=encoded['prompt'],encoded['codes'];frames=codes.shape[1]
                def backbone():
                    acoustic=model.backbone_model.embed_tokens(codes).astype(prompt.dtype)
                    states=model.backbone_model(input_embeddings=mx.concatenate([prompt,acoustic],axis=1))
                    result=states[0,prompt.shape[1]-1:prompt.shape[1]-1+frames,:]
                    mx.eval(result);return result
                hidden=call(backbone);parts=[]
                for offset in range(0,frames,8):
                    def depth_step():
                        result=teacher_scores(model,hidden[offset:offset+8],codes[0,offset:offset+8]);mx.eval(result);return result
                    parts.append(call(depth_step))
                save_tensors(args.cache/(row['id']+'-teacher.safetensors'),dict(hidden=hidden,codes=codes[0],logits=mx.concatenate(parts,axis=0)))
                print(json.dumps({'stage':'teacher','done':index+1,'remaining':len(missing),'frames':frames}),flush=True)
        rows=[dict(id=row['id'],phase=row['phase'],file=row['id']+'-teacher.safetensors') for row in manifest['samples']]
        write_json(args.cache/'samples.json',rows)
        origin(args)  # Recheck current human review after the last GPU operation.
    finally:
        if runtime:runtime.clear()
        runtime=model=None;gc.collect();mx.clear_cache()


def student_from_teacher(teacher,recipe,trainable=True):
    """Private copy only; original teacher tensors and voice bindings stay fixed."""
    import mlx.core as mx
    import mlx.nn as nn
    from mlx.utils import tree_unflatten
    from mlx_lm.tuner.lora import LoRALinear
    student=copy.deepcopy(teacher.depth_decoder)
    student.model.layers=[student.model.layers[i] for i in recipe['layers']]
    replacements=[]
    for index,layer in enumerate(student.model.layers):
        for name,module in layer.named_modules():
            if not name:continue
            base=getattr(module,'linear',module)
            # A preexisting voice LoRA is folded into this private proposal
            # before quantization. Its production copy is never touched.
            if not isinstance(base,nn.QuantizedLinear) or name.endswith('.linear'):continue
            weight=mx.dequantize(base.weight,base.scales,base.get('biases'),group_size=base.group_size,bits=base.bits,mode=base.mode,dtype=mx.bfloat16)
            if hasattr(module,'lora_a'):weight=weight+(module.scale*(module.lora_a@module.lora_b).T).astype(weight.dtype)
            linear=nn.Linear(weight.shape[1],weight.shape[0],bias='bias' in base);linear.weight=weight
            if 'bias' in base:linear.bias=base.bias
            replacement=nn.QuantizedLinear.from_linear(linear,group_size=32,bits=recipe['bits'])
            replacements.append((f'model.layers.{index}.{name}',replacement))
    student.update_modules(tree_unflatten(replacements));mx.eval(student.parameters());student.freeze()
    for layer in student.model.layers:
        for parent,names in [(layer.self_attn,('q_proj','k_proj','v_proj','o_proj')),(layer.mlp,('gate_proj','up_proj','down_proj'))]:
            for name in names:
                base=getattr(parent,name)
                wrapper=LoRALinear.from_base(base,r=recipe['rank'],dropout=0,scale=recipe['scale']);wrapper.linear.freeze();setattr(parent,name,wrapper)
        layer.input_layernorm.unfreeze();layer.post_attention_layernorm.unfreeze()
    student.model.norm.unfreeze();student.codebooks_head.unfreeze()
    if not trainable:student.eval()
    return student


def train(args):
    import mlx.core as mx
    import mlx.nn as nn
    import mlx.optimizers as optim
    import numpy as np
    from mlx.utils import tree_flatten,tree_map
    from voicedock.breeze_stream import load_model
    from voicedock.breeze_lora import select
    manifest,reference,transcript,identity,path=origin(args)
    assert json.loads((args.cache/'identity.json').read_text())==identity
    rows=json.loads((args.cache/'samples.json').read_text())
    args.output.mkdir(parents=True,exist_ok=True)
    recipe=dict(layers=args.layers,bits=4,rank=args.rank,scale=2,seed=14117,feature_weight=args.feature_weight)
    recipe_file=args.output/'recipe.json'
    binding=dict(identity=identity,recipe=recipe,production_enabled=False,audio_played=False)
    if recipe_file.exists():assert json.loads(recipe_file.read_text())==binding
    else:write_json(recipe_file,binding)
    model=student=None
    report=dict(binding,history=[])
    began=time.perf_counter()
    try:
        model=call(load_model,path,'training');call(select,model,reference,transcript)
        mx.random.seed(recipe['seed']);student=call(student_from_teacher,model,recipe)
        vocab=model.vocab_size
        model=None;gc.collect();mx.clear_cache()
        phases={}
        for phase in ('training','validation'):
            selected=[row for row in rows if row['phase']==phase]
            items=[mx.load(str(args.cache/row['file'])) for row in selected]
            phases[phase]={key:mx.concatenate([item[key] for item in items],axis=0) for key in ('hidden','codes','logits')}
            phases[phase]['features']=mx.concatenate([mx.load(str(args.cache/feature_name(row,args.layers)))['features'] for row in selected],axis=0) if args.feature_weight else mx.zeros((phases[phase]['hidden'].shape[0],1),mx.float32)
            mx.eval(phases[phase])
        training,validation=phases['training'],phases['validation']
        def scores(x,codes,trace=False):
            # teacher_scores expects only a depth_decoder and no main model.
            class Owner:pass
            owner=Owner();owner.depth_decoder=student
            return teacher_scores(owner,x,codes,list(range(len(student.model.layers))) if trace else ())
        def loss(x,codes,target,target_features):
            result=scores(x,codes,args.feature_weight>0)
            logits,traces=result if args.feature_weight else (result,None)
            logits=logits[...,:vocab].astype(mx.float32)
            teacher=nn.softmax(target[...,:vocab].astype(mx.float32),axis=-1)
            value=-mx.mean(mx.sum(teacher*nn.log_softmax(logits,axis=-1),axis=-1))
            if args.feature_weight:
                target_features=target_features.astype(mx.float32)
                scale=mx.maximum(mx.mean(target_features**2,axis=-1,keepdims=True),1e-6)
                value=value+args.feature_weight*mx.mean((traces.astype(mx.float32)-target_features)**2/scale)
            return value
        def evaluate():
            losses=[];overlaps=[]
            for offset in range(0,validation['hidden'].shape[0],args.batch):
                def one():
                    x=validation['hidden'][offset:offset+args.batch];c=validation['codes'][offset:offset+args.batch];t=validation['logits'][offset:offset+args.batch,...,:vocab].astype(mx.float32)
                    q=scores(x,c)[...,:vocab].astype(mx.float32)
                    p=nn.softmax(t/.7,axis=-1);qprob=nn.softmax(q/.7,axis=-1)
                    overlap=mx.mean(mx.sum(mx.minimum(p,qprob),axis=-1))
                    value=-mx.mean(mx.sum(nn.softmax(t,axis=-1)*nn.log_softmax(q,axis=-1),axis=-1))
                    mx.eval(value,overlap);return float(value),float(overlap),x.shape[0]
                value,overlap,count=call(one);losses.append((value,count));overlaps.append((overlap,count))
            return dict(cross_entropy=sum(x*n for x,n in losses)/sum(n for _,n in losses),overlap=sum(x*n for x,n in overlaps)/sum(n for _,n in overlaps))
        checkpoint=args.output/'proposal.safetensors'
        if checkpoint.exists():student.load_weights(list(mx.load(str(checkpoint)).items()),strict=False)
        report['baseline']=evaluate();best=report['baseline']['overlap']
        optimizer=optim.Adam(learning_rate=args.learning_rate)
        gradient=nn.value_and_grad(student,loss)
        def step(indices):
            value,grads=gradient(training['hidden'][indices],training['codes'][indices],training['logits'][indices],training['features'][indices])
            norm=mx.sqrt(mx.sum(mx.stack([mx.sum(x.astype(mx.float32)**2) for _,x in tree_flatten(grads)])))
            mx.eval(value,norm)
            if not np.isfinite(float(value)) or not np.isfinite(float(norm)):raise ValueError('Nonfinite proposal gradient')
            scale=mx.minimum(mx.array(1.),1/mx.maximum(norm,1e-8))
            optimizer.update(student,tree_map(lambda x:x*scale,grads));mx.eval(student.trainable_parameters(),optimizer.state)
            return float(value)
        report['trainable_parameters']=sum(x.size for _,x in tree_flatten(student.trainable_parameters()))
        print(json.dumps({'stage':'training','baseline':report['baseline'],'frames':{phase:data['hidden'].shape[0] for phase,data in phases.items()},'parameters':report['trainable_parameters']}),flush=True)
        rng=np.random.default_rng(recipe['seed'])
        for index in range(args.steps):
            indices=mx.array(rng.integers(0,training['hidden'].shape[0],size=args.batch),mx.int32)
            value=call(step,indices)
            if (index+1)%50==0:
                entry=dict(step=index+1,loss=value,elapsed_s=time.perf_counter()-began)
                if (index+1)%args.evaluate_every==0:
                    entry['validation']=evaluate()
                    if entry['validation']['overlap']>best:
                        best=entry['validation']['overlap'];save_tensors(checkpoint,dict(tree_flatten(student.trainable_parameters())))
                report['history'].append(entry);write_json(args.output/'acceptance.json',report);print(json.dumps(entry),flush=True)
        report['final']=evaluate();report['selected_overlap']=best
        origin(args)
    except InterruptedError as exc:
        report.update(deferred=True,reason=str(exc));print(json.dumps({'deferred':str(exc)}),flush=True)
        raise
    except BaseException as exc:
        report.update(error=repr(exc));raise
    finally:
        report.update(elapsed_s=time.perf_counter()-began,peak_mlx_mb=mx.get_peak_memory()/1048576)
        write_json(args.output/'acceptance.json',report)
        model=student=None;gc.collect();mx.clear_cache()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage',choices=('prepare','features','train'),required=True)
    parser.add_argument('--dataset',type=Path,default=Path('Artifacts/qa/breeze-integration-2026-10-25/dataset'))
    parser.add_argument('--cache',type=Path,required=True)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--layers',nargs='+',type=int,default=[0,3,7,11])
    parser.add_argument('--rank',type=int,default=32)
    parser.add_argument('--steps',type=int,default=1000)
    parser.add_argument('--batch',type=int,default=8)
    parser.add_argument('--evaluate-every',type=int,default=100)
    parser.add_argument('--learning-rate',type=float,default=2e-4)
    parser.add_argument('--feature-weight',type=float,default=0)
    args=parser.parse_args()
    if args.stage=='train' and args.output is None:parser.error('--output is required for training')
    import mlx.core as mx
    os.nice(10);mx.set_memory_limit(12*1024**3);mx.set_wired_limit(1024**3);mx.set_cache_limit(128*1024**2)
    try:
        dict(prepare=prepare,features=features,train=train)[args.stage](args)
    except InterruptedError as exc:
        print(json.dumps({'deferred':str(exc)}),flush=True)
        sys.exit(75)
