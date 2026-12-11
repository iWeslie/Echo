"""Deterministic reviewed-speaker splits without text or waveform leakage."""
import hashlib
import json


def source_pcm(root,project_id,row,source_states=None):
    """Read the exact reviewed clean range, including targeted stem caches."""
    from pathlib import Path
    from math import gcd
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    from . import store
    from .video_matching import separated_source
    if Path(root).resolve()!=store.ROOT.resolve(): raise ValueError('训练源目录与当前引擎不一致')
    folder=Path(root)/'projects'/project_id/'media'/row['media_id']
    targeted=separated_source(project_id,row,'export')
    path,offset=targeted if targeted else (folder/'vocals.wav',0)
    if not path.is_file(): raise ValueError('训练片段缺少已完成分离的原声，不使用未核对的混音替代')
    if row.get('verification_state') in ('pending','failed') or row.get('deleted'):
        raise ValueError('训练片段尚未核对完成或已移除')
    stat=path.stat()
    if source_states is not None: source_states[str(path)]=dict(size=stat.st_size,mtime_ns=stat.st_mtime_ns)
    a=(row.get('start_sample') if row.get('start_sample') is not None else row['start_ms']*16)/16000
    b=(row.get('end_sample') if row.get('end_sample') is not None else row['end_ms']*16)/16000
    with sf.SoundFile(path) as f:
        rate=f.samplerate;first=round((a-offset)*rate);count=round((b-a)*rate)
        if first<0 or count<1 or first+count>len(f): raise ValueError('训练素材区间不完整')
        f.seek(first);wave=f.read(count,dtype='float32')
    if wave.ndim==2:wave=wave.mean(axis=1)
    factor=gcd(rate,24000)
    return resample_poly(wave,24000//factor,rate//factor).astype(np.float32)


def normalized_text(text):
    return ''.join(c.casefold() for c in text if c.isalnum())


def overlaps(a, b):
    return a['media_id'] == b['media_id'] and max(a['start_ms'],b['start_ms']) < min(a['end_ms'],b['end_ms'])


def review_digest(review):
    return hashlib.sha256(json.dumps(review, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def require_training_ready(review):
    if review and review.get('retraining_deferred_pending_new_material') is True:
        raise ValueError('用户已选择补充新原声后重新训练；当前训练任务暂不启动')


def review_exclusions(review, voice_id, project_id, reference_sha256):
    """Bind human corrections to this voice, not merely an automatic cluster."""
    if review is None:
        return []
    if (review.get('schema') != 1 or review.get('voice_id') != voice_id
            or review.get('project_id') != project_id
            or review.get('reference_sha256') != reference_sha256
            or not isinstance(review.get('excluded_sources'), list)):
        raise ValueError('人工角色核对记录不匹配当前音色来源')
    return review['excluded_sources']


def review_confirmations(review, voice_id, project_id, reference_sha256):
    """An explicit role review limits training to its positively labelled clips.

    A previously accepted automatic cluster is not a positive human identity
    label. Old voices without an explicit list retain their reviewed workflow.
    An empty list deliberately confirms no clips; it must not mean fallback.
    """
    review_exclusions(review, voice_id, project_id, reference_sha256)
    if review is None or 'confirmed_sources' not in review:
        return None
    confirmed = review['confirmed_sources']
    if not isinstance(confirmed, list):
        raise ValueError('人工确认的目标角色素材列表无效')
    return confirmed


def check_current_review(manifest, current_review):
    """Old datasets cannot bypass a later human correction by omitting it."""
    saved = manifest.get('source_review')
    digest = manifest.get('source_review_sha256')
    if ((saved is not None and review_digest(saved) != digest)
            or (current_review is not None and (saved is None or review_digest(current_review) != digest))):
        raise ValueError('训练集缺少最新人工角色核对，需重新提取素材')


def split_reviewed(rows, anchor, validation_groups=3, excluded_sources=(), confirmed_sources=None):
    """anchor=None: the reference is assembled from confirmed clips (assembled_reference.py).
    Then only the user's positive confirmation list can admit studio clips (no speaker
    cluster to fall back on), and there is no studio span to keep out as the reference."""
    if not isinstance(validation_groups,int) or validation_groups<1:
        raise ValueError('独立验证组数必须为正数')
    if anchor is None:
        if confirmed_sources is None:
            raise ValueError('合成参考录音只能用人工确认的目标角色片段训练')
    elif anchor.get('status') != 'accepted' or anchor.get('deleted') or not anchor.get('speaker_cluster') or anchor['end_ms']<=anchor['start_ms']:
        raise ValueError('原声音色来源必须是已审核的有效说话人片段')
    excluded_sources = list(excluded_sources)
    by_id = {row['id']: row for row in rows}
    for source in excluded_sources:
        current = by_id.get(source.get('id'))
        if (current is None or not source.get('reason') or source.get('reviewed_by') != 'user'
                or any(source.get(key) != current.get(key)
                       for key in ['media_id', 'start_ms', 'end_ms', 'text'])):
            raise ValueError('人工排除片段已改变，需重新核对来源')
    confirmed_ids = None
    pending_training_ids = set()
    if confirmed_sources is not None:
        confirmed_ids = set()
        for source in confirmed_sources:
            current = by_id.get(source.get('id'))
            digest = source.get('sha256', '')
            if (current is None or source.get('id') in confirmed_ids
                    or source.get('reviewed_by') != 'user'
                    or source.get('target_role_confirmed') is not True
                    or ('training_use_approved' in source and source['training_use_approved'] is not True)
                    or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest)
                    or any(source.get(key) != current.get(key)
                           for key in ['media_id', 'start_ms', 'end_ms', 'text'])):
                raise ValueError('人工确认片段已改变或标签无效，需重新核对来源')
            if current.get('status') == 'pending':
                if current.get('deleted'):
                    raise ValueError('人工确认片段已删除，需重新核对')
                # A separate explicit audio review may approve training use
                # without rewriting the user's native timeline/review queue.
                if (source.get('training_use_approved') is not True
                        or source.get('approval_scope') != 'voice_training_only'
                        or source.get('project_status_at_review') != 'pending'):
                    raise ValueError('待审核片段缺少人工明确的训练用途确认，需重新核对')
                pending_training_ids.add(source['id'])
            elif current.get('status') != 'accepted' or current.get('deleted'):
                raise ValueError('人工确认片段当前不可用于训练，需重新核对')
            if any(overlaps(current, bad) for bad in excluded_sources):
                raise ValueError('目标角色确认与人工排除区间冲突，需重新核对来源')
            confirmed_ids.add(source['id'])
    selected, excluded = [], {}
    for row in rows:
        reason = None
        if (row.get('status') != 'accepted' and row['id'] not in pending_training_ids) or row.get('deleted'): reason = 'not_accepted'
        elif (anchor is not None and row.get('speaker_cluster') != anchor['speaker_cluster']
                and (confirmed_ids is None or row['id'] not in confirmed_ids)): reason = 'different_speaker_group'
        elif anchor is not None and (row['id'] == anchor['id'] or overlaps(row,anchor)): reason = 'reference_overlap'
        elif any(overlaps(row, source) for source in excluded_sources): reason = 'human_reviewed_source_exclusion'
        elif confirmed_ids is not None and row['id'] not in confirmed_ids: reason = 'target_role_not_human_confirmed'
        elif row['end_ms'] <= row['start_ms'] or not normalized_text(row.get('text') or ''): reason = 'invalid_audio_or_text'
        if reason: excluded[row['id']] = reason
        else: selected.append(row)
    selected.sort(key=lambda r:r['id'])
    parent = list(range(len(selected)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, a in enumerate(selected):
        for j, b in enumerate(selected[:i]):
            if overlaps(a,b) or normalized_text(a['text']) == normalized_text(b['text']):
                parent[find(i)] = find(j)
    groups = {}
    for i, row in enumerate(selected): groups.setdefault(find(i),[]).append(row)
    groups = list(groups.values())
    if len(groups) < 4:
        qualifier = '目标角色人工确认内容' if confirmed_ids is not None else '已审核内容'
        raise ValueError(f'独立验证至少需要四组互不重叠的{qualifier}，当前为 {len(groups)} 组')
    groups.sort(key=lambda group:hashlib.sha256('|'.join(sorted(x['id'] for x in group)).encode()).digest())
    count = min(validation_groups,len(groups)-1)
    validation = [row for group in groups[:count] for row in group]
    training = [row for group in groups[count:] for row in group]
    for a in training:
        for b in validation:
            assert not overlaps(a,b) and normalized_text(a['text']) != normalized_text(b['text'])
    return training,validation,excluded
