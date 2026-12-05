"""Knowledge-base documents (Step 15): upload, index, replace, edit, archive, delete, re-process.

Indexing = extract text (kb_extract) -> pieces (kb_chunking) -> embeddings through the AI
gateway (Step 5) -> rows in lq.kb_chunk. A file that cannot be used (wrong type, scanned PDF,
empty) is refused and nothing is saved. When the AI call fails, the document is saved as
'failed' with the reason and can be re-processed later from the kept original file.

Services flush, routes commit. Every change writes an audit row.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.ai.errors import AIError
from app.core.errors import AppError, BadRequestError, ConflictError, NotFoundError
from app.models import KbChunk, KbDocument, Programme
from app.models.enums import KbSourceType, KbStatus
from app.services import kb_files
from app.services.catalogue_service import today_in_india
from app.services.changes import apply_changes, audit, changed_fields
from app.services.kb_chunking import chunk
from app.services.kb_extract import (
    FAQ_TYPES,
    Block,
    Extracted,
    KbFileError,
    decode,
    extension,
    extract,
)
from app.services.kb_search import model_id
from app.services.staff_service import normalise_languages

logger = logging.getLogger("app.kb")
ENTITY = "kb_document"
EDITABLE = ("title", "programme_code", "language", "valid_until")
MAX_TITLE = 200
MAX_MANUAL_CHARS = 20_000


@dataclass
class IndexReport:
    pieces: int = 0
    embedding_model: str | None = None
    tokens: int = 0
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------------------
# Field rules (shared with the request schemas)
# ---------------------------------------------------------------------------------------
def normalise_title(value: str | None) -> str:
    text = " ".join((value or "").split())
    if not text:
        raise ValueError("a title is required")
    if len(text) > MAX_TITLE:
        raise ValueError(f"the title is longer than {MAX_TITLE} characters")
    return text


def normalise_language(value: str | None) -> str:
    return normalise_languages([value or "en"])[0]


def _check_programme(session: Session, code: str | None) -> str | None:
    if code is None or not str(code).strip():
        return None
    code = str(code).strip().upper()
    if session.get(Programme, code) is None:
        raise BadRequestError(f"Programme {code} does not exist.")
    return code


def title_from_file(file_name: str) -> str:
    stem = Path(file_name or "document").stem.replace("_", " ").replace("-", " ")
    return normalise_title(stem[:MAX_TITLE] or "Document")


# ---------------------------------------------------------------------------------------
# Original files
# ---------------------------------------------------------------------------------------
def checksum(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def original_name(doc: KbDocument) -> str:
    """The kept original's name: "<checksum><extension>" (".txt" for manual facts)."""
    return f"{doc.checksum}{extension(doc.file_name or '') or '.txt'}"


def _store(settings, doc: KbDocument, content: bytes) -> None:
    kb_files.original_store(settings).save(original_name(doc), content)


def read_original(settings, doc: KbDocument) -> bytes | None:
    """The kept original file, or None when it is not kept."""
    if not doc.checksum:
        return None
    return kb_files.original_store(settings).read(original_name(doc))


def remove_original(settings, name: str) -> None:
    """A file that cannot be removed does not block deleting the document (it is logged)."""
    try:
        kb_files.original_store(settings).delete(name)
    except (OSError, AppError) as error:
        logger.warning("Could not remove the knowledge-base original %s: %s", name, error)


# ---------------------------------------------------------------------------------------
# Indexing
# ---------------------------------------------------------------------------------------
def embedding_text(doc: KbDocument, section: str | None, content: str) -> str:
    """What is embedded: title and section give a short piece its context."""
    return "\n".join(part for part in (doc.title, section, content) if part)


def _index(
    session: Session, doc: KbDocument, extracted: Extracted, gateway, settings
) -> IndexReport:
    report = IndexReport(warnings=list(extracted.warnings))
    pieces = chunk(
        extracted.blocks, size=settings.kb_chunk_tokens, overlap=settings.kb_chunk_overlap
    )
    session.execute(delete(KbChunk).where(KbChunk.document_id == doc.id))
    session.flush()
    try:
        result = gateway.embed(
            [embedding_text(doc, p.section, p.content) for p in pieces], purpose="kb_index"
        )
    except AIError as error:
        doc.status, doc.error = (
            KbStatus.FAILED,
            f"Embeddings failed ({error.kind}): re-process later",
        )
        session.flush()
        report.warnings.append(doc.error)
        return report
    report.embedding_model = f"{result.usage.api}:{result.usage.model}"
    report.tokens = result.usage.tokens_in
    for number, (piece, vector) in enumerate(zip(pieces, result.vectors, strict=True), start=1):
        session.add(
            KbChunk(
                document_id=doc.id,
                chunk_no=number,
                content=piece.content,
                page_no=piece.page,
                section=(piece.section or None) and piece.section[:300],
                token_count=piece.token_count,
                embedding=vector,
                embedding_model=report.embedding_model,
                meta={"kind": piece.kind, "file_type": extracted.file_type},
            )
        )
    doc.status, doc.error = KbStatus.ACTIVE, None
    report.pieces = len(pieces)
    session.flush()
    return report


