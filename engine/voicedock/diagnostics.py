"""Local diagnostics omit secrets, recordings, reference audio and dictation text."""
import ctypes
import importlib.metadata
import json
import platform
import re
import zipfile
from . import store


def resident_mb(fallback):
    if platform.system() != "Darwin": return fallback
    try:
        lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        task = ctypes.c_uint32.in_dll(lib,"mach_task_self_").value
        lib.task_info.argtypes = [ctypes.c_uint32,ctypes.c_uint32,ctypes.c_void_p,ctypes.POINTER(ctypes.c_uint32)]
        data = (ctypes.c_uint64*32)()
        count = ctypes.c_uint32(64)
        if lib.task_info(task,20,data,ctypes.byref(count)) == 0:
            return round(data[1]/1048576,1)
    except (AttributeError,OSError): pass
    return fallback


def report(models):
    versions = {}
    for package in ["mlx","mlx-lm","mlx-audio","mlx-qwen3-asr","onnxruntime","fastapi"]:
        try: versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError: versions[package] = "missing"
    return dict(platform=platform.platform(),architecture=platform.machine(),python=platform.python_version(),
                packages=versions,models=models.catalog(),deployment="local",cloud_inference=False,
                audio_upload=False,remote_training=False)


def export(models):
    path = store.ROOT/"exports"/(store.uid("diagnostics")+".zip")
    with zipfile.ZipFile(path,"w",zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("diagnostics.json",json.dumps(report(models),ensure_ascii=False,indent=2))
        for file in (store.ROOT/"logs").glob("*.log"):
            text = file.read_text(errors="replace")[-100000:]
            text = re.sub(r"(?i)(bearer |api[_-]?key[=: ]+|token[=: ]+)[^\s,\"}]+",r"\1[REDACTED]",text)
            text = re.sub(r"\b(?:sk-|hf_)[A-Za-z0-9_-]{12,}","[REDACTED]",text)
            archive.writestr("logs/"+file.name,text)
    return path
