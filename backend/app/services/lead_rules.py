"""Phase 3 settings (Steps 11-14), kept in one reviewed file. Values are from the agreed
walkthrough ("Detailed walkthrough", sections 1 and 6). Admin screens for them come later.

Change a value here, run the tests, and re-process leads (POST /api/v1/leads/process).
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Step 11: which file headers mean which lead field (compared lowercase, letters/digits only)
# ---------------------------------------------------------------------------
LEAD_FIELDS = {
    "crm_lead_id": "Id of the lead in the CRM",
    "full_name": "Full name",
    "first_name": "First name",
    "last_name": "Last name (joined to the first name)",
    "phone": "Mobile / phone",
    "alt_phone": "Second phone",
    "email": "Email",
    "city": "City",
    "state": "State",
    "preferred_language": "Language",
    "lead_source": "Where the lead came from (facebook, website ...)",
    "source_campaign": "Ad or campaign name",
    "enquiry_date": "Enquiry date",
    "course_enquired": "Course the student asked about (free text)",
    "crm_status": "Lead status in the CRM (e.g. Enrolled, In progress)",
    "last_disposition": "Last call outcome",
    "last_disposition_date": "Date of the last call",
    "counsellor_name": "Counsellor",
    "notes": "Counsellor notes",
    "next_callback": "Next callback date",
    "consent": "General consent to be contacted (yes/no)",
    "whatsapp_optin": "WhatsApp opt-in (yes/no)",
    "opt_out": "Asked not to be contacted / DND (yes/no)",
}
HEADER_SYNONYMS = {
    "crm_lead_id": ["leadid", "crmid", "crmleadid", "id", "leadno", "leadnumber", "enquiryid"],
    "full_name": ["name", "fullname", "studentname", "leadname", "candidatename", "customername"],
    "first_name": ["firstname", "fname", "givenname"],
    "last_name": ["lastname", "lname", "surname"],
    "phone": [
        "phone",
        "mobile",
        "mobileno",
        "mobilenumber",
        "phoneno",
        "phonenumber",
        "contact",
        "contactno",
        "contactnumber",
        "whatsapp",
        "whatsappno",
        "cell",
    ],
    "alt_phone": [
        "altphone",
        "alternatephone",
        "alternatenumber",
        "phone2",
        "mobile2",
        "altmobile",
    ],
    "email": ["email", "emailid", "emailaddress", "mail"],
    "city": ["city", "town", "location"],
    "state": ["state", "region"],
    "preferred_language": ["language", "preferredlanguage", "lang"],
    "lead_source": ["source", "leadsource", "channel", "medium", "origin"],
    "source_campaign": ["campaign", "sourcecampaign", "adname", "campaignname", "utmcampaign"],
    "enquiry_date": [
        "enquirydate",
        "inquirydate",
        "createdon",
        "createddate",
        "leaddate",
        "date",
        "createdat",
        "submittedon",
    ],
    "course_enquired": [
        "course",
        "courseinterested",
        "courseenquired",
        "program",
        "programme",
        "interestedin",
        "coursename",
        "programmeinterested",
    ],
    "crm_status": ["status", "leadstatus", "stage", "crmstatus"],
    "last_disposition": [
        "disposition",
        "lastdisposition",
        "calloutcome",
        "lastcalloutcome",
        "callstatus",
        "outcome",
    ],
    "last_disposition_date": ["dispositiondate", "lastcalldate", "lastcontacted", "calldate"],
    "counsellor_name": ["counsellor", "counselor", "owner", "leadowner", "assignedto", "agent"],
    "notes": ["notes", "note", "remarks", "comments", "counsellornotes", "counselornotes"],
    "next_callback": ["nextcallback", "callbackdate", "followupdate", "nextfollowup"],
    "consent": ["consent", "consentgiven", "agreed", "termsaccepted"],
    "whatsapp_optin": ["whatsappoptin", "whatsappconsent", "waoptin"],
    "opt_out": ["optout", "dnd", "donotcall", "donotcontact", "unsubscribed"],
}

MAX_FILE_BYTES = 10_000_000
MAX_ROWS = 20_000  # until background workers (Step 21)

# ---------------------------------------------------------------------------
# Step 12: data cleaning
# ---------------------------------------------------------------------------
EMAIL_TYPO_DOMAINS = {
    "gmial.com": "gmail.com",
    "gmai.com": "gmail.com",
    "gamil.com": "gmail.com",
    "gnail.com": "gmail.com",
    "gmail.co": "gmail.com",
    "gmail.con": "gmail.com",
    "hotmial.com": "hotmail.com",
    "hotmai.com": "hotmail.com",
    "yahooo.com": "yahoo.com",
    "yaho.com": "yahoo.com",
    "yahoo.co": "yahoo.co.in",
    "outlok.com": "outlook.com",
    "rediffmai.com": "rediffmail.com",
    "redifmail.com": "rediffmail.com",
}
DISPOSABLE_EMAIL_DOMAINS = {
    "mailinator.com",
    "tempmail.com",
    "10minutemail.com",
    "guerrillamail.com",
    "yopmail.com",
    "trashmail.com",
}
ENROLLED_STATUSES = {"enrolled", "admitted", "admission done", "fee paid", "joined", "converted"}
ACTIVE_STATUSES = {"in progress", "active", "follow up", "follow-up", "counselling", "hot"}
FUZZY_NAME_SIMILARITY = 0.8  # pg_trgm similarity for "possible duplicate" (same city)

# ---------------------------------------------------------------------------
# Step 13: dispositions -> what the AI does
# ---------------------------------------------------------------------------
# Normalised codes, matched by phrases found in the CRM text (lowercase)
DISPOSITION_PHRASES = [
    ("enrolled", ["enrolled", "admission done", "fee paid", "admitted"]),
    (
        "joined_elsewhere",
        [
            "joined elsewhere",
            "joined other",
            "joined another",
            "took admission",
            "other institute",
            "enrolled elsewhere",
        ],
    ),
    (
        "wrong_number",
        ["wrong number", "wrong no", "invalid number", "not his number", "not her number"],
    ),
    ("dnd", ["dnd", "do not call", "don't call", "dont call", "do not disturb", "stop calling"]),
    ("not_interested", ["not interested", "ni", "no interest", "not keen"]),
    (
        "fees_too_high",
        [
            "fees too high",
            "fee too high",
            "expensive",
            "costly",
            "fees high",
            "fee high",
            "budget issue",
            "can't afford",
            "cant afford",
        ],
    ),
    ("wants_different_course", ["different course", "other course", "another course"]),
    ("busy", ["busy", "exam", "exams", "call later", "travelling"]),
    (
        "call_back_later",
        [
            "call back",
            "callback",
            "cb later",
            "call after",
            "interested",
            "follow up",
            "followup",
            "follow-up",
        ],
    ),
    ("not_reachable", ["not reachable", "switched off", "unreachable", "out of coverage"]),
    (
        "no_answer",
        [
            "no answer",
            "not answered",
            "rnr",
            "ringing",
            "no response",
            "not picked",
            "did not pick",
            "didn't pick",
            "dnp",
        ],
    ),
]
# priority group (for the outreach priority), exclusion, and what the first message should do
DISPOSITION_ACTIONS = {
    "call_back_later": {"group": "callback", "action": "contact first, mention the earlier call"},
    "fees_too_high": {"group": "objection", "action": "open with EMI or scholarship"},
    "wants_different_course": {"group": "objection", "action": "ask what they want now"},
    "busy": {"group": "objection", "action": "contact after the noted date"},
    "no_answer": {"group": "unreachable", "action": "WhatsApp first"},
    "not_reachable": {"group": "unreachable", "action": "WhatsApp first"},
    "not_interested": {
        "group": "none",
        "exclude": "not_interested",
        "action": "do not contact (recent)",
    },
    "joined_elsewhere": {
        "group": "none",
        "exclude": "joined_elsewhere",
        "action": "do not contact",
    },
    "wrong_number": {
        "group": "none",
        "exclude": "wrong_number",
        "action": "do not contact",
        "suppress": "wrong_number",
    },
    "dnd": {
        "group": "none",
        "exclude": "opted_out",
        "action": "do not contact",
        "suppress": "opted_out",
    },
    "enrolled": {"group": "none", "exclude": "enrolled", "action": "do not contact"},
    "unknown": {"group": "none", "action": "standard outreach"},
}
NOT_INTERESTED_RECENT_DAYS = 180  # older "not interested" leads are contacted again
UNREACHABLE_SKIP_CALLS_AFTER = 3  # no answer x3 -> skip voice calls (cadence skip_if)
MAX_AI_NOTES_PER_RUN = 500

# ---------------------------------------------------------------------------
# Step 14: outreach priority (contact order only; separate from the BANT score)
# ---------------------------------------------------------------------------
RECENCY_POINTS = [(90, 40), (365, 25)]  # (up to N days old, points); older = OLD_POINTS
RECENCY_OLD_POINTS = 10
RECENCY_UNKNOWN_POINTS = 10
SOURCE_POINTS = {"high": 25, "ads": 15, "bulk": 5}
SOURCE_GROUPS = {
    "high": [
        "website",
        "brochure",
        "walk-in",
        "walkin",
        "walk in",
        "referral",
        "organic",
        "landing page",
        "enquiry form",
        "chatbot",
    ],
    "ads": [
        "facebook",
        "instagram",
        "meta",
        "google",
        "ads",
        "adwords",
        "linkedin",
        "youtube",
        "fb",
        "ppc",
        "campaign",
    ],
    "bulk": [
        "shiksha",
        "collegedunia",
        "careers360",
        "portal",
        "bulk",
        "purchased",
        "database",
        "aggregator",
        "justdial",
        "sulekha",
    ],
}
SOURCE_UNKNOWN_POINTS = 5
DISPOSITION_POINTS = {"callback": 25, "objection": 15, "unreachable": 10, "none": 10}
NOTE_BONUS_POINTS = 10  # notes show comparison with other institutes, or an intake is near
NEAR_INTAKE_DAYS = 45
COURSE_MATCH_SIMILARITY = 0.45  # pg_trgm similarity for a fuzzy course match
AI_MATCH_MIN_CONFIDENCE = 0.6
