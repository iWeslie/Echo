"""Read-only checkpoint byte budget and silent GPU streaming-read measurement."""
import json
from pathlib import Path
import struct
import time
import numpy as np
import mlx.core as mx

snapshot=Path(str((Path(__file__).resolve().parents[1]/'Build/TestData'))+'/models/huggingface/hub/models--mlx-community--Breeze-TTS-2-mlx-8bit/snapshots/c6e4a2ff6ab9afba68b7853de802273ffe23fb49')
header={}
for path in snapshot.glob('*.safetensors'):
    with path.open('rb') as stream:
        size=struct.unpack('<Q',stream.read(8))[0]
        header.update(json.loads(stream.read(size)))
def weight_bytes(prefix):
    return sum(item['data_offsets'][1]-item['data_offsets'][0] for name,item in header.items()
        if name.startswith(prefix) and any('.'+field+'.' in name for field in
        ('q_proj','k_proj','v_proj','o_proj','gate_proj','up_proj','down_proj')))
main=weight_bytes('backbone_model.layers.')
depth=weight_bytes('depth_decoder.model.layers.')
other=sum(item['data_offsets'][1]-item['data_offsets'][0] for name,item in header.items()
    if name.startswith('lm_head.') or name.startswith('depth_decoder.codebooks_head.'))
projector=sum(item['data_offsets'][1]-item['data_offsets'][0] for name,item in header.items()
    if name.startswith('depth_decoder.model.inputs_embeds_projector.'))
minimum=main+16*(depth+projector)+other
report=dict(main_bytes=main,depth_layer_bytes=depth,depth_passes=16,head_bytes=other,
    depth_input_projector_bytes=projector,linear_bytes_per_80ms_frame=minimum,
    required_linear_read_gbps=minimum/.08/1e9,
    excluded='codec, embeddings, KV and activation traffic; cache reuse is not measured here')
source='''
uint index=thread_position_in_grid.x;
uint4 value=*(const device uint4 *)(data+index*4);
uint sum=value.x^value.y^value.z^value.w;
sum=simd_xor(sum);
if(thread_index_in_simdgroup==0)out[index/32]=sum;
'''
kernel=mx.fast.metal_kernel(name='vd_streaming_read_probe',input_names=['data'],output_names=['out'],source=source)
data=mx.random.randint(0,2147483647,shape=(256*1024*1024,),dtype=mx.uint32)
mx.eval(data)
def read():
    return kernel(inputs=[data],grid=(data.size//4,1,1),threadgroup=(256,1,1),
        output_shapes=[(data.size//128,)],output_dtypes=[mx.uint32])[0]
mx.eval(read())
measurements=[]
for _ in range(12):
    start=time.perf_counter();mx.eval(read());elapsed=time.perf_counter()-start
    measurements.append(dict(ms=elapsed*1000,gbps=data.nbytes/elapsed/1e9))
report['stream_read_1GiB']=measurements
report['best_observed_read_gbps']=max(item['gbps'] for item in measurements)
report['median_observed_read_gbps']=float(np.median([item['gbps'] for item in measurements]))
report['scope']='A streaming-read feasibility measurement under the current desktop load, not a universal device maximum.'
path=Path('Artifacts/qa/breeze-performance-2026-10-26/bandwidth.json')
path.write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2),flush=True)
