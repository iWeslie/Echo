import hashlib
import json
import numpy as np
import pytest
import soundfile as sf
from voicedock import confirmed_material as cm


def make(folder, count=12, rate=44100):
    archive = folder/cm.FOLDER
    archive.mkdir(parents=True)
    sources = []
    for index in range(count):
        path = archive/f'clip{index}.wav'
        sf.write(path, np.sin(np.arange(rate)*(index+1)/50).astype(np.float32)*.1, rate)
        sources.append(dict(id=f'station:{index}', audio=f'{cm.FOLDER}/clip{index}.wav', text=f'第{index}句话，内容不同。',
                            seconds=1.0, sha256=hashlib.sha256(path.read_bytes()).hexdigest(), **cm.REQUIRED))
    record = dict(schema=1, voice_id='voice_x', reference_sha256='r'*64, sources=sources)
    (folder/cm.RECORD).write_text(json.dumps(record, ensure_ascii=False))
    return record


def test_valid_record_round_trips_and_resamples_without_trimming(tmp_path):
    record = make(tmp_path)
    assert cm.load(tmp_path) == record
    assert len(cm.validate(record, tmp_path, 'voice_x', 'r'*64)) == 12
    wave = cm.pcm(tmp_path, record['sources'][0])
    assert wave.dtype == np.float32 and len(wave) == 24000


@pytest.mark.parametrize('change', [
    lambda r: r.update(voice_id='other'),
    lambda r: r.update(reference_sha256='s'*64),
    lambda r: r['sources'][0].update(reviewed_by='auto'),
    lambda r: r['sources'][0].update(target_role_confirmed=False),
    lambda r: r['sources'][0].update(training_use_approved=False),
    lambda r: r['sources'][0].update(approval_scope='anything'),
    lambda r: r['sources'][0].update(audio='../outside.wav'),
    lambda r: r['sources'][1].update(id='station:0'),
    lambda r: r['sources'][0].update(text='，。'),
    lambda r: r['sources'][0].update(seconds=30),
    lambda r: r['sources'][0].update(sha256='0'*64),
])
def test_any_unconfirmed_or_altered_source_is_rejected(tmp_path, change):
    record = make(tmp_path)
    change(record)
    with pytest.raises(ValueError):
        cm.validate(record, tmp_path, 'voice_x', 'r'*64)


def test_edited_audio_fails_its_confirmed_hash(tmp_path):
    record = make(tmp_path)
    sf.write(tmp_path/cm.FOLDER/'clip3.wav', np.zeros(44100, dtype=np.float32), 44100)
    with pytest.raises(ValueError, match='校验'):
        cm.validate(record, tmp_path, 'voice_x', 'r'*64)


def test_split_is_deterministic_keeps_duplicates_together_and_drops_blocked_texts(tmp_path):
    sources = make(tmp_path, count=30)['sources']
    sources[5]['text'] = sources[6]['text']
    first = cm.split(sources, blocked_texts=[sources[0]['text'].replace('，', '')])
    again = cm.split(list(reversed(sources)), blocked_texts=[sources[0]['text']])
    ids = lambda part: sorted(s['id'] for s in part)
    assert ids(first[0]) == ids(again[0]) and ids(first[1]) == ids(again[1])
    assert first[2] == {'station:0': 'duplicate_text_of_reference_or_studio_clip'}
    training, validation = ids(first[0]), ids(first[1])
    assert not set(training) & set(validation) and len(validation) >= 4
    assert ({'station:5', 'station:6'} <= set(training)) or ({'station:5', 'station:6'} <= set(validation))


def test_digest_changes_with_any_correction(tmp_path):
    record = make(tmp_path)
    before = cm.digest(record)
    record['sources'].pop()
    assert cm.digest(record) != before and cm.digest(None) is None


def test_breeze_adapter_bound_to_material_is_refused_after_the_record_changes():
    """An adapter trained on a material version must not survive a later correction."""
    from voicedock import breeze_lora, store
    from voicedock.breeze_options import MODEL_ID, REVISION, ACTIVATION_POLICY
    folder = store.ROOT/'voices'/'voice_x'
    (folder/'ref').mkdir(parents=True)
    (folder/'ref/calm.wav').write_bytes(b'reference')
    record = make(folder)
    weights = b'weights'
    digest = hashlib.sha256(weights).hexdigest()
    adapter = folder/'breeze/adapters'/digest
    adapter.mkdir(parents=True)
    (adapter/'adapter.safetensors').write_bytes(weights)
    manifest = dict(model=MODEL_ID, revision=REVISION, activation_policy=ACTIVATION_POLICY, voice_id='voice_x',
                    lora=breeze_lora.RECIPE, reference_sha256=hashlib.sha256(b'reference').hexdigest(),
                    reference_text='参考', source_review_sha256=None, adapter_sha256=digest,
                    validation_improved=True, frozen_bases_unchanged=True, reference_unchanged=True,
                    codebooks=16, validation_clips=4, material_sha256=cm.digest(record))
    (adapter/'manifest.json').write_text(json.dumps(manifest))
    store.save_voice(dict(id='voice_x', name='x', references=[dict(audio='ref/calm.wav', text='参考')],
                          breeze_fine_tune=dict(enabled=True, sha256=digest)))
    assert breeze_lora.configuration(folder/'ref/calm.wav', '参考')['sha256'] == digest
    record['sources'].pop()
    (folder/cm.RECORD).write_text(json.dumps(record, ensure_ascii=False))
    with pytest.raises(ValueError, match='重新训练'):
        breeze_lora.configuration(folder/'ref/calm.wav', '参考')
