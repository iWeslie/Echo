"""Series preparation and genuine on-device Vision OCR, with bounded disk/memory batches."""
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import time
from . import store, studio

DEFAULT_ROI = [0.08, 0.72, 0.84, 0.23]  # top-left normalized, relative to the actual video frame


def region(value):
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError('字幕区域需要四个归一化坐标')
    try: x, y, w, h = map(float, value)
    except (TypeError, ValueError): raise ValueError('无效字幕区域')
    if not all(math.isfinite(v) for v in (x,y,w,h)) or min(x,y)<0 or min(w,h)<0.01 or x+w>1.000001 or y+h>1.000001:
        raise ValueError('字幕区域必须位于视频画面内')
    return [x,y,w,h]


def media(pid, mid):
    with store.project_db(pid) as db:
        row = db.execute('SELECT * FROM media WHERE id=?', (mid,)).fetchone()
    if not row: raise ValueError('素材不存在')
    return dict(row), store.ROOT/'projects'/pid/'media'/mid


def atomic(path, value):
    # ROI edits can arrive while a background job commits a checkpoint.
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,prefix=path.name+'.',suffix='.partial',delete=False) as stream:
        temporary=Path(stream.name)
        json.dump(value,stream,ensure_ascii=False)
    try: temporary.replace(path)
    finally: temporary.unlink(missing_ok=True)


def check(job):
    while studio.INTERACTIVE.is_set():
        if job.get('cancel'): raise InterruptedError('已暂停；已完成视频和字幕批次将复用')
        job['message'] = '等待本次听写结束'
        time.sleep(0.15)
    if job.get('cancel'): raise InterruptedError('已暂停；已完成视频和字幕批次将复用')


def prepare_audio(pid, mid, job):
    row, folder = media(pid, mid)
    info = json.loads(row['data'])
    check(job)
    # Atomic outputs: neither the player nor a resumed job can consume an interrupted file.
    if not (folder/'analysis.flac').exists() or not (folder/'master.wav').exists():
        studio.run([studio.FFMPEG, '-y','-v','error','-i',row['path'],
            '-map',f"0:a:{info.get('audio_stream',0)}",'-vn','-ac','1','-ar','16000',str(folder/'analysis.partial.flac'),
            '-map',f"0:a:{info.get('audio_stream',0)}",'-vn','-ac','1','-ar','44100',str(folder/'master.partial.wav')])
        (folder/'analysis.partial.flac').replace(folder/'analysis.flac')
        (folder/'master.partial.wav').replace(folder/'master.wav')
    return folder


def prepare_proxy(pid,mid,job):
    row,folder=media(pid,mid)
    info=json.loads(row['data'])
    check(job)
    if any(s.get('codec_type')=='video' for s in info.get('streams',[])) and not (folder/'proxy.mp4').exists():
        studio.run([studio.FFMPEG,'-y','-v','error','-i',row['path'],
            '-map','0:v:0','-map',f"0:a:{info.get('audio_stream',0)}",'-vf','scale=-2:480',
            '-c:v','h264_videotoolbox','-b:v','1000k','-c:a','aac',str(folder/'proxy.partial.mp4')])
        (folder/'proxy.partial.mp4').replace(folder/'proxy.mp4')
    return folder


def prepare(pid,mid,job):
    folder=prepare_audio(pid,mid,job)
    prepare_proxy(pid,mid,job)
    check(job)
    if not (folder/'waveform/index.json').exists():
        from .waveform import build
        build(folder, lambda: check(job))
    return folder


def coalesce(samples, interval=0.5, end=None):
    """Merge equal adjacent observations only; blank frames separate repeated subtitles."""
    result = []
    for sample in samples:
        text = ' '.join(str(sample.get('text','')).split())
        start = float(sample['time'])
        stop = min(start+interval, end) if end is not None else start+interval
        if not text or stop <= start: continue
        confidence = float(sample.get('confidence',0))
        if result and result[-1]['text']==text and abs(result[-1]['end']-start)<0.01:
            result[-1]['end']=stop
            result[-1]['confidence']=min(result[-1]['confidence'],confidence)
        else: result.append(dict(start=start,end=stop,text=text,confidence=confidence,source='frame-ocr'))
    return result


def refresh_comparisons(pid, mid):
    from .subtitles import compare, reference_cues
    _,folder=media(pid,mid)
    cues=reference_cues(folder)
    with store.project_db(pid) as db:
        for row in db.execute('SELECT * FROM candidates WHERE media_id=?', (mid,)).fetchall():
            value=compare(cues,row['start_ms']/1000,row['end_ms']/1000,row['text'])
            db.execute('UPDATE candidates SET subtitle_text=?,subtitle_difference=? WHERE id=?',
                (value['subtitle_text'],value['subtitle_difference'],row['id']))


