"""Reads Dataverse table definitions (names the Web API needs) instead of guessing them:
the entity set name of a table (yp_enquiry -> yp_enquiries), the navigation property of a
lookup, and the numbers behind choice labels. Answers are cached per client."""

from __future__ import annotations

from app.integrations.crm.dataverse.client import DataverseClient, odata_string
from app.integrations.crm.errors import CrmError


class Metadata:
    def __init__(self, client: DataverseClient) -> None:
        self.client = client
        self._sets: dict[str, str] = {}
        self._navigation: dict[str, str] = {}
        self._options: dict[tuple[str, str], dict[str, int]] = {}

    def table_exists(self, logical_name: str) -> bool:
        try:
            self.entity_set(logical_name)
        except CrmError as error:
            if error.kind == "not_found":
                return False
            raise
        return True

    def entity_set(self, logical_name: str) -> str:
        if logical_name not in self._sets:
            try:
                data = self.client.get(
                    f"EntityDefinitions(LogicalName={odata_string(logical_name)})",
                    {"$select": "LogicalName,EntitySetName"},
                )
            except CrmError as error:
                if error.kind == "not_found":
                    raise CrmError(
                        "not_found",
                        f"Table {logical_name} does not exist in Dataverse: "
                        "run scripts\\dataverse_setup.ps1",
                        status=404,
                    ) from None
                raise
            self._sets[logical_name] = data["EntitySetName"]
        return self._sets[logical_name]

    def column_names(self, logical_name: str) -> set[str]:
        data = self.client.get(
            f"EntityDefinitions(LogicalName={odata_string(logical_name)})/Attributes",
            {"$select": "LogicalName"},
        )
        return {item["LogicalName"] for item in (data or {}).get("value", [])}

    def key_names(self, logical_name: str) -> set[str]:
        data = self.client.get(
            f"EntityDefinitions(LogicalName={odata_string(logical_name)})/Keys",
            {"$select": "LogicalName"},
        )
        return {item["LogicalName"] for item in (data or {}).get("value", [])}

    def relationship_exists(self, schema_name: str) -> bool:
        try:
            self.navigation_property(schema_name)
        except CrmError as error:
            if error.kind == "not_found":
                return False
            raise
        return True

    def navigation_property(self, relationship: str) -> str:
        """Name used for $expand and @odata.bind on the table that has the lookup."""
        if relationship not in self._navigation:
            data = self.client.get(
                f"RelationshipDefinitions(SchemaName={odata_string(relationship)})"
                "/Microsoft.Dynamics.CRM.OneToManyRelationshipMetadata",
                {"$select": "SchemaName,ReferencingEntityNavigationPropertyName"},
            )
            self._navigation[relationship] = data["ReferencingEntityNavigationPropertyName"]
        return self._navigation[relationship]

    def choice_values(self, logical_table: str, logical_column: str) -> dict[str, int]:
        """{"Call": 727000000, ...} for a choice column."""
        key = (logical_table, logical_column)
        if key not in self._options:
            data = self.client.get(
                f"EntityDefinitions(LogicalName={odata_string(logical_table)})/Attributes"
                f"(LogicalName={odata_string(logical_column)})"
                "/Microsoft.Dynamics.CRM.PicklistAttributeMetadata",
                {"$select": "LogicalName", "$expand": "OptionSet($select=Options)"},
            )
            values = {}
            for option in ((data or {}).get("OptionSet") or {}).get("Options", []):
                labels = (option.get("Label") or {}).get("LocalizedLabels") or []
                if labels:
                    values[labels[0]["Label"]] = int(option["Value"])
            self._options[key] = values
        return self._options[key]
