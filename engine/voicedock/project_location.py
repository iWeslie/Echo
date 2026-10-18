"""Move managed projects atomically, retaining a recoverable original copy."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import threading
import uuid

MOVING = threading.Event()

class _Cancelled(Exception): pass


def location(root=None):
    from . import store
    root = Path(root or store.ROOT)
    logical = root / 'projects'
    return dict(path=str(logical.resolve()), available=logical.is_dir(), external=logical.is_symlink(), moving=MOVING.is_set())


def move(destination, job, root=None):
    from . import store
    root = Path(root or store.ROOT)
    logical = root / 'projects'
    source = logical.resolve(strict=True)
    target = Path(destination).expanduser().resolve()
    if target == source:
        result=location(root);job.update(state='done',progress=1,message='项目位置未改变',result=result);MOVING.clear();return result
    if target.is_relative_to(source) or source.is_relative_to(target):
        raise ValueError('新目录不能位于当前项目目录内，也不能是它的上级目录')
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError('请选择新的空文件夹，避免覆盖现有文件')
    if not target.parent.is_dir(): raise ValueError('目标文件夹的上级目录不存在')
    identifier = uuid.uuid4().hex
    staging = target.parent / ('.voicedock-transfer-' + identifier)
    backup = root / ('.projects-backup-' + identifier)
    files = [path for path in source.rglob('*') if path.is_file() and not path.is_symlink()]
    total = sum(path.stat().st_size for path in files) or 1
    copied = 0
    def check():
        if job.get('cancel'): raise _Cancelled('迁移已取消，原项目位置保持可用')
    def copy(original, output):
        nonlocal copied
        check()
        with open(original, 'rb') as source_file, open(output, 'wb') as target_file:
            while chunk := source_file.read(4 * 1024 * 1024):
                check(); target_file.write(chunk); copied += len(chunk)
                job.update(progress=min(0.8, copied / total * 0.8), message='正在复制并验证项目文件')
        shutil.copystat(original, output)
        return output
    try:
        shutil.copytree(source, staging, symlinks=True, copy_function=copy,
                        ignore=shutil.ignore_patterns('*-wal', '*-shm'))
        for original in source.rglob('*'):
            check()
            output = staging / original.relative_to(source)
            if original.is_symlink():
                resolved = original.resolve()
                output.unlink()
                link = os.path.relpath(staging / resolved.relative_to(source), output.parent) if resolved.is_relative_to(source) else str(resolved)
                output.symlink_to(link, target_is_directory=original.is_dir())
            elif original.is_file() and original.suffix == '.sqlite':
                with sqlite3.connect(f'file:{original}?mode=ro', uri=True) as src:
                    with sqlite3.connect(output) as dst:
                        src.backup(dst)
                        if dst.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                            raise ValueError('项目数据库校验失败，原目录未改变')
            elif original.is_file() and not original.name.endswith(('-wal', '-shm')):
                with original.open('rb') as a, output.open('rb') as b:
                    if hashlib.file_digest(a, 'sha256').digest() != hashlib.file_digest(b, 'sha256').digest():
                        raise ValueError('项目文件校验失败，原目录未改变')
        check()
        staging.replace(target)
        logical.replace(backup)
        try:
            logical.symlink_to(target, target_is_directory=True)
        except BaseException:
            backup.replace(logical)
            raise
        previous = str(backup.resolve())
        result = dict(location(root), backup_path=previous, verified_files=len(files))
        (root / ('project-migration-' + identifier + '.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2))
        job.update(state='done', progress=1, message='项目已迁移，旧副本保留用于恢复', result=result)
        return result
    except _Cancelled as error:
        raise InterruptedError(str(error)) from None
    finally:
        if staging.exists(): shutil.rmtree(staging)
        MOVING.clear()
