"""Device checks, control policy and host-clipboard paste for Remote Phone."""
from __future__ import annotations
import asyncio
import subprocess
from artemis.runtime import DeviceExecutionLock, device_pool
from artemis.toolchain import find_adb
from artemis.utils.subprocess_utils import hidden_process_kwargs
from artemis.drivers.android.input_ime import _escape_for_adb_text

REMOTE_KEYCODES = {"back":4,"home":3,"enter":66,"delete":67,"tab":61,"escape":111,
    "move_home":122,"move_end":123,"dpad_up":19,"dpad_down":20,"dpad_left":21,
    "dpad_right":22,"volume_up":24,"volume_down":25,"power":26,"app_switch":187,
    "copy":278,"cut":277,"paste":279}

MAX_PASTE_CHARACTERS = 2000

try:
    from admin_console.services.device_text_service import UnicodeInputUnavailable
except ImportError:
    from apps.admin_console.services.device_text_service import UnicodeInputUnavailable

def _text_service():
    try:
        from admin_console.services.device_text_service import device_text_service
    except ImportError:
        from apps.admin_console.services.device_text_service import device_text_service
    return device_text_service

class InputError(Exception):
    def __init__(self, status: int, code: str, detail: str): self.status, self.code, self.detail = status, code, detail

async def _devices():
    return await device_pool.try_list_devices_async()

def is_device_busy(serial: str) -> bool:
    """Whether an ARTEMIS task currently holds the device's execution lock."""
    owners = DeviceExecutionLock.get_active_owners()
    key = DeviceExecutionLock._normalize_device_id(serial)
    return any(getattr(owner, "device_id", None) == serial or name == key for name, owner in owners.items())

async def require_device(serial: str, *, allow_busy: bool = False):
    if not isinstance(serial, str) or not serial: raise InputError(404, "device_not_found", "Device serial is required")
    devices = await _devices()
    device = next((d for d in (devices or []) if d.serial == serial), None)
    if device is None: raise InputError(404, "device_not_found", "Device serial was not found")
    if device.state != "device": raise InputError(409, "device_unauthorized", f"Device is {device.state}")
    if not allow_busy and is_device_busy(serial):
        raise InputError(409, "device_busy", "Device is busy with an ARTEMIS task")
    return device

async def _run(serial: str, *args: str):
    proc = await asyncio.create_subprocess_exec(find_adb(), "-s", serial, "shell", "input", *args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **hidden_process_kwargs())
    out, err = await proc.communicate()
    if proc.returncode: raise InputError(503, "input_failed", err.decode(errors="replace")[-200:] or "ADB input failed")

async def text(payload: dict) -> dict:
    """Paste host-clipboard text at the cursor of the focused field."""
    serial = payload.get("device_serial"); await require_device(serial); value = payload.get("text")
    if not isinstance(value, str) or not value or len(value) > MAX_PASTE_CHARACTERS:
        raise InputError(422, "invalid_text", f"text must be 1 to {MAX_PASTE_CHARACTERS} characters")
    try: value.encode("utf-8")
    except UnicodeEncodeError as exc: raise InputError(422, "invalid_text", "text is not valid Unicode") from exc

    async def press_paste():
        # The lock may have been taken while the clipboard was being written.
        await require_device(serial)
        await _run(serial, "keyevent", str(REMOTE_KEYCODES["paste"]))

    try:
        await _text_service().paste(serial, value, press_paste)
    except UnicodeInputUnavailable as exc:
        # Without the helper, ADB can still type plain ASCII.
        if not value.isascii(): raise InputError(503, exc.code, exc.detail) from exc
        await require_device(serial)
        await _run(serial, "text", _escape_for_adb_text(value))
        return {"ok": True, "mode": "ascii"}
    return {"ok": True, "mode": "clipboard"}

def control_allowed(client_host: str | None) -> bool:
    try:
        from admin_console.core.security import server_access_allowed
        from admin_console.core.state import state
    except ImportError:
        from apps.admin_console.core.security import server_access_allowed
        from apps.admin_console.core.state import state

    return server_access_allowed(client_host, state.host)
