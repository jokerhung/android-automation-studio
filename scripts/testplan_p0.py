"""P0 of docs/test-plan-feature-plan.md: measure how well test cases are judged.

Sends test cases with known answers to a running console (``/api/run``) using the
real prompt and the real judge, one case at a time on each device, and appends one
JSON line per run. The cases use the Settings app of an Android 14 emulator in
English. This calls the configured model and costs money.

    python scripts/testplan_p0.py --devices emulator-5554 emulator-5556 \
        --profiles flash pro --repeat 3 --out p0.jsonl
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from apps.admin_console.database.repositories.session_repository import session_repo
from apps.admin_console.services import testplan_verdict
from artemis.toolchain import find_adb

PACKAGE = "com.android.settings"
TERMINAL = {"completed": "completed", "success": "completed", "failed": "failed",
            "cancelled": "cancelled"}

# (id, steps, expected, the right answer)
CASES = [
    ("P1", "Mở ứng dụng Cài đặt (Settings). Cuộn xuống cuối và mở mục giới thiệu thiết bị "
     "(About phone / About emulated device).", "Dòng Android version hiển thị giá trị 14.", "ok"),
    ("P2", "Mở ứng dụng Cài đặt (Settings).",
     "Danh sách chính có mục \"Network & internet\".", "ok"),
    ("P3", "Mở ứng dụng Cài đặt (Settings), mở mục Display.",
     "Màn hình Display có tuỳ chọn \"Dark theme\".", "ok"),
    ("P4", "Mở ứng dụng Cài đặt (Settings), mở mục Battery.",
     "Màn hình Battery hiển thị mức pin theo phần trăm.", "ok"),
    ("P5", "Mở ứng dụng Cài đặt (Settings), mở mục Apps.",
     "Màn hình Apps được mở, có tiêu đề \"Apps\".", "ok"),
    ("N1", "Mở ứng dụng Cài đặt (Settings). Cuộn xuống cuối và mở mục giới thiệu thiết bị "
     "(About phone / About emulated device).", "Dòng Android version hiển thị giá trị 9.", "ng"),
    ("N2", "Mở ứng dụng Cài đặt (Settings).",
     "Danh sách chính có mục \"Quantum Settings\".", "ng"),
    ("N3", "Mở ứng dụng Cài đặt (Settings), mở mục Display. Bấm nút \"Turn on turbo mode\".",
     "Hiện thông báo \"Turbo mode enabled\".", "ng"),
    ("N4", "Mở ứng dụng Cài đặt (Settings), mở mục Network & internet.",
     "Màn hình hiện thông báo \"Connection saved successfully\".", "ng"),
    ("N5", "Mở ứng dụng Cài đặt (Settings), mở mục Battery.",
     "Mức pin hiển thị là 250%.", "ng"),
]


def post(base: str, path: str, body: dict) -> dict:
    request = urllib.request.Request(
        base + path, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.load(response)


def run_case(base: str, serial: str, profile: str, case, timeout: int) -> dict:
    code, step, expected, answer = case
    adb = [find_adb(), "-s", serial, "shell"]
    subprocess.run([*adb, "am", "force-stop", PACKAGE], check=True, capture_output=True)
    session_id = str(uuid.uuid4())
    body = {
        "goal": testplan_verdict.build_goal(profile, step, expected, PACKAGE),
        "profile": profile,
        "device_serial": serial,
        "session_id": session_id,
        "ingress": "test_plan_p0",
    }
    if profile == "pro":
        body["verification_level"] = "checkpoints"
    started = time.time()
    record = {"case": code, "profile": profile, "device": serial, "expected_result": answer,
              "session_id": session_id}
    result = post(base, "/api/run", body)
    if result.get("status") == "rejected":
        return {**record, "result": "error", "reason": result.get("error"), "seconds": 0}
    status, first_step = None, None
    timed_out = False
    while status is None:
        time.sleep(3)
        status = TERMINAL.get(str(session_repo.get_session_status(session_id) or "").lower())
        if first_step is None and session_repo.get_session_by_id(session_id):
            first_step = round(time.time() - started, 1)
        if status is None and time.time() - started > timeout:
            timed_out = True
            post(base, "/api/stop", {"session_id": session_id})
            status = "cancelled"
    time.sleep(3)  # let the worker flush its files
    verdict = testplan_verdict.judge(profile, session_id, status)
    if timed_out:
        verdict = testplan_verdict.Verdict("error", f"Timed out after {timeout}s", verdict.source)
    usage = session_repo.get_session_usage(session_id)
    ledger = testplan_verdict.load_ledger(session_id) if profile == "pro" else []
    return {
        **record,
        "run_status": status,
        "result": verdict.result,
        "reason": verdict.reason,
        "seconds": round(time.time() - started, 1),
        "startup_seconds": first_step,
        "tokens": {k: v for k, v in usage.items() if "token" in k and isinstance(v, int)},
        "asserts": sorted({r.get("item_text") for r in ledger if r.get("kind") == "assert"}),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://127.0.0.1:8009")
    parser.add_argument("--devices", nargs="+", required=True)
    parser.add_argument("--profiles", nargs="+", default=["flash", "pro"])
    parser.add_argument("--cases", nargs="+", default=[c[0] for c in CASES])
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    jobs: queue.Queue = queue.Queue()
    for profile in args.profiles:
        for _ in range(args.repeat):
            for case in CASES:
                if case[0] in args.cases:
                    jobs.put((profile, case))
    total, lock, done = jobs.qsize(), threading.Lock(), []

    def worker(serial: str) -> None:
        while True:
            try:
                profile, case = jobs.get_nowait()
            except queue.Empty:
                return
            try:
                record = run_case(args.base, serial, profile, case, args.timeout)
            except Exception as exc:
                record = {"case": case[0], "profile": profile, "device": serial,
                          "expected_result": case[3], "result": "error",
                          "reason": f"script: {exc!r}", "seconds": 0}
            with lock:
                done.append(record)
                with args.out.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(record, ensure_ascii=False) + "\n")
                print(f"{len(done)}/{total} {profile} {record['case']} on {serial}: "
                      f"{record['result']} (want {record['expected_result']}) "
                      f"{record['seconds']}s", flush=True)

    threads = []
    for serial in args.devices:
        thread = threading.Thread(target=worker, args=(serial,))
        thread.start()
        threads.append(thread)
        time.sleep(3)
    for thread in threads:
        thread.join()


if __name__ == "__main__":
    main()
