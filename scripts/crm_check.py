"""Check the CRM connector with the settings in .env. Reads only; writes nothing anywhere.

Run with:  scripts\\crm_check.ps1                 login, solution, tables, record counts
           scripts\\crm_check.ps1 --validate      also read every lead and activity and show
                                                 how the import rules would treat them
           scripts\\crm_check.ps1 --validate --since 2026-11-20   only records changed since
           scripts\\crm_check.ps1 --validate --limit 100           only the first 100

Exit code 0 = everything works, 1 = a problem (see the [FAIL] lines).
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def line(ok: bool | None, label: str, detail: str = "") -> str:
    tag = "[ OK ]" if ok else ("[WARN]" if ok is None else "[FAIL]")
    return f"{tag} {label:<20} {detail}".rstrip()


def parse_since(text: str | None) -> datetime | None:
    if not text:
        return None
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def print_validation(leads_report, activities_report) -> None:
    r = leads_report
    print("-" * 60)
    print(
        f"Leads read           {r.total}"
        + (f" ({r.test_records} test data)" if r.test_records else "")
    )
    print(f"  would be imported  {r.would_import}")
    print(f"  would be rejected  {r.rejected}")
    for label, reason in r.rejected_examples:
        print(f"      {label}: {reason}")
    print(f"  with warnings      {r.with_warnings}")
    for kind, count in sorted(r.warning_counts.items()):
        print(f"      {kind}: {count}")
    for label, warning in r.warning_examples[:5]:
        print(f"      e.g. {label}: {warning}")
    if r.duplicate_ids:
        print(f"  lead numbers twice {', '.join(r.duplicate_ids[:10])}")
    a = activities_report
    print(f"Activities read      {a.total}")
    print(f"  linked to a lead   {a.linked}")
    print(
        f"  not linked         {a.not_linked}"
        + (f" ({', '.join(a.not_linked_examples[:5])})" if a.not_linked_examples else "")
    )
    print("Nothing was saved: the Phase 3 import does this for real from step C2.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="crm_check", description="Check the CRM connector")
    parser.add_argument("--validate", action="store_true", help="read and check every record")
    parser.add_argument("--since", help="only records changed at or after this (2026-11-20)")
    parser.add_argument("--limit", type=int, help="read at most this many leads/activities")
    args = parser.parse_args(argv)

    from app.core.config import get_settings
    from app.core.logging import setup_logging
    from app.integrations.crm import CrmError, build_connector
    from app.integrations.crm.validate import validate_activities, validate_leads

    settings = get_settings()
    setup_logging(settings)
    print("Lead Qualification Agent - CRM check (read-only)")
    print("-" * 60)
    print(
        line(None if settings.crm_provider == "none" else True, "Provider", settings.crm_provider)
    )
    print(
        line(True, "Write-back", "disabled (not available before step C3)")
        if not settings.crm_write_back_enabled
        else line(False, "Write-back", "must be false")
    )
    problems = settings.crm_config_problems()
    for problem in problems:
        print(line(False, "Setting", problem))
    if problems:
        return 1
    if settings.crm_provider == "none":
        print("No CRM configured (CRM_PROVIDER=none): leads come from file imports only.")
        print(
            "Set CRM_PROVIDER=dataverse and the DATAVERSE_ settings, see docs/dataverse_setup.md."
        )
        return 0

    try:
        connector = build_connector(settings)
        result = connector.check()
    except CrmError as error:
        print(line(False, "Connector", error.message))
        return 1
    print(line(result.login_ok, "Login", result.detail))
    for warning in result.warnings:
        print(line(None, "Solution", warning))
    for problem in result.problems:
        print(line(False, "Problem", problem))
    for table in result.tables:
        if table.found:
            newest = (
                table.newest_change.strftime("%d %b %Y %H:%M UTC") if table.newest_change else "-"
            )
            records = "?" if table.records is None else str(table.records)
            print(
                line(
                    table.problem is None,
                    table.label,
                    f"{table.name}: {records} records, newest change {newest}"
                    + (f" ({table.problem})" if table.problem else ""),
                )
            )
        else:
            print(line(False, table.label, table.problem or f"{table.name} not found"))
    if not result.ok:
        print("-" * 60)
        print("CRM check failed. See the [FAIL] lines above and docs/dataverse_setup.md.")
        return 1

    if args.validate:
        try:
            since = parse_since(args.since)
            leads = list(connector.fetch_leads(since=since, limit=args.limit))
            activities = list(connector.fetch_activities(since=since, limit=args.limit))
        except (CrmError, ValueError) as error:
            print(line(False, "Read", str(error)))
            return 1
        lead_ids = {lead.crm_lead_id for lead in leads if lead.crm_lead_id}
        print_validation(validate_leads(leads), validate_activities(activities, lead_ids))
    print("-" * 60)
    print("CRM check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
