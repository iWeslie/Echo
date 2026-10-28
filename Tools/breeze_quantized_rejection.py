"""QA-only small-block rejection sampling with a private full-depth draft.

The draft starts every block from the original verifier's accepted KV prefix.
Every p distribution comes from all original target layers. q only proposes;
min(1,p/q) acceptance and positive (p-q) correction preserve target sampling.
Nothing in this file is installed or permitted as an independent voice model.
"""
import copy,time
from breeze_rejection_frame import filtered
from breeze_scalar_verifier import PrefixVerifier


class QuantizedRejection:
    def __init__(self,runtime,options,bits=4,length=4,native=False,native_attention=False,keep_attention=False,calibration=None,skip_layers=(),shared_target=False):
        import mlx.core as mx
        import mlx.nn as nn
        from mlx.utils import tree_unflatten
        from voicedock.breeze_depth import DepthBlock
        self.runtime,self.model=runtime,runtime.owner();self.original=runtime._depth_frame
        self.length=length;self.stats=[]
        self.draft=copy.deepcopy(self.model.depth_decoder)
        replacements=[]
        for name,base in self.draft.named_modules():
            if not isinstance(base,nn.QuantizedLinear):continue
            if calibration:continue
            if keep_attention and ('.self_attn.' in name or not name.startswith('model.layers.')):continue
            weight=mx.dequantize(base.weight,base.scales,base.get('biases'),group_size=base.group_size,bits=base.bits,mode=base.mode,dtype=mx.bfloat16)
            linear=nn.Linear(weight.shape[1],weight.shape[0],bias='bias' in base);linear.weight=weight
            if 'bias' in base:linear.bias=base.bias
            replacements.append((name,nn.QuantizedLinear.from_linear(linear,group_size=32,bits=bits)))
        self.draft.update_modules(tree_unflatten(replacements));self.draft.eval();mx.eval(self.draft.parameters())
        gate_scales=None
        if calibration:
            from breeze_draft_calibration import apply_calibration
            gate_scales=apply_calibration(self.draft,calibration,self.model)
        self.draft_blocks=tuple(DepthBlock(layer) for layer in self.draft.model.layers)
        if gate_scales:
            from breeze_draft_calibration import ScaledPacked
            for block,scale in zip(self.draft_blocks,gate_scales):block.gate_up=ScaledPacked(block.gate_up,scale)
        self.skip_layers=tuple(skip_layers)
        assert all(0<=index<len(self.draft_blocks) for index in self.skip_layers)
        self.draft_blocks=tuple(None if index in self.skip_layers else block for index,block in enumerate(self.draft_blocks))
        source=PrefixVerifier(runtime,2,2,streamed=True,batch_norm=True,batch_rope=True,parallel_attention=True)
        def initial(hidden):
            _,caches=source.initial_features(hidden)
            return tuple((mx.pad(k,[(0,0),(0,0),(0,32-k.shape[2]),(0,0)]),mx.pad(v,[(0,0),(0,0),(0,32-v.shape[2]),(0,0)])) for k,v in caches)
        self.initial=mx.compile(initial);self.blocks={}
        for n in range(1,length+1):
            if native:
                from breeze_native_prefix import NativePrefix,SharedPrefix
                verifier=(SharedPrefix if shared_target else NativePrefix)(runtime,n,2,streamed=False,batch_norm=True,batch_rope=True,parallel_attention=True,native_attention=native_attention,adaptive=shared_target)
            else:verifier=PrefixVerifier(runtime,n,2,streamed=True,batch_norm=True,batch_rope=True,parallel_attention=True)
            def block(token,caches,key,start,n=n,verifier=verifier):
                from voicedock.breeze_backbone import _DecodeCache
                raw=self.draft.model;states=[_DecodeCache(start+1,k,v) for k,v in caches]
                proposals=[];probabilities=[];draws=[];keys=[];previous=token
                for index in range(n):
                    parts=mx.random.split(key,num=4);key=parts[0];keys.append(key);draws.append(parts)
                    if index==n-1:break
                    head=mx.minimum(start+index,14)
                    ids=token.reshape(1,1)+head*raw.vocab_size
                    value=raw.inputs_embeds_projector(raw.embed_tokens(ids).astype(raw.norm.weight.dtype))
                    mask=mx.arange(32)<=start+index+1
                    for layer,state in zip(self.draft_blocks,states):
                        if layer is None:continue
                        state.offset=start+index+1;value=layer(value,mask,state)
                    logits=raw.norm(value)[:,0,:]@self.draft.codebooks_head.weight[head]
                    logq,q=filtered(runtime,logits,options)
                    token=mx.random.categorical(logq,key=parts[1]);proposals.append(token.reshape(1));probabilities.append(q)
                tokens=mx.concatenate([previous,*proposals])
                logits,updated,_=verifier.static_block(tokens,caches,start)
                # Each row follows the target's scalar filter arithmetic.
                target=[filtered(runtime,logits[i:i+1],options) for i in range(n)]
                result=[];accepted=[]
                for index in range(n):
                    logp,p=target[index]
                    if index==n-1:result.append(mx.random.categorical(logp,key=draws[index][1]).reshape(1))
                    else:
                        proposed=proposals[index];q=probabilities[index]
                        ratio=mx.take_along_axis(p,proposed[None,:],axis=-1)/mx.take_along_axis(q,proposed[None,:],axis=-1)
                        accept=mx.random.uniform(shape=(1,),key=draws[index][2])<mx.minimum(ratio.reshape(1),1)
                        residual=mx.maximum(p-q,0);mass=mx.sum(residual,axis=-1,keepdims=True)
                        residual=mx.where(mass>0,residual/mx.maximum(mass,1e-30),p)
                        replacement=mx.random.categorical(mx.log(residual),key=draws[index][3]).reshape(1)
                        result.append(mx.where(accept,proposed,replacement));accepted.append(accept)
                return mx.concatenate(result),mx.concatenate(accepted) if accepted else mx.zeros((0,),mx.bool_),mx.stack(keys),updated,logits
            self.blocks[n]=mx.compile(block)

    def frame(self,first,hidden,unconditional,options,key):
        import mlx.core as mx
        if unconditional is not None or options['temperature']==0:return self.original(first,hidden,unconditional,options,key)
        began=time.perf_counter();caches=self.initial(hidden);codes=[first];start=0;blocks=[]
        while start<15:
            remaining=15-start
            desired=self.schedule[min(start,len(self.schedule)-1)] if getattr(self,'schedule',None) else self.length
            n=min(desired,remaining)
            actual,accepted,keys,updated,_=self.blocks[n](mx.array([codes[-1]],mx.int32),caches,key,mx.array(start,mx.int32))
            result,allows=actual.tolist(),accepted.tolist();count=n;rejection=None
            for index,allow in enumerate(allows):
                if not allow:count=index+1;rejection=index;break
            codes.extend(result[:count]);caches=updated;key=keys[count-1]
            blocks.append(dict(start=start,queries=n,accepted=count,rejection=rejection));start+=count
        self.stats.append(dict(ms=(time.perf_counter()-began)*1000,blocks=blocks));return mx.array(codes,mx.int32),key


