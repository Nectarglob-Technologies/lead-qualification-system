"""Import programmes from a CSV file (same rules as POST /api/v1/programmes/import).

Run with:  scripts\\import_programmes.ps1 docs\\programmes_template.csv            dry run (default)
           scripts\\import_programmes.ps1 my_programmes.csv --apply             save
           scripts\\import_programmes.ps1 my.csv --apply --actor admin@example.com

A dry run shows what WOULD change and saves nothing. --apply saves only if no row has an error.
--actor records an admin as the person who made the changes in the audit log.
Exit code 0 = no errors, 1 = errors (nothing saved).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def print_report(report) -> None:
    mode = "DRY RUN (nothing saved)" if report.dry_run else "IMPORT"
    print(f"Programme import - {mode}")
    print("-" * 72)
    for warning in report.warnings:
        print(f"[WARN] {warning}")
    for row in report.rows:
        tag = {"error": "[FAIL]", "unchanged": "[ -- ]"}.get(row.outcome, "[ OK ]")
        detail = "; ".join(row.errors) if row.errors else ", ".join(row.changes)
        print(f"{tag} line {row.line:<5} {row.code or '?':<20} {row.outcome:<10} {detail}".rstrip())
    print("-" * 72)
    print(
        f"{report.total_rows} rows: {report.created} created, {report.updated} updated, "
        f"{report.unchanged} unchanged, {report.errors} with errors"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="import_programmes", description=__doc__.split("\n")[0])
    parser.add_argument("file", help="CSV UTF-8 file")
    parser.add_argument("--apply", action="store_true", help="save (default: dry run)")
    parser.add_argument("--actor", help="email of the admin recorded in the audit log")
    args = parser.parse_args(argv)

    from app.db.session import get_sessionmaker
    from app.services import programme_import
    from app.services.auth_service import find_user_by_email

    path = Path(args.file)
    if not path.is_file():
        print(f"[FAIL] File not found: {path}")
        return 1
    content = path.read_bytes()

    session = get_sessionmaker()()
    try:
        actor = None
        if args.actor:
            actor = find_user_by_email(session, args.actor)
            if actor is None or actor.role != "admin" or not actor.is_active:
                print(f"[FAIL] {args.actor} is not an active admin.")
                return 1
        try:
            report = programme_import.import_programmes(
                session, content, dry_run=not args.apply, actor=actor
            )
        except programme_import.ImportFileError as error:
            print(f"[FAIL] {error}")
            return 1
        if report.saved:
            session.commit()
        else:
            session.rollback()
    finally:
        session.close()

    print_report(report)
    if report.errors:
        print("Nothing was saved. Fix the [FAIL] rows and run again.")
        return 1
    if report.dry_run:
        print("Dry run only. Add --apply to save.")
    else:
        print("Saved.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
