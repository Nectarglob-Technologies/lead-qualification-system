"""Import leads (or CRM history) from a CSV / Excel file - same rules as /api/v1/imports.

Run with:  scripts\\import_leads.ps1 docs\\sample_leads.csv                      dry run
           scripts\\import_leads.ps1 docs\\sample_leads.csv --apply --actor admin@example.com
           scripts\\import_leads.ps1 history.csv --history --apply --actor admin@example.com
Options:   --mapping map.json   column mapping as JSON ({"Mobile No": "phone", ...})
           --sheet NAME         Excel sheet (default: the first)
           --no-ai              do not use the AI gateway for notes or course matching

A dry run shows the suggested mapping and the row checks, and saves nothing but the batch
record. --apply imports, then cleans, matches and ranks the leads.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def show(report) -> None:
    kind = "CRM history" if report.kind == "crm_history" else "Leads"
    mode = "DRY RUN (only the batch record is saved)" if report.dry_run else "IMPORT"
    print(f"{kind} import - {mode}")
    print("-" * 76)
    for warning in report.file_warnings:
        print(f"[WARN] {warning}")
    print("Column mapping:")
    for column, field in report.mapping.items():
        print(f"   {column:<30} -> {field or '(ignored)'}")
    for problem in report.mapping_problems:
        print(f"[FAIL] mapping: {problem}")
    for row in report.rows:
        if row.outcome == "rejected":
            print(f"[FAIL] line {row.line}: {row.reason}")
        elif row.warnings:
            print(f"[WARN] line {row.line}: {'; '.join(row.warnings)}")
    print("-" * 76)
    print(
        f"{report.total_rows} rows: {report.created} created, {report.updated} updated, "
        f"{report.rejected} rejected, {report.with_warnings} with warnings"
    )
    processing = report.processing
    if processing:
        counts = processing["counts"]
        print(
            f"Leads: {counts.get('kept', 0)} kept, {counts.get('merged', 0)} merged, "
            f"{counts.get('excluded', 0)} excluded; AI read {processing['ai_notes_read']} notes"
        )
        excluded = [v for v in processing["leads"].values() if v["outcome"] == "excluded"]
        reasons: dict[str, int] = {}
        for item in excluded:
            reasons[item["reason"]] = reasons.get(item["reason"], 0) + 1
        for reason, count in sorted(reasons.items()):
            print(f"   excluded - {reason}: {count}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="import_leads", description="Import a lead file")
    parser.add_argument("file")
    parser.add_argument("--history", action="store_true", help="the file is CRM history")
    parser.add_argument("--apply", action="store_true", help="import (default: dry run)")
    parser.add_argument("--actor", help="email of the admin/manager recorded in the audit log")
    parser.add_argument("--mapping", help="JSON file with the column mapping")
    parser.add_argument("--sheet", help="Excel sheet name")
    parser.add_argument("--no-ai", action="store_true", help="do not use the AI gateway")
    args = parser.parse_args(argv)

    from app.ai.gateway import build_gateway
    from app.core.config import get_settings
    from app.core.errors import AppError
    from app.db.session import get_sessionmaker
    from app.services import lead_import
    from app.services.auth_service import find_user_by_email
    from app.services.catalogue_service import today_in_india

    path = Path(args.file)
    if not path.is_file():
        print(f"[FAIL] File not found: {path}")
        return 1
    mapping = None
    if args.mapping:
        try:
            mapping = json.loads(Path(args.mapping).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            print(f"[FAIL] Cannot read the mapping file: {error}")
            return 1
    gateway = None if args.no_ai else build_gateway(get_settings())
    session = get_sessionmaker()()
    try:
        actor = None
        if args.actor:
            actor = find_user_by_email(session, args.actor)
            if actor is None or actor.role not in ("admin", "manager") or not actor.is_active:
                print(f"[FAIL] {args.actor} is not an active admin or manager.")
                return 1
        run = lead_import.import_crm_history if args.history else lead_import.import_leads
        try:
            report = run(
                session,
                path.read_bytes(),
                path.name,
                mapping=mapping,
                sheet=args.sheet,
                dry_run=not args.apply,
                actor=actor,
                gateway=gateway,
                today=today_in_india(),
            )
        except AppError as error:
            session.rollback()
            print(f"[FAIL] {error.message}")
            for detail in error.details or []:
                print(f"       - {detail}")
            return 1
        session.commit()
    finally:
        session.close()
    show(report)
    if report.dry_run:
        print("Dry run only. Add --apply to import.")
    return 1 if report.mapping_problems else 0


if __name__ == "__main__":
    sys.exit(main())
