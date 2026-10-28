"""Isolated, pausable local separation worker; no audio is uploaded."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time


def atomic(path,value):
    target=Path(path);temporary=target.with_suffix('.partial')
    temporary.write_text(json.dumps(value));temporary.replace(target)


def separate_batch(separator,request):
    """One model load, bounded one-minute inputs, identical overlap and trimming.

    The parent pauses this entire process group for foreground dictation. A
    completed stem pair is the only resumable checkpoint; partial pairs are
    never published. No inference cache or model survives this job's process.
    """
    import soundfile as sf
    total=request['total']
    timings=[]
    for index,item in enumerate(request['parts']):
        part=Path(item['folder']);part.mkdir(parents=True,exist_ok=True)
        metadata=part/'complete.json'
        if metadata.exists():
            record=json.loads(metadata.read_text())
            if all((part/name).is_file() for name in record.values()): continue
        offset=item['offset'];before=max(0,offset-1)
        atomic(request['progress'],dict(completed=index,total=len(request['parts']),phase='processing',timings=timings))
        length=min(total,item.get('end',offset+60)+1)-before
        source=part/'source.wav'
        began=time.perf_counter()
        subprocess.run([request['ffmpeg'],'-y','-v','error','-ss',str(before),'-i',request['source'],
                        '-map',f"0:a:{request.get('audio_stream',0)}",'-vn','-t',str(length),str(source)],check=True)
        separator.output_dir=str(part)
        separator.model_instance.output_dir=str(part)
        files=separator.separate(str(source))
        vocal=next((f for f in files if 'vocal' in f.lower()),None)
        accompaniment=next((f for f in files if 'instrumental' in f.lower() or 'accomp' in f.lower()),None)
        if not vocal or not accompaniment: raise RuntimeError('分离模型未输出完整的人声与伴奏轨')
        record={}
        for key,name in [('vocals',vocal),('accomp',accompaniment)]:
            original=part/name;rate=sf.info(original).samplerate
            keep_start=offset if 'end' in item else max(0,offset-0.5)
            keep_end=item['end'] if 'end' in item else min(total,offset+60.5)
            data,rate=sf.read(original,start=round((keep_start-before)*rate),frames=round((keep_end-keep_start)*rate),dtype='float32',always_2d=True)
            temporary=part/(key+'.partial.wav')
            sf.write(temporary,data,rate,subtype='FLOAT')
            temporary.replace(part/(key+'.wav'))
            record[key]=key+'.wav'
        atomic(metadata,record)
        timings.append(dict(index=index,elapsed_s=time.perf_counter()-began))
        atomic(request['progress'],dict(completed=index+1,total=len(request['parts']),phase='completed',timings=timings))
        source.unlink(missing_ok=True)
        for name in files:
            original=part/name
            if original.name not in record.values(): original.unlink(missing_ok=True)
    return timings


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--input');parser.add_argument('--output')
    parser.add_argument('--manifest')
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
    request=json.loads(Path(args.manifest).read_text()) if args.manifest else None
    if request:
        # audio-separator also invokes ffmpeg by name internally. Use the same
        # bundled binary as the parent, even when launched without a login PATH.
        os.environ['PATH']=str(Path(request['ffmpeg']).parent)+os.pathsep+os.environ.get('PATH','')
    output=args.output or str(Path(args.report).parent)
    began=time.perf_counter()
    separator=local_separator(args.models,output_dir=output,output_format='WAV',chunk_duration=60,use_soundfile=True)
    separator.load_model(model_filename=MODEL)
    loaded=time.perf_counter()-began
    if request:
        result=dict(model_load_s=loaded,parts=separate_batch(separator,request))
    else:
        if not args.input: parser.error('--input or --manifest is required')
        result=separator.separate(args.input)
    atomic(args.report,result)

if __name__=='__main__': main()
