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

"""Phone Farm: batch dispatch, stopping, verdicts and the API."""

import asyncio
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from apps.admin_console.database.repositories.farm_repository import FarmRepository
from apps.admin_console.routers import farm as farm_router
from apps.admin_console.services import farm_verdict
from apps.admin_console.services.farm_batch_service import FarmBatchService, FarmError
from apps.admin_console.services.task_admission_service import AdmissionConflict
from apps.admin_console.services.task_queue_service import TaskQueueService

SERIALS = ["d1", "d2", "d3", "d4", "d5"]


class World:
    """Fake ADB, admission and task queue around a real repository."""

    def __init__(self, tmp_path):
        self.now = 1000.0
        self.devices = {serial: SimpleNamespace(serial=serial, state="device", is_busy=False)
                        for serial in SERIALS}
        self.state = SimpleNamespace(queue_items=[], active_runs={}, cancelled_session_ids=set(),
                                     is_draining=False, is_shutting_down=False)
        self.admitted: list[dict] = []
        self.stopped: list[dict] = []
        self.rejections: dict[str, object] = {}
        self.session_status: dict[str, str] = {}
        self.outcomes: dict[str, dict] = {}
        self.during_admit = None
        self.recorder_available = True
        self.repo = FarmRepository(tmp_path / "farm.db")
        self.service = self.new_service()

    def new_service(self):
        return FarmBatchService(
            self.repo,
            runtime_state=self.state,
            admit=self.admit,
            pool=SimpleNamespace(list_devices_async=self.list_devices),
            queue=SimpleNamespace(stop_tasks=self.stop_tasks),
            sessions=SimpleNamespace(get_session_status=self.session_status.get),
            outcome=self.outcomes.get,
            reason=lambda sid: f"reason of {sid}",
            can_record=lambda: self.recorder_available,
            clock=lambda: self.now,
            launch_interval=3.0,
        )

    async def list_devices(self):
        return list(self.devices.values())

    async def admit(self, goals, **options):
        serial = options["device_serial"]
        if self.during_admit:
            self.during_admit()
        refusal = self.rejections.get(serial)
        if isinstance(refusal, Exception):
            raise refusal
        if refusal:
            return {"status": "rejected", "error": refusal, "tasks": []}
        self.admitted.append({"goal": goals[0], **options})
        self.state.queue_items.append(
            {"session_id": options["session_id"], "device_serial": serial, "status": "running"})
        return {"status": "started", "tasks": [{"session_id": options["session_id"]}]}

    def stop_tasks(self, **options):
        self.stopped.append(options)
        return True

    async def ticks(self, count=1, step=5.0):
        for _ in range(count):
            self.now += step
            await self.service.tick()

    def finish(self, serial, status="completed"):
        """What the queue does when a worker ends: hook, then drop the queue item."""
        item = next(i for i in self.state.queue_items if i["device_serial"] == serial)
        self.session_status[item["session_id"]] = status
        self.service.on_session_finished(item["session_id"], status)
        self.state.queue_items.remove(item)

    def statuses(self, batch_id):
        return {i["device_serial"]: i["status"] for i in self.repo.get(batch_id)["items"]}

    def running(self):
        return [i["device_serial"] for i in self.state.queue_items]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


async def start_batch(world, serials=SERIALS, parallel=2, **extra):
    request = {"goal": "open the app", "device_serials": list(serials),
               "max_parallel": parallel, "profile": "flash", **extra}
    return (await world.service.create(request))["id"]


@pytest.mark.asyncio
async def test_never_more_than_max_parallel_even_when_several_finish_at_once(world):
    batch = await start_batch(world, parallel=2)

    await world.ticks(6)
    assert world.running() == ["d1", "d2"]

    world.finish("d1")
    world.finish("d2")
    for _ in range(8):
        await world.ticks(1)
        assert len(world.running()) <= 2
    assert world.running() == ["d3", "d4"]

    world.finish("d3")
    world.finish("d4")
    await world.ticks(2)
    world.finish("d5", "failed")
    await world.ticks(1)
    done = world.repo.get(batch)
    assert done["status"] == "finished" and done["finished_at"]
    assert world.statuses(batch) == dict.fromkeys(SERIALS[:4], "completed") | {"d5": "failed"}
    assert len(world.admitted) == 5


@pytest.mark.asyncio
async def test_launches_are_spaced_and_use_the_shared_admission_path(world):
    await start_batch(world, parallel=3, profile="pro", verification_level="strict",
                      locked_app_package="com.example.app")

    await world.ticks(1)
    await world.ticks(2, step=1.0)  # 2 s later: still inside the interval
    assert world.running() == ["d1"]
    await world.ticks(1, step=1.0)
    assert world.running() == ["d1", "d2"]

    first = world.admitted[0]
    assert first["require_explicit_device"] is True and first["ingress"] == "farm"
    assert (first["profile"], first["verification_level"], first["locked_app_package"]) == (
        "pro", "strict", "com.example.app")


