"""Creates the sandbox tables of schema.py in your Dataverse solution (metadata Web API).

plan()  looks at what exists and lists only what is missing; it changes nothing.
apply() creates exactly those items, inside DATAVERSE_SOLUTION, then publishes them.
Running it again after a successful run finds nothing to do. It never deletes or changes an
existing table or column, and it refuses to run when the solution or its prefix do not
match the settings.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.integrations.crm.dataverse import schema as S
from app.integrations.crm.dataverse.client import DataverseClient, odata_string
from app.integrations.crm.dataverse.metadata import Metadata
from app.integrations.crm.errors import CrmError

LANGUAGE = 1033  # English labels
M = "Microsoft.Dynamics.CRM."


def label(text: str) -> dict:
    return {
        "@odata.type": M + "Label",
        "LocalizedLabels": [
            {"@odata.type": M + "LocalizedLabel", "Label": text, "LanguageCode": LANGUAGE}
        ],
    }


def _required(level: str = "None") -> dict:
    return {
        "Value": level,
        "CanBeChanged": True,
        "ManagedPropertyLogicalName": "canmodifyrequirementlevelsettings",
    }


def column_body(prefix: str, column: S.Column, option_prefix: int) -> dict[str, Any]:
    """Attribute metadata for one column."""
    base = {
        "SchemaName": S.logical(prefix, column.name),
        "DisplayName": label(column.label),
        "Description": label(column.description or column.label),
        "RequiredLevel": _required(),
    }
    kind = column.kind
    if kind in ("text", "email", "phone", "autonumber"):
        # plain text for email and phone too: test data may hold invalid values on purpose
        body = {
            "@odata.type": M + "StringAttributeMetadata",
            "AttributeType": "String",
            "AttributeTypeName": {"Value": "StringType"},
            "MaxLength": column.max_length or 100,
            "FormatName": {"Value": "Text"},
        }
        if kind == "autonumber":
            body["AutoNumberFormat"] = S.LEAD_NUMBER_FORMAT
    elif kind == "memo":
        body = {
            "@odata.type": M + "MemoAttributeMetadata",
            "AttributeType": "Memo",
            "AttributeTypeName": {"Value": "MemoType"},
            "Format": "TextArea",
            "MaxLength": column.max_length or 4000,
        }
    elif kind == "int":
        body = {
            "@odata.type": M + "IntegerAttributeMetadata",
            "AttributeType": "Integer",
            "AttributeTypeName": {"Value": "IntegerType"},
            "Format": "None",
            "MinValue": 0,
            "MaxValue": 100,
        }
    elif kind == "bool":
        body = {
            "@odata.type": M + "BooleanAttributeMetadata",
            "AttributeType": "Boolean",
            "AttributeTypeName": {"Value": "BooleanType"},
            "DefaultValue": False,
            "OptionSet": {
                "@odata.type": M + "BooleanOptionSetMetadata",
                "OptionSetType": "Boolean",
                "TrueOption": {"Value": 1, "Label": label("Yes")},
                "FalseOption": {"Value": 0, "Label": label("No")},
            },
        }
    elif kind in ("date", "datetime"):
        date_only = kind == "date"
        body = {
            "@odata.type": M + "DateTimeAttributeMetadata",
            "AttributeType": "DateTime",
            "AttributeTypeName": {"Value": "DateTimeType"},
            "Format": "DateOnly" if date_only else "DateAndTime",
            "DateTimeBehavior": {"Value": "DateOnly" if date_only else "UserLocal"},
        }
    elif kind == "choice":
        body = {
            "@odata.type": M + "PicklistAttributeMetadata",
            "AttributeType": "Picklist",
            "AttributeTypeName": {"Value": "PicklistType"},
            "OptionSet": {
                "@odata.type": M + "OptionSetMetadata",
                "IsGlobal": False,
                "OptionSetType": "Picklist",
                "Options": [
                    {"Value": option_prefix * 10000 + i, "Label": label(text)}
                    for i, text in enumerate(column.options)
                ],
            },
        }
    else:  # pragma: no cover - schema.py only uses the kinds above
        raise ValueError(kind)
    return {**body, **base}


def table_body(prefix: str, table: S.Table) -> dict[str, Any]:
    primary = column_body(prefix, table.primary, 0)
    primary["IsPrimaryName"] = True
    return {
        "@odata.type": M + "EntityMetadata",
        "SchemaName": S.logical(prefix, table.name),
        "DisplayName": label(table.label),
        "DisplayCollectionName": label(table.plural),
        "Description": label(table.description or table.label),
        "OwnershipType": "UserOwned",
        "IsActivity": False,
        "HasActivities": False,
        "HasNotes": False,
        "PrimaryNameAttribute": S.logical(prefix, table.primary.name),
        "Attributes": [primary],
    }


def lookup_body(prefix: str, table: S.Table, lookup: S.Lookup) -> dict[str, Any]:
    target = next(t for t in S.TABLES if t.name == lookup.target)
    return {
        "@odata.type": M + "OneToManyRelationshipMetadata",
        "SchemaName": S.relationship_name(prefix, lookup, table),
        "ReferencedEntity": S.logical(prefix, target.name),
        "ReferencedAttribute": S.primary_key(prefix, target),
        "ReferencingEntity": S.logical(prefix, table.name),
        "CascadeConfiguration": {
            "Assign": "NoCascade",
            "Delete": "RemoveLink",
            "Merge": "NoCascade",
            "Reparent": "NoCascade",
            "Share": "NoCascade",
            "Unshare": "NoCascade",
        },
        "Lookup": {
            "@odata.type": M + "LookupAttributeMetadata",
            "AttributeType": "Lookup",
            "AttributeTypeName": {"Value": "LookupType"},
            "SchemaName": S.logical(prefix, lookup.name),
            "DisplayName": label(lookup.label),
            "Description": label(lookup.description or lookup.label),
            "RequiredLevel": _required(),
        },
    }


@dataclass
class Action:
    kind: str  # table, column, lookup, key
    table: str
    name: str
    method: str
    path: str
    body: dict[str, Any]

    def describe(self) -> str:
        return {
            "table": f"create table   {self.table}",
            "column": f"add column     {self.table}.{self.name}",
            "lookup": f"add lookup     {self.table}.{self.name}",
            "key": f"add unique key {self.table}.{self.name}",
        }[self.kind]


@dataclass
class SetupPlan:
    solution: str
    prefix: str
    option_prefix: int | None = None
    actions: list[Action] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # any problem = apply refuses
    existing_tables: list[str] = field(default_factory=list)


def read_solution(client: DataverseClient, solution: str) -> dict | None:
    data = client.get(
        "solutions",
        {
            "$select": "uniquename,friendlyname,ismanaged",
            "$filter": f"uniquename eq {odata_string(solution)}",
            "$expand": "publisherid($select=customizationprefix,customizationoptionvalueprefix)",
        },
    )
    rows = (data or {}).get("value", [])
    return rows[0] if rows else None


def plan(client: DataverseClient, prefix: str, solution: str) -> SetupPlan:
    result = SetupPlan(solution=solution, prefix=prefix)
    row = read_solution(client, solution)
    if row is None:
        result.problems.append(
            f"Solution '{solution}' not found. Create it first (docs/dataverse_setup.md, step 3) "
            "or set DATAVERSE_SOLUTION to its unique name."
        )
        return result
    if row.get("ismanaged"):
        result.problems.append(f"Solution '{solution}' is managed: use an unmanaged solution")
    publisher = row.get("publisherid") or {}
    actual = (publisher.get("customizationprefix") or "").lower()
    if actual != prefix:
        result.problems.append(
            f"Solution '{solution}' has publisher prefix '{actual}', DATAVERSE_PREFIX is '{prefix}'"
        )
    result.option_prefix = int(publisher.get("customizationoptionvalueprefix") or 10000)
    if result.problems:
        return result

    meta = Metadata(client)
    for table in S.TABLES:
        logical = S.logical(prefix, table.name)
        exists = meta.table_exists(logical)
        if exists:
            result.existing_tables.append(logical)
            have = meta.column_names(logical)
            keys = meta.key_names(logical)
        else:
            have, keys = set(), set()
            result.actions.append(
                Action(
                    "table",
                    logical,
                    logical,
                    "POST",
                    "EntityDefinitions",
                    table_body(prefix, table),
                )
            )
        attributes = f"EntityDefinitions(LogicalName={odata_string(logical)})/Attributes"
        for column in table.columns:
            name = S.logical(prefix, column.name)
            if name not in have:
                result.actions.append(
                    Action(
                        "column",
                        logical,
                        name,
                        "POST",
                        attributes,
                        column_body(prefix, column, result.option_prefix),
                    )
                )
        for lookup in table.lookups:
            if not exists or not meta.relationship_exists(
                S.relationship_name(prefix, lookup, table)
            ):
                result.actions.append(
                    Action(
                        "lookup",
                        logical,
                        S.logical(prefix, lookup.name),
                        "POST",
                        "RelationshipDefinitions",
                        lookup_body(prefix, table, lookup),
                    )
                )
        for key_name, column_name in table.keys:
            key = S.logical(prefix, key_name)
            if key not in keys:
                result.actions.append(
                    Action(
                        "key",
                        logical,
                        key,
                        "POST",
                        f"EntityDefinitions(LogicalName={odata_string(logical)})/Keys",
                        {
                            "SchemaName": key,
                            "DisplayName": label("Lead number"),
                            "KeyAttributes": [S.logical(prefix, column_name)],
                        },
                    )
                )
    return result


def apply(
    client: DataverseClient, setup_plan: SetupPlan, progress: Callable[[str], None] = print
) -> int:
    """Create everything in the plan. Returns the number of items created."""
    if setup_plan.problems:
        raise CrmError("unsafe", "Setup refused: " + "; ".join(setup_plan.problems))
    headers = {"MSCRM.SolutionUniqueName": setup_plan.solution}
    done = 0
    for action in setup_plan.actions:
        progress(f"  {action.describe()}")
        client.request(
            action.method, action.path, json_body=action.body, headers=headers, allow_write=True
        )
        done += 1
    if done:
        tables = "".join(
            f"<entity>{S.logical(setup_plan.prefix, t.name)}</entity>" for t in S.TABLES
        )
        progress("  publishing the changes")
        client.request(
            "POST",
            "PublishXml",
            json_body={
                "ParameterXml": f"<importexportxml><entities>{tables}</entities></importexportxml>"
            },
            allow_write=True,
        )
    return done
