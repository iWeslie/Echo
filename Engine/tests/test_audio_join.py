import numpy as np
import soundfile as sf
from voicedock.audio_join import join


def test_crossfade_preserves_samples_and_full_duration(tmp_path):
    signal=np.sin(np.arange(600)*0.13).astype('float32')
    ranges=[(0,250),(150,450),(350,600)]
    paths=[]
    for index,(start,end) in enumerate(ranges):
        path=tmp_path/f'{index}.wav';sf.write(path,signal[start:end],1000,subtype='FLOAT');paths.append(path)
    output=tmp_path/'joined.wav'
    join(paths,output,[0.1,0.1])
    result,rate=sf.read(output,dtype='float32')
    assert rate==1000 and len(result)==len(signal)
    assert np.max(np.abs(result-signal))<1e-6


def test_transition_is_blended_not_concatenated(tmp_path):
    a,b=tmp_path/'a.wav',tmp_path/'b.wav'
    sf.write(a,np.ones(200,dtype='float32'),1000,subtype='FLOAT')
    sf.write(b,np.zeros(200,dtype='float32'),1000,subtype='FLOAT')
    output=tmp_path/'out.wav';join([a,b],output,[0.1])
    values,_=sf.read(output)
    assert len(values)==300 and values[100]>0.99 and 0.49<values[150]<0.51 and values[200]==0
