"""Whether a device's test passed, which its run status does not say.

A session is ``completed`` when the task ran to the end, even with a failed
assertion. Only Pro writes ``run_outcome.json``, the checker's machine-readable
result; a Flash task reports on itself, so it is never "passed".
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from artemis.graph.checkpoints import read_run_outcome
from artemis.runtime import trace_store

PASSED, FAILED, UNVERIFIED = "passed", "failed", "unverified"
MAX_DETAIL_CHARACTERS = 1000
MAX_REASON_CHARACTERS = 500
LOG_TAIL_BYTES = 64 * 1024
# The agent's own failing report, and the last line of a Python traceback.
AGENT_REPORT = re.compile(
    r"report_task_status\(\{'status': 'failed', 'explanation': (['\"])(?P<text>.*?)\1\}\)"
)
EXCEPTION_LINE = re.compile(r"^(?:[\w.]+\.)?\w*(?:Error|Exception): .+$")


def load_outcome(session_id: str) -> dict[str, Any] | None:
    try:
        outcome = read_run_outcome(Path(trace_store.get_trace_dir(session_id)))
    except (OSError, ValueError):
        return None
    return outcome if isinstance(outcome, dict) else None


def failure_reason(session_id: str) -> str:
    """Why a session failed, from the end of its log."""
    log = Path(trace_store.get_trace_stdout_log_path(session_id))
    try:
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - LOG_TAIL_BYTES))
            lines = stream.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return "The task failed and left no readable log"
    for line in reversed(lines):
        report = AGENT_REPORT.search(line)
        if report:
            return report["text"][:MAX_REASON_CHARACTERS]
        if EXCEPTION_LINE.match(line.strip()):
            return f"The task process crashed: {line.strip()}"[:MAX_REASON_CHARACTERS]
    return f"The task failed; see {log}"[:MAX_REASON_CHARACTERS]


def _count(tests: dict[str, Any], name: str) -> int | None:
    value = tests.get(name)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def decide(profile: str, run_status: str, outcome: dict[str, Any] | None) -> tuple[str, str | None]:
    """``(verdict, detail)``; anything missing or malformed is never a pass."""
    tests = (outcome or {}).get("tests")
    tests = tests if isinstance(tests, dict) else {}
    failed = _count(tests, "failed")
    if failed or run_status == "failed":
        items = tests.get("failed_items")
        names = [
            str(item.get("item_text"))
            for item in (items if isinstance(items, list) else [])
            if isinstance(item, dict) and item.get("item_text")
        ]
        return FAILED, "; ".join(names)[:MAX_DETAIL_CHARACTERS] or None
    if (
        profile == "pro"
        and run_status == "completed"
        and (outcome or {}).get("task_status") == "completed"
        and (_count(tests, "passed") or 0) > 0
        and failed == 0
        and _count(tests, "inconclusive") == 0
        and _count(tests, "unchecked") == 0
    ):
        return PASSED, None
    return UNVERIFIED, None
