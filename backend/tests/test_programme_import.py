"""Programme CSV import without a database: parsing, row checks, the report.

A small stand-in session answers "does this code exist?" and returns no other programmes,
so these tests cover everything except saving (that is tests/integration/test_catalogue_api.py).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("pgvector")

from app.models import Programme, ProgrammeEligibilityRule  # noqa: E402
from app.services import programme_import as pi  # noqa: E402

TEMPLATE = Path(__file__).resolve().parents[2] / "docs" / "programmes_template.csv"


class FakeSession:
    def __init__(self, existing: dict[str, Programme] | None = None):
        self.existing = existing or {}

    def get(self, model, code):
        return self.existing.get(code)

    def execute(self, stmt):
        return []  # no other programmes hold any alias


MESSY = (
    "﻿Code , Name,level,mode,total_fee_inr,emi_from_inr,aliases,duration_months,"
    "min_qualification,min_graduation_pct,brochure_url,colour\r\n"
    ' nvu-x1 , Online MBA ,PG,Online,"1,60,000",6700, MBA  Online |online mba,24,graduate,50,'
    "https://x.org/a.pdf,red\r\n"
    "\r\n"
    "NVU-X2,BBA,ug,online,Rs 1000,5000,bba online,abc,,,,\r\n"
    "NVU-X3,,phd,boat,-5,,x,0,masters,150,ftp://x,\r\n"
    "NVU-X1,Duplicate,pg,online,,,,,,,,\r\n"
    "bad code!,X,,,,,,,,,,\r\n"
    "NVU-X4,Cert,certificate,online,45000,,cert online,6,,,,\r\n"
).encode()


def by_code(report):
    return {(row.line, row.code): row for row in report.rows}


def test_messy_file_report():
    report = pi.import_programmes(FakeSession(), MESSY, dry_run=True)
    assert report.total_rows == 6  # the blank line is skipped
    assert (report.created, report.errors, report.saved) == (2, 4, False)
    assert report.warnings == ["These columns are not used and were ignored: colour"]
    rows = by_code(report)

    first = rows[(2, "NVU-X1")]
    assert first.outcome == "created" and "eligibility" in first.changes
    x2 = rows[(4, "NVU-X2")]
    assert any("whole number" in e for e in x2.errors)
    assert any("EMI" in e for e in x2.errors)  # Rs 1000 total, 5000 EMI
    x3 = " | ".join(rows[(5, "NVU-X3")].errors)
    for part in (
        "level 'phd'",
        "mode 'boat'",
        "between 1 and 120",
        "0 or more",
        "https://",
        "min_qualification",
        "at most 100",
        "name is required",
    ):
        assert part in x3
    assert "already appears on line 2" in rows[(6, "NVU-X1")].errors[0]
    assert "not a valid programme code" in rows[(7, "bad code!")].errors[0]
    assert rows[(8, "NVU-X4")].outcome == "created"


def test_values_are_cleaned():
    session = FakeSession()
    plan = pi._plan_row(
        session,
        ["code", "name", "aliases", "total_fee_inr", "level"],
        2,
        {
            "code": " a-1 ",
            "name": " X ",
            "aliases": " MBA  Online |mba online",
            "total_fee_inr": "₹ 1,60,000.50",
            "level": "PG",
        },
    )
    assert plan.report.code == "A-1" and not plan.report.errors
    assert plan.values == {
        "name": "X",
        "aliases": ["mba online"],
        "total_fee_inr": Decimal("160000.50"),
        "level": "pg",
    }


def test_alias_used_twice_in_the_file():
    content = b"code,name,aliases\nA-ONE,One,online mba|x\nA-TWO,Two,ONLINE MBA\nA-THREE,Three,y\n"
    report = pi.import_programmes(FakeSession(), content)
    outcomes = [(r.code, r.outcome) for r in report.rows]
    assert outcomes == [("A-ONE", "error"), ("A-TWO", "error"), ("A-THREE", "created")]
    assert "also used by A-TWO" in report.rows[0].errors[0]


def test_inactive_rows_may_share_aliases():
    content = b"code,name,aliases,is_active\nA-ONE,One,online mba,yes\nA-TWO,Two,online mba,no\n"
    assert pi.import_programmes(FakeSession(), content).errors == 0


@pytest.fixture
def existing():
    programme = Programme(
        code="NVU-OMBA",
        name="Online MBA",
        total_fee_inr=Decimal("160000.00"),
        emi_from_inr=Decimal("6700.00"),
        aliases=["online mba"],
        is_active=True,
    )
    programme.eligibility_rule = ProgrammeEligibilityRule(
        min_qualification="graduate", min_graduation_pct=Decimal("50.00"), other_rules={}
    )
    return FakeSession({"NVU-OMBA": programme})


def test_same_values_are_unchanged(existing):
    content = (
        b"code,name,total_fee_inr,min_qualification,min_graduation_pct\n"
        b"nvu-omba,Online MBA,160000,graduate,50\n"
    )
    assert pi.import_programmes(existing, content).rows[0].outcome == "unchanged"


def test_only_columns_in_the_file_are_compared(existing):
    report = pi.import_programmes(existing, b"code,total_fee_inr,is_active\nNVU-OMBA,175000,no\n")
    assert report.rows[0].outcome == "updated"
    assert report.rows[0].changes == ["is_active", "total_fee_inr"]


def test_rules_use_the_saved_values_too(existing):
    lower = pi.import_programmes(existing, b"code,total_fee_inr\nNVU-OMBA,5000\n")
    assert "EMI" in lower.rows[0].errors[0]  # saved EMI 6700 > new total 5000
    cleared = pi.import_programmes(existing, b"code,name\nNVU-OMBA,\n")
    assert cleared.rows[0].errors == ["name cannot be empty"]


def test_empty_eligibility_cells_leave_the_rule_alone(existing):
    report = pi.import_programmes(existing, b"code,min_qualification,min_age\nNVU-OMBA,,\n")
    assert report.rows[0].outcome == "unchanged"


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"", "empty"),
        (b"name,level\nX,pg\n", "missing: code"),
        ("code,name\nA-1,Caf\xe9\n".encode("cp1252"), "not UTF-8"),
        (b"code,name,code\n", "twice"),
        (b"x" * (pi.MAX_BYTES + 1), "larger than"),
        (
            ("code,name\n" + "".join(f"P-{i},N\n" for i in range(pi.MAX_ROWS + 1))).encode(),
            "more than",
        ),
    ],
)
def test_unreadable_files(content, reason):
    with pytest.raises(pi.ImportFileError, match=reason):
        pi.read_csv(content)


def test_extra_cells_are_an_error():
    report = pi.import_programmes(FakeSession(), b"code,name\nA-1,One,extra\n")
    assert report.rows[0].errors == ["the row has more cells than there are columns"]


def test_the_template_file_is_valid():
    report = pi.import_programmes(FakeSession(), TEMPLATE.read_bytes())
    assert report.errors == 0 and report.created == 3 and report.warnings == []
