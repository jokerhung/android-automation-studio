"""Security boundary of the device hub proxy: real uvicorn, real sockets, fake hub."""

import asyncio
from contextlib import asynccontextmanager
import json
import logging
from pathlib import Path
import sys
from types import SimpleNamespace

from fastapi import FastAPI
import httpx
import pytest
import uvicorn
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from apps.admin_console.core.security import SameOriginBoundaryMiddleware
from apps.admin_console.core.state import state
from apps.admin_console.routers import device_hub as proxy
from apps.admin_console.services import device_input_service as inputs
from apps.admin_console.services.device_hub_gate import (
    MAX_QUEUED_MESSAGES,
    ControlChannel,
    DeviceBusyMonitor,
    parse_browser_message,
)
from apps.admin_console.services.device_hub_service import DeviceHubSupervisor
from apps.admin_console.services.device_text_service import (
    DeviceTextService,
    UnicodeInputUnavailable,
)
from artemis.runtime.adb_endpoint import AdbEndpoint
from artemis.runtime.device_hub_install import HubInstallation

FAKE_HUB = Path(__file__).parents[2] / "fixtures" / "fake_device_hub.py"
TOKEN = "fake-secret-token-1234567890"
SERIAL = "emulator-5554"
STREAM = "/api/device-hub/vendor/serve-emu/ws"
VIEW_STREAM = "/api/device-hub-view/vendor/serve-emu/ws"


def touch(action, x=0.5, y=0.5, pointer=0):
    return {"type": "touch", "action": action, "x": x, "y": y, "pointerId": pointer}


# -- message validation ----------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        touch("down"),
        {"type": "key", "keycode": 66},
        {"type": "key", "keycode": 279},
        {"type": "text", "text": "Tiếng Việt 😀"},
        {"type": "back"},
        {"type": "home"},
        {"type": "recents"},
        {"type": "power"},
        {"type": "reset-video"},
    ],
)
def test_allowed_messages(message):
    assert parse_browser_message(json.dumps({**message, "ack": False})) == message


@pytest.mark.parametrize(
    "raw",
    [
        b'{"type":"back"}',
        "not json",
        "[]",
        '{"type": 5}',
        '{"type":"tap","x":0.1,"y":0.1}',
        '{"type":"swipe","x1":0,"y1":0,"x2":1,"y2":1}',
        '{"type":"install","path":"x.apk"}',
        '{"type":"touch","action":"cancel","x":0.5,"y":0.5}',
        '{"type":"touch","action":"down","x":1.5,"y":0.5}',
        '{"type":"touch","action":"down","x":NaN,"y":0.5}',
        '{"type":"touch","action":"down","x":true,"y":0.5}',
        '{"type":"touch","action":"down","x":0.5,"y":0.5,"pointerId":-1}',
        '{"type":"touch","action":"down","x":0.5,"y":0.5,"pointerId":99}',
        '{"type":"key","keycode":46}',
        '{"type":"key","keycode":"66"}',
        '{"type":"key","keycode":66,"action":"down"}',
        '{"type":"key","keycode":66,"metaState":1}',
        '{"type":"text","text":""}',
        '{"type":"text","text":"\\ud800"}',
        json.dumps({"type": "text", "text": "a" * 301}),
        json.dumps({"type": "text", "text": "ệ" * 101}, ensure_ascii=False),
        '{"type":"back","pad":"' + "a" * 3000 + '"}',
    ],
)
def test_rejected_messages(raw):
    assert parse_browser_message(raw) is None


def test_unknown_fields_are_not_forwarded():
    raw = json.dumps({**touch("down"), "record": True, "extra": {"a": 1}})
    assert parse_browser_message(raw) == touch("down")


# -- control channel -------------------------------------------------------


