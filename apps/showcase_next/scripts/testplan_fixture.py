"""Test Plan for the acceptance host: the real API on a temporary database.

Only the phone and the agent are fake. A submitted test case "runs" for a moment
and then ends; a case whose step mentions "broken" is judged NG.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

from fastapi import FastAPI

CASE_SECONDS = 2.5
SERIALS = [f"farm-{number}" for number in range(1, 9)]


def mount(app: FastAPI, repository: Path) -> None:
    sys.path.insert(0, str(repository))
    from apps.admin_console.database.repositories.testplan_repository import TestPlanRepository
    from apps.admin_console.routers import testplan
    from apps.admin_console.services.testplan_app import ApkStore
    from apps.admin_console.services.testplan_run_service import TestPlanRunService
    from apps.admin_console.services.testplan_verdict import Verdict

    directory = Path(tempfile.mkdtemp(prefix="artemis-testplan-"))
    repo = TestPlanRepository(directory / "testplan.db")
    store = ApkStore(
        repo, directory / "apks",
        parse=lambda path: {"package": "com.example.shop", "label": "Shop",
                            "version_name": "2.4.0", "version_code": "240"})
    state = SimpleNamespace(queue_items=[], active_runs={}, cancelled_session_ids=set(),
                            is_draining=False, is_shutting_down=False)
    verdicts: dict[str, Verdict] = {}
    tasks: dict[str, asyncio.Task] = {}

    def end(session_id: str, status: str) -> None:
        state.queue_items[:] = [i for i in state.queue_items if i["session_id"] != session_id]
        service.on_session_finished(session_id, status)

    async def work(session_id: str) -> None:
        await asyncio.sleep(CASE_SECONDS)
        end(session_id, "completed")

    async def admit(goals, **options):
        session_id, serial = options["session_id"], options["device_serial"]
        step = goals[0].split("STEPS:")[1].split("EXPECTED RESULT:")[0]
        verdicts[session_id] = (
            Verdict("ng", "The message did not appear.", "agent") if "broken" in step
            else Verdict("ok", "The expected screen was shown.", "agent"))
        state.queue_items.append(
            {"session_id": session_id, "device_serial": serial, "status": "running"})
        tasks[session_id] = asyncio.create_task(work(session_id))
        return {"status": "started", "tasks": [{"session_id": session_id}]}

    def stop_tasks(session_id: str) -> bool:
        if session_id in tasks:
            tasks[session_id].cancel()
        end(session_id, "cancelled")
        return True

    class Apps:
        async def is_installed(self, serial, package):
            return package == "com.example.shop"

        async def force_stop(self, serial, package):
            return None

        async def install(self, serial, path, package, grant):
            await asyncio.sleep(1)

    @asynccontextmanager
    async def hold(serial):
        yield True

    async def devices():
        return [SimpleNamespace(serial=s, state="device", is_busy=False) for s in SERIALS]

    service = TestPlanRunService(
        repo, runtime_state=state, admit=admit,
        pool=SimpleNamespace(list_devices_async=devices),
        queue=SimpleNamespace(stop_tasks=stop_tasks),
        sessions=SimpleNamespace(get_session_status=lambda sid: None),
        judge=lambda profile, sid, status: verdicts[sid],
        apps=Apps(), store=store, hold=hold, can_record=lambda: True, launch_interval=0.2)
    testplan.testplan_repo, testplan.testplan_run_service, testplan.apk_store = repo, service, store
    app.include_router(testplan.router)
    app.router.on_startup.append(service.start)
    app.router.on_shutdown.append(service.stop)
