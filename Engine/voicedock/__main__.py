import argparse
import asyncio
import json
import os
import socket
import uvicorn
from .server import app, TOKEN


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--robot-port", type=int, default=0)
    args = parser.parse_args()
    sock = socket.socket()
    sock.bind(("127.0.0.1", args.port))
    sock.listen(128)
    # Handshake is read from a private process pipe by the app, never persisted to logs.
    print(
        json.dumps(dict(type="engine_ready", port=sock.getsockname()[1], token=TOKEN)),
        flush=True,
    )

    async def serve():
        server = uvicorn.Server(
            uvicorn.Config(app, log_level="warning", access_log=False)
        )
        parent = int(os.environ.get("VOICEDOCK_PARENT_PID", "0"))
        bridge = None

        async def watch_parent():
            while True:
                await asyncio.sleep(2)
                if parent and os.getppid() != parent:
                    server.should_exit = True
                    if bridge:
                        bridge.should_exit = True
                    return

        watcher = asyncio.create_task(watch_parent())
        try:
            if args.robot_port:
                if len(os.environ.get("VOICEDOCK_ROBOT_TOKEN", "")) < 24:
                    raise ValueError("机器人 token 至少 24 字符")
                from .bridge import robot_app

                bridge = uvicorn.Server(
                    uvicorn.Config(
                        robot_app,
                        host="0.0.0.0",
                        port=args.robot_port,
                        log_level="warning",
                        access_log=False,
                    )
                )
                await asyncio.gather(server.serve(sockets=[sock]), bridge.serve())
            else:
                await server.serve(sockets=[sock])
        finally:
            watcher.cancel()

    asyncio.run(serve())


if __name__ == "__main__":
    main()
