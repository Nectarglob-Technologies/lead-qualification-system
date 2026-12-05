"""Create the sandbox tables (yp_enquiry, yp_crmactivity, yp_counsellor) in your Dataverse
solution. Dataverse only: our PostgreSQL database is not touched.

Run with:  scripts\\dataverse_setup.ps1           PREVIEW: what is missing (changes nothing)
           scripts\\dataverse_setup.ps1 --apply   create what is missing (1-3 minutes)

Needs the application user to have the System Customizer role while it runs; take that role
away afterwards (docs/dataverse_setup.md, step 6). Never deletes or changes existing tables.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dataverse_setup", description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="create the missing items")
    args = parser.parse_args(argv)

    from app.core.config import get_settings
    from app.core.logging import setup_logging
    from app.integrations.crm import CrmError
    from app.integrations.crm.dataverse import build_client
    from app.integrations.crm.dataverse import setup as dv_setup

    settings = get_settings()
    setup_logging(settings)
    print("Dataverse sandbox setup" + (" (APPLY)" if args.apply else " (preview, nothing changes)"))
    print("-" * 60)
    if settings.crm_provider != "dataverse":
        print("[FAIL] Set CRM_PROVIDER=dataverse and the DATAVERSE_ settings first.")
        return 1
    problems = settings.crm_config_problems()
    if problems:
        for problem in problems:
            print(f"[FAIL] {problem}")
        return 1
    try:
        client = build_client(settings)
        plan = dv_setup.plan(client, settings.dataverse_prefix, settings.dataverse_solution)
        for problem in plan.problems:
            print(f"[FAIL] {problem}")
        if plan.problems:
            return 1
        print(
            f"Solution {plan.solution}, prefix {plan.prefix}, choice values from "
            f"{plan.option_prefix * 10000}"
        )
        if plan.existing_tables:
            print(f"Already there: {', '.join(plan.existing_tables)}")
        if not plan.actions:
            print("[ OK ] Nothing to create: the sandbox tables are complete.")
            return 0
        print(f"To create ({len(plan.actions)}):")
        for action in plan.actions:
            print(f"  {action.describe()}")
        if not args.apply:
            print("-" * 60)
            print("Preview only. Run again with --apply to create these items.")
            return 0
        print("Creating ...")
        done = dv_setup.apply(client, plan)
    except CrmError as error:
        print(f"[FAIL] {error.message}")
        if error.kind == "permission":
            print("       The setup needs the System Customizer role (docs/dataverse_setup.md).")
        return 1
    print("-" * 60)
    print(f"[ OK ] {done} items created. Run the preview again: it should find nothing to do.")
    print("       Then restrict the application user (docs/dataverse_setup.md, step 6).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
