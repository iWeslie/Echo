"""QA-only original early-layer reuse. No independent draft reaches audio."""
from breeze_scalar_verifier import ScalarVerifier


class ReusedLayers:
    def __init__(self,runtime,early=3,width=4):
        self.runtime,self.model=runtime,runtime.owner()
        self.early,self.width=early,width
        self.lower_blocks=runtime.packed_depth[:early]
        self.upper_blocks=runtime.packed_depth[early:]
        self.lower=ScalarVerifier(runtime,1,2,streamed=True,batch_norm=True,batch_rope=True,parallel_attention=True)
        self.upper=ScalarVerifier(runtime,width,2,streamed=True,batch_norm=True,batch_rope=True,parallel_attention=True)

    def lower_step(self,token,caches,start):
        import mlx.core as mx
        depth=self.model.depth_decoder.model
        ids=token.reshape(1,1)+mx.minimum(start,14)*depth.vocab_size
        value=depth.inputs_embeds_projector(depth.embed_tokens(ids).astype(depth.norm.weight.dtype))
        return self.lower.transform(value,caches,start+1,fixed=True,blocks=self.lower_blocks)

    def upper_block(self,value,caches,start):
        import mlx.core as mx
        depth=self.model.depth_decoder.model
        features,caches=self.upper.transform(value,caches,start+1,fixed=True,blocks=self.upper_blocks)
        logits=mx.concatenate([depth.norm(features[:,i:i+1,:])[:,0,:]
            @self.model.depth_decoder.codebooks_head.weight[mx.minimum(start+i,14)] for i in range(value.shape[1])],axis=0)
        return logits,caches,features

    def static_block(self,tokens,caches,start):
        import mlx.core as mx
        lower=caches[:self.early];values=[]
        for index in range(tokens.shape[0]):
            value,lower=self.lower_step(tokens[index:index+1],lower,start+index);values.append(value)
        logits,upper,features=self.upper_block(mx.concatenate(values,axis=1),caches[self.early:],start)
        return logits,lower+upper,features
