"""Eligibility rules engine (Step 16). Pure logic: no database, no AI.

Compares what a student told us (Profile) with one programme's rules (Rule) and explains every
decision, rule by rule. Rules are data (lq.programme_eligibility_rule, editable without code);
this file only knows HOW to check each kind of rule.

    status       meaning
    eligible     every rule passes
    not_eligible a rule clearly fails, on an answer the student confirmed
    needs_review an edge case a person decides (CGPA, final year, unknown rule, age not asked,
                 only the reserved-category minimum met, a failure based on an unconfirmed
                 CRM-note answer)
    incomplete   an answer is missing: `missing` says which question to ask (never stored)

Qualification order: 10th < 12th = diploma < graduate < postgraduate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

ELIGIBLE = "eligible"
NOT_ELIGIBLE = "not_eligible"
NEEDS_REVIEW = "needs_review"
INCOMPLETE = "incomplete"
DECISIVE = (ELIGIBLE, NOT_ELIGIBLE, NEEDS_REVIEW)  # statuses that are saved

QUALIFICATION_RANK = {"10th": 1, "12th": 2, "diploma": 2, "graduate": 3, "postgraduate": 4}
QUALIFICATION_LABEL = {
    "10th": "10th pass",
    "12th": "12th pass",
    "diploma": "Diploma",
    "graduate": "Graduate",
    "postgraduate": "Postgraduate",
}
DEGREE_LEVELS = ("graduate", "postgraduate")  # graduation % only matters for these
CGPA_LIMIT = 10.0  # a "percentage" of 10 or less is almost certainly a CGPA

# other_rules keys the engine understands; any other key makes the result needs_review
KNOWN_OTHER_RULES = {"final_year_allowed", "reserved_category_min_pct", "max_age"}

# Data point codes the agent asks (lq.data_point)
DP_QUALIFICATION = "highest_qualification"
DP_GRADUATION = "graduation_pct"
DP_EXPERIENCE = "work_experience_years"
DP_AGE = "age"


@dataclass
class Profile:
    qualification: str | None = None  # 10th, 12th, diploma, graduate, postgraduate
    graduation_pct: float | None = None
    work_experience_years: float | None = None
    age: int | None = None
    final_year: bool = False  # still studying for the qualification above it
    reserved_category: bool | None = None  # None = not asked
    unconfirmed: set[str] = field(default_factory=set)  # fields taken from CRM notes / imports


@dataclass(frozen=True)
class Rule:
    programme_code: str
    min_qualification: str | None = None
    min_graduation_pct: float | None = None
    min_work_experience_years: float | None = None
    min_age: int | None = None
    other_rules: dict[str, Any] = field(default_factory=dict)


@dataclass
class Check:
    rule: str  # qualification, graduation_pct, work_experience, age, other:<key>
    outcome: str  # pass | fail | review | missing | unverified (does not change the status)
    required: Any = None
    actual: Any = None
    note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "outcome": self.outcome,
            "required": self.required,
            "actual": self.actual,
            "note": self.note,
        }


@dataclass
class Decision:
    programme_code: str
    status: str
    checks: list[Check] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # data point codes to ask next

    @property
    def unverified(self) -> list[str]:
        """Rules not checked now (e.g. age): verified with the documents at admission."""
        return [c.rule for c in self.checks if c.outcome == "unverified"]

    @property
    def reasons(self) -> list[dict[str, Any]]:
        return [check.as_dict() for check in self.checks]

    def summary(self) -> str:
        """One line for people, e.g. 'Graduation 45% is below the 50% minimum'."""
        important = [c for c in self.checks if c.outcome in ("fail", "review", "missing")]
        return "; ".join(c.note for c in (important or self.checks) if c.note) or self.status


def _num(value) -> float | None:
    return None if value is None else float(value)


def rule_from(programme_code: str, row) -> Rule:
    """Rule from a ProgrammeEligibilityRule row (or None = no rules for that programme)."""
    if row is None:
        return Rule(programme_code)
    return Rule(
        programme_code,
        min_qualification=row.min_qualification,
        min_graduation_pct=_num(row.min_graduation_pct),
        min_work_experience_years=_num(row.min_work_experience_years),
        min_age=row.min_age,
        other_rules=dict(row.other_rules or {}),
    )


def _fmt(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value:g}"


def _unconfirmed_fail(check: Check, profile: Profile, field_name: str) -> Check:
    """A failure on an answer from a CRM note is not decisive: the student must confirm it."""
    if check.outcome == "fail" and field_name in profile.unconfirmed:
        check.outcome = "review"
        check.note += " (answer from CRM notes, not yet confirmed by the student)"
    return check


def _qualification(profile: Profile, rule: Rule) -> Check | None:
    required = rule.min_qualification
    if not required:
        return None
    label = QUALIFICATION_LABEL.get(required, required)
    actual = profile.qualification
    if actual is None:
        return Check(
            "qualification",
            "missing",
            required,
            None,
            f"Highest qualification not known ({label} needed)",
        )
    if required not in QUALIFICATION_RANK or actual not in QUALIFICATION_RANK:
        return Check(
            "qualification",
            "review",
            required,
            actual,
            f"Qualification '{actual}' cannot be compared with '{required}'",
        )
    have = QUALIFICATION_LABEL.get(actual, actual)
    if QUALIFICATION_RANK[actual] >= QUALIFICATION_RANK[required]:
        return Check("qualification", "pass", required, actual, f"{have} meets {label}")
    if profile.final_year and QUALIFICATION_RANK[actual] + 1 == QUALIFICATION_RANK[required]:
        if rule.other_rules.get("final_year_allowed"):
            return Check(
                "qualification",
                "review",
                required,
                actual,
                f"Final-year student: {label} not finished yet; provisional admission "
                "is allowed for this programme, a counsellor confirms",
            )
        return Check(
            "qualification",
            "fail",
            required,
            actual,
            f"Final-year student: {label} not finished yet, and this programme does not "
            "admit final-year students",
        )
    check = Check("qualification", "fail", required, actual, f"{have} is below {label}")
    return _unconfirmed_fail(check, profile, "qualification")


def _graduation(profile: Profile, rule: Rule) -> Check | None:
    minimum = rule.min_graduation_pct
    if minimum is None or rule.min_qualification not in DEGREE_LEVELS:
        return None
    rank = QUALIFICATION_RANK.get(profile.qualification or "", 0)
    studying_degree = profile.final_year and rank == QUALIFICATION_RANK["graduate"] - 1
    if profile.qualification is None or (
        rank < QUALIFICATION_RANK["graduate"] and not studying_degree
    ):
        return None  # ask the qualification first / no degree: the qualification check decides
    actual = profile.graduation_pct
    if actual is None:
        return Check(
            "graduation_pct",
            "missing",
            minimum,
            None,
            f"Graduation percentage not known ({_fmt(minimum)}% needed)",
        )
    if actual < 0 or actual > 100:
        return Check(
            "graduation_pct", "review", minimum, actual, f"'{_fmt(actual)}' is not a percentage"
        )
    if actual <= CGPA_LIMIT:
        return Check(
            "graduation_pct",
            "review",
            minimum,
            actual,
            f"{_fmt(actual)} looks like a CGPA, not a percentage: a counsellor converts it "
            "with the university's formula",
        )
    if actual >= minimum:
        return Check(
            "graduation_pct",
            "pass",
            minimum,
            actual,
            f"Graduation {_fmt(actual)}% meets the {_fmt(minimum)}% minimum",
        )
    reserved = rule.other_rules.get("reserved_category_min_pct")
    if isinstance(reserved, int | float) and actual >= reserved:
        if profile.reserved_category is True:
            return Check(
                "graduation_pct",
                "pass",
                minimum,
                actual,
                f"Graduation {_fmt(actual)}% meets the reserved-category minimum {_fmt(reserved)}%",
            )
        if profile.reserved_category is None:
            return Check(
                "graduation_pct",
                "review",
                minimum,
                actual,
                f"Graduation {_fmt(actual)}% is below {_fmt(minimum)}% but meets the "
                f"reserved-category minimum {_fmt(reserved)}%: a counsellor checks the category",
            )
    check = Check(
        "graduation_pct",
        "fail",
        minimum,
        actual,
        f"Graduation {_fmt(actual)}% is below the {_fmt(minimum)}% minimum",
    )
    return _unconfirmed_fail(check, profile, "graduation_pct")


def _experience(profile: Profile, rule: Rule) -> Check | None:
    minimum = rule.min_work_experience_years
    if not minimum:
        return None
    actual = profile.work_experience_years
    if actual is None:
        return Check(
            "work_experience",
            "missing",
            minimum,
            None,
            f"Work experience not known ({_fmt(minimum)} years needed)",
        )
    if actual >= minimum:
        return Check(
            "work_experience",
            "pass",
            minimum,
            actual,
            f"{_fmt(actual)} years of work experience meets {_fmt(minimum)}",
        )
    check = Check(
        "work_experience",
        "fail",
        minimum,
        actual,
        f"{_fmt(actual)} years of work experience is below {_fmt(minimum)}",
    )
    return _unconfirmed_fail(check, profile, "work_experience_years")


def _age(profile: Profile, rule: Rule) -> Check | None:
    minimum, maximum = rule.min_age, rule.other_rules.get("max_age")
    if minimum is None and not isinstance(maximum, int | float):
        return None
    required = {"min": minimum, "max": maximum}
    if profile.age is None:  # the agent does not ask the age: checked with the documents
        return Check(
            "age",
            "unverified",
            required,
            None,
            "Age not asked: verified with the documents at admission",
        )
    if minimum is not None and profile.age < minimum:
        return _unconfirmed_fail(
            Check("age", "fail", required, profile.age, f"Age {profile.age} is below {minimum}"),
            profile,
            "age",
        )
    if isinstance(maximum, int | float) and profile.age > maximum:
        return _unconfirmed_fail(
            Check(
                "age", "fail", required, profile.age, f"Age {profile.age} is above {_fmt(maximum)}"
            ),
            profile,
            "age",
        )
    return Check("age", "pass", required, profile.age, f"Age {profile.age} is within the limit")


def _unknown_rules(rule: Rule) -> list[Check]:
    return [
        Check(
            f"other:{key}",
            "review",
            value,
            None,
            f"Rule '{key}' is not checked automatically: a counsellor decides",
        )
        for key, value in sorted(rule.other_rules.items())
        if key not in KNOWN_OTHER_RULES
    ]


_MISSING_FIELD = {
    "qualification": DP_QUALIFICATION,
    "graduation_pct": DP_GRADUATION,
    "work_experience": DP_EXPERIENCE,
}


def evaluate(profile: Profile, rule: Rule) -> Decision:
    checks = [
        c
        for c in (
            _qualification(profile, rule),
            _graduation(profile, rule),
            _experience(profile, rule),
            _age(profile, rule),
        )
        if c is not None
    ] + _unknown_rules(rule)
    outcomes = {c.outcome for c in checks}
    if "fail" in outcomes:
        status = NOT_ELIGIBLE  # a confirmed failure decides, whatever else is open
    elif "review" in outcomes:
        status = NEEDS_REVIEW
    elif "missing" in outcomes:
        status = INCOMPLETE
    else:
        status = ELIGIBLE
    missing = [_MISSING_FIELD[c.rule] for c in checks if c.outcome == "missing"]
    if not checks:
        checks.append(Check("none", "pass", note="This programme has no eligibility rules"))
    return Decision(rule.programme_code, status, checks, missing)


@dataclass(frozen=True)
class ProgrammeInfo:
    code: str
    name: str
    university: str | None
    level: str | None


LEVEL_ORDER = {"certificate": 1, "diploma": 2, "ug": 3, "pg": 4, "executive": 5}


def suggest(
    profile: Profile,
    enquired: ProgrammeInfo | None,
    candidates: list[tuple[ProgrammeInfo, Rule]],
    limit: int = 3,
) -> list[tuple[ProgrammeInfo, Decision]]:
    """Other programmes the student IS eligible for: same university first, then the level
    closest to the one asked about (e.g. 12th pass who asked for an MBA -> BBA). Graduates are
    not offered undergraduate programmes."""
    target = LEVEL_ORDER.get(enquired.level or "", 0) if enquired else 0

    def rank(item):
        info, _ = item
        same_university = bool(
            enquired and info.university and info.university == enquired.university
        )
        level = LEVEL_ORDER.get(info.level or "", 0)
        return (not same_university, abs(target - level) if target else 0, -level, info.code)

    has_degree = (
        QUALIFICATION_RANK.get(profile.qualification or "", 0) >= QUALIFICATION_RANK["graduate"]
    )
    eligible = []
    for info, rule in candidates:
        if enquired and info.code == enquired.code:
            continue
        if has_degree and info.level == "ug":
            continue  # a graduate is not offered a second bachelor's degree
        decision = evaluate(profile, rule)
        if decision.status == ELIGIBLE:
            eligible.append((info, decision))
    return sorted(eligible, key=rank)[:limit]
