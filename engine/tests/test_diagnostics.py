from types import SimpleNamespace
import pytest
from voicedock import diagnostics, studio
from voicedock.models import INTERACTIVE


def test_self_test_loads_real_checks_and_releases_only_new_models(monkeypatch):
    """Model adapters are injected; ffmpeg/ffprobe and the codec run for real."""
    loaded = {'asr': object()}
    calls = []
    def load(mid): calls.append(('load', mid)); loaded[mid] = object()
    def unload(mid): calls.append(('unload', mid)); loaded.pop(mid)
    adapter = SimpleNamespace(loaded=loaded, active_asr='asr', active_tts='tts', active_llm='llm',
        catalog=lambda: [dict(id=mid, name=mid, state='installed') for mid in ['asr', 'tts', 'llm', 'vad']],
        load=load, unload=unload)
    studio.JOBS['self-test-fixture'] = dict(cancel=False)
    try:
        diagnostics.check(adapter, 'self-test-fixture')
        result = studio.JOBS['self-test-fixture']
        assert result['state'] == 'done' and result['progress'] == 1
        assert result['result']['passed'] is True
        assert len(result['results']) == 8
        assert set(loaded) == {'asr'}
        assert ('unload', 'asr') not in calls
    finally: studio.JOBS.pop('self-test-fixture')


def test_self_test_cancel_waiting_for_voice_leaves_models_untouched():
    studio.JOBS['self-test-cancel'] = dict(cancel=True)
    INTERACTIVE.set()
    try:
        with pytest.raises(InterruptedError): diagnostics.check(SimpleNamespace(), 'self-test-cancel')
    finally:
        INTERACTIVE.clear(); studio.JOBS.pop('self-test-cancel')
