"""Two-pass target search: publish timestamps before expensive stem verification.

The coarse index always compares original audio with original references. Its
results are auditionable, never training-ready. Only exact-range separated
audio, transcript, overlap/music tests and frame OCR can clear that gate.
"""
import hashlib
import json
import time
from pathlib import Path
import numpy as np
import soundfile as sf
from . import store, studio, video_studio as video

VERSION=1


def signature(row, **extra):
    info=json.loads(row['data'])
    return hashlib.sha256(json.dumps(dict(version=VERSION,fingerprint=info.get('fingerprint'),
        audio_stream=info.get('audio_stream',0),**extra),sort_keys=True).encode()).hexdigest()


def windows(stamps):
    # Overlap searches across a VAD region without assuming a silence marks a
    # speaker change. Short utterances are retained, not padded with neighbours.
    for part in stamps:
        start,end=part['start'],part['end']
        while end-start>=.25:
            stop=min(start+3,end)
            yield dict(start=round(start,6),end=round(stop,6))
            if stop==end: break
            start+=1.5


def read_audio(path,start,end):
    with sf.SoundFile(path) as f:
        f.seek(round(start*f.samplerate))
        return f.read(round((end-start)*f.samplerate),dtype='float32')


def index(pid,mid,job):
    from .analysis import voice_activity,embedding
    row,folder=video.media(pid,mid)
    video.prepare_audio(pid,mid,job,analysis_only=True)
    key=signature(row,algorithm='silero-cam++-3s-stride1.5-original')
    cache=folder/('speaker-search-'+key[:16]+'.json')
    saved=json.loads(cache.read_text()) if cache.exists() else {}
    if saved.get('signature')!=key: saved={}
    if saved.get('complete'): return saved['records']
    stamps=saved.get('stamps')
    if stamps is None:
        job['message']='定位语音区间 · 无需等待整段人声分离'
        stamps=voice_activity(folder/'analysis.flac',check=lambda:video.check(job))
        saved=dict(signature=key,stamps=stamps,records=[],complete=False)
        video.atomic(cache,saved)
    spans=list(windows(stamps));records=saved['records']
    with sf.SoundFile(folder/'analysis.flac') as f:
        for number,span in enumerate(spans):
            if number<len(records): continue
            video.check(job)
            f.seek(round(span['start']*16000))
            audio=f.read(round((span['end']-span['start'])*16000),dtype='float32')
            vector=embedding(audio)
            records.append(dict(span,embedding=vector.tolist()))
            job['message']=f"定位目标声音 {number+1}/{len(spans)} · 先显示匹配时间段"
            job['progress']=.35*(job.get('series_index',0)+(number+1)/max(1,len(spans)))/job.get('series_total',1)
            if len(records)%32==0: video.atomic(cache,saved)
    saved['complete']=True;video.atomic(cache,saved)
    return records


def references(pid,mids,job):
    from .analysis import embedding
    result=[]
    for mid,span in video.reference_windows(video.validate_references(pid,mids)):
        row,folder=video.media(pid,mid)
        cid='reference_'+mid+'_'+span['id']
        with store.project_db(pid) as db:
            old=db.execute('SELECT deleted FROM candidates WHERE id=?',(cid,)).fetchone()
        if old and old['deleted']: continue
        video.check(job);video.prepare_audio(pid,mid,job,analysis_only=True)
        vector=embedding(read_audio(folder/'analysis.flac',span['start'],span['end']))
        result.append(dict(id=cid,media_id=mid,start_ms=round(span['start']*1000),end_ms=round(span['end']*1000),
            start_sample=round(span['start']*16000),end_sample=round(span['end']*16000),
            dur_s=span['end']-span['start'],embedding=json.dumps(vector.tolist())))
    if not result: raise ValueError('可用参考声音已移除，请重新选择目标声音')
    return result


