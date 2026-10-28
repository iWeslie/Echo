import hashlib
import io
import json
from pathlib import Path
import pytest
from voicedock import downloads


class Response(io.BytesIO):
    def __init__(self, data, status=200, headers=None):
        super().__init__(data); self.status=status; self.headers=headers or {}


def expected(data): return dict(size=len(data),sha256=hashlib.sha256(data).hexdigest())


def test_download_resumes_then_atomically_publishes_verified_content(tmp_path,monkeypatch):
    data=b'public-model-test-data'; path=tmp_path/'model.bin'
    path.with_name('model.bin.partial').write_bytes(data[:7])
    def open_request(request,timeout):
        assert request.headers['Range']=='bytes=7-'
        assert 'Authorization' not in request.headers
        return Response(data[7:],206,{'Content-Range':f'bytes 7-{len(data)-1}/{len(data)}'})
    monkeypatch.setattr(downloads.urllib.request,'urlopen',open_request)
    downloads.fetch('https://modelscope.cn/public',path,expected(data))
    assert path.read_bytes()==data
    assert not path.with_name('model.bin.partial').exists()


def test_ignored_range_restarts_and_invalid_content_never_replaces_working_file(tmp_path,monkeypatch):
    data=b'verified-public-weights'; path=tmp_path/'model.bin'
    path.with_name('model.bin.partial').write_bytes(data[:4])
    monkeypatch.setattr(downloads.urllib.request,'urlopen',lambda *a,**kw:Response(data))
    downloads.fetch('https://modelscope.cn/public',path,expected(data))
    assert path.read_bytes()==data
    path.write_bytes(b'prior-version')
    monkeypatch.setattr(downloads.urllib.request,'urlopen',lambda *a,**kw:Response(b'x'*len(data)))
    with pytest.raises(ValueError,match='已验证版本'):downloads.fetch('https://modelscope.cn/public',path,expected(data))
    assert path.read_bytes()==b'prior-version'


def test_modelscope_manifests_pin_all_mlx_models_to_release_revisions():
    from voicedock.models import CATALOG
    entries=json.loads(Path(downloads.__file__).with_name('model-files.json').read_text())
    assert set(entries)=={entry['id'] for entry in CATALOG if entry['repo'].startswith('mlx-community/')}
    for entry in CATALOG:
        if entry['id'] not in entries:continue
        stored=entries[entry['id']]
        assert stored['repo']==entry['repo'] and stored['revision']==entry['revision']
        assert 'config.json' in stored['files'] and any(name.endswith('.safetensors') for name in stored['files'])
        assert all(len(item['sha256'])==64 and item['size']>0 for item in stored['files'].values())
