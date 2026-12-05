"""Knowledge base (Step 15): documents the agent may answer from, and search.

    POST   /api/v1/knowledge/documents               upload (PDF, .docx, .txt/.md, FAQ .csv/.xlsx)
    POST   /api/v1/knowledge/documents/manual        add a short typed fact
    GET    /api/v1/knowledge/documents               list (paged; ?status, ?programme, ?expired, ?q)
    GET    /api/v1/knowledge/documents/{id}          one document with its pieces
    PATCH  /api/v1/knowledge/documents/{id}          title, programme, language, valid until
    POST   /api/v1/knowledge/documents/{id}/reprocess  extract, cut and embed again
    POST   /api/v1/knowledge/documents/{id}/archive  stop using it (kept)
    POST   /api/v1/knowledge/documents/{id}/restore  use it again
    DELETE /api/v1/knowledge/documents/{id}          delete with its pieces (admin)
    POST   /api/v1/knowledge/search                  find the pieces that answer a question
    POST   /api/v1/knowledge/reembed                 embed again with the current model (admin)

Admins and managers manage documents; every logged-in staff member can search.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from sqlalchemy import or_, select

from app.ai.errors import AIError
from app.api.deps import AIGatewayDep, PageDep, SessionDep, get_current_user, require_roles
from app.api.pagination import paginate
from app.api.schemas.common import ErrorResponse, Page
from app.api.schemas.knowledge import (
    KbDocumentDetail,
    KbDocumentOut,
    KbDocumentUpdateIn,
    KbHitOut,
    KbManualIn,
    KbPieceOut,
    KbReembedOut,
    KbSearchIn,
    KbSearchOut,
)
from app.core.errors import BadRequestError
from app.models import KbChunk, KbDocument, StaffUser
from app.models.enums import KbStatus, StaffRole
from app.services import kb_search, kb_service
from app.services.catalogue_service import today_in_india

router = APIRouter(
    prefix="/knowledge",
    tags=["Knowledge base"],
    dependencies=[Depends(get_current_user)],
    responses={
        401: {"model": ErrorResponse, "description": "Not logged in"},
        403: {"model": ErrorResponse, "description": "Not allowed for this role"},
    },
)
Operator = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]
Admin = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN))]
Staff = Annotated[StaffUser, Depends(get_current_user)]


def _settings(request: Request):
    return request.app.state.settings


SettingsDep = Annotated[object, Depends(_settings)]


def _out(doc: KbDocument, pieces: int, schema=KbDocumentOut, **extra):
    today = today_in_india()
    data = KbDocumentOut.model_validate(doc).model_dump()  # the document's own fields only
    data.update(pieces=pieces, expired=bool(doc.valid_until and doc.valid_until < today), **extra)
    return schema(**data)


def _detail(session, doc: KbDocument, warnings=(), embedding_model=None) -> KbDocumentDetail:
    chunks = list(
        session.scalars(
            select(KbChunk).where(KbChunk.document_id == doc.id).order_by(KbChunk.chunk_no)
        )
    )
    return _out(
        doc,
        len(chunks),
        KbDocumentDetail,
        chunks=[KbPieceOut.model_validate(c) for c in chunks],
        warnings=list(warnings),
        embedding_model=embedding_model or (chunks[0].embedding_model if chunks else None),
    )


def _read(file: UploadFile, settings) -> bytes:
    limit = settings.kb_max_file_mb * 1_000_000
    content = file.file.read(limit + 1)
    if len(content) > limit:
        raise BadRequestError(f"The file is larger than {settings.kb_max_file_mb} MB.")
    return content


@router.post(
    "/documents",
    response_model=KbDocumentDetail,
    status_code=201,
    responses={
        400: {"model": ErrorResponse, "description": "File not usable (type, scanned, empty)"},
        409: {"model": ErrorResponse, "description": "The same file is already uploaded"},
    },
    summary="Upload a document (PDF, Word .docx, .txt/.md, FAQ .csv/.xlsx)",
)
def upload(
    session: SessionDep,
    operator: Operator,
    gateway: AIGatewayDep,
    settings: SettingsDep,
    file: Annotated[UploadFile, File(description="PDF, .docx, .txt, .md, or FAQ .csv/.xlsx")],
    title: Annotated[str | None, Form(max_length=300)] = None,
    programme_code: Annotated[str | None, Form(description="empty = general")] = None,
    language: Annotated[str, Form()] = "en",
    valid_until: Annotated[date | None, Form(description="YYYY-MM-DD; not searched after")] = None,
    replaces_id: Annotated[int | None, Form(description="archive this document when done")] = None,
) -> KbDocumentDetail:
    doc, report = kb_service.upload_document(
        session,
        _read(file, settings),
        file.filename or "document.txt",
        gateway=gateway,
        settings=settings,
        title=title,
        programme_code=programme_code,
        language=language,
        valid_until=valid_until,
        replaces_id=replaces_id,
        actor=operator,
    )
    session.commit()
    return _detail(session, doc, report.warnings, report.embedding_model)


@router.post(
    "/documents/manual",
    response_model=KbDocumentDetail,
    status_code=201,
    responses={409: {"model": ErrorResponse, "description": "The same text already exists"}},
    summary="Add a short typed fact",
)
def add_manual(
    body: KbManualIn,
    session: SessionDep,
    operator: Operator,
    gateway: AIGatewayDep,
    settings: SettingsDep,
) -> KbDocumentDetail:
    doc, report = kb_service.add_manual(
        session,
        body.text,
        title=body.title,
        gateway=gateway,
        settings=settings,
        programme_code=body.programme_code,
        language=body.language,
        valid_until=body.valid_until,
        replaces_id=body.replaces_id,
        actor=operator,
    )
    session.commit()
    return _detail(session, doc, report.warnings, report.embedding_model)


@router.get("/documents", response_model=Page[KbDocumentOut], summary="Documents (paged)")
def list_documents(
    session: SessionDep,
    paging: PageDep,
    _: Operator,
    status: KbStatus | None = None,
    programme: Annotated[str | None, Query(description="code, or 'general'")] = None,
    expired: Annotated[bool | None, Query(description="true = only expired, false = not")] = None,
    q: Annotated[
        str | None, Query(min_length=2, max_length=100, description="title or file")
    ] = None,
) -> Page[KbDocumentOut]:
    stmt = select(KbDocument).order_by(KbDocument.id.desc())
    if status:
        stmt = stmt.where(KbDocument.status == str(status))
    if programme:
        stmt = stmt.where(
            KbDocument.programme_code.is_(None)
            if programme.lower() == "general"
            else KbDocument.programme_code == programme.strip().upper()
        )
    today = today_in_india()
    if expired is True:
        stmt = stmt.where(KbDocument.valid_until < today)
    elif expired is False:
        stmt = stmt.where(or_(KbDocument.valid_until.is_(None), KbDocument.valid_until >= today))
    if q:
        pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(
            or_(
                KbDocument.title.ilike(pattern, escape="\\"),
                KbDocument.file_name.ilike(pattern, escape="\\"),
            )
        )
    page = paginate(session, stmt, paging, KbDocumentOut)
    counts = kb_service.piece_counts(session, [item.id for item in page.items])
    page.items = [
        item.model_copy(
            update={
                "pieces": counts.get(item.id, 0),
                "expired": bool(item.valid_until and item.valid_until < today),
            }
        )
        for item in page.items
    ]
    return page


@router.get("/documents/{document_id}", response_model=KbDocumentDetail, summary="One document")
def get_document(document_id: int, session: SessionDep, _: Operator) -> KbDocumentDetail:
    return _detail(session, kb_service.get_document(session, document_id))


@router.patch(
    "/documents/{document_id}",
    response_model=KbDocumentDetail,
    summary="Change title, programme, language or valid-until date",
)
def update_document(
    document_id: int, body: KbDocumentUpdateIn, session: SessionDep, operator: Operator
) -> KbDocumentDetail:
    try:
        changes = body.changes()
    except ValueError as error:
        raise BadRequestError(str(error)) from None
    doc = kb_service.update_document(session, document_id, changes, actor=operator)
    session.commit()
    return _detail(session, doc)


@router.post(
    "/documents/{document_id}/reprocess",
    response_model=KbDocumentDetail,
    summary="Extract, cut and embed again from the kept original",
)
def reprocess(
    document_id: int,
    session: SessionDep,
    operator: Operator,
    gateway: AIGatewayDep,
    settings: SettingsDep,
) -> KbDocumentDetail:
    report = kb_service.reprocess(
        session, document_id, gateway=gateway, settings=settings, actor=operator
    )
    session.commit()
    doc = kb_service.get_document(session, document_id)
    return _detail(session, doc, report.warnings, report.embedding_model)


@router.post(
    "/documents/{document_id}/archive", response_model=KbDocumentDetail, summary="Stop using it"
)
def archive(document_id: int, session: SessionDep, operator: Operator) -> KbDocumentDetail:
    doc = kb_service.set_archived(session, document_id, True, actor=operator)
    session.commit()
    return _detail(session, doc)


@router.post(
    "/documents/{document_id}/restore", response_model=KbDocumentDetail, summary="Use it again"
)
def restore(document_id: int, session: SessionDep, operator: Operator) -> KbDocumentDetail:
    doc = kb_service.set_archived(session, document_id, False, actor=operator)
    session.commit()
    return _detail(session, doc)


@router.delete(
    "/documents/{document_id}", status_code=204, summary="Delete with its pieces (admin)"
)
def delete_document(
    document_id: int, session: SessionDep, admin: Admin, settings: SettingsDep
) -> None:
    path = kb_service.delete_document(session, document_id, settings=settings, actor=admin)
    session.commit()
    kb_service.remove_file(path)


@router.post(
    "/search",
    response_model=KbSearchOut,
    responses={503: {"model": ErrorResponse, "description": "The AI service is not available"}},
    summary="Find the pieces that answer a question",
)
def search(
    body: KbSearchIn, session: SessionDep, _: Staff, gateway: AIGatewayDep, settings: SettingsDep
) -> KbSearchOut:
    programme = body.programme_code.strip().upper() if body.programme_code else None
    try:
        result = kb_search.search(
            session,
            gateway,
            body.query,
            programme_code=programme,
            limit=body.limit or settings.kb_search_results,
        )
    except ValueError as error:
        raise BadRequestError(str(error)) from None
    return KbSearchOut(
        query=result.query,
        words=result.words,
        mode=result.mode,
        embedding_model=result.embedding_model,
        programme_code=result.programme_code,
        warnings=result.warnings,
        results=[KbHitOut(**vars(hit)) for hit in result.hits],
    )


@router.post(
    "/reembed",
    response_model=KbReembedOut,
    summary="Embed pieces again with the current embedding model (admin)",
)
def reembed(
    session: SessionDep,
    _: Admin,
    gateway: AIGatewayDep,
    all_pieces: Annotated[
        bool, Query(description="true = every piece, not only stale ones")
    ] = False,
) -> KbReembedOut:
    try:
        result = kb_service.reembed(session, gateway=gateway, only_stale=not all_pieces)
    except AIError:
        session.rollback()
        raise
    session.commit()
    return KbReembedOut(**result)
