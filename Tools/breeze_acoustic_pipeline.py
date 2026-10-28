"""QA-only whole original acoustic frame, with exact capacity-boundary fallback."""
from collections import OrderedDict


class Acoustic:
    def __init__(self,runtime):self.runtime=runtime;self.kernels=OrderedDict()
    def next(self,hidden,cache,unconditional,uncache,frames,options,key):
        import mlx.core as mx
        rt=self.runtime;model=rt.owner();raw=model.backbone_model
        position=cache[0].offset;capacity=cache[0].keys.shape[2] if cache[0].keys is not None else 0
        if unconditional is not None or not capacity or position>=capacity:
            logits=model.lm_head(hidden)
            if unconditional is not None:
                negative=model.lm_head(unconditional);logits=negative+options['cfg_scale']*(logits-negative)
            logits=model._apply_repetition_penalty(logits,[frame[0] for frame in frames],options['repetition_penalty'])
            first,key=rt._sample(logits,options,key,allow_eos=True);first=int(first.item())
            if first==model.vocab_size:return [first],key,hidden,unconditional
            codes,key=rt._depth_frame(first,hidden,unconditional,options,key);frame=codes.tolist()
            embeds=raw.embed_tokens(codes[None,None,:]).astype(raw.norm.weight.dtype)
            if uncache is None:hidden=rt.backbone_decode(embeds,cache)[:,-1,:]
            else:
                conditioned,negative=rt.backbone_decode.pair(embeds,cache,uncache);hidden,unconditional=conditioned[:,-1,:],negative[:,-1,:]
            return frame,key,hidden,unconditional
        settings=(capacity,hidden.dtype,options['temperature'],options['top_p'],options['top_k'],options['repetition_penalty'])
        if settings not in self.kernels:
            from voicedock.breeze_backbone import _DecodeCache
            depth_frame=rt.compiled_depth
            def compute(hidden,buffers,offset,seen,key):
                logits=model.lm_head(hidden);penalty=options['repetition_penalty']
                if penalty!=1:logits=mx.where(seen[None,:],mx.where(logits<0,logits*penalty,logits/penalty),logits)
                first,key=rt._sample(logits,options,key,allow_eos=True)
                safe=mx.where(first==model.vocab_size,0,first)
                codes,key=depth_frame(hidden,safe.reshape(1),key)
                embeds=raw.embed_tokens(codes[None,None,:]).astype(raw.norm.weight.dtype)
                states=[_DecodeCache(offset,k,v) for k,v in buffers];mask=mx.arange(capacity)<=offset
                for layer,state in zip(raw.layers,states):embeds=layer(embeds,mask,state)
                next_hidden=raw.norm(embeds)[:,-1,:]
                returned=mx.concatenate([first.reshape(1),codes[1:]])
                return returned,key,next_hidden,tuple((state.keys,state.values) for state in states)
            self.kernels[settings]=mx.compile(compute)
            while len(self.kernels)>3:self.kernels.popitem(last=False)
        self.kernels.move_to_end(settings)
        seen=mx.zeros((model.lm_head.weight.shape[0],),mx.bool_)
        if options['repetition_penalty']!=1 and frames:seen=mx.put_along_axis(seen,mx.array([frame[0] for frame in frames],mx.int32),mx.array(True))
        buffers=tuple((state.keys,state.values) for state in cache)
        codes,key,next_hidden,updated=self.kernels[settings](hidden,buffers,mx.array(position,mx.int32),seen,key)
        mx.eval(codes,key,next_hidden,updated);frame=codes.tolist()
        if frame[0]!=model.vocab_size:
            for state,(k,v) in zip(cache,updated):state.keys,state.values,state.offset=k,v,position+1
            hidden=next_hidden
        return frame,key,hidden,unconditional
