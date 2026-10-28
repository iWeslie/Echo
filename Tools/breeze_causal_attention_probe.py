"""QA-only parallel causal vector attention; scalar-prefix arithmetic retained.

Arithmetic adapted from Apple's MLX sdpa_vector.h (Copyright 2024 Apple Inc.,
MIT license). Every query uses the same 32 SIMD groups as a single-query call.
This avoids selecting the different multi-query matrix attention algorithm.
"""
from functools import lru_cache


@lru_cache(maxsize=4)
def kernel(mode='fast',dynamic=False):
    import mlx.core as mx
    source='''
        constexpr int BN=32, BD=32, PER=D/BD;
        uint head=threadgroup_position_in_grid.x;
        uint query_index=threadgroup_position_in_grid.y;
        uint position=POSITION_BASE+query_index;
        uint simd_gid=simdgroup_index_in_threadgroup;
        uint simd_lid=thread_index_in_simdgroup;
        thread float q[PER],k[PER],o[PER];
        threadgroup float outputs[BN*BD],max_scores[BN],sum_exp_scores[BN];
        uint qoffset=(head*L+query_index)*D+simd_lid*PER;
        uint koffset=(head/GQA*N+simd_gid)*D+simd_lid*PER;
        for(uint i=0;i<PER;++i){q[i]=scale[0]*queries[qoffset+i];o[i]=0;}
        float max_score=-3.4028234663852886e+38f;
        float sum_exp_score=0;
        if(simd_gid<=position){
            for(uint j=0;j<PER;++j)k[j]=keys[koffset+j];
            float score=0;
            for(uint j=0;j<PER;++j)score+=q[j]*k[j];
            score=simd_sum(score);
            float new_max=max(max_score,score);
            float factor=fast::exp(max_score-new_max);
            float exp_score=fast::exp(score-new_max);
            max_score=new_max;
            sum_exp_score=sum_exp_score*factor+exp_score;
            for(uint j=0;j<PER;++j)o[j]=o[j]*factor+exp_score*values[koffset+j];
        }
        if(simd_lid==0){max_scores[simd_gid]=max_score;sum_exp_scores[simd_gid]=sum_exp_score;}
        threadgroup_barrier(mem_flags::mem_threadgroup);
        max_score=max_scores[simd_lid];
        float new_max=simd_max(max_score);
        float factor=fast::exp(max_score-new_max);
        sum_exp_score=simd_sum(sum_exp_scores[simd_lid]*factor);
        for(uint i=0;i<PER;++i){
            outputs[simd_lid*BD+simd_gid]=o[i];
            threadgroup_barrier(mem_flags::mem_threadgroup);
            o[i]=simd_sum(outputs[simd_gid*BD+simd_lid]*factor);
            o[i]=sum_exp_score==0?o[i]:(o[i]/sum_exp_score);
            threadgroup_barrier(mem_flags::mem_threadgroup);
        }
        if(simd_lid==0){
            uint ooffset=(head*L+query_index)*D+simd_gid*PER;
            for(uint i=0;i<PER;++i)out[ooffset+i]=T(o[i]);
        }
        '''.replace('POSITION_BASE','uint(position_offset[0])' if dynamic else 'OFFSET')
    return mx.fast.metal_kernel(name=f'voicedock_causal_vector_qa_v2_{mode}_{int(dynamic)}',
        input_names=['queries','keys','values','scale']+(['position_offset'] if dynamic else []),output_names=['out'],
        compile_options={'math_mode':mode},source=source)


def attend(q,k,v,scale,mode='fast',offset=0):
    import mlx.core as mx
    assert q.shape[0]==1 and q.shape[-1]==128 and q.shape[2]<=32
    assert k.shape==v.shape and offset+q.shape[2]==k.shape[2]<=32
    return kernel(mode)(inputs=[mx.contiguous(q),mx.contiguous(k),mx.contiguous(v),mx.array([scale],mx.float32)],
        template=[('T',q.dtype),('D',q.shape[-1]),('L',q.shape[2]),('N',k.shape[2]),('OFFSET',offset),('GQA',q.shape[1]//k.shape[1])],
        grid=(32*q.shape[1],32*q.shape[2],1),threadgroup=(32,32,1),
        output_shapes=[q.shape],output_dtypes=[q.dtype])[0]


def fixed_attend(q,k,v,scale,offset):
    import mlx.core as mx
    assert q.shape[0]==1 and q.shape[-1]==128 and k.shape==v.shape and k.shape[2]==32
    return kernel('safe',True)(inputs=[mx.contiguous(q),mx.contiguous(k),mx.contiguous(v),mx.array([scale],mx.float32),offset.reshape(1)],
        template=[('T',q.dtype),('D',128),('L',q.shape[2]),('N',32),('OFFSET',0),('GQA',q.shape[1]//k.shape[1])],
        grid=(32*q.shape[1],32*q.shape[2],1),threadgroup=(32,32,1),output_shapes=[q.shape],output_dtypes=[q.dtype])[0]


if __name__=='__main__':
    import argparse,json,time
    from pathlib import Path
    import mlx.core as mx
    import numpy as np
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    report={'production_enabled':False,'audio_played':False,'cases':[]}
    for seed in (1,17,42):
        mx.random.seed(seed)
        q,k,v=[mx.random.normal(shape).astype(mx.bfloat16) for shape in ((1,8,16,128),(1,2,16,128),(1,2,16,128))]
        def scalar(q,k,v):
            return mx.concatenate([mx.fast.scaled_dot_product_attention(q[:,:,i:i+1,:],mx.contiguous(k[:,:,:i+1,:]),mx.contiguous(v[:,:,:i+1,:]),scale=128**-.5) for i in range(16)],axis=2)
        expected=scalar(q,k,v);mx.eval(expected)
        for mode in ('fast','safe'):
            actual=attend(q,k,v,128**-.5,mode);mx.eval(actual)
            row={'seed':seed,'mode':mode,'same':bool(mx.array_equal(expected,actual).item()),'max_error':float(mx.max(mx.abs(expected.astype(mx.float32)-actual.astype(mx.float32))).item()),'times':{}}
            for name,fn in [('serial',scalar),('parallel',lambda q,k,v:attend(q,k,v,128**-.5,mode))]:
                graph=mx.compile(fn);mx.eval(graph(q,k,v));samples=[]
                for _ in range(16):
                    began=time.perf_counter();mx.eval(graph(q,k,v));samples.append((time.perf_counter()-began)*1000)
                row['times'][name]=float(np.median(samples))
            report['cases'].append(row);print(json.dumps(row),flush=True)
            (args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n')
