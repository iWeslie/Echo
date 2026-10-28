"""QA-only lossless FP8 exponent packing. Original scalar arithmetic retained.

Six-bit fixed data plus compact rare exponents. GPU reconstructs every
original FP8 byte; scales, all layers, adapters and sampling stay unchanged.
"""
from functools import lru_cache


def compress(weights):
    import mlx.core as mx
    import numpy as np
    n,k=weights.shape[0],weights.shape[1]*4;assert k%256==0
    offsets=[];records=[];cursor=0
    for start in range(0,n,128):
        raw=np.asarray(weights[start:start+128]).view(np.uint8).reshape(-1,256)
        exp=(raw>>3)&15;code=np.maximum(exp.astype(np.int16)-12,0).astype(np.uint8)
        fixed=(raw&7)|((raw>>4)&8)|(code<<4)
        words=np.sum(fixed.reshape(-1,32,8).astype(np.uint64)<<(np.arange(8,dtype=np.uint64)*6),axis=-1,dtype=np.uint64)
        main=words[...,None].view(np.uint8).reshape(-1,32,8)[...,:6].reshape(-1,192)
        eligible=code==0;rare=exp<12;counts=eligible.sum(axis=1);rcounts=rare.sum(axis=1)
        ranks=np.cumsum(eligible,axis=1)-1;rranks=np.cumsum(rare,axis=1)-1
        flags=np.zeros((raw.shape[0],32),np.uint8);values=np.zeros((raw.shape[0],128),np.uint8)
        rows,cols=np.where(rare)
        np.bitwise_or.at(flags,(rows,ranks[rows,cols]//8),(1<<(ranks[rows,cols]%8)).astype(np.uint8))
        np.bitwise_or.at(values,(rows,rranks[rows,cols]//2),(exp[rows,cols]<<(4*(rranks[rows,cols]%2))).astype(np.uint8))
        fbytes=(counts+7)//8;rbytes=(rcounts+1)//2;sizes=((192+fbytes+rbytes+3)//4)*4
        positions=np.cumsum(np.concatenate([[0],sizes[:-1]]));flat=np.zeros(int(sizes.sum()),np.uint8)
        flat[positions[:,None]+np.arange(192)]=main
        row,col=np.where(np.arange(32)[None,:]<fbytes[:,None]);flat[positions[row]+192+col]=flags[row,col]
        row,col=np.where(np.arange(128)[None,:]<rbytes[:,None]);flat[positions[row]+192+fbytes[row]+col]=values[row,col]
        # CPU round-trip validates both variable payloads before any GPU use.
        decoded=12+code
        erow,ecol=np.where(eligible);bits=(flags[erow,ranks[erow,ecol]//8]>>(ranks[erow,ecol]%8))&1
        assert np.array_equal(bits,rare[erow,ecol])
        decoded[rows,cols]=(values[rows,rranks[rows,cols]//2]>>(4*(rranks[rows,cols]%2)))&15
        restored=(fixed&7)|((fixed&8)<<4)|(decoded<<3)
        assert np.array_equal(restored,raw)
        offsets.append((positions+cursor).astype(np.uint32));records.append(flat);cursor+=flat.size
    return mx.array(np.concatenate(records)),mx.array(np.concatenate(offsets))


@lru_cache(maxsize=1)
def kernel():
    import mlx.core as mx
    return mx.fast.metal_kernel(name='vd_lossless_fp8_exponent_v1',input_names=['x','data','offsets','scales'],output_names=['y'],source='''
    uint lane=thread_index_in_simdgroup,row=thread_position_in_grid.y*ROWS;
    float total[ROWS];for(uint r=0;r<ROWS;++r)total[r]=0;
    for(uint col=lane*8;col<K;col+=256){
        float xs[8];for(uint i=0;i<8;++i)xs[i]=float(x[col+i]);
        for(uint r=0;r<ROWS;++r){
            uint record=offsets[(row+r)*(K/256)+col/256];
            uint at=record+lane*6;
            const device uint* source=(const device uint*)(data+(at&~3u));
            ulong word=(ulong(source[0])|(ulong(source[1])<<32))>>((at&3u)*8);
            uint code[8],eligible=0;
            for(uint i=0;i<8;++i){code[i]=uint((word>>(i*6))&63);eligible+=uint((code[i]>>4)==0);}
            uint prior=simd_prefix_exclusive_sum(eligible),count=simd_sum(eligible),flags[8],rare=0,current=prior;
            for(uint i=0;i<8;++i){flags[i]=0;if((code[i]>>4)==0){flags[i]=(uint(data[record+192+current/8])>>(current%8))&1;rare+=flags[i];++current;}}
            uint rare_at=simd_prefix_exclusive_sum(rare),rare_start=record+192+(count+7)/8;
            uint sb=uint(scales[(row+r)*(K/32)+col/32]);float scale=as_type<float>(sb==0?0x400000u:sb<<23);float subtotal=0;
            #pragma unroll
            for(uint i=0;i<8;++i){
                uint exponent=(code[i]>>4)+12;
                if(flags[i]){exponent=(uint(data[rare_start+rare_at/2])>>((rare_at%2)*4))&15;++rare_at;}
                uint byte=(code[i]&7)|((code[i]&8)<<4)|(exponent<<3);
                ushort mag=ushort(byte&127);ushort bits=(mag<<7)|(((mag+1)>>7)<<14)|((byte&128)<<8);
                subtotal+=xs[i]*float(as_type<half>(bits)*half(256.0f));
            }
            total[r]+=scale*subtotal;
        }
    }
    for(uint r=0;r<ROWS;++r){float v=simd_sum(total[r]);if(lane==0)y[row+r]=T(v);}
    ''',compile_options={'math_mode':'safe'})


def gemv(x,data,offsets,scales,n,rows=4,groups=4):
    import mlx.core as mx
    return kernel()(inputs=[x,data,offsets,scales],template=[('T',x.dtype),('N',n),('K',x.shape[-1]),('ROWS',rows)],grid=(32,n//rows,1),threadgroup=(32,groups,1),output_shapes=[x.shape[:-1]+(n,)],output_dtypes=[x.dtype])[0]


class Accelerator:
    def __init__(self,runtime,**unused):self.runtime=runtime;self.weights={};self.original=None
    def prepare(self):
        import mlx.core as mx
        import mlx.nn as nn
        candidates=[]
        for module in (self.runtime.owner().depth_decoder,self.runtime.owner().backbone_model):
            for _,layer in module.named_modules():
                if isinstance(layer,nn.QuantizedLinear) and (layer.group_size,layer.bits,layer.mode)==(32,8,'mxfp8'):candidates.append(layer.weight)
        for block in self.runtime.packed_depth or ():
            for name in ('qkv','gate_up'):
                packed=getattr(block,name).packed
                if packed:candidates.append(packed[0])
        for w in candidates:
            if id(w) in self.weights or w.shape[0]%4 or w.shape[1]%64:continue
            data,offsets=compress(w);mx.eval(data,offsets);self.weights[id(w)]=(w,data,offsets)
        return dict(matrices=len(self.weights),ordinary_bytes=sum(w.nbytes for w,_,_ in self.weights.values()),packed_bytes=sum(d.nbytes+o.nbytes for _,d,o in self.weights.values()))
    def __enter__(self):
        import mlx.core as mx
        self.original=mx.quantized_matmul
        def call(x,w,scales,biases=None,**kw):
            item=self.weights.get(id(w))
            if item and x.dtype==mx.bfloat16 and x.size==x.shape[-1] and biases is None and kw.get('transpose',True) and kw.get('group_size')==32 and kw.get('bits')==8 and kw.get('mode')=='mxfp8':return gemv(x,item[1],item[2],scales,w.shape[0])
            return self.original(x,w,scales,biases,**kw)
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
        w,s=mx.quantize((mx.random.normal((n,k),key=mx.random.key(44))*.02).astype(mx.bfloat16),group_size=32,bits=8,mode='mxfp8');data,offsets=compress(w);mx.eval(data,offsets)
        ordinary=mx.compile(lambda x:mx.quantized_matmul(x,w,s,transpose=True,group_size=32,bits=8,mode='mxfp8'));candidate=mx.compile(lambda x:gemv(x,data,offsets,s,n))
        for seed in range(6):
            x=mx.random.normal((1,1,k),key=mx.random.key(43+seed)).astype(mx.bfloat16);a,b=ordinary(x),candidate(x);mx.eval(a,b);same=bool(mx.array_equal(a,b).item());assert same
            row=dict(n=n,k=k,seed=seed,same=same,ratio=(data.nbytes+offsets.nbytes)/w.nbytes)
            if seed==0:
                times={'ordinary':[],'candidate':[]}
                for repeat in range(12):
                    order=[('ordinary',ordinary),('candidate',candidate)]
                    if repeat%2:order.reverse()
                    for name,fn in order:
                        began=time.perf_counter();mx.eval(fn(x));times[name].append((time.perf_counter()-began)*1000)
                row['median_ms']={name:float(np.median(t)) for name,t in times.items()}
            report['cases'].append(row);(args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(row),flush=True)


if __name__=='__main__':
    import argparse
    from pathlib import Path
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);main(parser.parse_args())
