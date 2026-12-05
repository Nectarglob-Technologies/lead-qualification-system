"""Eligibility checks from the command line (Step 16).

Run with:  scripts\\eligibility_check.ps1 --qualification graduate --pct 45          (what if)
           scripts\\eligibility_check.ps1 --qualification 12th --programme NVU-OMBA
           scripts\\eligibility_check.ps1 --lead CRM1001                     (check and save)
           scripts\\eligibility_check.ps1 --lead CRM1001 --all --no-save
           scripts\\eligibility_check.ps1 --recheck --programme NVU-OMBA     (after a rule change)

--lead takes a CRM lead id or the lead's UUID. "What if" saves nothing.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

TAGS = {
    "eligible": "[ OK ]",
    "not_eligible": "[ NO ]",
    "needs_review": "[ ?? ]",
    "incomplete": "[ .. ]",
}
MARKS = {"pass": "+", "fail": "x", "review": "?", "missing": ".", "unverified": "~"}


def show(item, indent="") -> None:
    decision, info = item.decision, item.programme
    status = decision.status
    kept = (
        f" (counsellor decided: {item.counsellor_decision.status})"
        if item.counsellor_decision
        else ""
    )
    print(f"{indent}{TAGS.get(status, '[    ]')} {info.code:<14} {info.name} - {status}{kept}")
    for check in decision.checks:
        print(f"{indent}       {MARKS.get(check.outcome, ' ')} {check.note}")
    if decision.missing:
        print(f"{indent}       ask next: {', '.join(decision.missing)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="eligibility_check", description=__doc__.splitlines()[0])
    parser.add_argument("--lead", help="CRM lead id or lead UUID: check this lead")
    parser.add_argument("--programme", help="programme code (default: the lead's programme)")
    parser.add_argument("--all", action="store_true", help="also check every active programme")
    parser.add_argument("--no-save", action="store_true", help="lead check without saving")
    parser.add_argument("--recheck", action="store_true", help="re-check leads of --programme")
    parser.add_argument(
        "--qualification", choices=["10th", "12th", "diploma", "graduate", "postgraduate"]
    )
    parser.add_argument("--pct", type=float, help="graduation percentage")
    parser.add_argument("--experience", type=float, help="work experience in years")
    parser.add_argument("--age", type=int)
    parser.add_argument("--final-year", action="store_true", help="still studying")
    args = parser.parse_args(argv)

    from sqlalchemy import select

    from app.core.config import get_settings
    from app.core.errors import AppError
    from app.core.logging import setup_logging
    from app.db.session import get_sessionmaker
    from app.models import Lead
    from app.services import eligibility as E
    from app.services import eligibility_service as service

    setup_logging(get_settings())
    session = get_sessionmaker()()
    try:
        if args.recheck:
            if not args.programme:
                parser.error("--recheck needs --programme")
            result = service.recheck_programme(session, args.programme)
            session.commit()
            print(
                f"Re-checked {result['leads']} leads of {result['programme']}: "
                f"{result['changed']} with a new result"
            )
            for status, count in sorted(result["by_status"].items()):
                print(f"  {status}: {count}")
            return 0

        if args.lead:
            try:
                lead_id = uuid.UUID(args.lead)
            except ValueError:
                lead_id = session.scalar(select(Lead.id).where(Lead.crm_lead_id == args.lead))
                if lead_id is None:
                    print(f"[FAIL] No lead with CRM id {args.lead}")
                    return 1
            check = service.check_lead(
                session,
                lead_id,
                programme_code=args.programme,
                all_programmes=args.all,
                save=not args.no_save,
            )
            if args.no_save:
                session.rollback()
            else:
                session.commit()
            p = check.profile
            print(
                f"Lead {args.lead}: qualification {p.qualification or '?'}, graduation "
                f"{p.graduation_pct if p.graduation_pct is not None else '?'}%, experience "
                f"{p.work_experience_years if p.work_experience_years is not None else '?'} years"
                + (f" (unconfirmed: {', '.join(sorted(p.unconfirmed))})" if p.unconfirmed else "")
            )
            print("-" * 72)
            if check.enquired:
                show(check.enquired)
            for item in check.checked:
                if not check.enquired or item.programme.code != check.enquired.programme.code:
                    show(item)
            if check.alternatives:
                print("Eligible instead:")
                for item in check.alternatives:
                    show(item, "  ")
            print("-" * 72)
            print(
                f"Outcome: {check.outcome}; talk about: {check.route_to or '-'}; "
                f"results saved: {check.saved}"
            )
            return 0

        profile = E.Profile(
            qualification=args.qualification,
            graduation_pct=args.pct,
            work_experience_years=args.experience,
            age=args.age,
            final_year=args.final_year,
        )
        decisions, alternatives = service.what_if(session, profile, args.programme)
        print("What if (nothing saved)")
        print("-" * 72)
        for item in decisions:
            show(item)
        if alternatives:
            print("Eligible instead:" if args.programme else "Best matches:")
            for item in alternatives:
                show(item, "  ")
        return 0
    except AppError as error:
        session.rollback()
        print(f"[FAIL] {error.message}")
        return 1
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
