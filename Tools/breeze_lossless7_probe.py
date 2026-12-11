"""QA-only lossless 7-bit common-code packing of original MXFP8 bytes.

Uncommon magnitudes retain their exact six original bits in a side stream.
All scales, signs, subnormals and arithmetic stay intact; no requantization.
"""
import argparse
import json
from pathlib import Path
import time
import numpy as np


def pack_bits(values, bits, group):
    values=np.asarray(values,np.uint8).reshape(-1)
    padded=np.pad(values,(0,(-values.size)%group)).reshape(-1,group)
    words=np.zeros(padded.shape[0],np.uint64)
    for index in range(group):words|=padded[:,index].astype(np.uint64)<<(index*bits)
    data=words.view(np.uint8).reshape(-1,8)[:,:bits*group//8].copy().reshape(-1)
    return np.pad(data,(0,12+(-data.size)%4)).view(np.uint32)


class Packed7:
    def __init__(self, weights, scales):
        import mlx.core as mx
        self.n,self.k=weights.shape[0],weights.shape[1]*4
        raw=np.asarray(weights).view(np.uint8).reshape(self.n,self.k)
        magnitude=raw&127
        if np.any(magnitude==127):raise ValueError('Nonfinite FP8 is not supported')
        rare=magnitude<64
        codes=((raw>>7)<<6)|np.where(rare,63,magnitude-64).astype(np.uint8)
        counts=rare.reshape(self.n,self.k//256,256).sum(axis=-1,dtype=np.uint16)
        block_prefix=np.cumsum(counts,axis=-1,dtype=np.uint16)-counts
        row_counts=counts.sum(axis=-1,dtype=np.uint32)
        row_prefix=np.cumsum(row_counts,dtype=np.uint32)-row_counts
        self.codes=mx.array(pack_bits(codes,7,8))
        self.exceptions=mx.array(pack_bits(magnitude[rare],6,4))
        self.blocks=mx.array(block_prefix)
        self.rows=mx.array(row_prefix)
        self.scales=scales
        mx.eval(self.codes,self.exceptions,self.blocks,self.rows,self.scales)
        self.original_bytes=weights.nbytes+scales.nbytes
        self.packed_bytes=sum(x.nbytes for x in (self.codes,self.exceptions,self.blocks,self.rows,self.scales))
        self.rare_fraction=float(np.mean(rare))

    def __call__(self,inputs,rows=4,groups=4):
        import mlx.core as mx
        return kernel()(inputs=[inputs,self.codes,self.scales,self.rows,self.blocks,self.exceptions],
            template=[('T',inputs.dtype),('K',self.k),('ROWS',rows)],
            grid=(32,self.n//rows,1),threadgroup=(32,groups,1),
            output_shapes=[(*inputs.shape[:-1],self.n)],output_dtypes=[inputs.dtype])[0]


_kernel=None
def kernel():
    global _kernel
    if _kernel is not None:return _kernel
    import mlx.core as mx
    source='''
        uint lane=thread_index_in_simdgroup;
        uint row=thread_position_in_grid.y*ROWS;
        float total[ROWS];
        for(uint r=0;r<ROWS;++r)total[r]=0.0f;
        for(uint col=lane*8;col<K;col+=256){
            float xs[8];
            for(uint i=0;i<8;++i)xs[i]=float(x[col+i]);
            for(uint r=0;r<ROWS;++r){
                uint byte_offset=(row+r)*(K*7/8)+(col/8)*7;
                uint offset=byte_offset/4,shift=(byte_offset%4)*8;
                ulong bits=(ulong(packed[offset])|(ulong(packed[offset+1])<<32))>>shift;
                bits|=(ulong(packed[offset+2])<<32)<<(32-shift);
                uint codes[8],mask=0;
                #pragma unroll
                for(uint i=0;i<8;++i){
                    codes[i]=uint((bits>>(i*7))&127);
                    if((codes[i]&63)==63)mask|=1u<<i;
                }
                uint before=simd_prefix_exclusive_sum(popcount(mask));
                uint rare_offset=row_base[row+r]+uint(block_base[(row+r)*(K/256)+col/256])+before;
                uint sb=uint(scales[(row+r)*(K/32)+col/32]);
                float scale=as_type<float>(sb==0?0x400000u:sb<<23);
                float subtotal=0.0f;
                #pragma unroll
                for(uint i=0;i<8;++i){
                    uint code=codes[i];
                    uint magnitude=(code&63)+64;
                    if((mask>>i)&1){
                        uint position=rare_offset*6;
                        ulong extra=ulong(exceptions[position/32])|(ulong(exceptions[position/32+1])<<32);
                        magnitude=uint((extra>>(position%32))&63);
                        ++rare_offset;
                    }
                    uint byte=magnitude|((code&64)<<1);
                    ushort m=ushort(byte&127);
                    ushort b=(m<<7)|(((m+1)>>7)<<14)|((byte&128)<<8);
                    float weight=float(as_type<half>(b)*half(256.0f));
                    subtotal+=xs[i]*weight;
                }
                total[r]+=scale*subtotal;
            }
        }
        for(uint r=0;r<ROWS;++r){
            float result=simd_sum(total[r]);
            if(lane==0)y[row+r]=T(result);
        }
    '''
    _kernel=mx.fast.metal_kernel(name='vd_lossless_fp8_7bit',
        input_names=['x','packed','scales','row_base','block_base','exceptions'],
        output_names=['y'],source=source,compile_options={'math_mode':'safe'})
    return _kernel


def run(args):
    import mlx.core as mx
    args.output.mkdir(parents=True,exist_ok=False)
    weights={}
    for path in args.snapshot.glob('*.safetensors'):weights.update(mx.load(str(path)))
    report=[]
    for name in ('gate_up','down'):
        prefix='depth_decoder.model.layers.0.mlp.'
        if name=='gate_up':
            w=mx.concatenate([weights[prefix+'gate_proj.weight'],weights[prefix+'up_proj.weight']],axis=0)
            s=mx.concatenate([weights[prefix+'gate_proj.scales'],weights[prefix+'up_proj.scales']],axis=0)
        else:w,s=weights[prefix+'down_proj.weight'],weights[prefix+'down_proj.scales']
        mx.eval(w,s)
        x=mx.random.normal((1,1,w.shape[1]*4),dtype=mx.bfloat16,key=mx.random.key(1113))
        start=time.perf_counter();p=Packed7(w,s);pack_seconds=time.perf_counter()-start
        def ordinary(x):return mx.quantized_matmul(x,w,s,transpose=True,group_size=32,bits=8,mode='mxfp8')
        expected=ordinary(x);mx.eval(expected)
        routes={'original':ordinary}
        for r,g in ((1,4),(2,4),(4,2),(4,4),(8,4),(8,8)):
            routes[f'r{r}g{g}']=lambda x,r=r,g=g:p(x,r,g)
        cases={}
        for route,fn in routes.items():
            actual=fn(x);mx.eval(actual)
            cases[route]=dict(identical=bool(mx.array_equal(actual,expected).item()),ms=[])
            def chain(value):
                for _ in range(16):
                    y=fn(value)
                    value=value+y[...,0:1]*1e-20
                return y
            compiled=mx.compile(chain)
            mx.eval(compiled(x))
            routes[route]=compiled
        for iteration in range(12):
            order=list(routes)
            order=order[iteration%len(order):]+order[:iteration%len(order)]
            for route in order:
                start=time.perf_counter();mx.eval(routes[route](x))
                cases[route]['ms'].append((time.perf_counter()-start)*1000/16)
        for value in cases.values():value['median_ms']=float(np.median(value['ms']))
        row=dict(name=name,shape=[p.n,p.k],rare_fraction=p.rare_fraction,pack_seconds=pack_seconds,
            original_bytes=p.original_bytes,packed_bytes=p.packed_bytes,ratio=p.packed_bytes/p.original_bytes,cases=cases)
        report.append(row)
        (args.output/'acceptance.json').write_text(json.dumps(report,indent=2))
        print(json.dumps(row),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot',type=Path,default=Path(str((Path(__file__).resolve().parents[1]/'Build/TestData'))+'/models/huggingface/hub/models--mlx-community--Breeze-TTS-2-mlx-8bit/snapshots/c6e4a2ff6ab9afba68b7853de802273ffe23fb49'))
    parser.add_argument('--output',type=Path,required=True)
    run(parser.parse_args())
