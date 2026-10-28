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
    studio.require_active_media(pid,mid)
    return dict(row), store.ROOT/'projects'/pid/'media'/mid


def atomic(path, value):
    # ROI edits can arrive while a background job commits a checkpoint.
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,prefix=path.name+'.',suffix='.partial',delete=False) as stream:
        temporary=Path(stream.name)
        json.dump(value,stream,ensure_ascii=False)
    try: temporary.replace(path)
    finally: temporary.unlink(missing_ok=True)


def check(job):
    previous=job.get('message','处理中')
    began=time.perf_counter()
    waited=False
    while studio.INTERACTIVE.is_set():
        if job.get('cancel'): raise InterruptedError('已暂停；已完成视频和字幕批次将复用')
        job['message'] = '等待本次听写结束'
        waited=True
        time.sleep(0.15)
    if job.get('cancel'): raise InterruptedError('已暂停；已完成视频和字幕批次将复用')
    if waited:
        job['background_wait_s']=job.get('background_wait_s',0)+time.perf_counter()-began
        if job.get('message')=='等待本次听写结束': job['message']=previous


def prepare_audio(pid, mid, job,force=False,analysis_only=False):
    row, folder = media(pid, mid)
    info = json.loads(row['data'])
    check(job)
    # Atomic outputs: neither the player nor a resumed job can consume an interrupted file.
    targets=[('analysis',16000,'flac')]
    if not analysis_only: targets.append(('master',44100,'wav'))
    targets=[target for target in targets if force or not (folder/f'{target[0]}.{target[2]}').is_file()]
    if targets:
        args=[studio.FFMPEG, '-y','-v','error','-i',row['path']]
        for name,rate,extension in targets:
            args.extend(['-map',f"0:a:{info.get('audio_stream',0)}",'-vn','-ac','1','-ar',str(rate),str(folder/f'{name}.partial.{extension}')])
        studio.run(args)
        check(job)
        for name,_,extension in targets:
            (folder/f'{name}.partial.{extension}').replace(folder/f'{name}.{extension}')
    return folder


def preview_plan(row):
    """Use native playback only for a conservative, unambiguous AVFoundation input.

    Attached cover art is not a movie track. Non-default/multiple audio tracks
    and supported codecs in other containers use lossless remuxing instead.
    Other codecs retain the existing 480p hardware-encoded proxy fallback.
    """
    info=json.loads(row['data'])
    videos=[s for s in info.get('streams',[]) if s.get('codec_type')=='video' and not s.get('disposition',{}).get('attached_pic')]
    if not videos: return dict(mode='audio')
    video=videos[0]
    audios=[s for s in info.get('streams',[]) if s.get('codec_type')=='audio']
    audio_index=info.get('audio_stream',0)
    audio=audios[audio_index] if 0<=audio_index<len(audios) else {}
    supported_video=(video.get('codec_name')=='h264' and video.get('pix_fmt')=='yuv420p') or (
        video.get('codec_name')=='hevc' and video.get('pix_fmt') in ('yuv420p','yuv420p10le') and video.get('codec_tag_string')=='hvc1')
    supported_audio=audio.get('codec_name') in ('aac','alac')
    if supported_video and supported_audio:
        native_container=Path(row['path']).suffix.lower() in ('.mp4','.m4v','.mov') and bool(
            {'mov','mp4','m4a','3gp','3g2','mj2'} & set(info.get('format',{}).get('format_name','').split(',')))
        mode='source' if native_container and len(audios)==1 and audio_index==0 and len(videos)==1 else 'remux'
    else: mode='proxy'
    return dict(mode=mode,video_index=video.get('index',0))


def preview_path(row,folder):
    # An existing proxy remains usable if an original drive is disconnected.
    proxy=folder/'proxy.mp4'
    if proxy.is_file() and proxy.stat().st_size: return str(proxy)
    source=Path(row['path'])
    if preview_plan(row)['mode'] in ('source','audio') and source.is_file(): return str(source)
    return None


