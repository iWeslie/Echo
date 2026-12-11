import os
import tempfile
import pytest

os.environ["ECHO_DATA"] = tempfile.mkdtemp(prefix="echo-tests-")
os.environ["ECHO_TOKEN"] = "test-token-private"
# The tests assert the Chinese source text; test_localization.py switches to English itself.
os.environ["ECHO_LANGUAGE"] = "zh-Hans"


@pytest.fixture(autouse=True)
def isolated_system_pressure(monkeypatch):
    # Unit cases set their own policy conditions; live pressure is exercised
    # by the real-model probe, not inherited nondeterministically by tests.
    from echo import context_worker_client, memory_usage
    monkeypatch.setattr(context_worker_client,'system_memory_pressure_level',lambda:None)
    monkeypatch.setattr(memory_usage,'_cache_requested',None)
    monkeypatch.setattr(memory_usage,'_cache_applied',None)
    monkeypatch.setattr(memory_usage,'_cache_failures',0)
