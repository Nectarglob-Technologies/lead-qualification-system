"""The sandbox tables in Dataverse: the one place that says which columns exist, what type they
have, who owns them and which of our fields they hold. Setup, seed and the connector all read
this, so they cannot drift apart. Names get the publisher prefix (DATAVERSE_PREFIX), e.g.
"enquiry" -> yp_enquiry, "mobile" -> yp_mobile.

Owner of a column:
    crm    - entered in the CRM (counsellors, forms); we only read it
    agent  - written by the agent (from step C3); people should not edit it
    shared - both may change it; a person's change in the CRM wins (C3)
    system - markers used by the sandbox scripts (test data)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

ColumnKind = Literal[
    "text", "email", "phone", "memo", "int", "bool", "date", "datetime", "choice", "autonumber"
]
Owner = Literal["crm", "agent", "shared", "system"]

LEAD_NUMBER_FORMAT = "DV-{SEQNUM:6}"  # Dataverse lead numbers never look like CSV ids (CRM1001)
TEST_FLAG = "testdata"  # Yes = created by dataverse_seed.ps1; the only rows cleanup may delete
SEED_REF = "seedref"  # where a test row came from, e.g. "sample_leads.csv:2"


@dataclass(frozen=True)
class Column:
    name: str  # without prefix
    kind: ColumnKind
    label: str
    owner: Owner = "crm"
    field: str | None = None  # our field name it fills (lead_rules.LEAD_FIELDS)
    max_length: int | None = None
    options: tuple[str, ...] = ()  # choice labels (values come from the publisher prefix)
    description: str = ""


@dataclass(frozen=True)
class Lookup:
    name: str  # lookup column on the table that has it, without prefix
    target: str  # table it points to, without prefix
    label: str
    owner: Owner = "crm"
    description: str = ""


@dataclass(frozen=True)
class Table:
    name: str
    label: str
    plural: str
    primary: Column  # the "name" column Dataverse requires
    columns: tuple[Column, ...]
    lookups: tuple[Lookup, ...] = ()
    keys: tuple[tuple[str, str], ...] = ()  # (key name, column) alternate keys
    description: str = ""
    extra: dict = field(default_factory=dict)

    def all_columns(self) -> tuple[Column, ...]:
        return (self.primary, *self.columns)


def _test_columns() -> tuple[Column, ...]:
    return (
        Column(
            TEST_FLAG,
            "bool",
            "Test data",
            "system",
            description="Created by the sandbox seed script; cleanup deletes only these rows",
        ),
        Column(
            SEED_REF,
            "text",
            "Seed reference",
            "system",
            max_length=100,
            description="Sample file and line this test row came from",
        ),
    )


COUNSELLOR = Table(
    name="counsellor",
    label="Counsellor",
    plural="Counsellors",
    primary=Column("name", "text", "Name", max_length=200),
    columns=(
        Column(
            "email",
            "email",
            "Email",
            max_length=100,
            description="Matched to the agent's staff users by email",
        ),
        Column("active", "bool", "Active"),
        *_test_columns(),
    ),
    description="Counsellors who own leads (stands in for CRM users).",
)

ENQUIRY = Table(
    name="enquiry",
    label="Enquiry",
    plural="Enquiries",
    primary=Column("name", "text", "Student name", field="full_name", max_length=200),
    columns=(
        Column(
            "leadnumber",
            "autonumber",
            "Lead number",
            field="crm_lead_id",
            max_length=100,
            description="The CRM lead id people see; kept by the agent for every write-back",
        ),
        Column("mobile", "phone", "Mobile", field="phone", max_length=30),
        Column("alternatemobile", "phone", "Alternate mobile", field="alt_phone", max_length=30),
        Column("email", "email", "Email", field="email", max_length=100),
        Column("city", "text", "City", field="city", max_length=100),
        Column("state", "text", "State", field="state", max_length=100),
        Column("language", "text", "Preferred language", field="preferred_language", max_length=30),
        Column("source", "text", "Lead source", field="lead_source", max_length=100),
        Column("campaign", "text", "Campaign", field="source_campaign", max_length=200),
        Column(
            "courseinterested", "text", "Course interested", field="course_enquired", max_length=200
        ),
        Column("enquirydate", "date", "Enquiry date", field="enquiry_date"),
        Column("crmstatus", "text", "Status", field="crm_status", max_length=100),
        Column(
            "lastdisposition", "text", "Last call outcome", field="last_disposition", max_length=200
        ),
        Column("lastcalldate", "date", "Last call date", field="last_disposition_date"),
        Column(
            "counsellorname", "text", "Counsellor (name)", field="counsellor_name", max_length=100
        ),
        Column("remarks", "memo", "Remarks", field="notes", max_length=4000),
        Column("nextfollowup", "date", "Next follow-up", "shared", field="next_callback"),
        Column("consent", "bool", "Consent to contact", field="consent"),
        Column("whatsappoptin", "bool", "WhatsApp opt-in", field="whatsapp_optin"),
        Column(
            "donotcontact",
            "bool",
            "Do not contact",
            "shared",
            field="opt_out",
            description="Student asked not to be contacted",
        ),
        Column(
            "dnd",
            "bool",
            "DND registered",
            "shared",
            field="opt_out",
            description="Number is on the national Do Not Disturb register",
        ),
        # written by the agent from step C3 (read-only for people)
        Column(
            "aiqualificationstatus",
            "choice",
            "AI qualification status",
            "agent",
            options=("In progress", "Hot", "Warm", "Cold", "Not qualified", "Excluded", "Nurture"),
        ),
        Column("aiscore", "int", "AI lead score", "agent"),
        Column("bantbudget", "int", "BANT budget", "agent"),
        Column("bantauthority", "int", "BANT authority", "agent"),
        Column("bantneed", "int", "BANT need", "agent"),
        Column("banttimeline", "int", "BANT timeline", "agent"),
        Column("aipriority", "int", "AI outreach priority", "agent"),
        Column("aisummary", "memo", "AI summary", "agent", max_length=4000),
        Column("aiexclusionreason", "text", "AI exclusion reason", "agent", max_length=100),
        Column("aiupdatedon", "datetime", "AI updated on", "agent"),
        *_test_columns(),
    ),
    lookups=(Lookup("assignedcounsellor", "counsellor", "Assigned counsellor", "shared"),),
    keys=(("leadnumberkey", "leadnumber"),),
    description="Student enquiries (leads). Test CRM for the Lead Qualification Agent.",
)

ACTIVITY = Table(
    name="crmactivity",
    label="CRM activity",
    plural="CRM activities",
    primary=Column("name", "text", "Subject", max_length=200),
    columns=(
        Column(
            "activitytype",
            "choice",
            "Type",
            options=("Call", "Note", "WhatsApp", "Email", "AI note"),
        ),
        Column("disposition", "text", "Call outcome", field="last_disposition", max_length=200),
        Column("notes", "memo", "Notes", field="notes", max_length=4000),
        Column("occurredon", "datetime", "Date", field="last_disposition_date"),
        Column(
            "counsellorname", "text", "Counsellor (name)", field="counsellor_name", max_length=100
        ),
        Column(
            "createdbyagent",
            "bool",
            "Created by the agent",
            "agent",
            description="Yes = written by the agent; never read back as counsellor history",
        ),
        Column(
            "externalref",
            "text",
            "Agent reference",
            "agent",
            max_length=100,
            description="Agent's id for this activity, so a retry never creates it twice",
        ),
        *_test_columns(),
    ),
    lookups=(Lookup("enquiry", "enquiry", "Enquiry"),),
    description="Calls and notes about an enquiry (CRM history).",
)

TABLES: tuple[Table, ...] = (COUNSELLOR, ENQUIRY, ACTIVITY)  # creation order (lookup targets first)


def logical(prefix: str, name: str) -> str:
    """yp + enquiry -> yp_enquiry (Dataverse logical names are lower case)."""
    return f"{prefix}_{name}".lower()


def primary_key(prefix: str, table: Table) -> str:
    """The id column Dataverse creates for a table: yp_enquiryid."""
    return f"{logical(prefix, table.name)}id"


def relationship_name(prefix: str, lookup: Lookup, table: Table) -> str:
    return logical(prefix, f"{lookup.target}_{table.name}_{lookup.name}")


def lookup_value_column(prefix: str, lookup: Lookup) -> str:
    """How the Web API returns a lookup's id: _yp_enquiry_value."""
    return f"_{logical(prefix, lookup.name)}_value"


def column(table: Table, name: str) -> Column:
    for item in table.all_columns():
        if item.name == name:
            return item
    raise KeyError(name)
