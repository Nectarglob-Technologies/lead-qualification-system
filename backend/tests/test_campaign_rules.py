"""Step 22: campaign rules without a database (segment keys, control group, India-time steps)."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, time

from app.services import campaign_rules as R


@dataclass
class Step:
    day_offset: int = 0
    window_start: time = time(10, 0)
    window_end: time = time(19, 0)


def ist(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=R.IST)


def test_segment_problems_name_what_is_wrong():
    assert R.segment_problems({"programme_code": ["NVU-OMBA"], "min_priority": 40}) == []
    problems = R.segment_problems(
        {"colour": "blue", "min_priority": "high", "status": ["closed"], "first_channel": "sms"}
    )
    text = " ".join(problems)
    assert "unknown segment keys: colour" in text
    assert "min_priority must be a whole number" in text
    assert "status 'closed' can't be used" in text
    assert "first_channel must be whatsapp or email" in text


def test_as_list_accepts_one_value_or_a_list():
    assert R.as_list("facebook") == ["facebook"]
    assert R.as_list([" a ", "", "b"]) == ["a", "b"]
    assert R.as_list(None) == []


def test_control_group_is_stable_and_close_to_the_percentage():
    lead = uuid.uuid4()
    assert R.in_control_group(1, lead, 10) == R.in_control_group(1, lead, 10)
    assert R.in_control_group(1, lead, 0) is False
    hits = sum(R.in_control_group(5, uuid.uuid4(), 10) for _ in range(5000))
    assert 380 < hits < 620  # about 10 %
    assert all(R.in_control_group(5, uuid.uuid4(), 100) for _ in range(50))


def test_step_now_inside_the_hours_runs_now():
    now = ist(2026, 11, 27, 12, 30).astimezone(UTC)
    assert R.step_time(now, Step(0), now=now) == now


def test_step_before_or_after_the_hours_moves_to_the_next_opening():
    early = ist(2026, 11, 27, 7, 0).astimezone(UTC)
    assert R.step_time(early, Step(0), now=early) == ist(2026, 11, 27, 10, 0).astimezone(UTC)
    late = ist(2026, 11, 27, 20, 15).astimezone(UTC)
    assert R.step_time(late, Step(0), now=late) == ist(2026, 11, 28, 10, 0).astimezone(UTC)


def test_day_offset_counts_from_the_enrolment_day_in_india_time():
    enrolled = ist(2026, 11, 27, 23, 30).astimezone(UTC)  # still the 27th in India
    due = R.step_time(enrolled, Step(2), now=enrolled)
    assert due == ist(2026, 11, 29, 10, 0).astimezone(UTC)


def test_in_window():
    step = Step(0, time(10, 0), time(19, 0))
    assert R.in_window(ist(2026, 11, 27, 10, 0).astimezone(UTC), step)
    assert not R.in_window(ist(2026, 11, 27, 19, 0).astimezone(UTC), step)
    assert not R.in_window(ist(2026, 11, 27, 9, 59).astimezone(UTC), step)


def test_status_names_match_the_lead_status_enum():
    import pytest

    pytest.importorskip("sqlalchemy")
    from app.models.enums import LeadStatus

    assert set(R.ALL_STATUSES) == {str(s) for s in LeadStatus}
