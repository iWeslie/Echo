import numpy as np
import pytest
import soundfile as sf


def test_added_reference_keeps_an_optional_label(tmp_path, monkeypatch):
    from voicedock import store, studio
    vid = 'label_voice'
    folder = store.ROOT / 'voices' / vid / 'ref'
    folder.mkdir(parents=True, exist_ok=True)
    store.save_voice(dict(id=vid, name='v', references=[dict(audio='ref/a.wav', text='参考', emotion='calm', duration_s=1)]))
    source = tmp_path / 'clean.wav'
    sf.write(source, np.zeros(24000, np.float32), 24000)
    monkeypatch.setattr(studio, 'probe', lambda path: {'format': {'duration': '1.0'}})
    monkeypatch.setattr(studio, 'run', lambda args: __import__('shutil').copyfile(source, args[-1]))
    voice = studio.add_reference(vid, dict(audio_path=str(source), text='参考', label='  新版 · 去噪  '))
    assert voice['references'][0].get('label') is None, 'the original keeps index 0 untouched'
    assert voice['references'][1]['label'] == '新版 · 去噪'
    voice = studio.add_reference(vid, dict(audio_path=str(source), text='参考'))
    assert 'label' not in voice['references'][2]
    with pytest.raises(ValueError):
        studio.add_reference(vid, dict(audio_path=str(source), text='参考', label='长' * 41))
