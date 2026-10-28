"""Read-only codec-probability reuse study. No model or audio device is used."""
import argparse,json,os,sys
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ['USE_TORCH']='0'


def main(args):
    import mlx.core as mx
    import numpy as np
    from breeze_cdf_calibration import probabilities
    args.output.mkdir(parents=True,exist_ok=False)
    rows=[];heads=[];same=[];cache=[]
    data=json.loads((args.source/'manifest.json').read_text())
    for row in data['samples']:
        item=mx.load(str(args.source/row['file']));_,p=probabilities(item['logits']);mx.eval(p)
        values=np.asarray(p);codes=np.asarray(item['codes']);lag=np.minimum(values[1:],values[:-1]).sum(-1);same_code=codes[1:,0]==codes[:-1,0]
        rows.append(dict(file=row['file'],phase=row['phase'],frames=len(values),lag_one_overlap=float(lag.mean()),same_first=int(same_code.sum())))
        heads.append(lag);same.extend(lag[same_code].tolist());history={};matched=[]
        for index,value in enumerate(values):
            token=int(codes[index,0])
            if token in history:matched.append(np.minimum(value,history[token]).sum(-1))
            history[token]=value
        if matched:cache.extend(matched)
    all_heads=np.concatenate(heads,axis=0)
    report=dict(audio_played=False,production_enabled=False,utterances=rows,mean=float(all_heads.mean()),head_means=all_heads.mean(0).tolist(),same_first_mean=float(np.mean(same)) if same else None,cached_first_mean=float(np.mean(cache)) if cache else None,cached_first_count=len(cache))
    (args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='utterances'}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--source',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);main(parser.parse_args())