def prepare_proxy(pid,mid,job,force=False):
    row,folder=media(pid,mid)
    info=json.loads(row['data'])
    check(job)
    plan=preview_plan(row)
    cached=not force and (folder/'proxy.mp4').is_file() and (folder/'proxy.mp4').stat().st_size>0
    if not cached and plan['mode'] not in ('audio','source'):
        args=[studio.FFMPEG,'-y','-v','error','-i',row['path'],
            '-map',f"0:{plan['video_index']}",'-map',f"0:a:{info.get('audio_stream',0)}"]
        if plan['mode']=='remux': args.extend(['-c','copy','-movflags','+faststart'])
        else: args.extend(['-vf','scale=-2:480','-c:v','h264_videotoolbox','-b:v','1000k','-c:a','aac'])
        studio.run(args+[str(folder/'proxy.partial.mp4')])
        check(job)
        (folder/'proxy.partial.mp4').replace(folder/'proxy.mp4')
    elif not cached and not Path(row['path']).is_file():
        raise ValueError('原始素材不可访问，请重新定位文件')
    atomic(folder/'preview.json',dict(version=1,mode='cached-proxy' if cached else plan['mode'],
        fingerprint=info.get('fingerprint'),audio_stream=info.get('audio_stream',0),completed_at=store.now()))
    return folder


def prepare(pid,mid,job):
    _,folder=media(pid,mid)
    started=time.perf_counter()
    phases=[]
    def phase(key,label,index,fn):
        check(job)
        job.update(prepare_phase=key,message=f"准备视频 {job.get('series_index',0)+1}/{job.get('series_total',1)} · {label}")
        begin=time.perf_counter()
        fn()
        phases.append(dict(phase=key,elapsed_s=time.perf_counter()-begin))
        job['progress']=(job.get('series_index',0)+index/3)/job.get('series_total',1)
        job['prepare_timings']=phases.copy()
        if job.get('id'):
            with store.project_db(pid) as db:
                db.execute('INSERT OR REPLACE INTO jobs VALUES(?,?)',(job['id'],json.dumps(job)))
    # Import needs the exact same 16 kHz analysis audio and waveform, but not
    # the 44.1 kHz separation master. Stage 2 creates that master when needed.
    phase('audio','提取波形音轨',1,lambda:prepare_audio(pid,mid,job,analysis_only=True))
    phase('preview','准备视频画面',2,lambda:prepare_proxy(pid,mid,job))
    def peaks():
        if not (folder/'waveform/index.json').exists():
            from .waveform import build
            build(folder, lambda: check(job))
    phase('waveform','生成精细波形',3,peaks)
    atomic(folder/'preparation.json',dict(version=1,elapsed_s=time.perf_counter()-started,phases=phases,
        preview=json.loads((folder/'preview.json').read_text())['mode'],
        master_deferred=not (folder/'master.wav').exists(),completed_at=store.now()))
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
    cues=reference_cues(folder,frame_only=True)
    with store.project_db(pid) as db:
        for row in db.execute('SELECT * FROM candidates WHERE media_id=?', (mid,)).fetchall():
            value=compare(cues,row['start_ms']/1000,row['end_ms']/1000,row['text'])
            db.execute('UPDATE candidates SET subtitle_text=?,subtitle_difference=? WHERE id=?',
                (value['subtitle_text'],value['subtitle_difference'],row['id']))


def ocr_spans(total,windows=None):
    """Keep the original half-second sampling grid, even for narrow clip review."""
    if windows is None: return [(i*30,min(total,(i+1)*30)) for i in range(math.ceil(total/30))]
    merged=[]
    for a,b in sorted(windows):
        if not all(math.isfinite(float(v)) for v in (a,b)) or a<0 or b<=a or b>total+0.001:
            raise ValueError('无效的字幕核对区间')
        a=math.floor(a*2)/2;b=min(total,math.ceil(b*2)/2)
        if merged and a<=merged[-1][1]: merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
        else: merged.append((a,b))
    result=[]
    for a,b in merged:
        while a<b:
            end=min(b,(math.floor(a/30)+1)*30)
            result.append((a,end));a=end
    return result


