import os
import tempfile

os.environ["VOICEDOCK_DATA"] = tempfile.mkdtemp(prefix="voicedock-tests-")
os.environ["VOICEDOCK_TOKEN"] = "test-token-private"
