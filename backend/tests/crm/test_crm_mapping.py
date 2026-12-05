"""Dataverse values <-> the text the Phase 3 import reads."""

from app.integrations.crm.dataverse import mapping as M
from app.integrations.crm.dataverse import schema as S

F = M.FORMATTED


def test_row_becomes_csv_like_text():
    row = {
        "yp_name": "Priya Sharma",
        "yp_leadnumber": "DV-1001",
        "yp_mobile": "98201 45678",
        "yp_email": "priya@gmail.com",
        "yp_enquirydate": "2026-09-20",
        "yp_consent": True,
        "yp_whatsappoptin": False,
        "yp_donotcontact": None,
        "yp_dnd": None,
        "yp_lastcalldate": "2026-09-25",
        "yp_remarks": "  call after Diwali ",
        "yp_aiscore": 82,
        "yp_testdata": True,
    }
    fields = M.row_fields(row, "yp", S.ENQUIRY)
    assert fields == {
        "full_name": "Priya Sharma",
        "crm_lead_id": "DV-1001",
        "phone": "98201 45678",
        "email": "priya@gmail.com",
        "enquiry_date": "2026-09-20",
        "consent": "yes",
        "whatsapp_optin": "no",
        "last_disposition_date": "2026-09-25",
        "notes": "call after Diwali",
    }  # agent columns (aiscore) are not lead data


def test_opt_out_when_either_flag_is_yes():
    for dnc, dnd, expected in [
        (True, False, "yes"),
        (False, True, "yes"),
        (False, False, "no"),
        (None, None, None),
    ]:
        fields = M.row_fields({"yp_donotcontact": dnc, "yp_dnd": dnd}, "yp", S.ENQUIRY)
        assert fields.get("opt_out") == expected


def test_activity_time_becomes_the_india_date():
    row = {"yp_occurredon": "2026-09-24T18:30:00Z", "yp_disposition": "RNR"}
    fields = M.row_fields(row, "yp", S.ACTIVITY)
    assert fields == {"last_disposition_date": "2026-09-25", "last_disposition": "RNR"}


def test_counsellor_name_from_the_lookup():
    row = {"_yp_assignedcounsellor_value": "id1", f"_yp_assignedcounsellor_value{F}": "Anjali"}
    assert M.row_fields(row, "yp", S.ENQUIRY)["counsellor_name"] == "Anjali"
    row["yp_counsellorname"] = "Typed Name"
    assert M.row_fields(row, "yp", S.ENQUIRY)["counsellor_name"] == "Typed Name"


def test_another_prefix():
    assert M.row_fields({"abc_mobile": "9820145678"}, "abc", S.ENQUIRY) == {"phone": "9820145678"}


def test_sample_text_to_dataverse_values():
    payload, warnings = M.to_dataverse(
        {
            "full_name": "Rahul",
            "phone": "+91 98290 11111",
            "enquiry_date": "21/03/2026",
            "consent": "Yes",
            "opt_out": "No",
            "next_callback": "not a date",
            "city": "x" * 150,
        },
        "yp",
        S.ENQUIRY,
    )
    assert payload["yp_name"] == "Rahul" and payload["yp_mobile"] == "+91 98290 11111"
    assert payload["yp_enquirydate"] == "2026-03-21"
    assert payload["yp_consent"] is True and payload["yp_dnd"] is False
    assert "yp_donotcontact" not in payload  # the sample DND column fills yp_dnd only
    assert len(payload["yp_city"]) == 100
    assert "yp_nextfollowup" not in payload
    assert any("next_callback" in w for w in warnings) and any("city" in w for w in warnings)


def test_activity_date_is_stored_at_10am_india_time():
    payload, _ = M.to_dataverse({"last_disposition_date": "25/09/2026"}, "yp", S.ACTIVITY)
    assert payload["yp_occurredon"] == "2026-09-25T04:30:00Z"
    assert M.row_fields(payload, "yp", S.ACTIVITY)["last_disposition_date"] == "2026-09-25"


def test_timestamps():
    assert M.parse_timestamp("2026-11-21T05:00:00Z").isoformat() == "2026-11-21T05:00:00+00:00"
    assert M.parse_timestamp("rubbish") is None and M.parse_timestamp(None) is None


def test_every_mapped_field_exists_in_the_import():
    from app.services.lead_rules import LEAD_FIELDS

    for table in S.TABLES:
        for column in table.all_columns():
            assert column.field is None or column.field in LEAD_FIELDS, column
