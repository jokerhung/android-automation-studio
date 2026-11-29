from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_DEVICES = 50
MAX_PARALLEL = 20
MAX_GOAL_CHARACTERS = 20_000


class FarmBatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str = Field(min_length=1, max_length=MAX_GOAL_CHARACTERS)
    device_serials: list[str] = Field(min_length=1, max_length=MAX_DEVICES)
    max_parallel: int = Field(ge=1, le=MAX_PARALLEL, strict=True)
    profile: Literal["flash", "pro"] = "flash"
    verification_level: Literal["off", "final", "checkpoints", "strict"] | None = None
    explorer_mode: Literal["flash", "pro", "ultra"] | None = None
    locked_app_package: str | None = Field(default=None, max_length=255)
    #: Off unless asked for: a farm run then records no screen video.
    record_video: bool = Field(default=False, strict=True)

    @field_validator("goal")
    @classmethod
    def goal_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value.strip()

    @field_validator("device_serials")
    @classmethod
    def serials_distinct(cls, value: list[str]) -> list[str]:
        if any(not serial.strip() or len(serial) > 255 for serial in value):
            raise ValueError("contains an empty or overlong serial")
        if len(set(value)) != len(value):
            raise ValueError("must not repeat a device")
        return value
