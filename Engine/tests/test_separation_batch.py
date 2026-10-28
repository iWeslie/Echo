import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import soundfile as sf
import pytest
from voicedock import separation_worker as worker


def batch(tmp_path,monkeypatch):
    source=tmp_path/'master.wav';sf.write(source,np.arange(64000,dtype='float32')/64000,1000,subtype='FLOAT')
    calls=[]
    def extract(args,check):
        start=float(args[args.index('-ss')+1]);length=float(args[args.index('-t')+1])
        with sf.SoundFile(args[args.index('-i')+1]) as f:
            f.seek(round(start*1000));audio=f.read(round(length*1000),dtype='float32')
        sf.write(args[-1],audio,1000,subtype='FLOAT')
    monkeypatch.setattr(worker.subprocess,'run',extract)
    class Separator:
        def __init__(self):self.model_instance=SimpleNamespace(output_dir=None)
        def separate(self,source):
            assert self.model_instance.output_dir==self.output_dir
            calls.append(source);audio,rate=sf.read(source,dtype='float32')
            for name,scale in [('raw_Vocals.wav',1),('raw_Instrumental.wav',.25)]:
                sf.write(Path(self.output_dir)/name,audio*scale,rate,subtype='FLOAT')
            return ['raw_Vocals.wav','raw_Instrumental.wav']
    request=dict(total=64,source=str(source),ffmpeg='fixture-ffmpeg',progress=str(tmp_path/'progress.json'),
        parts=[dict(offset=offset,folder=str(tmp_path/str(index))) for index,offset in enumerate((0,60))])
    return Separator(),request,calls


def test_model_reuse_keeps_one_minute_context_overlap_and_atomic_stems(tmp_path,monkeypatch):
    separator,request,calls=batch(tmp_path,monkeypatch)
    worker.separate_batch(separator,request)
    assert len(calls)==2
    for index,(start,stop) in enumerate(((0,60.5),(59.5,64))):
        folder=tmp_path/str(index)
        audio,rate=sf.read(folder/'vocals.wav',dtype='float32')
        np.testing.assert_array_equal(audio,np.arange(round(start*1000),round(stop*1000),dtype='float32')/64000)
        assert json.loads((folder/'complete.json').read_text())==dict(vocals='vocals.wav',accomp='accomp.wav')
        assert not (folder/'source.wav').exists() and not (folder/'raw_Vocals.wav').exists()
    worker.separate_batch(separator,request)
    assert len(calls)==2


def test_resume_after_completed_first_pair_never_reprocesses_it(tmp_path,monkeypatch):
    separator,request,calls=batch(tmp_path,monkeypatch)
    original=worker.atomic
    def checkpoint(path,value):
        original(path,value)
        if Path(path)==tmp_path/'0/complete.json':raise InterruptedError('controlled pause')
    monkeypatch.setattr(worker,'atomic',checkpoint)
    with pytest.raises(InterruptedError):worker.separate_batch(separator,request)
    assert len(calls)==1
    first=(tmp_path/'0/vocals.wav').read_bytes()
    monkeypatch.setattr(worker,'atomic',original)
    worker.separate_batch(separator,request)
    assert len(calls)==2 and (tmp_path/'0/vocals.wav').read_bytes()==first


def test_target_ranges_keep_exact_boundaries_with_context_not_sixty_second_blocks(tmp_path,monkeypatch):
    separator,request,calls=batch(tmp_path,monkeypatch)
    request['parts']=[dict(offset=5.25,end=6.75,folder=str(tmp_path/'short'))]
    worker.separate_batch(separator,request)
    audio,rate=sf.read(tmp_path/'short/vocals.wav',dtype='float32')
    np.testing.assert_array_equal(audio,np.arange(5250,6750,dtype='float32')/64000)
    assert len(audio)==1500