def rank(records,positive,negative,options):
    output=[]
    for record in records:
        score=target_score(record['embedding'],positive,negative,options.get('penalty',.5))
        if score>=options.get('threshold',.65): output.append(dict(record,score=score))
    # Only join overlapping positive windows. A low-scoring gap is never filled.
    merged=[]
    for row in output:
        if merged and row['start']<merged[-1]['end'] and row['end']-merged[-1]['start']<=15:
            merged[-1]['end']=max(merged[-1]['end'],row['end'])
            merged[-1]['score']=max(merged[-1]['score'],row['score'])
        else: merged.append(dict(row))
    return merged


def target_score(vector,positive,negative=(),penalty=.5):
    # Absolute cosine penalties punish similarities shared by all voices and
    # can make a .65 threshold unreachable. Penalize competing identity only
    # when a rejected voice is within .05 of the selected target or closer.
    score=studio.match_score(vector,positive)
    competitor=max((studio.match_score(vector,[n]) for n in negative),default=-1)
    return score-penalty*max(0,competitor-score+.05)


def publish(pid,ids,excluded,options,job,complete=False):
    with store.project_db(pid) as db:
        rows={r['id']:dict(r) for r in db.execute('SELECT * FROM candidates WHERE deleted=0 AND '+studio.ACTIVE_CANDIDATES)}
    for cid in ids:
        row=rows.get(cid)
        if row and row.get('verification_state')=='verified':
            issues=video.quality_issues(row,options)
            if row['score']<options.get('threshold',.65): issues.append('精细声纹不匹配')
            if issues: excluded[cid]=issues
    visible=[cid for cid in ids if cid in rows and rows[cid]['status']!='rejected' and cid not in excluded]
    video.atomic(store.ROOT/'projects'/pid/'review-queue.json',dict(matched=True,partial=not complete,
        clip_ids=visible,excluded=excluded,options=options,completed_media_ids=job.get('completed_media_ids',[]),
        pending_verification=sum(rows[cid].get('verification_state')=='pending' for cid in visible),created_at=store.now()))
    job.update(matched_count=len(visible),review_revision=job.get('review_revision',0)+1)


