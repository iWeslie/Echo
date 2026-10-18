import json
from pathlib import Path
import pytest
from voicedock import store,studio
from voicedock.media_files import relocate,storage


def register(pid,mid,path):
    folder=store.ROOT/'projects'/pid/'media'/mid;folder.mkdir(parents=True)
    with store.project_db(pid) as db: db.execute('INSERT INTO media VALUES(?,?,?)',(mid,str(path),json.dumps(dict(fingerprint='verified',size=9,audio_stream=0))))
    return folder


def test_relocate_checks_identity_before_changing_record(tmp_path,monkeypatch):
    project=store.create_project('relocate');old=tmp_path/'old.wav';new=tmp_path/'new.wav';new.write_bytes(b'123456789')
    register(project['id'],'media_test',old)
    monkeypatch.setattr(studio,'probe',lambda path:dict(fingerprint='different',size=9))
    with pytest.raises(ValueError,match='不一致'): relocate(project['id'],'media_test',new)
    with store.project_db(project['id']) as db: assert db.execute('SELECT path FROM media').fetchone()[0]==str(old)
    monkeypatch.setattr(studio,'probe',lambda path:dict(fingerprint='verified',size=9))
    assert relocate(project['id'],'media_test',new)['path']==str(new.resolve())


def test_cleanup_preserves_source_metadata_candidates_and_datasets(tmp_path):
    project=store.create_project('cache');source=tmp_path/'source.wav';source.write_bytes(b'original')
    folder=register(project['id'],'media_test',source)
    (folder/'analysis.flac').write_bytes(b'cache')
    (folder/'stage-2.done').write_text('cached')
    (folder/'media.json').write_text('metadata')
    dataset=folder.parent.parent/'datasets';dataset.mkdir();(dataset/'train.jsonl').write_text('retain')
    assert storage(project['id'])['reclaimable_bytes']>0
    result=storage(project['id'],True)
    assert result['removed_bytes']>0 and not (folder/'analysis.flac').exists()
    assert source.read_bytes()==b'original' and (folder/'media.json').exists() and (dataset/'train.jsonl').exists()


def test_cache_referenced_as_another_projects_source_is_preserved(tmp_path):
    first=store.create_project('first');folder=register(first['id'],'media_test',tmp_path/'original.wav')
    derived=folder/'master.wav';derived.write_bytes(b'used as a source')
    other=store.create_project('second');register(other['id'],'media_other',derived)
    result=storage(first['id'],True)
    assert result['preserved_media']==1 and derived.exists()
