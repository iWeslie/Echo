import pytest
from voicedock import asr, memory_usage, scheduling, server


@pytest.fixture
def resident_asr(monkeypatch):
    class MLX:
        limit = 17
        calls = []
        def device_info(self):
            return dict(memory_size=24*1024**3, max_recommended_working_set_size=18*1024**3)
        def set_wired_limit(self, value):
            old = self.limit
            self.limit = value
            self.calls.append(value)
            return old
    mx = MLX()
    lease = scheduling.SpeechResidency()
    monkeypatch.setattr(scheduling, '_mlx', lambda: mx)
    monkeypatch.setattr(asr, 'speech_memory', lease)
    monkeypatch.setattr(server.models, 'active_asr', 'asr-standard')
    monkeypatch.setattr(server.models, 'loaded', {'asr-standard': object(), 'vad': object()})
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: 8192)
    monkeypatch.setattr(memory_usage, 'system_memory_pressure_level', lambda: 1)
    return lease, mx


def test_idle_recognition_does_not_lose_residency_after_finite_hold_timer(resident_asr):
    lease, mx = resident_asr
    assert server.maintain_asr_residency()['retained']
    assert lease.sessions == 0 and mx.limit == 4*1024**3
    assert not lease.restore_if_idle(lease.generation)
    for _ in range(4):
        assert server.maintain_asr_residency()['retained']
    assert len(mx.calls) == 1, 'No repeated GPU work or allocation while idle'


@pytest.mark.parametrize('pressure', [None, 2, 4])
def test_warning_critical_and_unknown_pressure_withdraw_idle_reservation(monkeypatch, resident_asr, pressure):
    lease, mx = resident_asr
    server.maintain_asr_residency()
    monkeypatch.setattr(memory_usage, 'system_memory_pressure_level', lambda: pressure)
    assert not server.maintain_asr_residency()['retained']
    assert mx.limit == 17 and lease.previous is None


def test_hysteresis_and_low_headroom_release_without_unloading_weights(monkeypatch, resident_asr):
    lease, mx = resident_asr
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: 5000)
    assert not server.maintain_asr_residency()['retained'] and mx.limit == 17
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: 7000)
    assert server.maintain_asr_residency()['retained']
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: 5000)
    assert server.maintain_asr_residency()['retained']
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: 3000)
    assert not server.maintain_asr_residency()['retained'] and mx.limit == 17
    assert set(server.models.loaded) == {'asr-standard', 'vad'}


def test_idle_reservation_does_not_keep_tts_or_analysis_models(monkeypatch, resident_asr):
    lease, mx = resident_asr
    server.maintain_asr_residency()
    monkeypatch.setitem(server.models.loaded, 'tts-quality', object())
    assert not server.maintain_asr_residency()['retained'] and mx.limit == 17


def test_pressure_release_waits_for_active_dictation_to_finish(monkeypatch, resident_asr):
    lease, mx = resident_asr
    server.maintain_asr_residency()
    lease.acquire()
    monkeypatch.setattr(memory_usage, 'system_memory_pressure_level', lambda: 2)
    assert not server.maintain_asr_residency()['retained']
    assert mx.limit == 4*1024**3
    lease.release()
    assert mx.limit == 17 and lease.sessions == 0


def test_critical_event_cannot_be_overridden_by_idle_admission(resident_asr):
    lease, mx = resident_asr
    server.maintain_asr_residency()
    lease.set_critical(True)
    assert mx.limit == 17
    assert not server.maintain_asr_residency()['retained']
    lease.set_critical(False)
    assert server.maintain_asr_residency()['retained']
