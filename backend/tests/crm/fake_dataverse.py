"""A small in-memory Dataverse Web API for tests (no network).

It understands exactly what the connector, setup and seed scripts send: metadata reads and
creates (EntityDefinitions, Attributes, Keys, RelationshipDefinitions, solutions, PublishXml),
WhoAmI, row queries with $select/$filter/$orderby/$top/$count/$expand and paging, row
create (POST, returns OData-EntityId) and delete. Every request is recorded in `calls`.
`fail_next` makes the next matching requests fail with a given status.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import unquote

from app.integrations.crm.dataverse.client import API_PATH, HttpResponse

BASE = "https://sandbox.crm8.dynamics.com"
FORMATTED = "@OData.Community.Display.V1.FormattedValue"


def plural(name: str) -> str:
    return name[:-1] + "ies" if name.endswith("y") else name + "s"


class FakeDataverse:
    def __init__(
        self,
        *,
        prefix="yp",
        solution="LeadQualificationSandbox",
        option_prefix=72700,
        page_size_cap=None,
        writable=True,
    ):
        self.prefix = prefix
        self.solutions = {
            solution: {
                "uniquename": solution,
                "friendlyname": solution,
                "ismanaged": False,
                "publisherid": {
                    "customizationprefix": prefix,
                    "customizationoptionvalueprefix": option_prefix,
                },
            }
        }
        self.tables: dict[str, dict] = {}  # logical -> {"set", "columns": {name: meta}, "keys"}
        self.relationships: dict[str, dict] = {}
        self.rows: dict[str, dict[str, dict]] = {}  # logical -> id -> row
        self.calls: list[tuple[str, str, dict | None, dict | None, dict]] = []
        self.fail_next: list[tuple[str, int, dict]] = []  # (path contains, status, headers)
        self.clock = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
        self.page_size_cap = page_size_cap
        self.writable = writable
        self.published = 0

    # --- helpers for tests -----------------------------------------------------------------
    def set_of(self, logical: str) -> str:
        return self.tables[logical]["set"]

    def add_row(self, logical: str, values: dict) -> str:
        row_id = str(uuid.uuid4())
        self.clock += timedelta(seconds=1)
        row = {
            f"{logical}id": row_id,
            "modifiedon": self.clock.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "@odata.etag": f'W/"{len(self.calls) + 1}"',
            **values,
        }
        self.rows.setdefault(logical, {})[row_id] = row
        return row_id

    def writes(self) -> list[tuple[str, str]]:
        return [(m, p) for m, p, *_ in self.calls if m != "GET"]

    # --- transport ---------------------------------------------------------------------------
    def send(self, method, url, *, headers, params, body, timeout) -> HttpResponse:
        assert url.startswith(BASE + API_PATH), url
        path = unquote(url[len(BASE + API_PATH) :])
        payload = json.loads(body) if body else None
        query = dict(params or {})
        if "?" in path:  # a next link
            path, _, raw = path.partition("?")
            query.update(dict(part.split("=", 1) for part in raw.split("&")))
        self.calls.append((method, path, query, payload, dict(headers)))
        for index, (needle, status, extra) in enumerate(self.fail_next):
            if needle in path:
                del self.fail_next[index]
                return self._json(
                    status, {"error": {"code": "0x80060891", "message": "simulated"}}, extra
                )
        if method != "GET" and not self.writable:
            return self._json(403, {"error": {"code": "0x80040220", "message": "no privilege"}})
        try:
            return self._route(method, path, query, payload, headers)
        except KeyError as error:
            return self._json(
                404, {"error": {"code": "0x80060888", "message": f"not found {error}"}}
            )

    @staticmethod
    def _json(status, data, headers=None) -> HttpResponse:
        return HttpResponse(
            status,
            {"content-type": "application/json", **(headers or {})},
            json.dumps(data).encode() if data is not None else b"",
        )

    def _route(self, method, path, query, payload, headers):
        if path == "WhoAmI":
            return self._json(200, {"UserId": "00000000-0000-0000-0000-0000000000aa"})
        if path == "solutions":
            name = re.search(r"uniquename eq '([^']*)'", query.get("$filter", ""))
            rows = [self.solutions[name[1]]] if name and name[1] in self.solutions else []
            return self._json(200, {"value": rows})
        if path == "PublishXml":
            self.published += 1
            return self._json(204, None)
        if path == "EntityDefinitions" and method == "POST":
            return self._create_table(payload, headers)
        m = re.fullmatch(r"EntityDefinitions\(LogicalName='([^']+)'\)(/.*)?", path)
        if m:
            return self._entity_definition(method, m[1], m[2] or "", payload)
        if path == "RelationshipDefinitions" and method == "POST":
            return self._create_relationship(payload)
        m = re.fullmatch(r"RelationshipDefinitions\(SchemaName='([^']+)'\)/.*", path)
        if m:
            rel = self.relationships[m[1]]
            return self._json(
                200, {"SchemaName": m[1], "ReferencingEntityNavigationPropertyName": rel["nav"]}
            )
        sets = {t["set"]: logical for logical, t in self.tables.items()}
        m = re.fullmatch(r"([a-z_]+)(?:\(([0-9a-f-]{36})\))?", path)
        if m and m[1] in sets:
            logical = sets[m[1]]
            if method == "GET":
                return self._query(logical, query)
            if method == "POST":
                return self._create_row(logical, payload)
            if method == "DELETE":
                self.rows.get(logical, {}).pop(m[2])
                return self._json(204, None)
        raise KeyError(path)

    # --- metadata ------------------------------------------------------------------------------
    def _create_table(self, body, headers):
        assert headers.get("MSCRM.SolutionUniqueName") in self.solutions
        logical = body["SchemaName"].lower()
        primary = body["Attributes"][0]
        self.tables[logical] = {
            "set": plural(logical),
            "columns": {},
            "keys": set(),
            "primary": primary["SchemaName"],
        }
        self.tables[logical]["columns"][primary["SchemaName"]] = primary
        self.tables[logical]["columns"][f"{logical}id"] = {"AttributeType": "Uniqueidentifier"}
        return self._json(204, None)

    def _entity_definition(self, method, logical, rest, payload):
        table = self.tables[logical]
        if rest == "":
            return self._json(200, {"LogicalName": logical, "EntitySetName": table["set"]})
        if rest == "/Attributes":
            if method == "POST":
                table["columns"][payload["SchemaName"].lower()] = payload
                return self._json(204, None)
            return self._json(200, {"value": [{"LogicalName": n} for n in table["columns"]]})
        if rest == "/Keys":
            if method == "POST":
                table["keys"].add(payload["SchemaName"].lower())
                table["key_columns"] = payload["KeyAttributes"]
                return self._json(204, None)
            return self._json(200, {"value": [{"LogicalName": n} for n in table["keys"]]})
        m = re.fullmatch(r"/Attributes\(LogicalName='([^']+)'\)/.*", rest)
        if m:
            column = table["columns"][m[1]]
            return self._json(200, {"LogicalName": m[1], "OptionSet": column["OptionSet"]})
        raise KeyError(rest)

    def _create_relationship(self, body):
        lookup = body["Lookup"]["SchemaName"].lower()
        referencing = body["ReferencingEntity"]
        self.relationships[body["SchemaName"]] = {
            "nav": lookup,
            "from": referencing,
            "to": body["ReferencedEntity"],
            "lookup": lookup,
        }
        self.tables[referencing]["columns"][lookup] = body["Lookup"]
        return self._json(204, None)

    # --- rows ------------------------------------------------------------------------------------
    def _create_row(self, logical, body):
        table = self.tables[logical]
        values = {}
        for key, value in body.items():
            if key.endswith("@odata.bind"):
                nav = key.split("@")[0]
                rel = next(
                    r
                    for r in self.relationships.values()
                    if r["from"] == logical and r["nav"] == nav
                )
                values[f"_{rel['lookup']}_value"] = re.search(r"\(([^)]+)\)", value)[1]
            else:
                assert key in table["columns"], f"unknown column {key}"
                values[key] = value
        key_columns = table.get("key_columns") or []
        for existing in self.rows.get(logical, {}).values():
            if key_columns and all(existing.get(c) == values.get(c) for c in key_columns):
                return self._json(
                    412, {"error": {"code": "0x80060892", "message": "duplicate key"}}
                )
        for name, meta in table["columns"].items():
            fmt = meta.get("AutoNumberFormat")
            if fmt and not values.get(name):
                values[name] = "DV-" + str(len(self.rows.get(logical, {})) + 1).zfill(6)
        row_id = self.add_row(logical, values)
        return self._json(
            204, None, {"odata-entityid": f"{BASE}{API_PATH}{table['set']}({row_id})"}
        )

    def _decorate(self, logical, row):
        out = dict(row)
        for rel in self.relationships.values():
            if rel["from"] != logical:
                continue
            target_id = row.get(f"_{rel['lookup']}_value")
            target = self.rows.get(rel["to"], {}).get(target_id) if target_id else None
            if target:
                out[f"_{rel['lookup']}_value{FORMATTED}"] = target.get(
                    self.tables[rel["to"]]["primary"]
                )
        for name, meta in self.tables[logical]["columns"].items():
            if meta.get("AttributeType") == "Picklist" and row.get(name) is not None:
                for option in meta["OptionSet"]["Options"]:
                    if option["Value"] == row[name]:
                        out[name + FORMATTED] = option["Label"]["LocalizedLabels"][0]["Label"]
        return out

    def _query(self, logical, query):
        rows = [self._decorate(logical, r) for r in self.rows.get(logical, {}).values()]
        if "$filter" in query:
            rows = [r for r in rows if _matches(r, query["$filter"])]
        order = query.get("$orderby", "")
        if order:
            field, _, direction = order.split(",")[0].partition(" ")
            rows.sort(key=lambda r: r.get(field) or "", reverse=direction == "desc")
        total = len(rows)
        if "$top" in query:
            rows = rows[: int(query["$top"])]
        if "$expand" in query:
            nav, _, _ = query["$expand"].partition("(")
            rel = next(
                r for r in self.relationships.values() if r["from"] == logical and r["nav"] == nav
            )
            for row in rows:
                target_id = row.get(f"_{rel['lookup']}_value")
                row[nav] = self.rows.get(rel["to"], {}).get(target_id) if target_id else None
        start = int(query.get("$skiptoken", 0))
        size = self.page_size_cap or 5000
        page = rows[start : start + size]
        data = {"value": page}
        if query.get("$count") == "true":
            data["@odata.count"] = total
        if start + size < len(rows):
            rest = "&".join(f"{k}={v}" for k, v in query.items() if k != "$skiptoken")
            data["@odata.nextLink"] = (
                f"{BASE}{API_PATH}{self.tables[logical]['set']}?{rest}&$skiptoken={start + size}"
            )
        return self._json(200, data)


_ATOM = re.compile(
    r"^\s*([\w@.]+)\s+(eq|ne|ge|le|gt|lt)\s+(true|false|null|'[^']*'|[\dTZ:.-]+)\s*$"
)


def _value(text: str):
    return {"true": True, "false": False, "null": None}.get(text, text.strip("'"))


def _atom(row, text) -> bool:
    m = _ATOM.match(text)
    assert m, f"filter not understood by the fake: {text!r}"
    field, op, raw = m[1], m[2], _value(m[3])
    actual = row.get(field)
    if op == "eq":
        return actual == raw
    if op == "ne":
        return actual != raw
    if actual is None:
        return False
    return {"ge": actual >= raw, "le": actual <= raw, "gt": actual > raw, "lt": actual < raw}[op]


def _matches(row, text: str) -> bool:
    parts, depth, current = [], 0, ""
    tokens = re.split(r"(\(|\)| and )", text)
    for token in tokens:
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
        if token == " and " and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += token
    parts.append(current)
    for part in parts:
        part = part.strip()
        if part.startswith("(") and part.endswith(")"):
            if not any(_atom(row, alt) for alt in part[1:-1].split(" or ")):
                return False
        elif not _atom(row, part):
            return False
    return True


class StaticTokens:
    def __init__(self):
        self.calls = []

    def get_token(self, *, force_refresh: bool = False) -> str:
        self.calls.append(force_refresh)
        return f"token-{len(self.calls)}"
