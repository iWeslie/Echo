"""Relocate sources by identity and remove only regenerable, unreferenced cache."""
import json
import shutil
from pathlib import Path
from . import store

DERIVED={'analysis.flac','master.wav','proxy.mp4','preview.json','preparation.json','vocals.wav','accomp.wav','vocals16.flac','vad.json','diarization.json','transcripts.json','subtitles.srt','subtitles.json','peaks.json','peaks.bin','waveform'}

def relocate(pid,mid,path):
    from .studio import probe
    with store.project_db(pid) as db: row=db.execute('SELECT * FROM media WHERE id=?',(mid,)).fetchone()
    if not row: raise ValueError('素材不存在')
    old=json.loads(row['data']);new=probe(path)
    if old.get('fingerprint')!=new.get('fingerprint') or old.get('size')!=new.get('size'): raise ValueError('所选文件与原素材不一致，请选择原文件的新位置')
    original=Path(path).expanduser().resolve(strict=True)
    old['name']=original.name
    with store.project_db(pid) as db: db.execute('UPDATE media SET path=?,data=? WHERE id=?',(str(original),json.dumps(old),mid))
    (store.ROOT/'projects'/pid/'media'/mid/'media.json').write_text(json.dumps(old,ensure_ascii=False))
    return dict(id=mid,path=str(original),data=old)


def referenced_sources():
    with store.connect() as db: projects=[row[0] for row in db.execute('SELECT id FROM projects')]
    result=[]
    for pid in projects:
        with store.project_db(pid) as db: result.extend(Path(row[0]).resolve() for row in db.execute('SELECT path FROM media'))
    return result


def size(path):
    if path.is_symlink(): return path.lstat().st_size
    if path.is_file(): return path.stat().st_size
    return sum(item.lstat().st_size for item in path.rglob('*') if item.is_file() and not item.is_symlink()) if path.exists() else 0


def storage(pid,clear=False):
    from .studio import JOBS
    with store.project_db(pid) as db: ids=[row[0] for row in db.execute('SELECT id FROM media')]
    root=store.ROOT/'projects'/pid
    referenced=referenced_sources();targets=[];preserved=0
    for mid in ids:
        folder=root/'media'/mid
        if not folder.exists(): continue
        if folder.is_symlink(): preserved+=1;continue
        if any(source.is_relative_to(folder.resolve()) for source in referenced): preserved+=1;continue
        for path in folder.iterdir():
            if path.name in DERIVED or path.name.startswith(('stage-','separation-','transcription-')) or (path.is_dir() and path.name.startswith('ocr-')):
                if path.name.startswith('stage-') and not path.name.endswith('.done'): continue
                targets.append(path)
    reclaimable=sum(size(path) for path in targets)
    if clear:
        if any(job.get('project_id')==pid and job.get('state')=='running' for job in JOBS.values()): raise ValueError('请等待项目处理结束或暂停后再清理缓存')
        for path in targets:
            if path.is_dir() and not path.is_symlink(): shutil.rmtree(path)
            else: path.unlink(missing_ok=True)
    return dict(bytes=size(root),reclaimable_bytes=0 if clear else reclaimable,removed_bytes=reclaimable if clear else 0,preserved_media=preserved)
