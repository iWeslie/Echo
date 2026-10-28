"""QA-only original MXFP8 values on the half SIMD-matrix unit.

Power-of-two scaling keeps all BF16 activation bits and all FP8 weight bits.
Unsupported activation ranges use the original scalar operation in-kernel.
Accumulation remains Float32, but its order differs: this is mathematical
equivalence, not a claim that all BF16 rounded outputs are bit-identical.
"""
from functools import lru_cache


@lru_cache(maxsize=1)
def stats_kernel():
    import mlx.core as mx
    return mx.fast.metal_kernel(name='vd_exact_half_range_v1',input_names=['x'],output_names=['stats'],source='''
    uint lane=thread_index_in_simdgroup;
    float smallest=INFINITY,largest=0;bool valid=true;
    for(uint i=lane;i<K*M;i+=32){
        float v=float(x[i]);valid=valid&&isfinite(v);
        if(v!=0){smallest=min(smallest,abs(v));largest=max(largest,abs(v));}
    }
    smallest=simd_min(smallest);largest=simd_max(largest);valid=simd_all(valid);
    int lower=largest==0?10000:ilogb(smallest),upper=largest==0?-10000:ilogb(largest);
    int lo=-17-lower,hi=15-upper;
    valid=valid&&(lo<=hi)&&((upper==-10000)||(lower>=-40&&upper<=40));
    if(lane==0){stats[0]=valid?clamp(0,lo,hi):0;stats[1]=valid?1:0;}
    ''',compile_options={'math_mode':'safe'})


@lru_cache(maxsize=1)
def matrix_kernel():
    import mlx.core as mx
    return mx.fast.metal_kernel(name='vd_scaled_original_fp8_matrix_v1',input_names=['x','weights','scales','stats'],output_names=['y'],header='#include <metal_simdgroup_matrix>\n',source='''
    uint lane=thread_index_in_simdgroup;
    uint sg=thread_position_in_threadgroup.y;
    uint row=(SPLIT?threadgroup_position_in_grid.y:thread_position_in_grid.y)*8;
    int ashift=FUSED?8:stats[0];
    bool valid=FUSED?true:bool(stats[1]);
    if(FUSED){for(uint i=lane;i<K*M;i+=32){float v=float(x[i]);valid=valid&&isfinite(v)&&float(half(v*256.0f))*(1.0f/256.0f)==v;}valid=simd_all(valid);}
    if(!valid){
        if(SPLIT&&sg!=0)return;
        for(uint vector=0;vector<M;++vector){
        float total[8];for(uint r=0;r<8;++r)total[r]=0;
        for(uint col=lane*8;col<K;col+=256){
            float xs[8];for(uint i=0;i<8;++i)xs[i]=float(x[vector*K+col+i]);
            for(uint r=0;r<8;++r){
                uint sb=uint(scales[(row+r)*(K/32)+col/32]);
                float scale=as_type<float>(sb==0?0x400000u:sb<<23);
                uint2 packed=*(const device uint2 *)(weights+((row+r)*K+col)/4);
                float subtotal=0;
                #pragma unroll
                for(uint i=0;i<8;++i){
                    uint byte=(packed[i/4]>>((i%4)*8))&255;
                    ushort mag=ushort(byte&127);
                    ushort bits=(mag<<7)|(((mag+1)>>7)<<14)|((byte&128)<<8);
                    subtotal+=xs[i]*float(as_type<half>(bits)*half(256.0f));
                }
                total[r]+=scale*subtotal;
            }
        }
        for(uint r=0;r<8;++r){float v=simd_sum(total[r]);if(lane==0)y[vector*N+row+r]=T(v);}
        }
        return;
    }
    threadgroup half astore[GROUPS*256],bstore[GROUPS*256];
    threadgroup float rstore[GROUPS*64];
    threadgroup half* ap=astore+sg*256;
    threadgroup half* bp=bstore+sg*256;
    threadgroup float* rp=rstore+sg*64;
    simdgroup_float8x8 c0(0.0f),c1(0.0f),c2(0.0f),c3(0.0f);
    float input_scale=as_type<float>(uint(127+ashift)<<23);
    float output_scale=as_type<float>(uint(127-ashift-W_SHIFT)<<23);
    for(uint col=SPLIT?sg*32:0;col<K;col+=(SPLIT?GROUPS:1)*32){
        for(uint r=0;r<8;++r)ap[r*32+lane]=r<M?half(float(x[r*K+col+lane])*input_scale):half(0);
        uint r=lane/4,sub=(lane%4)*8;
        uint sb=uint(scales[(row+r)*(K/32)+col/32]);
        float scale=as_type<float>(uint(int(sb)+W_SHIFT)<<23);
        uint2 packed=*(const device uint2 *)(weights+((row+r)*K+col+sub)/4);
        #pragma unroll
        for(uint i=0;i<8;++i){
            uint byte=(packed[i/4]>>((i%4)*8))&255;
            ushort mag=ushort(byte&127);
            ushort bits=(mag<<7)|(((mag+1)>>7)<<14)|((byte&128)<<8);
            bp[(sub+i)*8+r]=half(float(as_type<half>(bits)*half(256.0f))*scale);
        }
        simdgroup_barrier(mem_flags::mem_threadgroup);
        simdgroup_half8x8 a,b;
        simdgroup_load(a,ap,32);simdgroup_load(b,bp,8);simdgroup_multiply_accumulate(c0,a,b,c0);
        simdgroup_load(a,ap+8,32);simdgroup_load(b,bp+64,8);simdgroup_multiply_accumulate(c1,a,b,c1);
        simdgroup_load(a,ap+16,32);simdgroup_load(b,bp+128,8);simdgroup_multiply_accumulate(c2,a,b,c2);
        simdgroup_load(a,ap+24,32);simdgroup_load(b,bp+192,8);simdgroup_multiply_accumulate(c3,a,b,c3);
        simdgroup_barrier(mem_flags::mem_threadgroup);
    }
    float v0[2],v1[2],v2[2],v3[2];
    simdgroup_store(c0,rp,8);simdgroup_barrier(mem_flags::mem_threadgroup);for(uint i=0;i<2;++i)v0[i]=rp[lane+i*32];simdgroup_barrier(mem_flags::mem_threadgroup);
    simdgroup_store(c1,rp,8);simdgroup_barrier(mem_flags::mem_threadgroup);for(uint i=0;i<2;++i)v1[i]=rp[lane+i*32];simdgroup_barrier(mem_flags::mem_threadgroup);
    simdgroup_store(c2,rp,8);simdgroup_barrier(mem_flags::mem_threadgroup);for(uint i=0;i<2;++i)v2[i]=rp[lane+i*32];simdgroup_barrier(mem_flags::mem_threadgroup);
    simdgroup_store(c3,rp,8);simdgroup_barrier(mem_flags::mem_threadgroup);for(uint i=0;i<2;++i)v3[i]=rp[lane+i*32];
    simdgroup_barrier(mem_flags::mem_threadgroup);
    if(SPLIT){for(uint i=0;i<2;++i)rp[lane+i*32]=(v0[i]+v1[i])+(v2[i]+v3[i]);threadgroup_barrier(mem_flags::mem_threadgroup);if(sg==0){for(uint i=0;i<2;++i){uint index=lane+i*32;if(index/8<M){float v=0;for(uint g=0;g<GROUPS;++g)v+=rstore[g*64+index];y[(index/8)*N+row+index%8]=T(v*output_scale);}}}}
    else for(uint i=0;i<2;++i){uint index=lane+i*32;if(index/8<M)y[(index/8)*N+row+index%8]=T(((v0[i]+v1[i])+(v2[i]+v3[i]))*output_scale);}
    ''',compile_options={'math_mode':'safe'})


