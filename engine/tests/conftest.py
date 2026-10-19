import os
import tempfile
import pytest

os.environ["VOICEDOCK_DATA"] = tempfile.mkdtemp(prefix="voicedock-tests-")
os.environ["VOICEDOCK_TOKEN"] = "test-token-private"


@pytest.fixture(autouse=True)
def isolated_system_pressure(monkeypatch):
    # Unit cases set their own policy conditions; live pressure is exercised
    # by the real-model probe, not inherited nondeterministically by tests.
    from voicedock import context_worker_client
    monkeypatch.setattr(context_worker_client,'system_memory_pressure_level',lambda:None)
