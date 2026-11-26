"""Remote Phone REST API: device list, control state and host-clipboard paste.

Live video and real-time input go through ``routers/device_hub.py``.
"""
from __future__ import annotations
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from artemis.runtime import device_pool
try:
    from admin_console.routers.system import _require_server_bound_request
    from admin_console.services import device_input_service as inputs
    from admin_console.services.device_text_service import device_text_service
except ImportError:
    from apps.admin_console.routers.system import _require_server_bound_request
    from apps.admin_console.services import device_input_service as inputs
    from apps.admin_console.services.device_text_service import device_text_service

router = APIRouter(tags=["remote"])
HEADERS = {"Cache-Control": "no-store"}

def error(exc: inputs.InputError):
    return JSONResponse({"code": exc.code, "detail": exc.detail}, status_code=exc.status, headers=HEADERS)

async def json_body(request: Request) -> dict:
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
        raise inputs.InputError(415, "invalid_content_type", "Content-Type must be application/json")
    try:
        value = await request.json()
    except Exception as exc:
        raise inputs.InputError(422, "invalid_json", "Request body must be valid JSON") from exc
    if not isinstance(value, dict): raise inputs.InputError(422, "invalid_json", "Request body must be an object")
    return value

@router.get("/api/remote/devices")
async def remote_devices():
    devices = await device_pool.try_list_devices_async() or []
    result = [{"serial": d.serial, "model": d.model or d.serial, "state": d.state, "is_busy": d.is_busy,
               "busy_session_id": d.active_session_id, "controllable": d.state == "device" and not d.is_busy,
               "uncontrollable_reason": "busy" if d.is_busy else (None if d.state == "device" else d.state)} for d in devices]
    return JSONResponse({"devices": result}, headers=HEADERS)

@router.get("/api/remote/state")
async def remote_state(device_serial: str, request: Request):
    """Why the UI should lock its controls; the proxy enforces the same rules itself."""
    devices = await device_pool.try_list_devices_async() or []
    d = next((x for x in devices if x.serial == device_serial), None)
    if d is None: return JSONResponse({"code":"device_not_found","detail":"Device serial was not found"}, status_code=404, headers=HEADERS)
    if d.is_busy: reason = "busy"
    elif d.state != "device": reason = d.state
    elif not inputs.control_allowed(request.client.host if request.client else None): reason = "control_disabled"
    else: reason = None
    return JSONResponse({"serial": device_serial, "state": d.state, "controllable": reason is None, "reason": reason,
                         "text_input_error": device_text_service.last_error(device_serial)}, headers=HEADERS)

@router.post("/api/remote/input/text")
async def remote_text(request: Request):
    try:
        payload = await json_body(request)
        _require_server_bound_request(request, "Remote control requires access through the server console.")
        return JSONResponse(await inputs.text(payload), headers=HEADERS)
    except inputs.InputError as exc:
        return error(exc)
