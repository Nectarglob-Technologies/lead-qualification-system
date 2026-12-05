"""Staff management (Step 6): counsellors, managers and admins in lq.staff_user.

Every change is validated here and written to lq.audit_log with the before/after values of the
fields that changed. Functions flush; the caller (an API route) commits.

Rules that protect the system:
* nobody can change their own role or deactivate themselves;
* the last active admin can never be deactivated or demoted;
* deactivating someone also logs them out (their token_version goes up);
* there is no delete: history (audit log, assignments, dispositions) points to staff users.

Password handling is the Step 4 code (auth_service): policy, Argon2, reset and unlock.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.models import Assignment, Programme, StaffUser
from app.models.enums import ActorType, AssignmentStatus, StaffRole
from app.services import auth_service
from app.services.audit import record_audit

ENTITY = auth_service.ENTITY  # "staff_user"
MAX_CAPACITY = 500

# Profile fields an admin may change with PATCH /staff/{id}
EDITABLE_FIELDS = (
    "full_name",
    "email",
    "phone_e164",
    "role",
    "languages",
    "programme_codes",
    "max_open_leads",
    "crm_user_id",
    "is_available",
)

_LANGUAGE = re.compile(r"^[a-z]{2,3}$")


# ---------------------------------------------------------------------------
# Field rules (also used by the request schemas, so bad input is a 422 before any database work)
# ---------------------------------------------------------------------------
def normalise_languages(values: Iterable[str]) -> list[str]:
    """[' HI', 'en', 'hi'] -> ['hi', 'en']. Short lowercase codes (ISO 639), at least one."""
    result: list[str] = []
    for raw in values:
        code = str(raw).strip().lower()
        if not _LANGUAGE.match(code):
            raise ValueError(f"'{raw}' is not a language code (use short codes such as en, hi, mr)")
        if code not in result:
            result.append(code)
    if not result:
        raise ValueError("at least one language is required")
    return result


def normalise_phone(value: str | None) -> str | None:
    """Store phones as E.164. '98765 43210' / '09876543210' / '919876543210' -> '+919876543210'.

    Numbers without a country code are taken as Indian mobile numbers (10 digits, 6-9 first).
    """
    if value is None:
        return None
    text = re.sub(r"[\s\-().]", "", str(value))
    if not text:
        return None
    if text.startswith("+"):
        digits = text[1:]
        if digits.isdigit() and 8 <= len(digits) <= 15 and digits[0] != "0":
            return text
        raise ValueError("phone must be + country code and number, e.g. +919876543210")
    if not text.isdigit():
        raise ValueError("phone may contain only digits, spaces, dashes, brackets and a leading +")
    if len(text) == 11 and text.startswith("0"):
        text = text[1:]
    if len(text) == 12 and text.startswith("91"):
        text = text[2:]
    if len(text) == 10 and text[0] in "6789":
        return "+91" + text
    raise ValueError("phone must be a 10-digit Indian mobile number or start with + country code")


def normalise_programme_codes(values: Iterable[str]) -> list[str]:
    """Trim and de-duplicate (programme codes are case-sensitive keys, e.g. NVU-OMBA)."""
    result: list[str] = []
    for raw in values:
        code = str(raw).strip()
        if not code:
            raise ValueError("programme codes cannot be empty")
        if code not in result:
            result.append(code)
    return result


def clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def open_lead_counts(session: Session, staff_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Active assignments per staff member (their current workload)."""
    ids = list(staff_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(Assignment.staff_id, func.count())
        .where(Assignment.staff_id.in_(ids), Assignment.status == AssignmentStatus.ACTIVE)
        .group_by(Assignment.staff_id)
    ).all()
    counts = {staff_id: 0 for staff_id in ids}
    counts.update({staff_id: int(count) for staff_id, count in rows})
    return counts


def get_staff(session: Session, staff_id: uuid.UUID) -> StaffUser:
    user = session.get(StaffUser, staff_id)
    if user is None:
        raise NotFoundError("Staff member not found.")
    return user


def _like_pattern(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def staff_query(
    *,
    role: str | None = None,
    active: bool | None = None,
    available: bool | None = None,
    language: str | None = None,
    programme: str | None = None,
    q: str | None = None,
):
    """SELECT for the staff list with the given filters, ordered by name."""
    stmt = select(StaffUser).order_by(StaffUser.full_name, StaffUser.id)
    if role:
        stmt = stmt.where(StaffUser.role == role)
    if active is not None:
        stmt = stmt.where(StaffUser.is_active.is_(active))
    if available is not None:
        stmt = stmt.where(StaffUser.is_available.is_(available))
    if language:
        stmt = stmt.where(StaffUser.languages.contains([language.strip().lower()]))
    if programme:
        # handles this programme, or handles all programmes (empty list)
        stmt = stmt.where(
            StaffUser.programme_codes.contains([programme.strip()])
            | (func.cardinality(StaffUser.programme_codes) == 0)
        )
    if q:
        pattern = _like_pattern(q.strip())
        stmt = stmt.where(
            StaffUser.full_name.ilike(pattern, escape="\\")
            | StaffUser.email.ilike(pattern, escape="\\")
        )
    return stmt


# ---------------------------------------------------------------------------
# Checks used by several changes
# ---------------------------------------------------------------------------
def check_programmes_exist(session: Session, codes: list[str]) -> None:
    if not codes:
        return
    found = set(session.scalars(select(Programme.code).where(Programme.code.in_(codes))))
    missing = [code for code in codes if code not in found]
    if missing:
        raise BadRequestError(
            f"Unknown programme code(s): {', '.join(missing)}.",
            details=[{"field": "programme_codes", "unknown": missing}],
        )


def _other_active_admins(session: Session, user: StaffUser) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(StaffUser)
            .where(
                StaffUser.role == StaffRole.ADMIN,
                StaffUser.is_active.is_(True),
                StaffUser.id != user.id,
            )
        )
        or 0
    )