def collect(pid,mid,records,refs,options):
    from .analysis import embedding
    with store.project_db(pid) as db:
        rejected=[dict(r) for r in db.execute("SELECT * FROM candidates WHERE deleted=0 AND status='rejected' AND "+studio.ACTIVE_CANDIDATES)]
    negatives=[]
    for row in rejected:
        _,folder=video.media(pid,row['media_id'])
        if (folder/'analysis.flac').exists() and row['dur_s']>=.25:
            negatives.append(embedding(read_audio(folder/'analysis.flac',row['start_ms']/1000,row['end_ms']/1000)).tolist())
    found=rank(records,[json.loads(r['embedding']) for r in refs],negatives,options)
    result=[]
    with store.project_db(pid) as db:
        for part in found:
            # The user's own reference is already selected; do not duplicate it.
            if any(r['media_id']==mid and part['start']<r['end_ms']/1000 and part['end']>r['start_ms']/1000 for r in refs): continue
            cid=f"search_{mid}_{round(part['start']*16000)}_{round(part['end']*16000)}"
            row=dict(id=cid,media_id=mid,start_ms=round(part['start']*1000),end_ms=round(part['end']*1000),
                start_sample=round(part['start']*16000),end_sample=round(part['end']*16000),
                dur_s=part['end']-part['start'],embedding=json.dumps(part['embedding']),score=part['score'],
                verification_state='pending',tags='["target-search"]')
            db.execute('INSERT OR IGNORE INTO candidates('+','.join(row)+') VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
            old=dict(db.execute('SELECT * FROM candidates WHERE id=?',(cid,)).fetchone())
            # INSERT OR IGNORE preserves human rejection/deletion and edited text.
            if not old['deleted'] and old['status']!='rejected': result.append(old)
    return result


def segment_folder(pid,row):
    original,folder=video.media(pid,row['media_id'])
    start=row.get('start_sample') if row.get('start_sample') is not None else row['start_ms']*16
    end=row.get('end_sample') if row.get('end_sample') is not None else row['end_ms']*16
    key=signature(original,algorithm='mel-band-fp32-context1',start=start,end=end)
    return folder/'target-separation'/key[:24]


def separated_source(pid,row,kind):
    if not (store.ROOT/'projects'/pid/'media'/row['media_id']/'target-separation').exists(): return None
    folder=segment_folder(pid,row)
    source_start=row.get('start_sample') if row.get('start_sample') is not None else row['start_ms']*16
    source_end=row.get('end_sample') if row.get('end_sample') is not None else row['end_ms']*16
    if not (folder/'complete.json').exists() and row.get('id','').startswith('search_'):
        # A human trim inside the original cleaned range uses those exact stems.
        try: original_start,original_end=map(int,row['id'].rsplit('_',2)[1:])
        except ValueError: original_start=original_end=-1
        if original_start<=source_start<source_end<=original_end:
            folder=segment_folder(pid,dict(row,start_sample=original_start,end_sample=original_end))
            source_start=original_start
    metadata=folder/'complete.json'
    if not metadata.exists(): return None
    record=json.loads(metadata.read_text())
    source=folder/('vocals16.flac' if kind=='analysis' else record['accomp'] if kind=='accomp' else record['vocals'])
    if not source.exists(): return None
    return source,source_start/16000


def separate(pid,rows,job):
    import sys
    by_media={}
    for row in rows: by_media.setdefault(row['media_id'],[]).append(row)
    for mid,clips in by_media.items():
        original,folder=video.media(pid,mid);info=json.loads(original['data'])
        parts=[]
        for row in clips:
            target=segment_folder(pid,row);target.mkdir(parents=True,exist_ok=True)
            parts.append(dict(offset=row['start_sample']/16000,end=row['end_sample']/16000,folder=str(target)))
        request=folder/'target-separation'/'request.json';report=request.with_name('report.json')
        source=folder/'master.wav'
        video.atomic(request,dict(source=str(source if source.exists() else original['path']),
            audio_stream=0 if source.exists() else info.get('audio_stream',0),ffmpeg=studio.FFMPEG,
            total=float(info['format']['duration']),parts=parts,progress=str(request.with_name('progress.json'))))
        def complete(part):
            target=Path(part['folder']);marker=target/'complete.json'
            return marker.exists() and all((target/name).is_file() for name in json.loads(marker.read_text()).values())
        if not all(complete(p) for p in parts):
            video.check(job)
            studio.run([sys.executable,str(Path(__file__).with_name('separation_worker.py')),'--manifest',str(request),
                '--models',str(store.ROOT/'models'/'separation'),'--report',str(report)])
        for part in parts:
            target=Path(part['folder'])
            if not (target/'vocals16.flac').exists():
                studio.run([studio.FFMPEG,'-y','-v','error','-i',str(target/'vocals.wav'),'-ac','1','-ar','16000',str(target/'vocals16.partial.flac')])
                (target/'vocals16.partial.flac').replace(target/'vocals16.flac')


def verify(pid,rows,refs,options,job,published,excluded):
    from .analysis import embedding
    from .subtitles import compare,reference_cues
    clean_refs=[]
    # Clean selected reference ranges only; never wait for their entire videos.
    separate(pid,refs,job)
    for ref in refs:
        video.check(job)
        measured=studio.measure_clip(pid,ref)
        issues=video.quality_issues(dict(ref,**measured,text='reference'),options.get('match',{}))
        if issues:
            job['log'].append('已忽略质量不达标的参考声音：'+'、'.join(issues))
            continue
        path,_=separated_source(pid,ref,'analysis')
        clean_refs.append(embedding(sf.read(path,dtype='float32')[0]).tolist())
    if not clean_refs: raise ValueError('参考片段的混声或背景音乐未通过核对，请选择更清晰的目标声音')
    with store.project_db(pid) as db:
        negatives=[json.loads(r[0]) for r in db.execute("SELECT embedding FROM candidates WHERE deleted=0 AND status='rejected' AND "+studio.ACTIVE_CANDIDATES) if json.loads(r[0])]
    pending=[r for r in rows if r['verification_state']!='verified']
    job.update(stage=10,progress=.35)
    for begin in range(0,len(pending),8):
        batch=pending[begin:begin+8]
        job['message']=f'候选时间段已显示 · 核对音频 {begin+1}–{begin+len(batch)}/{len(pending)}'
        separate(pid,batch,job)
        # Worker exits before MLX transcription, avoiding two resident GPU models.
        for row in batch:
            video.check(job)
            with store.project_db(pid) as db:
                latest=dict(db.execute('SELECT * FROM candidates WHERE id=?',(row['id'],)).fetchone())
            if latest['deleted'] or latest['status']=='rejected': continue
            if (latest['start_sample'],latest['end_sample'])!=(row['start_sample'],row['end_sample']): continue
            measured=studio.measure_clip(pid,row)
            path,offset=separated_source(pid,row,'analysis')
            audio=read_audio(path,row['start_sample']/16000-offset,row['end_sample']/16000-offset)
            text=studio.EXECUTOR.submit(studio.models.transcribe,audio).result()
            score=target_score(json.loads(measured['embedding']),clean_refs,negatives,options.get('match',{}).get('penalty',.5))
            values=dict(measured,text=text,score=score,verification_state='verified')
            _,folder=video.media(pid,row['media_id'])
            if options.get('ocr',True):
                roi=json.loads((folder/'subtitle-region.json').read_text())['roi'] if (folder/'subtitle-region.json').exists() else video.DEFAULT_ROI
                video.ocr(pid,row['media_id'],roi,job,windows=[(row['start_ms']/1000,row['end_ms']/1000)])
            values.update(compare(reference_cues(folder,frame_only=True),row['start_ms']/1000,row['end_ms']/1000,text))
            issues=video.quality_issues(dict(row,**values),options.get('match',{}))
            if score<options.get('match',{}).get('threshold',.65): issues.append('精细声纹不匹配')
            if issues: excluded[row['id']]=issues
            else: excluded.pop(row['id'],None)
            with store.project_db(pid) as db:
                db.execute('UPDATE candidates SET '+','.join(k+'=?' for k in values)+' WHERE id=?',(*values.values(),row['id']))
            publish(pid,published,excluded,options.get('match',{}),job)
            job['progress']=.35+.65*(begin+batch.index(row)+1)/max(1,len(pending))


def series(pid,mids,options,jid):
    job=studio.JOBS[jid];began=time.perf_counter()
    refs=references(pid,mids,job)
    priority=options.get('priority_media_id')
    mids=sorted(mids,key=lambda mid:mid!=priority)
    all_rows=[];published=[];excluded={};failures=[]
    for number,mid in enumerate(mids):
        video.check(job)
        job.update(media_id=mid,series_index=number,series_total=len(mids))
        try:
            started=time.perf_counter();records=index(pid,mid,job)
            rows=collect(pid,mid,records,refs,options.get('match',{}))
            all_rows.extend(rows);published.extend(r['id'] for r in rows)
            job.setdefault('completed_media_ids',[]).append(mid)
            publish(pid,published,excluded,options.get('match',{}),job)
            elapsed=time.perf_counter()-started
            job.setdefault('search_timings',[]).append(dict(media_id=mid,elapsed_s=elapsed,matched=len(rows)))
            job['log'].append(f'目标声音定位完成：{len(rows)} 段，{elapsed:.2f} 秒；音频与字幕待核对')
            if number==0: job['first_candidates_s']=time.perf_counter()-began
            with store.project_db(pid) as db: db.execute('INSERT OR REPLACE INTO jobs VALUES(?,?)',(jid,json.dumps(job)))
        except InterruptedError: raise
        except Exception as exc: failures.append(dict(media_id=mid,message=str(exc)))
    # Keep the accurate original separator, but run it on target ranges only.
    if all_rows:
        verify(pid,all_rows,refs,options,job,published,excluded)
    publish(pid,published,excluded,options.get('match',{}),job,complete=not failures)
    job.update(state='error' if failures else 'done',failures=failures,progress=1,
        message=f'匹配与逐段核对完成 · {len(published)-len(excluded)} 段可审核' if not failures else '部分视频未完成，请查看详情')
