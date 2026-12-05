"""Lead scores from the command line (Step 20).

Run with:  scripts\\rescore.ps1 --lead CRM1001            score one lead, show the breakdown
           scripts\\rescore.ps1 --lead CRM1001 --dry-run  calculate only, save nothing
           scripts\\rescore.ps1 --all                     every lead (after activating a version)
           scripts\\rescore.ps1 --all --programme NVU-OMBA

--lead takes a CRM lead id or the lead's UUID. --all writes a score history row for each
lead (trigger config_change). Scoring never changes a lead's status.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def show(outcome) -> None:
    r = outcome.result
    if r is None:
        print(f"[FAIL] {outcome.reason}")
        return
    print(f"Version {outcome.config.version_label}")
    print("-" * 72)
    for dimension, data in r.dimensions.items():
        print(f"{dimension.title():<10} {float(data['score']):>6.2f}   "
              f"({float(data['earned']):g} of {float(data['max']):g} points)")  # fmt: skip
        for item in data["items"]:
            answer = item["answer"] or "(not answered)"
            print(f"             {item['label']:<28} {answer:<34} {item['points']:g}")
    print(f"BANT       {float(r.bant):>6.2f}")
    print(f"Engagement {float(r.engagement):>+6.0f}")
    for rule in r.engagement_rules:
        print(f"             {rule['description']} ({rule['points']:+g})")
    print(f"Final      {float(r.final):>6.0f}   tier {r.tier_calculated}"
          + (f" -> {r.tier_final}" if r.tier_final != r.tier_calculated else ""))  # fmt: skip
    for override in r.overrides:
        mark = "changed" if override["changed"] else "no change"
        print(f"             override {override['code']}: {override['description']} ({mark})")
    for why in r.disqualified:
        print(f"             disqualified: {why}")
    print("-" * 72)
    print(f"Reason: {outcome.reason}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rescore", description=__doc__.splitlines()[0])
    parser.add_argument("--lead", help="CRM lead id or lead UUID: score this lead")
    parser.add_argument("--all", action="store_true", help="score every lead again")
    parser.add_argument("--programme", help="with --all: only this programme's leads")
    parser.add_argument("--dry-run", action="store_true", help="calculate without saving")
    args = parser.parse_args(argv)
    if not args.lead and not args.all:
        parser.error("give --lead or --all")

    from sqlalchemy import select

    from app.core.config import get_settings
    from app.core.errors import AppError
    from app.core.logging import setup_logging
    from app.db.session import get_sessionmaker
    from app.models import Lead
    from app.models.enums import ScoreTrigger
    from app.services import scoring_service as service

    setup_logging(get_settings())
    session = get_sessionmaker()()
    try:
        if args.all:
            result = service.rescore_all(session, programme_code=args.programme)
            if args.dry_run:
                session.rollback()
            else:
                session.commit()
            print(f"Scored {result['scored']} of {result['leads']} leads"
                  f" ({result['failed']} failed)" + (" - dry run, nothing saved"
                  if args.dry_run else ""))  # fmt: skip
            for tier, count in sorted(result["tiers"].items()):
                print(f"  {tier}: {count}")
            return 0 if not result["failed"] else 1

        try:
            lead_id = uuid.UUID(args.lead)
        except ValueError:
            lead_id = session.scalar(select(Lead.id).where(Lead.crm_lead_id == args.lead))
            if lead_id is None:
                print(f"[FAIL] No lead with CRM id {args.lead}")
                return 1
        outcome = service.score_lead(session, lead_id, trigger=ScoreTrigger.MANUAL)
        show(outcome)
        if args.dry_run:
            session.rollback()
            print("Dry run: nothing saved.")
        else:
            session.commit()
            print("Saved to the score history." if outcome.saved else "No change.")
        return 0
    except AppError as error:
        session.rollback()
        print(f"[FAIL] {error.message}")
        return 1
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
