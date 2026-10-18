from pathlib import Path
import sqlite3
import pytest
from voicedock import project_location


def test_project_relocation_keeps_original_and_includes_committed_wal(tmp_path):
    root=tmp_path/'data';source=root/'projects'/'project_fixture';source.mkdir(parents=True)
    (source/'reference.txt').write_text('verified project reference')
    original=tmp_path/'original.wav';original.write_bytes(b'original stays outside project storage')
    (source/'external.wav').symlink_to(original)
    database=sqlite3.connect(source/'project.sqlite')
    database.execute('PRAGMA journal_mode=WAL')
    database.execute('CREATE TABLE clips(text TEXT)');database.execute('INSERT INTO clips VALUES(?)',('latest committed text',));database.commit()
    job={};destination=tmp_path/'external-projects'
    result=project_location.move(destination,job,root=root)
    database.close()
    assert (root/'projects').is_symlink() and (root/'projects').resolve()==destination
    assert Path(result['backup_path']).exists()
    with sqlite3.connect(destination/'project_fixture/project.sqlite') as db:
        assert db.execute('SELECT text FROM clips').fetchone()[0]=='latest committed text'
    assert (destination/'project_fixture/external.wav').resolve()==original
    assert (destination/'project_fixture/reference.txt').read_text()=='verified project reference'
    assert original.read_bytes()==b'original stays outside project storage'


def test_relocation_rejects_nonempty_or_nested_destination(tmp_path):
    root=tmp_path/'data';source=root/'projects';source.mkdir(parents=True)
    (source/'keep').write_text('keep')
    occupied=tmp_path/'occupied';occupied.mkdir();(occupied/'user-file').write_text('untouched')
    for destination in [occupied,source/'nested',root]:
        with pytest.raises(ValueError): project_location.move(destination,{},root=root)
    assert (source/'keep').read_text()=='keep' and (occupied/'user-file').read_text()=='untouched'


def test_cancelled_relocation_leaves_original_available(tmp_path):
    root=tmp_path/'data';(root/'projects').mkdir(parents=True)
    (root/'projects/keep').write_bytes(b'keep')
    with pytest.raises(InterruptedError): project_location.move(tmp_path/'destination',dict(cancel=True),root=root)
    assert not (root/'projects').is_symlink() and (root/'projects/keep').read_bytes()==b'keep'
    assert not list(tmp_path.glob('.voicedock-transfer-*'))
def test_unplugged_project_drive_does_not_block_speech_data_layout(tmp_path):
    from voicedock import store
    from voicedock.project_location import location
    missing=tmp_path/'unmounted'/'projects'
    (tmp_path/'projects').symlink_to(missing,target_is_directory=True)
    store.ensure_layout(tmp_path)
    assert location(tmp_path)['available'] is False
    assert (tmp_path/'voices').is_dir() and (tmp_path/'models').is_dir()

