"""Background job status (Step 21), as shown on the System status page."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from app.api.schemas.common import ApiModel


class JobStatusOut(ApiModel):
    name: str
    description: str
    schedule: str = Field(examples=["every 10 seconds", "daily at 02:00 IST"])
    last_started: str | None = None
    last_finished: str | None = None
    running: bool = False
    ok: bool | None = Field(None, description="Result of the last run; None = never ran")
    summary: dict[str, Any] | None = Field(None, description="Counts from the last run")
    error: str | None = None
    duration_ms: int | None = None
    runs: int = 0
    failures: int = 0
    skipped: int = Field(0, description="Runs skipped because the previous one was still going")


class JobsOut(ApiModel):
    redis_ok: bool
    problem: str | None = Field(None, description="Why the job status could not be read")
    jobs: list[JobStatusOut]
