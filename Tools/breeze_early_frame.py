"""QA-only early-layer reuse with complete target-exact verification."""
import hashlib,json,time
from breeze_reused_layers import ReusedLayers
from breeze_scalar_verifier import PrefixVerifier
from breeze_early_calibration import predict


class EarlyFrame:
    def __init__(self,runtime,folder,options,length=4):
        import mlx.core as mx
        self.runtime,self.model=runtime,runtime.owner();self.original=runtime._depth_frame
        self.length=length;self.stats=[];recipe=json.loads((folder/'recipe.json').read_text())
        assert recipe['architecture']=='early-ridge-feature-v1'
        assert recipe['identity']['adapter_sha256']==self.model._vd_voice_adapter_sha256
        self.early=recipe['early_layers'];self.kind=recipe['kind'];weights=[]
        for head in range(15):
            file=folder/f'head-{head:02}.safetensors';score=json.loads((folder/f'head-{head:02}.json').read_text())
            assert hashlib.sha256(file.read_bytes()).hexdigest()==score['weight_sha256']
            weights.append(mx.load(str(file))['weight'])
        self.weights=mx.stack(weights);mx.eval(self.weights)
        source=PrefixVerifier(runtime,2,2,streamed=True,batch_norm=True,batch_rope=True,parallel_attention=True)
        def initial(hidden):
            feature,caches=source.initial_features(hidden)
            return feature,tuple((mx.pad(k,[(0,0),(0,0),(0,32-k.shape[2]),(0,0)]),mx.pad(v,[(0,0),(0,0),(0,32-v.shape[2]),(0,0)])) for k,v in caches)
        self.initial=mx.compile(initial);self.blocks={}
        for n in (1,2,4):
            reused=ReusedLayers(runtime,self.early,n)
            def block(previous_feature,token,caches,key,start,condition,n=n,reused=reused):
                depth=self.model.depth_decoder.model;lower=caches[:self.early];values=[];proposals=[]
                feature=previous_feature;draft_key=key
                for index in range(n):
                    head=mx.minimum(start+index,14)
                    value,lower=reused.lower_step(token,lower,start+index);values.append(value)
                    if index<n-1:
                        feature=predict(value[:,0,:],feature,condition,self.weights[head],self.kind)
                        logits=depth.norm(feature)@self.model.depth_decoder.codebooks_head.weight[head]
                        token,draft_key=runtime._sample(logits,options,draft_key);proposals.append(token.reshape(1))
                logits,upper,features=reused.upper_block(mx.concatenate(values,axis=1),caches[self.early:],start)
                result=[];keys=[]
                for index in range(n):
                    sampled,key=runtime._sample(logits[index:index+1],options,key);result.append(sampled.reshape(1));keys.append(key)
                return mx.concatenate(proposals) if proposals else mx.zeros((0,),mx.int32),mx.concatenate(result),mx.stack(keys),lower+upper,features
            self.blocks[n]=mx.compile(block)

    def frame(self,first,hidden,unconditional,options,key):
        import mlx.core as mx
        if unconditional is not None:return self.original(first,hidden,unconditional,options,key)
        began=time.perf_counter();feature,caches=self.initial(hidden);codes=[first];start=0;blocks=[]
        while start<15:
            remaining=15-start;n=1 if remaining==1 else (2 if remaining<=2 or self.length==2 else 4)
            proposed,actual,keys,updated,features=self.blocks[n](feature,mx.array([codes[-1]],mx.int32),caches,key,mx.array(start,mx.int32),hidden)
            result,proposal=actual.tolist(),proposed.tolist();count=min(n,remaining);mismatch=None
            for index in range(min(n-1,remaining)):
                if result[index]!=proposal[index]:count=index+1;mismatch=index;break
            codes.extend(result[:count]);caches=updated;feature=features[:,count-1,:];key=keys[count-1]
            blocks.append(dict(start=start,queries=n,accepted=count,mismatch=mismatch));start+=count
        self.stats.append(dict(ms=(time.perf_counter()-began)*1000,blocks=blocks))
        return mx.array(codes,mx.int32),key