@pytest.mark.asyncio
async def test_waiting_items_never_enter_the_queue(world):
    batch = await start_batch(world, parallel=1)
    await world.ticks(5)

    # Admission is what reserves a device, and it ran for one item only.
    assert [call["device_serial"] for call in world.admitted] == ["d1"]
    waiting = [i for i in world.repo.get(batch)["items"] if i["status"] == "waiting"]
    assert len(waiting) == 4 and all(i["session_id"] is None for i in waiting)


@pytest.mark.asyncio
async def test_a_busy_or_refused_device_does_not_block_the_others(world):
    world.devices["d1"].is_busy = True  # used by something else
    world.state.queue_items.append({"session_id": "manual", "device_serial": "d2",
                                    "status": "pending"})
    world.rejections["d3"] = AdmissionConflict("Android device d3 is locked.")
    world.rejections["d4"] = "No device"
    batch = await start_batch(world, parallel=2)

    await world.ticks(4)

    statuses = world.statuses(batch)
    assert (statuses["d1"], statuses["d2"]) == ("waiting", "waiting")
    assert (statuses["d3"], statuses["d4"], statuses["d5"]) == (
        "rejected", "rejected", "dispatched")
    errors = {i["device_serial"]: i["error"] for i in world.repo.get(batch)["items"]}
    assert errors["d3"] == "Android device d3 is locked." and errors["d4"] == "No device"

    world.devices["d1"].is_busy = False
    await world.ticks(2)
    assert world.statuses(batch)["d1"] == "dispatched"


@pytest.mark.asyncio
async def test_a_device_that_left_is_rejected_with_a_reason(world):
    batch = await start_batch(world, serials=["d1", "d2"], parallel=1)
    del world.devices["d1"]
    world.devices["d2"].state = "offline"

    await world.ticks(3)

    items = world.repo.get(batch)["items"]
    assert [i["status"] for i in items] == ["rejected", "rejected"]
    assert "not connected" in items[0]["error"] and "offline" in items[1]["error"]
    assert world.repo.get(batch)["status"] == "finished"


@pytest.mark.asyncio
async def test_an_empty_device_list_rejects_nothing(world):
    batch = await start_batch(world, parallel=2)
    saved, world.devices = world.devices, {}  # for example while ADB restarts

    await world.ticks(3)
    assert set(world.statuses(batch).values()) == {"waiting"}

    world.devices = saved
    await world.ticks(1)
    assert world.running() == ["d1"]


@pytest.mark.asyncio
async def test_stopping_a_batch_stops_only_its_sessions_and_starts_nothing_more(world):
    world.state.queue_items.append({"session_id": "outside", "device_serial": "d9",
                                    "status": "running"})
    batch = await start_batch(world, parallel=2)
    await world.ticks(2)
    own = {call["session_id"] for call in world.admitted}

    view = await world.service.stop_batch(batch)

    assert view["status"] == "stopping"
    assert {tuple(call) for call in world.stopped} == {("session_id",)}  # never clear_all
    assert {call["session_id"] for call in world.stopped} == own
    await world.ticks(3)
    assert len(world.admitted) == 2

    world.finish("d1", "cancelled")
    world.finish("d2", "cancelled")
    await world.ticks(1)
    assert world.repo.get(batch)["status"] == "cancelled"
    assert set(world.statuses(batch).values()) == {"cancelled"}


@pytest.mark.asyncio
async def test_stop_all_ends_the_batch(world):
    batch = await start_batch(world, parallel=1)
    await world.ticks(1)

    world.service.on_stop_all()
    world.state.queue_items.clear()  # stop all empties the queue
    world.state.cancelled_session_ids.update(c["session_id"] for c in world.admitted)
    await world.ticks(3)

    assert len(world.admitted) == 1
    assert world.repo.get(batch)["status"] == "cancelled"
    assert set(world.statuses(batch).values()) == {"cancelled"}


@pytest.mark.asyncio
async def test_stop_all_during_an_admission_stops_that_task_too(world):
    await start_batch(world, parallel=2)
    world.during_admit = world.service.on_stop_all

    await world.ticks(1)

    assert [c["session_id"] for c in world.stopped] == [world.admitted[0]["session_id"]]


