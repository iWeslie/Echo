"""QA-only original-weight GEMV with interval-certified BF16 output.

Power-of-two tile scaling represents BF16 activations and MXFP8 weights
exactly as half operands. Float32 matrix accumulation is bounded against the
original scalar accumulation. A row is used only if the entire interval
rounds to one BF16 value; otherwise its original scalar arithmetic is run.
This is not requantization and does not change a checkpoint or voice.
"""
from functools import lru_cache


@lru_cache(maxsize=2)
def kernel(conversion_check=False):
    import mlx.core as mx
    source=r'''
    uint lane=thread_index_in_simdgroup;
    uint sg=thread_position_in_threadgroup.y;
    uint row=thread_position_in_grid.y*8;
    threadgroup half astore[GROUPS*256],bstore[GROUPS*256];
    threadgroup float rstore[GROUPS*64],candidates[GROUPS*8];
    threadgroup uint needs[GROUPS*8];
    threadgroup half* ap=astore+sg*256;
    threadgroup half* bp=bstore+sg*256;
    threadgroup float* rp=rstore+sg*64;
    threadgroup float* cp=candidates+sg*8;
    threadgroup uint* np=needs+sg*8;
    float accum[8];for(uint b=0;b<8;++b)accum[b]=0;
    float xsum=0;bool force=false;
    for(uint col=0;col<K;col+=32){
        float xv=float(x[col+lane]);
        xsum+=xv*xv;
        int xe=xv!=0?ilogb(abs(xv)):0;
        int xmin=simd_min(xv!=0?xe:10000),xmax=simd_max(xv!=0?xe:-10000);
        bool bad=simd_any(!isfinite(xv)||(xv!=0&&(xe < -40||xe > 40)));
        uint rr=lane/4,sub=(lane%4)*8;
        uint sb=uint(scales[(row+rr)*(K/32)+col/32]);
        float scale=as_type<float>(sb==0?0x400000u:sb<<23);
        uint2 packed=*(const device uint2 *)(weights+((row+rr)*K+col+sub)/4);
        float w[8];int wmin=10000,wmax=-10000;
        #pragma unroll
        for(uint i=0;i<8;++i){
            uint byte=(packed[i/4]>>((i%4)*8))&255;
            ushort mag=ushort(byte&127);
            ushort bits=(mag<<7)|(((mag+1)>>7)<<14)|((byte&128)<<8);
            w[i]=float(as_type<half>(bits)*half(256.0f))*scale;
            if(w[i]!=0){int e=ilogb(abs(w[i]));wmin=min(wmin,e);wmax=max(wmax,e);}
            bad=bad||!isfinite(w[i]);
        }
        wmin=simd_min(wmin);wmax=simd_max(wmax);
        bad=simd_any(bad)||((wmax!=-10000)&&(wmin < -40||wmax > 40));
        int alow=-17-xmin,ahigh=15-xmax,blow=-17-wmin,bhigh=15-wmax;
        bad=bad||alow>ahigh||blow>bhigh;
        if(bad){force=true;continue;}
        int ashift=clamp(0,alow,ahigh),bshift=clamp(0,blow,bhigh);
        float xa=ldexp(xv,ashift);half hx=half(xa);
        if(CHECK_CONVERSION)bad=float(hx)!=xa;
        for(uint r=0;r<8;++r)ap[r*32+lane]=hx;
        #pragma unroll
        for(uint i=0;i<8;++i){
            float wb=ldexp(w[i],bshift);half hw=half(wb);
            if(CHECK_CONVERSION)bad=bad||(float(hw)!=wb);
            bp[(sub+i)*8+rr]=hw;
        }
        force=force||simd_any(bad);
        simdgroup_barrier(mem_flags::mem_threadgroup);
        simdgroup_float8x8 partial(0.0f);
        #pragma unroll
        for(uint tile=0;tile<4;++tile){
            simdgroup_half8x8 a,b;
            simdgroup_load(a,ap+tile*8,32);
            simdgroup_load(b,bp+tile*64,8);
            simdgroup_multiply_accumulate(partial,a,b,partial);
        }
        simdgroup_store(partial,rp,8);
        simdgroup_barrier(mem_flags::mem_threadgroup);
        if(lane<8)accum[(col/32)%8]+=ldexp(rp[lane],-ashift-bshift);
        simdgroup_barrier(mem_flags::mem_threadgroup);
    }
    float normx=sqrt(simd_sum(xsum))*1.002f;
    float orig_ops=float(K/256+40),tensor_ops=float(32+(K/32+7)/8+4);
    float unit=0x1p-24f;
    float coeff=(orig_ops*unit/(1-orig_ops*unit)+tensor_ops*unit/(1-tensor_ops*unit))*1.01f;
    if(lane<8){
        float a=(accum[0]+accum[1])+(accum[2]+accum[3]);
        float b=(accum[4]+accum[5])+(accum[6]+accum[7]);
        float candidate=a+b;
        float error=coeff*normx*row_norm[row+lane];
        ushort lo=as_type<ushort>(T(candidate-error));
        ushort hi=as_type<ushort>(T(candidate+error));
        cp[lane]=candidate;
        np[lane]=force||!isfinite(candidate)||!isfinite(error)||(lo!=hi);
        if(!np[lane])y[row+lane]=T(candidate);
    }
    simdgroup_barrier(mem_flags::mem_threadgroup);
    for(uint r=0;r<8;++r){
        if(np[r]){
            float total=0;
            for(uint col=lane*8;col<K;col+=256){
                uint sb=uint(scales[(row+r)*(K/32)+col/32]);
                float scale=as_type<float>(sb==0?0x400000u:sb<<23);
                uint2 packed=*(const device uint2 *)(weights+((row+r)*K+col)/4);
                float subtotal=0;
                #pragma unroll
                for(uint i=0;i<8;++i){
                    uint byte=(packed[i/4]>>((i%4)*8))&255;
                    ushort mag=ushort(byte&127);
                    ushort bits=(mag<<7)|(((mag+1)>>7)<<14)|((byte&128)<<8);
                    float weight=float(as_type<half>(bits)*half(256.0f));
                    subtotal+=float(x[col+i])*weight;
                }
                total+=scale*subtotal;
            }
            float value=simd_sum(total);
            if(lane==0)y[row+r]=T(value);
        }
    }
    if(lane==0){uint count=0;for(uint r=0;r<8;++r)count+=np[r];checks[row/8]=count;}
    '''
    return mx.fast.metal_kernel(name=f'vd_certified_fp8_matrix_v1_{int(conversion_check)}',input_names=['x','weights','scales','row_norm'],output_names=['y','checks'],header='#include <metal_simdgroup_matrix>\n',source=source,compile_options={'math_mode':'safe'})


