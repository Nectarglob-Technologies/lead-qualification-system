"""An in-memory CRM made from the sample files (docs/sample_leads.csv and
docs/sample_crm_history.csv). No network; used by tests and with CRM_PROVIDER=fake.

The files are read with the import's own reader and column matching
(app.services.lead_parsing.read_table / suggest_mapping), so a record here carries exactly
the text the import would read from the same row.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.integrations.crm.base import (
    CheckResult,
    CrmActivityRecord,
    CrmConnector,
    CrmLeadRecord,
    TableStatus,
)
from app.services.lead_parsing import read_table, suggest_mapping

DOCS = Path(__file__).resolve().parents[4] / "docs"
SAMPLE_LEADS = DOCS / "sample_leads.csv"
SAMPLE_HISTORY = DOCS / "sample_crm_history.csv"
BASE_TIME = datetime(2026, 11, 1, tzinfo=UTC)  # record n "changed" at BASE_TIME + n minutes


def read_records(path: Path, allowed_fields: set[str] | None = None) -> list[tuple[int, dict]]:
    """(line, {our field: text}) for every row of a CSV/XLSX file."""
    headers, rows, _ = read_table(path.read_bytes(), path.name, None)
    mapping = suggest_mapping(headers)
    if allowed_fields is not None:
        mapping = {h: (f if f in allowed_fields else None) for h, f in mapping.items()}
    out = []
    for line, row in rows:
        fields = {f: (row.get(h) or "").strip() for h, f in mapping.items() if f}
        out.append((line, {k: v for k, v in fields.items() if v}))
    return out


class FakeConnector(CrmConnector):
    name = "fake"

    def __init__(self, lead_file: Path = SAMPLE_LEADS, history_file: Path | None = SAMPLE_HISTORY):
        self.leads: list[CrmLeadRecord] = []
        for line, fields in read_records(lead_file):
            self.leads.append(
                CrmLeadRecord(
                    provider=self.name,
                    record_id=f"fake-lead-{line}",
                    crm_lead_id=fields.get("crm_lead_id"),
                    fields=fields,
                    modified_at=BASE_TIME + timedelta(minutes=line),
                    etag=f'W/"{line}"',
                    is_test_data=True,
                )
            )
        self.activities: list[CrmActivityRecord] = []
        if history_file is not None:
            from app.services.lead_import import HISTORY_FIELDS

            by_id = {lead.crm_lead_id: lead for lead in self.leads if lead.crm_lead_id}
            for line, fields in read_records(history_file, set(HISTORY_FIELDS)):
                lead = by_id.get(fields.get("crm_lead_id", ""))
                self.activities.append(
                    CrmActivityRecord(
                        provider=self.name,
                        record_id=f"fake-activity-{line}",
                        crm_lead_id=fields.get("crm_lead_id"),
                        lead_record_id=lead.record_id if lead else None,
                        fields=fields,
                        modified_at=BASE_TIME + timedelta(minutes=line),
                        is_test_data=True,
                    )
                )

    def check(self) -> CheckResult:
        return CheckResult(
            provider=self.name,
            login_ok=True,
            detail="in-memory sample CRM (docs/sample_*.csv)",
            tables=[
                TableStatus("leads", "Leads", True, len(self.leads), self._newest(self.leads)),
                TableStatus(
                    "activities",
                    "Activities",
                    True,
                    len(self.activities),
                    self._newest(self.activities),
                ),
            ],
        )

    @staticmethod
    def _newest(items) -> datetime | None:
        return max((i.modified_at for i in items if i.modified_at), default=None)

    @staticmethod
    def _select(items, since, limit):
        chosen = [i for i in items if since is None or (i.modified_at and i.modified_at >= since)]
        chosen.sort(key=lambda i: i.modified_at or BASE_TIME)
        return iter(chosen[:limit] if limit else chosen)

    def fetch_leads(self, since=None, limit=None) -> Iterator[CrmLeadRecord]:
        return self._select(self.leads, since, limit)

    def fetch_activities(self, since=None, limit=None) -> Iterator[CrmActivityRecord]:
        return self._select(self.activities, since, limit)
