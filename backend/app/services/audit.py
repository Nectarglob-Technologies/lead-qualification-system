"""Audit trail: who did what, to which record, with before/after values (lq.audit_log).

    record_audit(session, entity="scoring_config", entity_id=config.id, action="activate",
                 actor_id=user.id, before={...}, after={...})

Passwords, hashes, tokens and other secrets are masked before saving.
The entry is added to the caller's session and saved with the caller's commit.
"""

from __future__ import annotations

import json
import uuid
from typing import TYPE_CHECKING, Any

from app.core.logging import redact_value

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models import AuditLog


def sanitize_for_audit(data: dict[str, Any] | None) -> dict[str, Any] | None:
    """Mask secrets and make values JSON-safe (dates, UUIDs, decimals become text)."""
    if data is None:
        return None
    masked = redact_value("audit", data)
    return json.loads(json.dumps(masked, default=str))


def record_audit(
    session: Session,
    *,
    entity: str,
    entity_id: Any,
    action: str,
    actor_id: uuid.UUID | None = None,
    actor_type: str = "user",
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> AuditLog:
    from app.models import AuditLog

    entry = AuditLog(
        actor_id=actor_id,
        actor_type=actor_type,
        entity=entity,
        entity_id=str(entity_id),
        action=action,
        before=sanitize_for_audit(before),
        after=sanitize_for_audit(after),
    )
    session.add(entry)
    return entry
