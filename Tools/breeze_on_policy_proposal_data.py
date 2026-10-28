"""Silent target-model trajectories for internal proposals, NOT voice training.

No waveform is rendered or played. This dataset intentionally cannot satisfy
the real-reviewed-WAV identity-training manifest and must never be installed
as a voice or fed to the application's voice fine-tuning endpoint.
"""
import argparse,gc,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')
from breeze_proposal_distill import origin,slot,save_tensors,write_json

TRAINING_TEXTS=[
    '所以说，我们先把今天发生的事情理清楚，再决定明天要去什么地方。',
    '等等，这个结果不对。请你再仔细想一想，刚才是不是漏掉了一条线索。',
    '太好了，原来你一直都在这里。我还以为这一次又要错过了。',
    '这里的风景很好。等雨停下来，我们就沿着河边慢慢走回去吧。',
    '我不是特别确定，不过这个办法也许值得试一下。你愿意和我一起看看吗？',
    '文件已经保存好了。接下来检查标题、日期和每一段文字，确认没有遗漏。',
    '先生成年度报告，再生成长期计划。完成以后，把结果整理成一个清单。',
    '请在上午九点开始会议，先介绍目前的进展，然后讨论下一步的安排。',
    '声音应该保持自然、清楚，而且前后都是同一个人。句号的地方要稍微停顿。',
    '你刚才说的那个地方，我好像以前去过。那里是不是还有一座很老的桥？',
    '我已经找到了关键的记录。原来是在十五年前的那个晚上，事情发生了变化。',
    '现在打开工作区，检查分类结果，再把需要处理的项目放到待办清单里面。',
    '我们使用 VoiceDock 和 Siri Glass，在这台 Mac 上进行本地测试。',
    'Please review the current workspace, then check the firmware source and the terminology.',
    'The audio should keep the original speaker. We need clear words and natural pauses.',
    '这个单词是 classification。请把 high 和 extra high 的设置分别记录下来。',
    '不用着急，我们还有时间。你可以先休息一会儿，再继续处理剩下的问题。',
    '如果前面的内容已经确认，就从这里接着往下说，不需要再从头重复一遍。',
    '这一次我想听清楚每一个细节。昨天晚上，你到底看见了什么？',
    '谢谢你告诉我这些事情。现在我明白了，我们可以一起把问题解决。',
]
VALIDATION_TEXTS=[
    '现在先生成草稿，再继续修改。',
    '请检查这一段语音是否清晰，句子之间是否自然，而且没有突然变成别人的声音。',
    '明天我们先去车站接朋友，然后一起到附近吃饭，最后回家把照片整理好。',
    'We are testing continuous local speech. Please keep the same voice from beginning to end.',
]