def weight_shift(scales):
    import mlx.core as mx
    bounds=mx.stack([mx.min(scales),mx.max(scales)]).astype(mx.int32).tolist();lo,hi=bounds
    lower,upper=119-lo,134-hi
    return max(lower,min(0,upper)) if lower<=upper and lo>=64 and hi<=192 else None


def gemv(x,weights,scales,shift,groups=4,split=False,fused=False):
    import mlx.core as mx
    n,k,m=weights.shape[0],x.shape[-1],x.size//x.shape[-1]
    assert 1<=m<=8
    stats=mx.array([8,1],mx.int32) if fused else stats_kernel()(inputs=[x],template=[('K',k),('M',m)],grid=(32,1,1),threadgroup=(32,1,1),output_shapes=[(2,)],output_dtypes=[mx.int32])[0]
    result=matrix_kernel()(inputs=[x,weights,scales,stats],template=[('T',x.dtype),('N',n),('K',k),('M',m),('GROUPS',groups),('W_SHIFT',shift),('SPLIT',split),('FUSED',fused)],grid=(32,n//8*(groups if split else 1),1),threadgroup=(32,groups,1),output_shapes=[x.shape[:-1]+(n,)],output_dtypes=[x.dtype])[0]
    return result,stats


class Accelerator:
    def __init__(self,runtime,split=False,groups=4,minimum=1,fused=False):
        self.runtime=runtime;self.weights={};self.original=None;self.split=split;self.groups=groups;self.minimum=minimum;self.fused=fused
    def prepare(self):
        import mlx.core as mx
        import mlx.nn as nn
        model=self.runtime.owner();candidates=[]
        for module in (model.depth_decoder,model.backbone_model):
            for _,layer in module.named_modules():
                if isinstance(layer,nn.QuantizedLinear) and (layer.group_size,layer.bits,layer.mode)==(32,8,'mxfp8'):
                    candidates.append((layer.weight,layer.scales))
        for block in self.runtime.packed_depth or ():
            for name in ('qkv','gate_up'):
                packed=getattr(block,name).packed
                if packed:candidates.append(packed[:2])
        for weights,scales in candidates:
            n,k=weights.shape[0],weights.shape[1]*4
            if n%8 or k%256:continue
            shift=weight_shift(scales)
            if shift is not None:self.weights[id(weights)]=(weights,scales,shift)
        return len(self.weights)
    def __enter__(self):
        import mlx.core as mx
        self.original=mx.quantized_matmul
        def call(x,weights,scales,biases=None,**kw):
            entry=self.weights.get(id(weights))
            if entry is not None and x.dtype==mx.bfloat16 and self.minimum<=x.size//x.shape[-1]<=8 and kw.get('transpose',True) and biases is None and kw.get('group_size')==32 and kw.get('bits')==8 and kw.get('mode')=='mxfp8':
                return gemv(x,weights,scales,entry[2],self.groups,self.split,self.fused)[0]
            return self.original(x,weights,scales,biases,**kw)
        mx.quantized_matmul=call;return self
    def __exit__(self,*args):
        import mlx.core as mx
        mx.quantized_matmul=self.original


def main(args):
    import json,time
    import mlx.core as mx
    import numpy as np
    args.output.mkdir(parents=True,exist_ok=False);report=dict(audio_played=False,production_enabled=False,cases=[])
    for n,k in ((1536,1024),(16384,1024),(1024,8192)):
        weights,scales=mx.quantize((mx.random.normal((n,k),key=mx.random.key(44))*.02).astype(mx.bfloat16),group_size=32,bits=8,mode='mxfp8');shift=weight_shift(scales);assert shift is not None
        original=mx.compile(lambda x:mx.quantized_matmul(x,weights,scales,transpose=True,group_size=32,bits=8,mode='mxfp8'))
        candidate=mx.compile(lambda x:gemv(x,weights,scales,shift,args.groups,args.split,args.fused))
        for seed in range(6):
            x=mx.random.normal((1,args.vectors,k),key=mx.random.key(43+seed)).astype(mx.bfloat16)
            if seed==1:x=mx.where(mx.arange(k)%31==0,x*1e-10,x)
            elif seed==2:x=x*0
            elif seed==3:x=x*256
            expected=original(x);actual,stats=candidate(x);mx.eval(expected,actual,stats)
            control=stats.tolist();a=control[0]
            full=mx.dequantize(weights,scales,group_size=32,bits=8,mode='mxfp8',dtype=mx.float32)
            exactw=mx.array_equal(full,(full*2.**shift).astype(mx.float16).astype(mx.float32)*2.**(-shift))
            exactx=mx.array_equal(x.astype(mx.float32),(x.astype(mx.float32)*2.**a).astype(mx.float16).astype(mx.float32)*2.**(-a))
            delta=actual.astype(mx.float32)-expected.astype(mx.float32)
            row=dict(n=n,k=k,seed=seed,shift=shift,stats=control,half_weights_exact=bool(exactw.item()),half_activations_exact=bool(exactx.item()),same=bool(mx.array_equal(actual,expected).item()),max_error=float(mx.max(abs(delta)).item()),relative_l2=float(mx.sqrt(mx.sum(delta**2)/mx.maximum(mx.sum(expected.astype(mx.float32)**2),1e-30)).item()))
            if control[1] and not args.fused:assert row['half_weights_exact'] and row['half_activations_exact']
            elif not args.split:assert row['same']
            if seed==0:
                times={'ordinary':[],'candidate':[]}
                for repeat in range(12):
                    order=[('ordinary',original),('candidate',candidate)]
                    if repeat%2:order.reverse()
                    for name,fn in order:
                        began=time.perf_counter();mx.eval(fn(x));times[name].append((time.perf_counter()-began)*1000)
                row['median_ms']={name:float(np.median(values)) for name,values in times.items()}
            report['cases'].append(row);(args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(row),flush=True)


if __name__=='__main__':
    import argparse
    from pathlib import Path
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--split',action='store_true');parser.add_argument('--groups',type=int,default=4);parser.add_argument('--vectors',type=int,choices=(1,2,4,8),default=1);parser.add_argument('--fused',action='store_true');main(parser.parse_args())