def ocr(pid, mid, roi, job,windows=None):
    row, folder = media(pid,mid)
    info=json.loads(row['data'])
    tracks=[s for s in info.get('streams',[]) if s.get('codec_type')=='video' and not s.get('disposition',{}).get('attached_pic')]
    if not tracks:
        raise ValueError('画面字幕识别需要视频素材')
    roi=region(roi)
    atomic(folder/'subtitle-region.json',dict(roi=roi))
    helper=Path(os.environ.get('VOICEDOCK_OCR',str(Path(__file__).resolve().parents[2]/'Build/SubtitleOCR')))
    if not helper.is_file(): raise ValueError('本地画面识别组件不可用，请重新安装完整应用')
    total=float(info['format']['duration'])
    # AAC padding can extend the container beyond the last video frame. It
    # must not create a final empty OCR batch at e.g. 120.02 seconds.
    try:
        video_duration=float(tracks[0].get('duration',total))
        if math.isfinite(video_duration) and video_duration>0: total=min(total,video_duration)
    except (TypeError,ValueError): pass
    if windows is not None:
        windows=[(a,min(b,total)) for a,b in windows if a<total and min(b,total)>a]
    signature=hashlib.sha256(json.dumps([info['fingerprint'],roi,2,'vision-v1']).encode()).hexdigest()[:16]
    cache=folder/('ocr-'+signature);cache.mkdir(exist_ok=True)
    spans=ocr_spans(total,windows)
    previous=json.loads((folder/'ocr-subtitles.json').read_text()) if (folder/'ocr-subtitles.json').exists() else {}
    # A complete prior scan is also complete for any requested candidate window.
    if windows is not None and previous.get('complete',True) and previous.get('roi')==roi and previous.get('source')=='frame-ocr':
        refresh_comparisons(pid,mid)
        job['log'].append(f"{Path(row['path']).name}：复用已完成的画面字幕")
        return previous['cues']
    samples=[]
    for index,(offset,stop) in enumerate(spans):
        check(job)
        job.update(message=f"{'候选片段字幕' if windows is not None else '画面字幕'} {index+1}/{len(spans)} 批 · {Path(row['path']).name}",ocr_progress=index/max(1,len(spans)))
        block=math.floor(offset/30)
        full_marker=cache/f'{block:06d}.json'
        whole=offset==block*30 and stop==min(total,(block+1)*30)
        marker=full_marker if whole else cache/f'range-{round(offset*2):08d}-{round(stop*2):08d}.json'
        if marker.exists(): frames=json.loads(marker.read_text())
        elif full_marker.exists():
            frames=[f for f in json.loads(full_marker.read_text()) if offset<=f['time']<stop]
            atomic(marker,frames)
        else:
            with tempfile.TemporaryDirectory(prefix='frames-',dir=cache) as temporary:
                # Sample the original, never the 480p proxy. At most 60 frames on disk.
                studio.run([studio.FFMPEG,'-y','-v','error','-ss',str(offset),'-i',row['path'],
                    '-t',str(stop-offset),'-map',f"0:{tracks[0].get('index',0)}",'-an',
                    '-vf',"fps=2:eof_action=pass,scale=w='min(1920,iw)':h=-2:out_range=full,format=yuvj420p",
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
    # Preserve previously checked clips when later videos/ranges arrive. Gaps
    # remain gaps; coalesce never invents a subtitle across an unscanned span.
    if windows is not None:
        observations={frame['time']:frame for marker in sorted(cache.glob('*.json')) for frame in json.loads(marker.read_text())}
        samples=[observations[t] for t in sorted(observations)]
    cues=coalesce(samples,end=total)
    atomic(folder/'ocr-subtitles.json',dict(roi=roi,interval=0.5,source='frame-ocr',cues=cues,
        complete=windows is None,scope='full' if windows is None else 'candidates',cache_signature=signature,completed_at=store.now()))
    refresh_comparisons(pid,mid)
    job['log'].append(f"{Path(row['path']).name}：识别 {len(cues)} 条画面字幕（0.5 秒采样，需人工核对）")
    return cues


def series(pid, mids, options, jid):
    job=studio.JOBS[jid]
    action=options.get('action','prepare')
    if action not in ['prepare','ocr','analyze']: raise ValueError('无效的视频工作流')
    roi=region(options.get('roi',DEFAULT_ROI))
    references=validate_references(pid,mids) if options.get('timeline_references') else []
    if action=='analyze' and references and options.get('fast_matching'):
        from .video_matching import series as fast_series
        return fast_series(pid,mids,options,jid)
    streaming=action=='analyze' and bool(references) and options.get('auto_collect',True)
    # Reference-bearing media first, so every partial match has a real target.
    reference_media={mid for mid,_ in references}
    if streaming: mids=sorted(mids,key=lambda mid:mid not in reference_media)
    failures=[]
    ready=[]
    for index,mid in enumerate(mids):
        check(job)
        job.update(media_id=mid,series_index=index,series_total=len(mids),progress=index/len(mids),message=f'处理视频 {index+1}/{len(mids)}')
        try:
            if action=='prepare': prepare(pid,mid,job)
            elif action=='ocr': ocr(pid,mid,(json.loads((media(pid,mid)[1]/'subtitle-region.json').read_text())['roi'] if (media(pid,mid)[1]/'subtitle-region.json').exists() else roi),job)
            else:
                if options.get('ocr',True) and not streaming:
                    row,_=media(pid,mid)
                    if any(s.get('codec_type')=='video' for s in json.loads(row['data']).get('streams',[])):
                        ocr(pid,mid,(json.loads((media(pid,mid)[1]/'subtitle-region.json').read_text())['roi'] if (media(pid,mid)[1]/'subtitle-region.json').exists() else roi),job)
                studio.pipeline(pid,mid,options,jid)
                # pipeline completes a file; the series remains running until every file is done.
                job['state']='running'
                if streaming:
                    scope=ready+[mid]
                    if reference_media.issubset(scope):
                        # Establish the complete selected target before publishing
                        # any result; later batches use the same voice identity.
                        create_references(pid,mids,job,only_media=scope)
                        match_options=dict(options.get('match',{}),media_ids=scope)
                        found=match_candidates(pid,match_options,publish=False)
                        if options.get('ocr',True):
                            for source_id in scope:
                                windows=[(r['start_ms']/1000,r['end_ms']/1000) for r in found if r['media_id']==source_id]
                                windows.extend((r['start'],r['end']) for source,r in references if source==source_id)
                                row,folder=media(pid,source_id)
                                if windows and any(s.get('codec_type')=='video' for s in json.loads(row['data']).get('streams',[])):
                                    selected_roi=json.loads((folder/'subtitle-region.json').read_text())['roi'] if (folder/'subtitle-region.json').exists() else roi
                                    ocr(pid,source_id,selected_roi,job,windows=windows)
                        found=match_candidates(pid,match_options,partial=len(scope)<len(mids))
                        job.update(matched_count=len(found),review_revision=job.get('review_revision',0)+1,
                                   message=f'已找到 {len(found)} 段可核对声音 · {len(scope)}/{len(mids)} 个视频完成')
                    else: job['message']='正在准备全部参考声音，完成后分批显示匹配切片'
                    ready.append(mid)
                    job['completed_media_ids']=ready.copy()
                    job['log'].append(job['message'])
                    with store.project_db(pid) as db:
                        db.execute('INSERT OR REPLACE INTO jobs VALUES(?,?)',(jid,json.dumps(job)))
            job['log'].append(f'视频 {index+1}/{len(mids)} 完成')
        except InterruptedError: raise
        except Exception as exc:
            failures.append(dict(media_id=mid,message=str(exc)))
            job['log'].append(f'视频 {index+1}/{len(mids)} 失败：{exc}')
        job['progress']=(index+1)/len(mids)
    if action=='analyze' and not streaming and not failures and options.get('auto_collect',True):
        if options.get('timeline_references'): create_references(pid,mids,job)
        with store.project_db(pid) as db:
            has_seed=db.execute("SELECT 1 FROM candidates WHERE seed=1 AND deleted=0 AND status!='rejected' AND "+studio.ACTIVE_CANDIDATES+" LIMIT 1").fetchone()
        if has_seed:
            check(job)
            found=match_candidates(pid,options.get('match',{}))
            job['matched_count']=len(found)
            job['log'].append(f'已自动收集 {len(found)} 条匹配片段到核对队列')
    job.update(state='error' if failures else 'done',failures=failures,
        message=f'{len(mids)-len(failures)}/{len(mids)} 个素材完成' + ('，请查看失败项并重试' if failures else ''))


def validate_series(pid,payload):
    available=[row['id'] for row in studio.media_records(pid)]
    mids=payload.get('media_ids',available)
    if not isinstance(mids,list) or not mids or len(mids)>500 or any(mid not in available for mid in mids) or len(mids)!=len(set(mids)):
        raise ValueError('请选择项目内不重复的素材（最多 500 个）')
    region(payload.get('roi',DEFAULT_ROI))
    return mids


def status(pid,mid,include_cues=False):
    row,folder=media(pid,mid)
    data=json.loads((folder/'ocr-subtitles.json').read_text()) if (folder/'ocr-subtitles.json').exists() else {}
    from .subtitles import reference_cues
    selected=json.loads((folder/'subtitle-region.json').read_text()).get('roi') if (folder/'subtitle-region.json').exists() else None
    preview=preview_path(row,folder)
    return dict(prepared=(folder/'waveform/index.json').exists() and preview is not None,
        preview_path=preview,preview_mode='proxy' if preview and preview==str(folder/'proxy.mp4') else preview_plan(row)['mode'],
        proxy=(folder/'proxy.mp4').exists(),
        analyzed=(folder/'stage-10.done').exists(),roi=selected or data.get('roi',DEFAULT_ROI),
        subtitle_count=len(reference_cues(folder)),cues=reference_cues(folder) if include_cues else [],
        subtitle_source='frame-ocr' if data.get('cues') else 'text-track' if reference_cues(folder) else 'none',
        ocr_at=data.get('completed_at'))


def match_candidates(pid: str, payload: dict,*,publish=True,partial=False):
    with store.project_db(pid) as db:
        clips = store.rows(db, "SELECT * FROM candidates WHERE deleted=0 AND "+studio.ACTIVE_CANDIDATES)
        if payload.get('media_ids') is not None:
            clips=[row for row in clips if row['media_id'] in payload['media_ids']]
        positives = [r for r in clips if (r["seed"] and r['status'] != 'rejected') or (not payload.get("reference_only") and r["status"] == "accepted")]
        if not positives:
            raise ValueError("请先标记目标人物种子")
        if payload.get('reference_only'):
            positives=[r for r in positives if not quality_issues(r,payload)]
            if not positives: raise ValueError('高亮参考片段质量不达标，请选择更清晰、没有音乐或重叠说话的片段')
        if not all(json.loads(r["embedding"]) for r in clips):
            from fastapi import HTTPException
            raise HTTPException(
                409,
                detail="声纹后端尚未安装。请先配置 CAM++ / 兼容的说话人编码器，避免把未经验证的声学特征当作声纹。",
            )
        neg = [json.loads(r["embedding"]) for r in clips if r["status"] == "rejected"]
        result = []
        excluded = {}
        for r in clips:
            if payload.get('media_id') and r['media_id'] != payload['media_id']: continue
            issues=quality_issues(r,payload)
            if issues: excluded[r['id']]=issues
            if r['status'] != 'pending' or issues: continue
            score = studio.match_score(
                json.loads(r["embedding"]),
                [json.loads(p["embedding"]) for p in positives],
                neg,
                payload.get("penalty", 0.5),
                bool(r["speaker_cluster"]) and r["speaker_cluster"] in [p["speaker_cluster"] for p in positives],
            )
            db.execute("UPDATE candidates SET score=? WHERE id=?", (score, r["id"]))
            if score >= payload.get("threshold", 0.65) and not (payload.get('reference_only') and r['id'].startswith('reference_')):
                result.append(dict(r, score=score))
    result=sorted(result, key=lambda r: -r["score"])
    if publish:
        atomic(store.ROOT/'projects'/pid/'review-queue.json',dict(
            matched=True,partial=partial,completed_media_ids=payload.get('media_ids'),
            clip_ids=[row['id'] for row in result],excluded=excluded,options=payload,created_at=store.now()))
    return result


def timeline(pid, mid, value=None):
    """Non-destructive edits in source seconds; no ASR or model loading while selecting."""
    row, folder = media(pid, mid)
    path = folder/'timeline.json'
    if value is None:
        return json.loads(path.read_text()) if path.exists() else dict(ranges=[])
    duration = float(json.loads(row['data'])['format']['duration'])
    ranges = value.get('ranges')
    if not isinstance(ranges, list) or len(ranges) > 1000:
        raise ValueError('时间线最多保存 1000 个选区')
    clean = []
    ids = set()
    for item in ranges:
        cid = item.get('id')
        if not isinstance(cid,str) or not cid or len(cid)>80 or not all(c.isalnum() or c in '-_' for c in cid) or cid in ids:
            raise ValueError('选区标识无效或重复')
        a,b = float(item['start']),float(item['end'])
        if not math.isfinite(a+b) or a<0 or b>duration+0.001 or b-a<0.000999:
            raise ValueError('选区必须位于原视频内且至少 0.001 秒')
        if not isinstance(item.get('selected',False),bool): raise ValueError('无效的选区状态')
        clean.append(dict(id=cid,start=round(a,6),end=round(min(b,duration),6),selected=item.get('selected',False)))
        ids.add(cid)
    clean.sort(key=lambda x:(x['start'],x['end']))
    if any(a['end']>b['start']+0.001 for a,b in zip(clean,clean[1:])):
        raise ValueError('选区不能重叠，请先调整边界或删除旧选区')
    result=dict(ranges=clean)
    atomic(path,result)
    return result


def validate_references(pid,mids):
    references=[(mid,item) for mid in mids for item in timeline(pid,mid)['ranges'] if item['selected']]
    if not references: raise ValueError('请在时间线上选择至少一段目标声音')
    return references


def reference_windows(references):
    # Long user selections stay intact in the timeline. Bound each model call
    # to 15 seconds while retaining every part, including a short final phrase.
    for mid,item in references:
        start,end=round(item['start']*16000),round(item['end']*16000)
        for offset in range(start,end,240000):
            stop=min(end,offset+240000)
            identity=item['id'] if end-start<=240000 else f"{item['id']}_{offset}_{stop}"
            yield mid,dict(item,id=identity,start=offset/16000,end=stop/16000)


def create_references(pid,mids,job,only_media=None):
    from .subtitles import compare, reference_cues
    import soundfile as sf
    for mid,item in reference_windows(validate_references(pid,mids)):
        if only_media is not None and mid not in only_media: continue
        check(job)
        _,folder=media(pid,mid)
        cid='reference_'+mid+'_'+item['id']
        start,end=round(item['start']*16000),round(item['end']*16000)
        marker=folder/'stage-10.done'
        signature=marker.read_text() if marker.exists() else str((folder/'analysis.flac').stat().st_mtime_ns)
        cache_path=folder/'reference-cache.json'
        cache=json.loads(cache_path.read_text()) if cache_path.exists() else {}
        identity=dict(start=start,end=end,signature=signature)
        with store.project_db(pid) as db:
            old=db.execute('SELECT * FROM candidates WHERE id=?',(cid,)).fetchone()
        if old and old['deleted']:
            job['log'].append(f'已跳过此前移除的参考片段：{cid}')
            continue
        if old and cache.get(cid)==identity and old['start_sample']==start and old['end_sample']==end:
            with store.project_db(pid) as db: db.execute("UPDATE candidates SET seed=1,deleted=0,status=CASE WHEN status='rejected' THEN 'pending' ELSE status END WHERE id=?",(cid,))
            continue
        with sf.SoundFile(folder/('vocals16.flac' if (folder/'vocals16.flac').exists() else 'analysis.flac')) as stream:
            stream.seek(start);audio=stream.read(end-start,dtype='float32')
        text=studio.EXECUTOR.submit(studio.models.transcribe,audio).result()
        row=dict(id=cid,media_id=mid,start_ms=round(start/16),end_ms=round(end/16),start_sample=start,end_sample=end,
                 text=text,dur_s=(end-start)/16000,seed=1,status='pending',tags='["reference"]')
        row.update(studio.measure_clip(pid,row))
        row.update(compare(reference_cues(folder,frame_only=True),start/16000,end/16000,text))
        with store.project_db(pid) as db:
            if old:
                values={k:v for k,v in row.items() if k!='id'}
                db.execute('UPDATE candidates SET '+','.join(k+'=?' for k in values)+',deleted=0 WHERE id=?',(*values.values(),cid))
            else:
                db.execute('INSERT INTO candidates('+','.join(row)+') VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
        cache[cid]=identity
        atomic(cache_path,cache)
    # Only the highlighted timeline references participate in this workflow.
    active={'reference_'+mid+'_'+item['id'] for mid,item in reference_windows(validate_references(pid,mids))}
    with store.project_db(pid) as db:
        for row in db.execute('SELECT id FROM candidates WHERE seed=1').fetchall():
            if row['id'] not in active: db.execute('UPDATE candidates SET seed=0 WHERE id=?',(row['id'],))


def quality_issues(row,options):
    issues=[]
    if row.get('verification_state') in ('pending','failed'): issues.append('音频与字幕尚未完成核对')
    if not options.get('min_duration',0)<=row['dur_s']<=options.get('max_duration',math.inf): issues.append('时长不符')
    if options.get('exclude_overlap',True) and row.get('overlap'): issues.append('重叠说话')
    if (row.get('snr_db') or 0)<float(options.get('min_snr',0)): issues.append('疑似噪声偏高')
    if (row.get('accomp_ratio') or 0)>float(options.get('max_accomp',1)): issues.append('背景音乐偏高')
    if (row.get('clip_ratio') or 0)>float(options.get('max_clip',1)): issues.append('音频削波')
    if not str(row.get('text','')).strip(): issues.append('无有效转写')
    return issues


def exclusions(pid):
    path=store.ROOT/'projects'/pid/'review-queue.json'
    return json.loads(path.read_text()).get('excluded',{}) if path.exists() else {}


def ensure_training_quality(pid,clips):
    path=store.ROOT/'projects'/pid/'review-queue.json'
    queue=json.loads(path.read_text()) if path.exists() else {}
    excluded=queue.get('excluded',{})
    options=queue.get('options',{})
    invalid=[]
    with store.project_db(pid) as db:
        for clip in clips:
            # Recheck freshly measured metrics after a trim, even before another match.
            row=dict(db.execute('SELECT * FROM candidates WHERE id=?',(clip['id'],)).fetchone() or {})
            if not row: raise ValueError('片段不存在')
            if row.get('verification_state') in ('pending','failed') or excluded.get(row['id']) or (queue.get('matched') and quality_issues(row,options)):
                invalid.append(row['id'])
    if invalid: raise ValueError('存在已标记为不适合训练的片段，请先拒绝或重新处理这些片段：'+', '.join(invalid[:5]))
