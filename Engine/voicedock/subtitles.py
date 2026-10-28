"""Local text subtitles are comparison evidence, never substituted for recognition."""
import html
import re
from pathlib import Path
from .evaluation import edit_distance

TEXT_CODECS = {'subrip', 'srt', 'ass', 'ssa', 'webvtt', 'mov_text', 'text'}
TIMING = re.compile(r'(\d{1,3}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,3}):(\d{2}):(\d{2})[,.](\d{3})')

def parse_srt(text):
    cues=[]
    for block in re.split(r'\n\s*\n',text.replace('\r\n','\n').lstrip('\ufeff')):
        match=TIMING.search(block)
        if not match: continue
        values=[int(x) for x in match.groups()]
        def seconds(offset): return values[offset]*3600+values[offset+1]*60+values[offset+2]+values[offset+3]/1000
        start,end=seconds(0),seconds(4)
        content=html.unescape(re.sub(r'<[^>]*>|\{\\[^}]*\}', '',block[match.end():])).strip()
        content=' '.join(content.split())
        if content and end>start: cues.append(dict(start=start,end=end,text=content))
    return sorted(cues,key=lambda cue:cue['start'])

def extract(source, info, folder, ffmpeg, run):
    tracks=[stream for stream in info.get('streams',[]) if stream.get('codec_type')=='subtitle']
    selected=info.get('subtitle_stream')
    if selected is None:
        selected=next((i for i,stream in enumerate(tracks) if stream.get('codec_name') in TEXT_CODECS),-1)
    selected=int(selected)
    target=Path(folder)/'subtitles.srt'
    if selected>=0:
        if selected>=len(tracks) or tracks[selected].get('codec_name') not in TEXT_CODECS:
            raise ValueError('所选字幕不是可提取的文字字幕')
        run([ffmpeg,'-y','-v','error','-i',str(source),'-map',f'0:s:{selected}','-c:s','srt',str(target)])
    elif selected==-1 and info.get('subtitle_stream') is None:
        sidecar=Path(source).with_suffix('.srt')
        if sidecar.exists():
            target.write_text(sidecar.read_text(encoding='utf-8-sig'),encoding='utf-8')
        else: target.unlink(missing_ok=True)
    else: target.unlink(missing_ok=True)
    cues=parse_srt(target.read_text(encoding='utf-8-sig')) if target.exists() else []
    return cues

def compare(cues,start,end,recognized):
    texts=[]
    for cue in cues:
        if cue['start']<end and cue['end']>start and (not texts or texts[-1]!=cue['text']): texts.append(cue['text'])
    reference=' '.join(texts)
    if not reference: return dict(subtitle_text='',subtitle_difference=None)
    normalize=lambda text: re.sub(r'\W','',text.lower())
    a,b=normalize(reference),normalize(recognized)
    return dict(subtitle_text=reference,subtitle_difference=min(1,edit_distance(a,b)/max(1,len(a))))


def reference_cues(folder, frame_only=False):
    import json
    ocr=Path(folder)/'ocr-subtitles.json'
    if ocr.exists():
        cues=json.loads(ocr.read_text()).get('cues',[])
        if cues: return cues
    if frame_only: return []
    text=Path(folder)/'subtitles.json'
    return json.loads(text.read_text()) if text.exists() else []
