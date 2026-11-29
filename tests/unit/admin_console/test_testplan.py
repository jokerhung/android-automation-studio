"""Test Plan: data, verdicts, runs, the app under test, Excel and the API."""

import asyncio
from contextlib import asynccontextmanager
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import zipfile

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
import pytest

from apps.admin_console.database.connection import db_session
from apps.admin_console.database.repositories.testplan_repository import (
    TestPlanError,
    TestPlanRepository,
)
from apps.admin_console.routers import testplan as testplan_router
from apps.admin_console.services import testplan_excel, testplan_verdict
from apps.admin_console.services.task_admission_service import AdmissionConflict
from apps.admin_console.services.task_queue_service import TaskQueueService
from apps.admin_console.services.testplan_app import ApkStore, AppError, DeviceApps, read_apk
from apps.admin_console.services.testplan_run_service import TestPlanRunService
from apps.admin_console.services.testplan_verdict import Verdict, build_goal, judge_flash, judge_pro

SERIALS = ["d1", "d2", "d3"]
PACKAGE = "com.example.shop"


class FakeApps:
    def __init__(self):
        self.installed = {PACKAGE}
        self.calls: list[tuple] = []
        self.install_error: Exception | None = None
        self.stop_error: Exception | None = None
        self.install_gate: asyncio.Event | None = None

    async def is_installed(self, serial, package):
        self.calls.append(("pm path", serial, package))
        return package in self.installed

    async def force_stop(self, serial, package):
        self.calls.append(("force-stop", serial, package))
        if self.stop_error:
            raise self.stop_error

    async def install(self, serial, path, package, grant):
        self.calls.append(("install", serial, package, grant))
        if self.install_gate:
            await self.install_gate.wait()
        if self.install_error:
            raise self.install_error
        self.installed.add(package)

    def named(self, name):
        return [call for call in self.calls if call[0] == name]


class World:
    """Fake ADB, admission and task queue around a real repository."""

    def __init__(self, tmp_path):
        self.now = 1000.0
        self.devices = {s: SimpleNamespace(serial=s, state="device", is_busy=False)
                        for s in SERIALS}
        self.state = SimpleNamespace(queue_items=[], active_runs={}, cancelled_session_ids=set(),
                                     is_draining=False, is_shutting_down=False)
        self.admitted: list[dict] = []
        self.stopped: list[dict] = []
        self.rejections: dict[str, object] = {}
        self.session_status: dict[str, str] = {}
        self.verdicts: dict[str, Verdict] = {}
        self.apps = FakeApps()
        self.free = True
        self.recorder_available = True
        self.repo = TestPlanRepository(tmp_path / "tp.db", clock=lambda: self.now)
        self.store = ApkStore(
            self.repo, tmp_path / "apks", clock=lambda: self.now,
            parse=lambda path: {"package": PACKAGE, "label": "Shop", "version_name": "2.4.0",
                                "version_code": "240"})
        self.service = self.new_service()

    def new_service(self):
        return TestPlanRunService(
            self.repo,
            runtime_state=self.state,
            admit=self.admit,
            pool=SimpleNamespace(list_devices_async=self.list_devices),
            queue=SimpleNamespace(stop_tasks=self.stop_tasks),
            sessions=SimpleNamespace(get_session_status=self.session_status.get),
            judge=lambda profile, sid, status: self.verdicts.get(
                sid, Verdict("ok", f"seen by {profile}", "agent")),
            apps=self.apps,
            store=self.store,
            hold=self.hold,
            can_record=lambda: self.recorder_available,
            clock=lambda: self.now,
            launch_interval=3.0,
            case_timeout=600,
        )

    @asynccontextmanager
    async def hold(self, serial):
        yield self.free

    async def list_devices(self):
        return list(self.devices.values())

    async def admit(self, goals, **options):
        serial = options["device_serial"]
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

    def suite(self, name="Login", cases=3, project="Shop"):
        found = [p for p in self.repo.list_projects() if p["name"] == project]
        owner = found[0] if found else self.repo.create_project(project)
        suite = self.repo.create_suite(owner["id"], name)
        for number in range(1, cases + 1):
            self.repo.create_case(suite["id"], "", f"step {number}", f"expected {number}")
        return suite["id"]

    async def start(self, suite_id, serial="d1", **options):
        return await self.service.create(suite_id, {"device_serial": serial, **options})

    async def ticks(self, count=1, step=5.0):
        for _ in range(count):
            self.now += step
            await self.service.tick()
            for _ in range(5):
                await asyncio.sleep(0)

    def finish(self, session_id, status="completed"):
        """The worker ended: it leaves the queue and its status is persisted."""
        self.state.queue_items[:] = [
            i for i in self.state.queue_items if i["session_id"] != session_id]
        self.session_status[session_id] = status
        self.service.on_session_finished(session_id, status)

    def run(self, run_id):
        return self.repo.get_run(run_id)

    def results(self, run_id):
        return [(i["status"], i["result"]) for i in self.run(run_id)["items"]]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


async def upload(world, name="shop.apk", data=b"PK-apk"):
    async def chunks():
        yield data

    return await world.store.save(name, chunks())


def refused(status, function, *args):
    with pytest.raises(TestPlanError) as caught:
        function(*args)
    assert caught.value.status == status
    return caught.value.detail


# -- data ---------------------------------------------------------------------


def test_names_and_ids_are_unique_without_regard_to_case(world):
    project = world.repo.create_project("Đăng nhập")
    refused(409, world.repo.create_project, "ĐĂNG NHẬP")
    suite = world.repo.create_suite(project["id"], "Giỏ hàng")
    refused(409, world.repo.create_suite, project["id"], "giỏ HÀNG")
    world.repo.create_case(suite["id"], "Login-1", "s", "e")
    refused(409, world.repo.create_case, suite["id"], "LOGIN-1", "s", "e")
    second = world.repo.create_case(suite["id"], "", "s", "e")
    refused(409, world.repo.update_case, second["id"], "login-1", "s", "e")


