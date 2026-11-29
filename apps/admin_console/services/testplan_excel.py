"""The one Excel template of Test Plan, for both import and export."""

from __future__ import annotations

from datetime import date, datetime, time
import io
from typing import Any
import zipfile

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill

try:
    from admin_console.database.repositories.testplan_repository import (
        MAX_CASES,
        TestPlanError,
        text_key,
    )
    from admin_console.schemas.testplan_schema import MAX_CODE, MAX_TEXT
except ImportError:
    from apps.admin_console.database.repositories.testplan_repository import (
        MAX_CASES,
        TestPlanError,
        text_key,
    )
    from apps.admin_console.schemas.testplan_schema import MAX_CODE, MAX_TEXT

MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_UNPACKED_BYTES = 60 * 1024 * 1024
MAX_ROWS_READ, MAX_COLUMNS_READ = 5000, 50
MAX_ERRORS = 50
CELL_LIMIT = 32_767
SHEET = "TestCases"
HEADERS = ("ID", "Step", "Expected", "Result", "Reason", "Status")
REQUIRED = ("Step", "Expected")
WIDTHS = (12, 60, 50, 12, 60, 18)
RESULT_TEXT = {"ok": "OK", "ng": "NG", "unknown": "UNKNOWN", "error": "ERROR"}
RESULT_FILL = {"OK": "C8E5D1", "NG": "F2A7A3", "UNKNOWN": "F9E2A8", "ERROR": "F2C4C4"}
STATUS_TEXT = {
    "never": ("Chưa chạy", "Not run"),
    "waiting": ("Chờ", "Waiting"),
    "dispatched": ("Đang chạy", "Running"),
    "done": ("Xong", "Done"),
    "cancelled": ("Đã huỷ", "Cancelled"),
    "interrupted": ("Gián đoạn", "Interrupted"),
    "edited": ("Đã sửa", "Edited"),
}
GUIDE = (
    ("Column", "Hướng dẫn (tiếng Việt)", "Guide (English)"),
    ("ID", "Tuỳ chọn. Để trống thì tự sinh (TC-001…). Không trùng nhau trong file.",
     "Optional. Blank gets the next ID (TC-001…). Must be unique in the file."),
    ("Step", "Bắt buộc. Các bước thực hiện; Alt+Enter để xuống dòng. Ghi rõ điểm bắt đầu.",
     "Required. What to do; Alt+Enter for a new line. Say where to start."),
    ("Expected", "Bắt buộc. Điều phải quan sát được trên màn hình khi đạt.",
     "Required. What must be visible on screen when the test passes."),
    ("Result", "Chỉ có khi xuất: OK, NG, UNKNOWN hoặc ERROR. Bị bỏ qua khi nhập.",
     "Export only: OK, NG, UNKNOWN or ERROR. Ignored on import."),
    ("Reason", "Chỉ có khi xuất. Bị bỏ qua khi nhập.", "Export only. Ignored on import."),
    ("Status", "Chỉ có khi xuất. Bị bỏ qua khi nhập.", "Export only. Ignored on import."),
)
EXAMPLES = (
    ("ID", "Step", "Expected"),
    ("TC-001", "Mở app Bán hàng.\nBấm \"Đăng nhập\".",
     "Hiện màn hình đăng nhập có ô Số điện thoại và Mật khẩu."),
    ("TC-002", "Open the app. Sign in with a wrong password.",
     "The message \"Wrong phone number or password\" is shown."),
)


# -- writing ----------------------------------------------------------------


def _put(cell, value: Any) -> None:
    """Writes text as text: content from a model or a screen never becomes a formula."""
    if value is None or isinstance(value, (int, float)):
        cell.value = value
        return
    text = ILLEGAL_CHARACTERS_RE.sub("", str(value))
    if len(text) > CELL_LIMIT:
        note = "… [cắt bớt / truncated]"
        text = text[: CELL_LIMIT - len(note)] + note
    cell.value = text
    cell.data_type = "s"
    if text.startswith(("=", "+", "-", "@")):
        # Keeps it text when someone edits the cell and saves again.
        cell.quotePrefix = True


def _table(sheet, rows, widths) -> None:
    for row_number, row in enumerate(rows, start=1):
        for column, value in enumerate(row, start=1):
            cell = sheet.cell(row=row_number, column=column)
            _put(cell, value)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if row_number == 1:
                cell.font = Font(bold=True)
                cell.fill = PatternFill("solid", fgColor="E2E8F0")
    for index, width in enumerate(widths):
        sheet.column_dimensions[chr(ord("A") + index)].width = width
    sheet.freeze_panes = "A2"


