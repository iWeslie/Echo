import hashlib
import io
import json
from pathlib import Path
import pytest
from echo import downloads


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
    from echo.models import CATALOG
    entries=json.loads(Path(downloads.__file__).with_name('model-files.json').read_text())
    english={entry['id'] for entry in CATALOG if entry['role']=='asr' and entry.get('backend')}  # Fetched from the publisher only.
    assert not english&set(entries) and not any(downloads.mirrored(mid) for mid in english)
    assert set(entries)=={entry['id'] for entry in CATALOG if entry['repo'].startswith('mlx-community/')}-english
    for entry in CATALOG:
        if entry['id'] not in entries:continue
        stored=entries[entry['id']]
        assert stored['repo']==entry['repo'] and stored['revision']==entry['revision']
        assert 'config.json' in stored['files'] and any(name.endswith('.safetensors') for name in stored['files'])
        assert all(len(item['sha256'])==64 and item['size']>0 for item in stored['files'].values())


def test_every_checksummed_auxiliary_file_comes_from_an_immutable_revision():
    # silero_vad.onnx was fetched from the upstream `master` branch with a pinned SHA-256;
    # when upstream replaced the file, no new installation could download it any more.
    import re
    from echo.models import AUXILIARY, AUXILIARY_SHA256
    assert set(name for name, _ in AUXILIARY.values()) == set(AUXILIARY_SHA256)
    for name, url in AUXILIARY.values():
        assert re.search(r'/[0-9a-f]{40}/', url), f'{name} is fetched from a branch that can change: {url}'


def test_hub_download_reports_bytes_without_a_terminal(monkeypatch):
    # huggingface_hub creates its byte bars with disable=None; tqdm then switches them off
    # when stderr is not a terminal, and a disabled bar counts nothing. The engine never has
    # a terminal, so the app showed a spinner with no progress for a multi-gigabyte download.
    import huggingface_hub
    from echo.models import Models
    def snapshot_download(repo, revision=None, tqdm_class=None, **kwargs):
        transfer = tqdm_class(disable=True, name='huggingface_hub.snapshot_download.transfer', desc='Downloading bytes', total=0, initial=0, unit='B', unit_scale=True)
        written = tqdm_class(disable=True, name='huggingface_hub.snapshot_download', desc='Reconstructing', total=0, initial=0, unit='B', unit_scale=True)
        files = tqdm_class(disable=True, desc='Fetching 1 files', total=1)
        written.total += 1000; transfer.total += 1000; written.refresh()
        for _ in range(4):
            transfer.update(100); written.update(250)
        files.update(1)
        return '/nowhere'
    monkeypatch.setattr(huggingface_hub, 'snapshot_download', snapshot_download)
    seen = []
    owner = Models()
    assert owner.download('asr-light', seen.append) == '/nowhere'
    assert seen[-1] == dict(downloaded_bytes=1000, total_bytes=1000)
    # Bytes written to disk only: the network counter and the file counter never interleave.
    assert [item['downloaded_bytes'] for item in seen if item['downloaded_bytes']] == [250, 500, 750, 1000]
    assert owner.progress['asr-light'] == seen[-1]


@pytest.mark.parametrize('mid', ['asr-standard', 'llm-local', 'tts-standard', 'vad'])
def test_loading_a_model_that_was_never_downloaded_says_where_to_get_it(mid, tmp_path, monkeypatch):
    # A new Mac has no models. Dictating before downloading one used to answer with the
    # library's own English sentence about cached snapshot folders, or an ONNX file path.
    from echo import models
    monkeypatch.setattr(models, 'ROOT', tmp_path)
    store = models.Models()
    with pytest.raises(ValueError) as error:
        store.load(mid)
    assert str(error.value) == f'还没有下载模型“{store.entry(mid)["name"]}”，请在“设置 > 模型”里下载。'
    assert next(x for x in store.catalog() if x['id'] == mid)['state'] == 'missing'