def _read(content: bytes, file_name: str, settings) -> Extracted:
    try:
        return extract(content, file_name, max_pages=settings.kb_max_pages)
    except KbFileError as error:
        raise BadRequestError(str(error)) from None


def _duplicate(session: Session, digest: str) -> None:
    existing = session.scalar(select(KbDocument).where(KbDocument.checksum == digest))
    if existing is not None:
        raise ConflictError(
            f"This file is already uploaded as document #{existing.id} ('{existing.title}', "
            f"{existing.status}). Re-process or delete that one instead.",
            details={"document_id": existing.id},
        )


def _replaced(session: Session, replaces_id: int | None) -> KbDocument | None:
    if replaces_id is None:
        return None
    old = session.get(KbDocument, replaces_id)
    if old is None:
        raise NotFoundError(f"Document #{replaces_id} (to be replaced) not found.")
    if old.status == KbStatus.ARCHIVED:
        raise BadRequestError(f"Document #{replaces_id} is already archived.")
    return old


def _finish(session, doc, old, actor, report, action, settings) -> IndexReport:
    if old is not None and doc.status == KbStatus.ACTIVE:
        old.status = KbStatus.ARCHIVED
        audit(session, ENTITY, old.id, "archive", actor, after={"replaced_by": doc.id})
    if doc.valid_until and doc.valid_until < today_in_india():
        report.warnings.append(
            f"valid until {doc.valid_until:%d %b %Y} is in the past: searches leave it out"
        )
    audit(
        session,
        ENTITY,
        doc.id,
        action,
        actor,
        after={
            "title": doc.title,
            "programme_code": doc.programme_code,
            "status": doc.status,
            "pieces": report.pieces,
            "embedding_model": report.embedding_model,
            "replaces": old.id if old else None,
        },
    )
    session.flush()
    return report


def upload_document(
    session: Session,
    content: bytes,
    file_name: str,
    *,
    gateway,
    settings,
    title: str | None = None,
    programme_code: str | None = None,
    language: str | None = None,
    valid_until: date | None = None,
    replaces_id: int | None = None,
    actor=None,
) -> tuple[KbDocument, IndexReport]:
    if len(content) > settings.kb_max_file_mb * 1_000_000:
        raise BadRequestError(f"The file is larger than {settings.kb_max_file_mb} MB.")
    extracted = _read(content, file_name, settings)  # nothing is saved for an unusable file
    digest = checksum(content)
    _duplicate(session, digest)
    old = _replaced(session, replaces_id)
    try:
        clean_title = normalise_title(title) if title else title_from_file(file_name)
        clean_language = normalise_language(language)
    except ValueError as error:
        raise BadRequestError(str(error)) from None
    doc = KbDocument(
        title=clean_title,
        source_type=KbSourceType.FAQ if extension(file_name) in FAQ_TYPES else KbSourceType.UPLOAD,
        file_name=Path(file_name).name[:255],
        programme_code=_check_programme(session, programme_code),
        language=clean_language,
        status=KbStatus.PROCESSING,
        checksum=digest,
        uploaded_by=getattr(actor, "id", None),
        valid_until=valid_until,
    )
    session.add(doc)
    session.flush()
    _store(settings, doc, content)
    report = _index(session, doc, extracted, gateway, settings)
    return doc, _finish(session, doc, old, actor, report, "upload", settings)


def add_manual(
    session: Session,
    text: str,
    *,
    title: str,
    gateway,
    settings,
    programme_code: str | None = None,
    language: str | None = None,
    valid_until: date | None = None,
    replaces_id: int | None = None,
    actor=None,
) -> tuple[KbDocument, IndexReport]:
    """A short fact typed in, e.g. "Admissions for January 2027 close on 15 December"."""
    body = (text or "").strip()
    if not body:
        raise BadRequestError("The text is empty.")
    if len(body) > MAX_MANUAL_CHARS:
        raise BadRequestError(
            f"The text is longer than {MAX_MANUAL_CHARS} characters: upload a file."
        )
    content = body.encode("utf-8")
    try:
        clean_title = normalise_title(title)
        clean_language = normalise_language(language)
    except ValueError as error:
        raise BadRequestError(str(error)) from None
    digest = checksum(content)
    _duplicate(session, digest)
    old = _replaced(session, replaces_id)
    doc = KbDocument(
        title=clean_title,
        source_type=KbSourceType.MANUAL,
        file_name=None,
        programme_code=_check_programme(session, programme_code),
        language=clean_language,
        status=KbStatus.PROCESSING,
        checksum=digest,
        uploaded_by=getattr(actor, "id", None),
        valid_until=valid_until,
    )
    session.add(doc)
    session.flush()
    _store(settings, doc, content)
    extracted = Extracted("text", blocks=[Block(body, None, None)])
    report = _index(session, doc, extracted, gateway, settings)
    return doc, _finish(session, doc, old, actor, report, "create", settings)


