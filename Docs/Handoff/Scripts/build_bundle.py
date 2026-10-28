"""Make a private, complete VoiceDock handoff without copying live credentials."""
from pathlib import Path
import os,sys,stat,json,hashlib,zipfile,time,shutil,re,subprocess,datetime
SOURCE=Path(__file__).resolve().parents[3]
STAGE=SOURCE/'outputs/handoff-2026-10-27'
LIVE=Path.home()/'Library/Application Support/VoiceDock'
DEST=SOURCE/'outputs/VoiceDock-handoff-2026-10-27.zip'
PREFIX='VoiceDock-handoff-2026-10-27/'
entries={};redactions=[]

def add(path,name):
 path=Path(path)
 if name in entries:
  if entries[name]!=path:raise ValueError(('duplicate archive entry',name))
  return
 if not path.exists() and not path.is_symlink():raise FileNotFoundError(path)
 entries[name]=path

def tree(source,prefix,skip=None):
 source=Path(source)
 for folder,dirs,files in os.walk(source,followlinks=False):
  rel=Path(folder).relative_to(source)
  for name in list(dirs):
   p=Path(folder)/name
   if name=='.DS_Store' or (skip and skip(p,True)):dirs.remove(name);continue
   if p.is_symlink():add(p,str(Path(prefix)/rel/name));dirs.remove(name)
  for name in files:
   p=Path(folder)/name
   if name=='.DS_Store' or (skip and skip(p,False)):continue
   add(p,str(Path(prefix)/rel/name))

def source_skip(path,directory):
 return any(part in ['.venv','.git','__pycache__','.pytest_cache','.cache','.build','xcuserdata'] for part in path.relative_to(SOURCE).parts) or path.name.endswith(('.xcuserstate','.ses'))
for folder in ['app','engine','docs','tools','sdk','contracts','assets','mock-engine','.github']:
 if (SOURCE/folder).exists():tree(SOURCE/folder,'VoiceDock/'+folder,source_skip)
for name in ['README.md','.gitignore','AGENTS.md']:
 if (SOURCE/name).is_file():add(SOURCE/name,'VoiceDock/'+name)
# Baseline executable/runtime, not a pretend build of the new candidate.
tree('/Applications/VoiceDock.app','VoiceDock/outputs/VoiceDock.app')
for folder in ['voices','projects']:
 tree(STAGE/'data'/folder,'data/'+folder)
for name in ['history.sqlite','settings.json','native-preferences.plist']:
 if (STAGE/'data'/name).exists():add(STAGE/'data'/name,'data/'+name)
# Required caches only. HF credentials outside hub, locks and interrupted
# downloads do not belong in this archive.
for folder in ['huggingface/hub','separation','auxiliary']:
 if (LIVE/'models'/folder).exists():
  tree(LIVE/'models'/folder,'data/models/'+folder,lambda p,d:any(x in ['.locks','__pycache__','.cache'] for x in p.parts) or p.name.endswith(('.lock','.incomplete')))
media=json.loads((STAGE/'handoff/media-originals.json').read_text())
for item in media:
 if item['archive_path']:add(item['original_path'],item['archive_path'])
 # Missing originals cannot regenerate their only remaining cache. Preserve
 # that complete existing media directory, including its visual proxy.
 if not item['original_exists']:
  missing=LIVE/'projects'/item['project_id']/'media'/item['media_id']
  if missing.exists():
   tree(missing,'data/projects/'+item['project_id']+'/media/'+item['media_id'],
     lambda p,d:p.suffix in ['.json','.npy','.done'])
# All small machine-readable QA outcomes, including failures. Raw profiler
# environments, auth configs and large disposable tensors are excluded.
qa=SOURCE/'outputs/qa'
for p in qa.rglob('*'):
 if not p.is_file() or p.is_symlink():continue
 rel=p.relative_to(qa)
 if any(part.endswith(('.xcresult','.trace','.app','.mlpackage')) or part in ['native-pressure-tests','__pycache__','site-packages'] for part in rel.parts):continue
 if p.name in ['native-config.json','torch-import.txt','config.json']:continue
 if p.suffix.lower() in ['.json','.jsonl','.log','.txt','.patch','.md'] and p.stat().st_size<=64*1048576:
  add(p,'VoiceDock/outputs/qa/'+str(rel))
