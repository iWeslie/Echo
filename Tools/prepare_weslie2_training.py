"""Snapshot native accepted clips for the explicitly requested second voice."""
import os,sys,json,hashlib,sqlite3
from pathlib import Path
import numpy as np
import soundfile as sf
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'Engine'))
from voicedock import store
from voicedock.voice_training_data import source_pcm,split_reviewed,review_digest,overlaps
OUT=ROOT/'Artifacts/qa/weslie2-finetune-v1';OUT.mkdir(parents=True,exist_ok=False)
vid='voice_8aac2ca47ee940c0';old_id='voice_a52c36d55dfd4c54'
voice=store.voice(vid);old=store.voice(old_id);pid=voice['source']['project_id']
base=store.ROOT/'voices'/vid;ref=base/voice['references'][0]['audio']
ref_hash=hashlib.sha256(ref.read_bytes()).hexdigest()
(OUT/'voice-before.json').write_text(json.dumps(voice,ensure_ascii=False,indent=2))
(OUT/'old-voice-before.sha256').write_text(hashlib.sha256((store.ROOT/'voices'/old_id/'voice.json').read_bytes()).hexdigest())
old_review=json.loads((store.ROOT/'voices'/old_id/'source-review.json').read_text())
with store.project_db(pid) as db:rows=[dict(r) for r in db.execute('SELECT * FROM candidates')]
anchor=next(r for r in rows if r['id']=='clip_media_aa41939337494e1c_969578')
reference,rate=sf.read(ref,dtype='float32');sources={}
original=source_pcm(store.ROOT,pid,anchor,sources)
assert rate==24000 and len(reference)==len(original)
correlation=float(np.corrcoef(reference,original)[0,1]);assert correlation>.995
cache=OUT/'reviewed-originals';cache.mkdir()
confirmed=[];samples=[];excluded={}
for row in rows:
    if row['status']!='accepted' or row['deleted']:continue
    if overlaps(row,anchor):excluded[row['id']]='reference_overlap';continue
    if any(overlaps(row,x) for x in old_review['excluded_sources']):
        excluded[row['id']]='previous_user_dirty_source_exclusion';continue
    if row.get('verification_state') in ('pending','failed'):excluded[row['id']]='verification_pending';continue
    wave=source_pcm(store.ROOT,pid,row,sources)
    path=cache/(row['id']+'.wav');sf.write(path,wave,24000,subtype='FLOAT')
    sha=hashlib.sha256(path.read_bytes()).hexdigest()
    source={key:row[key] for key in ['id','media_id','start_ms','end_ms','text']}
    confirmed.append(dict(source,sha256=sha,reviewed_by='user',target_role_confirmed=True,
        training_use_approved=True,confirmation_basis='Native studio accepted selection; user explicitly requested weslie2 training'))
    samples.append(dict(source,audio=path.name,sha256=sha,duration_s=len(wave)/24000))
review=dict(schema=1,voice_id=vid,project_id=pid,reference_sha256=ref_hash,
    excluded_sources=old_review['excluded_sources'],confirmed_sources=confirmed,
    retraining_deferred_pending_new_material=False,quality_accepted=False,
    training_request='User supplied new accepted material and requested previous local fine-tuning workflow for weslie2',
    inherited_exclusions_from_voice=old_id,reuse_experimental_adapters=False)
review_path=base/'source-review.json'
assert not review_path.exists(),'Do not overwrite an existing review'
review_path.write_text(json.dumps(review,ensure_ascii=False,indent=2))
(cache/'sources.json').write_text(json.dumps(dict(voice_id=vid,project_id=pid,reference_sha256=ref_hash,samples=samples),ensure_ascii=False,indent=2))
train,validation,split_excluded=split_reviewed(rows,anchor,excluded_sources=review['excluded_sources'],confirmed_sources=confirmed)
dataset=OUT/'dataset';dataset.mkdir();by_id={s['id']:s for s in samples};records=[]
for phase,selected in [('training',train),('validation',validation)]:
    for row in selected:
        sample=by_id[row['id']];(dataset/sample['audio']).write_bytes((cache/sample['audio']).read_bytes())
        records.append(dict(sample,phase=phase,speaker_cluster=row['speaker_cluster'],status=row['status'],
            start_sample=row.get('start_sample'),end_sample=row.get('end_sample')))
manifest=dict(voice_id=vid,project_id=pid,anchor_clip_id=anchor['id'],reference_sha256=ref_hash,
    reference_text=voice['references'][0]['text'],reference_correlation=correlation,speaker_cluster=anchor['speaker_cluster'],
    sources=sources,samples=records,excluded=split_excluded,source_review=review,source_review_sha256=review_digest(review),
    training_clips=len(train),validation_clips=len(validation),quality_accepted=False,reference_unchanged=True,
    source_project_modified=False,human_identity_required=True)
(dataset/'dataset.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
report=dict(voice_id=vid,accepted_count=sum(r['status']=='accepted' and not r['deleted'] for r in rows),
    accepted_seconds=sum(r['dur_s'] for r in rows if r['status']=='accepted' and not r['deleted']),
    retained_clips=len(records),retained_seconds=sum(s['duration_s'] for s in records),
    training_clips=len(train),validation_clips=len(validation),excluded=excluded,reference_sha256=ref_hash,
    source_review_sha256=review_digest(review),dataset=str(dataset),source_project_modified=False)
(OUT/'preparation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False),flush=True)
