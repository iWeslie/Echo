"""Two-vector MXFP8 guidance using the original scalar accumulation order.

Only the two guidance contexts share weight reads. Independent normalization,
rotary positions, attention, LoRA updates and all original eight-bit values
remain. No requantization, candidate decoder or omitted codebook is used.
"""
from functools import lru_cache


@lru_cache(maxsize=1)
def kernel():
    import mlx.core as mx
    source='''
        uint lane=thread_index_in_simdgroup;
        uint row=thread_position_in_grid.y*ROWS;
        float total0[ROWS],total1[ROWS];
        for(uint r=0;r<ROWS;++r){total0[r]=0;total1[r]=0;}
        for(uint col=lane*8;col<K;col+=256){
            float x0[8],x1[8];
            for(uint i=0;i<8;++i){x0[i]=float(x[col+i]);x1[i]=float(x[K+col+i]);}
            for(uint r=0;r<ROWS;++r){
                uint scale_byte=uint(scales[(row+r)*(K/32)+col/32]);
                float scale=as_type<float>(scale_byte==0?0x400000u:scale_byte<<23);
                uint2 packed=*(const device uint2 *)(weights+((row+r)*K+col)/4);
                float subtotal0=0,subtotal1=0;
                #pragma unroll
                for(uint i=0;i<8;++i){
                    uint byte=(packed[i/4]>>((i%4)*8))&255;
                    ushort magnitude=ushort(byte&127);
                    ushort bits=(magnitude<<7)|(((magnitude+1)>>7)<<14)|((byte&128)<<8);
                    float weight=float(as_type<half>(bits)*half(256.0f));
                    subtotal0+=x0[i]*weight;
                    subtotal1+=x1[i]*weight;
                }
                total0[r]+=scale*subtotal0;total1[r]+=scale*subtotal1;
            }
        }
        for(uint r=0;r<ROWS;++r){
            float a=simd_sum(total0[r]),b=simd_sum(total1[r]);
            if(lane==0){y[row+r]=T(a);y[N+row+r]=T(b);}
        }
    '''
    return mx.fast.metal_kernel(name='voicedock_breeze_guidance_gemv_v1',
        input_names=['x','weights','scales'],output_names=['y'],source=source,
        compile_options={'math_mode':'safe'})


def projection(inputs,layer):
    import mlx.core as mx
    import mlx.nn as nn
    base=getattr(layer,'linear',layer)
    if not (isinstance(base,nn.QuantizedLinear) and base.mode=='mxfp8' and base.bits==8
            and base.group_size==32 and inputs.size//inputs.shape[-1]==2
            and inputs.dtype==mx.bfloat16 and base.weight.shape[0]%4==0
            and inputs.shape[-1]%256==0):
        return mx.concatenate([layer(inputs[index:index+1]) for index in range(2)],axis=0)
    n,k=base.weight.shape[0],inputs.shape[-1]
    result=kernel()(inputs=[inputs,base.weight,base.scales],
        template=[('T',inputs.dtype),('N',n),('K',k),('ROWS',4)],
        grid=(32,n//4,1),threadgroup=(32,4,1),
        output_shapes=[(2,1,n)],output_dtypes=[inputs.dtype])[0]
    if 'bias' in base:result=result+base.bias
    if hasattr(layer,'lora_a'):
        updates=[]
        for index in range(2):
            value=inputs[index:index+1]
            update=(layer.dropout(value)@layer.lora_a)@layer.lora_b
            updates.append((layer.scale*update).astype(inputs.dtype))
        result=result+mx.concatenate(updates,axis=0)
    return result


class PairBlock:
    def __init__(self,layer):self.layer=layer
    def __call__(self,inputs,mask,cache):
        import mlx.core as mx
        from mlx_audio.lm.models.base import scaled_dot_product_attention
        from mlx_audio.lm.models.activations import swiglu
        layer=self.layer;attention=layer.self_attn
        def norm(value,fn):return mx.concatenate([fn(value[i:i+1]) for i in range(2)],axis=0)
        value=norm(inputs,layer.input_layernorm)
        q,k,v=[projection(value,getattr(attention,name)) for name in ('q_proj','k_proj','v_proj')]
        q=q.reshape(2,1,attention.n_heads,-1);k=k.reshape(2,1,attention.n_kv_heads,-1)
        if hasattr(attention,'q_norm'):q,k=norm(q,attention.q_norm),norm(k,attention.k_norm)
        q,k=q.transpose(0,2,1,3),k.transpose(0,2,1,3)
        v=v.reshape(2,1,attention.n_kv_heads,-1).transpose(0,2,1,3)
        q=mx.concatenate([attention.rope(q[i:i+1],offset=cache.offset[i]) for i in range(2)],axis=0)
        k=mx.concatenate([attention.rope(k[i:i+1],offset=cache.offset[i]) for i in range(2)],axis=0)
        k,v=cache.update_and_fetch(k,v)
        attended=mx.concatenate([scaled_dot_product_attention(q[i:i+1],k[i:i+1],v[i:i+1],cache=cache,
            scale=attention.scale,mask=mask[i,0,0,:]) for i in range(2)],axis=0)
        hidden=inputs+projection(attended.transpose(0,2,1,3).reshape(2,1,-1),attention.o_proj)
        value=norm(hidden,layer.post_attention_layernorm)
        gate,up=projection(value,layer.mlp.gate_proj),projection(value,layer.mlp.up_proj)
        return hidden+projection(swiglu(gate,up),layer.mlp.down_proj)

