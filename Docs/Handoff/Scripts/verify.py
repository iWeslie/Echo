"""Verify every regular file and relative symlink in the extracted handoff."""
import argparse,hashlib,json,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--quick',action='store_true',help='Only verify file presence/size and symlink targets; not a full hash check')
a=p.parse_args();items=json.loads((ROOT/'handoff/SHA256SUMS.json').read_text());total=0
for i,item in enumerate(items):
    path=ROOT/item['path']
    if item['type']=='symlink':
        assert path.is_symlink() and os.readlink(path)==item['target'],item['path']
        assert path.resolve().is_relative_to(ROOT),item['path']
    else:
        assert path.is_file() and path.stat().st_size==item['size'],item['path']
        if not a.quick:
            sha=hashlib.sha256()
            with path.open('rb') as f:
                for chunk in iter(lambda:f.read(4*1024*1024),b''):sha.update(chunk)
            assert sha.hexdigest()==item['sha256'],item['path']
        total+=item['size']
    if (i+1)%1000==0:print(f'{i+1}/{len(items)} files checked',flush=True)
print(json.dumps(dict(files=len(items),bytes=total,full_hash_check=not a.quick,verified=True),indent=2))
