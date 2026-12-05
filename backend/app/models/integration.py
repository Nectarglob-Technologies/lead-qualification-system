"""Exchanges with outside systems, and the audit trail of changes."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at, identity_pk


class IntegrationSyncLog(Base):
    """Every exchange with the CRM or a channel provider (successes and failures)."""

    __tablename__ = "integration_sync_log"

    id: Mapped[int] = identity_pk()
    system: Mapped[str]  # SyncSystem
    lead_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lq.lead.id", ondelete="SET NULL"))
    direction: Mapped[str]  # SyncDirection
    operation: Mapped[str]  # import, update_fields, webhook, send ...
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str]  # SyncStatus
    error: Mapped[str | None]
    created_at: Mapped[datetime] = created_at()


class AuditLog(Base):
    """Who changed what, and when, with before/after values."""

    __tablename__ = "audit_log"

    id: Mapped[int] = identity_pk()
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lq.staff_user.id"))
    actor_type: Mapped[str] = mapped_column(server_default=text("'user'"))  # ActorType
    entity: Mapped[str]  # scoring_config, answer_option, lead ...
    entity_id: Mapped[str]
    action: Mapped[str]  # create, update, activate, delete, export
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_at()
