"""Silent, separate-process acceptance of the installed helper's real socket path."""
import argparse
import asyncio
import contextlib
import json
import os
from pathlib import Path
import sys
import time


async def run(args):
    import httpx
    from websockets.asyncio.client import connect
    args.output.mkdir(parents=True, exist_ok=False)
    resources = args.app / 'Contents/Resources'
    engine=Path(__file__).resolve().parents[1]/'Engine' if args.source else resources/'Engine'
    sys.path.insert(0,str(engine))
    from voicedock.memory_usage import process_memory
    env = dict(os.environ, PYTHONUNBUFFERED='1', PYTHONDONTWRITEBYTECODE='1',
        VOICEDOCK_PARENT_PID=str(os.getpid()),
        PYTHONPATH=str(resources/'PythonPackages')+':'+str(engine),
        HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    if args.no_torch:
        env['USE_TORCH'] = '0'
    else:
        env.pop('USE_TORCH', None)
    # Only package names and code locations are recorded; never handshake tokens.
    code = """import sys, traceback, pathlib, runpy
class TraceTorch:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'torch':
            pathlib.Path(sys.argv[1]).write_text(''.join(traceback.format_stack()))
        return None
sys.meta_path.insert(0,TraceTorch())
sys.argv=['voicedock']
runpy.run_module('voicedock',run_name='__main__')
"""
    # Keep the trace destination out of the module's argument parser.
    code = code.replace('sys.argv[1]', repr(str(args.output.resolve()/'torch-import.txt')))
    if args.foreground_startup:
        # Disposable child only: test GPU-context creation under a foreground
        # role, distinct from changing a role after Metal has initialized.
        probe = '''import ctypes,json
lib=ctypes.CDLL('/usr/lib/libSystem.B.dylib')
task=ctypes.c_uint32.in_dll(lib,'mach_task_self_').value
getter=lib.task_policy_get
getter.argtypes=[ctypes.c_uint32,ctypes.c_uint32,ctypes.POINTER(ctypes.c_int),ctypes.POINTER(ctypes.c_uint32),ctypes.POINTER(ctypes.c_int)]
setter=lib.task_policy_set
setter.argtypes=[ctypes.c_uint32,ctypes.c_uint32,ctypes.POINTER(ctypes.c_int),ctypes.c_uint32]
role,count,default=ctypes.c_int(),ctypes.c_uint32(1),ctypes.c_int()
getter(task,1,ctypes.byref(role),ctypes.byref(count),ctypes.byref(default))
before=role.value
desired=ctypes.c_int(1)
changed=setter(task,1,ctypes.byref(desired),1)
quality=lib.pthread_set_qos_class_self_np(0x21,0)
getter(task,1,ctypes.byref(role),ctypes.byref(count),ctypes.byref(default))
pathlib.Path(ROLE_OUTPUT).write_text(json.dumps(dict(before_mlx='mlx.core' not in sys.modules,role_before=before,role_during=role.value,setter_result=changed,qos_result=quality)))
'''.replace('ROLE_OUTPUT',repr(str((args.output/'startup-role.json').resolve())))
        code=code.replace("sys.argv=['voicedock']",probe+"sys.argv=['voicedock']")
    if args.legacy_contexts:
        # Probe-only control in a disposable source helper. Never patch the
        # installed application or expose this as an end-user speech option.
        control = '''from voicedock.breeze_stream import BreezeStream
def legacy_contexts(self, guided):
    self.prefill_entry_limit=4
    self.prefill_byte_limit=64*1048576
    self._trim_prefills()
    return 2
BreezeStream._plan_prefills=legacy_contexts
'''
        code = code.replace("sys.argv=['voicedock']", control+"sys.argv=['voicedock']")
    with (args.output/'engine-stderr.log').open('wb') as stderr:
        command = [str(resources/'Runtime/bin/python3.12'), '-c', code]
        if args.launcher:
            env.pop('VOICEDOCK_PARENT_PID', None)
            command = [str(args.launcher.resolve()), command[0], str(resources/'Engine'), args.qos]+command[1:]
        process = await asyncio.create_subprocess_exec(*command, env=env, cwd=engine,
            stdin=asyncio.subprocess.PIPE if args.launcher else None,
            stdout=asyncio.subprocess.PIPE, stderr=stderr)
        try:
            hello = json.loads(await asyncio.wait_for(process.stdout.readline(), 30))
            port, token = hello['port'], hello['token']
            headers = {'Authorization':'Bearer '+token}
            url = f'http://127.0.0.1:{port}'
            async with httpx.AsyncClient(headers=headers, timeout=180) as client:
                for _ in range(100):
                    try:
                        response = await client.get(url+'/v1/health')
                        response.raise_for_status()
                        break
                    except (httpx.HTTPError, OSError):
                        await asyncio.sleep(.1)
                if args.asr_first:
                    response = await client.post(url+'/v1/asr/prepare', json={'contextual_revision':False})
                    response.raise_for_status()
                options = dict(mode='direction', emotion='reference')
                pair_options={} if args.paired=='auto' else dict(paired=args.paired=='on')
                response = await client.post(url+'/v1/tts/prepare', json=dict(
                    voice_id=args.voice_id, preview_text=args.text, breeze=options,
                    complete_preview=args.complete_preview,**pair_options))
                response.raise_for_status()
                prepared = response.json()
                memory_after_prepare=process_memory(process.pid if not args.launcher else 0)
                cases=[]
                for trial in range(args.repeat):
                    if args.native_executable:
                        native_output=(args.output/f'{trial+1:02}-native.json').resolve()
                        config_path=args.output/'native-config.json'
                        descriptor=os.open(config_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                        with os.fdopen(descriptor,'w') as file:
                            json.dump(dict(port=port,token=token,text=args.text,voice_id=args.voice_id,
                                paired=args.paired!='off',breeze=options,output=str(native_output),
                                muted=True,ui_stall_ms=args.ui_stall_ms,
                                text_chunks=list(args.text) if args.text_cps else [args.text],
                                text_interval_ms=1000/args.text_cps if args.text_cps else 0),file,ensure_ascii=False)
                        try:
                            native=await asyncio.create_subprocess_exec(str(args.native_executable.resolve()),str(config_path.resolve()),
                                stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.PIPE)
                            _,error=await asyncio.wait_for(native.communicate(),120)
                            if native.returncode:raise RuntimeError('Native probe failed: '+error.decode()[-1500:])
                            case=json.loads(native_output.read_text());cases.append(case)
                            print(json.dumps(dict(native=True,first_ms=case['first_packet_ms'])),flush=True)
                        finally:
                            config_path.unlink(missing_ok=True)
                        continue
                    chunks=[]; events=[]; times=[]; began=time.monotonic()
                    async with connect(f'ws://127.0.0.1:{port}/v1/tts/stream',
                        additional_headers=headers, max_size=4*1024*1024) as ws:
                        await ws.send(json.dumps(dict(type='start',voice_id=args.voice_id,
                            sample_rate=24000,split='sentence',speed=1,breeze=options,**pair_options)))
                        await ws.send(json.dumps(dict(type='text',delta=args.text)))
                        await ws.send(json.dumps(dict(type='end')))
                        async for packet in ws:
                            if isinstance(packet,bytes):
                                times.append((time.monotonic()-began)*1000)
                                chunks.append(packet)
                            else:
                                event=json.loads(packet);events.append(event)
                                if event['type']=='error':raise RuntimeError(event.get('message'))
                                if event['type'] in ('done','cancelled'):break
                    elapsed=time.monotonic()-began
                    pcm=b''.join(chunks)
                    import wave
                    with wave.open(str(args.output/f'{trial+1:02}.wav'),'wb') as wav:
                        wav.setparams((1,2,24000,0,'NONE','not compressed'));wav.writeframes(pcm)
                    case=dict(duration_s=len(pcm)/48000,elapsed_s=elapsed,
                        rtf=elapsed/(len(pcm)/48000),first_ms=times[0],packets_ms=times,events=events)
                    cases.append(case)
                    print(json.dumps({k:v for k,v in case.items() if k not in ('events','packets_ms')}),flush=True)
                report=dict(prepared=prepared,cases=cases,asr_first=args.asr_first,
                    torch_disabled=args.no_torch,playback='muted native playback' if args.native_executable else 'none; silent PCM capture',
                    source=args.source,paired=args.paired,legacy_contexts=args.legacy_contexts,
                    complete_preview=args.complete_preview,memory_after_prepare=memory_after_prepare,
                    memory_after_cases=process_memory(process.pid if not args.launcher else 0),
                    foreground_startup=args.foreground_startup)
                (args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        finally:
            if process.returncode is None:
                if args.launcher:process.stdin.close()
                else:process.terminate()
            with contextlib.suppress(asyncio.TimeoutError):await asyncio.wait_for(process.wait(),20)
            if process.returncode is None:process.kill();await process.wait()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app',type=Path,default=Path('/Applications/VoiceDock.app'))
    parser.add_argument('--voice-id',default='voice_8aac2ca47ee940c0')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--text',default='现在先生成草稿，再继续修改。')
    parser.add_argument('--asr-first',action='store_true')
    parser.add_argument('--no-torch',action='store_true')
    parser.add_argument('--repeat',type=int,default=2)
    parser.add_argument('--launcher',type=Path)
    parser.add_argument('--qos',choices=['interactive','initiated'],default='interactive')
    parser.add_argument('--native-executable',type=Path)
    parser.add_argument('--source',action='store_true')
    parser.add_argument('--paired',choices=['auto','on','off'],default='auto')
    parser.add_argument('--legacy-contexts',action='store_true')
    parser.add_argument('--complete-preview',action='store_true')
    parser.add_argument('--foreground-startup',action='store_true')
    parser.add_argument('--ui-stall-ms',type=float,default=0)
    parser.add_argument('--text-cps',type=float,default=0)
    args=parser.parse_args()
    if args.legacy_contexts and not args.source:
        parser.error('--legacy-contexts requires the disposable --source helper')
    if args.foreground_startup and not args.source:
        parser.error('--foreground-startup requires the disposable --source helper')
    asyncio.run(run(args))
