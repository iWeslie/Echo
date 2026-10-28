"""Silent, private teacher-prefix augmentation; prohibited as voice training.

Independent cached backbone states share original depth weights in a batch.
Only codes, conditional logits and features are saved. No codec is loaded and
no waveform is rendered. Existing human-reviewed voice files remain untouched.
"""
import argparse,gc,hashlib,json,os,shutil,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')
from breeze_proposal_distill import origin,call,slot,save_tensors,write_json


def run(args):
    import mlx.core as mx
    import numpy as np
    from voicedock.breeze_stream import load_model,BreezeStream
    from voicedock.breeze_lora import select
    from voicedock.qwen_stream import FrameCache
    from voicedock.breeze_depth import DepthBlock
    from voicedock.breeze_options import validate
    from voicedock import store
    from mlx_audio.lm.models.base import create_attention_mask
    manifest,reference,transcript,identity,path=origin(args)
    source=json.loads((args.on_policy/'manifest.json').read_text())
    assert source['identity']==identity and source['complete'] and source['prohibited_voice_training']
    args.output.mkdir(parents=True,exist_ok=True);file=args.output/'manifest.json'
    binding=dict(identity=identity,purpose='internal_proposal_only',prohibited_voice_training=True,audio_rendered=False,audio_played=False,source_sha256=hashlib.sha256((args.on_policy/'manifest.json').read_bytes()).hexdigest(),augmentation='independent-original-depth-prefix-v1',requested_frames=args.frames,batch=args.batch)
    if file.exists():
        report=json.loads(file.read_text());assert all(report[k]==v for k,v in binding.items())
    else:
        report=dict(binding,complete=False,samples=[])
        for row in source['samples']:
            name='source-'+Path(row['file']).name;destination=args.output/name
            if not destination.exists():shutil.copy2(args.on_policy/row['file'],destination)
            report['samples'].append(dict(row,file=name))
        write_json(file,report)
    # Source states preserve the training/validation split. New random prefixes
    # are made only from training states; the validation set is never expanded.
    hidden=[]
    for row in manifest['samples']:
        if row['phase']=='training':hidden.append(mx.load(str(args.cache/(row['id']+'-teacher.safetensors')))['hidden'])
    for row in source['samples']:
        if row['phase']=='training':hidden.append(mx.load(str(args.on_policy/row['file']))['hidden'])
    hidden=mx.concatenate(hidden,axis=0);mx.eval(hidden);owner=runtime=None;began=time.perf_counter()
    try:
        owner=call(load_model,path,'training');call(select,owner,reference,transcript)
        owner.backbone_model.pop('layers');gc.collect();mx.clear_cache()
        runtime=BreezeStream(owner,store.ROOT,identity['revision'])
        depth=owner.depth_decoder.model;blocks=tuple(DepthBlock(layer) for layer in depth.layers);options=validate(dict(mode='clone'))
        def frame(states,key):
            first,key=runtime._sample(owner.lm_head(states),options,key)
            caches=[FrameCache(mx) for _ in depth.layers]
            if depth.backbone_hidden_state_projector is not None:states=depth.backbone_hidden_state_projector(states)
            def step(embeds):
                value=depth.inputs_embeds_projector(embeds);mask=create_attention_mask(value,caches[0])
                for block,cache in zip(blocks,caches):value=block(value,mask,cache)
                return value
            feature=step(states[:,None,:]);features=[feature[:,0,:]];codes=[first];logits=[];token=first
            for head in range(15):
                ids=token[:,None]+head*depth.vocab_size
                feature=step(depth.embed_tokens(ids).astype(depth.norm.weight.dtype))[:,0,:]
                score=depth.norm(feature)@owner.depth_decoder.codebooks_head.weight[head]
                token,key=runtime._sample(score,options,key)
                codes.append(token);logits.append(score);features.append(feature)
            return dict(codes=mx.stack(codes,axis=1),features=mx.stack(features,axis=1),logits=mx.stack(logits,axis=1))
        graph=mx.compile(frame);rng=np.random.default_rng(93283)
        total=(args.frames+args.chunk-1)//args.chunk
        for index in range(total):
            count=min(args.chunk,args.frames-index*args.chunk);selected=rng.integers(0,hidden.shape[0],size=count)
            target=args.output/f'augmented-{index:04}.safetensors'
            if target.exists():continue
            pieces=[]
            for offset in range(0,count,args.batch):
                indices=mx.array(selected[offset:offset+args.batch],mx.int32);states=hidden[indices]
                def one():
                    data=graph(states,mx.random.key(72000+index*args.chunk+offset));mx.eval(data);return data
                pieces.append(call(one))
            tensors={key:mx.concatenate([piece[key] for piece in pieces],axis=0) for key in pieces[0]};tensors['hidden']=hidden[mx.array(selected,mx.int32)]
            save_tensors(target,tensors)
            row=dict(file=target.name,phase='training',frames=count,source='original-target-resampled-prefix')
            report['samples'].append(row);report['elapsed_s']=time.perf_counter()-began;write_json(file,report)
            print(json.dumps(dict(done=index+1,total=total,frames=(index*args.chunk+count),elapsed_s=report['elapsed_s'])),flush=True)
        # Reconstruct entries after an interruption between atomic tensor and
        # manifest writes, without losing or duplicating any completed chunk.
        existing={row['file'] for row in report['samples']}
        for index in range(total):
            target=args.output/f'augmented-{index:04}.safetensors'
            if target.name not in existing:report['samples'].append(dict(file=target.name,phase='training',frames=min(args.chunk,args.frames-index*args.chunk),source='original-target-resampled-prefix'))
        origin(args);report['complete']=True;report['elapsed_s']=time.perf_counter()-began;write_json(file,report)
    finally:
        runtime=owner=None;gc.collect();mx.clear_cache()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--dataset',type=Path,default=Path('Artifacts/qa/breeze-integration-2026-10-25/dataset'));parser.add_argument('--cache',type=Path,required=True);parser.add_argument('--on-policy',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--frames',type=int,default=8192);parser.add_argument('--batch',type=int,default=8);parser.add_argument('--chunk',type=int,default=64);args=parser.parse_args()
    import mlx.core as mx
    os.nice(10);mx.set_memory_limit(12*1024**3);mx.set_wired_limit(1024**3);mx.set_cache_limit(128*1024**2)
    try:run(args)
    except InterruptedError as exc:print(json.dumps({'deferred':str(exc)}),flush=True);sys.exit(75)
