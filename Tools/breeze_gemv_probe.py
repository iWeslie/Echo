"""Silent isolated MXFP8 GEMV kernel experiment. No model/settings mutation."""
import json
from pathlib import Path
import time
import mlx.core as mx
import numpy as np

source='''
uint lane = thread_index_in_simdgroup;
uint row = thread_position_in_grid.y*ROWS;
float total[ROWS];
for (uint r=0;r<ROWS;++r) total[r]=0.0f;
for (uint col=lane*8; col<K; col+=256) {
    float xs[8];
    for (uint i=0;i<8;++i)xs[i]=float(inputs[col+i]);
    for (uint r=0;r<ROWS;++r) {
        float scale = as_type<float>(uint(scales[(row+r)*(K/32)+col/32])<<23);
        uint2 packed=*(const device uint2 *)(weights+((row+r)*K+col)/4);
        float subtotal = 0.0f;
        #pragma unroll
        for (uint i=0; i<8; ++i) {
            uint w=(packed[i/4]>>((i%4)*8))&255;
            uint magnitude=w&127;
            float weight;
            if (METHOD==0)weight=fp8_values[w];
            else if (METHOD==1){
                uint normal=(magnitude+960)<<20;
                float positive=magnitude<8?float(magnitude)*0.001953125f:as_type<float>(normal);
                weight=as_type<float>(as_type<uint>(positive)|((w&128)<<24));
            } else {
                ushort v=ushort(magnitude);
                ushort bits=(v<<7)|(((v+1)>>7)<<14)|((w&128)<<8);
                weight=float(as_type<half>(bits)*half(256.0f));
            }
            subtotal += xs[i]*weight;
        }
        total[r] += scale*subtotal;
    }
}
for (uint r=0;r<ROWS;++r) {
    float value=simd_sum(total[r]);
    if (lane==0)outputs[row+r]=T(value);
}
'''
values=[]
for x in range(256):
    e,m=(x>>3)&15,x&7
    value=(m*2**-9 if e==0 else (1+m/8)*2**(e-7))
    values.append(value*(-1 if x&128 else 1))
table=mx.array(values,mx.float32)
header='constant float fp8_values[256]={'+','.join(str(float(x))+'f' for x in values)+'};'
kernel=mx.fast.metal_kernel(name='vd_mxfp8_lookup_probe',input_names=['inputs','weights','scales'],output_names=['outputs'],source=source,header=header)
rows=[]
for n,k in ((1024,1024),(1536,1024),(16384,1024),(1024,8192),(4096,2048),(12288,2048),(2048,6144),(2048,2048)):
    x=mx.random.normal((1,1,k)).astype(mx.bfloat16)
    weight=mx.random.normal((n,k)).astype(mx.bfloat16)*.02
    quantized,scales=mx.quantize(weight,group_size=32,bits=8,mode='mxfp8')
    del weight
    mx.eval(x,quantized,scales)
    def standard(value):
        return mx.quantized_matmul(value,quantized,scales,group_size=32,bits=8,mode='mxfp8')
    def candidate(value,rows,groups,method):
        return kernel(inputs=[value,quantized,scales],template=[('T',value.dtype),('K',k),('ROWS',rows),('METHOD',method)],
            grid=(32,n//rows,1),threadgroup=(32,groups,1),output_shapes=[(1,1,n)],output_dtypes=[value.dtype])[0]
    a=standard(x)
    row=dict(n=n,k=k)
    variants=[('standard',standard)]+[(f'm{m}_r{r}_g{g}',lambda value,r=r,g=g,m=m:candidate(value,r,g,m))
                                      for m in (2,) for r in (1,2,4,8) for g in (1,2,4,8)]
    for name,fn in variants:
        b=fn(x)
        mx.eval(a,b)
        diff=abs(np.asarray(a.astype(mx.float32))-np.asarray(b.astype(mx.float32)))
        row[name+'_diff']=dict(max_abs=float(diff.max()),mismatch=int(np.count_nonzero(diff)))
        def chain(value):
            for _ in range(16):
                out=fn(value)
                value=value+out[0,0,0]*1e-20
            return out
        compiled=mx.compile(chain)
        mx.eval(compiled(x))
        samples=[]
        for _ in range(4):
            start=time.perf_counter()
            mx.eval(compiled(x))
            samples.append((time.perf_counter()-start)*1000/16)
        row[name+'_ms']=float(np.median(samples))
    rows.append(row)
    print(json.dumps(dict(n=n,k=k,standard=row['standard_ms'],best=sorted((v,key) for key,v in row.items() if key.endswith('_ms'))[:4])),flush=True)
out=Path('Artifacts/qa/breeze-performance-2026-10-26/gemv-chained.json')
out.parent.mkdir(parents=True,exist_ok=True)
out.write_text(json.dumps(rows,indent=2)+'\n')
