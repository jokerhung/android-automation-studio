"""Test Plan projects, suites, cases and runs."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
import re
import sqlite3
import time
from typing import Any
import unicodedata
import uuid

from artemis.config import DB_PATH

try:
    from admin_console.database.connection import db_session
except ImportError:
    from apps.admin_console.database.connection import db_session

ACTIVE_RUN = ("preparing", "running", "stopping")
OPEN_ITEM = ("waiting", "dispatched")
RESULTS = ("ok", "ng", "unknown", "error")
MAX_CASES = 500
AUTO_CODE = re.compile(r"^TC-(\d+)$", re.IGNORECASE)


class TestPlanError(Exception):
    """An expected refusal, with the HTTP status that describes it."""

    __test__ = False  # not a pytest class

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


@dataclass
class ImportPlan:
    """What importing ``rows`` into a suite would change."""

    added: list[dict] = field(default_factory=list)
    updated: list[tuple[dict, dict]] = field(default_factory=list)  # (case, row)
    unchanged: list[tuple[dict, dict]] = field(default_factory=list)
    removed: list[dict] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return {name: len(getattr(self, name))
                for name in ("added", "updated", "unchanged", "removed")}


def text_key(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold()


def plan_import(cases: list[dict], rows: list[dict], mode: str) -> ImportPlan:
    """Match rows to cases by ID. ``rows`` have distinct non-blank codes."""
    plan = ImportPlan()
    existing = {text_key(case["code"]): case for case in cases}
    matched = set()
    for row in rows:
        case = existing.get(text_key(row["code"])) if row["code"] else None
        if case is None:
            plan.added.append(row)
            continue
        matched.add(case["id"])
        same = all(case[name] == row[name] for name in ("code", "step", "expected"))
        (plan.unchanged if same else plan.updated).append((case, row))
    if mode == "replace":
        plan.removed = [case for case in cases if case["id"] not in matched]
    return plan


def _marks(values) -> str:
    return ",".join("?" * len(values))


class TestPlanRepository:
    __test__ = False  # not a pytest class

    def __init__(self, db_path: Path | None = None, clock=time.time):
        self.db_path = db_path or DB_PATH
        self.clock = clock

    @contextmanager
    def _read(self):
        with db_session(self.db_path) as conn:
            yield conn

    @contextmanager
    def _write(self):
        """One transaction that holds the write lock from its first read."""
        with db_session(self.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.rollback()
                raise
            conn.commit()

    @staticmethod
    def _one(conn, query: str, args: tuple, missing: str) -> dict[str, Any]:
        row = conn.execute(query, args).fetchone()
        if row is None:
            raise TestPlanError(404, missing)
        return dict(row)

    def _project(self, conn, project_id: str) -> dict[str, Any]:
        return self._one(conn, "SELECT * FROM tp_projects WHERE id=?", (project_id,),
                         "Project not found")

    def _suite(self, conn, suite_id: str) -> dict[str, Any]:
        return self._one(conn, "SELECT * FROM tp_suites WHERE id=?", (suite_id,),
                         "Test suite not found")

    def _case(self, conn, case_id: str) -> dict[str, Any]:
        return self._one(conn, "SELECT * FROM tp_cases WHERE id=?", (case_id,),
                         "Test case not found")

    @staticmethod
    def _cases(conn, suite_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM tp_cases WHERE suite_id=? ORDER BY position, created_at", (suite_id,))
        return [dict(row) for row in rows]

    # -- projects ----------------------------------------------------------

    def list_projects(self) -> list[dict[str, Any]]:
        with self._read() as conn:
            rows = conn.execute(
                "SELECT p.*,"
                " (SELECT COUNT(*) FROM tp_suites s WHERE s.project_id=p.id) AS suite_count,"
                " (SELECT COUNT(*) FROM tp_cases c JOIN tp_suites s ON s.id=c.suite_id"
                "  WHERE s.project_id=p.id) AS case_count,"
                " (SELECT COUNT(*) FROM tp_runs r JOIN tp_suites s ON s.id=r.suite_id"
                f"  WHERE s.project_id=p.id AND r.status IN ({_marks(ACTIVE_RUN)})) AS running_count"
                " FROM tp_projects p ORDER BY p.created_at",
                ACTIVE_RUN,
            )
            return [dict(row) for row in rows]

    def get_project(self, project_id: str) -> dict[str, Any]:
        with self._read() as conn:
            return self._project(conn, project_id)

    def create_project(self, name: str, description: str = "") -> dict[str, Any]:
        project_id = str(uuid.uuid4())
        try:
            with self._write() as conn:
                conn.execute(
                    "INSERT INTO tp_projects(id,name,name_key,description,created_at)"
                    " VALUES(?,?,?,?,?)",
                    (project_id, name, text_key(name), description, self.clock()),
                )
        except sqlite3.IntegrityError as exc:
            raise TestPlanError(409, "A project with this name already exists") from exc
        return self.get_project(project_id)

    def delete_project(self, project_id: str) -> None:
        with self._write() as conn:
            self._project(conn, project_id)
            suites = [row["id"] for row in conn.execute(
                "SELECT id FROM tp_suites WHERE project_id=?", (project_id,))]
            for suite_id in suites:
                self._delete_suite(conn, suite_id)
            conn.execute("DELETE FROM tp_projects WHERE id=?", (project_id,))

    # -- suites ------------------------------------------------------------

    def list_suites(self, project_id: str) -> list[dict[str, Any]]:
        with self._read() as conn:
            self._project(conn, project_id)
            suites = [dict(row) for row in conn.execute(
                "SELECT s.*, (SELECT COUNT(*) FROM tp_cases c WHERE c.suite_id=s.id)"
                " AS case_count FROM tp_suites s WHERE s.project_id=? ORDER BY s.created_at",
                (project_id,))]
            for suite in suites:
                active = conn.execute(
                    f"SELECT * FROM tp_runs WHERE suite_id=? AND status IN ({_marks(ACTIVE_RUN)})",
                    (suite["id"], *ACTIVE_RUN)).fetchone()
                latest = conn.execute(
                    "SELECT * FROM tp_runs WHERE suite_id=? ORDER BY created_at DESC LIMIT 1",
                    (suite["id"],)).fetchone()
                suite["active_run"] = self._summary(conn, active)
                suite["last_run"] = self._summary(conn, latest)
            return suites

    def get_suite(self, suite_id: str) -> dict[str, Any]:
        with self._read() as conn:
            return self._suite(conn, suite_id)

    def suite_detail(self, suite_id: str) -> dict[str, Any]:
        with self._read() as conn:
            suite = self._suite(conn, suite_id)
            project = self._project(conn, suite["project_id"])
            runs = conn.execute(
                "SELECT * FROM tp_runs WHERE suite_id=? ORDER BY created_at DESC LIMIT 50",
                (suite_id,)).fetchall()
            return {
                "suite": suite,
                "project": project,
                "cases": self._cases(conn, suite_id),
                "latest_run": self._full_run(conn, runs[0]) if runs else None,
                "runs": [self._summary(conn, row) for row in runs],
            }

    def create_suite(self, project_id: str, name: str) -> dict[str, Any]:
        suite_id = str(uuid.uuid4())
        try:
            with self._write() as conn:
                self._project(conn, project_id)
                conn.execute(
                    "INSERT INTO tp_suites(id,project_id,name,name_key,created_at)"
                    " VALUES(?,?,?,?,?)",
                    (suite_id, project_id, name, text_key(name), self.clock()),
                )
        except sqlite3.IntegrityError as exc:
            raise TestPlanError(409, "This project already has a suite with this name") from exc
        return self.get_suite(suite_id)

    def _delete_suite(self, conn, suite_id: str) -> None:
        active = conn.execute(
            f"SELECT 1 FROM tp_runs WHERE suite_id=? AND status IN ({_marks(ACTIVE_RUN)})",
            (suite_id, *ACTIVE_RUN)).fetchone()
        if active:
            raise TestPlanError(409, "A suite that is running cannot be deleted; stop it first")
        conn.execute(
            "DELETE FROM tp_run_items WHERE run_id IN (SELECT id FROM tp_runs WHERE suite_id=?)",
            (suite_id,))
        conn.execute("DELETE FROM tp_runs WHERE suite_id=?", (suite_id,))
        conn.execute("DELETE FROM tp_cases WHERE suite_id=?", (suite_id,))
        conn.execute("DELETE FROM tp_suites WHERE id=?", (suite_id,))

    def delete_suite(self, suite_id: str) -> None:
        with self._write() as conn:
            self._suite(conn, suite_id)
            self._delete_suite(conn, suite_id)

    def set_suite_package(self, suite_id: str, package: str) -> None:
        with self._write() as conn:
            conn.execute("UPDATE tp_suites SET app_package=? WHERE id=?", (package, suite_id))

    # -- cases -------------------------------------------------------------

    @staticmethod
    def _touch(conn, suite_id: str) -> None:
        conn.execute("UPDATE tp_suites SET revision=revision+1 WHERE id=?", (suite_id,))

    @staticmethod
    def _next_code(conn, suite_id: str, taken: set[str]) -> str:
        """The next unused ``TC-nnn``; a number is not reused after a delete."""
        number = conn.execute(
            "SELECT next_case_number FROM tp_suites WHERE id=?", (suite_id,)).fetchone()[0]
        while text_key(f"TC-{number:03d}") in taken:
            number += 1
        conn.execute("UPDATE tp_suites SET next_case_number=? WHERE id=?", (number + 1, suite_id))
        return f"TC-{number:03d}"

    @staticmethod
    def _pass_code(conn, suite_id: str, code: str) -> None:
        match = AUTO_CODE.match(code)
        if match and len(match[1]) <= 9:
            conn.execute(
                "UPDATE tp_suites SET next_case_number=MAX(next_case_number, ?) WHERE id=?",
                (int(match[1]) + 1, suite_id))

    def _insert_case(self, conn, suite_id, code, step, expected, position) -> str:
        case_id, now = str(uuid.uuid4()), self.clock()
        conn.execute(
            "INSERT INTO tp_cases(id,suite_id,code,code_key,step,expected,position,"
            "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (case_id, suite_id, code, text_key(code), step, expected, position, now, now))
        self._pass_code(conn, suite_id, code)
        return case_id

    def create_case(self, suite_id: str, code: str, step: str, expected: str) -> dict[str, Any]:
        try:
            with self._write() as conn:
                self._suite(conn, suite_id)
                cases = self._cases(conn, suite_id)
                if len(cases) >= MAX_CASES:
                    raise TestPlanError(422, f"A suite holds at most {MAX_CASES} test cases")
                code = code or self._next_code(
                    conn, suite_id, {text_key(c["code"]) for c in cases})
                position = max((c["position"] for c in cases), default=0) + 1
                case_id = self._insert_case(conn, suite_id, code, step, expected, position)
                self._touch(conn, suite_id)
                return self._case(conn, case_id)
        except sqlite3.IntegrityError as exc:
            raise TestPlanError(409, "This suite already has a test case with this ID") from exc

    def _update_case(self, conn, case_id, code, step, expected) -> None:
        conn.execute(
            "UPDATE tp_cases SET code=?,code_key=?,step=?,expected=?,updated_at=? WHERE id=?",
            (code, text_key(code), step, expected, self.clock(), case_id))

    def update_case(self, case_id: str, code: str, step: str, expected: str) -> dict[str, Any]:
        try:
            with self._write() as conn:
                case = self._case(conn, case_id)
                code = code or case["code"]
                if (code, step, expected) != (case["code"], case["step"], case["expected"]):
                    self._update_case(conn, case_id, code, step, expected)
                    self._pass_code(conn, case["suite_id"], code)
                    self._touch(conn, case["suite_id"])
                return self._case(conn, case_id)
        except sqlite3.IntegrityError as exc:
            raise TestPlanError(409, "This suite already has a test case with this ID") from exc

    def delete_case(self, case_id: str) -> None:
        with self._write() as conn:
            case = self._case(conn, case_id)
            conn.execute("DELETE FROM tp_cases WHERE id=?", (case_id,))
            self._touch(conn, case["suite_id"])

    def preview_import(self, suite_id: str, rows: list[dict], mode: str):
        """``(plan, revision)``; changes nothing."""
        with self._read() as conn:
            suite = self._suite(conn, suite_id)
            plan = plan_import(self._cases(conn, suite_id), rows, mode)
            return plan, suite["revision"]

    def apply_import(self, suite_id: str, rows: list[dict], mode: str, revision: int):
        """All or nothing, and only on the suite that was previewed."""
        with self._write() as conn:
            suite = self._suite(conn, suite_id)
            if suite["revision"] != revision:
                raise TestPlanError(409, "The suite changed after the preview; preview again")
            cases = self._cases(conn, suite_id)
            plan = plan_import(cases, rows, mode)
            if len(cases) - len(plan.removed) + len(plan.added) > MAX_CASES:
                raise TestPlanError(422, f"A suite holds at most {MAX_CASES} test cases")
            if not (plan.added or plan.updated or plan.removed or mode == "replace"):
                return plan
            for case in plan.removed:
                conn.execute("DELETE FROM tp_cases WHERE id=?", (case["id"],))
            for case, row in plan.updated:
                self._update_case(conn, case["id"], row["code"], row["step"], row["expected"])
            for _, row in (*plan.updated, *plan.unchanged):
                self._pass_code(conn, suite_id, row["code"])
            for row in plan.added:
                if row["code"]:
                    self._pass_code(conn, suite_id, row["code"])
            taken = {text_key(row["code"]) for row in rows if row["code"]}
            taken |= {text_key(case["code"]) for case in self._cases(conn, suite_id)}
            position = max((c["position"] for c in self._cases(conn, suite_id)), default=0)
            ids = {id(row): case["id"] for case, row in (*plan.updated, *plan.unchanged)}
            for row in plan.added:
                position += 1
                code = row["code"] or self._next_code(conn, suite_id, taken)
                taken.add(text_key(code))
                ids[id(row)] = self._insert_case(
                    conn, suite_id, code, row["step"], row["expected"], position)
            reordered = False
            if mode == "replace":
                order = {c["id"]: c["position"] for c in self._cases(conn, suite_id)}
                for index, row in enumerate(rows, start=1):
                    if order[ids[id(row)]] != index:
                        conn.execute("UPDATE tp_cases SET position=? WHERE id=?",
                                     (index, ids[id(row)]))
                        reordered = True
            if plan.added or plan.updated or plan.removed or reordered:
                self._touch(conn, suite_id)
            return plan

    # -- runs --------------------------------------------------------------

    @staticmethod
    def _items(conn, run_id: str) -> list[dict[str, Any]]:
        return [dict(row) for row in conn.execute(
            "SELECT * FROM tp_run_items WHERE run_id=? ORDER BY position", (run_id,))]

    @staticmethod
    def _run_row(row) -> dict[str, Any]:
        run = dict(row)
        run["record_video"] = bool(run["record_video"])
        run["grant_permissions"] = bool(run["grant_permissions"])
        return run

    @staticmethod
    def _with_progress(run: dict[str, Any], items: list[dict]) -> dict[str, Any]:
        tally = dict.fromkeys(RESULTS, 0)
        for item in items:
            if item["result"] in tally:
                tally[item["result"]] += 1
        done = sum(item["status"] not in OPEN_ITEM for item in items)
        return {**run, "tally": tally, "done": done, "total": len(items)}

    def _summary(self, conn, row) -> dict[str, Any] | None:
        if row is None:
            return None
        return self._with_progress(self._run_row(row), self._items(conn, row["id"]))

    def _full_run(self, conn, row) -> dict[str, Any]:
        run = self._run_row(row)
        items = self._items(conn, run["id"])
        for item in items:
            if item["session_id"]:
                # History cleanup may have removed the session behind a result.
                item["session_exists"] = conn.execute(
                    "SELECT 1 FROM sessions WHERE session_id=?",
                    (item["session_id"],)).fetchone() is not None
        return {**self._with_progress(run, items), "items": items}

    def create_run(self, suite_id: str, run: dict[str, Any]) -> str:
        """Snapshot the suite's cases into a new run."""
        run_id = str(uuid.uuid4())
        record = {**run, "id": run_id, "suite_id": suite_id, "status": "preparing",
                  "created_at": self.clock()}
        try:
            with self._write() as conn:
                self._suite(conn, suite_id)
                cases = self._cases(conn, suite_id)
                if not cases:
                    raise TestPlanError(422, "The suite has no test case")
                conn.execute(
                    f"INSERT INTO tp_runs({','.join(record)}) VALUES({_marks(record)})",
                    tuple(record.values()))
                conn.executemany(
                    "INSERT INTO tp_run_items(id,run_id,case_id,position,code,step,expected,"
                    "case_updated_at,status) VALUES(?,?,?,?,?,?,?,?,'waiting')",
                    [(str(uuid.uuid4()), run_id, c["id"], index, c["code"], c["step"],
                      c["expected"], c["updated_at"]) for index, c in enumerate(cases)])
        except sqlite3.IntegrityError as exc:
            raise TestPlanError(409, "This device or suite already has a running test run") from exc
        return run_id

    def find_run(self, run_id: str) -> dict[str, Any] | None:
        with self._read() as conn:
            row = conn.execute("SELECT * FROM tp_runs WHERE id=?", (run_id,)).fetchone()
            return self._full_run(conn, row) if row else None

    def get_run(self, run_id: str) -> dict[str, Any]:
        run = self.find_run(run_id)
        if run is None:
            raise TestPlanError(404, "Test run not found")
        return run

    def active_runs(self) -> list[dict[str, Any]]:
        """Oldest first, with the names a list of running suites needs."""
        with self._read() as conn:
            rows = conn.execute(
                "SELECT r.*, s.name AS suite_name, s.project_id, p.name AS project_name"
                " FROM tp_runs r JOIN tp_suites s ON s.id=r.suite_id"
                " JOIN tp_projects p ON p.id=s.project_id"
                f" WHERE r.status IN ({_marks(ACTIVE_RUN)}) ORDER BY r.created_at",
                ACTIVE_RUN).fetchall()
            return [self._full_run(conn, row) for row in rows]

    def item_by_session(self, session_id: str) -> dict[str, Any] | None:
        with self._read() as conn:
            row = conn.execute(
                "SELECT * FROM tp_run_items WHERE session_id=?", (session_id,)).fetchone()
            return dict(row) if row else None

    def latest_step(self, session_id: str) -> dict[str, Any] | None:
        with self._read() as conn:
            row = conn.execute(
                "SELECT step_number, summary, action_taken FROM steps WHERE session_id=?"
                " ORDER BY step_number DESC LIMIT 1", (session_id,)).fetchone()
            return dict(row) if row else None

    def update_item(self, item_id: str, from_status: tuple[str, ...], **fields: Any) -> bool:
        """Change an item only while it is in one of ``from_status``."""
        assignments = ",".join(f"{name}=?" for name in fields)
        with self._write() as conn:
            cursor = conn.execute(
                f"UPDATE tp_run_items SET {assignments}"
                f" WHERE id=? AND status IN ({_marks(from_status)})",
                (*fields.values(), item_id, *from_status))
            return cursor.rowcount == 1

    def update_run(self, run_id: str, from_status: tuple[str, ...], **fields: Any) -> bool:
        assignments = ",".join(f"{name}=?" for name in fields)
        with self._write() as conn:
            cursor = conn.execute(
                f"UPDATE tp_runs SET {assignments}"
                f" WHERE id=? AND status IN ({_marks(from_status)})",
                (*fields.values(), run_id, *from_status))
            return cursor.rowcount == 1

    def interrupt_unfinished(self, now: float) -> int:
        """After a restart the in-memory queue is gone: close what was open."""
        with self._write() as conn:
            conn.execute(
                "UPDATE tp_run_items SET status='interrupted', finished_at=?,"
                " reason=COALESCE(reason,'The server stopped before this test case finished')"
                f" WHERE status IN ({_marks(OPEN_ITEM)}) AND run_id IN"
                f" (SELECT id FROM tp_runs WHERE status IN ({_marks(ACTIVE_RUN)}))",
                (now, *OPEN_ITEM, *ACTIVE_RUN))
            cursor = conn.execute(
                "UPDATE tp_runs SET status='interrupted', finished_at=?"
                f" WHERE status IN ({_marks(ACTIVE_RUN)})", (now, *ACTIVE_RUN))
            return cursor.rowcount

    # -- uploaded APKs -----------------------------------------------------

    def add_apk(self, record: dict[str, Any]) -> None:
        with self._write() as conn:
            conn.execute(
                f"INSERT INTO tp_apks({','.join(record)}) VALUES({_marks(record)})",
                tuple(record.values()))

    def get_apk(self, apk_id: str) -> dict[str, Any] | None:
        with self._read() as conn:
            row = conn.execute("SELECT * FROM tp_apks WHERE id=?", (apk_id,)).fetchone()
            return dict(row) if row else None

    def use_apk(self, apk_id: str) -> None:
        with self._write() as conn:
            conn.execute("UPDATE tp_apks SET last_used_at=? WHERE id=?", (self.clock(), apk_id))

    def expired_apks(self, unused_since: float) -> list[str]:
        """Uploads nothing used lately and no active run still needs."""
        with self._read() as conn:
            rows = conn.execute(
                "SELECT id FROM tp_apks WHERE last_used_at<? AND id NOT IN"
                " (SELECT apk_id FROM tp_runs WHERE apk_id IS NOT NULL"
                f"  AND status IN ({_marks(ACTIVE_RUN)}))",
                (unused_since, *ACTIVE_RUN))
            return [row["id"] for row in rows]

    def all_apk_ids(self) -> set[str]:
        with self._read() as conn:
            return {row["id"] for row in conn.execute("SELECT id FROM tp_apks")}

    def delete_apk(self, apk_id: str) -> None:
        with self._write() as conn:
            conn.execute("DELETE FROM tp_apks WHERE id=?", (apk_id,))


testplan_repo = TestPlanRepository()
