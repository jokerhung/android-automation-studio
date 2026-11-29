"""Test Plan runs: the cases of a suite, one after another, on one device.

Every case is its own task, admitted through the same path as ``/api/run``. A
case starts only after the previous one ended and was judged. Runs on different
devices proceed independently.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
import json
import logging
import time
from typing import Any
import uuid

from artemis.runtime import DeviceExecutionLock, device_pool
from artemis.utils.video import detect_video_tools_enabled

try:
    from admin_console.core.state import state
    from admin_console.database.repositories.session_repository import session_repo
    from admin_console.database.repositories.testplan_repository import (
        ACTIVE_RUN,
        OPEN_ITEM,
        TestPlanError,
        testplan_repo,
    )
    from admin_console.services import testplan_verdict
    from admin_console.services.task_admission_service import AdmissionConflict, admit_tasks
    from admin_console.services.task_queue_service import task_queue_service
    from admin_console.services.testplan_app import (
        AppError,
        apk_store,
        device_apps,
        device_hold,
        valid_package,
    )
except ImportError:
    from apps.admin_console.core.state import state
    from apps.admin_console.database.repositories.session_repository import session_repo
    from apps.admin_console.database.repositories.testplan_repository import (
        ACTIVE_RUN,
        OPEN_ITEM,
        TestPlanError,
        testplan_repo,
    )
    from apps.admin_console.services import testplan_verdict
    from apps.admin_console.services.task_admission_service import AdmissionConflict, admit_tasks
    from apps.admin_console.services.task_queue_service import task_queue_service
    from apps.admin_console.services.testplan_app import (
        AppError,
        apk_store,
        device_apps,
        device_hold,
        valid_package,
    )

logger = logging.getLogger("artemis.test_plan")

#: A Flash task has no step limit by default; without this one stuck case would
#: hold the whole suite.
CASE_TIMEOUT_SECONDS = 600
#: Spreads the first model requests of parallel runs out.
LAUNCH_INTERVAL_SECONDS = 3.0
TICK_SECONDS = 1.0
#: A phone gone this long during a case is lost: the agent would otherwise keep
#: working blind, at model cost, until the time limit.
DEVICE_LOST_SECONDS = 30.0
DEVICE_CHECK_SECONDS = 5.0
STOP_RETRY_SECONDS = 60.0
CLEANUP_INTERVAL_SECONDS = 3600.0
#: How strictly a Pro test case is verified.
PRO_VERIFICATION_LEVEL = "checkpoints"
TERMINAL_RUN = {"completed": "completed", "success": "completed", "failed": "failed",
                "cancelled": "cancelled"}


class TestPlanRunService:
    __test__ = False  # not a pytest class

    def __init__(
        self,
        repo=testplan_repo,
        *,
        runtime_state=state,
        admit=admit_tasks,
        pool=device_pool,
        queue=task_queue_service,
        sessions=session_repo,
        judge=None,
        apps=device_apps,
        store=apk_store,
        hold=device_hold,
        can_record=detect_video_tools_enabled,
        clock=time.time,
        launch_interval: float = LAUNCH_INTERVAL_SECONDS,
        case_timeout: int = CASE_TIMEOUT_SECONDS,
    ):
        self.repo = repo
        self.state = runtime_state
        self.admit = admit
        self.pool = pool
        self.queue = queue
        self.sessions = sessions
        self.judge = judge or (
            lambda profile, sid, status: testplan_verdict.judge(
                profile, sid, status, db_path=repo.db_path))
        self.apps = apps
        self.store = store
        self.hold = hold
        self.can_record = can_record
        self.clock = clock
        self.launch_interval = launch_interval
        self.case_timeout = case_timeout
        self._last_launch = float("-inf")
        self._last_cleanup = float("-inf")
        self._installs: dict[str, asyncio.Task] = {}
        self._installing: set[str] = set()
        self._waiting_device: set[str] = set()
        #: Sessions this service stopped for running too long -> when it asked.
        self._timed_out: dict[str, float] = {}
        #: Running sessions whose phone is missing -> since when; and those
        #: this service stopped because of it -> when it asked.
        self._missing_since: dict[str, float] = {}
        self._lost: dict[str, float] = {}
        self._device_checks: dict[str, float] = {}
        self._task: asyncio.Task | None = None
        self._lock: asyncio.Lock | None = None
        self._wake: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _bind(self) -> None:
        loop = asyncio.get_running_loop()
        if loop is not self._loop:
            self._loop, self._lock, self._wake = loop, asyncio.Lock(), asyncio.Event()

    @property
    def lock(self) -> asyncio.Lock:
        """Makes "check, then admit or stop" one step."""
        self._bind()
        return self._lock

    def wake(self) -> None:
        if self._wake is not None:
            self._wake.set()

    # -- lifecycle ---------------------------------------------------------

    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._bind()
        interrupted = self.repo.interrupt_unfinished(self.clock())
        if interrupted:
            logger.warning("Marked %d unfinished test run(s) as interrupted", interrupted)
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        task, self._task = self._task, None
        for pending in [task, *list(self._installs.values())]:
            if pending:
                pending.cancel()
                with suppress(asyncio.CancelledError):
                    await pending
        self._installs.clear()

    async def _run(self) -> None:
        while True:
            try:
                await self.tick()
                self._cleanup_uploads()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Test Plan dispatch failed; retrying")
            with suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=TICK_SECONDS)
            self._wake.clear()

    def _cleanup_uploads(self) -> None:
        if self.clock() - self._last_cleanup >= CLEANUP_INTERVAL_SECONDS:
            self._last_cleanup = self.clock()
            self.store.cleanup()

    # -- requests ----------------------------------------------------------

    async def create(self, suite_id: str, request: dict[str, Any]) -> dict[str, Any]:
        serial = request["device_serial"]
        source = request.get("app_source") or "none"
        between = request.get("between_cases") or "keep"
        package, apk = None, None
        if source == "package":
            package = str(request.get("app_package") or "").strip()
            if not valid_package(package):
                raise TestPlanError(422, "Enter a valid package name, for example com.example.app")
        elif source == "apk":
            apk = self.store.get(str(request.get("apk_id") or ""))
            package = apk["package"]
        if between == "kill" and not package:
            raise TestPlanError(
                422, "To stop the app between cases, give its package name or an APK file")
        if request.get("record_video") and not self.can_record():
            raise TestPlanError(422, "Saving video needs scrcpy and ffmpeg on the server")
        async with self.lock:
            if self.state.is_draining or self.state.is_shutting_down:
                raise TestPlanError(409, "ARTEMIS is shutting down and accepts no new tasks")
            suite = self.repo.get_suite(suite_id)
            for run in self.repo.active_runs():
                if run["suite_id"] == suite["id"]:
                    raise TestPlanError(409, f"This suite is already running on {run['device_serial']}")
                if run["device_serial"] == serial:
                    raise TestPlanError(
                        409, f"This device is running the suite \"{run['suite_name']}\"")
            devices = {d.serial: d.state for d in await self.pool.list_devices_async()}
            if devices.get(serial) != "device":
                raise TestPlanError(422, f"Device {serial} is not connected and authorized")
            if source == "package":
                try:
                    installed = await self.apps.is_installed(serial, package)
                except AppError as exc:
                    raise TestPlanError(422, str(exc)) from exc
                if not installed:
                    raise TestPlanError(422, f"{package} is not installed on this phone")
            run_id = self.repo.create_run(suite_id, {
                "device_serial": serial,
                "profile": request.get("profile") or "flash",
                "record_video": int(bool(request.get("record_video"))),
                "between_cases": between,
                "app_source": source,
                "app_package": package,
                "apk_id": apk["id"] if apk else None,
                "apk_filename": apk["filename"] if apk else None,
                "apk_sha256": apk["sha256"] if apk else None,
                "grant_permissions": int(bool(apk and request.get("grant_permissions"))),
                "app_version_name": apk["version_name"] if apk else None,
                "app_version_code": apk["version_code"] if apk else None,
                "case_timeout_seconds": self.case_timeout,
            })
            if package:
                self.repo.set_suite_package(suite_id, package)
            if apk:
                self.repo.use_apk(apk["id"])
        self.wake()
        return self.view(self.repo.get_run(run_id))

    async def stop_run(self, run_id: str) -> dict[str, Any]:
        async with self.lock:
            run = self.repo.get_run(run_id)
            if run["status"] in ACTIVE_RUN:
                self._begin_stop(run)
                for item in run["items"]:
                    if item["status"] == "dispatched":
                        # Only this run's session: never "stop all".
                        self.queue.stop_tasks(session_id=item["session_id"])
                self._close_if_done(run_id)
        self.wake()
        return self.view(self.repo.get_run(run_id))

    def on_stop_all(self) -> None:
        """The console's "stop all": nothing more of any run may start."""
        for run in self.repo.active_runs():
            self._begin_stop(run)
        self.wake()

    def _begin_stop(self, run: dict[str, Any]) -> None:
        self.repo.update_run(run["id"], ACTIVE_RUN, status="stopping")
        for item in run["items"]:
            if item["status"] == "waiting":
                self._cancel_item(item, "The run was stopped", only_from=("waiting",))
        install = self._installs.get(run["id"])
        if install is not None and self._loop is not None:
            self._loop.call_soon_threadsafe(install.cancel)

    # -- results -----------------------------------------------------------

    def _cancel_item(self, item, reason: str, only_from=OPEN_ITEM) -> None:
        self.repo.update_item(
            item["id"], only_from, status="cancelled", reason=reason, finished_at=self.clock())

    def _error_item(self, item, reason: str) -> None:
        self.repo.update_item(
            item["id"], OPEN_ITEM, status="done", result=testplan_verdict.ERROR, reason=reason,
            finished_at=self.clock())

    def _finish_session(self, run: dict, item: dict, status: str) -> None:
        sid = item["session_id"]
        self._device_checks.pop(sid, None)
        missing = self._missing_since.pop(sid, None) is not None
        if self._lost.pop(sid, None) is not None or (missing and status != "completed"):
            # Whatever the blind agent concluded, it says nothing about the app.
            self._timed_out.pop(sid, None)
            self._abort(
                run, "The phone was disconnected while the test case ran. "
                "A network device may need 'adb connect' again.", current=item)
            return
        if self._timed_out.pop(sid, None) is not None and status != "completed":
            minutes = run["case_timeout_seconds"] / 60
            self._error_item(item, f"Timed out after {minutes:g} minutes; the task was stopped")
            return
        if status == "cancelled":
            self._cancel_item(item, "The task was stopped")
            return
        try:
            verdict = self.judge(run["profile"], sid, status)
        except Exception as exc:
            logger.exception("Could not judge session %s", sid)
            self.repo.update_item(
                item["id"], OPEN_ITEM, status="done", result=testplan_verdict.UNKNOWN,
                reason=f"Could not read the result: {exc}", finished_at=self.clock())
            return
        self.repo.update_item(
            item["id"], OPEN_ITEM, status="done", result=verdict.result, reason=verdict.reason,
            verdict_source=verdict.source, finished_at=self.clock())

    def on_session_finished(self, session_id: str, run_status: str) -> None:
        """Called with the final status of any session; ignores foreign ones."""
        item = self.repo.item_by_session(session_id)
        status = TERMINAL_RUN.get(str(run_status).lower())
        if item is None or status is None or item["status"] not in OPEN_ITEM:
            return
        if self.state.is_shutting_down and status != "completed":
            # The shutdown killed the worker: that says nothing about the test.
            # The item stays open and the next start marks it "interrupted".
            return
        run = self.repo.find_run(item["run_id"])
        if run is not None:
            self._finish_session(run, item, status)
            self._close_if_done(run["id"])
        self.wake()

    def _close_if_done(self, run_id: str) -> None:
        run = self.repo.find_run(run_id)
        if run is None or run["status"] not in ACTIVE_RUN or run_id in self._installs:
            return
        if any(item["status"] in OPEN_ITEM for item in run["items"]):
            return
        final = "cancelled" if run["status"] == "stopping" else "finished"
        self.repo.update_run(run_id, ACTIVE_RUN, status=final, finished_at=self.clock())
        self._waiting_device.discard(run_id)

    def _abort(self, run: dict, reason: str, *, current: dict | None) -> None:
        """The device or the app cannot be used: do not fail every case alike.

        ``current`` becomes the error and the rest are cancelled. Without it
        (preparation failed) every case is the same error.
        """
        run = self.repo.get_run(run["id"])
        for item in run["items"]:
            if item["status"] not in OPEN_ITEM:
                continue
            if current is None or item["id"] == current["id"]:
                self._error_item(item, reason)
            else:
                self._cancel_item(item, f"Not run: {reason}")
        self.repo.update_run(
            run["id"], ("preparing", "running"), status="failed", error=reason,
            finished_at=self.clock())
        self._waiting_device.discard(run["id"])

    # -- dispatch ----------------------------------------------------------

    def _queued_sessions(self) -> set[str]:
        queued = {str(item.get("session_id")) for item in self.state.queue_items
                  if isinstance(item, dict)}
        return queued | {str(key) for key in self.state.active_runs}

    def _reconcile(self, run: dict) -> None:
        """A task cancelled before its worker started reports no final status."""
        alive = self._queued_sessions()
        for item in run["items"]:
            sid = item.get("session_id")
            if item["status"] != "dispatched" or sid in alive:
                continue
            status = TERMINAL_RUN.get(str(self.sessions.get_session_status(sid) or "").lower())
            if status is None and (
                sid in self.state.cancelled_session_ids or run["status"] == "stopping"
            ):
                status = "cancelled"
            self._finish_session(run, item, status or "failed")

    async def _stop_lost(self, run: dict) -> None:
        """Stops a case whose phone has been gone for a while."""
        for item in run["items"]:
            if item["status"] != "dispatched":
                continue
            sid, now = item["session_id"], self.clock()
            if now - self._device_checks.get(sid, float("-inf")) < DEVICE_CHECK_SECONDS:
                continue
            self._device_checks[sid] = now
            devices = await self.pool.list_devices_async()
            if not devices:
                continue  # ADB answered nothing: that proves nothing about the phone
            if any(d.serial == run["device_serial"] and d.state == "device" for d in devices):
                self._missing_since.pop(sid, None)
                continue
            if now - self._missing_since.setdefault(sid, now) < DEVICE_LOST_SECONDS:
                continue  # a network device may blink
            asked = self._lost.get(sid)
            if asked is None or now - asked >= STOP_RETRY_SECONDS:
                self._lost[sid] = now
                self.queue.stop_tasks(session_id=sid)

    def _stop_overdue(self, run: dict) -> None:
        """Asks an overdue task to stop. The case ends only when the task did."""
        for item in run["items"]:
            if item["status"] != "dispatched" or not item.get("started_at"):
                continue
            now = self.clock()
            if now - item["started_at"] < run["case_timeout_seconds"]:
                continue
            asked = self._timed_out.get(item["session_id"])
            if asked is None or now - asked >= STOP_RETRY_SECONDS:
                self._timed_out[item["session_id"]] = now
                self.queue.stop_tasks(session_id=item["session_id"])

    async def tick(self) -> None:
        async with self.lock:
            if self.state.is_shutting_down:
                return  # the queue is being torn down; judge nothing from it
            for run in self.repo.active_runs():
                try:
                    await self._advance(run)
                except Exception:
                    # One run's trouble must not stop the others.
                    logger.exception("Could not advance test run %s", run["id"])

    async def _advance(self, run: dict) -> None:
        self._reconcile(run)
        await self._stop_lost(self.repo.get_run(run["id"]))
        self._stop_overdue(self.repo.get_run(run["id"]))
        run = self.repo.get_run(run["id"])
        if run["status"] == "preparing":
            self._prepare(run)
        elif run["status"] == "running":
            await self._launch_next(run)
        self._close_if_done(run["id"])

    def _prepare(self, run: dict) -> None:
        if run["app_source"] != "apk":
            self.repo.update_run(run["id"], ("preparing",), status="running")
            self.wake()
        elif run["id"] not in self._installs and not self.state.is_draining:
            # In the background: an installation takes minutes and other runs go on.
            task = asyncio.create_task(self._install(run))
            self._installs[run["id"]] = task
            # A callback, because a task cancelled before it starts runs no code.
            task.add_done_callback(lambda done, run_id=run["id"]: self._install_done(run_id))

    def _install_done(self, run_id: str) -> None:
        self._installs.pop(run_id, None)
        self._installing.discard(run_id)
        if not self.state.is_shutting_down:
            self._close_if_done(run_id)
        self.wake()

    async def _install(self, run: dict) -> None:
        run_id, serial = run["id"], run["device_serial"]
        try:
            devices = await self.pool.list_devices_async()
            if not devices:
                return  # ADB answered nothing: try again later
            device = next((d for d in devices if d.serial == serial), None)
            if device is None or device.state != "device":
                self._abort(run, self._gone(device), current=None)
                return
            if device.is_busy or serial in self._queued_devices():
                self._waiting_device.add(run_id)
                return
            async with self.hold(serial) as held:
                if not held:
                    self._waiting_device.add(run_id)
                    return
                if self.repo.get_run(run_id)["status"] != "preparing":
                    return
                self._waiting_device.discard(run_id)
                self._installing.add(run_id)
                apk = self.store.get(run["apk_id"])
                await self.apps.install(
                    serial, self.store.path(apk["id"]), run["app_package"],
                    run["grant_permissions"])
            self.repo.use_apk(run["apk_id"])
            self.repo.update_run(run_id, ("preparing",), status="running")
        except asyncio.CancelledError:
            raise
        except (AppError, TestPlanError) as exc:
            self._abort(run, f"Could not install the app. {exc}", current=None)
        except Exception as exc:
            logger.exception("Test Plan could not install on %s", serial)
            self._abort(run, f"Could not install the app: {exc}", current=None)

    def _queued_devices(self) -> set[str]:
        return {str(item.get("device_serial")) for item in self.state.queue_items
                if isinstance(item, dict)}

    @staticmethod
    def _gone(device) -> str:
        found = "not connected" if device is None else device.state
        return f"Device is {found}. A network device may need 'adb connect' again."

    async def _launch_next(self, run: dict) -> None:
        """Starts the next case once the previous one ended and the device is free."""
        if self.state.is_draining:
            return
        if any(item["status"] == "dispatched" for item in run["items"]):
            return
        item = next((i for i in run["items"] if i["status"] == "waiting"), None)
        if item is None or self.clock() - self._last_launch < self.launch_interval:
            return
        serial = run["device_serial"]
        devices = await self.pool.list_devices_async()
        if not devices:
            return  # ADB answered nothing (for example while it restarts)
        device = next((d for d in devices if d.serial == serial), None)
        if device is None or device.state != "device":
            self._abort(run, self._gone(device), current=item)
            return
        if device.is_busy or serial in self._queued_devices():
            self._waiting_device.add(run["id"])
            return
        if run["between_cases"] == "kill":
            async with self.hold(serial) as held:
                if not held:
                    self._waiting_device.add(run["id"])
                    return
                try:
                    await self.apps.force_stop(serial, run["app_package"])
                except AppError as exc:
                    # Never test on a state that was meant to be clean and is not.
                    self._abort(run, str(exc), current=item)
                    return
        self._waiting_device.discard(run["id"])
        await self._launch(run, item)

    async def _launch(self, run: dict, item: dict) -> None:
        current = self.repo.get_run(run["id"])
        if current["status"] != "running":
            return  # stopped while the app was being prepared
        session_id = str(uuid.uuid4())
        # Recorded first, so a result arriving at once finds its item.
        if not self.repo.update_item(item["id"], ("waiting",), session_id=session_id):
            return
        self._last_launch = self.clock()
        profile = run["profile"]
        try:
            result = await self.admit(
                [testplan_verdict.build_goal(
                    profile, item["step"], item["expected"], run["app_package"])],
                profile=profile,
                verification_level=PRO_VERIFICATION_LEVEL if profile == "pro" else None,
                record_video=run["record_video"],
                device_serial=run["device_serial"],
                require_explicit_device=True,
                ingress="test_plan",
                session_id=session_id,
            )
        except AdmissionConflict as exc:
            self._abort(run, str(exc), current=item)
            return
        except Exception as exc:
            logger.exception("Test Plan could not submit to %s", run["device_serial"])
            self._abort(run, f"Submission failed: {exc}", current=item)
            return
        accepted = any(
            str(task.get("session_id")) == session_id for task in result.get("tasks") or [])
        if result.get("status") == "rejected" or not accepted:
            self._abort(
                run, str(result.get("error") or "The task queue did not accept the test case"),
                current=item)
            return
        self.repo.update_item(item["id"], ("waiting",), status="dispatched",
                              started_at=self.clock())
        if self.repo.get_run(run["id"])["status"] != "running":
            # "Stop all" arrived while the task was being admitted.
            self.queue.stop_tasks(session_id=session_id)

    # -- views -------------------------------------------------------------

    def _latest_step(self, session_id: str) -> dict[str, Any] | None:
        step = self.repo.latest_step(session_id)
        if step is None:
            return None
        text = str(step.get("summary") or "").strip()
        if not text:
            try:
                action = json.loads(step.get("action_taken") or "")
                text = str(action.get("action") or "")
            except (ValueError, AttributeError):
                text = ""
        return {"number": step.get("step_number"), "text": text[:300]}

    def view(self, run: dict[str, Any] | None) -> dict[str, Any] | None:
        if run is None:
            return None
        phase = None
        if run["status"] in ACTIVE_RUN:
            if run["id"] in self._installing:
                phase = "installing"
            elif run["id"] in self._waiting_device:
                phase = "waiting_device"
        for item in run.get("items") or []:
            if item["status"] == "dispatched":
                item["latest_step"] = self._latest_step(item["session_id"])
        return {**run, "phase": phase, "server_time": self.clock()}

    @staticmethod
    def server_concurrency_limit() -> int:
        """0 means one task per device; N caps all tasks of the server at N."""
        return DeviceExecutionLock.resolve_env_concurrency()


testplan_run_service = TestPlanRunService()
