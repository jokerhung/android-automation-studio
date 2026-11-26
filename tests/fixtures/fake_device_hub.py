"""A stand-in for the expo-device-hub CLI, run as a real child process by tests.

Like the real hub behind ``launcher.mjs`` it prints a tokenised URL, requires a
Bearer header, and stops when its stdin closes. ``FAKE_HUB_MODE`` selects a
failure: ``crash`` (exit at once) or ``silent`` (never print the token).
``GET /__log`` returns what arrived over the stream socket.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
import threading

from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Response

TOKEN = "fake-secret-token-1234567890"


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    mode = os.environ.get("FAKE_HUB_MODE", "ok")
    marker = os.environ.get("FAKE_HUB_MARKER")
    if mode == "crash":
        print("boom: could not start", flush=True)
        return 3

    log: dict = {"messages": [], "queries": [], "headers": [], "flood_sent": 0, "http": []}
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def watch_stdin() -> None:
        sys.stdin.buffer.read()
        loop.call_soon_threadsafe(stop.set)

    threading.Thread(target=watch_stdin, daemon=True).start()

    def reply(status: int, body: str) -> Response:
        data = body.encode()
        headers = Headers(
            {
                "Content-Type": "application/json",
                "Content-Length": str(len(data)),
                "Connection": "close",
                "Set-Cookie": "hub=1",
            }
        )
        return Response(status, "OK", headers, data)

    def process_request(connection, request):
        path = request.path.split("?")[0]
        if path == "/__log":
            return reply(200, json.dumps(log))
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return reply(401, "{}")
        if request.headers.get("Upgrade", "").lower() == "websocket":
            log["queries"].append(request.path)
            log["headers"].append({k.lower(): v for k, v in request.headers.raw_items()})
            return None
        log["http"].append(request.path)
        # Echoes the token, which the proxy must strip.
        return reply(200, json.dumps({"path": request.path, "leak": TOKEN}))

    async def handler(websocket) -> None:
        await websocket.send(b"SEMU-first-frame")
        flood = int(os.environ.get("FAKE_HUB_FLOOD_BYTES", "0"))

        async def pump() -> None:
            chunk = b"x" * 65536
            while log["flood_sent"] < flood:
                await websocket.send(chunk)
                log["flood_sent"] += len(chunk)

        pumping = asyncio.create_task(pump()) if flood else None
        try:
            async for message in websocket:
                log["messages"].append(json.loads(message))
                if log["messages"][-1].get("type") == "power" and mode == "exit_on_power":
                    os._exit(9)
        except ConnectionClosed:
            pass
        finally:
            if pumping:
                pumping.cancel()

    async with serve(
        handler,
        "127.0.0.1",
        args.port,
        process_request=process_request,
        compression=None,
        max_size=None,
        close_timeout=1,
    ):
        print("Expo Device Hub ready", flush=True)
        if mode != "silent":
            print(f"  Local:   http://localhost:{args.port}/?token={TOKEN}", flush=True)
        await stop.wait()
    if marker:
        Path(marker).write_text("soft-stop", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