class Channel:
    def __init__(self, *, can_control=True, paste_error=False):
        self.sent: list[dict] = []
        self.pasted: list[str] = []
        self.busy = False
        self.paste_error = paste_error
        self.channel = ControlChannel(
            SERIAL,
            send=self._send,
            is_busy=lambda: self.busy,
            paste=self._paste,
            can_control=can_control,
        )
        self.writer = None

    async def _send(self, raw):
        message = json.loads(raw)
        assert message.pop("ack") is False
        self.sent.append(message)

    async def _paste(self, serial, text, press):
        if self.paste_error:
            raise UnicodeInputUnavailable()
        await asyncio.sleep(0.02)
        self.pasted.append(text)
        await press()

    async def submit(self, *messages):
        for message in messages:
            await self.channel.submit(json.dumps(message, ensure_ascii=False))

    async def drain(self):
        self.writer = self.writer or asyncio.create_task(self.channel.run())
        await asyncio.sleep(0.1)


@pytest.mark.asyncio
async def test_busy_device_blocks_every_control_but_allows_video_reset():
    box = Channel()
    box.busy = True
    await box.submit(
        touch("down"),
        {"type": "key", "keycode": 66},
        {"type": "text", "text": "a"},
        {"type": "text", "text": "ệ"},
        {"type": "back"},
        {"type": "home"},
        {"type": "recents"},
        {"type": "power"},
        {"type": "reset-video"},
    )
    await box.drain()
    assert box.sent == [{"type": "reset-video"}]
    assert box.pasted == []


@pytest.mark.asyncio
async def test_view_only_connection_cannot_control():
    box = Channel(can_control=False)
    await box.submit(touch("down"), {"type": "text", "text": "ệ"}, {"type": "reset-video"})
    await box.drain()
    assert box.sent == [{"type": "reset-video"}]
    assert box.pasted == []


@pytest.mark.asyncio
async def test_release_lifts_held_fingers_and_blocked_down_has_no_orphan_up():
    box = Channel()
    await box.submit(
        touch("down", 0.1, 0.2, 0), touch("down", 0.3, 0.4, 1), touch("move", 0.5, 0.6, 0)
    )
    await box.drain()
    box.sent.clear()
    box.busy = True
    await box.channel.release()
    assert box.sent == [touch("up", 0.3, 0.4, 1), touch("up", 0.5, 0.6, 0)]
    box.sent.clear()
    box.busy = False
    await box.submit(touch("move", pointer=0), touch("up", pointer=0))
    await box.drain()
    assert box.sent == []


@pytest.mark.asyncio
async def test_input_order_is_kept_around_unicode_and_text_is_coalesced():
    box = Channel()
    await box.submit(
        {"type": "text", "text": "T"},
        {"type": "text", "text": "i"},
        {"type": "text", "text": "ế"},
        {"type": "text", "text": "n"},
        {"type": "key", "keycode": 66},
        {"type": "text", "text": "ok"},
    )
    await box.drain()
    assert box.pasted == ["Tiến"]
    assert box.sent == [
        {"type": "key", "keycode": 279},
        {"type": "key", "keycode": 66},
        {"type": "text", "text": "ok"},
    ]


@pytest.mark.asyncio
async def test_missing_helper_drops_unicode_only():
    box = Channel(paste_error=True)
    await box.submit({"type": "text", "text": "ệ"}, {"type": "key", "keycode": 66})
    await box.drain()
    assert box.sent == [{"type": "key", "keycode": 66}]
    assert box.channel.dropped == 1


@pytest.mark.asyncio
async def test_device_taken_during_clipboard_write_is_not_pasted_into():
    box = Channel()

    async def paste(serial, text, press):
        box.busy = True
        await press()

    box.channel._paste = paste
    await box.submit({"type": "text", "text": "ệ"})
    await box.drain()
    assert box.sent == []


@pytest.mark.asyncio
async def test_queue_is_bounded_moves_coalesce_and_release_is_never_lost():
    box = Channel()
    await box.submit(touch("down"))
    for index in range(1000):
        await box.submit(touch("move", x=index / 1000))
    assert len(box.channel._queue) == 2
    for _ in range(MAX_QUEUED_MESSAGES * 2):
        await box.submit({"type": "back"})
    assert len(box.channel._queue) == MAX_QUEUED_MESSAGES
    await box.submit(touch("up"))
    assert box.channel._queue[-1] == touch("up")