def run(args):
    import mlx.core as mx
    from voicedock.breeze_stream import load_model,BreezeStream
    from voicedock.breeze_lora import select
    from voicedock.breeze_depth import DepthBlock
    from voicedock import store
    from voicedock.breeze_options import validate
    from voicedock.qwen_stream import FrameCache
    from voicedock.scheduling import SpeechPriority
    from mlx_audio.lm.models.base import create_attention_mask
    manifest,reference,transcript,identity,path=origin(args)
    args.output.mkdir(parents=True,exist_ok=True)
    binding=dict(identity=identity,purpose='internal_proposal_only',prohibited_voice_training=True,audio_rendered=False,audio_played=False,samples=[])
    existing=args.output/'manifest.json'
    if existing.exists():
        saved=json.loads(existing.read_text());assert saved['identity']==identity and saved['purpose']==binding['purpose'];binding=saved
    def call(fn,*values):
        slot(warning_minimum=4096);result=SpeechPriority(live_quality=0x11).run(fn,values);slot(warning_minimum=4096);return result
    model=rt=None
    rows=[(phase,text) for phase,texts in [('training',TRAINING_TEXTS),('validation',VALIDATION_TEXTS)] for text in texts]
    if all(any(row['file']==f'utterance-{index:02}.safetensors' for row in binding['samples']) and (args.output/f'utterance-{index:02}.safetensors').exists() for index in range(len(rows))):
        binding['complete']=True;write_json(existing,binding);print(json.dumps({'stage':'complete','samples':len(binding['samples'])}),flush=True);return
    try:
        options=validate(dict(mode='clone'))
        if any(not (args.output/f'prompt-{index:02}.safetensors').exists() for index in range(len(rows))):
            print(json.dumps({'stage':'load_encoding'}),flush=True)
            model=call(load_model,path,'encoding');rt=BreezeStream(model,store.ROOT,identity['revision'])
            for index,(_,text) in enumerate(rows):
                target=args.output/f'prompt-{index:02}.safetensors'
                if target.exists():continue
                def encode():
                    prompt=rt._prompt(text,reference,transcript,'',None);mx.eval(prompt);save_tensors(target,dict(prompt=prompt))
                call(encode);print(json.dumps({'stage':'prompt','done':index+1,'total':len(rows)}),flush=True)
            rt.clear();rt=model=None;gc.collect();mx.clear_cache()
        print(json.dumps({'stage':'load_acoustic_only'}),flush=True)
        model=call(load_model,path,'training');call(select,model,reference,transcript)
        rt=BreezeStream(model,store.ROOT,identity['revision']);rt.packed_depth=tuple(DepthBlock(layer) for layer in model.depth_decoder.model.layers)
        depth=model.depth_decoder.model
        def traced(states,first,key):
            caches=[FrameCache(mx) for _ in depth.layers]
            if depth.backbone_hidden_state_projector is not None:states=depth.backbone_hidden_state_projector(states)
            features=[];scores=[]
            def step(embeds):
                value=depth.inputs_embeds_projector(embeds);mask=create_attention_mask(value,caches[0])
                for block,cache in zip(rt.packed_depth,caches):value=block(value,mask,cache)
                features.append(value);return depth.norm(value)[:,0,:]
            step(states[:,None,:]);codes=[first.reshape(1)];token=first
            for head in range(15):
                embeds=depth.embed_tokens(token.reshape(1,1)+head*depth.vocab_size).astype(depth.norm.weight.dtype)
                logits=step(embeds)@model.depth_decoder.codebooks_head.weight[head];scores.append(logits)
                token,key=rt._sample(logits,options,key);codes.append(token.reshape(1))
            return mx.concatenate(codes),key,mx.concatenate(features,axis=1),mx.stack(scores,axis=1)
        graph=mx.compile(traced)
        for index,(phase,text) in enumerate(rows):
            name=f'utterance-{index:02}.safetensors'
            if any(row['file']==name for row in binding['samples']):continue
            prompt=mx.load(str(args.output/f'prompt-{index:02}.safetensors'))['prompt']
            hidden,cache,_=call(rt._prefill,prompt,None)
            key=mx.random.key(options['seed']);frames=[];features=[];scores=[];states=[];ended=False;deferred=None;began=time.perf_counter()
            try:
                for frame in range(args.max_frames):
                    def step():
                        logits=model._apply_repetition_penalty(model.lm_head(hidden),[row[0] for row in frames],options['repetition_penalty'])
                        first,start_key=rt._sample(logits,options,key,allow_eos=True);first=int(first.item())
                        if first==model.vocab_size:return None
                        result=graph(hidden,mx.array([first],mx.int32),start_key);mx.eval(result)
                        if frame==0:
                            expected,expected_key=rt._depth_frame(first,hidden,None,options,start_key);mx.eval(expected,expected_key)
                            assert bool(mx.array_equal(expected,result[0]).item()) and bool(mx.array_equal(expected_key,result[1]).item()),'Trace changed original target sampling'
                        return result
                    result=call(step)
                    if result is None:ended=True;break
                    code,key,feature,logits=result;frames.append(code.tolist());features.append(feature);scores.append(logits);states.append(hidden)
                    def advance():
                        embeds=model.backbone_model.embed_tokens(code[None,None,:]).astype(model.backbone_model.norm.weight.dtype)
                        value=rt.backbone_decode(embeds,cache)[:,-1,:];mx.eval(value);return value
                    hidden=call(advance)
            except InterruptedError as exc:deferred=exc
            if frames:
                save_tensors(args.output/name,dict(codes=mx.array(frames,mx.int32),features=mx.concatenate(features,axis=0),logits=mx.concatenate(scores,axis=0),hidden=mx.concatenate(states,axis=0)))
                row=dict(file=name,phase=phase,text=text,frames=len(frames),ended=ended,elapsed_s=time.perf_counter()-began)
                binding['samples'].append(row);write_json(existing,binding);print(json.dumps(row,ensure_ascii=False),flush=True)
            if deferred:raise deferred
        origin(args);binding['complete']=True;write_json(existing,binding)
    finally:
        if rt and getattr(model,'audio_tokenizer',None) is not None:rt.clear()
        rt=model=None
        gc.collect();mx.clear_cache()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--dataset',type=Path,default=Path('Artifacts/qa/breeze-integration-2026-10-25/dataset'));parser.add_argument('--output',type=Path,required=True);parser.add_argument('--max-frames',type=int,default=80);args=parser.parse_args()
    import mlx.core as mx
    os.nice(10);mx.set_memory_limit(12*1024**3);mx.set_wired_limit(1024**3);mx.set_cache_limit(128*1024**2)
    try:run(args)
    except InterruptedError as exc:print(json.dumps({'deferred':str(exc)}),flush=True);sys.exit(75)
