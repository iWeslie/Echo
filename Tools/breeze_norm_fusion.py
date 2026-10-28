"""QA-only original BF16 RMS normalization and FP8 matrix fusion.

The reduction/casts follow MLX 0.32.4's Apple-licensed rms_norm.metal.
Weights and codec/sampling remain untouched. Nothing is installed.
"""
from functools import lru_cache


@lru_cache(maxsize=1)
def kernel():
    import mlx.core as mx
    return mx.fast.metal_kernel(name='vd_rms_fp8_gemv_v1',input_names=['x','norm_weight','weights','scales','epsilon'],output_names=['y','normalized'],source='''
    uint lane=thread_index_in_simdgroup,sy=simdgroup_index_in_threadgroup;
    uint lid=sy*32+lane,row=thread_position_in_grid.y*ROWS;
    threadgroup float sums[32];threadgroup float inverse[1];
    if(sy==0)sums[lane]=0;
    threadgroup_barrier(mem_flags::mem_threadgroup);
    for(uint part=0;part<K/512;++part){
        float acc=0;
        for(uint i=0;i<4;++i){float v=float(x[(lid+part*128)*4+i]);acc+=v*v;}
        acc=simd_sum(acc);if(lane==0)sums[sy+part*4]=acc;
    }
    threadgroup_barrier(mem_flags::mem_threadgroup);
    if(sy==0){float acc=simd_sum(sums[lane]);if(lane==0)inverse[0]=metal::precise::rsqrt(acc/K+float(epsilon[0]));}
    threadgroup_barrier(mem_flags::mem_threadgroup);
    float total[ROWS];for(uint r=0;r<ROWS;++r)total[r]=0;
    for(uint col=lane*8;col<K;col+=256){
        float values[8];for(uint i=0;i<8;++i){
            T value=T(norm_weight[col+i]*T(float(x[col+i])*inverse[0]));values[i]=float(value);
            if(threadgroup_position_in_grid.y==0&&sy==0)normalized[col+i]=value;
        }
        for(uint r=0;r<ROWS;++r){
            uint sb=uint(scales[(row+r)*(K/32)+col/32]);float scale=as_type<float>(sb==0?0x400000u:sb<<23);
            uint2 packed=*(const device uint2*)(weights+((row+r)*K+col)/4);float subtotal=0;
            #pragma unroll
            for(uint i=0;i<8;++i){uint byte=(packed[i/4]>>((i%4)*8))&255;ushort mag=ushort(byte&127);ushort bits=(mag<<7)|(((mag+1)>>7)<<14)|((byte&128)<<8);float weight=float(as_type<half>(bits)*half(256.0f));subtotal+=values[i]*weight;}
            total[r]+=scale*subtotal;
        }
    }
    for(uint r=0;r<ROWS;++r){float value=simd_sum(total[r]);if(lane==0)y[row+r]=T(value);}
    ''',compile_options={'math_mode':'safe'})


def call(x,norm,w,s,rows=4):
    import mlx.core as mx
    return kernel()(inputs=[x,norm.weight,w,s,mx.array([norm.eps],mx.float32)],template=[('T',x.dtype),('N',w.shape[0]),('K',x.shape[-1]),('ROWS',rows)],grid=(32,w.shape[0]//rows,1),threadgroup=(32,4,1),output_shapes=[x.shape[:-1]+(w.shape[0],),x.shape],output_dtypes=[x.dtype,x.dtype])


def main(args):
    import json,time
    import mlx.core as mx
    import mlx.nn as nn
    import numpy as np
    args.output.mkdir(parents=True,exist_ok=False);report=dict(audio_played=False,production_enabled=False,cases=[])
    for n,k in ((1536,1024),(16384,1024),(2560,2048)):
        norm=nn.RMSNorm(k,eps=1e-5);norm.weight=(1+mx.random.normal((k,),key=mx.random.key(78))*.1).astype(mx.bfloat16)
        w,s=mx.quantize((mx.random.normal((n,k),key=mx.random.key(35))*.02).astype(mx.bfloat16),group_size=32,bits=8,mode='mxfp8')
        def original(x):
            value=norm(x);return mx.quantized_matmul(value,w,s,transpose=True,group_size=32,bits=8,mode='mxfp8'),value
        ordinary=mx.compile(original);candidate=mx.compile(lambda x:call(x,norm,w,s))
        for seed in range(8):
            x=mx.random.normal((1,1,k),key=mx.random.key(seed+901)).astype(mx.bfloat16)
            expected=ordinary(x);actual=candidate(x);mx.eval(expected,actual)
            row=dict(n=n,k=k,seed=seed,same_matrix=bool(mx.array_equal(expected[0],actual[0]).item()),same_norm=bool(mx.array_equal(expected[1],actual[1]).item()))
            if seed==0:
                times={'ordinary':[],'candidate':[]}
                for repeat in range(16):
                    order=[('ordinary',ordinary),('candidate',candidate)]
                    if repeat%2:order.reverse()
                    for name,fn in order:
                        began=time.perf_counter();mx.eval(fn(x));times[name].append((time.perf_counter()-began)*1000)
                row['median_ms']={name:float(np.median(values)) for name,values in times.items()}
            report['cases'].append(row);(args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(row),flush=True)


if __name__=='__main__':
    import argparse,os
    from pathlib import Path
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);main(parser.parse_args())
