"""The Dataverse connector: reads enquiries and activities through the Web API.

Read-only in C1: it has no write code at all, its client refuses any non-GET request, and
push() is refused by the base class. Table and column names come from schema.py with the
publisher prefix from the settings.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from urllib.parse import urlparse

from app.integrations.crm.base import (
    CheckResult,
    CrmActivityRecord,
    CrmConnector,
    CrmLeadRecord,
    TableStatus,
)
from app.integrations.crm.dataverse import mapping as M
from app.integrations.crm.dataverse import schema as S
from app.integrations.crm.dataverse.client import DataverseClient, odata_string
from app.integrations.crm.dataverse.metadata import Metadata
from app.integrations.crm.errors import CrmError

TABLE_LABELS = {
    S.ENQUIRY.name: "Leads",
    S.ACTIVITY.name: "Activities",
    S.COUNSELLOR.name: "Counsellors",
}


def _since_filter(since: datetime | None) -> str | None:
    if since is None:
        return None
    moment = since if since.tzinfo else since.replace(tzinfo=UTC)
    return f"modifiedon ge {moment.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}"


class DataverseConnector(CrmConnector):
    name = "dataverse"

    def __init__(self, client: DataverseClient, *, prefix: str, solution: str = "") -> None:
        self.client = client
        self.prefix = prefix
        self.solution = solution
        self.meta = Metadata(client)

    def _t(self, table: S.Table) -> str:
        return S.logical(self.prefix, table.name)

    # --- check -----------------------------------------------------------------------------
    def check(self) -> CheckResult:
        result = CheckResult(
            provider=self.name, login_ok=False, detail=urlparse(self.client.base_url).netloc
        )
        try:
            who = self.client.get("WhoAmI")
        except CrmError as error:
            result.problems.append(error.message)
            return result
        result.login_ok = True
        result.detail += f" (application user {who.get('UserId', '?')})"
        if self.solution:
            self._check_solution(result)
        for table in (S.ENQUIRY, S.ACTIVITY, S.COUNSELLOR):
            result.tables.append(self._table_status(table))
        return result

    def _check_solution(self, result: CheckResult) -> None:
        try:
            data = self.client.get(
                "solutions",
                {
                    "$select": "uniquename,friendlyname",
                    "$filter": f"uniquename eq {odata_string(self.solution)}",
                    "$expand": "publisherid($select=customizationprefix)",
                },
            )
        except CrmError as error:
            if error.kind == "permission":  # the restricted role cannot read solutions: fine
                result.warnings.append("Solution not checked (the security role cannot read it)")
                return
            raise
        rows = (data or {}).get("value", [])
        if not rows:
            result.warnings.append(f"Solution {self.solution} not found")
            return
        prefix = ((rows[0].get("publisherid") or {}).get("customizationprefix") or "").lower()
        if prefix and prefix != self.prefix:
            result.problems.append(
                f"Solution {self.solution} uses prefix '{prefix}' but DATAVERSE_PREFIX is "
                f"'{self.prefix}'"
            )

    def _table_status(self, table: S.Table) -> TableStatus:
        logical = self._t(table)
        status = TableStatus(logical, TABLE_LABELS[table.name], found=False)
        try:
            entity_set = self.meta.entity_set(logical)
        except CrmError as error:
            status.problem = error.message
            return status
        status.found = True
        try:
            first = self.client.get(
                entity_set,
                {
                    "$select": "modifiedon",
                    "$orderby": "modifiedon desc",
                    "$top": "1",
                    "$count": "true",
                },
            )
            status.records = (first or {}).get("@odata.count")
            rows = (first or {}).get("value", [])
            status.newest_change = M.parse_timestamp(rows[0].get("modifiedon")) if rows else None
        except CrmError as error:
            status.problem = error.message
        return status

    # --- reads -----------------------------------------------------------------------------
    def fetch_leads(self, since=None, limit=None) -> Iterator[CrmLeadRecord]:
        table = S.ENQUIRY
        params = {
            "$select": ",".join(M.select_columns(self.prefix, table)),
            "$orderby": f"modifiedon asc,{S.primary_key(self.prefix, table)} asc",
        }
        if since_filter := _since_filter(since):
            params["$filter"] = since_filter
        entity_set = self.meta.entity_set(self._t(table))
        for row in self.client.iter_rows(entity_set, params, limit=limit):
            fields = M.row_fields(row, self.prefix, table)
            yield CrmLeadRecord(
                provider=self.name,
                record_id=str(row.get(S.primary_key(self.prefix, table))),
                crm_lead_id=fields.get("crm_lead_id"),
                fields=fields,
                modified_at=M.parse_timestamp(row.get("modifiedon")),
                etag=row.get("@odata.etag"),
                is_test_data=M.is_test(row, self.prefix),
            )

    def fetch_activities(self, since=None, limit=None) -> Iterator[CrmActivityRecord]:
        table = S.ACTIVITY
        lookup = table.lookups[0]
        navigation = self.meta.navigation_property(S.relationship_name(self.prefix, lookup, table))
        lead_cols = [S.primary_key(self.prefix, S.ENQUIRY)] + [
            S.logical(self.prefix, name) for name in ("leadnumber", "mobile", "email")
        ]
        agent_flag = S.logical(self.prefix, "createdbyagent")
        filters = [f"({agent_flag} eq false or {agent_flag} eq null)"]  # never our own notes
        if since_filter := _since_filter(since):
            filters.append(since_filter)
        params = {
            "$select": ",".join(M.select_columns(self.prefix, table)),
            "$expand": f"{navigation}($select={','.join(lead_cols)})",
            "$filter": " and ".join(filters),
            "$orderby": f"modifiedon asc,{S.primary_key(self.prefix, table)} asc",
        }
        entity_set = self.meta.entity_set(self._t(table))
        for row in self.client.iter_rows(entity_set, params, limit=limit):
            fields = M.row_fields(row, self.prefix, table)
            lead = row.get(navigation) or {}
            for ours, theirs in (
                ("crm_lead_id", "leadnumber"),
                ("phone", "mobile"),
                ("email", "email"),
            ):
                value = lead.get(S.logical(self.prefix, theirs))
                if value:
                    fields[ours] = str(value)
            yield CrmActivityRecord(
                provider=self.name,
                record_id=str(row.get(S.primary_key(self.prefix, table))),
                crm_lead_id=fields.get("crm_lead_id"),
                lead_record_id=lead.get(S.primary_key(self.prefix, S.ENQUIRY)),
                fields=fields,
                modified_at=M.parse_timestamp(row.get("modifiedon")),
                is_test_data=M.is_test(row, self.prefix),
            )
