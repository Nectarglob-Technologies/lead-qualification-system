"""The background jobs and how often they run (times are India time, Asia/Kolkata)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from app.jobs import rounds


@dataclass(frozen=True)
class Job:
    name: str
    description: str
    run: Callable[[Any], dict]  # run(settings) -> summary
    every_seconds: int | None = None  # a repeating job...
    daily_at: tuple[int, int] | None = None  # ...or once a day at (hour, minute) India time
    lock_seconds: int = 300  # the longest one run may take before another may start

    @property
    def schedule_text(self) -> str:
        if self.every_seconds:
            seconds = self.every_seconds
            return f"every {seconds} seconds" if seconds < 60 else f"every {seconds // 60} min"
        hour, minute = self.daily_at or (0, 0)
        return f"daily at {hour:02d}:{minute:02d} IST"


JOBS: tuple[Job, ...] = (
    Job(
        "whatsapp_round",
        "WhatsApp: inbox to agent, safe sending, delivery unknown, review clean-up",
        rounds.whatsapp_round,
        every_seconds=10,
        lock_seconds=180,
    ),
    Job(
        "email_round",
        "Email: safe sending, delivery unknown, reading the LQA folder",
        rounds.email_round,
        every_seconds=60,
        lock_seconds=300,
    ),
    Job(
        "campaign_tick",
        "Campaigns: enrol leads, send due steps in their hours, stop on reply",
        rounds.campaign_tick,
        every_seconds=60,
        lock_seconds=600,
    ),
    Job(
        "routing",
        "Counsellors: assign Hot / qualified Warm / handed-over leads, reassign missed deadlines",
        rounds.routing,
        every_seconds=60,
        lock_seconds=300,
    ),
    Job(
        "revisit_due",
        "Revisit dates reached: leads go back to AI nurture",
        rounds.revisit_due,
        daily_at=(8, 0),
        lock_seconds=1800,
    ),
    Job(
        "data_retention",
        "Privacy: empty old raw webhook bodies and erase long-closed leads if configured",
        rounds.data_retention,
        daily_at=(3, 0),
        lock_seconds=3600,
    ),
    Job(
        "watchdog",
        "Monitoring: stopped or failed jobs, messages to review, failed sends -> alert",
        rounds.watchdog,
        every_seconds=300,
        lock_seconds=600,
    ),
    Job(
        "nightly_rescore",
        "Score every open lead again (silence, no contact, planned start)",
        rounds.rescore_open_leads,
        daily_at=(2, 0),
        lock_seconds=3 * 3600,
    ),
)
BY_NAME = {job.name: job for job in JOBS}


def interval(job: Job) -> timedelta | None:
    return timedelta(seconds=job.every_seconds) if job.every_seconds else None