def ocr(pid, mid, roi, job):
    row, folder = media(pid,mid)
    info=json.loads(row['data'])
    if not any(s.get('codec_type')=='video' for s in info.get('streams',[])):
        raise ValueError('画面字幕识别需要视频素材')
    roi=region(roi)
    atomic(folder/'subtitle-region.json',dict(roi=roi))
    helper=Path(os.environ.get('VOICEDOCK_OCR',str(Path(__file__).resolve().parents[2]/'.build/SubtitleOCR')))
    if not helper.is_file(): raise ValueError('本地画面识别组件不可用，请重新安装完整应用')
    total=float(info['format']['duration'])
    signature=hashlib.sha256(json.dumps([info['fingerprint'],roi,2,'vision-v1']).encode()).hexdigest()[:16]
    cache=folder/('ocr-'+signature);cache.mkdir(exist_ok=True)
    count=math.ceil(total/30)
    samples=[]
    for index in range(count):
        check(job)
        offset=index*30
        job.update(message=f"画面字幕 {index+1}/{count} 批 · {Path(row['path']).name}",ocr_progress=index/max(1,count))
        marker=cache/f'{index:06d}.json'
        if marker.exists(): frames=json.loads(marker.read_text())
        else:
            with tempfile.TemporaryDirectory(prefix='frames-',dir=cache) as temporary:
                # Sample the original, never the 480p proxy. At most 60 frames on disk.
                studio.run([studio.FFMPEG,'-y','-v','error','-ss',str(offset),'-i',row['path'],
                    '-t',str(min(30,total-offset)),'-an','-vf',"fps=2,scale=w='min(1920,iw)':h=-2",
                    '-q:v','2',str(Path(temporary)/'%04d.jpg')])
                images=sorted(Path(temporary).glob('*.jpg'))
                if not images: raise ValueError(f'无法读取 {offset:.1f} 秒处的视频帧')
                request=Path(temporary)/'request.json'
                request.write_text(json.dumps(dict(images=[str(p) for p in images],roi=roi)))
                # Helper reads a request path, keeping subprocess input handling compatible with pause/cancel.
                frames=json.loads(studio.run([str(helper),str(request)]))
                if len(frames)!=len(images): raise ValueError('画面识别返回的帧数不完整')
                frames=[dict(frame,time=offset+i*0.5) for i,frame in enumerate(frames)]
            atomic(marker,frames)
        samples.extend(frames)
    cues=coalesce(samples,end=total)
    atomic(folder/'ocr-subtitles.json',dict(roi=roi,interval=0.5,source='frame-ocr',cues=cues,completed_at=store.now()))
    refresh_comparisons(pid,mid)
    job['log'].append(f"{Path(row['path']).name}：识别 {len(cues)} 条画面字幕（0.5 秒采样，需人工核对）")
    return cues


def series(pid, mids, options, jid):
    job=studio.JOBS[jid]
    action=options.get('action','prepare')
    if action not in ['prepare','ocr','analyze']: raise ValueError('无效的视频工作流')
    roi=region(options.get('roi',DEFAULT_ROI))
    failures=[]
    for index,mid in enumerate(mids):
        check(job)
        job.update(media_id=mid,series_index=index,series_total=len(mids),progress=index/len(mids),message=f'处理视频 {index+1}/{len(mids)}')
        try:
            if action=='prepare': prepare(pid,mid,job)
            elif action=='ocr': ocr(pid,mid,roi,job)
            else:
                if options.get('ocr',True):
                    row,_=media(pid,mid)
                    if any(s.get('codec_type')=='video' for s in json.loads(row['data']).get('streams',[])):
                        ocr(pid,mid,roi,job)
                studio.pipeline(pid,mid,options,jid)
                # pipeline completes a file; the series remains running until every file is done.
                job['state']='running'
            job['log'].append(f'视频 {index+1}/{len(mids)} 完成')
        except InterruptedError: raise
        except Exception as exc:
            failures.append(dict(media_id=mid,message=str(exc)))
            job['log'].append(f'视频 {index+1}/{len(mids)} 失败：{exc}')
        job['progress']=(index+1)/len(mids)
    job.update(state='error' if failures else 'done',failures=failures,
        message=f'{len(mids)-len(failures)}/{len(mids)} 个素材完成' + ('，请查看失败项并重试' if failures else ''))


def validate_series(pid,payload):
    with store.project_db(pid) as db:
        available=[row[0] for row in db.execute('SELECT id FROM media ORDER BY rowid')]
    mids=payload.get('media_ids',available)
    if not isinstance(mids,list) or not mids or len(mids)>500 or any(mid not in available for mid in mids) or len(mids)!=len(set(mids)):
        raise ValueError('请选择项目内不重复的素材（最多 500 个）')
    region(payload.get('roi',DEFAULT_ROI))
    return mids


def status(pid,mid,include_cues=False):
    _,folder=media(pid,mid)
    data=json.loads((folder/'ocr-subtitles.json').read_text()) if (folder/'ocr-subtitles.json').exists() else {}
    from .subtitles import reference_cues
    selected=json.loads((folder/'subtitle-region.json').read_text()).get('roi') if (folder/'subtitle-region.json').exists() else None
    return dict(prepared=(folder/'waveform/index.json').exists(),proxy=(folder/'proxy.mp4').exists(),
        analyzed=(folder/'stage-10.done').exists(),roi=selected or data.get('roi',DEFAULT_ROI),
        subtitle_count=len(reference_cues(folder)),cues=reference_cues(folder) if include_cues else [],
        subtitle_source='frame-ocr' if data.get('cues') else 'text-track' if reference_cues(folder) else 'none',
        ocr_at=data.get('completed_at'))
