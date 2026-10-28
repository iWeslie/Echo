"""Silent matrix-only tuning; no installed model or app setting is changed."""
import argparse,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')
import mlx.core as mx
import numpy as np
from breeze_scalar_verifier import kernel,streamed_kernel

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args()
args.output.mkdir(parents=True,exist_ok=False)
mx.random.seed(43)
report={'audio_played':False,'production_enabled':False,'cases':[]}
for n,k in ((1536,1024),(16384,1024),(1024,8192)):
    value=mx.random.normal((1,16,k)).astype(mx.bfloat16)
    weights,scales=mx.quantize((mx.random.normal((n,k))*.02).astype(mx.bfloat16),group_size=32,bits=8,mode='mxfp8')
    def serial(x):
        return mx.concatenate([mx.quantized_matmul(x[:,i:i+1,:],weights,scales,transpose=True,group_size=32,bits=8,mode='mxfp8') for i in range(16)],axis=1)
    expected=serial(value);mx.eval(expected)
    row={'n':n,'k':k,'variants':[]}
    variants=[('serial',serial)]
    for streamed in (False,True):
        for width in (2,4,8,16):
            for rows in (1,2,4):
                def fn(x,width=width,rows=rows,streamed=streamed):
                    fn=streamed_kernel(width) if streamed else kernel()
                    return mx.concatenate([fn(inputs=[x[:,i:i+width,:],weights,scales],template=[('T',x.dtype),('N',n),('K',k),('ROWS',rows),('VECTORS',width)],grid=(32,n//rows,1),threadgroup=(32,4,1),output_shapes=[(1,width,n)],output_dtypes=[x.dtype])[0] for i in range(0,16,width)],axis=1)
                variants.append((f'{"stream" if streamed else "cached"}_w{width}_r{rows}',fn))
    for name,fn in variants:
        graph=mx.compile(fn)
        actual=graph(value);mx.eval(actual)
        samples=[]
        for _ in range(7):
            began=time.perf_counter();mx.eval(graph(value));samples.append((time.perf_counter()-began)*1000)
        case={'name':name,'same':bool(mx.array_equal(expected,actual).item()),'median_ms':float(np.median(samples))}
        row['variants'].append(case)
    report['cases'].append(row)
    print(json.dumps({'n':n,'k':k,'fastest':sorted(row['variants'],key=lambda x:x['median_ms'])[:6],'serial':row['variants'][0]}),flush=True)
    (args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n')