def get_document(session: Session, document_id: int) -> KbDocument:
    doc = session.get(KbDocument, document_id)
    if doc is None:
        raise NotFoundError("Document not found.")
    return doc


def reprocess(session: Session, document_id: int, *, gateway, settings, actor=None) -> IndexReport:
    """Extract, cut and embed again from the kept original file."""
    doc = get_document(session, document_id)
    content = read_original(settings, doc)
    if content is None:
        raise ConflictError(
            "The original file is not kept on this server: upload it again (as a replacement)."
        )
    if doc.source_type == KbSourceType.MANUAL:
        extracted = Extracted("text", blocks=[Block(decode(content).strip(), None, None)])
    else:
        extracted = _read(content, doc.file_name or original_name(doc), settings)
    was = doc.status
    doc.status = KbStatus.PROCESSING
    report = _index(session, doc, extracted, gateway, settings)
    if was == KbStatus.ARCHIVED and doc.status == KbStatus.ACTIVE:
        doc.status = KbStatus.ARCHIVED  # re-processing does not bring an archived document back
    audit(
        session,
        ENTITY,
        doc.id,
        "reprocess",
        actor,
        after={
            "pieces": report.pieces,
            "embedding_model": report.embedding_model,
            "status": doc.status,
        },
    )
    session.flush()
    return report


def update_document(session: Session, document_id: int, changes: dict, *, actor=None) -> KbDocument:
    doc = get_document(session, document_id)
    values = {}
    for name, value in changes.items():
        if name not in EDITABLE:
            continue
        try:
            if name == "title":
                value = normalise_title(value)
            elif name == "language":
                value = normalise_language(value)
            elif name == "programme_code":
                value = _check_programme(session, value)
        except ValueError as error:
            raise BadRequestError(str(error)) from None
        values[name] = value
    values = changed_fields(doc, values)
    if values:
        before = apply_changes(doc, values)
        audit(session, ENTITY, doc.id, "update", actor, before=before, after=values)
        session.flush()
    return doc


def set_archived(session: Session, document_id: int, archived: bool, *, actor=None) -> KbDocument:
    doc = get_document(session, document_id)
    if archived:
        if doc.status == KbStatus.ARCHIVED:
            return doc
        before, doc.status = doc.status, KbStatus.ARCHIVED
    else:
        if doc.status != KbStatus.ARCHIVED:
            return doc
        has_pieces = session.scalar(
            select(func.count(KbChunk.id)).where(KbChunk.document_id == doc.id)
        )
        if not has_pieces:
            raise ConflictError("This document has no pieces: re-process it first.")
        before, doc.status = doc.status, KbStatus.ACTIVE
    audit(
        session,
        ENTITY,
        doc.id,
        "archive" if archived else "restore",
        actor,
        before={"status": before},
        after={"status": doc.status},
    )
    session.flush()
    return doc


def delete_document(session: Session, document_id: int, *, actor=None) -> str:
    """Delete the document and its pieces. Returns the kept original's name: remove it with
    remove_original() after the commit (so a failed commit never loses the original)."""
    doc = get_document(session, document_id)
    name = original_name(doc)
    audit(
        session,
        ENTITY,
        doc.id,
        "delete",
        actor,
        before={"title": doc.title, "file_name": doc.file_name, "status": doc.status},
    )
    session.delete(doc)  # its pieces go with it (ON DELETE CASCADE)
    session.flush()
    return name


def piece_counts(session: Session, document_ids) -> dict[int, int]:
    ids = list(document_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(KbChunk.document_id, func.count(KbChunk.id))
        .where(KbChunk.document_id.in_(ids))
        .group_by(KbChunk.document_id)
    )
    return {document_id: count for document_id, count in rows}


def reembed(session: Session, *, gateway, only_stale: bool = True, batch: int = 128) -> dict:
    """Embed existing pieces again (after switching to the real embedding model)."""
    current = model_id(gateway)
    stmt = select(KbChunk).join(KbDocument, KbDocument.id == KbChunk.document_id)
    if only_stale:
        stmt = stmt.where(
            (KbChunk.embedding_model.is_(None)) | (KbChunk.embedding_model != current)
        )
    chunks = list(session.scalars(stmt.order_by(KbChunk.id)))
    done = 0
    for start in range(0, len(chunks), batch):
        part = chunks[start : start + batch]
        result = gateway.embed(
            [embedding_text(c.document, c.section, c.content) for c in part], purpose="kb_index"
        )
        model = f"{result.usage.api}:{result.usage.model}"
        for item, vector in zip(part, result.vectors, strict=True):
            item.embedding, item.embedding_model = vector, model
        done += len(part)
        session.flush()
    if done:
        audit(session, ENTITY, "all", "reembed", None, after={"pieces": done, "model": current})
    return {"pieces": done, "embedding_model": current}
