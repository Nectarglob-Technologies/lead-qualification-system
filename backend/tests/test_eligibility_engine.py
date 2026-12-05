"""Eligibility engine (Step 16): the walkthrough students and every edge case. No database."""

from types import SimpleNamespace

import pytest

from app.services.eligibility import (
    ELIGIBLE,
    INCOMPLETE,
    NEEDS_REVIEW,
    NOT_ELIGIBLE,
    Profile,
    ProgrammeInfo,
    Rule,
    evaluate,
    rule_from,
    suggest,
)

MBA = Rule("NVU-OMBA", "graduate", 50, 0, None, {"final_year_allowed": True})
BBA = Rule("NVU-OBBA", "12th", 45, None, 17)
CERT = Rule("NVU-PGC-HRM", "graduate", 45)
INFO = {
    "NVU-OMBA": ProgrammeInfo("NVU-OMBA", "Online MBA", "NVU", "pg"),
    "NVU-OBBA": ProgrammeInfo("NVU-OBBA", "Online BBA", "NVU", "ug"),
    "NVU-PGC-HRM": ProgrammeInfo("NVU-PGC-HRM", "PG Certificate HRM", "NVU", "certificate"),
    "OTHER-MBA": ProgrammeInfo("OTHER-MBA", "MBA elsewhere", "Other", "pg"),
}
ALL = [(INFO["NVU-OMBA"], MBA), (INFO["NVU-OBBA"], BBA), (INFO["NVU-PGC-HRM"], CERT)]


def outcomes(decision):
    return {c.rule: c.outcome for c in decision.checks}


# --- the walkthrough ---------------------------------------------------------------------
def test_rahul_is_eligible():
    decision = evaluate(Profile("graduate", 64, 4), MBA)
    assert decision.status == ELIGIBLE
    assert "Graduation 64% meets the 50% minimum" in decision.summary()


def test_vikram_45_percent_is_not_eligible_for_the_mba():
    decision = evaluate(Profile("graduate", 45, 6), MBA)
    assert decision.status == NOT_ELIGIBLE
    assert decision.summary() == "Graduation 45% is below the 50% minimum"


def test_vikram_is_not_offered_an_undergraduate_programme():
    alternatives = suggest(Profile("graduate", 45, 6), INFO["NVU-OMBA"], ALL[:2])
    assert alternatives == []  # BBA is skipped for a graduate; nothing else exists


def test_sneha_12th_pass_is_rerouted_to_the_bba():
    profile = Profile("12th")
    assert evaluate(profile, MBA).status == NOT_ELIGIBLE
    alternatives = suggest(profile, INFO["NVU-OMBA"], ALL)
    assert [info.code for info, _ in alternatives] == ["NVU-OBBA"]
    bba = alternatives[0][1]
    assert bba.status == ELIGIBLE and bba.unverified == ["age"]  # age checked with documents


# --- qualification -------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("qualification", "status"),
    [
        ("10th", NOT_ELIGIBLE),
        ("12th", ELIGIBLE),
        ("diploma", ELIGIBLE),
        ("graduate", ELIGIBLE),
        ("postgraduate", ELIGIBLE),
    ],
)
def test_qualification_order_for_a_12th_programme(qualification, status):
    assert evaluate(Profile(qualification), Rule("X", "12th")).status == status


def test_unknown_qualification_needs_review():
    assert evaluate(Profile("phd"), MBA).status == NEEDS_REVIEW


def test_final_year_allowed_needs_review_not_allowed_fails():
    student = Profile("12th", 58, final_year=True)
    allowed = evaluate(student, MBA)
    assert allowed.status == NEEDS_REVIEW and "provisional" in allowed.summary()
    assert outcomes(allowed)["graduation_pct"] == "pass"  # % so far is checked too
    strict = evaluate(student, Rule("X", "graduate", 50))
    assert strict.status == NOT_ELIGIBLE and "does not admit final-year" in strict.summary()


# --- graduation percentage -------------------------------------------------------------
def test_cgpa_needs_review():
    decision = evaluate(Profile("graduate", 7.8), MBA)
    assert decision.status == NEEDS_REVIEW and "CGPA" in decision.summary()


def test_impossible_percentage_needs_review():
    assert evaluate(Profile("graduate", 140), MBA).status == NEEDS_REVIEW


