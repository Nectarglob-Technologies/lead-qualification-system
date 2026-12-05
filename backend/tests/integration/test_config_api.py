"""Steps 8-10 against your real database and its seed data (everything is rolled back).

The "done when" checks from the roadmap:
  Step 8  - a question can be added in Hindi; points can be edited
  Step 9  - v2 is created, activated and rolled back to v1, each step in the audit log
  Step 10 - the default 7-day cadence and a draft campaign can be viewed and edited
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("pwdlib")

from sqlalchemy import select  # noqa: E402

from app.models import AuditLog, DataPoint, ScoringConfig  # noqa: E402

pytestmark = pytest.mark.integration
V = "/api/v1"


@pytest.fixture
def h(auth_headers):
    return auth_headers("admin")


def point_id(db_session, code: str) -> int:
    return db_session.scalars(select(DataPoint.id).where(DataPoint.code == code)).one()


def actions(db_session, entity: str, entity_id) -> list[str]:
    stmt = (
        select(AuditLog.action)
        .where(AuditLog.entity == entity, AuditLog.entity_id == str(entity_id))
        .order_by(AuditLog.id)
    )
    return list(db_session.scalars(stmt))


# ===========================================================================================
# Step 8: qualification setup
# ===========================================================================================
def test_seed_setup_is_consistent(api_client, h):
    body = api_client.get(f"{V}/qualification/check", headers=h).json()
    assert body["ok"] is True, body["problems"]
    assert body["dimension_totals"] == {
        "budget": 100.0,
        "authority": 100.0,
        "need": 100.0,
        "timeline": 100.0,
    }


def test_add_a_hindi_question(api_client, h, db_session):
    pid = point_id(db_session, "decision_maker_reachable")
    url = f"{V}/qualification/data-points/{pid}/questions"
    body = {
        "language": "HI",
        "question_text": "Kya decision lene wale call par aa sakte hain?",
        "quick_replies": ["Haan", "Baad mein", "Nahi"],
    }
    response = api_client.post(url, json=body, headers=h)
    assert response.status_code == 201, response.text
    assert response.json()["language"] == "hi"
    assert api_client.post(url, json=body, headers=h).status_code == 409  # same language+channel

    detail = api_client.get(f"{V}/qualification/data-points/{pid}", headers=h).json()
    assert any(q["language"] == "hi" for q in detail["questions"])
    assert actions(db_session, "question", response.json()["id"]) == ["create"]


def test_edit_answer_points(api_client, h, db_session):
    pid = point_id(db_session, "fee_fit")
    point = api_client.get(f"{V}/qualification/data-points/{pid}", headers=h).json()
    emi = next(o for o in point["answer_options"] if o["code"] == "emi")
    url = f"{V}/qualification/options/{emi['id']}"

    response = api_client.patch(url, json={"points": 65}, headers=h)
    assert response.status_code == 200 and response.json()["points"] == 65.0
    assert api_client.patch(url, json={"points": 71}, headers=h).status_code == 400  # max is 70
    assert actions(db_session, "answer_option", emi["id"]) == ["update"]


def test_points_rules(api_client, h, db_session):
    fee_fit = point_id(db_session, "fee_fit")
    # cannot lower max points below an option's points (full_fee = 70)
    low = api_client.patch(
        f"{V}/qualification/data-points/{fee_fit}", json={"max_points": 50}, headers=h
    )
    assert low.status_code == 400 and "full_fee" in low.json()["error"]["message"]
    # eligibility data points carry no points
    elig = point_id(db_session, "graduation_pct")
    bad = api_client.patch(
        f"{V}/qualification/data-points/{elig}", json={"max_points": 10}, headers=h
    )
    assert bad.status_code == 400


def test_new_data_point_with_options(api_client, h, db_session):
    code = f"dp_{uuid.uuid4().hex[:6]}"
    created = api_client.post(
        f"{V}/qualification/data-points",
        headers=h,
        json={
            "code": code,
            "label": "Test point",
            "dimension": "need",
            "value_type": "choice",
            "max_points": 20,
        },
    )
    assert created.status_code == 201, created.text
    pid = created.json()["id"]
    option = api_client.post(
        f"{V}/qualification/data-points/{pid}/options",
        headers=h,
        json={"code": "yes", "label": "Yes", "points": 20},
    )
    assert option.status_code == 201
    again = api_client.post(
        f"{V}/qualification/data-points/{pid}/options",
        headers=h,
        json={"code": "yes", "label": "Again"},
    )
    assert again.status_code == 409
    # need now adds up to 120: the check reports it
    check = api_client.get(f"{V}/qualification/check", headers=h).json()
    assert check["ok"] is False and any("need" in p for p in check["problems"])


def test_programme_difference(api_client, h, db_session):
    funding = point_id(db_session, "funding_source")
    code = "NVU-OMBA"
    url = f"{V}/qualification/programmes/{code}/data-points/{funding}"
    params = {"programme": code}
    before = api_client.get(f"{V}/qualification/check", params=params, headers=h).json()
    response = api_client.put(url, json={"is_excluded": True}, headers=h)
    if response.status_code == 404:
        pytest.skip("sample programme NVU-OMBA is not in this database")
    assert response.status_code == 200, response.text
    effective = api_client.get(f"{V}/qualification/programmes/{code}", headers=h).json()
    row = next(r for r in effective if r["code"] == "funding_source")
    assert row["is_excluded"] and row["has_override"]
    # excluding funding_source takes its points out of its dimension for this programme only
    dimension, points = row["dimension"], Decimal(str(row["max_points"]))
    check = api_client.get(f"{V}/qualification/check", params=params, headers=h).json()
    total = Decimal(str(check["dimension_totals"][dimension]))
    assert total == Decimal(str(before["dimension_totals"][dimension])) - points
    if points and total != 100:
        assert check["ok"] is False
        assert any(dimension in p and str(total.normalize()) in p for p in check["problems"])
    assert api_client.delete(url, headers=h).status_code == 204
    after = api_client.get(f"{V}/qualification/check", params=params, headers=h).json()
    assert after["dimension_totals"] == before["dimension_totals"]
    assert after["ok"] == before["ok"]


# ===========================================================================================
# Step 9: scoring versions
# ===========================================================================================
def default_active(api_client, h) -> dict:
    return api_client.get(f"{V}/scoring/configs/active", headers=h).json()


def test_v2_created_activated_and_rolled_back(api_client, h, db_session):
    v1 = default_active(api_client, h)
    draft = api_client.post(f"{V}/scoring/configs", json={"copy_from": v1["id"]}, headers=h)
    assert draft.status_code == 201, draft.text
    v2 = draft.json()
    assert v2["status"] == "draft" and v2["version_label"] != v1["version_label"]
    assert len(v2["engagement_rules"]) == len(v1["engagement_rules"])  # rules copied

    weights = {
        "weight_budget": 0.30,
        "weight_authority": 0.15,
        "weight_need": 0.30,
        "weight_timeline": 0.25,
    }
    edited = api_client.patch(f"{V}/scoring/configs/{v2['id']}", json=weights, headers=h)
    assert edited.status_code == 200 and edited.json()["weight_budget"] == 0.3

    activated = api_client.post(f"{V}/scoring/configs/{v2['id']}/activate", headers=h)
    assert activated.status_code == 200, activated.text
    assert default_active(api_client, h)["id"] == v2["id"]
    assert db_session.get(ScoringConfig, v1["id"]).status == "retired"

    rolled = api_client.post(f"{V}/scoring/rollback", json={}, headers=h)
    assert rolled.status_code == 200, rolled.text
    assert default_active(api_client, h)["id"] == v1["id"]
    assert db_session.get(ScoringConfig, v2["id"]).status == "retired"

    assert actions(db_session, "scoring_config", v2["id"]) == [
        "create",
        "update",
        "activate",
        "retire",
    ]
    assert actions(db_session, "scoring_config", v1["id"])[-2:] == ["retire", "rollback"]


def test_active_and_retired_versions_are_frozen(api_client, h):
    v1 = default_active(api_client, h)
    response = api_client.patch(f"{V}/scoring/configs/{v1['id']}", json={"notes": "x"}, headers=h)
    assert response.status_code == 409
    rule = v1["engagement_rules"][0]
    response = api_client.delete(
        f"{V}/scoring/configs/{v1['id']}/engagement-rules/{rule['id']}", headers=h
    )
    assert response.status_code == 409


def test_weights_must_add_up(api_client, h):
    v1 = default_active(api_client, h)
    draft = api_client.post(f"{V}/scoring/configs", json={"copy_from": v1["id"]}, headers=h).json()
    response = api_client.patch(
        f"{V}/scoring/configs/{draft['id']}", json={"weight_need": 0.5}, headers=h
    )
    assert response.status_code == 400 and "100%" in response.json()["error"]["message"]


def test_draft_rules(api_client, h, db_session):
    v1 = default_active(api_client, h)
    draft = api_client.post(f"{V}/scoring/configs", json={"copy_from": v1["id"]}, headers=h).json()
    base = f"{V}/scoring/configs/{draft['id']}"
    rule = api_client.post(
        f"{base}/engagement-rules",
        headers=h,
        json={
            "code": "clicked_link",
            "description": "Clicked a link",
            "condition": {"metric": "link_clicks", "op": "gte", "value": 1},
            "points": 3,
        },
    )
    assert rule.status_code == 201, rule.text
    bad = api_client.post(
        f"{base}/engagement-rules",
        headers=h,
        json={
            "code": "broken",
            "description": "Broken",
            "condition": {"metric": "x1", "op": "like", "value": 1},
            "points": 3,
        },
    )
    assert bad.status_code == 400 and "op" in bad.json()["error"]["message"]
    close_with_tier = api_client.post(
        f"{base}/override-rules",
        headers=h,
        json={
            "code": "spam",
            "description": "Spam",
            "condition": {"field": "spam", "op": "eq", "value": True},
            "effect": "close",
            "tier": "cold",
        },
    )
    assert close_with_tier.status_code == 400
    assert (
        api_client.delete(f"{base}/engagement-rules/{rule.json()['id']}", headers=h).status_code
        == 204
    )
    assert api_client.post(f"{base}/validate", headers=h).json()["ok"] is True
    assert api_client.delete(base, headers=h).status_code == 204  # unused draft


def test_activation_needs_a_consistent_setup(api_client, h, db_session):
    funding = point_id(db_session, "funding_source")
    url = f"{V}/qualification/data-points/{funding}"
    api_client.patch(url, json={"is_active": False}, headers=h)  # budget now adds up to 70
    v1 = default_active(api_client, h)
    draft = api_client.post(f"{V}/scoring/configs", json={"copy_from": v1["id"]}, headers=h).json()
    response = api_client.post(f"{V}/scoring/configs/{draft['id']}/activate", headers=h)
    assert response.status_code == 400
    assert "budget" in response.json()["error"]["message"]


# ===========================================================================================
# Step 10: templates, cadences, campaigns
# ===========================================================================================
def default_cadence(api_client, h) -> dict:
    cadences = api_client.get(f"{V}/cadences", headers=h).json()
    return next(c for c in cadences if c["is_default"])


def test_default_cadence_can_be_viewed_and_edited(api_client, h, db_session):
    cadence = default_cadence(api_client, h)
    assert [s["day_offset"] for s in cadence["steps"]] == [0, 1, 2, 5, 7]
    # the template's approval status is shown; its value depends on your data (draft in a new
    # database, approved once you have approved it)
    assert cadence["steps"][0]["template_languages"].get("en") in {
        "draft",
        "submitted",
        "approved",
        "rejected",
    }

    url = f"{V}/cadences/{cadence['id']}"
    edited = api_client.patch(url, json={"description": "Edited in a test"}, headers=h)
    assert edited.status_code == 200 and edited.json()["description"] == "Edited in a test"

    steps = [
        {
            k: s[k]
            for k in (
                "day_offset",
                "channel",
                "template_code",
                "window_start",
                "window_end",
                "max_attempts",
                "retry_gap_minutes",
                "condition",
            )
        }
        for s in cadence["steps"]
    ]
    steps[4]["day_offset"] = 6
    replaced = api_client.put(f"{url}/steps", json={"steps": steps}, headers=h)
    if replaced.status_code == 409:
        pytest.skip("messages were already sent with the default cadence in this database")
    assert replaced.status_code == 200, replaced.text
    assert [s["day_offset"] for s in replaced.json()["steps"]] == [0, 1, 2, 5, 6]
    assert actions(db_session, "cadence", cadence["id"]) == ["update", "replace_steps"]


def test_step_rules(api_client, h):
    cadence = api_client.post(
        f"{V}/cadences", json={"name": f"Test {uuid.uuid4().hex[:6]}"}, headers=h
    ).json()
    url = f"{V}/cadences/{cadence['id']}/steps"
    bad = [
        {"day_offset": 2, "channel": "whatsapp", "template_code": "reconnect_d0"},
        {
            "day_offset": 1,
            "channel": "sms",
            "template_code": "reconnect_d0",  # wrong channel
            "window_start": "08:00",
            "window_end": "22:00",
        },
    ]
    response = api_client.put(url, json={"steps": bad}, headers=h)
    assert response.status_code == 400
    details = " | ".join(response.json()["error"]["details"])
    for part in ("before the previous", "09:00-21:00", "no active sms template"):
        assert part in details
    ok = [
        {
            "day_offset": 0,
            "channel": "whatsapp",
            "template_code": "reconnect_d0",
            "window_start": "11:00",
            "window_end": "20:00",
        }
    ]
    assert api_client.put(url, json={"steps": ok}, headers=h).status_code == 200
    assert api_client.post(f"{V}/cadences/{cadence['id']}/make-default", headers=h).json()[
        "is_default"
    ]
    assert default_cadence(api_client, h)["id"] == cadence["id"]  # only one default


def test_draft_campaign_can_be_viewed_and_edited(api_client, h, db_session):
    name = f"Test campaign {uuid.uuid4().hex[:6]}"
    created = api_client.post(f"{V}/campaigns", json={"name": name}, headers=h)
    assert created.status_code == 201, created.text
    campaign = created.json()
    assert campaign["status"] == "draft"
    assert campaign["cadence_id"] == default_cadence(api_client, h)["id"]

    url = f"{V}/campaigns/{campaign['id']}"
    edited = api_client.patch(
        url,
        json={
            "is_pilot": True,
            "control_group_pct": 10,
            "segment_filter": {"course_enquired": ["mba"]},
        },
        headers=h,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["control_group_pct"] == 10.0
    assert api_client.get(url, headers=h).json()["segment_filter"] == {"course_enquired": ["mba"]}

    no_pilot = api_client.patch(url, json={"is_pilot": False}, headers=h)
    assert no_pilot.status_code == 400  # control group needs a pilot
    assert api_client.post(f"{V}/campaigns", json={"name": name}, headers=h).status_code == 409
    assert api_client.delete(url, headers=h).status_code == 204
    assert actions(db_session, "campaign", campaign["id"]) == ["create", "update", "delete"]


def test_template_approval_flow(api_client, h):
    code = f"test_{uuid.uuid4().hex[:6]}"
    body = {
        "code": code,
        "channel": "whatsapp",
        "language": "hi",
        "body": "Namaste {{first_name}}, {{programme}} ka naya batch shuru ho raha hai.",
    }
    created = api_client.post(f"{V}/templates", json=body, headers=h)
    assert created.status_code == 201, created.text
    template = created.json()
    assert (
        template["variables"] == ["first_name", "programme"]
        and template["approval_status"] == "draft"
    )
    url = f"{V}/templates/{template['id']}"

    typo = api_client.post(
        f"{V}/templates", headers=h, json={**body, "language": "en", "body": "Hi {{frist_name}}"}
    )
    assert typo.status_code == 400 and "frist_name" in typo.json()["error"]["message"]
    # placeholders LQA can't fill when it sends are refused when saving (Part 4 fix)
    unfillable = api_client.post(
        f"{V}/templates", headers=h, json={**body, "language": "en", "body": "Hi {{course}}"}
    )
    assert (
        unfillable.status_code == 400 and "{{programme}}" in unfillable.json()["error"]["message"]
    )
    email_body = {
        "code": code,
        "channel": "email",
        "language": "en",
        "subject": "{{first_name}}, your options",
        "body": "Hi {{first_name}},\n\n{{chat_link}}\n\nRegards",
    }
    email = api_client.post(f"{V}/templates", headers=h, json=email_body)
    assert email.status_code == 201, email.text
    assert email.json()["variables"] == ["first_name", "chat_link"]

    assert api_client.post(f"{url}/approve", headers=h).status_code == 409  # not submitted yet
    assert api_client.post(f"{url}/submit", headers=h).json()["approval_status"] == "submitted"
    no_name = api_client.post(f"{url}/approve", headers=h)
    assert no_name.status_code == 400  # WhatsApp needs the provider template name
    approved = api_client.post(
        f"{url}/approve", json={"provider_template_name": "yp_test_hi"}, headers=h
    )
    assert approved.json()["approval_status"] == "approved"

    changed = api_client.patch(url, json={"body": "Namaste {{first_name}}!"}, headers=h).json()
    assert changed["approval_status"] == "draft" and changed["variables"] == ["first_name"]