class RecycledRejection(QuantizedRejection):
    """Reuse rejected-tail target scores only as fresh independent proposals.

    Every new round uses a separate random-key branch. A previous round's
    unused draws must not be reused: its score cache depends on those draws.
    Cached distributions never bypass complete original-model verification.
    """
    def __init__(self,runtime,options,bits=4,native_attention=True):
        import mlx.core as mx
        from breeze_native_prefix import NativePrefix
        super().__init__(runtime,options,bits,15,True,native_attention)
        self.recycled={}
        for n in range(1,15):
            verifier=NativePrefix(runtime,n,2,batch_norm=True,batch_rope=True,parallel_attention=True,native_attention=native_attention)
            def block(previous,old_logits,caches,key,start,n=n,verifier=verifier):
                proposals=[];sources=[];draws=[]
                for index in range(n):
                    parts=mx.random.split(key,num=4);key=parts[0];draws.append(parts)
                    if index==n-1:break
                    logq,q=filtered(runtime,old_logits[index:index+1],options)
                    proposals.append(mx.random.categorical(logq,key=parts[1]).reshape(1));sources.append(q)
                tokens=mx.concatenate([previous,*proposals])
                logits,updated,_=verifier.static_block(tokens,caches,start)
                result=[];accepted=[]
                for index in range(n):
                    logp,p=filtered(runtime,logits[index:index+1],options)
                    if index==n-1:result.append(mx.random.categorical(logp,key=draws[index][1]).reshape(1))
                    else:
                        proposed=proposals[index];q=sources[index]
                        ratio=mx.take_along_axis(p,proposed[None,:],axis=-1)/mx.take_along_axis(q,proposed[None,:],axis=-1)
                        accept=mx.random.uniform(shape=(1,),key=draws[index][2])<mx.minimum(ratio.reshape(1),1)
                        residual=mx.maximum(p-q,0);mass=mx.sum(residual,axis=-1,keepdims=True)
                        residual=mx.where(mass>0,residual/mx.maximum(mass,1e-30),p)
                        replacement=mx.random.categorical(mx.log(residual),key=draws[index][3]).reshape(1)
                        result.append(mx.where(accept,proposed,replacement));accepted.append(accept)
                return mx.concatenate(result),mx.concatenate(accepted) if accepted else mx.zeros((0,),mx.bool_),updated,logits
            self.recycled[n]=mx.compile(block)

    def frame(self,first,hidden,unconditional,options,key):
        import mlx.core as mx
        if unconditional is not None or options['temperature']==0:return self.original(first,hidden,unconditional,options,key)
        began=time.perf_counter();caches=self.initial(hidden);codes=[first];start=0;blocks=[];old=None
        while start<15:
            key,round_key=mx.random.split(key)
            n=15-start;previous=mx.array([codes[-1]],mx.int32);cursor=mx.array(start,mx.int32)
            if old is None:
                actual,accepted,_,updated,logits=self.blocks[n](previous,caches,round_key,cursor)
            else:
                actual,accepted,updated,logits=self.recycled[n](previous,old,caches,round_key,cursor)
            result,allows=actual.tolist(),accepted.tolist();count=n;rejection=None
            for index,allow in enumerate(allows):
                if not allow:count=index+1;rejection=index;break
            codes.extend(result[:count]);caches=updated;old=logits[count:];start+=count
            blocks.append(dict(start=start-count,queries=n,accepted=count,rejection=rejection,recycled=len(blocks)>0))
        self.stats.append(dict(ms=(time.perf_counter()-began)*1000,blocks=blocks));return mx.array(codes,mx.int32),key


