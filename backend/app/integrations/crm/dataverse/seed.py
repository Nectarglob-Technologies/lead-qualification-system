"""Loads the sample files into the Dataverse sandbox as TEST data, and removes it again.

Safety:
- Runs only when DATAVERSE_TEST_DATA_ALLOWED=true, CRM_PROVIDER=dataverse and APP_ENV is
  not production (ensure_allowed).
- Every row it creates has Test data = Yes and a Seed reference (e.g. sample_leads.csv:2).
- Seeding again skips rows whose seed reference already exists (nothing is doubled), and
  never overwrites a record.
- Cleanup deletes only rows with Test data = Yes AND a seed reference, only in the yp_
  sandbox tables, and only rows it listed first. Records you typed yourself are never touched.
Leads get lead numbers DV-<digits of the sample id> (CRM1001 -> DV-1001), so outcomes can be
compared with the file import while staying apart from CSV ids.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.integrations.crm.dataverse import mapping as Mp
from app.integrations.crm.dataverse import schema as S
from app.integrations.crm.dataverse.client import DataverseClient
from app.integrations.crm.dataverse.metadata import Metadata
from app.integrations.crm.errors import CrmError
from app.integrations.crm.fake import SAMPLE_HISTORY, SAMPLE_LEADS, read_records

_GUID = re.compile(r"\(([0-9a-fA-F-]{36})\)\s*$")
CLEANUP_ORDER = (S.ACTIVITY, S.ENQUIRY, S.COUNSELLOR)  # children first


def ensure_allowed(settings) -> None:
    problems = []
    if settings.crm_provider != "dataverse":
        problems.append("CRM_PROVIDER must be dataverse")
    if not settings.dataverse_test_data_allowed:
        problems.append("DATAVERSE_TEST_DATA_ALLOWED is not true (set it only for a sandbox)")
    if settings.is_production:
        problems.append("APP_ENV is production")
    if problems:
        raise CrmError("unsafe", "Test data refused: " + "; ".join(problems))


def lead_number(crm_id: str | None, line: int) -> str:
    digits = re.sub(r"\D", "", crm_id or "")
    return f"DV-{digits}" if digits else f"DV-L{line:05d}"


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", ".", name.lower()).strip(".") or "counsellor"


@dataclass
class SeedRow:
    table: S.Table
    seed_ref: str
    payload: dict[str, Any]
    links: dict[str, str] = field(default_factory=dict)  # lookup name -> seed ref of target
    choice: tuple[str, str] | None = None  # (column, label) resolved to a number at apply
    label: str = ""


@dataclass
class SeedPlan:
    rows: list[SeedRow] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def count(self, table: S.Table) -> int:
        return sum(row.table is table for row in self.rows)


def _marked(prefix: str, seed_ref: str, payload: dict) -> dict:
    return {
        **payload,
        S.logical(prefix, S.TEST_FLAG): True,
        S.logical(prefix, S.SEED_REF): seed_ref,
    }


def plan_seed(
    prefix: str, lead_file: Path = SAMPLE_LEADS, history_file: Path | None = SAMPLE_HISTORY
) -> SeedPlan:
    """What would be created. Reads the sample files with the import's own reader."""
    plan = SeedPlan()
    leads = read_records(lead_file)
    counsellors: dict[str, str] = {}
    for _, fields in leads:
        name = fields.get("counsellor_name")
        if name and name not in counsellors:
            ref = f"counsellor:{_slug(name)}"
            counsellors[name] = ref
            plan.rows.append(
                SeedRow(
                    S.COUNSELLOR,
                    ref,
                    _marked(
                        prefix,
                        ref,
                        {
                            S.logical(prefix, "name"): name,
                            S.logical(prefix, "email"): f"{_slug(name)}.test@example.com",
                            S.logical(prefix, "active"): True,
                        },
                    ),
                    label=name,
                )
            )

    by_crm_id: dict[str, str] = {}
    for line, fields in leads:
        ref = f"{lead_file.name}:{line}"
        values = dict(fields)
        values["crm_lead_id"] = lead_number(fields.get("crm_lead_id"), line)
        if fields.get("crm_lead_id"):
            by_crm_id[fields["crm_lead_id"]] = ref
        payload, warnings = Mp.to_dataverse(values, prefix, S.ENQUIRY)
        plan.warnings += [f"{ref}: {w}" for w in warnings]
        links = {}
        if fields.get("counsellor_name"):
            links["assignedcounsellor"] = counsellors[fields["counsellor_name"]]
        plan.rows.append(
            SeedRow(
                S.ENQUIRY, ref, _marked(prefix, ref, payload), links, label=values["crm_lead_id"]
            )
        )

    if history_file is not None:
        from app.services.lead_import import HISTORY_FIELDS

        for line, fields in read_records(history_file, set(HISTORY_FIELDS)):
            ref = f"{history_file.name}:{line}"
            payload, warnings = Mp.to_dataverse(fields, prefix, S.ACTIVITY)
            plan.warnings += [f"{ref}: {w}" for w in warnings]
            kind = "Call" if fields.get("last_disposition") else "Note"
            payload[S.logical(prefix, "name")] = (
                f"{fields.get('last_disposition') or 'Note'} "
                f"{fields.get('last_disposition_date', '')}".strip()
            )[:200]
            payload[S.logical(prefix, "createdbyagent")] = False
            target = by_crm_id.get(fields.get("crm_lead_id", ""))
            if fields.get("crm_lead_id") and not target:
                plan.warnings.append(
                    f"{ref}: lead {fields['crm_lead_id']} not in the lead file "
                    "(kept without a lead, like a CRM orphan)"
                )
            plan.rows.append(
                SeedRow(
                    S.ACTIVITY,
                    ref,
                    _marked(prefix, ref, payload),
                    {"enquiry": target} if target else {},
                    ("activitytype", kind),
                    label=ref,
                )
            )
    return plan


