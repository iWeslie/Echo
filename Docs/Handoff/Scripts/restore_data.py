"""Restore a disposable copy; never overwrite the user's live VoiceDock data."""
import argparse,json,shutil,sqlite3
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--destination',type=Path,required=True)
p.add_argument('--copy-models',action='store_true',help='Copy offline weights instead of linking the extracted archive')
a=p.parse_args();target=a.destination.expanduser().resolve()
if target.exists() and any(target.iterdir()):p.error('Destination must be new or empty; live data is never overwritten')
if target==ROOT/'data' or target.is_relative_to(ROOT/'data'):p.error('Choose a separate destination')
target.mkdir(parents=True,exist_ok=True)
shutil.copytree(ROOT/'data',target,dirs_exist_ok=True,ignore=shutil.ignore_patterns('models'))
if a.copy_models:shutil.copytree(ROOT/'data/models',target/'models',symlinks=True)
else:(target/'models').symlink_to(ROOT/'data/models',target_is_directory=True)
manifest=json.loads((ROOT/'handoff/media-originals.json').read_text())
missing=[]
for record in manifest:
    db=target/'projects'/record['project_id']/'project.sqlite'
    if not db.exists():continue
    if record.get('archive_path'):
        source=ROOT/record['archive_path']
        if not source.exists():raise FileNotFoundError(source)
        with sqlite3.connect(db) as con:con.execute('UPDATE media SET path=? WHERE id=?',(str(source),record['media_id']))
    else:missing.append(record['media_id'])
for db in target.glob('projects/*/project.sqlite'):
    with sqlite3.connect(db) as con:
        assert con.execute('pragma quick_check').fetchone()[0]=='ok',db
with sqlite3.connect(target/'history.sqlite') as con:assert con.execute('pragma quick_check').fetchone()[0]=='ok'
print(json.dumps(dict(restored=str(target),models_copied=a.copy_models,original_media_missing=missing,source_data_modified=False,background_analysis_started=False),ensure_ascii=False,indent=2))
