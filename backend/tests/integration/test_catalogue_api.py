"""Catalogue management against your real database (everything is rolled back afterwards)."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("pwdlib")

from sqlalchemy import select  # noqa: E402

from app.models import AuditLog, Programme  # noqa: E402
from app.services.catalogue_service import today_in_india  # noqa: E402

pytestmark = pytest.mark.integration

P = "/api/v1/programmes"


@pytest.fixture
def admin_h(auth_headers):
    return auth_headers("admin")


@pytest.fixture
def tag():
    """Unique code prefix, so tests never collide with your real programmes."""
    return f"TST{uuid.uuid4().hex[:6].upper()}"


def create(api_client, headers, code, **fields):
    body = {"code": code, "name": f"Programme {code}", **fields}
    response = api_client.post(P, json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def audit(db_session, entity, entity_id, action=None):
    stmt = select(AuditLog).where(AuditLog.entity == entity, AuditLog.entity_id == str(entity_id))
    if action:
        stmt = stmt.where(AuditLog.action == action)
    return db_session.scalars(stmt.order_by(AuditLog.id)).all()


# --- programmes --------------------------------------------------------------------------
def test_create_edit_deactivate_activate(api_client, admin_h, tag, db_session):
    code = f"{tag}-OMBA"
    created = create(
        api_client,
        admin_h,
        code.lower(),
        level="pg",
        total_fee_inr=160000,
        emi_from_inr=6700,
        aliases=[f"{tag} Online MBA"],
    )
    assert created["code"] == code and created["aliases"] == [f"{tag.lower()} online mba"]
    assert created["current_offers"] == []

    response = api_client.patch(f"{P}/{code}", json={"total_fee_inr": 175000}, headers=admin_h)
    assert response.status_code == 200 and response.json()["total_fee_inr"] == 175000.0
    (row,) = audit(db_session, "programme", code, "update")
    assert row.before == {"total_fee_inr": "160000.00"} and row.after == {"total_fee_inr": "175000"}

    off = api_client.post(f"{P}/{code}/deactivate", headers=admin_h).json()
    assert off["is_active"] is False
    on = api_client.post(f"{P}/{code}/activate", headers=admin_h).json()
    assert on["is_active"] is True
    assert [r.action for r in audit(db_session, "programme", code)] == [
        "create",
        "update",
        "deactivate",
        "activate",
    ]


def test_duplicate_code_is_409(api_client, admin_h, tag):
    create(api_client, admin_h, f"{tag}-A")
    response = api_client.post(P, json={"code": f"{tag}-a", "name": "Again"}, headers=admin_h)
    assert response.status_code == 409


def test_emi_rule_uses_the_saved_total(api_client, admin_h, tag):
    create(api_client, admin_h, f"{tag}-A", total_fee_inr=10000)
    response = api_client.patch(f"{P}/{tag}-A", json={"emi_from_inr": 20000}, headers=admin_h)
    assert response.status_code == 400 and "EMI" in response.json()["error"]["message"]


def test_alias_belongs_to_one_active_programme(api_client, admin_h, tag):
    alias = f"{tag} mba".lower()
    create(api_client, admin_h, f"{tag}-A", aliases=[alias])
    clash = api_client.post(
        P, json={"code": f"{tag}-B", "name": "B", "aliases": [alias.upper()]}, headers=admin_h
    )
    assert clash.status_code == 409
    assert clash.json()["error"]["details"][0]["programme"] == f"{tag}-A"

    # once A is inactive, B may use the alias; then A cannot be activated again
    api_client.post(f"{P}/{tag}-A/deactivate", headers=admin_h)
    create(api_client, admin_h, f"{tag}-B", aliases=[alias])
    assert api_client.post(f"{P}/{tag}-A/activate", headers=admin_h).status_code == 409


def test_new_filters(api_client, admin_h, tag):
    create(api_client, admin_h, f"{tag}-UG", level="ug", mode="online", university="Tag Uni")
    create(api_client, admin_h, f"{tag}-PG", level="pg", mode="campus", university="Other")

    def codes(**params):
        body = api_client.get(P, params={"q": tag, **params}, headers=admin_h).json()
        return [p["code"] for p in body["items"]]

    assert codes(level="ug") == [f"{tag}-UG"]
    assert codes(mode="campus") == [f"{tag}-PG"]
    assert codes(university="tag uni") == [f"{tag}-UG"]


def test_counsellors_read_but_cannot_change(api_client, auth_headers, admin_h, tag):
    create(api_client, admin_h, f"{tag}-A")
    h = auth_headers("counsellor")
    assert api_client.get(f"{P}/{tag}-A", headers=h).status_code == 200
    assert api_client.patch(f"{P}/{tag}-A", json={"name": "X"}, headers=h).status_code == 403


# --- eligibility -------------------------------------------------------------------------
def test_eligibility_create_replace_remove(api_client, admin_h, tag, db_session):
    code = f"{tag}-A"
    create(api_client, admin_h, code)
    url = f"{P}/{code}/eligibility"
    rule = api_client.put(
        url,
        json={
            "min_qualification": "graduate",
            "min_graduation_pct": 50,
            "other_rules": {"stream": ["commerce"]},
        },
        headers=admin_h,
    )
    assert rule.status_code == 200, rule.text
    assert rule.json()["other_rules"] == {"stream": ["commerce"]}

    replaced = api_client.put(url, json={"min_age": 21}, headers=admin_h).json()
    assert replaced["min_qualification"] is None and replaced["min_age"] == 21  # whole rule

    detail = api_client.get(f"{P}/{code}", headers=admin_h).json()
    assert detail["eligibility_rule"]["min_age"] == 21

    assert api_client.delete(url, headers=admin_h).status_code == 204
    assert api_client.get(f"{P}/{code}", headers=admin_h).json()["eligibility_rule"] is None
    actions = [r.action for r in audit(db_session, "programme_eligibility_rule", code)]
    assert actions == ["create", "update", "delete"]


# --- intakes -----------------------------------------------------------------------------
def test_intakes(api_client, admin_h, tag):
    code = f"{tag}-A"
    create(api_client, admin_h, code)
    body = {
        "programme_code": code.lower(),
        "name": "January 2027",
        "starts_on": "2027-01-05",
        "application_deadline": "2026-12-15",
    }
    first = api_client.post("/api/v1/intakes", json=body, headers=admin_h)
    assert first.status_code == 201, first.text
    assert first.json()["programme_code"] == code

    again = api_client.post(
        "/api/v1/intakes", json={**body, "name": "january 2027"}, headers=admin_h
    )
    assert again.status_code == 409

    general_name = f"All programmes {tag}"
    general = {"name": general_name, "starts_on": "2027-07-01"}
    assert api_client.post("/api/v1/intakes", json=general, headers=admin_h).status_code == 201
    assert api_client.post("/api/v1/intakes", json=general, headers=admin_h).status_code == 409

    listed = api_client.get("/api/v1/intakes", params={"programme": code}, headers=admin_h).json()
    names = [i["name"] for i in listed["items"]]
    assert "January 2027" in names and general_name in names
    only = api_client.get(
        "/api/v1/intakes", params={"programme": code, "include_general": False}, headers=admin_h
    ).json()
    assert [i["name"] for i in only["items"]] == ["January 2027"]

    intake_id = first.json()["id"]
    closed = api_client.patch(
        f"/api/v1/intakes/{intake_id}", json={"is_open": False}, headers=admin_h
    )
    assert closed.json()["is_open"] is False
    late = api_client.patch(
        f"/api/v1/intakes/{intake_id}", json={"application_deadline": "2027-03-01"}, headers=admin_h
    )
    assert late.status_code == 400
    unknown = api_client.post(
        "/api/v1/intakes", json={**body, "programme_code": "NO-SUCH"}, headers=admin_h
    )
    assert unknown.status_code == 400


# --- offers ------------------------------------------------------------------------------
def test_offers_and_current_offers(api_client, admin_h, tag):
    code = f"{tag}-A"
    create(api_client, admin_h, code)
    today = today_in_india()
    current = {
        "code": f"{tag.lower()}_now",
        "programme_code": code,
        "title": "Valid now",
        "valid_from": str(today - timedelta(days=1)),
        "valid_to": str(today + timedelta(days=5)),
    }
    expired = {
        "code": f"{tag.lower()}_old",
        "programme_code": code,
        "title": "Expired",
        "valid_to": str(today - timedelta(days=1)),
    }
    for body in (current, expired):
        assert api_client.post("/api/v1/offers", json=body, headers=admin_h).status_code == 201
    assert api_client.post("/api/v1/offers", json=current, headers=admin_h).status_code == 409

    detail = api_client.get(f"{P}/{code}", headers=admin_h).json()
    titles = [o["title"] for o in detail["current_offers"]]
    assert "Valid now" in titles and "Expired" not in titles

    listed = api_client.get(
        "/api/v1/offers",
        params={"programme": code, "current": True, "include_general": False},
        headers=admin_h,
    ).json()
    assert [o["title"] for o in listed["items"]] == ["Valid now"]

    offer_id = listed["items"][0]["id"]
    api_client.patch(f"/api/v1/offers/{offer_id}", json={"is_active": False}, headers=admin_h)
    detail = api_client.get(f"{P}/{code}", headers=admin_h).json()
    assert "Valid now" not in [o["title"] for o in detail["current_offers"]]


# --- CSV import --------------------------------------------------------------------------
def csv_file(tag: str, extra_row: str = "") -> bytes:
    rows = [
        "code,name,level,total_fee_inr,emi_from_inr,aliases,min_qualification,min_graduation_pct",
        f"{tag}-I1,Import One,pg,100000,5000,{tag.lower()} one,graduate,50",
        f'{tag}-I2,Import Two,ug,"1,20,000",,{tag.lower()} two,12th,',
    ]
    if extra_row:
        rows.append(extra_row)
    return ("\n".join(rows) + "\n").encode()


def upload(api_client, headers, content, dry_run=True):
    return api_client.post(
        f"{P}/import",
        params={"dry_run": str(dry_run).lower()},
        files={"file": ("programmes.csv", content, "text/csv")},
        headers=headers,
    )


def test_import_dry_run_saves_nothing(api_client, admin_h, tag, db_session):
    report = upload(api_client, admin_h, csv_file(tag)).json()
    assert report["dry_run"] is True and report["saved"] is False and report["created"] == 2
    assert db_session.get(Programme, f"{tag}-I1") is None


def test_import_creates_then_updates(api_client, admin_h, tag, db_session):
    report = upload(api_client, admin_h, csv_file(tag), dry_run=False).json()
    assert report["saved"] is True and report["created"] == 2, report
    one = api_client.get(f"{P}/{tag}-I1", headers=admin_h).json()
    assert one["eligibility_rule"]["min_graduation_pct"] == 50.0
    assert api_client.get(f"{P}/{tag}-I2", headers=admin_h).json()["total_fee_inr"] == 120000.0

    update = f"code,total_fee_inr\n{tag}-I1,110000\n{tag}-I2,120000\n".encode()
    report = upload(api_client, admin_h, update, dry_run=False).json()
    assert (report["updated"], report["unchanged"]) == (1, 1)
    assert api_client.get(f"{P}/{tag}-I1", headers=admin_h).json()["total_fee_inr"] == 110000.0


def test_import_with_one_bad_row_saves_nothing(api_client, admin_h, tag, db_session):
    content = csv_file(tag, extra_row=f"{tag}-I3,Bad,phd,,,,,")
    report = upload(api_client, admin_h, content, dry_run=False).json()
    assert report["saved"] is False and report["errors"] == 1
    bad = [r for r in report["rows"] if r["outcome"] == "error"][0]
    assert bad["line"] == 4 and "level 'phd'" in bad["errors"][0]
    assert db_session.get(Programme, f"{tag}-I1") is None


def test_import_alias_clash_with_an_existing_programme(api_client, admin_h, tag):
    create(api_client, admin_h, f"{tag}-OLD", aliases=[f"{tag.lower()} one"])
    report = upload(api_client, admin_h, csv_file(tag), dry_run=False).json()
    assert report["saved"] is False
    assert "also used by" in report["rows"][0]["errors"][0]


def test_unreadable_file_is_400(api_client, admin_h):
    response = upload(api_client, admin_h, b"name,level\nX,pg\n")
    assert response.status_code == 400
    assert "code" in response.json()["error"]["message"]
