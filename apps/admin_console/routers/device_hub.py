# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Default-deny proxy between the console UI and the loopback device hub.

Only the stream socket and two read-only stream endpoints exist. Every other hub
route (app install, file import, permissions, logcat, ...) has no counterpart
here and therefore answers 404. The browser never learns the hub's port or
token, and none of its headers are forwarded.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response
import httpx
from websockets.asyncio.client import connect as websocket_connect
from websockets.exceptions import ConnectionClosed, WebSocketException

try:
    from admin_console.core.state import state
    from admin_console.services import device_input_service as inputs
    from admin_console.services.device_hub_gate import ControlChannel, DeviceBusyMonitor
    from admin_console.services.device_hub_service import HubError, device_hub
    from admin_console.services.device_text_service import device_text_service
except ImportError:
    from apps.admin_console.core.state import state
    from apps.admin_console.services import device_input_service as inputs
    from apps.admin_console.services.device_hub_gate import ControlChannel, DeviceBusyMonitor
    from apps.admin_console.services.device_hub_service import HubError, device_hub
    from apps.admin_console.services.device_text_service import device_text_service

logger = logging.getLogger("artemis.device_hub.proxy")

router = APIRouter(tags=["device-hub"])
HEADERS = {"Cache-Control": "no-store"}

PREFIX = "/api/device-hub"
# Connections under this prefix can never send input (Workspace Live tab).
VIEW_PREFIX = "/api/device-hub-view"
STREAM_PATH = "/vendor/serve-emu/ws"
READ_PATHS = ("/vendor/serve-emu/api", "/vendor/serve-emu/health")
STREAM_QUERY = ("frame-meta", "video")
MAX_VIEWERS = 12
UPSTREAM_MAX_MESSAGE_BYTES = 16 * 1024 * 1024
# Small buffers: when a browser reads slowly the pressure must reach the hub,
# which then drops frames until the next keyframe instead of adding delay.
UPSTREAM_QUEUE_MESSAGES = 4
POLICY_VIOLATION, GOING_AWAY, SERVICE_RESTART, TRY_AGAIN_LATER = 1008, 1001, 1012, 1013

# Device-administration reads that @expo/hub-client probes once per connection.
# They are refused on purpose (no route here, so 404) and the viewer works without
# them; logging each one would bury real errors.
EXPECTED_DENIED_PROBES = frozenset(
    f"{prefix}/vendor/serve-emu/api/{name}"
    for prefix in (PREFIX, VIEW_PREFIX)
    for name in (
        "camera",
        "devices",
        "display-density",
        "fold",
        "font-scale",
        "font-weight",
        "foreground",
        "high-text-contrast",
        "location",
        "metrics",
        "network",
        "reduce-motion",
        "software-keyboard",
        "stream-mode",
        "stream-settings",
        "uimode",
    )
)


class _ExpectedDenialFilter(logging.Filter):
    """Drops access-log lines for exactly those refused probes, nothing else."""

    def filter(self, record: logging.LogRecord) -> bool:
        # uvicorn.access arguments: client, method, path with query, HTTP version, status.
        args = record.args
        if not isinstance(args, tuple) or len(args) != 5:
            return True
        _, method, path, _, status = args
        return not (
            method == "GET" and status == 404 and str(path).split("?")[0] in EXPECTED_DENIED_PROBES
        )


