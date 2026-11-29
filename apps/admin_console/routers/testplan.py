"""Test Plan. Access follows the same boundary as ``/api/run``.

Files are sent as the raw request body, so their size limit applies while they
arrive. Such a request is never a "simple" cross-origin one.
"""

from datetime import datetime
import re
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response

try:
    from admin_console.database.repositories.testplan_repository import (
        TestPlanError,
        testplan_repo,
    )
    from admin_console.schemas.testplan_schema import (
        CaseWrite,
        ProjectCreate,
        RunCreate,
        SuiteCreate,
    )
    from admin_console.services import testplan_excel
    from admin_console.services.testplan_app import MAX_APK_BYTES, apk_store
    from admin_console.services.testplan_run_service import testplan_run_service
except ImportError:
    from apps.admin_console.database.repositories.testplan_repository import (
        TestPlanError,
        testplan_repo,
    )
    from apps.admin_console.schemas.testplan_schema import (
        CaseWrite,
        ProjectCreate,
        RunCreate,
        SuiteCreate,
    )
    from apps.admin_console.services import testplan_excel
    from apps.admin_console.services.testplan_app import MAX_APK_BYTES, apk_store
    from apps.admin_console.services.testplan_run_service import testplan_run_service

router = APIRouter(prefix="/api/test-plan", tags=["test-plan"])


def _refused(exc: TestPlanError) -> HTTPException:
    return HTTPException(exc.status, exc.detail)


def _call(function, *args):
    try:
        return function(*args)
    except TestPlanError as exc:
        raise _refused(exc) from exc


# -- projects, suites and cases --------------------------------------------


@router.get("/projects")
def list_projects():
    return {"projects": testplan_repo.list_projects()}


@router.post("/projects", status_code=201)
def create_project(body: ProjectCreate):
    return _call(testplan_repo.create_project, body.name, body.description)


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str):
    _call(testplan_repo.delete_project, project_id)


@router.get("/projects/{project_id}/suites")
def list_suites(project_id: str):
    return {
        "project": _call(testplan_repo.get_project, project_id),
        "suites": _call(testplan_repo.list_suites, project_id),
    }


@router.post("/projects/{project_id}/suites", status_code=201)
def create_suite(project_id: str, body: SuiteCreate):
    return _call(testplan_repo.create_suite, project_id, body.name)


@router.delete("/suites/{suite_id}", status_code=204)
def delete_suite(suite_id: str):
    _call(testplan_repo.delete_suite, suite_id)


@router.get("/suites/{suite_id}")
def get_suite(suite_id: str):
    detail = _call(testplan_repo.suite_detail, suite_id)
    detail["latest_run"] = testplan_run_service.view(detail["latest_run"])
    return detail


@router.post("/suites/{suite_id}/cases", status_code=201)
def create_case(suite_id: str, body: CaseWrite):
    return _call(testplan_repo.create_case, suite_id, body.code, body.step, body.expected)


@router.put("/cases/{case_id}")
def update_case(case_id: str, body: CaseWrite):
    return _call(testplan_repo.update_case, case_id, body.code, body.step, body.expected)


@router.delete("/cases/{case_id}", status_code=204)
def delete_case(case_id: str):
    _call(testplan_repo.delete_case, case_id)


# -- runs --------------------------------------------------------------------


@router.post("/suites/{suite_id}/runs", status_code=201)
async def create_run(suite_id: str, body: RunCreate):
    try:
        return await testplan_run_service.create(suite_id, body.model_dump())
    except TestPlanError as exc:
        raise _refused(exc) from exc


@router.get("/runs/active")
def active_runs():
    return {
        "runs": [testplan_run_service.view(run) for run in testplan_repo.active_runs()],
        "server_concurrency_limit": testplan_run_service.server_concurrency_limit(),
    }


@router.get("/runs/{run_id}")
def get_run(run_id: str):
    return testplan_run_service.view(_call(testplan_repo.get_run, run_id))


@router.post("/runs/{run_id}/stop")
async def stop_run(run_id: str):
    try:
        return await testplan_run_service.stop_run(run_id)
    except TestPlanError as exc:
        raise _refused(exc) from exc


# -- the app under test ------------------------------------------------------


@router.get("/apks/config")
def apk_config():
    return {"enabled": apk_store.uploads_enabled(), "max_bytes": MAX_APK_BYTES}


@router.get("/apks/{apk_id}")
def get_apk(apk_id: str):
    return _call(apk_store.get, apk_id)


@router.post("/apks", status_code=201)
async def upload_apk(request: Request, filename: str):
    _require_binary(request)
    try:
        return await apk_store.save(filename, request.stream())
    except TestPlanError as exc:
        raise _refused(exc) from exc


def _require_binary(request: Request) -> None:
    """A form or text body could be posted cross-site without a preflight."""
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind != "application/octet-stream":
        raise HTTPException(415, "Send the file as application/octet-stream")


