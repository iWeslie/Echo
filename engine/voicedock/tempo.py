"""Streaming WSOLA time stretch via bundled ffmpeg; pitch is preserved."""

import os
import shutil
import subprocess
import threading
import numpy as np


class StreamingTempo:
    def __init__(self, speed, output, cancelled):
        if not 0.5 <= speed <= 2:
            raise ValueError("语速须在 0.5–2 倍之间")
        self.output, self.cancelled, self.error = output, cancelled, None
        ffmpeg = os.getenv("VOICEDOCK_FFMPEG") or shutil.which("ffmpeg")
        self.process = subprocess.Popen([
            ffmpeg, "-v", "error", "-probesize", "32", "-analyzeduration", "0",
            "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "pipe:0",
            "-af", f"atempo={speed}", "-f", "s16le", "-ar", "24000", "-ac", "1",
            "-flush_packets", "1", "pipe:1",
        ], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        self.reader = threading.Thread(target=self.read, name="voicedock-tempo", daemon=True)
        self.reader.start()

    def read(self):
        pending = b""
        try:
            while not self.cancelled.is_set():
                packet = self.process.stdout.read(4800)
                if not packet:
                    break
                pending += packet
                size = len(pending)//2*2
                if size:
                    self.output(np.frombuffer(pending[:size], dtype="<i2").astype(np.float32)/32768, 24000)
                    pending = pending[size:]
        except Exception as e:
            self.error = e

    def feed(self, audio, rate):
        if rate != 24000:
            raise ValueError("语速处理需要 24kHz 单声道")
        if not self.cancelled.is_set():
            self.process.stdin.write((np.clip(audio,-1,1)*32767).astype("<i2").tobytes())

    def close(self):
        self.process.stdin.close()
        if self.cancelled.is_set():
            self.process.terminate()
        self.reader.join(timeout=10)
        if self.reader.is_alive():
            self.process.kill()
            self.reader.join(timeout=2)
            raise RuntimeError("语速处理未及时结束")
        code = self.process.wait(timeout=5)
        if code and not self.cancelled.is_set():
            raise RuntimeError(self.process.stderr.read().decode(errors="replace")[-500:])
        if self.error:
            raise self.error
