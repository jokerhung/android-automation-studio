"""Phone Farm: run one prompt on several devices, at most N at a time.

The normal task queue reserves a device as soon as a task enters it. So items
waiting for a parallel slot stay here, and only enter the queue (through the
same admission path as ``/api/run``) when a slot and their device are free.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
import logging
import time
from typing import Any
import uuid

from artemis.runtime import DeviceExecutionLock, device_pool
from artemis.utils.video import detect_video_tools_enabled

try:
    from admin_console.core.state import state
    from admin_console.database.repositories.farm_repository import (
        ACTIVE_BATCH,
        OPEN_ITEM,
        ActiveBatchExists,
        farm_repo,
    )
    from admin_console.database.repositories.session_repository import session_repo
    from admin_console.services import farm_verdict
    from admin_console.services.task_admission_service import AdmissionConflict, admit_tasks
    from admin_console.services.task_queue_service import task_queue_service
except ImportError:
    from apps.admin_console.core.state import state
    from apps.admin_console.database.repositories.farm_repository import (
        ACTIVE_BATCH,
        OPEN_ITEM,
        ActiveBatchExists,
        farm_repo,
    )
    from apps.admin_console.database.repositories.session_repository import session_repo
    from apps.admin_console.services import farm_verdict
    from apps.admin_console.services.task_admission_service import AdmissionConflict, admit_tasks
    from apps.admin_console.services.task_queue_service import task_queue_service

logger = logging.getLogger("artemis.phone_farm")

#: Spreads the first model requests of a batch out.
LAUNCH_INTERVAL_SECONDS = 3.0
TICK_SECONDS = 1.0
TERMINAL_RUN = {"completed": "completed", "success": "completed", "failed": "failed",
                "cancelled": "cancelled"}


class FarmError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


class FarmBatchService:
    def __init__(
        self,
        repo=farm_repo,
        *,
        runtime_state=state,
        admit=admit_tasks,
        pool=device_pool,
        queue=task_queue_service,
        sessions=session_repo,
        outcome=farm_verdict.load_outcome,
        reason=farm_verdict.failure_reason,
        can_record=detect_video_tools_enabled,
        clock=time.time,
        launch_interval: float = LAUNCH_INTERVAL_SECONDS,
    ):
        self.repo = repo
        self.state = runtime_state
        self.admit = admit
        self.pool = pool
        self.queue = queue
        self.sessions = sessions
        self.outcome = outcome
        self.reason = reason
        self.can_record = can_record
        self.clock = clock
        self.launch_interval = launch_interval
        self._last_launch = float("-inf")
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
            logger.warning("Marked %d unfinished Phone Farm batch(es) as interrupted", interrupted)
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def _run(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Phone Farm dispatch failed; retrying")
            with suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=TICK_SECONDS)
            self._wake.clear()

    # -- requests ----------------------------------------------------------

    async def create(self, request: dict[str, Any]) -> dict[str, Any]:
        goal = str(request.get("goal") or "").strip()
        serials = list(request.get("device_serials") or [])
        if not goal:
            raise FarmError(422, "A prompt is required")
        if not serials or len(set(serials)) != len(serials):
            raise FarmError(422, "Select at least one device, each only once")
        if request.get("record_video") and not self.can_record():
            raise FarmError(422, "Saving video needs scrcpy and ffmpeg on the server")
        async with self.lock:
            if self.repo.active() is not None:
                raise FarmError(409, "A Phone Farm batch is already running")
            if self.state.is_draining or self.state.is_shutting_down:
                raise FarmError(409, "ARTEMIS is shutting down and accepts no new tasks")
            devices = {d.serial: d.state for d in await self.pool.list_devices_async()}
            missing = [s for s in serials if devices.get(s) != "device"]
            if missing:
                raise FarmError(422, "Not connected and authorized: " + ", ".join(missing))
            try:
                batch_id = self.repo.create({**request, "goal": goal}, serials, self.clock())
            except ActiveBatchExists as exc:
                raise FarmError(409, "A Phone Farm batch is already running") from exc
        self.wake()
        return self.view(self.repo.get(batch_id))

    async def stop_batch(self, batch_id: str) -> dict[str, Any]:
        async with self.lock:
            batch = self.repo.get(batch_id)
            if batch is None:
                raise FarmError(404, "Batch not found")
            if batch["status"] in ACTIVE_BATCH:
                self._begin_stop(batch)
                for item in batch["items"]:
                    if item["status"] == "dispatched":
                        # Only this batch's sessions: never "stop all".
                        self.queue.stop_tasks(session_id=item["session_id"])
        self.wake()
        return self.view(self.repo.get(batch_id))

    def on_stop_all(self) -> None:
        """The console's "stop all": nothing more of the batch may start."""
        batch = self.repo.active()
        if batch is not None:
            self._begin_stop(batch)
            self.wake()

    def _begin_stop(self, batch: dict[str, Any]) -> None:
        self.repo.set_batch_status(batch["id"], "stopping", ACTIVE_BATCH)
        for item in batch["items"]:
            if item["status"] == "waiting":
                self._finish(item, batch["profile"], "cancelled", only_from=("waiting",))

    def on_session_finished(self, session_id: str, run_status: str) -> None:
        """Called with the final status of any session; ignores foreign ones."""
        item = self.repo.item_by_session(session_id)
        status = TERMINAL_RUN.get(str(run_status).lower())
        if item is None or status is None:
            return
        if self.state.is_shutting_down and status != "completed":
            # The shutdown killed the worker: that says nothing about the test.
            # The item stays open and the next start marks it "interrupted".
            return
        self._finish(item, item["batch_profile"], status)
        self.wake()

    def _finish(
        self,
        item: dict[str, Any],
        profile: str,
        status: str,
        *,
        error: str | None = None,
        only_from: tuple[str, ...] = OPEN_ITEM,
    ) -> None:
        outcome = self.outcome(item["session_id"]) if item.get("session_id") else None
        verdict, detail = farm_verdict.decide(profile, status, outcome)
        if status == "failed" and error is None and detail is None and item.get("session_id"):
            error = self.reason(item["session_id"])
        self.repo.update_item(
            item["id"],
            only_from,
            status=status,
            error=error,
            verdict=verdict,
            verdict_detail=detail,
            finished_at=self.clock(),
        )

    # -- dispatch ----------------------------------------------------------

    def _queued_sessions(self) -> set[str]:
        queued = {
            str(item.get("session_id"))
            for item in self.state.queue_items
            if isinstance(item, dict)
        }
        return queued | {str(key) for key in self.state.active_runs}

    def _reconcile(self, batch: dict[str, Any]) -> None:
        """A task cancelled before its worker started reports no final status;
        without this its item would hold a parallel slot forever."""
        alive = self._queued_sessions()
        for item in batch["items"]:
            sid = item.get("session_id")
            if item["status"] != "dispatched" or sid in alive:
                continue
            status = TERMINAL_RUN.get(str(self.sessions.get_session_status(sid) or "").lower())
            error = None
            if status is None and sid in self.state.cancelled_session_ids:
                status = "cancelled"
            if status is None and batch["status"] == "stopping":
                status = "cancelled"
            if status is None:
                status, error = "failed", "The task left the queue without a result"
            self._finish(item, batch["profile"], status, error=error)

    async def tick(self) -> None:
        async with self.lock:
            if self.state.is_shutting_down:
                return  # the queue is being torn down; judge nothing from it
            batch = self.repo.active()
            if batch is None:
                return
            self._reconcile(batch)
            batch = self.repo.active()
            if batch is None:
                return
            if batch["status"] == "running":
                await self._launch_next(batch)
                batch = self.repo.get(batch["id"])
            if not any(item["status"] in OPEN_ITEM for item in batch["items"]):
                final = "cancelled" if batch["status"] == "stopping" else "finished"
                self.repo.set_batch_status(batch["id"], final, ACTIVE_BATCH, self.clock())

    async def _launch_next(self, batch: dict[str, Any]) -> None:
        """Start at most one waiting item, if a slot, its device and the launch
        interval allow it. Rejected items do not wait for the interval."""
        if self.state.is_draining or self.state.is_shutting_down:
            return
        items = batch["items"]
        if sum(item["status"] == "dispatched" for item in items) >= batch["max_parallel"]:
            return
        waiting = [item for item in items if item["status"] == "waiting"]
        if not waiting or self.clock() - self._last_launch < self.launch_interval:
            return
        devices = {d.serial: d for d in await self.pool.list_devices_async()}
        if not devices:
            return  # ADB answered nothing (for example while it restarts): try later
        occupied = {
            str(queued.get("device_serial"))
            for queued in self.state.queue_items
            if isinstance(queued, dict)
        }
        for item in waiting:
            device = devices.get(item["device_serial"])
            if device is None or device.state != "device":
                found = "not connected" if device is None else device.state
                self._finish(
                    item,
                    batch["profile"],
                    "rejected",
                    error=f"Device is {found}. A network device may need 'adb connect' again.",
                )
                continue
            if device.is_busy or item["device_serial"] in occupied:
                continue  # waits without taking a slot
            await self._launch(batch, item)
            return

    async def _launch(self, batch: dict[str, Any], item: dict[str, Any]) -> None:
        session_id = str(uuid.uuid4())
        # Recorded first, so a result arriving at once finds its item.
        if not self.repo.update_item(item["id"], ("waiting",), session_id=session_id):
            return
        item = {**item, "session_id": session_id}
        self._last_launch = self.clock()
        try:
            result = await self.admit(
                [batch["goal"]],
                profile=batch["profile"],
                verification_level=batch.get("verification_level"),
                explorer_mode=batch.get("explorer_mode"),
                locked_app_package=batch.get("locked_app_package"),
                record_video=bool(batch.get("record_video")),
                device_serial=item["device_serial"],
                require_explicit_device=True,
                ingress="farm",
                session_id=session_id,
            )
        except AdmissionConflict as exc:
            self._finish(item, batch["profile"], "rejected", error=str(exc))
            return
        except Exception as exc:
            logger.exception("Phone Farm could not submit to %s", item["device_serial"])
            self._finish(item, batch["profile"], "rejected", error=f"Submission failed: {exc}")
            return
        accepted = any(
            str(task.get("session_id")) == session_id for task in result.get("tasks") or []
        )
        if result.get("status") == "rejected" or not accepted:
            reason = result.get("error") or "An identical task was already queued on this device"
            self._finish(item, batch["profile"], "rejected", error=str(reason))
            return
        self.repo.update_item(item["id"], ("waiting",), status="dispatched", started_at=self.clock())
        current = self.repo.get(batch["id"])
        if current is None or current["status"] != "running":
            # "Stop all" arrived while the task was being admitted.
            self.queue.stop_tasks(session_id=session_id)

    # -- views -------------------------------------------------------------

    @staticmethod
    def view(batch: dict[str, Any] | None) -> dict[str, Any] | None:
        if batch is None:
            return None
        counts: dict[str, int] = {}
        verdicts: dict[str, int] = {}
        for item in batch["items"]:
            counts[item["status"]] = counts.get(item["status"], 0) + 1
            if item.get("verdict"):
                verdicts[item["verdict"]] = verdicts.get(item["verdict"], 0) + 1
        return {**batch, "counts": counts, "verdicts": verdicts}

    @staticmethod
    def server_concurrency_limit() -> int:
        """0 means one task per device; N caps all tasks of the server at N."""
        return DeviceExecutionLock.resolve_env_concurrency()


farm_batch_service = FarmBatchService()