@pytest.mark.asyncio
async def test_busy_monitor_notifies_once_and_treats_errors_as_busy():
    value = {"busy": False}
    calls = []

    def probe(_serial):
        if value["busy"] == "error":
            raise OSError("locked")
        return value["busy"]

    monitor = DeviceBusyMonitor(probe, interval=60)
    assert monitor.is_busy("unwatched")

    async def on_busy():
        calls.append(1)

    unsubscribe = await monitor.subscribe(SERIAL, on_busy)
    assert not monitor.is_busy(SERIAL)
    value["busy"] = True
    await monitor.refresh()
    await monitor.refresh()
    assert monitor.is_busy(SERIAL) and calls == [1]
    value["busy"] = False
    await monitor.refresh()
    value["busy"] = "error"
    await monitor.refresh()
    assert monitor.is_busy(SERIAL) and calls == [1, 1]
    unsubscribe()
    assert monitor._task is None


@pytest.mark.asyncio
async def test_clipboard_and_paste_are_serialised_per_device():
    events = []

    class Client:
        def __init__(self, serial):
            pass

        def set_clipboard(self, text):
            events.append(("set", text))
            return True

    service = DeviceTextService(Client)

    async def press(label):
        events.append(("paste", label))

    await asyncio.gather(
        service.paste(SERIAL, "một", lambda: press("một")),
        service.paste(SERIAL, "hai", lambda: press("hai")),
    )
    assert events == [("set", "một"), ("paste", "một"), ("set", "hai"), ("paste", "hai")]


@pytest.mark.asyncio
async def test_unreachable_helper_is_reported():
    class Client:
        def __init__(self, serial):
            pass

        def set_clipboard(self, text):
            return False

    service = DeviceTextService(Client)

    async def press():
        raise AssertionError("must not paste a stale clipboard")

    with pytest.raises(UnicodeInputUnavailable):
        await service.paste(SERIAL, "ệ", press)
    assert service.last_error(SERIAL) == "unicode_input_unavailable"


# -- proxy over real sockets ----------------------------------------------


@asynccontextmanager
async def console(tmp_path, monkeypatch, *, bound_host="127.0.0.1", devices=None):
    busy = {"value": False}
    known = devices if devices is not None else [SimpleNamespace(serial=SERIAL, state="device")]

    async def list_devices():
        return known

    monkeypatch.setattr(inputs, "_devices", list_devices)
    monkeypatch.setattr(inputs, "is_device_busy", lambda serial: busy["value"])
    monkeypatch.setattr(
        proxy, "busy_monitor", DeviceBusyMonitor(lambda serial: busy["value"], interval=0.05)
    )
    hub = DeviceHubSupervisor(
        inspect=lambda: HubInstallation("node", "22.0.0", Path("."), "0.26.1"),
        command_builder=lambda _i, port: [sys.executable, str(FAKE_HUB), "--port", str(port)],
        adb_endpoint=AdbEndpoint.local,
        adb_path=lambda: None,
        state_dir=tmp_path,
    )
    monkeypatch.setattr(proxy, "device_hub", hub)
    monkeypatch.setattr(state, "host", bound_host, raising=False)
    monkeypatch.delenv("ARTEMIS_DISABLE_ORIGIN_GUARD", raising=False)
    state.shutdown_event.clear()

    app = FastAPI()
    app.add_middleware(SameOriginBoundaryMiddleware)
    app.include_router(proxy.router)
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=0,
            log_level="warning",
            ws_per_message_deflate=False,
            timeout_graceful_shutdown=2,
        )
    )
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", trust_env=False
        ) as client:

            async def hub_log():
                endpoint = await hub.ensure_started()
                async with httpx.AsyncClient(trust_env=False) as direct:
                    return (await direct.get(endpoint.http_base + "/__log")).json()

            yield SimpleNamespace(
                http=client, ws=f"ws://127.0.0.1:{port}", hub=hub, busy=busy, hub_log=hub_log
            )
    finally:
        await hub.shutdown()
        server.should_exit = True
        await task