def test_automatic_ids_are_not_reused_and_skip_typed_ones(world):
    suite = world.suite(cases=2)
    cases = world.repo.suite_detail(suite)["cases"]
    assert [c["code"] for c in cases] == ["TC-001", "TC-002"]
    world.repo.delete_case(cases[1]["id"])
    assert world.repo.create_case(suite, "", "s", "e")["code"] == "TC-003"
    world.repo.create_case(suite, "tc-010", "s", "e")
    assert world.repo.create_case(suite, "", "s", "e")["code"] == "TC-011"


def test_a_suite_holds_a_limited_number_of_cases(world, monkeypatch):
    monkeypatch.setattr(
        "apps.admin_console.database.repositories.testplan_repository.MAX_CASES", 2)
    suite = world.suite(cases=2)
    refused(422, world.repo.create_case, suite, "", "s", "e")


@pytest.mark.asyncio
async def test_deleting_removes_everything_below_and_refuses_while_running(world):
    suite = world.suite()
    project = world.repo.get_suite(suite)["project_id"]
    run = await world.start(suite)
    refused(409, world.repo.delete_suite, suite)
    refused(409, world.repo.delete_project, project)
    await world.service.stop_run(run["id"])
    world.repo.delete_project(project)
    with db_session(world.repo.db_path) as conn:
        for table in ("tp_projects", "tp_suites", "tp_cases", "tp_runs", "tp_run_items"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table


@pytest.mark.asyncio
async def test_a_run_keeps_its_copy_of_the_cases(world):
    suite = world.suite(cases=2)
    run = await world.start(suite)
    first, second = world.repo.suite_detail(suite)["cases"]
    world.now += 1
    world.repo.update_case(first["id"], "", "changed", "changed")
    world.repo.delete_case(second["id"])
    items = world.run(run["id"])["items"]
    assert [(i["code"], i["step"]) for i in items] == [("TC-001", "step 1"), ("TC-002", "step 2")]
    # The edited case is recognisable as newer than the result.
    assert items[0]["case_updated_at"] != world.repo.suite_detail(suite)["cases"][0]["updated_at"]


def test_saving_a_case_unchanged_keeps_its_result_current(world):
    suite = world.suite(cases=1)
    case = world.repo.suite_detail(suite)["cases"][0]
    world.now += 100
    same = world.repo.update_case(case["id"], case["code"], case["step"], case["expected"])
    assert same["updated_at"] == case["updated_at"]


# -- verdicts -----------------------------------------------------------------


def test_the_prompt_carries_the_case_and_the_report_format():
    flash = build_goal("flash", " do it ", "it works", PACKAGE)
    assert PACKAGE in flash and "do it" in flash and "TESTCASE_RESULT: OK" in flash
    assert "APP UNDER TEST" not in build_goal("flash", "a", "b")
    pro = build_goal("pro", "a", "line one\nline two")
    assert "line one line two" in pro and "exactly one assert check line" in pro
    assert "assert:" not in pro and "TESTCASE_RESULT" not in pro


@pytest.mark.parametrize(("status", "explanation", "report_status", "result"), [
    ("completed", "TESTCASE_RESULT: OK\nSaw the title", "completed", "ok"),
    ("completed", "**TESTCASE_RESULT: ng**\nNo message", "completed", "ng"),
    ("failed", "TESTCASE_RESULT: NG\nThe button is missing", "failed", "ng"),
    ("completed", "It works fine", "completed", "unknown"),
    ("completed", "Summary\nTESTCASE_RESULT: OK", "completed", "unknown"),
    ("completed", "TESTCASE_RESULT: OK\nbut\nTESTCASE_RESULT: NG", "completed", "unknown"),
    ("completed", "TESTCASE_RESULT: OK or NG\n?", "completed", "unknown"),
    ("failed", "TESTCASE_RESULT: OK\nlooks right", "failed", "unknown"),
    ("completed", "TESTCASE_RESULT: OK\nno status", "", "unknown"),
    ("failed", "The model quota ran out", "failed", "unknown"),
])
def test_flash_results_need_the_exact_first_line(status, explanation, report_status, result):
    verdict = judge_flash(status, {"explanation": explanation, "status": report_status}, "x")
    assert verdict.result == result and verdict.reason and verdict.source == "agent"


def test_flash_without_a_report_is_never_ok():
    assert judge_flash("failed", None, "device lost") == Verdict("error", "device lost", "agent")
    assert judge_flash("completed", None, "x").result == "unknown"
    assert judge_flash("completed", {"explanation": "  "}, "x").result == "unknown"


def tests_of(passed=0, failed=0, inconclusive=0, unchecked=0, items=()):
    return {"task_status": "completed", "tests": {
        "passed": passed, "failed": failed, "inconclusive": inconclusive,
        "unchecked": unchecked, "failed_items": list(items)}}


@pytest.mark.parametrize(("status", "outcome", "result"), [
    ("completed", tests_of(passed=1), "ok"),
    ("completed", tests_of(passed=1, failed=1), "ng"),
    ("failed", tests_of(failed=1), "ng"),
    ("completed", tests_of(passed=1, inconclusive=1), "unknown"),
    ("completed", tests_of(passed=1, unchecked=1), "unknown"),
    ("completed", tests_of(), "unknown"),
    ("completed", {**tests_of(passed=1), "task_status": "partial"}, "unknown"),
    ("completed", None, "unknown"),
    ("completed", {"tests": "broken"}, "unknown"),
    ("failed", None, "error"),
    ("failed", tests_of(passed=1), "error"),
])
def test_pro_results_come_from_the_checker(status, outcome, result):
    verdict = judge_pro(status, outcome, [], "crashed")
    assert verdict.result == result and verdict.reason and verdict.source == "checker"


def test_pro_reasons_quote_the_evidence_once_per_check():
    ledger = [
        {"item_text": "a", "status": "passed", "evidence": "first look"},
        {"item_text": "a", "status": "passed", "evidence": "final look"},
    ]
    assert judge_pro("completed", tests_of(passed=1), ledger, "x").reason == "final look"
    failed = tests_of(failed=1, items=[{"item_text": "a", "evidence": "shows 14, not 9"}])
    assert judge_pro("completed", failed, ledger, "x").reason == "shows 14, not 9"


def test_the_flash_report_is_read_from_the_steps(world):
    world.repo.list_projects()  # creates the schema
    report = {"status": "completed", "explanation": "TESTCASE_RESULT: NG\nnot shown"}
    with db_session(world.repo.db_path) as conn, conn:
        conn.execute("INSERT INTO sessions(session_id) VALUES('s1')")
        for number, action in enumerate([
            {"action": "tap", "args": {}}, {"action": "report_task_status", "args": report},
        ]):
            conn.execute(
                "INSERT INTO steps(step_id,session_id,step_number,action_taken) VALUES(?,?,?,?)",
                (f"s{number}", "s1", number, json.dumps(action)))
    assert testplan_verdict.load_report("s1", world.repo.db_path) == report
    assert testplan_verdict.load_report("other", world.repo.db_path) is None
    verdict = testplan_verdict.judge("flash", "s1", "completed", db_path=world.repo.db_path)
    assert (verdict.result, verdict.reason) == ("ng", "not shown")
    assert world.repo.latest_step("s1")["step_number"] == 1


# -- running a suite ----------------------------------------------------------


@pytest.mark.asyncio
async def test_cases_run_one_at_a_time_in_order(world):
    run = await world.start(world.suite())
    await world.ticks(4)
    assert len(world.admitted) == 1, "the next case waits for the previous one"
    for number in range(3):
        task = world.admitted[number]
        assert f"step {number + 1}" in task["goal"] and task["ingress"] == "test_plan"
        assert task["require_explicit_device"] and task["record_video"] is False
        world.finish(task["session_id"])
        await world.ticks(2)
    done = world.run(run["id"])
    assert done["status"] == "finished" and done["done"] == 3
    assert done["tally"]["ok"] == 3
    assert done["items"][0]["verdict_source"] == "agent"
    assert world.apps.calls == [], "keeping the app runs no ADB command"


@pytest.mark.asyncio
async def test_ng_unknown_and_error_do_not_stop_the_suite(world):
    run = await world.start(world.suite())
    for result in ("ng", "unknown", "error"):
        await world.ticks(2)
        session = world.admitted[-1]["session_id"]
        world.verdicts[session] = Verdict(result, "why", "agent")
        world.finish(session)
    await world.ticks()
    assert world.results(run["id"]) == [("done", "ng"), ("done", "unknown"), ("done", "error")]
    assert world.run(run["id"])["status"] == "finished"


@pytest.mark.asyncio
async def test_pro_runs_verify_checkpoints(world):
    await world.start(world.suite(cases=1), profile="pro")
    await world.ticks(2)
    assert world.admitted[0]["verification_level"] == "checkpoints"
    assert "exactly one assert check line" in world.admitted[0]["goal"]
    assert world.admitted[0]["goal"].count("expected 1") == 2  # as the expectation, and on one line


@pytest.mark.asyncio
async def test_suites_on_different_devices_run_side_by_side(world):
    one, two = world.suite("A"), world.suite("B")
    await world.start(one, "d1")
    await world.start(two, "d2")
    await world.ticks(3)
    assert sorted(t["device_serial"] for t in world.admitted) == ["d1", "d2"]


@pytest.mark.asyncio
async def test_one_run_per_device_and_per_suite(world):
    one, two = world.suite("A"), world.suite("B")
    await world.start(one, "d1")
    for suite, serial in ((two, "d1"), (one, "d2")):
        with pytest.raises(TestPlanError) as caught:
            await world.start(suite, serial)
        assert caught.value.status == 409
    # The database refuses it too, whoever asks.
    refused(409, world.repo.create_run, two, {
        "device_serial": "d1", "profile": "flash", "between_cases": "keep",
        "app_source": "none", "case_timeout_seconds": 1})


@pytest.mark.asyncio
async def test_stopping_the_app_happens_before_every_case(world):
    run = await world.start(world.suite(cases=2), between_cases="kill",
                            app_source="package", app_package=PACKAGE)
    assert world.repo.get_suite(run["suite_id"])["app_package"] == PACKAGE
    await world.ticks(2)
    assert len(world.apps.named("force-stop")) == 1 and len(world.admitted) == 1
    world.finish(world.admitted[0]["session_id"])
    await world.ticks(2)
    assert world.apps.named("force-stop") == [("force-stop", "d1", PACKAGE)] * 2
    assert PACKAGE in world.admitted[1]["goal"]


@pytest.mark.asyncio
async def test_a_failed_force_stop_runs_nothing_on_a_dirty_state(world):
    world.apps.stop_error = AppError("adb broke")
    run = await world.start(world.suite(), between_cases="kill",
                            app_source="package", app_package=PACKAGE)
    await world.ticks(2)
    assert world.admitted == []
    assert world.results(run["id"]) == [("done", "error"), ("cancelled", None),
                                        ("cancelled", None)]
    assert world.run(run["id"])["status"] == "failed"
    assert "adb broke" in world.run(run["id"])["error"]


@pytest.mark.asyncio
async def test_the_app_is_not_stopped_while_the_device_is_taken(world):
    await world.start(world.suite(), between_cases="kill",
                      app_source="package", app_package=PACKAGE)
    world.free = False
    await world.ticks(3)
    assert world.apps.named("force-stop") == [] and world.admitted == []
    world.free = True
    world.devices["d1"].is_busy = True
    await world.ticks(3)
    assert world.apps.named("force-stop") == [] and world.admitted == []
    assert world.service.view(world.repo.active_runs()[0])["phase"] == "waiting_device"
    world.devices["d1"].is_busy = False
    await world.ticks()
    assert len(world.admitted) == 1


@pytest.mark.asyncio
async def test_a_queued_task_of_someone_else_makes_the_run_wait(world):
    world.state.queue_items.append(
        {"session_id": "other", "device_serial": "d1", "status": "pending"})
    await world.start(world.suite())
    await world.ticks(3)
    assert world.admitted == []


@pytest.mark.asyncio
@pytest.mark.parametrize("trouble", [
    "locked", "rejected", "crash", "gone", "unauthorized",
])
async def test_an_unusable_device_ends_the_run_without_a_row_of_errors(world, trouble):
    run = await world.start(world.suite())
    if trouble == "locked":
        world.rejections["d1"] = AdmissionConflict("Android device d1 is locked")
    elif trouble == "rejected":
        world.rejections["d1"] = "not accepted"
    elif trouble == "crash":
        world.rejections["d1"] = RuntimeError("boom")
    elif trouble == "gone":
        del world.devices["d1"]
    else:
        world.devices["d1"].state = "unauthorized"
    await world.ticks(3)
    assert world.results(run["id"]) == [("done", "error"), ("cancelled", None),
                                        ("cancelled", None)]
    ended = world.run(run["id"])
    assert ended["status"] == "failed" and ended["error"]
    assert all(item["reason"] for item in ended["items"])


@pytest.mark.asyncio
async def test_an_empty_device_list_fails_nothing(world):
    run = await world.start(world.suite())
    world.devices.clear()
    await world.ticks(3)
    assert world.run(run["id"])["status"] == "running"


@pytest.mark.asyncio
async def test_an_overdue_case_is_stopped_and_waited_for(world):
    run = await world.start(world.suite(cases=2))
    await world.ticks(2)
    session = world.admitted[0]["session_id"]
    await world.ticks(1, step=601)
    assert world.stopped == [{"session_id": session}]
    await world.ticks(3)
    assert len(world.admitted) == 1, "nothing starts until the stopped task has ended"
    assert len(world.stopped) == 1
    world.finish(session, "cancelled")
    first = world.run(run["id"])["items"][0]
    assert (first["status"], first["result"]) == ("done", "error")
    assert "Timed out after 10 minutes" in first["reason"]
    await world.ticks(2)
    assert len(world.admitted) == 2


@pytest.mark.asyncio
async def test_a_phone_lost_during_a_case_stops_it_and_ends_the_run(world):
    run = await world.start(world.suite())
    await world.ticks(2)
    session = world.admitted[0]["session_id"]
    del world.devices["d1"]
    await world.ticks(3)  # 15 s: a network device may only blink
    assert world.stopped == []
    await world.ticks(5)
    assert world.stopped == [{"session_id": session}]
    world.finish(session, "cancelled")
    assert world.results(run["id"]) == [("done", "error"), ("cancelled", None),
                                        ("cancelled", None)]
    ended = world.run(run["id"])
    assert ended["status"] == "failed" and "disconnected" in ended["error"]
    assert len(world.admitted) == 1


@pytest.mark.asyncio
async def test_what_a_blind_agent_concluded_is_not_a_result(world):
    run = await world.start(world.suite(cases=1))
    await world.ticks(2)
    session = world.admitted[0]["session_id"]
    world.devices["d1"].state = "offline"
    await world.ticks(10)
    world.verdicts[session] = Verdict("ng", "nothing appeared", "agent")
    world.finish(session, "completed")
    assert world.results(run["id"]) == [("done", "error")]


@pytest.mark.asyncio
async def test_a_phone_that_comes_back_or_a_silent_adb_stops_nothing(world):
    run = await world.start(world.suite(cases=1))
    await world.ticks(2)
    phone = world.devices.pop("d1")
    await world.ticks(3)
    world.devices["d1"] = phone
    await world.ticks(10)
    world.devices.clear()  # ADB restarting
    await world.ticks(10)
    assert world.stopped == []
    world.devices["d1"] = phone
    await world.ticks(2)
    world.finish(world.admitted[0]["session_id"])
    assert world.results(run["id"]) == [("done", "ok")]


@pytest.mark.asyncio
async def test_stopping_one_run_leaves_the_others_alone(world):
    one = await world.start(world.suite("A"), "d1")
    two = await world.start(world.suite("B"), "d2")
    await world.ticks(3)
    sessions = {t["device_serial"]: t["session_id"] for t in world.admitted}
    view = await world.service.stop_run(one["id"])
    assert view["status"] == "stopping"
    assert world.stopped == [{"session_id": sessions["d1"]}]
    world.finish(sessions["d1"], "cancelled")
    assert world.run(one["id"])["status"] == "cancelled"
    assert world.results(one["id"]) == [("cancelled", None)] * 3
    assert world.run(two["id"])["status"] == "running"


@pytest.mark.asyncio
async def test_stopping_one_session_in_the_workspace_continues_the_suite(world):
    run = await world.start(world.suite(cases=2))
    await world.ticks(2)
    world.finish(world.admitted[0]["session_id"], "cancelled")
    await world.ticks(2)
    assert len(world.admitted) == 2
    assert world.results(run["id"])[0] == ("cancelled", None)


@pytest.mark.asyncio
async def test_stop_all_ends_every_run(world):
    one = await world.start(world.suite("A"), "d1")
    two = await world.start(world.suite("B"), "d2")
    world.service.on_stop_all()
    await world.ticks(2)
    assert world.admitted == []
    assert {world.run(r["id"])["status"] for r in (one, two)} == {"cancelled"}


def test_the_queue_tells_test_plan_before_it_stops_all(monkeypatch):
    told = []
    monkeypatch.setattr(
        TaskQueueService, "_notify_test_plan", staticmethod(lambda *a: told.append(a)))
    monkeypatch.setattr(TaskQueueService, "_notify_phone_farm", staticmethod(lambda *a: None))
    monkeypatch.setattr(TaskQueueService, "_terminate_all_device_owners",
                        classmethod(lambda cls: told.append("killed")))
    monkeypatch.setattr(TaskQueueService, "_kill_all_local_runs", classmethod(lambda cls: None))
    monkeypatch.setattr(TaskQueueService, "ensure_worker_running",
                        classmethod(lambda cls: None))
    TaskQueueService._stop_all_tasks()
    assert told == [("on_stop_all",), "killed"]


def test_stopping_tasks_never_kills_the_server_that_holds_a_device(monkeypatch):
    mine = SimpleNamespace(pid=os.getpid(), session_id=None, device_id="d1",
                           process_created_at=0.0, ingress="test_plan")
    killed = []
    lock = "apps.admin_console.services.task_queue_service.DeviceExecutionLock"
    monkeypatch.setattr(f"{lock}.get_active_owners", staticmethod(lambda: {"d1": mine}))
    monkeypatch.setattr(f"{lock}.get_active_owner", staticmethod(lambda *a: mine))
    monkeypatch.setattr(f"{lock}.is_active_owner", staticmethod(lambda *a: True))
    monkeypatch.setattr(TaskQueueService, "_stop_worker_gracefully",
                        classmethod(lambda cls, *a, **k: killed.append(a) or (True, False)))
    TaskQueueService._terminate_all_device_owners()
    assert TaskQueueService._resolve_stop_owner({"d1": mine}, None, "d1") is None
    assert killed == []


@pytest.mark.asyncio
async def test_a_task_that_leaves_the_queue_silently_is_still_judged(world):
    run = await world.start(world.suite(cases=2))
    await world.ticks(2)
    session = world.admitted[0]["session_id"]
    world.state.queue_items.clear()
    world.session_status[session] = "completed"
    await world.ticks(2)
    assert world.results(run["id"])[0] == ("done", "ok")
    assert len(world.admitted) == 2


@pytest.mark.asyncio
async def test_a_restart_interrupts_what_was_open_and_restarts_nothing(world):
    run = await world.start(world.suite())
    await world.ticks(2)
    restarted = world.new_service()
    world.state.queue_items.clear()
    await restarted.start()
    await restarted.stop()
    assert world.run(run["id"])["status"] == "interrupted"
    assert world.results(run["id"]) == [("interrupted", None)] * 3
    assert len(world.admitted) == 1


@pytest.mark.asyncio
async def test_workers_killed_by_a_shutdown_are_not_judged(world):
    run = await world.start(world.suite())
    await world.ticks(2)
    world.state.is_shutting_down = True
    world.finish(world.admitted[0]["session_id"], "cancelled")
    assert world.results(run["id"])[0] == ("dispatched", None)


@pytest.mark.asyncio
async def test_a_verdict_that_cannot_be_read_is_unknown(world):
    run = await world.start(world.suite(cases=1))
    await world.ticks(2)

    def broken(*_):
        raise OSError("disk")

    world.service.judge = broken
    world.finish(world.admitted[0]["session_id"])
    assert world.results(run["id"]) == [("done", "unknown")]


@pytest.mark.asyncio
@pytest.mark.parametrize(("serial", "options", "status"), [
    ("nope", {}, 422),
    ("d1", {"between_cases": "kill"}, 422),
    ("d1", {"app_source": "package", "app_package": "bad name; rm -rf /"}, 422),
    ("d1", {"app_source": "package", "app_package": "com.not.installed"}, 422),
    ("d1", {"app_source": "apk", "apk_id": "missing"}, 422),
])
async def test_bad_run_requests_create_nothing(world, serial, options, status):
    suite = world.suite()
    with pytest.raises(TestPlanError) as caught:
        await world.start(suite, serial, **options)
    assert caught.value.status == status
    assert world.repo.active_runs() == []


@pytest.mark.asyncio
async def test_a_run_needs_cases_a_video_tool_and_a_server_that_accepts_work(world):
    empty = world.suite("Empty", cases=0)
    full = world.suite("Full")
    world.recorder_available = False
    for suite, options in ((empty, {}), (full, {"record_video": True})):
        with pytest.raises(TestPlanError):
            await world.start(suite, **options)
    world.state.is_draining = True
    with pytest.raises(TestPlanError) as caught:
        await world.start(full)
    assert caught.value.status == 409


# -- the app under test -------------------------------------------------------


@pytest.mark.asyncio
async def test_an_apk_is_installed_once_before_the_first_case(world):
    apk = await upload(world)
    run = await world.start(world.suite(cases=2), app_source="apk", apk_id=apk["id"],
                            grant_permissions=True)
    assert run["status"] == "preparing" and run["app_package"] == PACKAGE
    assert (run["app_version_name"], run["app_version_code"]) == ("2.4.0", "240")
    for _ in range(2):
        await world.ticks(3)
        world.finish(world.admitted[-1]["session_id"])
    await world.ticks()
    assert world.apps.named("install") == [("install", "d1", PACKAGE, True)]
    assert world.run(run["id"])["status"] == "finished"


@pytest.mark.asyncio
async def test_a_failed_install_marks_every_case_and_runs_none(world):
    apk = await upload(world)
    world.apps.install_error = AppError("INSTALL_FAILED_UPDATE_INCOMPATIBLE")
    run = await world.start(world.suite(), app_source="apk", apk_id=apk["id"])
    await world.ticks(3)
    assert world.admitted == []
    assert world.results(run["id"]) == [("done", "error")] * 3
    ended = world.run(run["id"])
    assert ended["status"] == "failed" and "UPDATE_INCOMPATIBLE" in ended["error"]


@pytest.mark.asyncio
async def test_installing_waits_for_the_device_and_does_not_block_others(world):
    apk = await upload(world)
    world.apps.install_gate = asyncio.Event()
    slow = await world.start(world.suite("A"), "d1", app_source="apk", apk_id=apk["id"])
    await world.start(world.suite("B"), "d2")
    await world.ticks(3)
    assert [t["device_serial"] for t in world.admitted] == ["d2"]
    assert world.service.view(world.run(slow["id"]))["phase"] == "installing"
    world.apps.install_gate.set()
    await world.ticks(3)
    assert sorted(t["device_serial"] for t in world.admitted) == ["d1", "d2"]


@pytest.mark.asyncio
@pytest.mark.parametrize("started", [True, False])
async def test_stopping_during_an_install_cancels_the_run(world, started):
    apk = await upload(world)
    world.apps.install_gate = asyncio.Event()
    run = await world.start(world.suite(), app_source="apk", apk_id=apk["id"])
    if started:
        await world.ticks(2)
    else:
        world.now += 5
        await world.service.tick()  # the install task exists but has not run yet
    await world.service.stop_run(run["id"])
    await world.ticks(3)
    assert world.run(run["id"])["status"] == "cancelled"
    assert world.results(run["id"]) == [("cancelled", None)] * 3
    assert world.admitted == []


@pytest.mark.asyncio
async def test_installing_waits_while_the_device_is_taken(world):
    apk = await upload(world)
    world.free = False
    await world.start(world.suite(), app_source="apk", apk_id=apk["id"])
    await world.ticks(4)
    assert world.apps.named("install") == []
    assert world.service.view(world.repo.active_runs()[0])["phase"] == "waiting_device"


@pytest.mark.asyncio
async def test_uploads_are_checked_named_safely_and_hashed(world):
    saved = await upload(world, "..\\..\\evil/../shop.APK")
    assert saved["filename"] == "shop.APK" and len(saved["sha256"]) == 64
    assert world.store.path(saved["id"]).parent == world.store.directory
    for name, data, status in (("a.aab", b"x", 422), ("a.apk", b"", 422)):
        with pytest.raises(TestPlanError) as caught:
            await upload(world, name, data)
        assert caught.value.status == status
    world.store.max_bytes = 3
    with pytest.raises(TestPlanError) as caught:
        await upload(world, "big.apk", b"12345")
    assert caught.value.status == 413
    assert sorted(f.name for f in world.store.directory.iterdir()) == [f"{saved['id']}.apk"]


@pytest.mark.asyncio
async def test_uploads_can_be_turned_off(world, monkeypatch):
    monkeypatch.setenv("ARTEMIS_TEST_PLAN_APK_UPLOAD", "0")
    with pytest.raises(TestPlanError) as caught:
        await upload(world)
    assert caught.value.status == 403


def test_an_unreadable_apk_is_refused(tmp_path):
    for name, content in (("text.apk", b"not a zip"), ("zip.apk", None)):
        path = tmp_path / name
        if content is None:
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("readme.txt", "hi")
        else:
            path.write_bytes(content)
        refused(422, read_apk, path)


@pytest.mark.asyncio
async def test_the_bundled_helper_apk_is_read():
    from artemis.runtime.helper_manager import BUNDLED_APK_PATH

    if not BUNDLED_APK_PATH.is_file():
        pytest.skip("no bundled APK in this checkout")
    assert read_apk(BUNDLED_APK_PATH)["package"] == "com.artemis.helper"


@pytest.mark.asyncio
async def test_unused_uploads_expire_but_not_while_a_run_needs_them(world):
    used, idle = await upload(world), await upload(world)
    run = await world.start(world.suite(), app_source="apk", apk_id=used["id"])
    world.now += 25 * 3600
    world.store.cleanup()
    assert world.store.path(used["id"]).exists() and not world.store.path(idle["id"]).exists()
    refused(422, world.store.get, idle["id"])
    await world.service.stop_run(run["id"])
    world.store.cleanup()
    assert not world.store.path(used["id"]).exists()
    assert world.run(run["id"])["app_version_name"] == "2.4.0", "history keeps the version"


class FakeAdb:
    def __init__(self, answers):
        self.answers = answers
        self.commands: list[tuple] = []

    async def __call__(self, serial, *args, timeout):
        self.commands.append(args)
        for prefix, answer in self.answers.items():
            if " ".join(args).startswith(prefix):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return 0, "", ""


PRESENT = (0, "package:/data/app/base.apk\n", "")


@pytest.mark.asyncio
async def test_adb_install_never_uninstalls_or_downgrades(tmp_path):
    adb = FakeAdb({"install": (0, "Success\n", ""), "shell pm path": PRESENT})
    await DeviceApps(adb).install("d1", tmp_path / "a.apk", PACKAGE, grant=False)
    await DeviceApps(adb).install("d1", tmp_path / "a.apk", PACKAGE, grant=True)
    installs = [c for c in adb.commands if c[0] == "install"]
    assert installs[0] == ("install", "-r", str(tmp_path / "a.apk"))
    assert installs[1][:3] == ("install", "-r", "-g")
    flat = " ".join(" ".join(c) for c in adb.commands)
    assert "uninstall" not in flat and " -d " not in flat


@pytest.mark.asyncio
@pytest.mark.parametrize(("answer", "text"), [
    ((1, "", "Failure [INSTALL_FAILED_VERSION_DOWNGRADE]"), "newer version"),
    ((0, "Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: x]", ""), "another key"),
    ((1, "", "adb: error: failed"), "adb: error"),
    (TimeoutError(), "did not answer"),
])
async def test_install_failures_explain_themselves(tmp_path, answer, text):
    apps = DeviceApps(FakeAdb({"install": answer, "shell pm path": PRESENT}))
    with pytest.raises(AppError, match=text):
        await apps.install("d1", tmp_path / "a.apk", PACKAGE, grant=False)


@pytest.mark.asyncio
async def test_force_stop_checks_the_package_first():
    adb = FakeAdb({"shell pm path": (1, "", "")})
    with pytest.raises(AppError, match="not installed"):
        await DeviceApps(adb).force_stop("d1", PACKAGE)
    assert all("force-stop" not in c for c in adb.commands)
    with pytest.raises(AppError, match="valid"):
        await DeviceApps(adb).force_stop("d1", "a;reboot")
    offline = DeviceApps(FakeAdb({"shell pm path": (1, "", "error: device offline")}))
    with pytest.raises(AppError, match="offline"):
        await offline.is_installed("d1", PACKAGE)


# -- Excel --------------------------------------------------------------------


def sheet_bytes(rows, title="TestCases"):
    workbook = Workbook()
    workbook.active.title = title
    for row in rows:
        workbook.active.append(row)
    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def parsed(rows):
    return testplan_excel.parse_workbook(sheet_bytes(rows))


def test_an_export_imports_back_unchanged(world):
    rows = [
        {"code": "TC-001", "step": "Mở app\nBấm \"Đăng nhập\"", "expected": "=1+1",
         "result": "ok", "reason": "@SUM(A1)", "status": "done"},
        {"code": "007", "step": "+84 900", "expected": "-1 lỗi", "result": None,
         "reason": None, "status": "never"},
    ]
    data = testplan_excel.export_workbook(rows, [("Project", "=cmd")])
    imported, errors = testplan_excel.parse_workbook(data)
    assert errors == []
    assert [(r["code"], r["step"], r["expected"]) for r in imported] == [
        (r["code"], r["step"], r["expected"]) for r in rows]
    book = load_workbook(io.BytesIO(data))
    assert book.sheetnames == ["TestCases", "Info"]
    for sheet in book:
        assert all(cell.data_type != "f" for row in sheet for cell in row), "no formulas"
    assert [c.value for c in book["TestCases"][2]][3:] == ["OK", "@SUM(A1)", "Xong"]
    assert book["TestCases"].freeze_panes == "A2"


def test_export_cleans_what_excel_refuses():
    row = {"code": "A", "step": "bell\x07", "expected": "e", "result": "unknown",
           "reason": "x" * 40_000, "status": "done"}
    sheet = load_workbook(io.BytesIO(
        testplan_excel.export_workbook([row], [], lang="en")))["TestCases"]
    assert sheet["B2"].value == "bell"
    assert len(sheet["E2"].value) == 32_767 and sheet["E2"].value.endswith("[cắt bớt / truncated]")
    assert (sheet["D2"].value, sheet["F2"].value) == ("UNKNOWN", "Done")


def test_the_template_has_only_the_header_and_a_guide():
    book = load_workbook(io.BytesIO(testplan_excel.template_workbook()))
    assert book.sheetnames == ["TestCases", "Guide"]
    assert book["TestCases"].max_row == 1
    refused(422, testplan_excel.parse_workbook, testplan_excel.template_workbook())


def test_columns_are_found_by_name():
    rows, errors = parsed([
        ["note", "expected", "STEP", "result"],
        ["x", "e1", "s1", "NG"],
        [None, None, None, None],
        ["y", 2.0, 3, None],
    ])
    assert errors == []
    assert [(r["code"], r["step"], r["expected"], r["line"]) for r in rows] == [
        ("", "s1", "e1", 2), ("", "3", "2", 4)]


def test_row_errors_carry_the_excel_row_number():
    _, errors = parsed([
        ["ID", "Step", "Expected"],
        ["A", "s", ""],
        ["B", "", "e"],
        ["a", "s", "e"],
        ["C" * 41, "s" * 4001, "e"],
    ])
    assert [e["line"] for e in errors] == [2, 3, 4, 5, 5]


@pytest.mark.parametrize(("data", "status"), [
    (b"not a workbook", 422),
    (b"x" * (5 * 1024 * 1024 + 1), 413),
    (sheet_bytes([["ID", "Step", "Expected"]], title="Other"), 422),
    (sheet_bytes([["ID", "Step"]]), 422),
    (sheet_bytes([["Step", "Step", "Expected"]]), 422),
    (sheet_bytes([["ID", "Step", "Expected"]]), 422),
    (sheet_bytes([["Step", "Expected"], *[["s", "e"]] * 501]), 422),
], ids=["not-xlsx", "too-large", "no-sheet", "no-column", "double-column", "empty", "too-many"])
def test_bad_files_are_refused(data, status):
    refused(status, testplan_excel.parse_workbook, data)


def test_a_file_that_unpacks_too_large_is_refused(monkeypatch):
    monkeypatch.setattr(testplan_excel, "MAX_UNPACKED_BYTES", 100)
    refused(413, testplan_excel.parse_workbook, sheet_bytes([["Step", "Expected"], ["s", "e"]]))


def row(code, step="s", expected="e"):
    return {"code": code, "step": step, "expected": expected}


def board(world, suite):
    return [(c["code"], c["step"]) for c in world.repo.suite_detail(suite)["cases"]]


def test_merge_updates_adds_and_keeps(world):
    suite = world.suite(cases=3)
    before = world.repo.suite_detail(suite)["cases"]
    rows = [row("tc-002", "new", "expected 2"), row("", "added"), row("X-1", "typed"),
            row("TC-003", "step 3", "expected 3")]
    plan, revision = world.repo.preview_import(suite, rows, "merge")
    assert plan.counts() == {"added": 2, "updated": 1, "unchanged": 1, "removed": 0}
    assert board(world, suite)[1] == ("TC-002", "step 2"), "a preview writes nothing"
    world.now += 5
    world.repo.apply_import(suite, rows, "merge", revision)
    assert board(world, suite) == [
        ("TC-001", "step 1"), ("tc-002", "new"), ("TC-003", "step 3"),
        ("TC-004", "added"), ("X-1", "typed")]
    after = world.repo.suite_detail(suite)["cases"]
    assert after[2]["updated_at"] == before[2]["updated_at"], "unchanged stays current"
    assert after[1]["id"] == before[1]["id"]


def test_replace_makes_the_suite_match_the_file(world):
    suite = world.suite(cases=3)
    ids = {c["code"]: c["id"] for c in world.repo.suite_detail(suite)["cases"]}
    rows = [row("TC-003", "step 3", "expected 3"), row("TC-009"), row("TC-001", "changed")]
    plan, revision = world.repo.preview_import(suite, rows, "replace")
    assert [c["code"] for c in plan.removed] == ["TC-002"]
    world.repo.apply_import(suite, rows, "replace", revision)
    assert board(world, suite) == [("TC-003", "step 3"), ("TC-009", "s"), ("TC-001", "changed")]
    assert world.repo.suite_detail(suite)["cases"][0]["id"] == ids["TC-003"]
    assert world.repo.create_case(suite, "", "s", "e")["code"] == "TC-010"


def test_an_automatic_id_avoids_the_ids_in_the_file(world):
    suite = world.suite(cases=0)
    rows = [row("", "first"), row("TC-001", "second")]
    _, revision = world.repo.preview_import(suite, rows, "merge")
    world.repo.apply_import(suite, rows, "merge", revision)
    assert sorted(board(world, suite)) == [("TC-001", "second"), ("TC-002", "first")]


def test_an_import_needs_the_suite_it_previewed(world):
    suite = world.suite(cases=1)
    _, revision = world.repo.preview_import(suite, [row("A")], "merge")
    world.repo.create_case(suite, "", "s", "e")
    refused(409, world.repo.apply_import, suite, [row("A")], "merge", revision)
    assert len(board(world, suite)) == 2


def test_an_import_over_the_limit_changes_nothing(world, monkeypatch):
    monkeypatch.setattr(
        "apps.admin_console.database.repositories.testplan_repository.MAX_CASES", 2)
    suite = world.suite(cases=2)
    _, revision = world.repo.preview_import(suite, [row("A")], "merge")
    refused(422, world.repo.apply_import, suite, [row("A")], "merge", revision)
    assert len(board(world, suite)) == 2


# -- API ----------------------------------------------------------------------


@pytest.fixture
def client(world, monkeypatch):
    monkeypatch.setattr(testplan_router, "testplan_repo", world.repo)
    monkeypatch.setattr(testplan_router, "testplan_run_service", world.service)
    monkeypatch.setattr(testplan_router, "apk_store", world.store)
    app = FastAPI()
    app.include_router(testplan_router.router)
    with TestClient(app) as test_client:
        yield test_client


BINARY = {"content-type": "application/octet-stream"}


def test_the_api_end_to_end(world, client):
    base = "/api/test-plan"
    project = client.post(f"{base}/projects", json={"name": " App ", "description": "d"}).json()
    assert project["name"] == "App"
    assert client.post(f"{base}/projects", json={"name": "app"}).status_code == 409
    assert client.post(f"{base}/projects", json={"name": "  "}).status_code == 422
    suite = client.post(
        f"{base}/projects/{project['id']}/suites", json={"name": "Đăng nhập"}).json()
    url = f"{base}/suites/{suite['id']}"
    case = client.post(f"{url}/cases", json={"step": "a\r\nb", "expected": "e"}).json()
    assert (case["code"], case["step"]) == ("TC-001", "a\nb")
    assert client.post(f"{url}/cases", json={"step": " ", "expected": "e"}).status_code == 422
    assert client.put(f"{base}/cases/{case['id']}",
                      json={"step": "x", "expected": "y"}).json()["code"] == "TC-001"

    data = sheet_bytes([["ID", "Step", "Expected"], ["", "s2", "e2"]])
    assert client.post(f"{url}/import", content=data,
                       headers={"content-type": "text/plain"}).status_code == 415
    preview = client.post(f"{url}/import", content=data, headers=BINARY).json()
    assert preview["counts"]["added"] == 1 and not preview["applied"]
    assert client.post(f"{url}/import?dry_run=false", content=data,
                       headers=BINARY).status_code == 422
    applied = client.post(f"{url}/import?dry_run=false&revision={preview['revision']}",
                          content=data, headers=BINARY)
    assert applied.json()["applied"]
    assert client.post(f"{url}/import?dry_run=false&revision={preview['revision']}",
                       content=data, headers=BINARY).status_code == 409
    broken = sheet_bytes([["Step", "Expected"], ["s", ""]])
    assert client.post(f"{url}/import", content=broken,
                       headers=BINARY).json()["errors"][0]["line"] == 2
    assert client.post(f"{url}/import?dry_run=false&revision=9", content=broken,
                       headers=BINARY).status_code == 422
    assert client.post(f"{url}/import", content=b"x" * (6 * 1024 * 1024),
                       headers=BINARY).status_code == 413

    started = client.post(f"{url}/runs", json={"device_serial": "d1"})
    assert started.status_code == 201
    run_id = started.json()["id"]
    assert client.get(f"{base}/runs/active").json()["runs"][0]["suite_name"] == "Đăng nhập"
    assert client.get(f"{base}/projects").json()["projects"][0]["running_count"] == 1
    listed = client.get(f"{base}/projects/{project['id']}/suites").json()["suites"][0]
    assert listed["active_run"]["total"] == 2
    assert client.delete(url).status_code == 409
    assert client.post(f"{base}/runs/{run_id}/stop").json()["status"] == "cancelled"

    for query in ("", f"?run_id={run_id}&lang=en"):
        export = client.get(f"{url}/export{query}")
        assert export.status_code == 200
        assert "App_%C4%90%C4%83ng%20nh%E1%BA%ADp_" in export.headers["content-disposition"]
        assert load_workbook(io.BytesIO(export.content))["TestCases"].max_row == 3
    assert client.get(f"{url}/export?run_id=nope").status_code == 404
    assert client.get(f"{base}/excel-template").status_code == 200

    uploaded = client.post(f"{base}/apks?filename=shop.apk", content=b"PK", headers=BINARY)
    assert uploaded.status_code == 201 and uploaded.json()["package"] == PACKAGE
    assert client.post(f"{base}/apks?filename=shop.apk", content=b"PK").status_code == 415
    assert client.get(f"{base}/apks/config").json()["enabled"]
    assert client.get(f"{base}/apks/{uploaded.json()['id']}").status_code == 200

    assert client.delete(url).status_code == 204
    assert client.delete(f"{base}/projects/{project['id']}").status_code == 204
    assert client.get(url).status_code == 404


@pytest.mark.asyncio
async def test_an_edited_case_exports_without_its_old_result(world, client):
    suite = world.suite(cases=2)
    await world.start(suite)
    for _ in range(2):
        await world.ticks(2)
        world.finish(world.admitted[-1]["session_id"])
    case = world.repo.suite_detail(suite)["cases"][0]
    world.now += 1
    world.repo.update_case(case["id"], "", "other step", "other")
    world.repo.create_case(suite, "", "new", "new")
    sheet = load_workbook(io.BytesIO(
        client.get(f"/api/test-plan/suites/{suite}/export").content))["TestCases"]
    assert [(sheet[f"D{n}"].value, sheet[f"F{n}"].value) for n in (2, 3, 4)] == [
        (None, "Đã sửa"), ("OK", "Xong"), (None, "Chưa chạy")]


# -- the real server's import order -------------------------------------------

PROBE = """
import sys
import apps.admin_console.server as server
from apps.admin_console.services.task_queue_service import TaskQueueService

told = []
server.testplan_run_service.on_stop_all = lambda: told.append("test plan")
server.farm_batch_service.on_stop_all = lambda: told.append("phone farm")
TaskQueueService._notify_test_plan("on_stop_all")
TaskQueueService._notify_phone_farm("on_stop_all")
print("TOLD", told)
"""


def test_queue_events_reach_the_runners_the_server_actually_uses(tmp_path):
    """``import admin_console`` succeeds only after the server has loaded, and
    then builds a second copy of every service. The queue must not talk to it."""
    root = Path(__file__).resolve().parents[3]
    result = subprocess.run(
        [sys.executable, "-c", PROBE], cwd=root, capture_output=True, text=True,
        encoding="utf-8", timeout=240,
        env={**os.environ, "ARTEMIS_APP_DIR": str(tmp_path), "PYTHONUTF8": "1"})
    assert "TOLD ['test plan', 'phone farm']" in result.stdout, result.stdout + result.stderr
