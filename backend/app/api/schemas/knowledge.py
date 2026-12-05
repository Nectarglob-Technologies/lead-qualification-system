"""Knowledge base: requests and responses (Step 15)."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.schemas.common import ApiModel
from app.services import kb_service


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KbDocumentOut(ApiModel):
    id: int
    title: str
    source_type: str = Field(description="upload, faq or manual")
    file_name: str | None
    programme_code: str | None = Field(description="null = general (all programmes)")
    language: str
    status: str = Field(description="processing, active, failed or archived")
    error: str | None
    valid_until: date | None
    expired: bool = Field(default=False, description="valid_until has passed: not searched")
    pieces: int = 0
    uploaded_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class KbPieceOut(ApiModel):
    chunk_no: int
    page_no: int | None
    section: str | None
    token_count: int | None
    content: str
    embedding_model: str | None


class KbDocumentDetail(KbDocumentOut):
    chunks: list[KbPieceOut] = []
    warnings: list[str] = Field(default=[], description="from this upload / re-processing")
    embedding_model: str | None = None


class KbManualIn(_In):
    title: str = Field(max_length=300, examples=["January 2027 admission deadline"])
    text: str = Field(
        min_length=1,
        max_length=kb_service.MAX_MANUAL_CHARS,
        examples=["Admissions for the January 2027 Online MBA close on 15 December 2026."],
    )
    programme_code: str | None = Field(default=None, examples=["NVU-OMBA"])
    language: str = "en"
    valid_until: date | None = None
    replaces_id: int | None = Field(default=None, description="Archive this document when saved")

    @field_validator("title")
    @classmethod
    def _title(cls, value):
        return kb_service.normalise_title(value)

    @field_validator("language")
    @classmethod
    def _language(cls, value):
        return kb_service.normalise_language(value)


class KbDocumentUpdateIn(_In):
    """Only the fields sent are changed; send null to clear programme_code or valid_until."""

    title: str | None = Field(default=None, max_length=300)
    programme_code: str | None = None
    language: str | None = None
    valid_until: date | None = None

    @field_validator("title")
    @classmethod
    def _title(cls, value):
        return None if value is None else kb_service.normalise_title(value)

    @field_validator("language")
    @classmethod
    def _language(cls, value):
        return None if value is None else kb_service.normalise_language(value)

    def changes(self) -> dict:
        values = {name: getattr(self, name) for name in self.model_fields_set}
        for required in ("title", "language"):
            if required in values and values[required] is None:
                raise ValueError(f"{required} cannot be empty")
        return values


class KbSearchIn(_In):
    query: str = Field(min_length=2, max_length=500, examples=["online MBA fees and EMI"])
    programme_code: str | None = Field(default=None, examples=["NVU-OMBA"])
    limit: int | None = Field(default=None, ge=1, le=20, description="default KB_SEARCH_RESULTS")


class KbHitOut(BaseModel):
    rank: int
    score: float
    chunk_id: int
    document_id: int
    title: str
    section: str | None
    page_no: int | None
    content: str
    programme_code: str | None
    language: str | None
    valid_until: date | None


class KbSearchOut(BaseModel):
    query: str
    words: str = Field(description="what the word search looked for")
    mode: str = Field(description="hybrid (meaning + words) or words (offline embedding model)")
    embedding_model: str
    programme_code: str | None
    warnings: list[str] = []
    results: list[KbHitOut]


class KbReembedOut(BaseModel):
    pieces: int
    embedding_model: str