def stream(box, path=STREAM, query=f"device={SERIAL}&frame-meta=1", **kwargs):
    return connect(f"{box.ws}{path}?{query}", proxy=None, **kwargs)


async def closed_with(socket):
    with pytest.raises(ConnectionClosed):
        while True:
            await asyncio.wait_for(socket.recv(), 5)
    return socket.close_code, socket.close_reason


async def settle(box, count):
    for _ in range(100):
        messages = (await box.hub_log())["messages"]
        if len(messages) >= count:
            break
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.15)
    return (await box.hub_log())["messages"]


@pytest.mark.asyncio
async def test_video_flows_and_the_hub_sees_only_the_proxy_credentials(tmp_path, monkeypatch):
    async with console(tmp_path, monkeypatch) as box:
        async with stream(
            box,
            query=f"device={SERIAL}&frame-meta=1&token=stolen&evil=1",
            additional_headers={"Cookie": "session=abc", "Authorization": "Bearer stolen"},
        ) as socket:
            assert await asyncio.wait_for(socket.recv(), 5) == b"SEMU-first-frame"
            assert "permessage-deflate" not in str(socket.response.headers)
            await socket.send(json.dumps(touch("down")))
            await socket.send(json.dumps(touch("up")))
            assert [m["action"] for m in await settle(box, 2)] == ["down", "up"]
            log = await box.hub_log()
        assert log["queries"] == [f"/vendor/serve-emu/ws?device={SERIAL}&frame-meta=1"]
        headers = log["headers"][0]
        assert headers["authorization"] == f"Bearer {TOKEN}"
        assert "cookie" not in headers and "origin" not in headers


@pytest.mark.asyncio
async def test_binary_oversized_and_unknown_messages_never_reach_the_hub(tmp_path, monkeypatch):
    async with console(tmp_path, monkeypatch) as box:
        async with stream(box) as socket:
            await socket.recv()
            await socket.send(b'{"type":"back"}')
            await socket.send(json.dumps({"type": "back", "pad": "a" * 5000}))
            await socket.send(json.dumps({"type": "install"}))
            await socket.send("junk")
            await socket.send(json.dumps({"type": "home"}))
            assert [m["type"] for m in await settle(box, 1)] == ["home"]


@pytest.mark.asyncio
async def test_task_starting_mid_drag_releases_the_finger_and_keeps_video(tmp_path, monkeypatch):
    async with console(tmp_path, monkeypatch) as box:
        async with stream(box) as socket:
            await socket.recv()
            await socket.send(json.dumps(touch("down", 0.2, 0.2)))
            await socket.send(json.dumps(touch("move", 0.4, 0.4)))
            await settle(box, 2)
            box.busy["value"] = True
            messages = await settle(box, 3)
            assert messages[-1] == {**touch("up", 0.4, 0.4), "ack": False}
            await socket.send(json.dumps({"type": "home"}))
            await socket.send(json.dumps({"type": "reset-video"}))
            after = await settle(box, 4)
            assert [m["type"] for m in after[3:]] == ["reset-video"]
            assert socket.close_code is None


@pytest.mark.asyncio
async def test_dropped_browser_mid_drag_releases_the_finger(tmp_path, monkeypatch):
    async with console(tmp_path, monkeypatch) as box:
        socket = await stream(box)
        await socket.recv()
        await socket.send(json.dumps(touch("down")))
        await settle(box, 1)
        socket.transport.abort()
        assert [m["action"] for m in await settle(box, 2)] == ["down", "up"]


@pytest.mark.asyncio
async def test_view_only_route_ignores_input(tmp_path, monkeypatch):
    async with console(tmp_path, monkeypatch) as box:
        async with stream(box, VIEW_STREAM) as socket:
            assert await socket.recv() == b"SEMU-first-frame"
            for message in (touch("down"), {"type": "home"}, {"type": "text", "text": "a"}):
                await socket.send(json.dumps(message))
            await socket.send(json.dumps({"type": "reset-video"}))
            assert [m["type"] for m in await settle(box, 1)] == ["reset-video"]


