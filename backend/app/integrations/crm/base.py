"""What every CRM connector offers, and the CRM-neutral records it returns.

The core (import, cleaning, priority, qualification) only ever sees these records. Field
names in `fields` are the same names the file import uses (app.services.lead_rules.LEAD_FIELDS
for leads, lead_import.HISTORY_FIELDS for activities), and values are plain text the way they
would appear in an exported CSV, so the Phase 3 row rules read them exactly like a file.
Adding another CRM = one new connector; nothing in the core changes.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.integrations.crm.errors import WriteBackDisabledError


@dataclass(frozen=True)
class CrmLeadRecord:
    """One lead (enquiry) as the CRM holds it."""

    provider: str  # "dataverse", "fake", later "leadsquared" ...
    record_id: str  # the CRM's internal id (Dataverse GUID), used for API calls
    crm_lead_id: str | None  # the lead number people see (e.g. DV-001001)
    fields: dict[str, str]  # our field names -> text, e.g. {"phone": "98201 45678"}
    modified_at: datetime | None = None
    etag: str | None = None  # version, for safe updates later (C3)
    is_test_data: bool = False


@dataclass(frozen=True)
class CrmActivityRecord:
    """One call, note or message about a lead (CRM history)."""

    provider: str
    record_id: str
    crm_lead_id: str | None  # lead number of the lead it belongs to (None = not linked)
    lead_record_id: str | None
    fields: dict[str, str]  # HISTORY_FIELDS names -> text
    modified_at: datetime | None = None
    is_test_data: bool = False


@dataclass(frozen=True)
class CrmUpdate:
    """A change to send to the CRM (used from step C3; refused in C1)."""

    kind: str  # status, scores, note, follow_up, opt_out, assignment, duplicate_mark
    crm_lead_id: str | None
    record_id: str | None
    values: dict[str, Any] = field(default_factory=dict)


@dataclass
class TableStatus:
    name: str  # CRM table name, e.g. yp_enquiry
    label: str  # e.g. "Leads (enquiries)"
    found: bool
    records: int | None = None  # None = could not count
    newest_change: datetime | None = None
    problem: str | None = None


@dataclass
class CheckResult:
    provider: str
    login_ok: bool
    detail: str = ""  # e.g. environment address
    tables: list[TableStatus] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.login_ok and not self.problems and all(t.found for t in self.tables)


class CrmConnector(ABC):
    """Base class of all CRM connectors."""

    name: str = "crm"

    @abstractmethod
    def check(self) -> CheckResult:
        """Log in and look at the tables. Reads only."""

    @abstractmethod
    def fetch_leads(
        self, since: datetime | None = None, limit: int | None = None
    ) -> Iterator[CrmLeadRecord]:
        """Leads changed at or after `since` (all when None), oldest change first."""

    @abstractmethod
    def fetch_activities(
        self, since: datetime | None = None, limit: int | None = None
    ) -> Iterator[CrmActivityRecord]:
        """Calls and notes changed at or after `since`; ones the agent wrote are left out."""

    def push(self, update: CrmUpdate) -> None:
        """Send a change to the CRM. Not available yet: always refused, nothing is sent."""
        raise WriteBackDisabledError()
