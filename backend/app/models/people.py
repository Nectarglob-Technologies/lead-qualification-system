"""People who use the system: admins, managers, counsellors.

lq.staff_user        profile and role
lq.staff_credential  login data (password hash, lockout, token version), migration 0002
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Text, text
from sqlalchemy.dialects.postgresql import ARRAY  # text[] columns: supports @>, &&, ANY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, created_at, updated_at, uuid_pk
from app.db.types import CIText


class StaffUser(Base):
    __tablename__ = "staff_user"

    id: Mapped[uuid.UUID] = uuid_pk()
    full_name: Mapped[str]
    email: Mapped[str] = mapped_column(CIText(), unique=True)
    phone_e164: Mapped[str | None]
    role: Mapped[str]  # StaffRole
    languages: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{en}'::text[]")
    )  # e.g. ["en", "hi"]
    programme_codes: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )  # programmes handled; empty = all
    max_open_leads: Mapped[int] = mapped_column(server_default=text("40"))
    crm_user_id: Mapped[str | None]
    is_available: Mapped[bool] = mapped_column(server_default=text("true"))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    # Login data lives in its own table (loaded only when needed)
    credential: Mapped[StaffCredential | None] = relationship(
        back_populates="staff", cascade="all, delete-orphan", passive_deletes=True
    )


class StaffCredential(Base):
    """Login credentials for one staff user. Never returned by the API."""

    __tablename__ = "staff_credential"

    staff_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("lq.staff_user.id", ondelete="CASCADE"), primary_key=True
    )
    password_hash: Mapped[str]  # Argon2 hash, never the password itself
    password_changed_at: Mapped[datetime] = created_at()
    failed_attempts: Mapped[int] = mapped_column(server_default=text("0"))
    locked_until: Mapped[datetime | None]
    last_login_at: Mapped[datetime | None]
    token_version: Mapped[int] = mapped_column(server_default=text("0"))  # +1 = old tokens invalid
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    staff: Mapped[StaffUser] = relationship(back_populates="credential")

    def __repr__(self) -> str:  # never show the hash
        return f"<StaffCredential staff_id={self.staff_id!r}>"