def test_the_queue_tells_phone_farm_before_it_clears(monkeypatch):
    calls = []
    monkeypatch.setattr(TaskQueueService, "_notify_phone_farm",
                        staticmethod(lambda event, *args: calls.append(event)))
    for name in ("_terminate_all_device_owners", "_kill_all_local_runs", "_clear_pause_file",
                 "ensure_worker_running"):
        monkeypatch.setattr(TaskQueueService, name,
                            classmethod(lambda cls, name=name: calls.append(name)))
    monkeypatch.setattr("apps.admin_console.services.task_queue_service.state", SimpleNamespace(
        queue_items=[], clear_queue=lambda: calls.append("clear_queue"), active_connections={},
        wake_event=SimpleNamespace(set=lambda: None)))

    TaskQueueService._stop_all_tasks()

    assert calls[0] == "on_stop_all"


def test_a_phone_farm_failure_never_reaches_the_queue(monkeypatch):
    from apps.admin_console.services import farm_batch_service as module

    def broken(*_args):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(module.farm_batch_service, "on_session_finished", broken)
    try:
        import admin_console.services.farm_batch_service as alias
    except ImportError:
        alias = module
    monkeypatch.setattr(alias.farm_batch_service, "on_session_finished", broken)

    TaskQueueService._notify_phone_farm("on_session_finished", "sid", "completed")


@pytest.mark.parametrize(("session_status", "cancelled", "expected"), [
    (None, True, "cancelled"),   # cancelled while still queued: no session row
    ("cancelled", False, "cancelled"),
    ("success", False, "completed"),
    (None, False, "failed"),
    ("running", False, "failed"),
])
@pytest.mark.asyncio
async def test_a_task_that_leaves_the_queue_silently_frees_its_slot(
    world, session_status, cancelled, expected
):
    batch = await start_batch(world, serials=["d1", "d2"], parallel=1)
    await world.ticks(1)
    sid = world.admitted[0]["session_id"]
    world.state.queue_items.clear()
    if session_status:
        world.session_status[sid] = session_status
    if cancelled:
        world.state.cancelled_session_ids.add(sid)

    await world.ticks(1)

    assert world.statuses(batch) == {"d1": expected, "d2": "dispatched"}


@pytest.mark.asyncio
async def test_a_restart_interrupts_what_was_open_and_restarts_nothing(world):
    batch = await start_batch(world, parallel=2)
    await world.ticks(2)
    world.state.queue_items.clear()  # the in-memory queue is gone

    restarted = world.new_service()
    await restarted.start()
    await asyncio.sleep(0.05)
    await restarted.stop()

    assert world.repo.get(batch)["status"] == "interrupted"
    assert set(world.statuses(batch).values()) == {"interrupted"}
    assert len(world.admitted) == 2
    assert world.repo.active() is None


@pytest.mark.asyncio
async def test_workers_killed_by_a_shutdown_are_interrupted_not_failed(world):
    batch = await start_batch(world, serials=["d1", "d2", "d3"], parallel=2)
    await world.ticks(2)

    world.state.is_shutting_down = True
    world.finish("d1", "failed")  # killed by the shutdown
    world.finish("d2", "completed")  # really finished meanwhile
    await world.ticks(2)  # nothing is judged or launched while shutting down

    assert world.statuses(batch) == {"d1": "dispatched", "d2": "completed", "d3": "waiting"}
    world.state.is_shutting_down = False
    restarted = world.new_service()
    await restarted.start()
    await restarted.stop()
    assert world.statuses(batch) == {"d1": "interrupted", "d2": "completed", "d3": "interrupted"}
    verdicts = {i["device_serial"]: i["verdict"] for i in world.repo.get(batch)["items"]}
    assert verdicts["d1"] == "unverified"


@pytest.mark.asyncio
async def test_two_simultaneous_creations_make_one_batch(world):
    request = {"goal": "g", "device_serials": ["d1"], "max_parallel": 1, "profile": "flash"}

    results = await asyncio.gather(
        world.service.create(request), world.service.create(request), return_exceptions=True)

    errors = [r for r in results if isinstance(r, FarmError)]
    assert len(errors) == 1 and errors[0].status == 409
    assert sum(isinstance(r, dict) for r in results) == 1


def test_the_database_allows_only_one_active_batch(world):
    from apps.admin_console.database.repositories.farm_repository import ActiveBatchExists

    batch = {"goal": "g", "profile": "flash", "max_parallel": 1}
    world.repo.create(batch, ["d1"], 1.0)
    with pytest.raises(ActiveBatchExists):
        world.repo.create(batch, ["d2"], 2.0)