# Keep current training PCM, official adapters and useful numbered listening
# candidates; do not include giant abandoned optimizer/proposal tensors.
for rel in ['breeze-integration-2026-10-25/dataset','weslie2-finetune-v1','weslie2-wide-v30']:
 tree(qa/rel,'VoiceDock/outputs/qa/'+rel,lambda p,d:p.is_symlink() or p.name in ['__pycache__','data','runtime','models','cache'] or p.suffix in ['.npz','.pt','.pkl'] or ('optimizer' in p.name.lower()))
for name in ['reference.wav','asr-prompt-chinese16.wav','context-mixed16.wav']:
 add(qa/name,'VoiceDock/outputs/qa/'+name)
for folder in ['clean-ordered-pair','native-long-calibrated','native-final-asr-retained','pair-asr-handoff','clean-cpu-codec']:
 p=qa/'breeze-supply-2026-10-27'/folder
 if p.exists():tree(p,'VoiceDock/outputs/qa/breeze-supply-2026-10-27/'+folder,
   lambda p,d:p.name in ['native-config.json','torch-import.txt'] or p.suffix in ['.pt','.npz','.mlpackage'])
for name in ['breeze-supply-2026-10-27/native-pair-probe']:
 if (qa/name).exists():add(qa/name,'VoiceDock/outputs/qa/'+name)
for p in (SOURCE/'outputs').glob('*.log'):
 if p.stat().st_size<=8*1048576:add(p,'VoiceDock/outputs/'+p.name)
for p in (SOURCE/'outputs').glob('*verification*.json'):add(p,'VoiceDock/outputs/'+p.name)
# Supplied files are reference assets, never instructions overriding the user.
for path in [Path('/Users/iweslie/Downloads/voice-workstation-spec.md'),Path('/Users/iweslie/Documents/Claude/Siri9/files/SiriGlass.zip'),Path('/Users/iweslie/Downloads/Via Camillo Benso di Cavour 81 6.m4a')]:
 if path.exists():add(path,'attachments/'+path.name)
add(STAGE/'START-HERE.txt','START-HERE.txt')
tree(STAGE/'handoff','handoff',lambda p,d:p.name in ['SHA256SUMS.json','CONTENTS.json','__pycache__'])
tree(STAGE/'meta','meta')

private_keys={'token','api_key','apikey','secret','password','authorization','cookie','credentials','private_key','environment','environ','env'}
def sanitized(value):
 if isinstance(value,dict):return {k:('[REDACTED FOR HANDOFF]' if k.lower() in private_keys and isinstance(v,(str,dict,list)) else sanitized(v)) for k,v in value.items()}
 if isinstance(value,list):return [sanitized(v) for v in value]
 return value

def redacted_bytes(path,name):
 # Preserve code/voice/model manifests byte-for-byte; sanitize external QA
 # telemetry only, where native traces may have transient auth fields.
 if name.startswith('VoiceDock/outputs/VoiceDock.app/'):return None
 if not (name.startswith('VoiceDock/outputs/') or name.startswith('meta/')):return None
 if path.suffix not in ['.json','.log','.txt','.jsonl']:return None
 if path.stat().st_size>64*1048576:return None
 raw=path.read_bytes()
 try:text=raw.decode('utf-8')
 except UnicodeDecodeError:return None
 if path.suffix=='.json':
  try:
   old=json.loads(text);new=sanitized(old)
   if new!=old:text=json.dumps(new,ensure_ascii=False,indent=2)+'\n'
  except (ValueError,TypeError):pass
 text=re.sub(r'(?i)Bearer [A-Za-z0-9._-]{20,}','Bearer [REDACTED]',text)
 text=re.sub(r'\b(?:sk-[A-Za-z0-9_-]{24,}|gh[oprsu]_[A-Za-z0-9]{30,})\b','[REDACTED]',text)
 data=text.encode()
 if data!=raw:redactions.append(name);return data
 return None

