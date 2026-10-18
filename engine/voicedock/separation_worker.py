"""Isolated, pausable local separation worker; no audio is uploaded."""
import argparse
import hashlib
import json
from pathlib import Path


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--input',required=True);parser.add_argument('--output',required=True)
    parser.add_argument('--models',required=True);parser.add_argument('--report',required=True)
    args=parser.parse_args()
    import torch
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from voicedock.separation import local_separator, MODEL
    # This process performs inference only; model downloads are separate operations.
    def offline(event, values):
        if event == 'socket.connect' and isinstance(values[1], tuple):
            raise RuntimeError('人声分离推理不允许联网')
    sys.addaudithook(offline)
    torch.set_num_threads(2)
    separator=local_separator(args.models,output_dir=args.output,output_format='WAV',chunk_duration=60,use_soundfile=True)
    separator.load_model(model_filename=MODEL)
    files=separator.separate(args.input)
    target=Path(args.report);temporary=target.with_suffix('.partial')
    temporary.write_text(json.dumps(files));temporary.replace(target)

if __name__=='__main__': main()
