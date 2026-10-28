"""QA-only SIMD matrix GEMV with original MXFP8 checkpoint bytes.

No quantization, layer omission, sampling or voice change. Matrix accumulation
order can differ, so numerical and full-speech checks are mandatory. The half
operand diagnostic is never a precision-preserving claim without exactness.
"""
from functools import lru_cache


@lru_cache(maxsize=2)
def kernel(kind='bfloat'):
    import mlx.core as mx
    source='''
    uint lane=thread_index_in_simdgroup;
    uint sg=thread_position_in_threadgroup.y;
    uint row=thread_position_in_grid.y*8;
    threadgroup VD_TYPE a_store[GROUPS*256];
    threadgroup VD_TYPE b_store[GROUPS*256];
    threadgroup float result_store[GROUPS*64];
    threadgroup VD_TYPE* a_ptr=a_store+sg*256;
    threadgroup VD_TYPE* b_ptr=b_store+sg*256;
    threadgroup float* result=result_store+sg*64;
    simdgroup_matrix<float,8,8> sum(0.0f);
    for(uint col=0;col<K;col+=32){
        VD_TYPE input=VD_TYPE(float(x[col+lane]));
        for(uint r=0;r<8;++r)a_ptr[r*32+lane]=input;
        uint r=lane/4, sub=(lane%4)*8;
        uint sb=uint(scales[(row+r)*(K/32)+col/32]);
        float scale=as_type<float>(sb==0?0x400000u:sb<<23);
        uint2 packed=*(const device uint2 *)(weights+((row+r)*K+col+sub)/4);
        #pragma unroll
        for(uint i=0;i<8;++i){
            uint byte=(packed[i/4]>>((i%4)*8))&255;
            ushort magnitude=ushort(byte&127);
            ushort bits=(magnitude<<7)|(((magnitude+1)>>7)<<14)|((byte&128)<<8);
            float weight=float(as_type<half>(bits)*half(256.0f))*scale;
            b_ptr[(sub+i)*8+r]=VD_TYPE(weight);
        }
        simdgroup_barrier(mem_flags::mem_threadgroup);
        #pragma unroll
        for(uint tile=0;tile<4;++tile){
            simdgroup_matrix<VD_TYPE,8,8> a,b;
            simdgroup_load(a,a_ptr+tile*8,32);
            simdgroup_load(b,b_ptr+tile*64,8);
            simdgroup_multiply_accumulate(sum,a,b,sum);
        }
        simdgroup_barrier(mem_flags::mem_threadgroup);
    }
    simdgroup_store(sum,result,8);
    simdgroup_barrier(mem_flags::mem_threadgroup);
    if(lane<8)y[row+lane]=T(result[lane]);
    '''
    return mx.fast.metal_kernel(name=f'vd_tensor_fp8_gemv_{kind}',input_names=['x','weights','scales'],output_names=['y'],header='#include <metal_simdgroup_matrix>\n#define VD_TYPE '+kind+'\n',source=source,compile_options={'math_mode':'safe'})


def gemv(x,weights,scales,kind='bfloat',groups=4):
    import mlx.core as mx
    n,k=weights.shape[0],x.shape[-1]
    return kernel(kind)(inputs=[x,weights,scales],template=[('T',x.dtype),('N',n),('K',k),('GROUPS',groups)],grid=(32,n//8,1),threadgroup=(32,groups,1),output_shapes=[x.shape[:-1]+(n,)],output_dtypes=[x.dtype])[0]


def main(args):
    import json,time
    import mlx.core as mx
    import numpy as np
    args.output.mkdir(parents=True,exist_ok=False);report=dict(audio_played=False,production_enabled=False,cases=[])
    for n,k in ((1536,1024),(16384,1024),(1024,8192)):
        x=mx.random.normal((1,1,k),key=mx.random.key(43)).astype(mx.bfloat16)
        weights,scales=mx.quantize((mx.random.normal((n,k),key=mx.random.key(44))*.02).astype(mx.bfloat16),group_size=32,bits=8,mode='mxfp8')
        original=mx.compile(lambda x:mx.quantized_matmul(x,weights,scales,transpose=True,group_size=32,bits=8,mode='mxfp8'))
        expected=original(x);mx.eval(expected)
        for kind in ('bfloat','half'):
            row=dict(n=n,k=k,kind=kind)
            try:
                graph=mx.compile(lambda x:gemv(x,weights,scales,kind,args.groups));actual=graph(x);mx.eval(actual)
                delta=actual.astype(mx.float32)-expected.astype(mx.float32)
                row.update(same=bool(mx.array_equal(actual,expected).item()),max_error=float(mx.max(mx.abs(delta)).item()),relative_l2=float(mx.sqrt(mx.sum(delta**2)/mx.sum(expected.astype(mx.float32)**2)).item()),different_fraction=float(mx.mean(actual!=expected).item()))
                timings={'ordinary':[],'candidate':[]}
                for repeat in range(12):
                    order=[('ordinary',original),('candidate',graph)]
                    if repeat%2:order.reverse()
                    for name,fn in order:
                        began=time.perf_counter();mx.eval(fn(x));timings[name].append((time.perf_counter()-began)*1000)
                row['median_ms']={name:float(np.median(values)) for name,values in timings.items()}
                full=mx.dequantize(weights,scales,group_size=32,bits=8,mode='mxfp8',dtype=mx.bfloat16)
                row['half_operands_exact']=bool(mx.array_equal(full,full.astype(mx.float16).astype(mx.bfloat16)).item()) and bool(mx.array_equal(x,x.astype(mx.float16).astype(mx.bfloat16)).item())
            except RuntimeError as exc:row['unsupported']=str(exc)[:1600]
            report['cases'].append(row);(args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(row),flush=True)


if __name__=='__main__':
    import argparse
    from pathlib import Path
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--groups',type=int,default=4);args=parser.parse_args()
    main(args)
