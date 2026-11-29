"""Hermetic FastAPI host for browser smoke-testing the Next static export."""

from __future__ import annotations

import os
from pathlib import Path
import sys

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = ROOT.parents[1]
EXPORT = ROOT / "out"
ADMIN = REPOSITORY / "apps" / "admin_console" / "index.html"
ROUTES = {
    "": "index.html",
    "workspace": "workspace/index.html",
    "task-schedule": "task-schedule/index.html",
    "settings": "settings/index.html",
    "check": "check/index.html",
    "remote": "remote/index.html",
    "phone-farm": "phone-farm/index.html",
    "test-plan": "test-plan/index.html",
}
PROTECTED = ("api/", "images/", "videos/", "local_file", "docs", "openapi.json", "redoc")
VIDEO = b"\x00\x00\x00\x18ftypmp42ARTEMIS-acceptance-video"
# What the Remote Phone page sent over the fake hub socket, per connection.
HUB_MESSAGES: list[dict] = []

app = FastAPI(
    title="ARTEMIS static export acceptance fixture",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


def resolve(relative: str) -> Path | None:
    try:
        root = EXPORT.resolve()
        target = (root / relative).resolve()
    except (OSError, ValueError):
        return None
    return target if target.is_file() and target.is_relative_to(root) else None


def response(path: Path, relative: str, status_code: int = 200) -> FileResponse:
    if path.suffix.lower() in {".html", ".json"}:
        cache = "no-cache"
    elif relative.startswith("_next/static/"):
        cache = "public, max-age=31536000, immutable"
    else:
        cache = "public, max-age=3600"
    return FileResponse(path, status_code=status_code, headers={"Cache-Control": cache})


@app.get("/videos/sample.mp4", include_in_schema=False)
async def controlled_video(request: Request):
    headers = {"Accept-Ranges": "bytes", "X-Artemis-Acceptance": "controlled"}
    range_header = request.headers.get("range")
    if range_header is None:
        return Response(VIDEO, media_type="video/mp4", headers=headers)

    try:
        unit, requested = range_header.split("=", 1)
        if unit.strip().lower() != "bytes" or "," in requested:
            raise ValueError
        start_text, end_text = requested.strip().split("-", 1)
        if not start_text:
            length = int(end_text)
            if length <= 0:
                raise ValueError
            start = max(0, len(VIDEO) - length)
            end = len(VIDEO) - 1
        else:
            start = int(start_text)
            end = int(end_text) if end_text else len(VIDEO) - 1
            if start < 0 or start >= len(VIDEO) or end < start:
                raise ValueError
            end = min(end, len(VIDEO) - 1)
    except (TypeError, ValueError):
        return Response(
            status_code=416,
            headers={**headers, "Content-Range": f"bytes */{len(VIDEO)}"},
        )

    body = VIDEO[start : end + 1]
    return Response(
        body,
        status_code=206,
        media_type="video/mp4",
        headers={**headers, "Content-Range": f"bytes {start}-{end}/{len(VIDEO)}"},
    )


@app.get("/api/remote/devices", include_in_schema=False)
async def remote_devices():
    return JSONResponse({"devices":[{"serial":"acceptance-device","model":"Acceptance Pixel","state":"device","is_busy":False,"busy_session_id":None,"controllable":True,"uncontrollable_reason":None}]})

@app.get("/api/remote/state", include_in_schema=False)
async def remote_state(device_serial: str):
    return JSONResponse({"serial":device_serial,"state":"device","controllable":True,"reason":None,"text_input_error":None})

@app.post("/api/remote/input/text", include_in_schema=False)
async def remote_input(request: Request):
    return JSONResponse({"ok":True,"mode":"clipboard"})


@app.get("/api/device-hub-status", include_in_schema=False)
async def device_hub_status():
    return JSONResponse({"backend":"hub","state":"stopped","version":"acceptance","error_code":None,"detail":None})


@app.get("/api/device-hub/vendor/serve-emu/api", include_in_schema=False)
@app.get("/api/device-hub-view/vendor/serve-emu/api", include_in_schema=False)
async def device_hub_stream_config(device: str):
    return JSONResponse({"serial":device,"status":"streaming","codec":"h264","streamMode":"scrcpy","inputSource":"scrcpy","width":1080,"height":1920})


@app.websocket("/api/device-hub/vendor/serve-emu/ws")
async def device_hub_stream(websocket: WebSocket):
    # No video is produced; this records what the page asks the phone to do.
    await websocket.accept()
    try:
        while True:
            HUB_MESSAGES.append({"device": websocket.query_params.get("device"), "message": await websocket.receive_json()})
    except WebSocketDisconnect:
        pass


@app.websocket("/api/device-hub-view/vendor/serve-emu/ws")
async def device_hub_view_stream(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass


# Phone Farm: eight fake devices and a batch that only changes through the API.
FARM_DEVICES = [
    {"serial": f"farm-{i}", "model": f"Farm Phone {i}", "state": "device", "is_busy": False,
     "active_session_id": None}
    for i in range(1, 9)
]
FARM: dict = {"batch": None, "requests": []}


def farm_view(batch: dict) -> dict:
    counts: dict[str, int] = {}
    for item in batch["items"]:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {**batch, "counts": counts, "verdicts": {}}


@app.get("/api/devices", include_in_schema=False)
async def farm_devices():
    return JSONResponse({"devices": FARM_DEVICES})


@app.get("/api/farm/batches/current", include_in_schema=False)
async def farm_current():
    batch = FARM["batch"]
    return JSONResponse({"batch": farm_view(batch) if batch else None, "server_concurrency_limit": 0})


@app.post("/api/farm/batches", include_in_schema=False)
async def farm_create(request: Request):
    body = await request.json()
    FARM["requests"].append(body)
    items = [
        {"id": serial, "device_serial": serial, "position": index,
         "status": "dispatched" if index < body["max_parallel"] else "waiting",
         "session_id": f"session-{index}", "error": None, "verdict": None, "verdict_detail": None,
         "started_at": 1 if index < body["max_parallel"] else None}
        for index, serial in enumerate(body["device_serials"])
    ]
    FARM["batch"] = {"id": "farm-batch", "goal": body["goal"], "profile": body["profile"],
                     "max_parallel": body["max_parallel"], "record_video": body.get("record_video", False),
                     "status": "running", "items": items}
    return JSONResponse(farm_view(FARM["batch"]), status_code=201)


@app.post("/api/farm/batches/farm-batch/stop", include_in_schema=False)
async def farm_stop():
    batch = FARM["batch"]
    batch["status"] = "cancelled"
    for item in batch["items"]:
        item["status"] = "cancelled"
    return JSONResponse(farm_view(batch))


@app.get("/__farm_requests", include_in_schema=False)
async def farm_requests():
    return JSONResponse({"requests": FARM["requests"]})


@app.get("/__hub_messages", include_in_schema=False)
async def hub_messages():
    return JSONResponse({"messages": HUB_MESSAGES})


# Registered before the catch-all below, so these API routes win.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testplan_fixture  # noqa: E402

testplan_fixture.mount(app, Path(os.environ.get("ARTEMIS_ACCEPTANCE_REPOSITORY", REPOSITORY)))


@app.api_route(
    "/api/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    include_in_schema=False,
)
async def controlled_api(path: str):
    # This process is the entire acceptance backend. It never imports Artemis
    # runtime services, opens settings, sends email, or talks to a device.
    return JSONResponse(
        {"detail": "Controlled acceptance API: endpoint not found", "path": path},
        status_code=404,
        headers={"X-Artemis-Acceptance": "controlled"},
    )


@app.get("/", include_in_schema=False)
async def root():
    return await static("")


@app.get("/{full_path:path}", include_in_schema=False)
async def static(full_path: str):
    clean = full_path.strip("/")
    if any(clean == prefix.rstrip("/") or clean.startswith(prefix) for prefix in PROTECTED):
        raise HTTPException(status_code=404, detail="Endpoint not found")
    if clean == "admin" or clean.startswith("admin/"):
        if ADMIN.is_file():
            return response(ADMIN, "index.html")
        raise HTTPException(status_code=404, detail="Admin console not found")
    if clean:
        emitted = resolve(clean)
        if emitted:
            return response(emitted, clean)
    route = ROUTES.get(clean)
    if route:
        emitted = resolve(route)
        if emitted:
            return response(emitted, route)
    elif clean.startswith("_next/") or Path(clean).suffix:
        raise HTTPException(status_code=404, detail="Static asset not found")
    not_found = resolve("404.html")
    if not_found:
        return response(not_found, "404.html", 404)
    return HTMLResponse("Next static export is missing; run npm run build.", status_code=503)


if __name__ == "__main__":
    if not (EXPORT / "index.html").is_file():
        raise SystemExit(
            "Next static export is missing; run npm run build before acceptance smoke."
        )
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(os.environ.get("ARTEMIS_ACCEPTANCE_PORT", "4173")),
        log_level="warning",
    )
