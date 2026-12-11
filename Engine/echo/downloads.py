"""Content-pinned ModelScope downloads; no inference or user data leaves the Mac."""
import hashlib
import json
from pathlib import Path
import urllib.request
from urllib.parse import quote


def manifest(mid):
    return json.loads(Path(__file__).with_name('model-files.json').read_text())[mid]


def mirrored(mid):
    """Whether the content-pinned ModelScope list carries this model."""
    return mid in json.loads(Path(__file__).with_name('model-files.json').read_text())


def local_path(root, mid):
    return Path(root) / 'models' / 'modelscope' / mid / manifest(mid)['revision']


def verified(path, expected):
    if not path.is_file() or path.stat().st_size != expected['size']: return False
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest() == expected['sha256']


def fetch(url, target, expected, progress=None):
    """Resume an interrupted file; only publish after exact size and SHA-256 match."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if verified(target, expected):
        if progress: progress(expected['size'])
        return
    partial = target.with_name(target.name + '.partial')
    offset = partial.stat().st_size if partial.exists() else 0
    if offset >= expected['size']: partial.unlink(); offset = 0
    headers = {'User-Agent': 'Echo/0.1', 'Accept-Encoding': 'identity'}
    if offset: headers['Range'] = f'bytes={offset}-'
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
        if offset and (response.status != 206 or not response.headers.get('Content-Range', '').startswith(f'bytes {offset}-')):
            offset = 0
        with partial.open('ab' if offset else 'wb') as output:
            if progress: progress(offset)
            count = offset
            while chunk := response.read(1024 * 1024):
                output.write(chunk); count += len(chunk)
                if count > expected['size']: raise ValueError('下载文件大小与已验证版本不符')
                if progress: progress(count)
    if not verified(partial, expected):
        partial.unlink(missing_ok=True)
        raise ValueError('下载文件与已验证版本不符，请切换来源或重试')
    partial.replace(target)


def snapshot(root, mid, progress=None):
    entry = manifest(mid)
    folder = local_path(root, mid)
    total = sum(item['size'] for item in entry['files'].values())
    completed = 0
    for name, expected in entry['files'].items():
        def report(count):
            if progress: progress(dict(downloaded_bytes=completed + count, total_bytes=total))
        url = 'https://modelscope.cn/models/' + entry['repo'] + '/resolve/master/' + quote(name, safe='/')
        fetch(url, folder / name, expected, report)
        completed += expected['size']
    # Branch names differ between hubs. Content hashes pin this snapshot to the
    # exact HF revision rather than trusting mutable ModelScope branch contents.
    (folder / '.verified.json').write_text(json.dumps(dict(revision=entry['revision'], source='modelscope')))
    return str(folder)