@pytest.mark.asyncio
async def test_non_loopback_client_cannot_control_a_loopback_bound_server(tmp_path, monkeypatch):
    monkeypatch.setattr(inputs, "control_allowed", lambda host: False)
    async with console(tmp_path, monkeypatch) as box:
        async with stream(box) as socket:
            await socket.recv()
            await socket.send(json.dumps({"type": "home"}))
            await socket.send(json.dumps({"type": "reset-video"}))
            assert [m["type"] for m in await settle(box, 1)] == ["reset-video"]


def test_control_policy_follows_the_bound_address(monkeypatch):
    monkeypatch.setattr(state, "host", "127.0.0.1", raising=False)
    assert not inputs.control_allowed("192.168.1.20")
    assert inputs.control_allowed("127.0.0.1")
    monkeypatch.setattr(state, "host", "0.0.0.0", raising=False)
    assert inputs.control_allowed("192.168.1.20")


@pytest.mark.parametrize(
    "headers",
    [{"Origin": "http://evil.example"}, {"Host": "evil.example"}, {"Origin": "null"}],
)
@pytest.mark.asyncio
async def test_foreign_origin_or_host_is_refused(tmp_path, monkeypatch, headers):
    async with console(tmp_path, monkeypatch) as box:
        if "Host" in headers:
            url = box.ws.replace("127.0.0.1", "evil.example")
            kwargs = {"host": "127.0.0.1", "port": int(box.ws.rsplit(":", 1)[1])}
        else:
            url, kwargs = box.ws, {"additional_headers": headers}
        with pytest.raises((InvalidStatus, ConnectionClosed)):
            async with connect(f"{url}{STREAM}?device={SERIAL}", proxy=None, **kwargs) as socket:
                await socket.recv()
        assert not box.hub.running


@pytest.mark.parametrize(
    ("query", "devices", "reason"),
    [
        ("frame-meta=1", None, "device_not_found"),
        ("device=other", None, "device_not_found"),
        (
            f"device={SERIAL}",
            [SimpleNamespace(serial=SERIAL, state="unauthorized")],
            "device_unauthorized",
        ),
    ],
)
@pytest.mark.asyncio
async def test_stream_requires_a_ready_known_device(tmp_path, monkeypatch, query, devices, reason):
    async with console(tmp_path, monkeypatch, devices=devices) as box:
        async with stream(box, query=query) as socket:
            assert await closed_with(socket) == (1008, reason)
        assert not box.hub.running


@pytest.mark.asyncio
async def test_read_routes_are_filtered_and_never_leak_the_token(tmp_path, monkeypatch):
    async with console(tmp_path, monkeypatch) as box:
        response = await box.http.get(
            f"/api/device-hub/vendor/serve-emu/api?device={SERIAL}&evil=1",
            headers={"Cookie": "a=b"},
        )
        assert response.status_code == 200
        assert TOKEN not in response.text
        assert "set-cookie" not in response.headers
        assert response.json()["path"] == f"/vendor/serve-emu/api?device={SERIAL}"
        assert (await box.http.get("/api/device-hub/vendor/serve-emu/health")).status_code == 404
        status = (await box.http.get("/api/device-hub-status")).json()
        assert status["backend"] == "hub" and status["state"] == "ready"
        assert TOKEN not in json.dumps(status) and "port" not in status
        assert status["viewers"] == 0 and status["max_viewers"] == 12


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/api/devices",
        "/api/session",
        "/api/logcat",
        "/api/tap",
        "/api/install",
        "/vendor/serve-emu/api/install",
        "/vendor/serve-emu/api/files",
        "/vendor/serve-emu/api/clear-data",
        "/vendor/serve-emu/api/permissions",
        "/vendor/serve-emu/api/logcat",
        "/vendor/serve-emu/api/session-replay",
        "/vendor/serve-emu/api/tap",
        "/vendor/serve-emu/install",
        "/vendor/serve-emu/ws",
        "/readyz",
    ],
)
@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "DELETE"])
@pytest.mark.asyncio
async def test_every_other_hub_route_is_404(tmp_path, monkeypatch, path, method):
    async with console(tmp_path, monkeypatch) as box:
        for prefix in ("/api/device-hub", "/api/device-hub-view"):
            response = await box.http.request(method, f"{prefix}{path}?device={SERIAL}")
            assert response.status_code == 404, (prefix, path, method)
        assert not box.hub.running