def norms(weights,scales,k):
    import mlx.core as mx
    full=mx.dequantize(weights,scales,group_size=32,bits=8,mode='mxfp8',dtype=mx.float32)
    # Positive sums: for K <= 16384 this factor covers even a serial F32
    # sum's forward error, sqrt rounding, and the final F32 multiplication.
    result=mx.sqrt(mx.sum(full*full,axis=-1))*1.002
    mx.eval(result);return result


def gemv(x,weights,scales,row_norm,groups=4,conversion_check=False):
    n,k=weights.shape[0],x.shape[-1]
    return kernel(conversion_check)(inputs=[x,weights,scales,row_norm],template=[('T',x.dtype),('N',n),('K',k),('GROUPS',groups),('CHECK_CONVERSION',conversion_check)],grid=(32,n//8,1),threadgroup=(32,groups,1),output_shapes=[x.shape[:-1]+(n,),(n//8,)],output_dtypes=[x.dtype,__import__('mlx.core',fromlist=['uint32']).uint32])


def main(args):
    import json,time
    import mlx.core as mx
    import numpy as np
    args.output.mkdir(parents=True,exist_ok=False);report=dict(audio_played=False,production_enabled=False,cases=[])
    for n,k in ((1536,1024),(16384,1024),(1024,8192)):
        weights,scales=mx.quantize((mx.random.normal((n,k),key=mx.random.key(44))*.02).astype(mx.bfloat16),group_size=32,bits=8,mode='mxfp8')
        row_norm=norms(weights,scales,k)
        original=mx.compile(lambda x:mx.quantized_matmul(x,weights,scales,transpose=True,group_size=32,bits=8,mode='mxfp8'))
        graph=mx.compile(lambda x:gemv(x,weights,scales,row_norm,args.groups,True))
        for seed in range(args.seeds):
            x=mx.random.normal((1,1,k),key=mx.random.key(43+seed)).astype(mx.bfloat16)
            if seed==1:x=mx.where(mx.arange(k)%31==0,x*1e-10,x)
            elif seed==2:x=x*0
            elif seed==3:x=x*256
            expected=original(x);actual,checks=graph(x);mx.eval(expected,actual,checks)
            row=dict(n=n,k=k,seed=seed,same=bool(mx.array_equal(actual,expected).item()),max_error=float(mx.max(mx.abs(actual.astype(mx.float32)-expected.astype(mx.float32))).item()),fallback_fraction=float(mx.sum(checks).item())/n)
            if not row['same']:
                row['mismatches']=int(mx.sum(actual!=expected).item())
            if seed==0:
                times={'ordinary':[],'candidate':[]}
                for repeat in range(12):
                    order=[('ordinary',original),('candidate',graph)]
                    if repeat%2:order.reverse()
                    for name,fn in order:
                        began=time.perf_counter();mx.eval(fn(x));times[name].append((time.perf_counter()-began)*1000)
                row['median_ms']={name:float(np.median(values)) for name,values in times.items()}
            report['cases'].append(row);(args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(row),flush=True)
            if not row['same']:raise AssertionError('Certified output differs from the original scalar path')


if __name__=='__main__':
    import argparse
    from pathlib import Path
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--groups',type=int,default=4);parser.add_argument('--seeds',type=int,default=6);main(parser.parse_args())
