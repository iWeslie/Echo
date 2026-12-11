"""Extract only reviewed same-speaker cached ranges for local adapter QA.

No full-media analysis, database mutation, model call, or source-file change.
"""
import argparse
import hashlib
import json
from math import gcd
import os
from pathlib import Path
import sqlite3
import sys
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
from voicedock.voice_training_data import split_reviewed, review_digest, review_exclusions, review_confirmations, require_training_ready


def save_reviewed_wave(path, wave, confirmed_sha256=None, cached_path=None):
    """Preserve the exact listened-to WAV when its PCM matches fresh extraction.

    FLOAT WAVs contain a PEAK timestamp. Re-encoding identical samples therefore
    changes a file hash; that must not invalidate a human role label. We still
    require both the original reviewed file hash and exact float32 PCM equality,
    rather than silently weakening the label to a correlation score.
    """
    if confirmed_sha256 is None:
        sf.write(path, wave, 24000, subtype='FLOAT')
    else:
        if cached_path is None:
            raise ValueError('人工确认素材需提供已试听的 --reviewed-cache，不重新编码已确认 WAV')
        encoded = Path(cached_path).read_bytes()
        if hashlib.sha256(encoded).hexdigest() != confirmed_sha256:
            raise ValueError('已试听原 WAV 摘要不匹配人工确认')
        cached, rate = sf.read(cached_path, dtype='float32')
        if rate != 24000 or cached.ndim != 1 or not np.array_equal(cached, wave):
            raise ValueError('已试听原 WAV 与当前源区间采样不一致')
        path.write_bytes(encoded)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(args):
    root=Path(os.environ.get('VOICEDOCK_DATA',str((Path(__file__).resolve().parents[1]/'Build/TestData'))))
    voice=json.loads((root/'voices'/args.voice_id/'voice.json').read_text())
    pid=(voice.get('source') or {}).get('project_id')
    if not pid:raise ValueError('该音色没有已审核的源项目')
    ref=voice['references'][0];reference=root/'voices'/args.voice_id/ref['audio']
    ref_digest=hashlib.sha256(reference.read_bytes()).hexdigest()
    project=root/'projects'/pid
    db=sqlite3.connect((project/'project.sqlite').as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
    try:
        rows=[dict(r) for r in db.execute("SELECT * FROM candidates")]
    finally:db.close()
    anchor=next((r for r in rows if r['id']==args.anchor_clip_id),None)
    if anchor is None:raise ValueError('原参考来源片段未审核或已删除')
    review_path=args.source_review or root/'voices'/voice['id']/'source-review.json'
    review=json.loads(review_path.read_text()) if args.source_review or review_path.exists() else None
    require_training_ready(review)
    exclusions=review_exclusions(review,voice['id'],pid,ref_digest)
    confirmations=review_confirmations(review,voice['id'],pid,ref_digest)
    train,validation,excluded=split_reviewed(rows,anchor,excluded_sources=exclusions,confirmed_sources=confirmations)
    confirmed_hashes={source['id']:source['sha256'] for source in confirmations or []}
    cached_samples={};cached_paths={}
    for cache_root in args.reviewed_cache or []:
        manifest_path=cache_root/'dataset.json'
        if not manifest_path.exists():manifest_path=cache_root/'sources.json'
        cache=json.loads(manifest_path.read_text())
        if (cache.get('voice_id') != voice['id'] or cache.get('project_id') != pid
                or cache.get('reference_sha256') != ref_digest):
            raise ValueError('已试听缓存不匹配当前原声音色')
        for s in cache['samples']:
            if s['id'] in cached_samples:raise ValueError('已试听缓存素材 ID 重复')
            cached_samples[s['id']]=s
            cached_paths[s['id']]=((cache_root/s['audio']) if 'audio' in s else Path(s['path'])).resolve(strict=True)
            if cached_paths[s['id']].parent != cache_root.resolve():raise ValueError('已试听 WAV 必须位于缓存目录')
    args.output.mkdir(parents=True,exist_ok=False)
    sources={}
    def extract(row):
        path=project/'media'/row['media_id']/'vocals.wav'
        stat=path.stat()
        sources[str(path)]=dict(size=stat.st_size,mtime_ns=stat.st_mtime_ns)
        with sf.SoundFile(path) as f:
            rate=f.samplerate
            first=round(row['start_ms']*rate/1000)
            count=round((row['end_ms']-row['start_ms'])*rate/1000)
            f.seek(first);wave=f.read(count,dtype='float32')
        if len(wave)!=count or count<1:raise ValueError('素材区间读取不完整')
        if wave.ndim==2:wave=wave.mean(axis=1)
        divisor=gcd(rate,24000)
        return resample_poly(wave,24000//divisor,rate//divisor)
    original,rate=sf.read(reference,dtype='float32');source=extract(anchor)
    if rate!=24000 or original.ndim!=1 or len(original)!=len(source):raise ValueError('原参考不匹配已审核来源区间')
    correlation=float(np.corrcoef(original,source)[0,1])
    if not np.isfinite(correlation) or correlation<.995:raise ValueError('原参考波形与来源不一致')
    samples=[];seen={}
    for phase,clips in [('training',train),('validation',validation)]:
        for clip in clips:
            wave=extract(clip)
            cached_path=None
            if clip['id'] in confirmed_hashes:
                cached=cached_samples.get(clip['id'])
                if cached is None:raise ValueError('已试听缓存缺少人工确认片段')
                if (any(cached.get(k)!=clip[k] for k in ['media_id','start_ms','end_ms','text'])
                        or cached.get('sha256')!=confirmed_hashes[clip['id']]):
                    raise ValueError('已试听缓存区间或台词与人工确认不一致')
                cached_path=cached_paths[clip['id']]
            path=args.output/(clip['id']+'.wav')
            digest=save_reviewed_wave(path,wave,confirmed_hashes.get(clip['id']),cached_path)
            if clip['id'] in confirmed_hashes and digest!=confirmed_hashes[clip['id']]:
                raise ValueError('目标角色确认音频已改变，需重新核对来源')
            if digest in seen:raise ValueError('重复波形必须先合并，不能伪装为独立验证')
            seen[digest]=clip['id']
            samples.append(dict(id=clip['id'],phase=phase,audio=path.name,sha256=digest,
                text=clip['text'],speaker_cluster=clip['speaker_cluster'],media_id=clip['media_id'],
                start_ms=clip['start_ms'],end_ms=clip['end_ms'],status=clip['status'],
                duration_s=len(wave)/24000))
    # Ensure a concurrent source-separation job did not change the ranges read.
    for name,state in sources.items():
        stat=Path(name).stat()
        if state!=dict(size=stat.st_size,mtime_ns=stat.st_mtime_ns):raise ValueError('提取期间源缓存发生变化，请重做数据准备')
    if hashlib.sha256(reference.read_bytes()).hexdigest()!=ref_digest:raise ValueError('原音色参考发生变化')
    result=dict(voice_id=args.voice_id,project_id=pid,anchor_clip_id=anchor['id'],
        reference_sha256=ref_digest,reference_text=ref['text'],reference_correlation=correlation,
        speaker_cluster=anchor['speaker_cluster'],sources=sources,samples=samples,excluded=excluded,
        source_project_modified=False,full_media_analysis=False,reference_unchanged=True,
        split_rule='Deterministic groups; overlapping source ranges and identical normalized text cannot cross training/validation',
        training_clips=len(train),validation_clips=len(validation),quality_accepted=False,
        human_identity_required=confirmations is not None,
        source_review=review,source_review_sha256=review_digest(review) if review else None)
    (args.output/'dataset.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print({phase:dict(clips=sum(s['phase']==phase for s in samples),seconds=round(sum(s['duration_s'] for s in samples if s['phase']==phase),3)) for phase in ['training','validation']})


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--voice-id',required=True);p.add_argument('--anchor-clip-id',required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--source-review',type=Path,help='Voice-bound human exclusions; automatic speaker labels cannot override them')
    p.add_argument('--reviewed-cache',type=Path,nargs='+',help='Existing dataset or numbered original-review folders containing exact human-listened WAVs; only explicitly approved samples can be copied')
    main(p.parse_args())
