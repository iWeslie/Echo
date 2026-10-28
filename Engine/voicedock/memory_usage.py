"""Bounded local numeric memory history for this application process tree."""
import ctypes
import contextlib
import functools
import json
import os
from pathlib import Path
import platform
import sys
import sqlite3
import threading
import time

MIB = 1048576
HISTORY_LIMIT = 8640  # At a 10 s interval, at most 24 hours.

_BACKGROUND_PROCESSES = {}
_BACKGROUND_LOCK = threading.Lock()
_cache_requested = None
_cache_applied = None
_cache_failures = 0


@functools.lru_cache(maxsize=1)
def _memory_kernel():
    lib = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
    lib.mach_host_self.argtypes = []
    lib.mach_host_self.restype = ctypes.c_uint32
    lib.host_statistics64.argtypes = [ctypes.c_uint32,ctypes.c_int,ctypes.POINTER(ctypes.c_int32),ctypes.POINTER(ctypes.c_uint32)]
    return lib, lib.mach_host_self()


def available_memory_mb():
    """Free + inactive pages, a conservative budget before cold model loads."""
    if sys.platform != 'darwin':
        return None
    try:
        lib, host = _memory_kernel()
        # HOST_VM_INFO64 starts with natural_t free/active/inactive/wired.
        # Supply more storage than the current ABI, and read only these fields.
        data = (ctypes.c_uint32 * 128)()
        count = ctypes.c_uint32(128)
        result = lib.host_statistics64(host,4,ctypes.cast(data,ctypes.POINTER(ctypes.c_int32)),ctypes.byref(count))
        if result != 0 or count.value < 4:
            return None
        return (data[0] + data[2]) * os.sysconf('SC_PAGE_SIZE') / MIB
    except (AttributeError,OSError,ValueError):
        return None


@functools.lru_cache(maxsize=1)
def _pressure_kernel():
    lib = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
    lib.sysctlbyname.argtypes = [ctypes.c_char_p,ctypes.c_void_p,ctypes.POINTER(ctypes.c_size_t),ctypes.c_void_p,ctypes.c_size_t]
    lib.sysctlbyname.restype = ctypes.c_int
    return lib


def system_memory_pressure_level():
    """Read-only dispatch flags (1/2/4); unknown must not mean recovered."""
    if sys.platform != 'darwin':
        return None
    try:
        value, size = ctypes.c_uint32(), ctypes.c_size_t(4)
        if _pressure_kernel().sysctlbyname(b'kern.memorystatus_vm_pressure_level',ctypes.byref(value),ctypes.byref(size),None,0):
            return None
        return value.value if size.value == 4 and value.value in (1,2,4) else None
    except (AttributeError,OSError,ValueError):
        return None


def track_background(pid, role):
    with _BACKGROUND_LOCK: _BACKGROUND_PROCESSES[pid]=role


def forget_background(pid):
    with _BACKGROUND_LOCK: _BACKGROUND_PROCESSES.pop(pid,None)


def background_processes():
    with _BACKGROUND_LOCK: return [(role,pid) for pid,role in _BACKGROUND_PROCESSES.items()]


class _Usage(ctypes.Structure):
    _fields_ = [('uuid', ctypes.c_ubyte * 16)] + [(key, ctypes.c_uint64) for key in
        'user system idle interrupts pageins wired resident footprint started exited child_user child_system child_idle child_interrupts child_pageins child_elapsed disk_read disk_write'.split()]

class _UsageV4(_Usage):
    _fields_ = [(key, ctypes.c_uint64) for key in 'qos_default qos_maintenance qos_background qos_utility qos_legacy qos_initiated qos_interactive billed_system serviced_system logical_writes lifetime_peak instructions cycles billed_energy serviced_energy interval_peak runnable_time'.split()]


def process_memory(pid):
    if platform.system() != 'Darwin' or not isinstance(pid, int) or pid <= 0:
        return None
    try:
        lib = ctypes.CDLL('/usr/lib/libproc.dylib')
        lib.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        info = _UsageV4()
        if lib.proc_pid_rusage(pid, 4, ctypes.byref(info)) != 0:
            info = _Usage()
            if lib.proc_pid_rusage(pid, 2, ctypes.byref(info)) != 0: return None
        return dict(pid=pid, footprint_mb=round(info.footprint/MIB, 2),
                    resident_mb=round(info.resident/MIB, 2), started=info.started,
                    pageins=int(info.pageins), disk_read_bytes=int(info.disk_read),
                    peak_mb=round(getattr(info,'lifetime_peak',info.footprint)/MIB,2))
    except (AttributeError, OSError):
        return None


