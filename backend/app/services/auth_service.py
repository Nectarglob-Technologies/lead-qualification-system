"""Login rules: authenticate, lock out, change password, log out, create and reset users.

Security behaviour
- Unknown email and wrong password get the SAME message and take about the same time.
- After LOGIN_MAX_ATTEMPTS wrong passwords the account is locked for LOGIN_LOCK_MINUTES.
  The "locked" message is shown only when the password was correct (so it reveals nothing
  to someone guessing).
- Inactive users cannot log in; their existing tokens stop working (checked per request).
- Logout and password change raise token_version: all older tokens become invalid.
- Every security event is written to the audit log (never the password).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BadRequestError, ConflictError, NotFoundError, UnauthorizedError
from app.core.password_policy import password_problems
from app.core.passwords import burn_verification_time, hash_password, verify_password
from app.core.tokens import create_access_token
from app.models import StaffCredential, StaffUser
from app.models.enums import ActorType, StaffRole
from app.services.audit import record_audit

GENERIC_LOGIN_ERROR = "Email or password is incorrect."
ENTITY = "staff_user"


@dataclass(frozen=True)
class LoginResult:
    user: StaffUser
    access_token: str
    expires_at: datetime


def _now() -> datetime:
    return datetime.now(UTC)


def _issue_token(user: StaffUser, settings: Settings, now: datetime) -> LoginResult:
    token, expires = create_access_token(
        user_id=user.id,
        role=user.role,
        token_version=user.credential.token_version,
        settings=settings,
        now=now,
    )
    return LoginResult(user=user, access_token=token, expires_at=expires)


def find_user_by_email(session: Session, email: str) -> StaffUser | None:
    # email is citext: comparison ignores upper/lower case
    return session.scalars(select(StaffUser).where(StaffUser.email == email.strip())).first()


def authenticate(
    session: Session,
    email: str,
    password: str,
    settings: Settings,
    client_address: str | None = None,
    now: datetime | None = None,
) -> LoginResult:
    """Check email + password; return a token or raise UnauthorizedError. Commits."""
    now = now or _now()
    context = {"client": client_address}
    user = find_user_by_email(session, email)
    credential = user.credential if user else None

    if user is None or credential is None:
        burn_verification_time(password)
        record_audit(
            session,
            entity=ENTITY,
            entity_id="unknown",
            action="login_failed",
            actor_type=ActorType.SYSTEM,
            after={**context, "reason": "unknown_email", "email": email.strip()[:254]},
        )
        session.commit()
        raise UnauthorizedError(GENERIC_LOGIN_ERROR)

    correct, new_hash = verify_password(password, credential.password_hash)

    # Locked account: only say so when the password was right
    if credential.locked_until and credential.locked_until > now:
        record_audit(
            session,
            entity=ENTITY,
            entity_id=user.id,
            action="login_blocked",
            actor_id=user.id,
            after={**context, "locked_until": credential.locked_until},
        )
        session.commit()
        if correct:
            minutes = max(1, int((credential.locked_until - now).total_seconds() // 60) + 1)
            raise UnauthorizedError(
                "This account is temporarily locked after too many failed attempts. "
                f"Try again in about {minutes} minute(s)."
            )
        raise UnauthorizedError(GENERIC_LOGIN_ERROR)

    if not correct:
        credential.failed_attempts += 1
        record_audit(
            session,
            entity=ENTITY,
            entity_id=user.id,
            action="login_failed",
            actor_id=user.id,
            after={
                **context,
                "reason": "wrong_password",
                "failed_attempts": credential.failed_attempts,
            },
        )
        if credential.failed_attempts >= settings.login_max_attempts:
            credential.locked_until = now + timedelta(minutes=settings.login_lock_minutes)
            credential.failed_attempts = 0
            record_audit(
                session,
                entity=ENTITY,
                entity_id=user.id,
                action="account_locked",
                actor_id=user.id,
                after={**context, "locked_until": credential.locked_until},
            )
        session.commit()
        raise UnauthorizedError(GENERIC_LOGIN_ERROR)

    if not user.is_active:
        record_audit(
            session,
            entity=ENTITY,
            entity_id=user.id,
            action="login_refused_inactive",
            actor_id=user.id,
            after=context,
        )
        session.commit()
        raise UnauthorizedError("This account is inactive. Please contact your administrator.")

    credential.failed_attempts = 0
    credential.locked_until = None
    credential.last_login_at = now
    if new_hash:  # hashing settings were upgraded: store the stronger hash
        credential.password_hash = new_hash
    record_audit(
        session, entity=ENTITY, entity_id=user.id, action="login", actor_id=user.id, after=context
    )
    session.commit()
    return _issue_token(user, settings, now)


def change_password(
    session: Session,
    user: StaffUser,
    current_password: str,
    new_password: str,
    settings: Settings,
    now: datetime | None = None,
) -> LoginResult:
    """Change the user's own password; all older tokens stop working. Commits."""
    now = now or _now()
    credential = user.credential
    correct, _ = verify_password(current_password, credential.password_hash)
    if not correct:
        raise BadRequestError("The current password is incorrect.")
    if new_password == current_password:
        raise BadRequestError("The new password must be different from the current one.")
    problems = password_problems(new_password, user.email)
    if problems:
        raise BadRequestError(
            "The new password does not meet the password rules.", details=problems
        )

    credential.password_hash = hash_password(new_password)
    credential.password_changed_at = now
    credential.token_version += 1
    record_audit(
        session, entity=ENTITY, entity_id=user.id, action="password_change", actor_id=user.id
    )
    session.commit()
    return _issue_token(user, settings, now)


