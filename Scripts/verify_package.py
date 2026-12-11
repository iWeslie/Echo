"""Check the relocated bundled runtime with an empty data root and no Homebrew PATH."""
import hashlib
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import wave

ROOT=Path(__file__).resolve().parents[1]
APP=ROOT/'Build/Echo.app'


def main():
    report={}
    subprocess.run(['codesign','--verify','--deep','--strict',str(APP)],check=True)
    report['deep_signature_valid']=True
    # Every resource Xcode built (BreezeFillers.json, VoiceReviewReasons.json, ...) must
    # be in the package, byte for byte; --reuse-runtime once shipped without them.
    built=ROOT/'Build/release-build/Build/Products/Release/Echo.app/Contents/Resources'
    if built.exists():
        missing=[item.name for item in built.iterdir() if item.is_file() and not (
            (APP/'Contents/Resources'/item.name).is_file()
            and (APP/'Contents/Resources'/item.name).read_bytes()==item.read_bytes())]
        if missing:
            raise SystemExit('Packaged app is missing or has stale resources: '+', '.join(sorted(missing)))
        report['built_resources_packaged']=sorted(item.name for item in built.iterdir())
    with tempfile.TemporaryDirectory(prefix='echo-relocation-') as temporary:
        directory=Path(temporary)
        relocated=directory/'Echo.app'
        shutil.copytree(APP,relocated,symlinks=True)
        resources=relocated/'Contents/Resources'
        python=resources/'Runtime/bin/python3.12'
        data=directory/'empty-data'
        env=dict(os.environ,PATH='/usr/bin:/bin:/usr/sbin:/sbin',
                 PYTHONDONTWRITEBYTECODE='1',PYTHONUNBUFFERED='1',
                 PYTHONPATH=str(resources/'PythonPackages')+':'+str(resources/'Engine'),
                 ECHO_DATA=str(data),HF_HOME=str(data/'models/huggingface'),
                 HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',
                 ECHO_FFMPEG=str(resources/'Bin/ffmpeg'),ECHO_FFPROBE=str(resources/'Bin/ffprobe'),
                 ECHO_OPUS=str(resources/'Libraries/libopus.0.dylib'))
        code='''import json,torch,mlx_lm,mlx_qwen3_asr,audio_separator
from pathlib import Path
from echo.opus import OpusCodec
from echo.separation import CONFIG
import echo.separation as separation
assert (Path(separation.__file__).with_name("assets")/CONFIG).is_file()
encoder=OpusCodec(16000,encode=True);decoder=OpusCodec(16000)
assert len(decoder.process(encoder.process(b"\\0"*640)))==640
encoder.close();decoder.close()
print(json.dumps(dict(runtime_imports=True,separation_config=True,bundled_opus=True)))
'''
        verified=subprocess.check_output([str(python),'-c',code],env=env,text=True)
        report.update(json.loads(verified.strip().splitlines()[-1]))
        # The repository ships no audio; a second of silence is enough for ffprobe to read.
        tone=directory/'check.wav'
        with wave.open(str(tone),'wb') as output:
            output.setnchannels(1);output.setsampwidth(2);output.setframerate(16000);output.writeframes(bytes(32000))
        result=subprocess.check_output([str(resources/'Bin/ffprobe'),'-v','error','-show_entries','format=duration','-of','json',str(tone)],env=env,text=True)
        report['bundled_ffprobe_duration_s']=float(json.loads(result)['format']['duration'])
        (ROOT/'Artifacts').mkdir(exist_ok=True)
        with (ROOT/'Artifacts/relocated-engine.log').open('w') as log:
            engine=subprocess.Popen([str(python),'-m','echo'],cwd=resources/'Engine',env=env,stdout=subprocess.PIPE,stderr=log,text=True)
            try:
                selector=selectors.DefaultSelector();selector.register(engine.stdout,selectors.EVENT_READ)
                if not selector.select(timeout=20): raise RuntimeError('Relocated engine handshake timed out')
                hello=json.loads(engine.stdout.readline());selector.close()
                base='http://127.0.0.1:'+str(hello['port'])
                headers={'Authorization':'Bearer '+hello['token']}
                for attempt in range(50):
                    try:
                        request=urllib.request.Request(base+'/v1/health',headers=headers)
                        with urllib.request.urlopen(request,timeout=2) as response: health=json.load(response)
                        break
                    except (urllib.error.URLError,TimeoutError):
                        if engine.poll() is not None: raise RuntimeError('Relocated engine exited')
                        time.sleep(0.1)
                else: raise RuntimeError('Relocated engine HTTP timed out')
                try:
                    urllib.request.urlopen(base+'/v1/health',timeout=2)
                    raise AssertionError('Missing auth was accepted')
                except urllib.error.HTTPError as error: assert error.code==401
                assert health['data_root']==str(data)
                assert all(item['state']=='missing' for item in health['models'])
                report.update(relocated_http_health=health['status'],empty_data_root=True,
                              local_auth_enforced=True,model_count=len(health['models']))
            finally:
                engine.terminate()
                try: engine.communicate(timeout=5)
                except subprocess.TimeoutExpired: engine.kill();engine.communicate()
        subprocess.run(['codesign','--verify','--deep','--strict',str(relocated)],check=True)
        report['signature_valid_after_runtime_checks']=True
    report['scope']='Same Mac, relocated bundle, empty engine data; not a second-Mac GUI installation acceptance.'
    (ROOT/'Artifacts/relocation-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__': main()
