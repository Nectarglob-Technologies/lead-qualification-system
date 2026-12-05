"""Knowledge base: documents and their text chunks with embeddings (pgvector)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import Computed, ForeignKey, text
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, created_at, identity_pk, updated_at

# Must match vector(1536) in sql/01_lead_qualification_schema.sql (text-embedding-3-small size)
EMBEDDING_DIMENSIONS = 1536


class KbDocument(Base):
    __tablename__ = "kb_document"

    id: Mapped[int] = identity_pk()
    title: Mapped[str]
    source_type: Mapped[str]  # KbSourceType
    file_name: Mapped[str | None]
    source_url: Mapped[str | None]
    programme_code: Mapped[str | None] = mapped_column(
        ForeignKey("lq.programme.code", ondelete="SET NULL")
    )  # NULL = general
    language: Mapped[str] = mapped_column(server_default=text("'en'"))
    status: Mapped[str] = mapped_column(server_default=text("'processing'"))  # KbStatus
    checksum: Mapped[str | None]  # avoids re-indexing an unchanged file
    error: Mapped[str | None]
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lq.staff_user.id"))
    valid_until: Mapped[date | None]
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    chunks: Mapped[list[KbChunk]] = relationship(
        back_populates="document",
        order_by="KbChunk.chunk_no",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class KbChunk(Base):
    __tablename__ = "kb_chunk"

    id: Mapped[int] = identity_pk()
    document_id: Mapped[int] = mapped_column(ForeignKey("lq.kb_document.id", ondelete="CASCADE"))
    chunk_no: Mapped[int]
    content: Mapped[str]
    page_no: Mapped[int | None]
    section: Mapped[str | None]
    token_count: Mapped[int | None]
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    embedding_model: Mapped[str | None]
    # Filled by the database (generated column); never written by the application
    tsv: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('simple', coalesce(section, '') || ' ' || content)", persisted=True),
    )
    # "metadata" is reserved by SQLAlchemy, so the attribute is named meta
    meta: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = created_at()

    document: Mapped[KbDocument] = relationship(back_populates="chunks")
