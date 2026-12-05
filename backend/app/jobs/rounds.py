"""What each background job does. The manual scripts (whatsapp_worker, email_worker) and the
Celery tasks call the same functions, so behaviour is identical either way.

Each function opens its own database sessions, commits its own work and returns a small
summary (counts only, never message text).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.core.config import Settings
from app.db.session import session_scope

logger = logging.getLogger("app.jobs")
_gateways: dict[int, Any] = {}
CLOSED_STATUSES = ("enrolled", "closed")
RESCORE_BATCH = 200


def _gateway(settings: Settings):
    """The AI gateway (None = fake AI), built once per settings object."""
    if settings.ai_provider == "fake":
        return None
    key = id(settings)
    if key not in _gateways:
        from app.ai.gateway import build_gateway

        _gateways[key] = build_gateway(settings)
    return _gateways[key]


def whatsapp_round(settings: Settings, *, limit: int = 100) -> dict[str, Any]:
    """Inbox -> agent; stuck 'sending' -> delivery unknown; queued -> sent (when live);
    old review rows cleaned."""
    if not settings.whatsapp_enabled:
        return {"skipped": "WhatsApp is disabled"}
    from app.integrations.whatsapp.cloud_api import CloudApiClient
    from app.services import whatsapp_service as service

    with session_scope() as session:
        events = service.process_queue(
            session, settings=settings, gateway=_gateway(settings), limit=limit
        )
    with session_scope() as session:
        stuck = service.sweep_stuck(session, settings=settings)
        purged = service.purge_review(session, settings=settings)
    sent = 0
    if not settings.whatsapp_live_send_problems():
        with CloudApiClient(settings) as client, session_scope() as session:
            sent = service.process_outbound(session, client, settings=settings, limit=limit)
    return {"events": events, "sent": sent, "delivery_unknown": stuck, "review_cleaned": purged}


def email_client(settings: Settings):
    from app.integrations.email.auth import token_provider
    from app.integrations.email.graph import GraphMailClient

    tokens = token_provider(settings)
    return GraphMailClient(settings, tokens)


def email_round(settings: Settings, *, limit: int = 50, read_mailbox: bool = True) -> dict:
    """Stuck 'sending' -> delivery unknown; queued -> sent (when live); the LQA folder read."""
    if not settings.email_enabled:
        return {"skipped": "Email is disabled"}
    problems = settings.email_config_problems()
    if problems:
        return {"skipped": "Email is not set up: " + "; ".join(problems)}
    from app.services import email_service as service

    result: dict[str, Any] = {}
    with session_scope() as session:
        result["delivery_unknown"] = service.sweep_stuck(session, settings=settings)
    with email_client(settings) as client:
        if not settings.email_live_send_problems():
            with session_scope() as session:
                result["sent"] = service.process_outbound(
                    session, client, settings=settings, limit=limit
                )
        if read_mailbox:
            with session_scope() as session:
                mail = service.check_mailbox(session, client, settings=settings)
            result.update(
                read=mail.read, replies=mail.replies, bounces=mail.bounces, skipped=mail.skipped
            )
    return result


def rescore_open_leads(settings: Settings) -> dict[str, Any]:
    """Nightly: score every open lead again, so time-based rules (silence, no two-way contact,
    planned start) move tiers by themselves. A history row only when score or tier changed."""
    from app.models import Lead
    from app.models.enums import ScoreTrigger
    from app.services import scoring_service

    with session_scope() as session:
        ids = list(
            session.scalars(
                select(Lead.id)
                .where(
                    Lead.merged_into_lead_id.is_(None),
                    Lead.status.not_in(CLOSED_STATUSES),
                )
                .order_by(Lead.id)
            )
        )
    counts = {"leads": len(ids), "changed": 0, "failed": 0}
    for start in range(0, len(ids), RESCORE_BATCH):
        with session_scope() as session:
            for lead_id in ids[start : start + RESCORE_BATCH]:
                try:
                    with session.begin_nested():
                        outcome = scoring_service.score_lead(
                            session, lead_id, trigger=ScoreTrigger.TIME
                        )
                except Exception:  # noqa: BLE001 - one lead must not stop the others
                    counts["failed"] += 1
                    continue
                if outcome.saved:
                    counts["changed"] += 1
    counts["finished_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    return counts


def campaign_tick(settings: Settings) -> dict[str, Any]:
    """Running campaigns: enrol new leads, send due steps (inside their hours), stop / complete."""
    from app.services import campaign_service

    with session_scope() as session:
        return campaign_service.tick(session, settings=settings).as_dict()


def routing(settings: Settings) -> dict[str, Any]:
    """Overdue assignments -> another counsellor; Hot / handed-over leads -> a counsellor;
    callbacks a day past due -> missed."""
    from app.services import routing_service

    with session_scope() as session:
        result = routing_service.run_routing(session, settings=settings).as_dict()
    with session_scope() as session:
        result["callbacks_missed"] = routing_service.mark_missed_callbacks(session)
    return result


def revisit_due(settings: Settings) -> dict[str, Any]:
    """'Revisit on' dates reached: those leads can be contacted by nurture campaigns again."""
    from app.services import routing_service

    with session_scope() as session:
        return {"back_to_nurture": routing_service.revisit_due(session)}


def data_retention(settings: Settings) -> dict[str, Any]:
    from app.services import privacy_service

    with session_scope() as session:
        return privacy_service.purge_old_data(session, settings)


def watchdog(settings: Settings) -> dict[str, Any]:
    import redis

    from app.services import monitoring_service

    client = redis.Redis.from_url(
        settings.redis_url, socket_connect_timeout=3, socket_timeout=3, decode_responses=True
    )
    mail = None
    if settings.alert_email_list and not settings.email_live_send_problems():
        try:
            mail = email_client(settings)
        except Exception as error:  # noqa: BLE001 - still log problems if email is unavailable
            logger.warning("alert email client not available: %s", type(error).__name__)
    try:
        with session_scope() as session:
            return monitoring_service.watchdog(session, settings, client, mail)
    finally:
        if mail is not None:
            mail.close()