@pytest.mark.asyncio
async def test_allowed_read_routes_refuse_other_methods(tmp_path, monkeypatch):
    async with console(tmp_path, monkeypatch) as box:
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            response = await box.http.request(
                method, f"/api/device-hub/vendor/serve-emu/api?device={SERIAL}"
            )
            assert response.status_code == 405
        assert not box.hub.running


@pytest.mark.asyncio
async def test_slow_viewer_pushes_back_instead_of_buffering(tmp_path, monkeypatch):
    flood = 256 * 1024 * 1024
    monkeypatch.setenv("FAKE_HUB_FLOOD_BYTES", str(flood))
    async with console(tmp_path, monkeypatch) as box:
        slow = await stream(box, max_queue=1, max_size=None)
        try:
            await asyncio.sleep(2.0)
            first = (await box.hub_log())["flood_sent"]
            await asyncio.sleep(1.0)
            second = (await box.hub_log())["flood_sent"]
            # The hub is stalled by TCP back-pressure, far below what it offers.
            assert second < flood / 4
            assert second - first < 4 * 1024 * 1024
            # Another viewer is not held back by the slow one.
            async with stream(box, max_size=None) as fast:
                received = 0
                while received < 8 * 1024 * 1024:
                    received += len(await asyncio.wait_for(fast.recv(), 5))
        finally:
            slow.transport.abort()


@pytest.mark.asyncio
async def test_hub_exit_closes_viewers_so_they_reconnect(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_HUB_MODE", "exit_on_power")
    async with console(tmp_path, monkeypatch) as box:
        async with stream(box) as socket:
            await socket.recv()
            await socket.send(json.dumps({"type": "power"}))
            assert await closed_with(socket) == (1012, "hub_unavailable")


@pytest.mark.asyncio
async def test_server_shutdown_closes_viewers(tmp_path, monkeypatch):
    async with console(tmp_path, monkeypatch) as box:
        async with stream(box) as socket:
            await socket.recv()
            state.shutdown_event.set()
            assert await closed_with(socket) == (1001, "server_shutdown")
        state.shutdown_event.clear()


@pytest.mark.parametrize(
    ("method", "path", "status", "logged"),
    [
        ("GET", f"/api/device-hub/vendor/serve-emu/api/location?device={SERIAL}", 404, False),
        ("GET", "/api/device-hub-view/vendor/serve-emu/api/fold", 404, False),
        ("GET", f"/api/device-hub/vendor/serve-emu/api?device={SERIAL}", 404, True),
        ("GET", "/api/device-hub/vendor/serve-emu/api/install", 404, True),
        ("GET", "/api/device-hub/vendor/serve-emu/api/logcat", 404, True),
        ("POST", "/api/device-hub/vendor/serve-emu/api/location", 404, True),
        ("GET", "/api/device-hub/vendor/serve-emu/api/location", 500, True),
        ("GET", "/api/sessions/location", 404, True),
    ],
)
def test_only_the_expected_refused_probes_are_left_out_of_the_access_log(
    method, path, status, logged
):
    seen = []

    class Collect(logging.Handler):
        def emit(self, record):
            seen.append(record)

    access = logging.getLogger("uvicorn.access")
    handler, level = Collect(), access.level
    access.addHandler(handler)
    access.setLevel(logging.INFO)
    try:
        access.info('%s - "%s %s HTTP/%s" %d', "10.0.0.2:5000", method, path, "1.1", status)
    finally:
        access.removeHandler(handler)
        access.setLevel(level)
    assert bool(seen) is logged