def logout(session: Session, user: StaffUser) -> None:
    """Invalidate all of the user's current tokens (every device). Commits."""
    user.credential.token_version += 1
    record_audit(session, entity=ENTITY, entity_id=user.id, action="logout", actor_id=user.id)
    session.commit()


def create_staff_user(
    session: Session,
    *,
    full_name: str,
    email: str,
    password: str,
    role: str = StaffRole.COUNSELLOR,
    actor_id: uuid.UUID | None = None,
    profile: Mapping[str, Any] | None = None,
) -> StaffUser:
    """Create a staff user with a password. Flushes; the caller commits.

    `profile` sets other lq.staff_user columns (languages, programme_codes, max_open_leads, ...)
    already validated by the caller (Step 6 staff_service); they are included in the audit row.
    """
    full_name, email = full_name.strip(), email.strip()
    if not full_name:
        raise BadRequestError("Full name is required.")
    if "@" not in email or len(email) > 254:
        raise BadRequestError("A valid email address is required.")
    if role not in {r.value for r in StaffRole}:
        raise BadRequestError(f"Unknown role '{role}'.")
    if find_user_by_email(session, email) is not None:
        raise ConflictError(f"A staff user with email '{email}' already exists.")
    problems = password_problems(password, email)
    if problems:
        raise BadRequestError("The password does not meet the password rules.", details=problems)

    extra = dict(profile or {})
    user = StaffUser(full_name=full_name, email=email, role=role, **extra)
    user.credential = StaffCredential(password_hash=hash_password(password))
    session.add(user)
    session.flush()
    record_audit(
        session,
        entity=ENTITY,
        entity_id=user.id,
        action="create",
        actor_id=actor_id,
        actor_type=ActorType.USER if actor_id else ActorType.SYSTEM,
        after={"full_name": full_name, "email": email, "role": role, **extra},
    )
    return user


def reset_password(
    session: Session,
    email: str,
    new_password: str,
    actor_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> StaffUser:
    """Set a new password, unlock the account and invalidate old tokens. Flushes."""
    now = now or _now()
    user = find_user_by_email(session, email)
    if user is None:
        raise NotFoundError(f"No staff user with email '{email.strip()}'.")
    problems = password_problems(new_password, user.email)
    if problems:
        raise BadRequestError("The password does not meet the password rules.", details=problems)

    credential = user.credential
    if credential is None:
        user.credential = credential = StaffCredential(password_hash=hash_password(new_password))
    else:
        credential.password_hash = hash_password(new_password)
        credential.token_version += 1
    credential.password_changed_at = now
    credential.failed_attempts = 0
    credential.locked_until = None
    session.flush()
    record_audit(
        session,
        entity=ENTITY,
        entity_id=user.id,
        action="password_reset",
        actor_id=actor_id,
        actor_type=ActorType.USER if actor_id else ActorType.SYSTEM,
    )
    return user
