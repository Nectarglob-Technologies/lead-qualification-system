"""Load the sample leads into the Dataverse sandbox as TEST data, or remove that test data.
Dataverse only: our PostgreSQL database is not touched.

Run with:  scripts\\dataverse_seed.ps1                     PREVIEW what would be created
           scripts\\dataverse_seed.ps1 --apply             create it (existing rows skipped)
           scripts\\dataverse_seed.ps1 --cleanup           PREVIEW what would be deleted
           scripts\\dataverse_seed.ps1 --cleanup --apply   delete ONLY rows marked as test data

Needs DATAVERSE_TEST_DATA_ALLOWED=true (sandbox only) and an application user that may
create/delete rows in the yp_ tables (docs/dataverse_setup.md).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dataverse_seed", description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="really create / delete")
    parser.add_argument("--cleanup", action="store_true", help="remove the test data instead")
    args = parser.parse_args(argv)

    from app.core.config import get_settings
    from app.core.logging import setup_logging
    from app.integrations.crm import CrmError
    from app.integrations.crm.dataverse import build_client, seed
    from app.integrations.crm.dataverse import schema as S

    settings = get_settings()
    setup_logging(settings)
    action = "cleanup" if args.cleanup else "seed"
    print(
        f"Dataverse sandbox {action}"
        + (" (APPLY)" if args.apply else " (preview, nothing changes)")
    )
    print("-" * 60)
    problems = settings.crm_config_problems()
    try:
        seed.ensure_allowed(settings)
    except CrmError as error:
        problems.append(error.message)
    if problems:
        for problem in problems:
            print(f"[FAIL] {problem}")
        return 1
    prefix = settings.dataverse_prefix
    try:
        client = build_client(settings)
        if args.cleanup:
            listed = seed.plan_cleanup(client, prefix)
            total = sum(len(rows) for rows in listed.values())
            for table, rows in listed.items():
                print(f"  {table}: {len(rows)} test rows")
            if not total:
                print("[ OK ] No test data to delete.")
                return 0
            if not args.apply:
                print("Preview only. Only rows with Test data = Yes and a seed reference are")
                print("listed. Run with --cleanup --apply to delete exactly these.")
                return 0
            deleted = seed.apply_cleanup(client, prefix, listed)
            print(f"[ OK ] {deleted} test rows deleted. Nothing else was touched.")
            return 0

        plan = seed.plan_seed(prefix)
        print("From docs\\sample_leads.csv and docs\\sample_crm_history.csv:")
        for table in (S.COUNSELLOR, S.ENQUIRY, S.ACTIVITY):
            print(f"  {S.logical(prefix, table.name)}: {plan.count(table)} rows")
        for warning in plan.warnings[:15]:
            print(f"  note: {warning}")
        if len(plan.warnings) > 15:
            print(f"  ... {len(plan.warnings) - 15} more notes")
        if not args.apply:
            print("Preview only. Rows are marked Test data = Yes. Run with --apply to create them.")
            return 0
        result = seed.apply_seed(client, prefix, plan)
        for refused in result.refused:
            print(f"[WARN] not created: {refused}")
    except CrmError as error:
        print(f"[FAIL] {error.message}")
        return 1
    print("-" * 60)
    print("[ OK ] Test data loaded. Check it with: scripts\\crm_check.ps1 --validate")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
