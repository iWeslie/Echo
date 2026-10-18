"""Bounded-memory crossfade for context-overlapped separation blocks."""
import numpy as np
import soundfile as sf


def join(paths, target, overlaps, check=lambda: None):
    if not paths: raise ValueError('没有可拼接的音频分块')
    first=sf.info(paths[0]);tail=None
    with sf.SoundFile(target,'w',samplerate=first.samplerate,channels=first.channels,subtype='FLOAT') as output:
        for index,path in enumerate(paths):
            check()
            with sf.SoundFile(path) as source:
                if source.samplerate!=first.samplerate or source.channels!=first.channels: raise ValueError('分块音频格式不一致')
                if tail is not None:
                    head=source.read(len(tail),dtype='float32',always_2d=True)
                    if len(head)!=len(tail): raise ValueError('音频分块重叠区间不完整')
                    weight=np.linspace(0,1,len(tail),endpoint=False,dtype='float32')[:,None]
                    output.write(tail*(1-weight)+head*weight)
                reserve=round(overlaps[index]*first.samplerate) if index<len(paths)-1 else 0
                remaining=len(source)-source.tell()-reserve
                if remaining<0: raise ValueError('重叠区间长于音频分块')
                while remaining:
                    check();frames=min(65536,remaining)
                    output.write(source.read(frames,dtype='float32',always_2d=True));remaining-=frames
                tail=source.read(reserve,dtype='float32',always_2d=True) if reserve else None
