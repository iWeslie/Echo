"""QA-only covariance-diagonal calibration of a private proposal, not a voice."""
from functools import lru_cache


@lru_cache(maxsize=1)
def kernel():
    import mlx.core as mx
    return mx.fast.metal_kernel(name='vd_private_mse_quant_v1',input_names=['weight','importance'],output_names=['packed','scales','biases'],source='''
    uint lane=thread_index_in_simdgroup,group=thread_position_in_grid.x/32;
    constexpr int BINS=(1<<BITS)-1;
    float w=float(weight[group*32+lane]),v=importance[(group%(K/32))*32+lane];
    float lower=simd_min(w),upper=simd_max(w);
    float best=INFINITY,best_s=1,best_b=0;uint best_q=0;
    for(uint negative=0;negative<=BINS;++negative){
        for(uint trial=0;trial<3;++trial){
            float s=max(max(-lower/max(float(negative),1.0f),upper/max(float(BINS-negative),1.0f)),1e-7f)*(1.0f-float(trial)*0.1f);
            for(uint step=0;step<3;++step){
                float q=clamp(rint(w/s),-float(negative),float(BINS-negative));
                float num=simd_sum(q*w*v),den=simd_sum(q*q*v);
                if(den>0)s=max(num/den,1e-7f);
            }
            s=float(T(s));float b=float(T(-float(negative)*s));
            uint q=uint(clamp(rint((w-b)/s),0.0f,float(BINS)));
            float residual=(float(q)*s+b)-w;
            float error=simd_sum(residual*residual*v);
            if(error<best){best=error;best_s=s;best_b=b;best_q=q;}
        }
    }
    uint word=0;
    for(uint i=0;i<8;++i)word|=simd_shuffle(best_q,(lane/8)*8+i)<<(i*BITS);
    if(lane%8==0){
        if(BITS==4)packed[group*4+lane/8]=word;
        else {device uchar* bytes=(device uchar*)packed;uint offset=group*12+(lane/8)*3;bytes[offset]=uchar(word&255);bytes[offset+1]=uchar((word>>8)&255);bytes[offset+2]=uchar((word>>16)&255);}
    }
    if(lane==0){scales[group]=T(best_s);biases[group]=T(best_b);}
    ''',compile_options={'math_mode':'safe'})


def quantize(weight,importance,bits):
    import mlx.core as mx
    n,k=weight.shape;assert bits in (3,4) and k%32==0
    ordinary=mx.quantize(weight,group_size=32,bits=bits)
    candidate=kernel()(inputs=[weight,importance.astype(mx.float32)],template=[('T',weight.dtype),('K',k),('BITS',bits)],grid=(n*k,1,1),threadgroup=(128,1,1),output_shapes=[ordinary[0].shape,(n,k//32),(n,k//32)],output_dtypes=[mx.uint32,weight.dtype,weight.dtype])
    def errors(values):
        restored=mx.dequantize(*values,group_size=32,bits=bits).astype(mx.float32)
        return mx.sum(((restored-weight.astype(mx.float32))**2*importance).reshape(n,k//32,32),axis=-1)
    use=errors(candidate)<errors(ordinary)
    w=mx.where(use[...,None],candidate[0].reshape(n,k//32,bits),ordinary[0].reshape(n,k//32,bits)).reshape(ordinary[0].shape)
    return w,mx.where(use,candidate[1],ordinary[1]),mx.where(use,candidate[2],ordinary[2])
