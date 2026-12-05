"""Lead and CRM-history imports (Steps 11 and 13).

    GET  /api/v1/imports/fields         the lead fields a column can be mapped to
    POST /api/v1/imports/leads          upload CSV / Excel (dry run unless dry_run=false)
    POST /api/v1/imports/crm-history    past dispositions and notes, several rows per lead
    GET  /api/v1/imports                batches (paged, ?kind)
    GET  /api/v1/imports/{id}           one batch with its stored report

Admins and managers. A dry run returns the suggested mapping, a preview of the first rows and
the row checks; send the mapping back (as JSON in the 'mapping' form field) to import.
"""

from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy import select

from app.api.deps import AIGatewayDep, PageDep, SessionDep, get_current_user, require_roles
from app.api.pagination import paginate
from app.api.schemas.common import ErrorResponse, Page
from app.api.schemas.leads import ImportBatchOut, ImportBatchSummary, ImportReportOut
from app.core.errors import BadRequestError, NotFoundError
from app.models import ImportBatch, StaffUser
from app.models.enums import ImportKind, StaffRole
from app.services import lead_import
from app.services import lead_rules as R
from app.services.catalogue_service import today_in_india

router = APIRouter(
    prefix="/imports",
    tags=["Imports"],
    dependencies=[Depends(get_current_user)],
    responses={
        401: {"model": ErrorResponse, "description": "Not logged in"},
        403: {"model": ErrorResponse, "description": "Admins and managers only"},
    },
)
Operator = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]
FileIn = Annotated[UploadFile, File(description="CSV (UTF-8 or Excel CSV) or .xlsx")]
MappingIn = Annotated[
    str | None,
    Form(description='Optional JSON: {"Mobile No": "phone", "Remarks": "notes", "Colour": null}'),
]
DryRun = Annotated[bool, Query(description="true = check only (default); false = import")]
Process = Annotated[bool, Query(description="Run cleaning, matching and priority after import")]
Sheet = Annotated[str | None, Query(max_length=100, description="Excel sheet (default: first)")]


def _mapping(raw: str | None) -> dict[str, str | None] | None:
    if raw is None or not raw.strip():
        return None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as error:
        raise BadRequestError('mapping must be JSON, e.g. {"Mobile": "phone"}.') from error
    if not isinstance(value, dict) or not all(
        isinstance(k, str) and (v is None or isinstance(v, str)) for k, v in value.items()
    ):
        raise BadRequestError("mapping must be an object of column name -> field name (or null).")
    return value


def _read(file: UploadFile) -> bytes:
    content = file.file.read(R.MAX_FILE_BYTES + 1)
    if len(content) > R.MAX_FILE_BYTES:
        raise BadRequestError(f"The file is larger than {R.MAX_FILE_BYTES // 1_000_000} MB.")
    return content


@router.get("/fields", summary="Lead fields a column can be mapped to")
def lead_fields(_: Operator) -> dict[str, str]:
    return R.LEAD_FIELDS


@router.post("/leads", response_model=ImportReportOut, summary="Import leads (CSV / Excel)")
def import_leads(
    session: SessionDep,
    operator: Operator,
    gateway: AIGatewayDep,
    file: FileIn,
    mapping: MappingIn = None,
    dry_run: DryRun = True,
    process: Process = True,
    sheet: Sheet = None,
) -> ImportReportOut:
    report = lead_import.import_leads(
        session,
        _read(file),
        file.filename or "upload.csv",
        mapping=_mapping(mapping),
        sheet=sheet,
        dry_run=dry_run,
        process=process,
        actor=operator,
        gateway=gateway,
        today=today_in_india(),
    )
    session.commit()
    return ImportReportOut.model_validate(report.as_dict())


@router.post(
    "/crm-history",
    response_model=ImportReportOut,
    summary="Import past dispositions and notes (matched by CRM id, phone or email)",
)
def import_crm_history(
    session: SessionDep,
    operator: Operator,
    gateway: AIGatewayDep,
    file: FileIn,
    mapping: MappingIn = None,
    dry_run: DryRun = True,
    process: Process = True,
    sheet: Sheet = None,
) -> ImportReportOut:
    report = lead_import.import_crm_history(
        session,
        _read(file),
        file.filename or "history.csv",
        mapping=_mapping(mapping),
        sheet=sheet,
        dry_run=dry_run,
        process=process,
        actor=operator,
        gateway=gateway,
        today=today_in_india(),
    )
    session.commit()
    return ImportReportOut.model_validate(report.as_dict())


@router.get("", response_model=Page[ImportBatchSummary], summary="Import batches (paged)")
def list_batches(
    session: SessionDep, paging: PageDep, _: Operator, kind: ImportKind | None = None
) -> Page[ImportBatchSummary]:
    stmt = select(ImportBatch).order_by(ImportBatch.id.desc())
    if kind:
        stmt = stmt.where(ImportBatch.kind == str(kind))
    return paginate(session, stmt, paging, ImportBatchSummary)


@router.get("/{batch_id}", response_model=ImportBatchOut, summary="One batch and its report")
def get_batch(batch_id: int, session: SessionDep, _: Operator) -> ImportBatchOut:
    batch = session.get(ImportBatch, batch_id)
    if batch is None:
        raise NotFoundError("Import batch not found.")
    return ImportBatchOut.model_validate(batch)
