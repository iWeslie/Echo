"""Finite QoS donation for speech work on the single Metal owner thread."""
import ctypes
import functools
import importlib
import sys
from .memory_usage import apply_cache_budget

_counts = dict(started=0, ended=0, unavailable=0)
SPEECH_RESIDENCY_IDLE_SECONDS = 45


@functools.lru_cache(maxsize=1)
def _api():
    if sys.platform != 'darwin':
        return None
    try:
        library = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
        library.pthread_self.argtypes = []
        library.pthread_self.restype = ctypes.c_void_p
        library.pthread_override_qos_class_start_np.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int]
        library.pthread_override_qos_class_start_np.restype = ctypes.c_void_p
        library.pthread_override_qos_class_end_np.argtypes = [ctypes.c_void_p]
        library.pthread_override_qos_class_end_np.restype = ctypes.c_int
        return library
    except (AttributeError, OSError):
        return None


def speech_call(function, arguments):
    api = _api()
    token = api.pthread_override_qos_class_start_np(api.pthread_self(), 0x21, 0) if api else None
    _counts['started' if token else 'unavailable'] += 1
    try:
        apply_cache_budget()
        return function(*arguments)
    finally:
        if token and api.pthread_override_qos_class_end_np(token) == 0:
            _counts['ended'] += 1


def metrics():
    return dict(_counts)


def _mlx():
    return importlib.import_module('mlx.core')


class SpeechResidency:
    """Metal-owner-thread state. A stale idle timer cannot unpin a new hold."""
    def __init__(self):
        self.sessions = 0
        self.generation = 0
        self.previous = None
        self.limit = 0
        self.restorations = 0
        self.unavailable = 0

    def acquire(self):
        self.sessions += 1
        self.generation += 1
        if self.previous is not None or self.sessions > 1:
            return
        try:
            mx = _mlx()
            info = mx.device_info()
            # Only a process-local ceiling, not a preallocation or system tweak.
            # Reserve no more than 1/8 of physical RAM or 3 GiB.
            limit = min(3072*1048576, info['memory_size']//8,
                        info['max_recommended_working_set_size'])
            if limit < 128*1048576:
                return
            self.previous = mx.set_wired_limit(limit)
            self.limit = limit
        except (AttributeError, ImportError, OSError, RuntimeError, ValueError):
            self.unavailable += 1

    def release(self):
        if self.sessions <= 0:
            return None
        self.sessions -= 1
        if self.sessions == 0:
            self.generation += 1
            return self.generation
        return None

    def restore_if_idle(self, generation):
        if self.sessions or self.generation != generation:
            return False
        if self.previous is not None:
            _mlx().set_wired_limit(self.previous)
            self.previous = None
            self.limit = 0
            self.restorations += 1
        return True

    def metrics(self):
        return dict(sessions=self.sessions, wired_budget_mb=self.limit/1048576,
                    restorations=self.restorations, unavailable=self.unavailable)
