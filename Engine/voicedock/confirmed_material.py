"""User-confirmed original clips from outside the studio project, bound to one voice.

Both the Qwen and the Breeze adapter pin the digest of ``source-review.json``; adding
material there would silently disable an unrelated, already-validated adapter. New
material therefore lives in its own record, ``voices/<id>/confirmed-material.json``,
with an archived copy of every clip under ``voices/<id>/confirmed-material/``:

- every source carries the user's explicit confirmation and the SHA256 of its archived
  file, which is re-hashed whenever a dataset is prepared or validated;
- the Breeze dataset and adapter manifests pin the record digest (``material_sha256``),
  so a later correction (e.g. removing a clip) invalidates adapters trained on it;
- clips whose text duplicates the reference or a studio clip are never used, so the
  held-out validation split cannot leak.
Only Breeze training reads this record.
"""
import hashlib
import json
from pathlib import Path

RECORD = 'confirmed-material.json'
FOLDER = 'confirmed-material'
REQUIRED = dict(reviewed_by='user', target_role_confirmed=True, training_use_approved=True,
                approval_scope='voice_training_only')


def normalized_text(text):
    return ''.join(c.casefold() for c in text if c.isalnum())


def load(folder):
    path = Path(folder)/RECORD
    return json.loads(path.read_text()) if path.exists() else None


def digest(record):
    return hashlib.sha256(json.dumps(record, ensure_ascii=False, sort_keys=True).encode()).hexdigest() if record else None


def validate(record, folder, voice_id, reference_sha256, check_files=True):
    """Return the confirmed sources, or raise if anything does not match its confirmation."""
    if (not isinstance(record, dict) or record.get('schema') != 1 or record.get('voice_id') != voice_id
            or record.get('reference_sha256') != reference_sha256 or not isinstance(record.get('sources'), list)
            or not record['sources']):
        raise ValueError('人工确认的补充原声记录与当前音色不一致')
    root = (Path(folder)/FOLDER).resolve()
    seen_ids, seen_files = set(), set()
    for source in record['sources']:
        sha = source.get('sha256', '')
        file = (Path(folder)/str(source.get('audio', ''))).resolve()
        if (any(source.get(key) != value for key, value in REQUIRED.items())
                or not source.get('id') or source['id'] in seen_ids or file in seen_files
                or file.parent != root or len(sha) != 64 or any(c not in '0123456789abcdef' for c in sha)
                or not normalized_text(source.get('text') or '')
                or not 0.3 <= float(source.get('seconds', 0)) <= 12):
            raise ValueError('补充原声的人工确认或标签无效，需重新核对')
        if check_files and (not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != sha):
            raise ValueError('补充原声归档校验失败')
        seen_ids.add(source['id'])
        seen_files.add(file)
    return record['sources']


def pcm(folder, source):
    """The archived clip at 24 kHz mono float32 (polyphase resampling, no trimming)."""
    from math import gcd
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    wave, rate = sf.read(Path(folder)/source['audio'], dtype='float32')
    if wave.ndim == 2:
        wave = wave.mean(axis=1)
    factor = gcd(rate, 24000)
    return resample_poly(wave, 24000//factor, rate//factor).astype(np.float32)


def split(sources, blocked_texts=(), validation_fraction=.08, minimum_validation=4):
    """Deterministic held-out split; duplicate texts stay together; blocked texts are dropped."""
    blocked = {normalized_text(text) for text in blocked_texts}
    excluded, groups = {}, {}
    for source in sources:
        key = normalized_text(source['text'])
        if key in blocked:
            excluded[source['id']] = 'duplicate_text_of_reference_or_studio_clip'
            continue
        groups.setdefault(key, []).append(source)
    ordered = sorted(groups.values(), key=lambda group: hashlib.sha256(
        '|'.join(sorted(s['id'] for s in group)).encode()).digest())
    if len(ordered) < minimum_validation+1:
        raise ValueError('补充原声不足以划分独立验证')
    count = max(minimum_validation, round(len(ordered)*validation_fraction))
    validation = [s for group in ordered[:count] for s in group]
    training = [s for group in ordered[count:] for s in group]
    return training, validation, excluded