class _HubRequestFilter(logging.Filter):
    """Drops httpx's line for the console's own calls to the loopback hub."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not (
            "HTTP Request: GET http://127.0.0.1:" in message
            and ("/vendor/serve-emu/" in message or "/readyz" in message)
            and '200 OK"' in message
        )


logging.getLogger("uvicorn.access").addFilter(_ExpectedDenialFilter())
logging.getLogger("httpx").addFilter(_HubRequestFilter())

busy_monitor = DeviceBusyMonitor(inputs.is_device_busy)


def _error(code: str, detail: str, status: int) -> JSONResponse:
    return JSONResponse({"code": code, "detail": detail}, status_code=status, headers=HEADERS)


@router.get("/api/device-hub-status")
async def device_hub_status():
    # The viewer counts let a page explain why one more stream is refused.
    return JSONResponse(
        {"backend": "hub", **await device_hub.status(),
         "viewers": device_hub.viewers, "max_viewers": MAX_VIEWERS},
        headers=HEADERS,
    )


async def _read_only(path: str, device: str | None) -> Response:
    try:
        await inputs.require_device(device, allow_busy=True)
        endpoint = await device_hub.ensure_started()
    except inputs.InputError as exc:
        return _error(exc.code, exc.detail, exc.status)
    except HubError as exc:
        return _error(exc.code, exc.detail, exc.status)
    device_hub.touch()
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=15.0) as client:
            upstream = await client.get(
                endpoint.http_base + path,
                params={"device": device},
                headers=endpoint.auth_headers,
            )
    except httpx.HTTPError:
        return _error("hub_unavailable", "The device hub did not answer.", 502)
    return Response(
        upstream.content.replace(endpoint.token.encode(), b""),
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "application/json"),
        headers=HEADERS,
    )


@router.get(PREFIX + READ_PATHS[0])
@router.get(VIEW_PREFIX + READ_PATHS[0])
async def hub_stream_config(device: str | None = None):
    return await _read_only(READ_PATHS[0], device)


@router.get(PREFIX + READ_PATHS[1])
@router.get(VIEW_PREFIX + READ_PATHS[1])
async def hub_stream_health(device: str | None = None):
    return await _read_only(READ_PATHS[1], device)


@router.websocket(PREFIX + STREAM_PATH)
async def hub_stream_control(websocket: WebSocket):
    await _proxy_stream(websocket, view_only=False)


@router.websocket(VIEW_PREFIX + STREAM_PATH)
async def hub_stream_view_only(websocket: WebSocket):
    await _proxy_stream(websocket, view_only=True)


async def _refuse(websocket: WebSocket, close_code: int, reason: str) -> None:
    """Accept, then close, so the browser can read why."""
    with suppress(RuntimeError, WebSocketDisconnect):
        await websocket.accept()
        await websocket.close(code=close_code, reason=reason)


async def _proxy_stream(websocket: WebSocket, *, view_only: bool) -> None:
    serial = websocket.query_params.get("device") or ""
    try:
        await inputs.require_device(serial, allow_busy=True)
    except inputs.InputError as exc:
        await _refuse(websocket, POLICY_VIOLATION, exc.code)
        return
    if device_hub.viewers >= MAX_VIEWERS:
        await _refuse(websocket, TRY_AGAIN_LATER, "too_many_viewers")
        return
    query = {"device": serial}
    for name in STREAM_QUERY:
        value = websocket.query_params.get(name)
        if value in ("0", "1"):
            query[name] = value
    client_host = websocket.client.host if websocket.client else None
    can_control = not view_only and inputs.control_allowed(client_host)

    try:
        async with device_hub.viewer() as endpoint:
            url = f"{endpoint.ws_base}{STREAM_PATH}?{httpx.QueryParams(query)}"
            async with websocket_connect(
                url,
                additional_headers=endpoint.auth_headers,
                compression=None,
                proxy=None,
                max_size=UPSTREAM_MAX_MESSAGE_BYTES,
                max_queue=UPSTREAM_QUEUE_MESSAGES,
                open_timeout=10,
                close_timeout=2,
            ) as upstream:
                await websocket.accept()
                await _relay(websocket, upstream, serial, can_control)
    except HubError as exc:
        await _refuse(websocket, TRY_AGAIN_LATER, exc.code)
    except (OSError, TimeoutError, WebSocketException) as exc:
        logger.warning("Device hub stream for %s failed: %s", serial, type(exc).__name__)
        await _refuse(websocket, TRY_AGAIN_LATER, "hub_unavailable")


async def _relay(websocket: WebSocket, upstream, serial: str, can_control: bool) -> None:
    unsubscribe = lambda: None  # noqa: E731

    async def send_to_hub(message: str) -> None:
        with suppress(ConnectionClosed):
            await upstream.send(message)

    channel = ControlChannel(
        serial,
        send=send_to_hub,
        is_busy=lambda: busy_monitor.is_busy(serial),
        paste=device_text_service.paste,
        can_control=can_control,
    )
    if can_control:
        unsubscribe = await busy_monitor.subscribe(serial, channel.release)

    async def hub_to_browser() -> tuple[int, str]:
        try:
            async for message in upstream:
                if isinstance(message, bytes):
                    await websocket.send_bytes(message)
                else:
                    await websocket.send_text(message)
        except ConnectionClosed:
            pass
        return SERVICE_RESTART, "hub_unavailable"

    async def browser_to_hub() -> None:
        while True:
            event = await websocket.receive()
            if event["type"] == "websocket.disconnect":
                return None
            # Binary frames are never input; submit() rejects them.
            text = event.get("text")
            await channel.submit(text if text is not None else event.get("bytes", b""))

    async def server_shutdown() -> tuple[int, str]:
        await state.shutdown_event.wait()
        return GOING_AWAY, "server_shutdown"

    reader = asyncio.create_task(browser_to_hub())
    writer = asyncio.create_task(channel.run())
    tasks = {
        reader,
        writer,
        asyncio.create_task(hub_to_browser()),
        asyncio.create_task(server_shutdown()),
    }
    closing: tuple[int, str] | None = None
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            error = task.exception()
            if error is not None and not isinstance(
                error, (WebSocketDisconnect, RuntimeError, OSError)
            ):
                logger.warning("Viewer relay for %s ended: %s", serial, type(error).__name__)
            elif error is None and task.result() is not None:
                closing = task.result()
    finally:
        # Stop queued input first, then lift any finger still on the glass.
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        unsubscribe()
        with suppress(Exception):
            await channel.release()
        if channel.dropped:
            logger.info("Dropped %d input message(s) for %s", channel.dropped, serial)
    if closing is not None:
        with suppress(RuntimeError, WebSocketDisconnect, OSError):
            await websocket.close(code=closing[0], reason=closing[1])
