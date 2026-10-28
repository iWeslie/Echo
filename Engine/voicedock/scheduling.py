"""Finite QoS donation for speech work on the single Metal owner thread."""
import ctypes
import functools
import importlib
import sys
from .memory_usage import apply_cache_budget

_counts = dict(started=0, ended=0, unavailable=0, live_started=0, finish_started=0, finish_boosts=0)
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


class SpeechPriority:
    """Let short visual work lead while held; donate to in-flight stop work.

    Every override belongs to one call and is released on success, failure or
    cancellation drainage. This object is per recognition session, never a
    process-wide priority change or a permanent background boost.
    """
    def __init__(self, live_quality=0x19):
        import threading
        self._lock = threading.Lock()
        self._live_quality = live_quality
        self._finishing = False
        self._active = None

    def begin_finishing(self):
        with self._lock:
            if self._finishing:
                return
            self._finishing = True
            scope = self._active
            if scope is not None and scope['api'] is not None and scope['quality'] != 0x21:
                token = scope['api'].pthread_override_qos_class_start_np(scope['thread'], 0x21, 0)
                scope['boost'] = token
                _counts['started' if token else 'unavailable'] += 1
                if token: _counts['finish_boosts'] += 1

    def run(self, function, arguments):
        api = _api()
        with self._lock:
            if self._active is not None:
                raise RuntimeError('Speech priority calls must use the serial model owner')
            quality = 0x21 if self._finishing else self._live_quality
            thread = api.pthread_self() if api is not None else None
            token = api.pthread_override_qos_class_start_np(thread, quality, 0) if api else None
            scope = dict(api=api, thread=thread, token=token, boost=None, quality=quality)
            self._active = scope
            _counts['started' if token else 'unavailable'] += 1
            if token: _counts['finish_started' if self._finishing else 'live_started'] += 1
        try:
            apply_cache_budget()
            return function(*arguments)
        finally:
            with self._lock:
                self._active = None
                boost = scope['boost']
            for held in (boost, token):
                if held and api.pthread_override_qos_class_end_np(held) == 0:
                    _counts['ended'] += 1


def speech_call(function, arguments, priority=None):
    if priority is not None:
        return priority.run(function, arguments)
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


def current_thread_qos():
    """Read the owner's base service class; an override may be higher."""
    api = _api()
    if api is None:
        return None
    try:
        getter = api.pthread_get_qos_class_np
        getter.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_int)]
        getter.restype = ctypes.c_int
        quality = ctypes.c_uint32()
        relative = ctypes.c_int()
        if getter(api.pthread_self(), ctypes.byref(quality), ctypes.byref(relative)) != 0:
            return None
        return dict(base_class=quality.value, relative_priority=relative.value)
    except (AttributeError, OSError, ValueError):
        return None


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
        self.critical = False
        self.idle_asr = False
        self.idle_release_pending = False

    def maintain_idle_asr(self, keep):
        """Protect already loaded ASR only when the control loop admits it.

        No model is loaded and no GPU operation is submitted here. Warning or
        low headroom withdraws the reservation; in-flight speech finishes first.
        """
        previous = self.idle_asr
        self.idle_asr = bool(keep) and not self.critical
        if previous and not self.idle_asr:
            self.idle_release_pending = True
        if self.sessions:
            return
        if self.idle_asr:
            self.idle_release_pending = False
            if self.previous is None:
                self.acquire()
                self.release()
        elif self.idle_release_pending:
            self.restore_if_idle(self.generation)

    def acquire(self, preferred_mb=4096):
        self.sessions += 1
        self.generation += 1
        if self.previous is not None and preferred_mb*1048576 <= self.limit:
            return
        try:
            mx = _mlx()
            info = mx.device_info()
            # Only a process-local ceiling, not a preallocation or system tweak.
            # Recognition requests up to 4 GiB. Full TTS can request 6 GiB
            # with ASR still resident. Pin only existing allocations, with a
            # physical-RAM bound and a finite, shared idle lease.
            limit = min(min(preferred_mb,6144)*1048576,
                        info['memory_size']//(4 if preferred_mb>4096 else 6),
                        info['max_recommended_working_set_size'])
            if limit < 128*1048576:
                return
            if self.previous is None:
                self.previous = mx.set_wired_limit(limit)
            elif limit > self.limit:
                mx.set_wired_limit(limit)
            else:
                return
            self.limit = limit
        except (AttributeError, ImportError, OSError, RuntimeError, ValueError):
            self.unavailable += 1

    def release(self):
        if self.sessions <= 0:
            return None
        self.sessions -= 1
        if self.sessions == 0:
            self.generation += 1
            if self.critical or self.idle_release_pending:
                self.restore_if_idle(self.generation)
            return self.generation
        return None

    def set_critical(self, critical):
        self.critical = critical
        if critical:
            if self.idle_asr:
                self.idle_asr = False
                self.idle_release_pending = True
            self.restore_if_idle(self.generation)

    def restore_if_idle(self, generation):
        if self.sessions or self.generation != generation:
            return False
        if self.idle_asr and not self.critical:
            return False
        if self.previous is not None:
            try:
                _mlx().set_wired_limit(self.previous)
            except (AttributeError, ImportError, OSError, RuntimeError, ValueError):
                self.unavailable += 1
                return False
            self.previous = None
            self.limit = 0
            self.restorations += 1
        self.idle_release_pending = False
        return True

    def metrics(self):
        return dict(sessions=self.sessions, wired_budget_mb=self.limit/1048576,
                    restorations=self.restorations, unavailable=self.unavailable)
