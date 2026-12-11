import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

from echo.parent_watch import leave_with_parent

ENGINE = Path(__file__).resolve().parents[1]

# An engine whose servers stop at once but whose download thread still has an hour to go.
ORPHAN = '''
import asyncio, sys, threading, time
from echo.parent_watch import leave_with_parent

async def serve():
    stopped = asyncio.Event()
    watcher = asyncio.create_task(leave_with_parent(int(sys.argv[1]), stopped.set, interval=0.05, grace=0.3))
    asyncio.get_running_loop().run_in_executor(None, time.sleep, 3600)
    threading.Thread(target=time.sleep, args=(3600,)).start()
    await stopped.wait()
    watcher.cancel()

asyncio.run(serve())
'''

# The app: starts the engine, says which process that is, and dies.
APP = '''
import os, subprocess, sys
child = subprocess.Popen([sys.executable, '-c', sys.argv[1], str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print(child.pid, flush=True)
os._exit(0)
'''


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_engine_leaves_when_the_app_dies_during_a_download():
    # The servers shut down in time, but a model download kept running in a worker thread
    # and the process waited for it: the engine went on downloading with no app to use it.
    app = subprocess.run([sys.executable, '-c', APP, ORPHAN], cwd=ENGINE, capture_output=True, text=True, timeout=30)
    engine = int(app.stdout)
    try:
        deadline = time.monotonic() + 10
        while alive(engine) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not alive(engine)
    finally:
        if alive(engine):
            os.kill(engine, 9)


def watch(parent, parents, left=None):
    """Runs the watcher for as many looks as there are parent ids; returns what it did."""
    calls = []
    left = [] if left is None else left
    remaining = iter(parents)

    async def scenario():
        watcher = asyncio.create_task(leave_with_parent(
            parent, lambda: calls.append('stop'), getppid=lambda: next(remaining), leave=left.append,
            interval=0, grace=5.0, later=lambda delay, action: calls.append(('later', delay, action))))
        for _ in parents:
            await asyncio.sleep(0)
        await asyncio.sleep(0)
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)

    asyncio.run(scenario())
    return calls


def test_servers_are_asked_to_stop_before_the_process_leaves():
    left = []
    calls = watch(41, [41, 41, 1], left)
    assert calls[0] == 'stop'
    kind, delay, action = calls[1]
    assert (kind, delay, left) == ('later', 5.0, [])
    action()
    assert left == [0]


def test_an_engine_with_its_app_keeps_running():
    assert watch(41, [41] * 20 + [41] * 20) == []


def test_an_engine_started_by_hand_is_left_alone():
    assert watch(0, [1] * 20) == []
