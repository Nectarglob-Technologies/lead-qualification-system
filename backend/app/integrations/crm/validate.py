"""How the Phase 3 import rules would treat CRM records, without saving anything.

Uses the import's own row rules (app.services.lead_parsing.map_row: +91 phones, email typos,
Indian dates, yes/no, "no phone and no email"), so the result matches the import wizard's
check of the same data exported as a file. Nothing is written to any database.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.integrations.crm.base import CrmActivityRecord, CrmLeadRecord
from app.services.lead_parsing import map_row
from app.services.lead_rules import LEAD_FIELDS

MAX_EXAMPLES = 10


def _identity(fields: Iterable[str]) -> dict[str, str | None]:
    """Records already use our field names: each field maps to itself."""
    return {name: name for name in fields}


def _warning_kind(warning: str) -> str:
    return warning.split(":", 1)[0].strip()  # "email: possible typo" -> "email"


@dataclass
class LeadValidation:
    total: int = 0
    would_import: int = 0
    rejected: int = 0
    with_warnings: int = 0
    test_records: int = 0
    rejected_examples: list[tuple[str, str]] = field(default_factory=list)  # (lead id, reason)
    warning_counts: Counter = field(default_factory=Counter)  # field -> rows with a warning
    warning_examples: list[tuple[str, str]] = field(default_factory=list)
    duplicate_ids: list[str] = field(default_factory=list)  # lead numbers seen twice
    unknown_fields: list[str] = field(default_factory=list)  # connector bug guard


@dataclass
class ActivityValidation:
    total: int = 0
    linked: int = 0  # belongs to a lead that was read
    not_linked: int = 0
    with_warnings: int = 0
    not_linked_examples: list[str] = field(default_factory=list)


def validate_leads(records: Iterable[CrmLeadRecord]) -> LeadValidation:
    report = LeadValidation()
    seen: Counter = Counter()
    unknown: set[str] = set()
    for record in records:
        report.total += 1
        report.test_records += record.is_test_data
        unknown.update(name for name in record.fields if name not in LEAD_FIELDS)
        known = {k: v for k, v in record.fields.items() if k in LEAD_FIELDS}
        item = map_row(known, _identity(known))
        label = record.crm_lead_id or record.record_id
        if record.crm_lead_id:
            seen[record.crm_lead_id] += 1
        if item.reject:
            report.rejected += 1
            if len(report.rejected_examples) < MAX_EXAMPLES:
                report.rejected_examples.append((label, item.reject))
        else:
            report.would_import += 1
        if item.warnings:
            report.with_warnings += 1
            for warning in item.warnings:
                report.warning_counts[_warning_kind(warning)] += 1
                if len(report.warning_examples) < MAX_EXAMPLES:
                    report.warning_examples.append((label, warning))
    report.duplicate_ids = sorted(lead_id for lead_id, count in seen.items() if count > 1)
    report.unknown_fields = sorted(unknown)
    return report


def validate_activities(
    activities: Iterable[CrmActivityRecord], lead_ids: set[str]
) -> ActivityValidation:
    report = ActivityValidation()
    for activity in activities:
        report.total += 1
        known = {k: v for k, v in activity.fields.items() if k in LEAD_FIELDS}
        item = map_row(known, _identity(known))
        if item.warnings:
            report.with_warnings += 1
        if activity.crm_lead_id and activity.crm_lead_id in lead_ids:
            report.linked += 1
        else:
            report.not_linked += 1
            if len(report.not_linked_examples) < MAX_EXAMPLES:
                report.not_linked_examples.append(activity.crm_lead_id or activity.record_id)
    return report
