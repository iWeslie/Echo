import sys
import threading
import time
from voicedock import studio
from voicedock.models import INTERACTIVE


def test_background_process_suspends_for_foreground_and_resumes():
    job={'cancel':False};results=[];errors=[]
    def work():
        studio._LOCAL.job=job
        try: results.append(studio.run([sys.executable,'-c','import time; time.sleep(0.6); print("completed")']))
        except Exception as error: errors.append(error)
        finally: studio._LOCAL.job=None
    INTERACTIVE.set()
    thread=threading.Thread(target=work);thread.start()
    try:
        time.sleep(0.8)
        assert thread.is_alive() and '暂停' in job.get('message','')
    finally:
        INTERACTIVE.clear();thread.join(timeout=4)
    assert not thread.is_alive() and not errors and 'completed' in results[0]


def test_cancel_suspended_process_does_not_leave_worker_running():
    job={'cancel':False};errors=[]
    def work():
        studio._LOCAL.job=job
        try: studio.run([sys.executable,'-c','import time; time.sleep(10)'])
        except Exception as error: errors.append(error)
        finally: studio._LOCAL.job=None
    INTERACTIVE.set();thread=threading.Thread(target=work);thread.start()
    try:
        time.sleep(0.3);job['cancel']=True;thread.join(timeout=4)
    finally: INTERACTIVE.clear()
    assert not thread.is_alive() and isinstance(errors[0],InterruptedError)


def test_foreground_pause_includes_media_workers_child_processes(tmp_path):
    marker=tmp_path/'child-completed'
    child='import pathlib,time; time.sleep(0.5); pathlib.Path('+repr(str(marker))+').write_text("done")'
    parent='import subprocess,sys; subprocess.run([sys.executable,"-c",'+repr(child)+'],check=True); print("done")'
    job=dict(cancel=False,message='人声分离');errors=[]
    def work():
        studio._LOCAL.job=job
        try:studio.run([sys.executable,'-c',parent])
        except Exception as error:errors.append(error)
        finally:studio._LOCAL.job=None
    INTERACTIVE.set();thread=threading.Thread(target=work);thread.start()
    try:
        time.sleep(.8)
        assert not marker.exists()
    finally:
        INTERACTIVE.clear();thread.join(timeout=4)
    assert not thread.is_alive() and not errors and marker.exists()
    assert job['background_wait_s']>.4 and job['message']=='人声分离'
