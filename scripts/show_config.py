"""Print the active qualification setup, read through the database models.

Run with:  scripts\\show_config.ps1
A quick way to see that the data access layer works against your database.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def pct(value) -> str:
    return f"{float(value) * 100:g}%"


def main() -> int:
    from sqlalchemy import func, select

    from app.db.session import session_scope
    from app.models import (
        Cadence,
        DataPoint,
        Lead,
        MessageTemplate,
        Programme,
        Question,
        ScoringConfig,
        StaffUser,
    )
    from app.models.enums import ConfigStatus

    with session_scope() as s:
        config = s.scalars(
            select(ScoringConfig).where(
                ScoringConfig.status == ConfigStatus.ACTIVE, ScoringConfig.programme_code.is_(None)
            )
        ).first()
        if config is None:
            print("[FAIL] No active default scoring config found.")
            print("       Did sql/02_lead_qualification_seed.sql run?")
            return 1

        print("Lead Qualification Agent - active setup")
        print("-" * 60)
        print(
            f"Scoring config     {config.version_label}  (Budget {pct(config.weight_budget)} | "
            f"Authority {pct(config.weight_authority)} | Need {pct(config.weight_need)} | "
            f"Timeline {pct(config.weight_timeline)})"
        )
        print(
            f"Tiers              Hot >= {config.hot_min:g} | Warm >= {config.warm_min:g} | "
            f"Nurture >= {config.nurture_min:g}"
        )
        print(
            f"Rules              {len(config.engagement_rules)} engagement, "
            f"{len(config.override_rules)} override"
        )

        data_points = s.scalars(
            select(DataPoint).where(DataPoint.is_active).order_by(DataPoint.sort_order)
        ).all()
        print(f"Data points        {len(data_points)}")
        for dp in data_points:
            if dp.max_points > 0:
                param = dp.parameter_code or ""
                print(f"  {dp.dimension:<10} {param:<3} {dp.code:<26} max {dp.max_points:g}")

        languages = s.scalars(
            select(Question.language).distinct().order_by(Question.language)
        ).all()
        question_count = s.scalar(select(func.count(Question.id)))
        print(f"Questions          {question_count} in {', '.join(languages)}")

        cadence = s.scalars(select(Cadence).where(Cadence.is_default)).first()
        if cadence:
            steps = " > ".join(f"D{st.day_offset} {st.channel}" for st in cadence.steps)
            print(f"Default cadence    {cadence.name} ({len(cadence.steps)} steps: {steps})")
        print(f"Templates          {s.scalar(select(func.count(MessageTemplate.id)))}")

        codes = s.scalars(select(Programme.code).order_by(Programme.code)).all()
        print(f"Programmes         {len(codes)}" + (f" ({', '.join(codes)})" if codes else ""))
        print(f"Staff users        {s.scalar(select(func.count(StaffUser.id)))}")
        print(f"Leads              {s.scalar(select(func.count(Lead.id)))}")
    print("-" * 60)
    print("Data access layer OK.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