@pytest.mark.parametrize(
    ("reserved", "status"), [(None, NEEDS_REVIEW), (True, ELIGIBLE), (False, NOT_ELIGIBLE)]
)
def test_reserved_category_minimum(reserved, status):
    rule = Rule("X", "graduate", 50, other_rules={"reserved_category_min_pct": 45})
    assert evaluate(Profile("graduate", 47, reserved_category=reserved), rule).status == status


def test_percentage_is_not_asked_without_a_degree_requirement():
    decision = evaluate(Profile("12th", None), Rule("X", "12th", 45))
    assert decision.status == ELIGIBLE and "graduation_pct" not in outcomes(decision)


# --- missing answers ---------------------------------------------------------------------------
def test_nothing_known_asks_the_qualification_first():
    decision = evaluate(Profile(), MBA)
    assert decision.status == INCOMPLETE and decision.missing == ["highest_qualification"]


def test_graduate_without_percentage_asks_for_it():
    decision = evaluate(Profile("graduate"), MBA)
    assert decision.status == INCOMPLETE and decision.missing == ["graduation_pct"]


def test_a_confirmed_failure_decides_even_with_open_questions():
    rule = Rule("X", "graduate", 50, 2)
    assert evaluate(Profile("12th"), rule).status == NOT_ELIGIBLE


# --- work experience and age -----------------------------------------------------------------
@pytest.mark.parametrize(
    ("years", "status"), [(None, INCOMPLETE), (1, NOT_ELIGIBLE), (2, ELIGIBLE)]
)
def test_work_experience(years, status):
    decision = evaluate(Profile("graduate", 60, years), Rule("EXEC", "graduate", 50, 2))
    assert decision.status == status
    if years is None:
        assert decision.missing == ["work_experience_years"]


@pytest.mark.parametrize(
    ("age", "status"), [(16, NOT_ELIGIBLE), (20, ELIGIBLE), (45, NOT_ELIGIBLE), (None, ELIGIBLE)]
)
def test_age_limits(age, status):
    rule = Rule("X", "12th", min_age=17, other_rules={"max_age": 40})
    assert evaluate(Profile("12th", age=age), rule).status == status


# --- other rules, unconfirmed answers, no rules -------------------------------------------
def test_unknown_rule_needs_review():
    decision = evaluate(
        Profile("graduate", 60), Rule("X", "graduate", 50, other_rules={"maths_in_12th": True})
    )
    assert decision.status == NEEDS_REVIEW and "maths_in_12th" in decision.summary()


def test_failure_on_a_crm_note_answer_needs_review():
    decision = evaluate(Profile("graduate", 40, unconfirmed={"graduation_pct"}), MBA)
    assert decision.status == NEEDS_REVIEW and "not yet confirmed" in decision.summary()


def test_pass_on_a_crm_note_answer_is_still_a_pass():
    assert evaluate(Profile("graduate", 70, unconfirmed={"graduation_pct"}), MBA).status == ELIGIBLE


def test_programme_without_rules_is_open():
    decision = evaluate(Profile(), Rule("OPEN"))
    assert decision.status == ELIGIBLE and decision.checks[0].rule == "none"


def test_rule_from_a_database_row():
    row = SimpleNamespace(
        min_qualification="graduate",
        min_graduation_pct=50.0,
        min_work_experience_years=None,
        min_age=None,
        other_rules={"final_year_allowed": True},
    )
    rule = rule_from("NVU-OMBA", row)
    assert rule.min_graduation_pct == 50.0 and rule.other_rules == {"final_year_allowed": True}
    assert rule_from("OPEN", None) == Rule("OPEN")


def test_reasons_are_stored_as_plain_data():
    reasons = evaluate(Profile("graduate", 45), MBA).reasons
    assert reasons[1] == {
        "rule": "graduation_pct",
        "outcome": "fail",
        "required": 50,
        "actual": 45,
        "note": "Graduation 45% is below the 50% minimum",
    }


# --- suggestions -----------------------------------------------------------------------------
def test_same_university_comes_first_and_at_most_three():
    other = (INFO["OTHER-MBA"], Rule("OTHER-MBA", "graduate", 40))
    picks = suggest(Profile("graduate", 46), INFO["NVU-OMBA"], [*ALL, other])
    assert [info.code for info, _ in picks] == ["NVU-PGC-HRM", "OTHER-MBA"]
    many = [(ProgrammeInfo(f"P{i}", "x", "U", "pg"), Rule(f"P{i}")) for i in range(6)]
    assert len(suggest(Profile("graduate", 60), None, many)) == 3
