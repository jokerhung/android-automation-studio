from types import SimpleNamespace

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import pytest

from apps.admin_console.routers import remote
from apps.admin_console.services import device_input_service as inputs
from apps.admin_console.services.device_text_service import DeviceTextService

SERIAL = "emulator-5554"


def test_remote_key_allowlist_does_not_accept_raw_codes():
    assert inputs.REMOTE_KEYCODES["escape"] == 111
    assert "29" not in inputs.REMOTE_KEYCODES


@pytest.mark.parametrize(
    "host,allowed", [("127.0.0.1", True), ("::1", True), ("192.168.1.20", False)]
)
def test_remote_control_is_loopback_only_by_default(monkeypatch, host, allowed):
    from admin_console.core.state import state

    monkeypatch.setattr(state, "host", "127.0.0.1")
    assert inputs.control_allowed(host) is allowed


def test_remote_control_can_be_enabled_for_lan(monkeypatch):
    from admin_console.core.state import state

    monkeypatch.setattr(state, "host", "0.0.0.0")
    assert inputs.control_allowed("192.168.1.20")


class Phone:
    """Records what the paste path would do to the device."""

    def __init__(self, monkeypatch, *, helper=True):
        self.events = []
        self.busy = False
        self.busy_after_clipboard = False
        phone = self

        class Client:
            def __init__(self, serial):
                pass

            def set_clipboard(self, text):
                if not helper:
                    return False
                phone.events.append(("clipboard", text))
                phone.busy = phone.busy or phone.busy_after_clipboard
                return True

        async def devices():
            return [SimpleNamespace(serial=SERIAL, state="device")]

        async def run(serial, *args):
            phone.events.append(args)

        service = DeviceTextService(Client)
        monkeypatch.setattr(inputs, "_devices", devices)
        monkeypatch.setattr(inputs, "_run", run)
        monkeypatch.setattr(inputs, "is_device_busy", lambda _serial: phone.busy)
        monkeypatch.setattr(inputs, "_text_service", lambda: service)


async def paste(text):
    return await inputs.text({"device_serial": SERIAL, "text": text})


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["plain", "dán: Tiếng Việt 😀"])
async def test_paste_goes_through_the_clipboard_at_the_cursor(monkeypatch, value):
    phone = Phone(monkeypatch)
    assert await paste(value) == {"ok": True, "mode": "clipboard"}
    assert phone.events == [("clipboard", value), ("keyevent", "279")]


@pytest.mark.asyncio
async def test_without_the_helper_ascii_still_types_and_unicode_fails_clearly(monkeypatch):
    phone = Phone(monkeypatch, helper=False)
    assert (await paste("plain"))["mode"] == "ascii"
    assert phone.events[0][0] == "text"
    with pytest.raises(inputs.InputError) as raised:
        await paste("ệ")
    assert (raised.value.status, raised.value.code) == (503, "unicode_input_unavailable")
    assert len(phone.events) == 1


@pytest.mark.asyncio
async def test_paste_is_refused_for_a_busy_device_even_if_taken_midway(monkeypatch):
    phone = Phone(monkeypatch)
    phone.busy = True
    with pytest.raises(inputs.InputError) as raised:
        await paste("a")
    assert raised.value.code == "device_busy" and phone.events == []
    phone.busy, phone.busy_after_clipboard = False, True
    with pytest.raises(inputs.InputError) as raised:
        await paste("ệ")
    assert raised.value.code == "device_busy"
    assert phone.events == [("clipboard", "ệ")]


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["", None, 5, "a" * 2001, "\ud800"])
async def test_invalid_paste_text_is_rejected(monkeypatch, value):
    phone = Phone(monkeypatch)
    with pytest.raises(inputs.InputError) as raised:
        await paste(value)
    assert raised.value.code == "invalid_text" and phone.events == []


def client(monkeypatch, *, busy=False, device_state="device", peer="127.0.0.1", bound="127.0.0.1"):
    from admin_console.core.state import state

    async def devices():
        return [
            SimpleNamespace(
                serial=SERIAL,
                state=device_state,
                is_busy=busy,
                model="Pixel",
                active_session_id=None,
            )
        ]

    monkeypatch.setattr(remote.device_pool, "try_list_devices_async", devices)
    monkeypatch.setattr(state, "host", bound)
    app = FastAPI()
    app.include_router(remote.router)
    return AsyncClient(
        transport=ASGITransport(app=app, client=(peer, 5000)), base_url="http://localhost"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "options,reason",
    [
        ({}, None),
        ({"busy": True}, "busy"),
        ({"device_state": "unauthorized"}, "unauthorized"),
        ({"peer": "192.168.1.20"}, "control_disabled"),
    ],
)
async def test_state_explains_why_controls_are_locked(monkeypatch, options, reason):
    async with client(monkeypatch, **options) as http:
        body = (await http.get(f"/api/remote/state?device_serial={SERIAL}")).json()
    assert body["reason"] == reason and body["controllable"] is (reason is None)
    assert "stream_url" not in body and "frame_sequence" not in body


def test_removed_pipeline_endpoints_are_not_registered():
    # Checked on the route table: "device-live" would now match the endless
    # /api/stream/{session_id} event stream.
    from apps.admin_console.server import app

    paths = set(app.openapi()["paths"])
    for removed in (
        "/api/remote/stream",
        "/api/stream/device-live",
        "/api/stream/device-state",
        "/api/remote/input/tap",
        "/api/remote/input/swipe",
        "/api/remote/input/key",
    ):
        assert removed not in paths
    assert "/api/remote/input/text" in paths