size=sum(p.stat().st_size for p in entries.values() if not p.is_symlink())
free=shutil.disk_usage(DEST.parent).free
if free<size+3*1024**3:raise RuntimeError(f'Need raw archive size plus 3GiB reserve, free={free}, size={size}')
# Reject unsafe link layout before spending time writing large model files.
for name,p in entries.items():
 if p.is_symlink():
  target=os.readlink(p)
  if os.path.isabs(target):raise ValueError(('absolute archive symlink',name,target))
  resolved=os.path.normpath(str(Path(name).parent/target))
  if resolved.startswith('../') or resolved not in entries:raise ValueError(('uncontained/missing archive symlink',name,target,resolved))
manifest=[];started=time.monotonic();last=started;total=0
if DEST.exists():raise FileExistsError(DEST)
print(json.dumps(dict(files=len(entries),raw_gib=round(size/1024**3,2),free_gib=round(free/1024**3,2),destination=str(DEST)),ensure_ascii=False),flush=True)
try:
 with zipfile.ZipFile(DEST,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as archive:
  for index,(name,p) in enumerate(sorted(entries.items())):
   st=p.lstat();modified=time.localtime(st.st_mtime)[:6]
   info=zipfile.ZipInfo(PREFIX+name,date_time=modified if modified[0]>=1980 else (1980,1,1,0,0,0))
   info.create_system=3;info.external_attr=st.st_mode<<16
   if p.is_symlink():
    target=os.readlink(p);data=target.encode();info.compress_type=zipfile.ZIP_STORED
    archive.writestr(info,data)
    manifest.append(dict(path=name,type='symlink',target=target))
   else:
    data=redacted_bytes(p,name)
    info.compress_type=zipfile.ZIP_STORED if p.suffix.lower() in ['.mp4','.mkv','.mov','.m4a','.flac','.png','.jpg','.jpeg','.zip','.gz'] else zipfile.ZIP_DEFLATED
    info._compresslevel=1
    sha=hashlib.sha256();written=0
    with archive.open(info,'w',force_zip64=True) as output:
     if data is not None:output.write(data);sha.update(data);written=len(data)
     else:
      with p.open('rb') as source:
       for block in iter(lambda:source.read(4*1048576),b''):
        output.write(block);sha.update(block);written+=len(block)
        now=time.monotonic()
        if now-last>=25:
         print(json.dumps(dict(files_done=index,files_total=len(entries),read_gib=round((total+written)/1024**3,2),zip_gib=round(DEST.stat().st_size/1024**3,2),elapsed_s=round(now-started))),flush=True);last=now
    if data is None and (p.stat().st_size!=st.st_size or p.stat().st_mtime_ns!=st.st_mtime_ns):raise RuntimeError(('Source changed during archive',name))
    manifest.append(dict(path=name,type='file',size=written,sha256=sha.hexdigest(),executable=bool(st.st_mode&0o111)))
    total+=written
  contents=dict(created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),installed_build='20261027.1',
   source_status='unreleased working tree; latest high-load Breeze supply acceptance failed',files=len(manifest),raw_bytes=total,
   source=str(SOURCE),user_data_originals_unmodified=True,source_media=media,
   excluded=['signing private keys/passwords','TCC databases','HF login tokens','live handshake auth configs','private dictation history/metrics','most rebuildable derived media','virtualenv/build/profiler caches'],
   redacted_telemetry=redactions,verification='SHA256 recorded while streaming; archive CRC and read-back SHA must still be checked')
  for name,value in [('handoff/SHA256SUMS.json',manifest),('handoff/CONTENTS.json',contents)]:
   data=(json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode();archive.writestr(PREFIX+name,data)
   (STAGE/name).write_bytes(data)
 report=dict(path=str(DEST),files=len(manifest)+2,raw_bytes=total,zip_bytes=DEST.stat().st_size,elapsed_s=time.monotonic()-started,complete=True,redactions=redactions)
 (STAGE/'archive-created.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
 print(json.dumps(report,ensure_ascii=False),flush=True)
except BaseException:
 print('Archive incomplete; preserve for diagnosis, do not deliver it',file=sys.stderr)
 raise
