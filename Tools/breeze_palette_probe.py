"""Silent lossless native-8 weight-palette GEMV feasibility experiment."""
import json
from pathlib import Path
import time
import mlx.core as mx
import numpy as np

kernel=mx.fast.metal_kernel(name='vd_exact_palette8_probe',input_names=['x','indices','lut'],output_names=['y'],source='''
uint lane=thread_index_in_simdgroup;
uint row=thread_position_in_grid.y*ROWS;
float sums[ROWS];
for(uint r=0;r<ROWS;++r)sums[r]=0.0f;
for(uint col=lane*8;col<K;col+=256){
    float xs[8];
    for(uint i=0;i<8;++i)xs[i]=float(x[col+i]);
    for(uint r=0;r<ROWS;++r){
        uint2 packed=*(const device uint2 *)(indices+((row+r)*K+col)/4);
        float value=0.0f;
        #pragma unroll
        for(uint i=0;i<8;++i){
            uint code=(packed[i/4]>>((i%4)*8))&255;
            value+=xs[i]*lut[((row+r)/GROUP)*256+code];
        }
        sums[r]+=value;
    }
}
for(uint r=0;r<ROWS;++r){
    float value=simd_sum(sums[r]);
    if(lane==0)y[row+r]=T(value);
}
''')
rows=[]
for n,k in ((1536,1024),(16384,1024),(1024,8192)):
    mx.random.seed(2000+n)
    x=mx.random.normal((1,1,k)).astype(mx.bfloat16)
    packed,scales=mx.quantize(mx.random.normal((n,k))*.02,group_size=32,bits=8,mode='mxfp8')
    raw=np.asarray(mx.dequantize(packed,scales,group_size=32,bits=8,mode='mxfp8',dtype=mx.bfloat16).view(mx.uint16))
    start=time.perf_counter()
    for group in (16,8,4,2,1):
        tables=[];ids=[];max_unique=0
        for index in range(0,n,group):
            values,inverse=np.unique(raw[index:index+group],return_inverse=True)
            max_unique=max(max_unique,len(values))
            if len(values)>256:break
            table=np.zeros(256,np.float32)
            table[:len(values)]=(values.astype(np.uint32)<<16).view(np.float32)
            tables.append(table);ids.append(inverse.astype(np.uint8).reshape(group,k))
        if max_unique<=256:break
    else:raise ValueError('not losslessly palette representable')
    indices=mx.array(np.concatenate(ids).copy().view(np.uint32))
    lut=mx.array(np.stack(tables))
    mx.eval(indices,lut,x)
    def original(value):return mx.quantized_matmul(value,packed,scales,group_size=32,bits=8,mode='mxfp8')
    def palette(value,r,g):
        return kernel(inputs=[value,indices,lut],template=[('T',value.dtype),('K',k),('GROUP',group),('ROWS',r)],
            grid=(32,n//r,1),threadgroup=(32,g,1),output_shapes=[(1,1,n)],output_dtypes=[value.dtype])[0]
    expected=original(x)
    row=dict(n=n,k=k,group=group,max_unique=max_unique,packing_s=time.perf_counter()-start)
    variants=[('original',original)]+[(f'r{r}g{g}',lambda value,r=r,g=g:palette(value,r,g)) for r,g in ((1,1),(1,4),(4,2),(4,4),(8,2))]
    for name,fn in variants:
        actual=fn(x)
        diff=np.asarray((actual.astype(mx.float32)-expected.astype(mx.float32)))
        row[name+'_different']=int(np.count_nonzero(diff))
        row[name+'_max_abs']=float(np.max(np.abs(diff)))
        def chain(value):
            for _ in range(16):
                y=fn(value)
                value=value+y[0,0,0]*1e-20
            return y
        compiled=mx.compile(chain)
        mx.eval(compiled(x))
        values=[]
        for _ in range(4):
            start=time.perf_counter();mx.eval(compiled(x));values.append((time.perf_counter()-start)*1000/16)
        row[name+'_ms']=float(np.median(values))
    rows.append(row)
    print(json.dumps(row),flush=True)
root=Path('Artifacts/qa/breeze-performance-2026-10-26')
(root/'palette-matrix.json').write_text(json.dumps(rows,indent=2)+'\n')