def _existing_test_rows(
    client: DataverseClient, meta: Metadata, prefix: str, table: S.Table
) -> dict[str, str]:
    """{seed ref: record id} of the test rows already in a table."""
    entity_set = meta.entity_set(S.logical(prefix, table.name))
    flag, ref = S.logical(prefix, S.TEST_FLAG), S.logical(prefix, S.SEED_REF)
    rows = client.iter_rows(
        entity_set,
        {
            "$select": f"{S.primary_key(prefix, table)},{ref}",
            "$filter": f"{flag} eq true and {ref} ne null",
        },
        formatted=False,
    )
    return {row[ref]: row[S.primary_key(prefix, table)] for row in rows}


def _created_id(response) -> str:
    match = _GUID.search(response.headers.get("odata-entityid", ""))
    if not match:
        raise CrmError("bad_request", "Dataverse did not return the new record id")
    return match.group(1)


@dataclass
class SeedResult:
    created: dict[str, int] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)
    refused: list[str] = field(default_factory=list)


def apply_seed(
    client: DataverseClient, prefix: str, plan: SeedPlan, progress: Callable[[str], None] = print
) -> SeedResult:
    meta = Metadata(client)
    result = SeedResult()
    ids: dict[str, str] = {}
    for table in (S.COUNSELLOR, S.ENQUIRY, S.ACTIVITY):
        logical = S.logical(prefix, table.name)
        existing = _existing_test_rows(client, meta, prefix, table)
        ids.update(existing)
        entity_set = meta.entity_set(logical)
        created = skipped = 0
        for row in (r for r in plan.rows if r.table is table):
            if row.seed_ref in existing:
                skipped += 1
                continue
            body = dict(row.payload)
            for lookup_name, target_ref in row.links.items():
                lookup = next(item for item in table.lookups if item.name == lookup_name)
                target = next(t for t in S.TABLES if t.name == lookup.target)
                if target_ref not in ids:
                    continue
                nav = meta.navigation_property(S.relationship_name(prefix, lookup, table))
                target_set = meta.entity_set(S.logical(prefix, target.name))
                body[f"{nav}@odata.bind"] = f"/{target_set}({ids[target_ref]})"
            if row.choice:
                column, text = row.choice
                values = meta.choice_values(logical, S.logical(prefix, column))
                if text in values:
                    body[S.logical(prefix, column)] = values[text]
            try:
                response = client.request("POST", entity_set, json_body=body, allow_write=True)
            except CrmError as error:
                if error.kind in ("bad_request", "conflict"):  # e.g. lead number already used
                    result.refused.append(f"{row.label}: {error.message}")
                    continue
                raise
            ids[row.seed_ref] = _created_id(response)
            created += 1
        result.created[logical], result.skipped[logical] = created, skipped
        progress(f"  {logical}: {created} created, {skipped} already there")
    return result


def plan_cleanup(client: DataverseClient, prefix: str) -> dict[str, list[tuple[str, str]]]:
    """{table: [(record id, seed ref)]} of test rows that cleanup would delete."""
    meta = Metadata(client)
    found = {}
    for table in CLEANUP_ORDER:
        logical = S.logical(prefix, table.name)
        if not meta.table_exists(logical):
            found[logical] = []
            continue
        rows = _existing_test_rows(client, meta, prefix, table)
        found[logical] = [(record_id, ref) for ref, record_id in sorted(rows.items())]
    return found


def apply_cleanup(
    client: DataverseClient,
    prefix: str,
    listed: dict[str, list[tuple[str, str]]],
    progress: Callable[[str], None] = print,
) -> int:
    """Delete exactly the rows plan_cleanup listed (children first)."""
    meta = Metadata(client)
    deleted = 0
    for table in CLEANUP_ORDER:
        logical = S.logical(prefix, table.name)
        if logical not in listed or not listed[logical]:
            continue
        if not logical.startswith(f"{prefix}_"):  # pragma: no cover - defensive
            raise CrmError("unsafe", f"Refusing to delete from {logical}")
        entity_set = meta.entity_set(logical)
        for record_id, _ in listed[logical]:
            if not re.fullmatch(r"[0-9a-fA-F-]{36}", record_id):
                raise CrmError("unsafe", f"Unexpected record id {record_id!r}")
            try:
                client.request("DELETE", f"{entity_set}({record_id})", allow_write=True)
            except CrmError as error:
                if error.kind != "not_found":  # already gone is fine
                    raise
            deleted += 1
        progress(f"  {logical}: {len(listed[logical])} test rows deleted")
    return deleted
