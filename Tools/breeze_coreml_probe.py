"""Silent isolated Core ML MLP feasibility check; no user voice is loaded."""
import os
from pathlib import Path
import sys
import time
import json
import argparse
sys.path.insert(0,str(Path('Artifacts/qa/breeze-performance-2026-10-26/coreml-deps').resolve()))
os.environ['USE_TORCH']='0'
sys.modules['torch']=None  # MIL graph only; no PyTorch frontend is required.
import numpy as np
import coremltools as ct
from coremltools.converters.mil import Builder as mb
from coremltools.converters.mil.mil import types

parser=argparse.ArgumentParser()
parser.add_argument('--conv',action='store_true')
parser.add_argument('--palette',action='store_true')
args=parser.parse_args()
root=Path('Artifacts/qa/breeze-performance-2026-10-26/coreml-probe'+('-conv' if args.conv else '')+('-palette' if args.palette else ''))
root.mkdir(parents=True,exist_ok=False)
rng=np.random.default_rng(4002)
gate=rng.normal(0,.02,(16384,1024)).astype(np.float16)
down=rng.normal(0,.02,(1024,8192)).astype(np.float16)
if args.palette:
    import mlx.core as mx
    converted=[]
    for weight in (gate,down):
        packed,scales=mx.quantize(mx.array(weight),group_size=32,bits=8,mode='mxfp8')
        restored=np.asarray(mx.dequantize(packed,scales,group_size=32,bits=8,mode='mxfp8',dtype=mx.float32))
        exact=restored.astype(np.float16)
        assert np.array_equal(restored,exact.astype(np.float32))
        converted.append(exact)
    gate,down=converted
@mb.program(input_specs=[mb.TensorSpec(shape=(1,1024,1,1) if args.conv else (1,1024),dtype=types.fp16)],opset_version=ct.target.iOS18)
def program(inputs):
    projected=mb.conv(x=inputs,weight=gate[:,:,None,None],strides=[1,1],pad_type='valid') if args.conv else mb.linear(x=inputs,weight=gate)
    gate_value,up_value=mb.split(x=projected,num_splits=2,axis=1 if args.conv else -1)
    activation=mb.mul(x=mb.mul(x=gate_value,y=mb.sigmoid(x=gate_value)),y=up_value)
    return mb.conv(x=activation,weight=down[:,:,None,None],strides=[1,1],pad_type='valid') if args.conv else mb.linear(x=activation,weight=down)
model=ct.convert(program,convert_to='mlprogram',minimum_deployment_target=ct.target.iOS18,
                 compute_precision=ct.precision.FLOAT16,skip_model_load=True)
if args.palette:
    config=ct.optimize.coreml.OptimizationConfig(global_config=ct.optimize.coreml.OpPalettizerConfig(
        mode='UNIQUE',granularity='per_grouped_channel',group_size=16))
    model=ct.optimize.coreml.palettize_weights(model,config)
model.save(str(root/'MLP.mlpackage'))
rows=[]
x=rng.normal(0,.2,(1,1024,1,1) if args.conv else (1,1024)).astype(np.float16)
for unit in (ct.ComputeUnit.CPU_ONLY,ct.ComputeUnit.CPU_AND_GPU,ct.ComputeUnit.CPU_AND_NE):
    start=time.perf_counter()
    runtime=ct.models.MLModel(str(root/'MLP.mlpackage'),compute_units=unit)
    load=time.perf_counter()-start
    for _ in range(4):output=runtime.predict({'inputs':x})
    timings=[]
    for _ in range(15):
        start=time.perf_counter()
        output=runtime.predict({'inputs':x})
        timings.append((time.perf_counter()-start)*1000)
    row=dict(unit=str(unit),load_s=load,median_ms=float(np.median(timings)),samples_ms=timings)
    rows.append(row)
    print(json.dumps(row),flush=True)
    (root/'performance.json').write_text(json.dumps(rows,indent=2)+'\n')
    del runtime
