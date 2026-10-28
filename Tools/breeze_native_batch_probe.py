"""QA-only native batched matrix comparison using unchanged MXFP8 weights."""
import argparse,json,time,os
from pathlib import Path
os.environ['USE_TORCH']='0'


def main(output):
    import mlx.core as mx
    import numpy as np
    output.mkdir(parents=True,exist_ok=False);report=dict(audio_played=False,production_enabled=False,cases=[])
    for n,k in ((1536,1024),(16384,1024),(1024,8192)):
        weight,scale=mx.quantize((.02*mx.random.normal((n,k),key=mx.random.key(41))).astype(mx.bfloat16),group_size=32,bits=8,mode='mxfp8')
        for width in (2,4,8,16):
            x=mx.random.normal((1,width,k),key=mx.random.key(42)).astype(mx.bfloat16)
            def one(v):return mx.quantized_matmul(v,weight,scale,transpose=True,group_size=32,bits=8,mode='mxfp8')
            native=mx.compile(one);serial=mx.compile(lambda v:mx.concatenate([one(v[:,i:i+1]) for i in range(width)],axis=1))
            a,b=serial(x),native(x);mx.eval(a,b);diff=abs(a.astype(mx.float32)-b.astype(mx.float32))
            times={}
            for name,fn in [('serial',serial),('native',native)]:
                samples=[]
                for _ in range(8):
                    began=time.perf_counter();mx.eval(fn(x));samples.append((time.perf_counter()-began)*1000)
                times[name]=float(np.median(samples))
            row=dict(n=n,k=k,width=width,same=bool(mx.array_equal(a,b).item()),max_error=float(mx.max(diff).item()),different_fraction=float(mx.mean(a!=b).item()),median_ms=times)
            report['cases'].append(row);(output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(row),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args();main(args.output)
