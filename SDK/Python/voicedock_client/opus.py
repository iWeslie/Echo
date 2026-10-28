"""Thin libopus C API binding. Each WebSocket packet carries one 20 ms Opus frame."""

import ctypes as C
import ctypes.util
import os
from pathlib import Path


def library():
    candidates = [os.getenv("VOICEDOCK_OPUS"), ctypes.util.find_library("opus"),
                  "/opt/homebrew/lib/libopus.0.dylib", "/usr/local/lib/libopus.0.dylib", "libopus.so.0"]
    for path in candidates:
        if not path:
            continue
        try:
            lib = C.CDLL(path)
            break
        except OSError:
            continue
    else:
        raise RuntimeError("Opus 编码需要 libopus；请安装 libopus 或使用 PCM16")
    lib.opus_encoder_create.argtypes = [C.c_int32, C.c_int, C.c_int, C.POINTER(C.c_int)]
    lib.opus_encoder_create.restype = C.c_void_p
    lib.opus_decoder_create.argtypes = [C.c_int32, C.c_int, C.POINTER(C.c_int)]
    lib.opus_decoder_create.restype = C.c_void_p
    lib.opus_encode.argtypes = [C.c_void_p, C.POINTER(C.c_int16), C.c_int, C.c_void_p, C.c_int32]
    lib.opus_encode.restype = C.c_int32
    lib.opus_decode.argtypes = [C.c_void_p, C.c_void_p, C.c_int32, C.POINTER(C.c_int16), C.c_int, C.c_int]
    lib.opus_decode.restype = C.c_int
    lib.opus_encoder_destroy.argtypes = [C.c_void_p]
    lib.opus_decoder_destroy.argtypes = [C.c_void_p]
    return lib


class OpusCodec:
    def __init__(self, rate, encode=False):
        if rate not in [16000, 24000]:
            raise ValueError("VoiceDock Opus 支持 16kHz 输入和 24kHz 输出")
        self.state = None
        self.lib, self.rate, self.encoding = library(), rate, encode
        error = C.c_int()
        if encode:
            self.state = self.lib.opus_encoder_create(rate, 1, 2049, C.byref(error))
        else:
            self.state = self.lib.opus_decoder_create(rate, 1, C.byref(error))
        if error.value or not self.state:
            raise RuntimeError(f"无法初始化 Opus：{error.value}")

    def process(self, data):
        samples = self.rate//50
        if self.encoding:
            if len(data) != samples*2:
                raise ValueError("Opus 编码帧必须恰好为 20ms PCM16")
            pcm = (C.c_int16*samples).from_buffer_copy(data)
            output = C.create_string_buffer(4000)
            size = self.lib.opus_encode(self.state, pcm, samples, output, 4000)
            if size < 0:
                raise ValueError(f"Opus 编码失败：{size}")
            return output.raw[:size]
        if not 1 <= len(data) <= 4000:
            raise ValueError("无效 Opus 数据包")
        output = (C.c_int16*samples)()
        source = C.create_string_buffer(data)
        count = self.lib.opus_decode(self.state, source, len(data), output, samples, 0)
        if count != samples:
            raise ValueError(f"Opus 数据包必须为 20ms：{count}")
        return bytes(output)

    def close(self):
        if self.state:
            if self.encoding:
                self.lib.opus_encoder_destroy(self.state)
            else:
                self.lib.opus_decoder_destroy(self.state)
            self.state = None

    def __del__(self):
        self.close()

