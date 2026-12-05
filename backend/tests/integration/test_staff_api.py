"""Staff management against your real database (everything is rolled back afterwards)."""

from __future__ import annotations

import uuid

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("pwdlib")

from sqlalchemy import select, update  # noqa: E402

from app.core.errors import ConflictError  # noqa: E402
from app.models import Assignment, AuditLog, Lead, Programme, StaffUser  # noqa: E402
from app.services import staff_service  # noqa: E402

pytestmark = pytest.mark.integration

TEST_PASSWORD = "Blue-River-42!"  # same as tests/integration/conftest.py
NEW_PASSWORD = "Green-Field-77#"
STAFF = "/api/v1/staff"


def unique(prefix: str = "zz") -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}"


@pytest.fixture
def login(api_client):
    def _login(user, password: str = TEST_PASSWORD) -> dict[str, str]:
        response = api_client.post(
            "/api/v1/auth/login", json={"email": user.email, "password": password}
        )
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return _login


@pytest.fixture
def admin(make_staff, login):
    user = make_staff("admin")
    return user, login(user)


@pytest.fixture
def programme(db_session):
    code = unique("TST-").upper()
    db_session.add(Programme(code=code, name="Test programme"))
    db_session.flush()
    return code


def audit_rows(db_session, staff_id, action=None):
    stmt = select(AuditLog).where(
        AuditLog.entity == "staff_user", AuditLog.entity_id == str(staff_id)
    )
    if action:
        stmt = stmt.where(AuditLog.action == action)
    return db_session.scalars(stmt.order_by(AuditLog.id)).all()


def new_counsellor_body(**overrides):
    body = {
        "full_name": "Priya Sharma",
        "email": f"{unique('priya')}@example.com",
        "password": TEST_PASSWORD,
        "phone_e164": "98765 43210",
        "languages": ["en", "HI"],
        "max_open_leads": 30,
    }
    body.update(overrides)
    return body


# --- create ------------------------------------------------------------------------------
def test_admin_creates_a_counsellor_who_can_log_in(api_client, admin, programme, db_session, login):
    admin_user, headers = admin
    body = new_counsellor_body(programme_codes=[programme])
    response = api_client.post(STAFF, json=body, headers=headers)
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["role"] == "counsellor"
    assert created["languages"] == ["en", "hi"]
    assert created["phone_e164"] == "+919876543210"
    assert created["programme_codes"] == [programme]
    assert (created["open_leads"], created["free_capacity"]) == (0, 30)
    assert "password" not in response.text and "hash" not in response.text

    user = db_session.get(StaffUser, uuid.UUID(created["id"]))
    me = api_client.get("/api/v1/auth/me", headers=login(user)).json()
    assert me["email"] == body["email"]

    (row,) = audit_rows(db_session, user.id, "create")
    assert row.actor_id == admin_user.id
    assert row.after["languages"] == ["en", "hi"]
    assert "password" not in str(row.after)


def test_duplicate_email_is_409_case_insensitive(api_client, admin, make_staff):
    _, headers = admin
    existing = make_staff("counsellor")
    body = new_counsellor_body(email=existing.email.upper())
    response = api_client.post(STAFF, json=body, headers=headers)
    assert response.status_code == 409


def test_unknown_programme_is_400_naming_it(api_client, admin):
    _, headers = admin
    response = api_client.post(
        STAFF, json=new_counsellor_body(programme_codes=["NO-SUCH-PROG"]), headers=headers
    )
    assert response.status_code == 400
    error = response.json()["error"]
    assert "NO-SUCH-PROG" in error["message"]
    assert error["details"][0]["unknown"] == ["NO-SUCH-PROG"]


def test_weak_initial_password_is_refused(api_client, admin):
    _, headers = admin
    response = api_client.post(STAFF, json=new_counsellor_body(password="short"), headers=headers)
    assert response.status_code == 400
    assert response.json()["error"]["details"]


