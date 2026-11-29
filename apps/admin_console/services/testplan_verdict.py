"""The prompt of a test case, and the result it produced.

A session that is ``completed`` only means the task ran to the end. So a Flash
run must state its own verdict in a fixed first line, and a Pro run is judged
from the checker's files. Anything missing or contradictory is never a pass.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Any

from artemis.config import DB_PATH
from artemis.graph.checkpoints import read_ledger
from artemis.runtime import trace_store

try:
    from admin_console.database.connection import db_session
    from admin_console.services import farm_verdict
except ImportError:
    from apps.admin_console.database.connection import db_session
    from apps.admin_console.services import farm_verdict

OK, NG, UNKNOWN, ERROR = "ok", "ng", "unknown", "error"
FROM_AGENT, FROM_CHECKER = "agent", "checker"
MAX_REASON_CHARACTERS = 4000
RESULT_LINE = re.compile(r"^[\s>*`_#-]*TESTCASE_RESULT\s*:\s*(OK|NG)[\s*`_.]*$", re.IGNORECASE)

_COMMON = """You are running one software test case on this Android device.
{app}
STEPS:
{step}

EXPECTED RESULT:
{expected}

Perform exactly the steps, then compare what the screen really shows with the
expected result. Do not add steps, retries or workarounds that would force the
expected result to appear. Conclude that the test passes only when you have
observed the evidence yourself. If the app does not behave as expected, or a
step cannot be done because of the app, the test fails: report that, do not fix it."""

_FLASH = """

FINAL REPORT FORMAT (mandatory):
The `explanation` argument of report_task_status must START with exactly one of
these two lines, on its own line:
TESTCASE_RESULT: OK
TESTCASE_RESULT: NG
Use OK only if every part of the expected result was observed. Otherwise use NG.
From the second line, give a short reason that states what you actually observed,
written in the same language as the expected result.
Set status to "completed" whenever you could reach a verdict (OK or NG). Use
status "failed" only if you could not test at all; then still start with NG."""

# The planner writes the check line syntax itself: quoting that syntax here made
# it declare the same expectation twice, and the checker then judged only one.
_PRO = """

VERIFICATION (mandatory):
The expected result above is the only expectation of this test. The plan must
declare it as exactly one assert check line, keeping its wording word for word,
neither weakened nor split. Declare no verify check lines, no other assert line,
and do not declare it a second time. The expected result on one line:
{expected_line}

If something a step needs does not exist after you have scrolled through that
screen once, do not search elsewhere and do not retry: finish the task at once,
so that the assert is judged on what the screen really shows."""


def build_goal(profile: str, step: str, expected: str, app_package: str | None = None) -> str:
    app = f"APP UNDER TEST (Android package): {app_package}\n" if app_package else ""
    goal = _COMMON.format(app=app, step=step.strip(), expected=expected.strip())
    if profile == "pro":
        # A check item is one line of the plan.
        return goal + _PRO.format(expected_line=" ".join(expected.split()))
    return goal + _FLASH


@dataclass(frozen=True)
class Verdict:
    result: str
    reason: str
    source: str


def _clip(text: str) -> str:
    text = text.strip()
    return text if len(text) <= MAX_REASON_CHARACTERS else text[: MAX_REASON_CHARACTERS - 1] + "…"


def load_report(session_id: str, db_path: Path | None = None) -> dict[str, Any] | None:
    """The arguments of the Flash agent's final ``report_task_status``."""
    with db_session(db_path or DB_PATH) as conn:
        rows = conn.execute(
            "SELECT action_taken FROM steps WHERE session_id=?"
            " AND action_taken LIKE '%report_task_status%' ORDER BY step_number DESC",
            (session_id,),
        ).fetchall()
    for row in rows:
        try:
            action = json.loads(row["action_taken"])
        except (TypeError, ValueError):
            continue
        if isinstance(action, dict) and action.get("action") == "report_task_status":
            args = action.get("args")
            if isinstance(args, dict):
                return args
    return None


def load_ledger(session_id: str) -> list[dict[str, Any]]:
    try:
        return read_ledger(Path(trace_store.get_trace_dir(session_id)))
    except (OSError, ValueError):
        return []


def judge_flash(run_status: str, report: dict[str, Any] | None, failure: str) -> Verdict:
    """``failure`` explains a run that ended without any report."""
    explanation = str((report or {}).get("explanation") or "").strip()
    if not explanation:
        if run_status == "completed":
            return Verdict(UNKNOWN, "The agent finished without a final report", FROM_AGENT)
        return Verdict(ERROR, _clip(failure), FROM_AGENT)
    lines = explanation.splitlines()
    match = RESULT_LINE.match(lines[0])
    others = [line for line in lines[1:] if RESULT_LINE.match(line)]
    if not match or others:
        return Verdict(UNKNOWN, _clip(explanation), FROM_AGENT)
    result = OK if match[1].upper() == "OK" else NG
    reason = _clip("\n".join(lines[1:])) or "The agent gave no reason"
    if result == OK and str((report or {}).get("status")).lower() != "completed":
        return Verdict(UNKNOWN, _clip(f"The report says OK but the task failed.\n{reason}"), FROM_AGENT)
    return Verdict(result, reason, FROM_AGENT)


def _evidence(items: list[dict[str, Any]]) -> str:
    lines = []
    for item in items:
        text = str(item.get("evidence") or "").strip() or str(item.get("item_text") or "").strip()
        if text and text not in lines:
            lines.append(text)
    return "\n".join(lines)


def judge_pro(
    run_status: str,
    outcome: dict[str, Any] | None,
    ledger: list[dict[str, Any]],
    failure: str,
) -> Verdict:
    tests = (outcome or {}).get("tests")
    tests = tests if isinstance(tests, dict) else {}
    decision, _ = farm_verdict.decide("pro", run_status, outcome)
    failed_items = [item for item in tests.get("failed_items") or [] if isinstance(item, dict)]
    if farm_verdict._count(tests, "failed"):
        return Verdict(NG, _clip(_evidence(failed_items)) or "A check failed", FROM_CHECKER)
    if run_status != "completed":
        return Verdict(ERROR, _clip(failure), FROM_CHECKER)
    if decision == farm_verdict.PASSED:
        # Each pass over an item is recorded again: the latest says it best.
        passed = {r.get("item_text"): r for r in ledger if r.get("status") == "passed"}
        reason = _clip(_evidence(list(passed.values())))
        return Verdict(OK, reason or "Every check passed", FROM_CHECKER)
    if not tests:
        return Verdict(UNKNOWN, "The checker recorded no result", FROM_CHECKER)
    counts = ", ".join(
        f"{name} {tests.get(name)}" for name in ("passed", "inconclusive", "unchecked")
    )
    unresolved = _evidence([r for r in ledger if r.get("status") == "inconclusive"])
    reason = f"The checks were not all confirmed ({counts}; task {(outcome or {}).get('task_status')})"
    return Verdict(UNKNOWN, _clip(f"{reason}\n{unresolved}"), FROM_CHECKER)


def judge(
    profile: str,
    session_id: str,
    run_status: str,
    *,
    db_path: Path | None = None,
) -> Verdict:
    """Reads what the session left behind and judges it."""
    failure = "The task failed and left no readable log"
    if run_status != "completed":
        failure = farm_verdict.failure_reason(session_id)
    if profile == "pro":
        return judge_pro(
            run_status, farm_verdict.load_outcome(session_id), load_ledger(session_id), failure
        )
    return judge_flash(run_status, load_report(session_id, db_path), failure)
