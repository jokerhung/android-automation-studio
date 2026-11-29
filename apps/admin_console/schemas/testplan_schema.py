from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

MAX_NAME, MAX_DESCRIPTION, MAX_TEXT, MAX_CODE = 80, 200, 4000, 40


def _text(limit: int, *, required: bool = True, single_line: bool = False):
    """Trimmed text with ``\\n`` line ends, checked after trimming."""

    def check(value: str) -> str:
        value = value.replace("\r\n", "\n").replace("\r", "\n").strip()
        if required and not value:
            raise ValueError("must not be blank")
        if len(value) > limit:
            raise ValueError(f"must be at most {limit} characters")
        if single_line and "\n" in value:
            raise ValueError("must be a single line")
        return value

    return Annotated[str, AfterValidator(check)]


Name = _text(MAX_NAME, single_line=True)
Description = _text(MAX_DESCRIPTION, required=False)
CaseText = _text(MAX_TEXT)
CaseCode = _text(MAX_CODE, required=False, single_line=True)


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectCreate(_Body):
    name: Name
    description: Description = ""


class SuiteCreate(_Body):
    name: Name


class CaseWrite(_Body):
    #: Blank asks for the next ``TC-nnn`` (on update: keep the current ID).
    code: CaseCode = ""
    step: CaseText
    expected: CaseText


class RunCreate(_Body):
    device_serial: str = Field(min_length=1, max_length=255)
    profile: Literal["flash", "pro"] = "flash"
    record_video: bool = Field(default=False, strict=True)
    between_cases: Literal["keep", "kill"] = "keep"
    app_source: Literal["none", "package", "apk"] = "none"
    app_package: str | None = Field(default=None, max_length=255)
    apk_id: str | None = Field(default=None, max_length=64)
    grant_permissions: bool = Field(default=False, strict=True)
