"""Helpers shared by the configuration services (Steps 8-10): what changed, and the audit row."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy.orm import Session

from app.models.enums import ActorType
from app.services.audit import record_audit


def plain(value: Any) -> Any:
    """Lists/tuples from the database compare equal to lists from a request."""
    return list(value) if isinstance(value, list | tuple) else value


def snapshot(obj: Any, fields: Iterable[str]) -> dict[str, Any]:
    return {field: plain(getattr(obj, field)) for field in fields}


def changed_fields(obj: Any, changes: Mapping[str, Any]) -> dict[str, Any]:
    """Only the fields whose value is really different."""
    return {k: v for k, v in changes.items() if plain(getattr(obj, k)) != v}


def apply_changes(obj: Any, changes: Mapping[str, Any]) -> dict[str, Any]:
    """Set the changed fields; returns the 'before' values of those fields."""
    before = snapshot(obj, changes)
    for field, value in changes.items():
        setattr(obj, field, value)
    return before


def audit(session: Session, entity: str, entity_id: Any, action: str, actor, **data) -> None:
    record_audit(
        session,
        entity=entity,
        entity_id=entity_id,
        action=action,
        actor_id=actor.id if actor is not None else None,
        actor_type=ActorType.USER if actor is not None else ActorType.SYSTEM,
        **data,
    )