@pytest.mark.parametrize(("serials", "goal", "status"), [
    (["d1", "d1"], "g", 422), ([], "g", 422), (["d1"], "   ", 422), (["ghost"], "g", 422),
])
@pytest.mark.asyncio
async def test_bad_requests_are_refused(world, serials, goal, status):
    with pytest.raises(FarmError) as caught:
        await world.service.create(
            {"goal": goal, "device_serials": serials, "max_parallel": 1, "profile": "flash"})
    assert caught.value.status == status
    assert world.repo.current() is None


@pytest.mark.asyncio
async def test_results_get_a_verdict_separate_from_the_run_status(world):
    batch = await start_batch(world, serials=["d1", "d2"], parallel=2, profile="pro")
    await world.ticks(2)
    ids = {c["device_serial"]: c["session_id"] for c in world.admitted}
    clean = {"passed": 2, "failed": 0, "inconclusive": 0, "unchecked": 0}
    world.outcomes[ids["d1"]] = {"task_status": "completed", "tests": clean}
    world.outcomes[ids["d2"]] = {"task_status": "completed", "tests": {
        **clean, "failed": 1, "failed_items": [{"item_text": "version is 99"}]}}

    world.finish("d1")
    world.finish("d2")
    await world.ticks(1)

    view = world.service.view(world.repo.get(batch))
    got = {i["device_serial"]: (i["status"], i["verdict"], i["verdict_detail"])
           for i in view["items"]}
    assert got == {"d1": ("completed", "passed", None),
                   "d2": ("completed", "failed", "version is 99")}
    assert view["counts"] == {"completed": 2} and view["verdicts"] == {"passed": 1, "failed": 1}


CLEAN = {"task_status": "completed",
         "tests": {"passed": 1, "failed": 0, "inconclusive": 0, "unchecked": 0}}


@pytest.mark.parametrize(("profile", "status", "outcome", "verdict"), [
    ("pro", "completed", CLEAN, "passed"),
    ("flash", "completed", CLEAN, "unverified"),
    ("pro", "completed", None, "unverified"),
    ("pro", "completed", {"tests": "broken"}, "unverified"),
    ("pro", "completed", {**CLEAN, "task_status": "blocked"}, "unverified"),
    ("pro", "completed", {**CLEAN, "tests": {**CLEAN["tests"], "passed": 0}}, "unverified"),
    ("pro", "completed", {**CLEAN, "tests": {**CLEAN["tests"], "unchecked": 1}}, "unverified"),
    ("pro", "completed", {**CLEAN, "tests": {**CLEAN["tests"], "inconclusive": 1}}, "unverified"),
    ("pro", "completed", {**CLEAN, "tests": {"passed": 1}}, "unverified"),
    ("pro", "cancelled", CLEAN, "unverified"),
    ("flash", "failed", None, "failed"),
    ("pro", "cancelled", {**CLEAN, "tests": {**CLEAN["tests"], "failed": 1}}, "failed"),
])
def test_only_a_complete_pro_check_is_a_pass(profile, status, outcome, verdict):
    assert farm_verdict.decide(profile, status, outcome)[0] == verdict


def test_the_outcome_file_is_read_from_the_session_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(farm_verdict.trace_store, "get_trace_dir", lambda sid: str(tmp_path / sid))
    assert farm_verdict.load_outcome("missing") is None
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "run_outcome.json").write_text("{not json", encoding="utf-8")
    assert farm_verdict.load_outcome("broken") is None
    (tmp_path / "good").mkdir()
    (tmp_path / "good" / "run_outcome.json").write_text('{"tests": {}}', encoding="utf-8")
    assert farm_verdict.load_outcome("good") == {"tests": {}}


@pytest.mark.asyncio
async def test_a_failed_run_always_carries_a_reason(world):
    batch = await start_batch(world, serials=["d1"], parallel=1)
    await world.ticks(1)
    sid = world.admitted[0]["session_id"]

    world.finish("d1", "failed")

    item = world.repo.get(batch)["items"][0]
    assert (item["status"], item["verdict"]) == ("failed", "failed")
    assert item["error"] == f"reason of {sid}"


@pytest.mark.parametrize(("log", "expected"), [
    ("Traceback (most recent call last):\n  File x\nsqlite3.OperationalError: disk I/O error\n",
     "The task process crashed: sqlite3.OperationalError: disk I/O error"),
    ("ValueError: early\nExecuting Flash tool: report_task_status({'status': 'failed', "
     "'explanation': 'Login button never appeared'})\nstopping\n", "Login button never appeared"),
    ("nothing useful\n", "The task failed; see "),
])
def test_the_reason_comes_from_the_log(tmp_path, monkeypatch, log, expected):
    path = tmp_path / "stdout.log"
    path.write_text(log, encoding="utf-8")
    monkeypatch.setattr(farm_verdict.trace_store, "get_trace_stdout_log_path", lambda _sid: str(path))
    assert farm_verdict.failure_reason("sid").startswith(expected)