class CompiledRejection(QuantizedRejection):
    """Seven exact original two-query rounds without intermediate host sync.

    Seven rounds cannot reach the last of fifteen residual codebooks; the
    original one/two-query tail then preserves precisely the Python schedule.
    Native target arithmetic and key selection are unchanged from the parent.
    """
    def __init__(self,runtime,options,bits=4,calibration=None):
        import mlx.core as mx
        super().__init__(runtime,options,bits,2,True,True,calibration=calibration)
        def whole(first,hidden,key):
            caches=self.initial(hidden);cursor=mx.array(0,mx.int32);previous=first
            buffer=mx.concatenate([first,mx.zeros((31,),mx.int32)]);counts=[]
            for index in range(7):
                actual,accepted,keys,caches,_=self.blocks[2](previous,caches,key,cursor)
                count=mx.where(accepted[0],mx.array(2,mx.int32),mx.array(1,mx.int32))
                buffer=mx.slice_update(buffer,actual,(cursor+1).reshape(1),[0])
                key=mx.take(keys,count-1,axis=0);previous=mx.take(actual,count-1).reshape(1)
                cursor=cursor+count;counts.append(count)
            return buffer,key,caches,cursor,mx.stack(counts)
        self.whole=mx.compile(whole)
    def frame(self,first,hidden,unconditional,options,key):
        import mlx.core as mx
        if unconditional is not None or options['temperature']==0:return self.original(first,hidden,unconditional,options,key)
        began=time.perf_counter();buffer,key,caches,cursor,counts=self.whole(mx.array([first],mx.int32),hidden,key)
        mx.eval(buffer,key,caches,cursor,counts);start=int(cursor.item());codes=buffer[:start+1].tolist();blocks=[];offset=0
        for count in counts.tolist():
            blocks.append(dict(start=offset,queries=2,accepted=count,rejection=None if count==2 else 0,compiled=True));offset+=count
        while start<15:
            n=min(2,15-start)
            actual,accepted,keys,updated,_=self.blocks[n](mx.array([codes[-1]],mx.int32),caches,key,mx.array(start,mx.int32))
            result,allows=actual.tolist(),accepted.tolist();count=n;rejection=None
            for index,allow in enumerate(allows):
                if not allow:count=index+1;rejection=index;break
            codes.extend(result[:count]);caches=updated;key=keys[count-1]
            blocks.append(dict(start=start,queries=n,accepted=count,rejection=rejection,compiled=False));start+=count
        self.stats.append(dict(ms=(time.perf_counter()-began)*1000,blocks=blocks));return mx.array(codes,mx.int32),key