def _protect_last_admin(session: Session, user: StaffUser, action: str) -> None:
    if user.role == StaffRole.ADMIN and user.is_active and _other_active_admins(session, user) == 0:
        raise ConflictError(
            f"This is the last active admin, so they cannot be {action}. "
            "Make another person an admin first."
        )


def _snapshot(user: StaffUser, fields: Iterable[str]) -> dict[str, Any]:
    return {field: _plain(getattr(user, field)) for field in fields}


def _plain(value: Any) -> Any:
    return list(value) if isinstance(value, list | tuple) else value


def _audit(session: Session, user: StaffUser, action: str, actor: StaffUser | None, **data):
    record_audit(
        session,
        entity=ENTITY,
        entity_id=user.id,
        action=action,
        actor_id=actor.id if actor else None,
        actor_type=ActorType.USER if actor else ActorType.SYSTEM,
        **data,
    )


# ---------------------------------------------------------------------------
# Changes
# ---------------------------------------------------------------------------
def create_staff(
    session: Session,
    *,
    full_name: str,
    email: str,
    password: str,
    role: str,
    profile: Mapping[str, Any],
    actor: StaffUser | None,
) -> StaffUser:
    """New staff member with an initial password (password rules apply). Flushes."""
    codes = list(profile.get("programme_codes") or [])
    check_programmes_exist(session, codes)
    return auth_service.create_staff_user(
        session,
        full_name=full_name,
        email=email,
        password=password,
        role=role,
        actor_id=actor.id if actor else None,
        profile=profile,
    )


def update_staff(
    session: Session, user: StaffUser, changes: Mapping[str, Any], actor: StaffUser
) -> StaffUser:
    """Apply only the given fields. No change, no audit row. Flushes."""
    unknown = set(changes) - set(EDITABLE_FIELDS)
    if unknown:
        raise BadRequestError(f"These fields cannot be changed here: {', '.join(sorted(unknown))}.")

    changed = {
        field: value for field, value in changes.items() if _plain(getattr(user, field)) != value
    }
    if not changed:
        return user

    if "role" in changed:
        if user.id == actor.id:
            raise BadRequestError("You cannot change your own role.")
        if changed["role"] != StaffRole.ADMIN:
            _protect_last_admin(session, user, "demoted")
    if "email" in changed:
        other = auth_service.find_user_by_email(session, changed["email"])
        if other is not None and other.id != user.id:
            raise ConflictError(f"A staff user with email '{changed['email']}' already exists.")
    if "programme_codes" in changed:
        check_programmes_exist(session, changed["programme_codes"])
    if changed.get("is_available") and not user.is_active:
        raise BadRequestError("An inactive staff member cannot be set as available.")

    before = _snapshot(user, changed)
    for field, value in changed.items():
        setattr(user, field, value)
    session.flush()
    _audit(session, user, "update", actor, before=before, after=_snapshot(user, changed))
    return user


def deactivate_staff(session: Session, user: StaffUser, actor: StaffUser) -> int:
    """Block login and new leads, log the person out. Returns open leads still assigned.

    Already inactive: nothing changes. Reassigning their open leads is Step 28 (routing).
    """
    if user.id == actor.id:
        raise BadRequestError("You cannot deactivate your own account.")
    open_leads = open_lead_counts(session, [user.id])[user.id]
    if not user.is_active:
        return open_leads
    _protect_last_admin(session, user, "deactivated")

    before = _snapshot(user, ("is_active", "is_available"))
    user.is_active = False
    user.is_available = False
    if user.credential is not None:
        user.credential.token_version += 1  # every existing token stops working
    session.flush()
    _audit(
        session,
        user,
        "deactivate",
        actor,
        before=before,
        after={**_snapshot(user, ("is_active", "is_available")), "open_leads": open_leads},
    )
    return open_leads


def activate_staff(session: Session, user: StaffUser, actor: StaffUser) -> StaffUser:
    """Allow login again. Availability stays off until they (or a manager) switch it on."""
    if user.is_active:
        return user
    user.is_active = True
    session.flush()
    _audit(session, user, "activate", actor, before={"is_active": False}, after={"is_active": True})
    return user


def set_availability(
    session: Session, user: StaffUser, available: bool, actor: StaffUser
) -> StaffUser:
    """On shift / off shift. Flushes."""
    if user.is_available == available:
        return user
    if available and not user.is_active:
        raise BadRequestError("An inactive staff member cannot be set as available.")
    user.is_available = available
    session.flush()
    _audit(
        session,
        user,
        "availability",
        actor,
        before={"is_available": not available},
        after={"is_available": available},
    )
    return user


def reset_staff_password(
    session: Session, user: StaffUser, new_password: str, actor: StaffUser
) -> StaffUser:
    """New password, account unlocked, old tokens invalid (Step 4 logic). Flushes."""
    return auth_service.reset_password(session, user.email, new_password, actor_id=actor.id)