# --- read and filter ---------------------------------------------------------------------
def test_list_filters_and_workload(api_client, admin, make_staff, programme, db_session):
    _, headers = admin
    tag = unique("Filter ")
    hindi = make_staff(
        "counsellor", full_name=f"{tag} A", languages=["en", "hi"], programme_codes=[programme]
    )
    marathi = make_staff("counsellor", full_name=f"{tag} B", languages=["mr"], is_available=False)
    manager = make_staff("manager", full_name=f"{tag} C")

    lead = Lead(full_name="Workload test lead")
    db_session.add(lead)
    db_session.flush()
    db_session.add(Assignment(lead_id=lead.id, staff_id=hindi.id))
    db_session.flush()

    def names(**params):
        response = api_client.get(STAFF, params={"q": tag, **params}, headers=headers)
        assert response.status_code == 200, response.text
        return {item["full_name"] for item in response.json()["items"]}

    assert names() == {hindi.full_name, marathi.full_name, manager.full_name}
    assert names(role="counsellor") == {hindi.full_name, marathi.full_name}
    assert names(language="hi") == {hindi.full_name}
    assert names(available="false") == {marathi.full_name}
    # handles the programme, or handles all programmes (empty list)
    assert names(programme=programme) == {hindi.full_name, marathi.full_name, manager.full_name}
    assert names(programme="OTHER-PROG") == {marathi.full_name, manager.full_name}

    detail = api_client.get(f"{STAFF}/{hindi.id}", headers=headers).json()
    assert (detail["open_leads"], detail["free_capacity"]) == (1, 39)


def test_manager_can_read_but_counsellor_cannot(api_client, make_staff, login):
    manager = make_staff("manager")
    counsellor = make_staff("counsellor")
    assert api_client.get(STAFF, headers=login(manager)).status_code == 200
    assert api_client.get(f"{STAFF}/{counsellor.id}", headers=login(manager)).status_code == 200
    assert api_client.get(STAFF, headers=login(counsellor)).status_code == 403


def test_unknown_staff_id_is_404(api_client, admin):
    _, headers = admin
    assert api_client.get(f"{STAFF}/{uuid.uuid4()}", headers=headers).status_code == 404


