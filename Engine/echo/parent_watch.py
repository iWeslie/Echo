"""The engine belongs to the app that started it and ends with it."""

import asyncio
import os
import threading


def on_a_daemon_thread(delay, action):
    """Runs `action` after `delay` seconds unless the process has ended by then."""
    timer = threading.Timer(delay, action)
    timer.daemon = True
    timer.start()


async def leave_with_parent(parent, stop, getppid=os.getppid, leave=os._exit, interval=2.0, grace=5.0,
                            later=on_a_daemon_thread):
    """Stops the servers once process `parent` is no longer this process's parent.

    `stop` asks the servers to shut down. That alone does not end the process: a model
    download or a training job keeps running in a worker thread, and Python waits for it
    for as long as it takes. With the app gone nobody is waiting for the result, so the
    process leaves `grace` seconds later whatever is still running. The countdown runs on a
    daemon thread, because the event loop this coroutine runs on closes with the servers.
    `parent` 0 means the engine was started by hand and is never stopped from here.
    """
    while True:
        await asyncio.sleep(interval)
        if parent and getppid() != parent:
            stop()
            later(grace, lambda: leave(0))
            return