def test_a_missing_log_still_gives_a_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(farm_verdict.trace_store, "get_trace_stdout_log_path",
                        lambda _sid: str(tmp_path / "absent.log"))
    assert "no readable log" in farm_verdict.failure_reason("sid")


@pytest.mark.parametrize("record", [None, False, True])
@pytest.mark.asyncio
async def test_a_farm_run_saves_video_only_when_asked(world, record):
    extra = {} if record is None else {"record_video": record}
    batch = await start_batch(world, serials=["d1"], parallel=1, **extra)
    await world.ticks(1)

    assert world.admitted[0]["record_video"] is bool(record)
    assert world.service.view(world.repo.get(batch))["record_video"] is bool(record)


@pytest.mark.asyncio
async def test_saving_video_needs_the_recording_tools(world):
    world.recorder_available = False

    with pytest.raises(FarmError) as caught:
        await start_batch(world, serials=["d1"], parallel=1, record_video=True)

    assert caught.value.status == 422 and "ffmpeg" in caught.value.detail
    assert world.repo.current() is None
    await start_batch(world, serials=["d1"], parallel=1)  # without video it still runs


@pytest.mark.parametrize(("choice", "expected"), [
    (None, []), (False, ["--without-video-recording-tools"]), (True, ["--with-video-recording-tools"]),
])
def test_the_worker_gets_the_video_choice(choice, expected):
    from artemis.runtime import AdbTarget, current_adb_endpoint

    item = {"device_serial": "d1", "record_video": choice}
    command, _env = TaskQueueService._build_worker_invocation(
        item, "run-key-1234", "sid", "goal", "flash",
        AdbTarget(endpoint=current_adb_endpoint(), serial="d1"))

    assert [part for part in command if "video-recording" in part] == expected


def test_the_worker_command_accepts_both_video_flags():
    from typer.testing import CliRunner

    from artemis.interfaces.cli.main import app

    help_text = CliRunner().invoke(app, ["run", "--help"], env={"COLUMNS": "200"}).output
    assert "--with-video-recording" in help_text and "--without-video-recording" in help_text


def test_an_existing_farm_table_gains_the_video_column(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE farm_batches (id TEXT PRIMARY KEY, goal TEXT NOT NULL, profile TEXT NOT NULL,"
        " verification_level TEXT, explorer_mode TEXT, locked_app_package TEXT,"
        " max_parallel INTEGER NOT NULL, status TEXT NOT NULL, created_at REAL NOT NULL, finished_at REAL)")
    conn.execute("INSERT INTO farm_batches(id,goal,profile,max_parallel,status,created_at)"
                 " VALUES('old','g','flash',1,'finished',1.0)")
    conn.commit()
    conn.close()

    assert FarmRepository(path).get("old")["record_video"] is False


def test_api_validates_input_and_reports_conflicts(world, monkeypatch):
    monkeypatch.setattr(farm_router, "farm_batch_service", world.service)
    app = FastAPI()
    app.include_router(farm_router.router)
    client = TestClient(app)
    good = {"goal": "g", "device_serials": ["d1"], "max_parallel": 1}

    for bad in ({**good, "max_parallel": 0}, {**good, "max_parallel": 21},
                {**good, "max_parallel": "2"}, {**good, "goal": " "},
                {**good, "device_serials": []}, {**good, "device_serials": ["d1", "d1"]},
                {**good, "device_serials": [f"x{i}" for i in range(51)]},
                {**good, "profile": "turbo"}, {**good, "extra": 1}, {**good, "record_video": "yes"}):
        assert client.post("/api/farm/batches", json=bad).status_code == 422, bad

    assert client.get("/api/farm/batches/current").json()["batch"] is None
    created = client.post("/api/farm/batches", json=good)
    assert created.status_code == 201
    assert client.post("/api/farm/batches", json=good).status_code == 409
    batch_id = created.json()["id"]
    assert client.get(f"/api/farm/batches/{batch_id}").json()["counts"] == {"waiting": 1}
    current = client.get("/api/farm/batches/current").json()
    assert current["batch"]["id"] == batch_id
    assert isinstance(current["server_concurrency_limit"], int)
    assert client.post(f"/api/farm/batches/{batch_id}/stop").json()["status"] == "stopping"
    assert client.get("/api/farm/batches/unknown").status_code == 404
    assert client.post("/api/farm/batches/unknown/stop").status_code == 404