def mlx_memory():
    mx = sys.modules.get('mlx.core')
    if mx is None: return dict(active_mb=0, cache_mb=0, peak_mb=0)
    return dict(cache_limit_mb=(_cache_applied or 0)/MIB,cache_policy_failures=_cache_failures,
                active_mb=round(mx.get_active_memory()/MIB, 2),
                cache_mb=round(mx.get_cache_memory()/MIB, 2),
                peak_mb=round(mx.get_peak_memory()/MIB, 2))


def plan_cache_budget(available, pressure):
    """Plan on the control loop; only the Metal owner applies allocator changes."""
    global _cache_requested
    if os.getenv('VOICEDOCK_CORRECTION_MODEL') is not None:
        limit = 128
    elif pressure == 1 and available is not None and available >= 10240:
        limit = 1280  # At most 1 GiB extra, never preallocate it.
    elif pressure == 1 and available is not None and available >= 8192 and _cache_requested == 1280*MIB:
        limit = 1280  # Hysteresis avoids oscillating at the admission threshold.
    else:
        limit = 256
    _cache_requested = limit*MIB
    return _cache_requested


def apply_cache_budget():
    global _cache_applied, _cache_failures
    limit = _cache_requested
    if limit is None or limit == _cache_applied:
        return
    try:
        import mlx.core as mx
        mx.set_cache_limit(limit)
        _cache_applied = limit
    except (AttributeError,ImportError,OSError,RuntimeError,ValueError):
        _cache_failures += 1  # Optional cache tuning must never discard speech.


def configure_cache():
    """Called on the Metal owner thread. Keep weights; adapt reusable buffers."""
    plan_cache_budget(available_memory_mb(),system_memory_pressure_level())
    apply_cache_budget()


def trim_cache():
    """Call after a completed utterance, never at every token or audio packet."""
    import gc
    gc.collect()
    mx = sys.modules.get('mlx.core')
    if mx is not None: mx.clear_cache()


class MemoryHistory:
    def __init__(self, path, limit=HISTORY_LIMIT):
        self.path, self.limit = Path(path), limit
        self.lock = threading.Lock()
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS samples(time REAL PRIMARY KEY,total_mb REAL NOT NULL,data TEXT NOT NULL)')
            self.prune(db)

    @contextlib.contextmanager
    def connect(self):
        db = sqlite3.connect(self.path,timeout=5)
        try:
            db.execute('PRAGMA journal_mode=WAL')
            with db: yield db
        finally: db.close()

    def prune(self,db):
        db.execute('DELETE FROM samples WHERE time < ?',(time.time()-86400,))
        db.execute('DELETE FROM samples WHERE time IN (SELECT time FROM samples ORDER BY time DESC LIMIT -1 OFFSET ?)',(self.limit,))

    def record(self, worker=None, loaded=(), activity='idle'):
        roles = [('engine', os.getpid())]
        parent = int(os.getenv('VOICEDOCK_PARENT_PID', '0'))
        if parent == os.getppid(): roles.insert(0, ('app', parent))
        if worker and worker.process and worker.process.returncode is None:
            roles.append(('correction', worker.process.pid))
        roles.extend(background_processes())
        processes = []
        for role, pid in roles:
            value = process_memory(pid)
            if value is not None: processes.append(dict(role=role, **value))
        loaded_names=list(loaded)
        if worker and worker.process and worker.process.returncode is None and getattr(worker,'model_id',None):
            loaded_names.append('correction/'+worker.model_id)
        point = dict(time=time.time(), total_mb=round(sum(p['footprint_mb'] for p in processes),2),
                     processes=processes, mlx=mlx_memory(), loaded_models=sorted(loaded_names), activity=activity)
        with self.lock:
            with self.connect() as db:
                db.execute('INSERT OR REPLACE INTO samples VALUES(?,?,?)',
                           (point['time'],point['total_mb'],json.dumps(point,separators=(',',':'))))
                self.prune(db)
        return point

    def summary(self, count=720):
        with self.lock, self.connect() as db:
            self.prune(db)
            points=[json.loads(row[0]) for row in db.execute('SELECT data FROM samples ORDER BY time DESC LIMIT ?',(max(1,min(count,self.limit)),))][::-1]
            peak=db.execute('SELECT MAX(total_mb) FROM samples').fetchone()[0] or 0
        return dict(current=points[-1] if points else None,
                    peak_mb=peak,points=points,retention_hours=24,interval_seconds=10)
