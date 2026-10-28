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
        memory_path=store.ROOT/'logs/memory-history.sqlite'
        if memory_path.exists():
            from .memory_usage import MemoryHistory
            archive.writestr('memory-history.json',json.dumps(MemoryHistory(memory_path).summary(8640)))
        for file in (store.ROOT/"logs").glob("*.log"):
            text = file.read_text(errors="replace")[-100000:]
            text = re.sub(r"(?i)(bearer |api[_-]?key[=: ]+|token[=: ]+)[^\s,\"}]+",r"\1[REDACTED]",text)
            text = re.sub(r"\b(?:sk-|hf_)[A-Za-z0-9_-]{12,}","[REDACTED]",text)
            archive.writestr("logs/"+file.name,text)
    return path


def check(models,jid,load_models=True):
    import shutil
    import subprocess
    import time
    from .models import EXECUTOR,INTERACTIVE
    from . import studio
    from .opus import OpusCodec
    job=studio.JOBS[jid];results=[]
    def add(name,status,detail):
        results.append(dict(name=name,status=status,detail=detail))
        job.update(message=name,results=results,progress=min(0.95,len(results)/8))
    def wait():
        while INTERACTIVE.is_set():
            if job.get('cancel'): raise InterruptedError('自检已暂停')
            job['message']='等待当前语音任务结束';time.sleep(0.15)
        if job.get('cancel'): raise InterruptedError('自检已暂停')
    add('本地引擎','passed','本机服务运行中，所有管理接口需要独立鉴权。')
    for name,path in [('音频处理工具',studio.FFMPEG),('素材探测工具',studio.FFPROBE)]:
        wait()
        try:
            subprocess.run([path,'-version'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
            add(name,'passed','内置工具可运行。')
        except (OSError,subprocess.SubprocessError): add(name,'failed','工具不可运行，请重新安装应用。')
    try:
        encoder=OpusCodec(16000,encode=True);decoder=OpusCodec(16000)
        try:
            if len(decoder.process(encoder.process(b'\0'*640)))!=640: raise ValueError()
        finally: encoder.close();decoder.close()
        add('Opus 音频','passed','编码与解码回环正常。')
    except Exception: add('Opus 音频','failed','音频编解码库不可用，请重新安装应用。')
    loaded_before=set(models.loaded)
    try:
        for mid in [models.active_asr,models.active_tts,models.active_llm,'vad']:
            wait()
            entry=next(item for item in models.catalog() if item['id']==mid)
            if entry['state'] in ['missing','error']:
                add(entry['name'],'pending','请在模型设置中下载或修复。');continue
            if not load_models:
                add(entry['name'],'pending','已安装，本次未执行模型加载。');continue
            try:
                EXECUTOR.submit(models.load,mid).result()
                add(entry['name'],'passed','模型实际加载成功。')
            except Exception: add(entry['name'],'failed','模型无法加载，请重新下载已验证版本。')
    finally:
        if not INTERACTIVE.is_set():
            for mid in list(models.loaded):
                if mid not in loaded_before: EXECUTOR.submit(models.unload,mid).result()
    job.update(state='done',progress=1,message='自检完成',results=results,result=dict(checks=results,passed=all(item['status']=='passed' for item in results)))
