"""QA-only native matrix dispatch with exact zero padding, original weights."""
from contextlib import contextmanager


@contextmanager
def padded(rows=16,minimum=1):
    import mlx.core as mx
    original=mx.quantized_matmul
    def call(x,weights,scales,biases=None,**kw):
        m=x.size//x.shape[-1]
        if weights.ndim==2 and minimum<=m<rows and kw.get('transpose',True) and kw.get('mode')=='mxfp8' and kw.get('bits')==8 and kw.get('group_size')==32:
            shaped=x.reshape(m,x.shape[-1]);extended=mx.pad(shaped,[(0,rows-m),(0,0)])
            result=original(extended,weights,scales,biases,**kw)
            return result[:m].reshape(*x.shape[:-1],weights.shape[0])
        return original(x,weights,scales,biases,**kw)
    mx.quantized_matmul=call
    try:yield
    finally:mx.quantized_matmul=original


def main(args):
    import json,time
    import mlx.core as mx
    import numpy as np
    args.output.mkdir(parents=True,exist_ok=False);report=dict(audio_played=False,production_enabled=False,cases=[])
    for n,k in ((1536,1024),(16384,1024),(1024,8192)):
        w,s=mx.quantize((.02*mx.random.normal((n,k),key=mx.random.key(41))).astype(mx.bfloat16),group_size=32,bits=8,mode='mxfp8')
        for m in (1,2,4,8):
            x=mx.random.normal((1,m,k),key=mx.random.key(42)).astype(mx.bfloat16)
            def build():
                def compute(v):return mx.quantized_matmul(v,w,s,transpose=True,group_size=32,bits=8,mode='mxfp8')
                return mx.compile(compute)
            graphs={'ordinary':build()};expected=graphs['ordinary'](x);mx.eval(expected)
            for rows in (16,32):
                with padded(rows):
                    fn=build();mx.eval(fn(x));graphs[str(rows)]=fn
            times={name:[] for name in graphs};errors={}
            for name,fn in graphs.items():
                y=fn(x);mx.eval(y);errors[name]=dict(relative_l2=float(mx.sqrt(mx.sum((y.astype(mx.float32)-expected.astype(mx.float32))**2)/mx.sum(expected.astype(mx.float32)**2)).item()),different_fraction=float(mx.mean(y!=expected).item()))
            for repeat in range(20):
                order=list(graphs);order=order[repeat%3:]+order[:repeat%3]
                for name in order:
                    began=time.perf_counter();mx.eval(graphs[name](x));times[name].append((time.perf_counter()-began)*1000)
            row=dict(n=n,k=k,m=m,median_ms={name:float(np.median(values)) for name,values in times.items()},errors=errors)
            report['cases'].append(row);(args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(row),flush=True)


if __name__=='__main__':
    import argparse
    from pathlib import Path
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);main(parser.parse_args())
