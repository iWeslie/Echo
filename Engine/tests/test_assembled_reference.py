import hashlib
import json

import numpy as np
import pytest
import soundfile as sf


def _clip(path, seconds, seed):
    rng = np.random.default_rng(seed)
    t = np.arange(round(seconds*24000))/24000
    wave = (.2*np.sin(2*np.pi*(180+40*seed)*t)+.02*rng.standard_normal(len(t))).astype(np.float32)
    sf.write(path, wave, 24000, subtype='FLOAT')
    return wave


def _voice(tmp_name, texts=('第一句。', '第二句。'), gap=.4):
    from voicedock import store, confirmed_material
    vid = 'assembled_' + tmp_name
    folder = store.ROOT/'voices'/vid
    (folder/'ref').mkdir(parents=True, exist_ok=True)
    (folder/confirmed_material.FOLDER).mkdir(exist_ok=True)
    sources, pieces = [], []
    for i, text in enumerate(texts):
        rel = f'{confirmed_material.FOLDER}/c{i}.wav'
        wave = _clip(folder/rel, 1.2+i*.3, i)
        sources.append(dict(id=f'station167:s000{i}', audio=rel, text=text, seconds=len(wave)/24000,
                            sha256=hashlib.sha256((folder/rel).read_bytes()).hexdigest(), **confirmed_material.REQUIRED))
        piece = wave*(.5+i)  # level changes keep correlation
        piece[:120] *= np.linspace(0, 1, 120)
        pieces += ([np.zeros(round(gap*24000), np.float32)] if i else []) + [piece]
    sf.write(folder/'ref/r.wav', np.concatenate(pieces), 24000, subtype='PCM_16')
    digest = hashlib.sha256((folder/'ref/r.wav').read_bytes()).hexdigest()
    (folder/confirmed_material.RECORD).write_text(json.dumps(dict(schema=1, voice_id=vid, reference_sha256=digest,
                                                                  sources=sources), ensure_ascii=False))
    voice = dict(id=vid, name=vid, references=[dict(audio='ref/r.wav', text=''.join(texts), emotion='calm', duration_s=3,
        sources=dict(gap_s=gap, clips=[dict(file=f's000{i}.wav', text=t, material_id=f'station167:s000{i}')
                                       for i, t in enumerate(texts)]))])
    store.save_voice(voice)
    return voice, folder


def test_assembled_reference_is_proven_piece_by_piece():
    from voicedock import assembled_reference
    voice, folder = _voice('ok')
    assert assembled_reference.declared(voice)
    result = assembled_reference.binding(voice, folder)
    assert result['material_ids'] == ['station167:s0000', 'station167:s0001']
    assert result['reference_correlation'] > .999
    assert result['texts'] == ['第一句。', '第二句。']


def test_assembled_reference_rejects_wrong_gap_text_or_audio():
    from voicedock import assembled_reference
    voice, folder = _voice('gap')
    voice['references'][0]['sources']['gap_s'] = .3
    with pytest.raises(ValueError):
        assembled_reference.binding(voice, folder)
    voice, folder = _voice('text')
    voice['references'][0]['text'] = '别的话。'
    with pytest.raises(ValueError):
        assembled_reference.binding(voice, folder)
    voice, folder = _voice('audio')
    wave, rate = sf.read(folder/'ref/r.wav', dtype='float32')
    wave[2000:9000] = 0
    sf.write(folder/'ref/r.wav', wave, rate, subtype='PCM_16')
    with pytest.raises(ValueError):  # material record is bound to the original SHA256
        assembled_reference.binding(voice, folder)


def test_split_without_anchor_needs_the_users_confirmations():
    from voicedock.voice_training_data import split_reviewed
    rows = [dict(id=f'c{i}', media_id='m', start_ms=i*10000, end_ms=i*10000+2000, text=f'句子{i}', status='accepted',
                 deleted=0, speaker_cluster='m:speaker_1' if i % 2 else 'm:speaker_2') for i in range(8)]
    with pytest.raises(ValueError):
        split_reviewed(rows, None)
    confirmed = [dict(id=r['id'], media_id='m', start_ms=r['start_ms'], end_ms=r['end_ms'], text=r['text'], sha256='a'*64,
                      reviewed_by='user', target_role_confirmed=True, training_use_approved=True) for r in rows[:6]]
    training, validation, excluded = split_reviewed(rows, None, confirmed_sources=confirmed)
    used = {r['id'] for r in training+validation}
    assert used == {f'c{i}' for i in range(6)}, 'both speaker clusters admitted only through confirmation'
    assert excluded == {'c6': 'target_role_not_human_confirmed', 'c7': 'target_role_not_human_confirmed'}
