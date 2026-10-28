"""Check actual packaged MLX residency and idle/critical release, without speech.

Uses a temporary data folder. Does not launch the GUI, download models, record
microphone audio, read editors, or change another process's priority. The wired
limit is tested only in the disposable child process and restored before exit.
Set VOICEDOCK_ACCEPTANCE_APP / VOICEDOCK_ACCEPTANCE_REPORT to override paths.
"""
from pathlib import Path
import os,sys,subprocess,tempfile,json
r=Path(__file__).resolve().parents[1];resources=Path(os.environ.get('VOICEDOCK_ACCEPTANCE_APP','/Applications/VoiceDock.app'))/'Contents/Resources';out=Path(os.environ.get('VOICEDOCK_ACCEPTANCE_REPORT',str(r/'Artifacts/qa/tts-residency-lifecycle.json')));out.parent.mkdir(parents=True,exist_ok=True)
if len(sys.argv)==1:
 with tempfile.TemporaryDirectory(prefix='vd-residency-lifecycle-') as folder:
  env=dict(os.environ,VOICEDOCK_DATA=folder,PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(resources/'PythonPackages')+':'+str(resources/'Engine'),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
  subprocess.run([str(resources/'Runtime/bin/python3.12'),__file__,'child'],env=env,check=True)
else:
 import asyncio,time,threading,mlx.core as mx
 from voicedock import server,asr
 from voicedock.models import compute
 from voicedock.memory_usage import process_memory
 async def run():
  loop=asyncio.get_running_loop();states=[];attempts=[];restorer=asr.speech_memory.restore_if_idle
  def restore(generation):
   result=restorer(generation);attempts.append(dict(generation=generation,restored=result,time=time.monotonic(),budget_mb=asr.speech_memory.limit/1048576));return result
  asr.speech_memory.restore_if_idle=restore
  def snapshot(label):
   previous=mx.set_wired_limit(0);mx.set_wired_limit(previous)
   states.append(dict(stage=label,time=time.monotonic(),actual_limit_mb=previous/1048576,**asr.speech_memory.metrics()))
   return previous
  mx.eval(mx.zeros((32,)))
  original=await compute(snapshot,'original')
  info=mx.device_info();expected=min(6144*1048576,info['memory_size']//4,info['max_recommended_working_set_size'])
  assert expected>=128*1048576
  value=await compute(server._resident_tts_call,lambda:dict(complete=True),(),loop)
  assert value['speech_residency_mb']==round(expected/1048576,2)
  assert await compute(snapshot,'ready')==expected
  def interrupted():raise RuntimeError('test interruption')
  try:await compute(server._resident_tts_call,interrupted,(),loop)
  except RuntimeError:pass
  assert asr.speech_memory.sessions==0
  entered,release=threading.Event(),threading.Event()
  def hold_owner():entered.set();release.wait(2)
  held=asyncio.create_task(compute(hold_owner));await asyncio.to_thread(entered.wait,2)
  critical=asyncio.create_task(server.memory_pressure({'level':'critical'}));await asyncio.sleep(.03)
  signalled_before_owner=server._TTS_WARM_CANCELLED.is_set();assert signalled_before_owner
  release.set();await held;await critical
  assert await compute(snapshot,'critical')==original
  await server.memory_pressure({'level':'normal'});await asyncio.sleep(1)
  await compute(server._resident_tts_call,lambda:{},(),loop)
  assert await compute(snapshot,'resumed')==expected
  print('Real MLX residency: acquire, interruption and immediate critical release passed; waiting for idle restoration',flush=True)
  await asyncio.sleep(46.5)
  assert await compute(snapshot,'idle')==original
  assert any(not x['restored'] and x['budget_mb']==expected/1048576 for x in attempts)
  assert asr.speech_memory.sessions==0 and asr.speech_memory.previous is None
  report=dict(states=states,restore_attempts=attempts,critical_signalled_before_owner_released=signalled_before_owner,all_passed=True,scope='Actual signed Runtime/Engine and MLX wired-limit API; isolated temporary data, no voice or target speech loaded; validates lease/control lifecycle only',process=process_memory(os.getpid()))
  import hashlib
  report['engine_sha256']={name:hashlib.sha256((resources/'Engine/voicedock'/name).read_bytes()).hexdigest() for name in ['server.py','scheduling.py']}
  out.write_text(json.dumps(report,indent=2));print('Actual original wired limit restored after idle; stale timer rejected',flush=True)
 asyncio.run(run())
