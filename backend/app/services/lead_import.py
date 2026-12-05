"""Lead import (Step 11) and CRM history import (Step 13).

    report = import_leads(session, content, "export.xlsx", dry_run=True)   # preview + mapping
    report = import_leads(session, content, "export.xlsx", mapping=..., dry_run=False)

A dry run reads the file, suggests the column mapping and checks every row; nothing is saved
except the batch record (status 'previewed'). A real run saves the leads, keeps every original
row untouched (lead.raw_import, lead_source_record.raw), records consent and opt-outs, stores
past dispositions and notes as CRM history, and then runs the cleaning and priority pipeline.
Each upload is an lq.import_batch with the per-row report.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError
from app.models import ConsentRecord, CrmHistory, ImportBatch, Lead, LeadSourceRecord, StaffUser
from app.models.enums import ImportKind, ImportStatus, LeadStatus, ScoreTrigger
from app.services import lead_cleaning, lead_pipeline, scoring_service
from app.services.changes import audit
from app.services.lead_parsing import (
    ImportFileError,
    MappedRow,
    map_row,
    mapping_problems,
    read_table,
    suggest_mapping,
)

HISTORY_FIELDS = {
    "crm_lead_id",
    "phone",
    "email",
    "last_disposition",
    "last_disposition_date",
    "counsellor_name",
    "notes",
    "crm_status",
    "next_callback",
}
PREVIEW_ROWS = 5
STORED_ROWS = 5000


@dataclass
class RowOutcome:
    line: int
    outcome: str  # created | updated | unchanged | rejected | (preview) ok
    crm_lead_id: str | None = None
    lead_id: str | None = None
    warnings: list[str] = field(default_factory=list)
    reason: str | None = None


@dataclass
class ImportReport:
    batch_id: int | None
    kind: str
    dry_run: bool
    file_name: str
    total_rows: int = 0
    imported: int = 0
    created: int = 0
    updated: int = 0
    rejected: int = 0
    with_warnings: int = 0
    mapping: dict[str, str | None] = field(default_factory=dict)
    mapping_problems: list[str] = field(default_factory=list)
    unmapped_columns: list[str] = field(default_factory=list)
    file_warnings: list[str] = field(default_factory=list)
    already_imported_batch: int | None = None
    rows: list[RowOutcome] = field(default_factory=list)
    preview: list[dict[str, Any]] = field(default_factory=list)
    processing: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def stored(self) -> dict[str, Any]:
        """What is kept in lq.import_batch.report: counts, and only the rows and leads that need
        attention (rejected / warnings / merged / excluded), at most STORED_ROWS of each."""
        data = self.as_dict()
        data.pop("preview")
        data["rows"] = [r for r in data["rows"] if r["outcome"] == "rejected" or r["warnings"]][
            :STORED_ROWS
        ]
        if data["processing"].get("leads"):
            data["processing"] = {
                **data["processing"],
                "leads": dict(
                    list(
                        (k, v)
                        for k, v in data["processing"]["leads"].items()
                        if v["outcome"] != "kept"
                    )[:STORED_ROWS]
                ),
            }
        return data


def _checksum(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _at_midnight(day: date | None) -> datetime | None:
    return datetime.combine(day, time(0, 0), tzinfo=UTC) if day else None


def _start(session, content, file_name, kind, mapping, sheet, allowed_fields):
    try:
        headers, rows, file_warnings = read_table(content, file_name, sheet)
    except ImportFileError as error:
        raise BadRequestError(str(error)) from error
    suggested = suggest_mapping(headers)
    if allowed_fields is not None:
        suggested = {h: (f if f in allowed_fields else None) for h, f in suggested.items()}
    used = dict(mapping) if mapping is not None else suggested
    for header in headers:
        used.setdefault(header, None)
    problems = mapping_problems({h: f for h, f in used.items() if f}, headers)
    if allowed_fields is not None:
        extra = sorted({f for f in used.values() if f and f not in allowed_fields})
        if extra:
            problems.append(f"not used in a {kind} file: {', '.join(extra)}")
    checksum = _checksum(content)
    earlier = session.scalar(
        select(ImportBatch.id)
        .where(
            ImportBatch.checksum == checksum,
            ImportBatch.status == ImportStatus.IMPORTED,
            ImportBatch.kind == kind,
        )
        .order_by(ImportBatch.id.desc())
        .limit(1)
    )
    report = ImportReport(
        batch_id=None,
        kind=kind,
        dry_run=True,
        file_name=file_name,
        total_rows=len(rows),
        mapping=used,
        mapping_problems=problems,
        file_warnings=file_warnings,
        unmapped_columns=[h for h, f in used.items() if not f],
        already_imported_batch=earlier,
    )
    if earlier:
        report.file_warnings.append(f"This exact file was already imported (batch {earlier}).")
    return rows, report, checksum


def _save_batch(session, report: ImportReport, checksum: str, status: str, actor) -> ImportBatch:
    batch = ImportBatch(
        kind=report.kind,
        file_name=report.file_name[:255],
        checksum=checksum,
        column_map=report.mapping,
        status=status,
        total_rows=report.total_rows,
        imported_rows=report.imported,
        rejected_rows=report.rejected,
        report=report.stored(),
        uploaded_by=actor.id if actor else None,
    )
    session.add(batch)
    session.flush()
    report.batch_id = batch.id
    batch.report = report.stored()
    return batch


def _preview_value(value: Any) -> Any:
    if hasattr(value, "e164"):
        return value.e164 or f"(invalid) {value.issue}"
    if hasattr(value, "valid") and hasattr(value, "email"):
        return value.email if value.valid else f"(check) {value.email}: {value.issue}"
    if isinstance(value, date):
        return value.isoformat()
    return value


# ---------------------------------------------------------------------------
# Leads
# ---------------------------------------------------------------------------
def import_leads(
    session: Session,
    content: bytes,
    file_name: str,
    *,
    mapping: dict[str, str | None] | None = None,
    sheet: str | None = None,
    dry_run: bool = True,
    process: bool = True,
    actor: StaffUser | None = None,
    gateway=None,
    today: date,
) -> ImportReport:
    rows, report, checksum = _start(
        session, content, file_name, ImportKind.LEADS, mapping, sheet, None
    )
    report.dry_run = dry_run
    active = {h: f for h, f in report.mapping.items() if f}
    mapped: list[tuple[int, MappedRow]] = [(line, map_row(row, active)) for line, row in rows]
    for line, item in mapped:
        outcome = RowOutcome(
            line=line,
            outcome="rejected" if item.reject else "ok",
            crm_lead_id=item.values.get("crm_lead_id"),
            warnings=item.warnings,
            reason=item.reject,
        )
        report.rows.append(outcome)
    report.rejected = sum(r.outcome == "rejected" for r in report.rows)
    report.with_warnings = sum(bool(r.warnings) for r in report.rows)

    if dry_run or report.mapping_problems:
        report.preview = [
            {k: _preview_value(v) for k, v in item.values.items() if v not in (None, "")}
            for _, item in mapped[:PREVIEW_ROWS]
        ]
        if not dry_run:
            raise BadRequestError(
                "The column mapping has problems: " + "; ".join(report.mapping_problems) + ".",
                details=report.mapping_problems,
            )
        _save_batch(session, report, checksum, ImportStatus.PREVIEWED, actor)
        return report

    batch = _save_batch(session, report, checksum, ImportStatus.IMPORTED, actor)
    rows_by_line = dict(rows)
    lead_ids = []
    for outcome, (line, item) in zip(report.rows, mapped, strict=True):
        if item.reject:
            continue
        lead, created = _save_lead(session, batch, line, rows_by_line[line], item, actor)
        outcome.outcome = "created" if created else "updated"
        outcome.lead_id = str(lead.id)
        lead_ids.append(lead.id)
    report.created = sum(r.outcome == "created" for r in report.rows)
    report.updated = sum(r.outcome == "updated" for r in report.rows)
    report.imported = report.created + report.updated
    session.flush()
    if process and lead_ids:
        result = lead_pipeline.process_leads(
            session, list(dict.fromkeys(lead_ids)), today=today, gateway=gateway, actor=actor
        )
        score_ids = [
            UUID(lead_id)
            for lead_id, outcome in result.outcomes.items()
            if outcome.get("outcome") == "kept"
        ]
        scoring: dict[str, Any] = {
            "attempted": len(score_ids),
            "scored": 0,
            "no_version": 0,
            "failed": 0,
            "tiers": {},
        }
        for lead_id in score_ids:
            outcome = scoring_service.score_quietly(
                session, lead_id, trigger=ScoreTrigger.IMPORT, actor=actor
            )
            if outcome.get("error"):
                scoring["failed"] += 1
            elif outcome.get("version") is None:
                scoring["no_version"] += 1
            else:
                scoring["scored"] += 1
                tier = outcome.get("tier")
                scoring["tiers"][tier] = scoring["tiers"].get(tier, 0) + 1
        # Newly scored Hot leads should reach All Leads with their counsellor immediately;
        # don't make an import depend on the next minute's background routing tick.
        from app.core.config import get_settings
        from app.services import routing_service

        routing = routing_service.route_leads(session, score_ids, settings=get_settings())
        report.processing = {
            "counts": result.counts(),
            "ai_notes_read": result.ai_notes_read,
            "ai_errors": result.ai_errors,
            "leads": result.outcomes,
            "scoring": scoring,
            "routing": routing.as_dict(),
        }
    batch.imported_rows, batch.rejected_rows = report.imported, report.rejected
    batch.report = report.stored()
    session.flush()
    audit(
        session,
        "import_batch",
        batch.id,
        "import",
        actor,
        after={
            "file": file_name,
            "created": report.created,
            "updated": report.updated,
            "rejected": report.rejected,
        },
    )
    return report


ENQUIRY_FIELDS = ("lead_source", "source_campaign", "enquiry_date", "course_enquired")


def _has_source_record(lead: Lead, crm_id: str | None, values: dict[str, Any]) -> bool:
    """The same enquiry is kept once, however often the file is imported."""
    return any(
        r.crm_lead_id == crm_id
        and r.lead_source == values.get("lead_source")
        and r.enquiry_date == values.get("enquiry_date")
        and r.course_enquired == values.get("course_enquired")
        for r in lead.source_records
    )


def _save_lead(session, batch, line, raw_row, item: MappedRow, actor) -> tuple[Lead, bool]:
    values = item.values
    phone, email = values["phone"], values["email"]
    crm_id = values.get("crm_lead_id")
    lead = session.scalar(select(Lead).where(Lead.crm_lead_id == crm_id)) if crm_id else None
    created = lead is None
    if created:
        lead = Lead(crm_lead_id=crm_id, status=LeadStatus.NEW, raw_import=raw_row)
        session.add(lead)
    # a CRM id that was merged into another lead: the new rows belong to the kept lead,
    # the merged record itself is left as it is
    target = lead if created else lead_cleaning.primary_of(session, lead)
    if created or (target is lead and lead.status in lead_cleaning.PROCESSABLE):
        fields = {
            "full_name": values.get("full_name"),
            "first_name": values.get("first_name"),
            "phone_e164": phone.e164 if phone.valid else None,
            "alt_phone_e164": values.get("alt_phone_e164"),
            "email": email.email,
            "city": values.get("city"),
            "state": values.get("state"),
            "preferred_language": values.get("preferred_language"),
            "lead_source": values.get("lead_source"),
            "source_campaign": values.get("source_campaign"),
            "enquiry_date": values.get("enquiry_date"),
            "course_enquired": values.get("course_enquired"),
        }
        new_date, old_date = values.get("enquiry_date"), lead.enquiry_date
        if not created and old_date and (new_date is None or new_date < old_date):
            # an older enquiry (e.g. the same file again after a merge) never replaces
            # the most recent one, which decides recency, source and course
            for key in ENQUIRY_FIELDS:
                fields.pop(key)
        for key, value in fields.items():
            if value is not None and (created or value != getattr(lead, key)):
                setattr(lead, key, value)
    session.flush()
    if not _has_source_record(target, crm_id, values):
        target.source_records.append(
            LeadSourceRecord(
                crm_lead_id=crm_id,
                lead_source=values.get("lead_source"),
                source_campaign=values.get("source_campaign"),
                enquiry_date=values.get("enquiry_date"),
                course_enquired=values.get("course_enquired"),
                raw={"line": line, **raw_row},
                import_batch_id=batch.id,
            )
        )
    if any(
        values.get(f)
        for f in ("crm_status", "last_disposition", "notes", "next_callback", "counsellor_name")
    ):
        _add_history(target, batch, line, values)
    evidence = {"import_batch": batch.id, "line": line}
    if values.get("consent") is not None:
        target.consents.append(
            ConsentRecord(
                channel="all",
                status="granted" if values["consent"] else "withdrawn",
                source="enquiry_form",
                evidence=evidence,
            )
        )
    if values.get("whatsapp_optin") is not None:
        target.consents.append(
            ConsentRecord(
                channel="whatsapp",
                status="granted" if values["whatsapp_optin"] else "withdrawn",
                source="whatsapp_optin",
                evidence=evidence,
            )
        )
    if values.get("opt_out"):
        target.do_not_contact = True
        lead_cleaning.add_suppression(
            session,
            phone=phone.e164 if phone.valid else None,
            email=email.email if email.valid else None,
            reason="opted_out",
            actor=actor,
        )
    return target, created


def _add_history(lead: Lead, batch, line: int, values: dict[str, Any]) -> bool:
    """Add one history entry; the same entry imported again is skipped (an unanswered call
    must not count twice). Returns True when it was added."""
    next_callback = values.get("next_callback")
    occurred_at = _at_midnight(values.get("last_disposition_date"))
    crm_status = values.get("crm_status")
    for entry in lead.crm_history:
        if (
            entry.occurred_at == occurred_at
            and entry.disposition == values.get("last_disposition")
            and entry.notes == values.get("notes")
            and (entry.raw or {}).get("crm_status") == crm_status
        ):
            return False
    lead.crm_history.append(
        CrmHistory(
            occurred_at=_at_midnight(values.get("last_disposition_date")),
            disposition=values.get("last_disposition"),
            counsellor_name=values.get("counsellor_name"),
            notes=values.get("notes"),
            raw={
                "line": line,
                "crm_status": values.get("crm_status"),
                "next_callback": next_callback.isoformat() if next_callback else None,
            },
            import_batch_id=batch.id,
        )
    )
    return True


# ---------------------------------------------------------------------------
# CRM history file (several rows per lead)
# ---------------------------------------------------------------------------
def _find_lead(session: Session, values: dict[str, Any]) -> Lead | None:
    crm_id = values.get("crm_lead_id")
    if crm_id:
        lead = session.scalar(select(Lead).where(Lead.crm_lead_id == crm_id))
        if lead is not None:
            return lead_cleaning.primary_of(session, lead)
    phone = values["phone"]
    conditions = []
    if phone.valid:
        conditions.append(Lead.phone_e164 == phone.e164)
    if values["email"].valid:
        conditions.append(func.lower(Lead.email) == values["email"].email)
    for condition in conditions:
        lead = session.scalar(
            select(Lead).where(condition, Lead.merged_into_lead_id.is_(None)).limit(1)
        )
        if lead is not None:
            return lead
    return None


def import_crm_history(
    session: Session,
    content: bytes,
    file_name: str,
    *,
    mapping: dict[str, str | None] | None = None,
    sheet: str | None = None,
    dry_run: bool = True,
    process: bool = True,
    actor: StaffUser | None = None,
    gateway=None,
    today: date,
) -> ImportReport:
    rows, report, checksum = _start(
        session, content, file_name, ImportKind.CRM_HISTORY, mapping, sheet, HISTORY_FIELDS
    )
    report.dry_run = dry_run
    if not any(f in ("crm_lead_id", "phone", "email") for f in report.mapping.values()):
        report.mapping_problems.append("map a crm_lead_id, phone or email column to find the lead")
    report.mapping_problems = [p for p in report.mapping_problems if "phone or an email" not in p]
    active = {h: f for h, f in report.mapping.items() if f}
    mapped = [(line, map_row(row, active)) for line, row in rows]
    matches = []
    for line, item in mapped:
        lead = _find_lead(session, item.values)
        has_content = any(
            item.values.get(f) for f in ("last_disposition", "notes", "crm_status", "next_callback")
        )
        reason = None if lead else "no matching lead (crm_lead_id, phone or email)"
        if lead and not has_content:
            reason = "no disposition, note or status in this row"
        report.rows.append(
            RowOutcome(
                line=line,
                outcome="rejected" if reason else "ok",
                crm_lead_id=item.values.get("crm_lead_id"),
                lead_id=str(lead.id) if lead else None,
                warnings=item.warnings,
                reason=reason,
            )
        )
        matches.append((line, item, lead if not reason else None))
    report.rejected = sum(r.outcome == "rejected" for r in report.rows)
    report.with_warnings = sum(bool(r.warnings) for r in report.rows)
    if dry_run or report.mapping_problems:
        report.preview = [
            {k: _preview_value(v) for k, v in item.values.items() if v not in (None, "")}
            for _, item, _ in matches[:PREVIEW_ROWS]
        ]
        if not dry_run:
            raise BadRequestError(
                "The column mapping has problems: " + "; ".join(report.mapping_problems) + ".",
                details=report.mapping_problems,
            )
        _save_batch(session, report, checksum, ImportStatus.PREVIEWED, actor)
        return report

    batch = _save_batch(session, report, checksum, ImportStatus.IMPORTED, actor)
    lead_ids = []
    for outcome, (line, item, lead) in zip(report.rows, matches, strict=True):
        if lead is None:
            continue
        lead = lead_cleaning.primary_of(session, lead)
        added = _add_history(lead, batch, line, item.values)
        outcome.outcome = "created" if added else "unchanged"
        outcome.lead_id = str(lead.id)
        lead_ids.append(lead.id)
    report.created = sum(r.outcome == "created" for r in report.rows)
    report.imported = len(lead_ids)
    session.flush()
    if process and lead_ids:
        result = lead_pipeline.process_leads(
            session, list(dict.fromkeys(lead_ids)), today=today, gateway=gateway, actor=actor
        )
        score_ids = [
            UUID(lead_id)
            for lead_id, outcome in result.outcomes.items()
            if outcome.get("outcome") == "kept"
        ]
        scoring: dict[str, Any] = {
            "attempted": len(score_ids),
            "scored": 0,
            "no_version": 0,
            "failed": 0,
            "tiers": {},
        }
        for lead_id in score_ids:
            outcome = scoring_service.score_quietly(
                session, lead_id, trigger=ScoreTrigger.IMPORT, actor=actor
            )
            if outcome.get("error"):
                scoring["failed"] += 1
            elif outcome.get("version") is None:
                scoring["no_version"] += 1
            else:
                scoring["scored"] += 1
                tier = outcome.get("tier")
                scoring["tiers"][tier] = scoring["tiers"].get(tier, 0) + 1
        from app.core.config import get_settings
        from app.services import routing_service

        routing = routing_service.route_leads(session, score_ids, settings=get_settings())
        report.processing = {
            "counts": result.counts(),
            "ai_notes_read": result.ai_notes_read,
            "ai_errors": result.ai_errors,
            "leads": result.outcomes,
            "scoring": scoring,
            "routing": routing.as_dict(),
        }
    batch.imported_rows, batch.rejected_rows = report.imported, report.rejected
    batch.report = report.stored()
    session.flush()
    audit(
        session,
        "import_batch",
        batch.id,
        "import",
        actor,
        after={"file": file_name, "history_rows": report.imported, "rejected": report.rejected},
    )
    return report