def _save(workbook: Workbook) -> bytes:
    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def template_workbook() -> bytes:
    """An empty case sheet, so example rows are never imported by mistake."""
    workbook = Workbook()
    cases = workbook.active
    cases.title = SHEET
    _table(cases, [HEADERS], WIDTHS)
    guide = workbook.create_sheet("Guide")
    _table(guide, [*GUIDE, ("", "", ""), ("Ví dụ / Examples", "", ""), *EXAMPLES], (16, 70, 70))
    return _save(workbook)


def export_workbook(rows: list[dict], info: list[tuple[str, Any]], lang: str = "vi") -> bytes:
    """``rows`` are ``{code, step, expected, result, reason, status}``."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = SHEET
    column = 1 if lang == "en" else 0
    table = [HEADERS]
    for row in rows:
        table.append((
            row["code"], row["step"], row["expected"],
            RESULT_TEXT.get(row.get("result"), ""), row.get("reason") or "",
            STATUS_TEXT[row.get("status") or "never"][column],
        ))
    _table(sheet, table, WIDTHS)
    for row_number in range(2, len(table) + 1):
        cell = sheet.cell(row=row_number, column=4)
        if cell.value in RESULT_FILL:
            cell.fill = PatternFill("solid", fgColor=RESULT_FILL[cell.value])
            cell.font = Font(bold=True)
    details = workbook.create_sheet("Info")
    _table(details, [("Item", "Value"), *info], (28, 70))
    return _save(workbook)


# -- reading ----------------------------------------------------------------


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return str(value).replace("\r\n", "\n").replace("\r", "\n").strip()


def _check_archive(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_UNPACKED_BYTES:
                raise TestPlanError(413, "The workbook is too large when unpacked")
    except zipfile.BadZipFile as exc:
        raise TestPlanError(422, "This is not an .xlsx file") from exc


def parse_workbook(data: bytes) -> tuple[list[dict], list[dict]]:
    """``(rows, errors)``. A file with any error must not be imported."""
    if len(data) > MAX_FILE_BYTES:
        raise TestPlanError(413, "The file is larger than 5 MB")
    _check_archive(data)
    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise TestPlanError(422, f"Could not read the workbook ({type(exc).__name__})") from exc
    try:
        if SHEET not in workbook.sheetnames:
            raise TestPlanError(422, f"The workbook has no \"{SHEET}\" sheet")
        try:
            cells = list(workbook[SHEET].iter_rows(
                max_row=MAX_ROWS_READ + 1, max_col=MAX_COLUMNS_READ, values_only=True))
        except Exception as exc:
            raise TestPlanError(422, f"Could not read the sheet ({type(exc).__name__})") from exc
    finally:
        workbook.close()
    return _parse_rows(cells)


def _parse_rows(cells: list[tuple]) -> tuple[list[dict], list[dict]]:
    # Columns are found by their header, not their position; others are ignored.
    columns: dict[str, int] = {}
    names = {name.casefold(): name for name in HEADERS}
    for index, value in enumerate(cells[0] if cells else ()):
        name = names.get(_cell_text(value).casefold())
        if name:
            if name in columns:
                raise TestPlanError(422, f"The column \"{name}\" appears twice")
            columns[name] = index
    missing = [name for name in REQUIRED if name not in columns]
    if missing:
        raise TestPlanError(422, "Missing column: " + ", ".join(missing))

    rows: list[dict] = []
    errors: list[dict] = []
    seen: dict[str, int] = {}

    def fail(line: int, message: str) -> None:
        errors.append({"line": line, "message": message})

    for line, values in enumerate(cells[1:], start=2):
        def read(name: str) -> str:
            index = columns.get(name)
            return _cell_text(values[index]) if index is not None and index < len(values) else ""

        code, step, expected = read("ID"), read("Step"), read("Expected")
        if not (code or step or expected):
            continue
        if line > MAX_ROWS_READ:
            raise TestPlanError(422, f"Only the first {MAX_ROWS_READ} rows can hold test cases")
        for name, value in (("Step", step), ("Expected", expected)):
            if not value:
                fail(line, f"{name} is empty")
            elif len(value) > MAX_TEXT:
                fail(line, f"{name} is longer than {MAX_TEXT} characters")
        if len(code) > MAX_CODE or "\n" in code:
            fail(line, f"ID must be one line of at most {MAX_CODE} characters")
        elif code:
            first = seen.setdefault(text_key(code), line)
            if first != line:
                fail(line, f"ID \"{code}\" is already used on row {first}")
        rows.append({"code": code, "step": step, "expected": expected, "line": line})
        if len(rows) > MAX_CASES:
            raise TestPlanError(422, f"A suite holds at most {MAX_CASES} test cases")
    if not rows:
        raise TestPlanError(422, "The file has no test case")
    return rows, errors[:MAX_ERRORS]
