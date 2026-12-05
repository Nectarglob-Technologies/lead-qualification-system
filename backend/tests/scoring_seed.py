"""The real seed's scoring data (data points, option points, scoring v1) for the Step 20
tests, read from sql/02_lead_qualification_seed.sql (no database)."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path

from app.services.scoring import engine as S

SEED = Path(__file__).resolve().parents[2] / "sql" / "02_lead_qualification_seed.sql"
_TOKEN = re.compile(r"'((?:[^']|'')*)'|(NULL|true|false)|(-?\d+(?:\.\d+)?)", re.I)


def _rows(sql: str, start: str, end: str) -> list[list]:
    block = sql.split(start, 1)[1].split(end, 1)[0]
    rows = []
    for line in block.splitlines():
        if not line.strip().startswith("("):
            continue
        row = []
        for text, word, number in _TOKEN.findall(line):
            if word:
                row.append({"null": None, "true": True, "false": False}[word.lower()])
            elif number:
                row.append(Decimal(number))
            else:
                row.append(text.replace("''", "'"))
        if len(row) >= 3:
            rows.append(row)
    return rows


def _seed():
    sql = SEED.read_text(encoding="utf-8")
    points = {
        r[0]: (r[1], r[2], r[5])
        for r in _rows(sql, "INSERT INTO lq.data_point", ");\n")
        if r[2] in S.DIMENSIONS
    }
    options = {
        (r[0], r[1]): (r[2], r[3], r[4])
        for r in _rows(sql, "INSERT INTO lq.answer_option", ") AS v(")
    }
    engagement = tuple(
        S.Rule(code=r[0], description=r[1], condition=json.loads(r[2]), points=r[3])
        for r in _rows(sql, "INSERT INTO lq.engagement_rule", ") AS v(")
    )
    overrides = tuple(
        S.Rule(
            code=r[0],
            description=r[1],
            condition=json.loads(r[2]),
            effect=r[3],
            tier=r[4],
            priority=int(r[5]),
        )  # fmt: skip
        for r in _rows(sql, "INSERT INTO lq.override_rule", ") AS v(")
    )
    version = S.Version(
        id=1,
        label="v1",
        weights={
            "budget": Decimal("0.25"),
            "authority": Decimal("0.15"),
            "need": Decimal("0.35"),
            "timeline": Decimal("0.25"),
        },  # fmt: skip
        engagement_rules=engagement,
        override_rules=overrides,
    )
    return points, options, version


POINTS, OPTIONS, V1 = _seed()


def items(**answers: str) -> list[S.Item]:
    result = []
    for code, (label, dimension, max_points) in POINTS.items():
        option = answers.get(code)
        if option is None:
            result.append(S.Item(code, label, dimension, max_points))
            continue
        olabel, points, disq = OPTIONS[(code, option)]
        result.append(S.Item(code, label, dimension, max_points, option, olabel, points, disq))
    return result


def facts(answers: dict[str, str], **extra) -> dict:
    return {"eligible": True, **answers, **extra}
