"""Cold current-video timestamp search; no user project writes or voice training."""
import json,os,sqlite3,sys,time,resource
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=Path(os.environ.get('VIDEO_MATCH_BENCH_OUT',str(ROOT/'Artifacts/qa/video-match-v2/current-video')))
OUT.mkdir(parents=True,exist_ok=False)
os.environ.update(VOICEDOCK_DATA=str(OUT/'data'),VOICEDOCK_FFMPEG=str(ROOT/'Build/ffmpeg-runtime/bin/ffmpeg'),
    VOICEDOCK_FFPROBE=str(ROOT/'Build/ffmpeg-runtime/bin/ffprobe'))
sys.path.insert(0,str(ROOT/'Engine'))
from voicedock import store,studio,video_studio as video,video_matching as matching
original=(Path(__file__).resolve().parents[1]/'Build/TestData')/'projects/project_40b3e8c6ea104c68'
target='media_5dc222079e1f435a'
db=sqlite3.connect('file:'+str(original/'project.sqlite')+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
review_rows=[dict(r) for r in db.execute("SELECT * FROM candidates WHERE status='rejected' OR deleted=1")]
negative_media={r['media_id'] for r in review_rows if r['status']=='rejected' and not r['deleted']}
pid=store.create_project('Isolated current video matching benchmark')['id'];mids=[]
for row in db.execute('SELECT * FROM media'):
    folder=original/'media'/row['id'];timeline=folder/'timeline.json'
    if row['id']!=target and row['id'] not in negative_media and (not timeline.exists() or not any(r['selected'] for r in json.loads(timeline.read_text())['ranges'])):continue
    mid=row['id'];mids.append(mid);copy=store.ROOT/'projects'/pid/'media'/mid;copy.mkdir(parents=True)
    with store.project_db(pid) as output:output.execute('INSERT INTO media VALUES(?,?,?)',tuple(row))
    if timeline.exists():(copy/'timeline.json').write_bytes(timeline.read_bytes())
    # Only the offline EP1 reference audio is reused. Target EP2 analysis is
    # extracted afresh, with no speaker/VAD cache or model already loaded.
    if mid!=target:(copy/'analysis.flac').symlink_to(folder/'analysis.flac')
with store.project_db(pid) as output:
    for row in review_rows:
        output.execute('INSERT INTO candidates('+','.join(row)+') VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
(store.ROOT/'models'/'auxiliary').symlink_to((Path(__file__).resolve().parents[1]/'Build/TestData')/'models/auxiliary')
report=dict(target=target,source=json.loads(dict(db.execute('SELECT * FROM media WHERE id=?',(target,)).fetchone())['data'])['fingerprint'],
    original_project_unchanged=True,retained_review_records=len(review_rows),variants=[])
for variant in ['cold','index-cache-hit']:
    job=dict(log=[]);studio._LOCAL.job=job;started=time.perf_counter()
    refs=matching.references(pid,mids,job);reference_s=time.perf_counter()-started
    records=matching.index(pid,target,job);index_s=time.perf_counter()-started-reference_s
    rows=matching.collect(pid,target,records,refs,dict(threshold=.65,min_snr=10,max_accomp=.2))
    matching.publish(pid,[r['id'] for r in rows],{},dict(threshold=.65,min_snr=10,max_accomp=.2),job)
    elapsed=time.perf_counter()-started
    assert rows and all(r['verification_state']=='pending' for r in rows)
    try:video.ensure_training_quality(pid,rows)
    except ValueError:blocked=True
    else:blocked=False
    assert blocked
    result=dict(variant=variant,total_s=elapsed,reference_s=reference_s,index_s=index_s,
        duration_s=2257.04925,reference_ranges=len(refs),indexed_windows=len(records),matched_ranges=len(rows),
        under_one_minute=elapsed<60,unverified_training_blocked=blocked)
    report['variants'].append(result);(OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(result),flush=True)
report['max_rss_bytes']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
(OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