# -- Excel -------------------------------------------------------------------


def _download(data: bytes, filename: str) -> Response:
    ascii_name = filename.encode("ascii", "replace").decode().replace("?", "_")
    return Response(
        data,
        media_type=testplan_excel.MEDIA_TYPE,
        headers={
            "Content-Disposition":
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}",
            "Cache-Control": "no-store",
        },
    )


@router.get("/excel-template")
def excel_template():
    return _download(testplan_excel.template_workbook(), "test-plan-template.xlsx")


@router.post("/suites/{suite_id}/import")
async def import_cases(
    request: Request,
    suite_id: str,
    mode: Literal["merge", "replace"] = "merge",
    dry_run: bool = True,
    revision: int | None = None,
):
    _require_binary(request)
    _call(testplan_repo.get_suite, suite_id)
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > testplan_excel.MAX_FILE_BYTES:
            raise HTTPException(413, "The file is larger than 5 MB")
    try:
        rows, errors = testplan_excel.parse_workbook(bytes(data))
        if errors:
            # One bad row and nothing is imported.
            if not dry_run:
                raise TestPlanError(422, "The file has errors; nothing was imported")
            return {"errors": errors, "counts": None, "revision": None, "applied": False}
        if dry_run:
            plan, current = testplan_repo.preview_import(suite_id, rows, mode)
        else:
            if revision is None:
                raise TestPlanError(422, "Preview the file first; the revision is missing")
            plan = testplan_repo.apply_import(suite_id, rows, mode, revision)
            current = testplan_repo.get_suite(suite_id)["revision"]
    except TestPlanError as exc:
        raise _refused(exc) from exc
    return {
        "errors": [],
        "counts": plan.counts(),
        "removed_codes": [case["code"] for case in plan.removed],
        "revision": current,
        "applied": not dry_run,
    }


def _file_name(*parts: str) -> str:
    """Keeps Vietnamese letters and drops what a file system refuses."""
    clean = [re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", part).strip(" .")[:60] for part in parts]
    return "_".join(part or "test" for part in clean) + ".xlsx"


def _board_rows(detail: dict) -> list[dict]:
    """The cases as they are now, with the latest result that still applies."""
    run = detail["latest_run"]
    items = {item["case_id"]: item for item in (run["items"] if run else [])}
    rows = []
    for case in detail["cases"]:
        item = items.get(case["id"])
        row = {name: case[name] for name in ("code", "step", "expected")}
        if item is None:
            row["status"] = "never"
        elif item["case_updated_at"] != case["updated_at"]:
            row["status"] = "edited"
        else:
            row.update(status=item["status"], result=item["result"], reason=item["reason"])
        rows.append(row)
    return rows


def _time_text(value: float | None) -> str:
    return datetime.fromtimestamp(value).strftime("%Y-%m-%d %H:%M:%S") if value else ""


def _run_info(run: dict) -> list[tuple]:
    source = {"flash": "Agent self-assessment", "pro": "Checker"}[run["profile"]]
    duration = ""
    if run.get("finished_at"):
        duration = f"{run['finished_at'] - run['created_at']:.0f} s"
    info = [
        ("Run started", _time_text(run["created_at"])),
        ("Run status", run["status"]),
        ("Device", run["device_serial"]),
        ("Mode", run["profile"]),
        ("Verdict source", source),
        ("Between cases", run["between_cases"]),
        ("Package", run["app_package"] or ""),
        ("APK file", run["apk_filename"] or ""),
        ("Installed version",
         " ".join(filter(None, [run["app_version_name"],
                                run["app_version_code"] and f"({run['app_version_code']})"]))),
        ("Duration", duration),
    ]
    info += [(result.upper(), count) for result, count in run["tally"].items()]
    if run.get("error"):
        info.append(("Run error", run["error"]))
    return info


@router.get("/suites/{suite_id}/export")
def export_cases(suite_id: str, run_id: str | None = None, lang: Literal["vi", "en"] = "vi"):
    detail = _call(testplan_repo.suite_detail, suite_id)
    if run_id:
        # An earlier run exports exactly the copy of the cases it ran.
        run = _call(testplan_repo.get_run, run_id)
        if run["suite_id"] != suite_id:
            raise HTTPException(404, "Test run not found")
        rows = run["items"]
    else:
        run = detail["latest_run"]
        rows = _board_rows(detail)
    now = datetime.now()
    info = [
        ("Project", detail["project"]["name"]),
        ("Test suite", detail["suite"]["name"]),
        ("Exported", now.strftime("%Y-%m-%d %H:%M:%S")),
    ]
    if run:
        info += _run_info(run)
    data = testplan_excel.export_workbook(rows, info, lang)
    name = _file_name(
        detail["project"]["name"], detail["suite"]["name"], now.strftime("%Y%m%d-%H%M"))
    return _download(data, name)
