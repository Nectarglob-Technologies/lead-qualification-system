"""Monitoring (Part 4): what needs attention, and alerts to the people who look after LQA.

problems     background jobs that stopped or failed, WhatsApp messages waiting for review,
             many failed sends in the last hour, email switched on but not set up, leads
             waiting for a counsellor with nobody free
watchdog     (job, every 5 minutes) logs each problem and emails ALERT_EMAILS (once per
             problem every ALERT_REPEAT_HOURS; needs email live). The System status page
             shows the same list (GET /api/v1/system/problems).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings

logger = logging.getLogger("app.monitoring")
ALERT_PREFIX = "lqa:alert:"
FAILED_SENDS_PER_HOUR = 10


def _p(key: str, level: str, text: str) -> dict[str, str]:
    return {"key": key, "level": level, "text": text}


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def job_problems(redis_client, now: datetime | None = None) -> list[dict[str, str]]:
    from app.jobs.registry import JOBS
    from app.jobs.runner import read_status

    now = now or datetime.now(UTC)
    found = []
    for job in JOBS:
        if job.name == "watchdog":
            continue
        status = read_status(redis_client, job.name)
        finished = _parse(status.get("last_finished"))
        allowed = (
            timedelta(seconds=max(job.every_seconds * 5, 600))
            if job.every_seconds
            else timedelta(hours=26)
        )
        if finished is None:
            if status.get("runs", 0) == 0:
                found.append(
                    _p(
                        f"job_never:{job.name}",
                        "error",
                        f"Job '{job.name}' has never run: is the scheduler running?",
                    )
                )
            continue
        if now - finished > allowed and not status.get("running"):
            found.append(
                _p(
                    f"job_stale:{job.name}",
                    "error",
                    f"Job '{job.name}' has not run since {finished:%d %b %H:%M} UTC:"
                    " check the worker and scheduler windows / services",
                )
            )
        elif status.get("ok") is False:
            found.append(
                _p(
                    f"job_failed:{job.name}",
                    "error",
                    f"Job '{job.name}' failed: {status.get('error') or 'see logs'}",
                )
            )
    return found


def data_problems(session: Session, settings: Settings) -> list[dict[str, str]]:
    from app.models import Touchpoint, WhatsAppWebhookEvent
    from app.services import routing_service

    found = []
    review = session.scalar(
        select(func.count(WhatsAppWebhookEvent.id)).where(
            WhatsAppWebhookEvent.processing_status == "failed"
        )
    )
    if review:
        found.append(
            _p(
                "whatsapp_review",
                "warn",
                f"{review} WhatsApp message(s) could not be processed: see "
                "GET /api/v1/whatsapp/review",
            )
        )
    hour_ago = datetime.now(UTC) - timedelta(hours=1)
    failed = session.scalar(
        select(func.count(Touchpoint.id)).where(
            Touchpoint.status == "failed", Touchpoint.failed_at >= hour_ago
        )
    )
    if failed and failed >= FAILED_SENDS_PER_HOUR:
        found.append(
            _p(
                "failed_sends",
                "error",
                f"{failed} messages failed to send in the last hour (token expired?"
                " number blocked?): open a lead's communication history",
            )
        )
    if settings.email_enabled and settings.email_config_problems():
        found.append(
            _p(
                "email_setup",
                "error",
                "Email is on but not set up: " + "; ".join(settings.email_config_problems()),
            )
        )
    if settings.routing_enabled:
        waiting = len(session.scalars(routing_service.needs_person_query(lock=False)).all())
        if waiting:
            found.append(
                _p(
                    "leads_waiting",
                    "warn",
                    f"{waiting} lead(s) need a counsellor but nobody is free "
                    "(on shift, under their maximum, right programme)",
                )
            )
    return found


def problems(session: Session, settings: Settings, redis_client) -> list[dict[str, str]]:
    found = []
    try:
        if redis_client is None:
            raise ConnectionError("no client")
        found += job_problems(redis_client)
    except Exception as error:  # noqa: BLE001 - Memurai down is itself the problem
        found.append(
            _p("redis", "error", f"Memurai / Redis cannot be reached ({type(error).__name__})")
        )
    found += data_problems(session, settings)
    return found


def _alert_html(items: list[dict[str, str]]) -> str:
    from html import escape

    rows = "".join(f"<li>{escape(i['text'])}</li>" for i in items)
    return f"<p>Lead Qualification needs attention:</p><ul>{rows}</ul>"


def watchdog(session: Session, settings: Settings, redis_client, client=None) -> dict[str, Any]:
    found = problems(session, settings, redis_client)
    for item in found:
        log = logger.error if item["level"] == "error" else logger.warning
        log("attention: %s", item["text"])
    fresh = [
        item
        for item in found
        if redis_client is not None
        and redis_client.set(
            ALERT_PREFIX + item["key"], "1", nx=True, ex=settings.alert_repeat_hours * 3600
        )
    ]
    sent = 0
    if fresh and client is not None:
        for to in settings.alert_email_list:
            try:
                draft = client.create_draft(to, "LQA needs attention", _alert_html(fresh))
                client.send_draft(draft.id, to)
                sent += 1
            except Exception as error:  # noqa: BLE001 - logged; the next problem tries again
                logger.error("alert email to %s failed: %s", to, type(error).__name__)
    return {"problems": len(found), "new": len(fresh), "emails": sent}