# --- update ------------------------------------------------------------------------------
def test_patch_changes_only_given_fields_and_audits_them(
    api_client, admin, make_staff, programme, db_session
):
    _, headers = admin
    user = make_staff("counsellor")
    response = api_client.patch(
        f"{STAFF}/{user.id}",
        json={"languages": ["hi", "mr"], "programme_codes": [programme], "max_open_leads": 25},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["languages"] == ["hi", "mr"] and body["max_open_leads"] == 25
    assert body["full_name"] == user.full_name  # untouched

    (row,) = audit_rows(db_session, user.id, "update")
    assert row.before == {"languages": ["en"], "programme_codes": [], "max_open_leads": 40}
    assert row.after == {
        "languages": ["hi", "mr"],
        "programme_codes": [programme],
        "max_open_leads": 25,
    }

    # the same values again: nothing changes, no new audit row
    api_client.patch(f"{STAFF}/{user.id}", json={"max_open_leads": 25}, headers=headers)
    assert len(audit_rows(db_session, user.id, "update")) == 1


def test_phone_and_crm_id_can_be_cleared(api_client, admin, make_staff):
    _, headers = admin
    user = make_staff("counsellor", phone_e164="+919876543210", crm_user_id="CRM-1")
    body = api_client.patch(
        f"{STAFF}/{user.id}", json={"phone_e164": None, "crm_user_id": None}, headers=headers
    ).json()
    assert body["phone_e164"] is None and body["crm_user_id"] is None


def test_email_change_to_a_used_email_is_409(api_client, admin, make_staff):
    _, headers = admin
    a, b = make_staff("counsellor"), make_staff("counsellor")
    response = api_client.patch(f"{STAFF}/{a.id}", json={"email": b.email}, headers=headers)
    assert response.status_code == 409


def test_role_change_takes_effect_at_once(api_client, admin, make_staff, login):
    _, headers = admin
    other_admin = make_staff("admin")
    their_headers = login(other_admin)
    assert api_client.get(STAFF, headers=their_headers).status_code == 200

    response = api_client.patch(
        f"{STAFF}/{other_admin.id}", json={"role": "counsellor"}, headers=headers
    )
    assert response.status_code == 200
    assert api_client.get(STAFF, headers=their_headers).status_code == 403


def test_nobody_changes_their_own_role(api_client, admin):
    admin_user, headers = admin
    response = api_client.patch(
        f"{STAFF}/{admin_user.id}", json={"role": "counsellor"}, headers=headers
    )
    assert response.status_code == 400


# --- deactivate / activate ---------------------------------------------------------------
def test_deactivate_logs_out_and_reactivation_needs_a_new_login(
    api_client, admin, make_staff, login, db_session
):
    _, headers = admin
    user = make_staff("counsellor")
    old_headers = login(user)
    lead = Lead(full_name="Open lead")
    db_session.add(lead)
    db_session.flush()
    db_session.add(Assignment(lead_id=lead.id, staff_id=user.id))
    db_session.flush()

    response = api_client.post(f"{STAFF}/{user.id}/deactivate", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["leads_to_reassign"] == 1
    assert body["staff"]["is_active"] is False and body["staff"]["is_available"] is False
    assert api_client.get("/api/v1/auth/me", headers=old_headers).status_code == 401
    assert len(audit_rows(db_session, user.id, "deactivate")) == 1

    # deactivating again changes nothing
    api_client.post(f"{STAFF}/{user.id}/deactivate", headers=headers)
    assert len(audit_rows(db_session, user.id, "deactivate")) == 1

    response = api_client.post(f"{STAFF}/{user.id}/activate", headers=headers)
    assert response.json()["is_active"] is True
    assert response.json()["is_available"] is False  # they switch it on themselves
    assert api_client.get("/api/v1/auth/me", headers=old_headers).status_code == 401
    assert api_client.get("/api/v1/auth/me", headers=login(user)).status_code == 200


def test_nobody_deactivates_themselves(api_client, admin):
    admin_user, headers = admin
    response = api_client.post(f"{STAFF}/{admin_user.id}/deactivate", headers=headers)
    assert response.status_code == 400


def test_last_active_admin_is_protected(db_session, make_staff):
    """Through the API an admin always remains (you cannot act on yourself); this checks the
    rule itself, e.g. for scripts: with only one active admin left, it cannot be removed."""
    last_admin = make_staff("admin")
    actor = make_staff("manager")
    db_session.execute(
        update(StaffUser)
        .where(StaffUser.role == "admin", StaffUser.id != last_admin.id)
        .values(is_active=False)
    )  # rolled back after the test
    with pytest.raises(ConflictError):
        staff_service.deactivate_staff(db_session, last_admin, actor)
    with pytest.raises(ConflictError):
        staff_service.update_staff(db_session, last_admin, {"role": "manager"}, actor)


# --- availability ------------------------------------------------------------------------
def test_counsellor_sets_own_availability(api_client, make_staff, login, db_session):
    user = make_staff("counsellor")
    headers = login(user)
    response = api_client.put(
        f"{STAFF}/me/availability", json={"is_available": False}, headers=headers
    )
    assert response.status_code == 200
    assert response.json()["is_available"] is False
    assert len(audit_rows(db_session, user.id, "availability")) == 1


def test_manager_sets_someone_elses_availability(api_client, make_staff, login):
    manager, user = make_staff("manager"), make_staff("counsellor")
    response = api_client.put(
        f"{STAFF}/{user.id}/availability", json={"is_available": False}, headers=login(manager)
    )
    assert response.status_code == 200 and response.json()["is_available"] is False


def test_inactive_person_cannot_be_put_on_shift(api_client, admin, make_staff):
    _, headers = admin
    user = make_staff("counsellor", is_active=False, is_available=False)
    response = api_client.put(
        f"{STAFF}/{user.id}/availability", json={"is_available": True}, headers=headers
    )
    assert response.status_code == 400


# --- reset password ----------------------------------------------------------------------
def test_reset_password_unlocks_and_logs_out(api_client, admin, make_staff, login, db_session):
    _, headers = admin
    user = make_staff("counsellor")
    old_headers = login(user)
    response = api_client.post(
        f"{STAFF}/{user.id}/reset-password", json={"new_password": NEW_PASSWORD}, headers=headers
    )
    assert response.status_code == 200, response.text
    assert api_client.get("/api/v1/auth/me", headers=old_headers).status_code == 401
    assert api_client.get("/api/v1/auth/me", headers=login(user, NEW_PASSWORD)).status_code == 200


def test_reset_password_applies_the_rules(api_client, admin, make_staff):
    _, headers = admin
    user = make_staff("counsellor")
    response = api_client.post(
        f"{STAFF}/{user.id}/reset-password", json={"new_password": "short"}, headers=headers
    )
    assert response.status_code == 400
