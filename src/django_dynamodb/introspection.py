"""Introspection from DescribeTable plus model metadata.

DynamoDB only knows key attributes; the full column list
comes from the registered model when the table maps to
one, which is the case for tables this backend created.
"""

from django.apps import apps
from django.db.backends.base.introspection import (
    BaseDatabaseIntrospection,
    FieldInfo,
    TableInfo,
)


class DatabaseIntrospection(BaseDatabaseIntrospection):
    data_types_reverse = {
        "S": "CharField",
        "N": "DecimalField",
        "B": "BinaryField",
        "BOOL": "BooleanField",
    }

    def _prefix(self):
        return self.connection.settings_dict.get("PREFIX_NAME") or ""

    def _physical(self, table_name):
        prefix = self._prefix()
        if prefix and not table_name.startswith(f"{prefix}_"):
            return f"{prefix}_{table_name}"
        return table_name

    def _client(self):
        self.connection.ensure_connection()
        return self.connection.connection.meta.client

    def _describe(self, table_name):
        return self._client().describe_table(
            TableName=self._physical(table_name)
        )["Table"]

    def _model_for(self, table_name):
        for model in apps.get_models():
            if model._meta.db_table == table_name:
                return model
            for field in model._meta.many_to_many:
                through = field.remote_field.through
                if through._meta.db_table == table_name:
                    return through
        return None

    def get_table_list(self, cursor):
        client = self._client()
        prefix = self._prefix()
        tables = []
        kwargs = {}
        while True:
            response = client.list_tables(**kwargs)
            for name in response.get("TableNames", []):
                if prefix:
                    if not name.startswith(f"{prefix}_"):
                        continue
                    name = name[len(prefix) + 1:]
                tables.append(TableInfo(name, "t"))
            if "LastEvaluatedTableName" not in response:
                return tables
            kwargs["ExclusiveStartTableName"] = response[
                "LastEvaluatedTableName"
            ]

    def get_table_description(self, cursor, table_name):
        table = self._describe(table_name)
        attr_types = {
            d["AttributeName"]: d["AttributeType"]
            for d in table.get("AttributeDefinitions", [])
        }
        model = self._model_for(table_name)
        columns = []
        if model is not None:
            for field in model._meta.fields:
                columns.append(FieldInfo(
                    name=field.column,
                    type_code=attr_types.get(field.column, "S"),
                    display_size=None,
                    internal_size=getattr(field, "max_length", None),
                    precision=None,
                    scale=None,
                    null_ok=field.null,
                    default=field.get_default() if field.has_default() else None,
                    collation=None,
                ))
            return columns
        for key in table.get("KeySchema", []):
            columns.append(FieldInfo(
                name=key["AttributeName"],
                type_code=attr_types.get(key["AttributeName"], "S"),
                display_size=None,
                internal_size=None,
                precision=None,
                scale=None,
                null_ok=False,
                default=None,
                collation=None,
            ))
        return columns

    def get_relations(self, cursor, table_name):
        model = self._model_for(table_name)
        relations = {}
        if model is None:
            return relations
        for field in model._meta.fields:
            if getattr(field, "many_to_one", False):
                relations[field.column] = (
                    field.target_field.column,
                    field.related_model._meta.db_table,
                )
        return relations

    def get_indexes(self, cursor, table_name):
        return self.get_constraints(cursor, table_name)

    def get_constraints(self, cursor, table_name):
        table = self._describe(table_name)
        constraints = {}
        pk_columns = [
            key["AttributeName"] for key in table.get("KeySchema", [])
        ]
        constraints["PRIMARY"] = {
            "columns": pk_columns,
            "primary_key": True,
            "unique": True,
            "foreign_key": None,
            "check": False,
            "index": False,
            "orders": ["ASC"] * len(pk_columns),
            "type": "pk",
        }
        for gsi in table.get("GlobalSecondaryIndexes", []):
            columns = [
                key["AttributeName"] for key in gsi["KeySchema"]
            ]
            constraints[gsi["IndexName"]] = {
                "columns": columns,
                "primary_key": False,
                "unique": False,
                "foreign_key": None,
                "check": False,
                "index": True,
                "orders": ["ASC"] * len(columns),
                "type": "idx",
            }
        model = self._model_for(table_name)
        if model is not None:
            for field in model._meta.fields:
                if getattr(field, "unique", False):
                    constraints[f"unique_{field.column}"] = {
                        "columns": [field.column],
                        "primary_key": False,
                        "unique": True,
                        "foreign_key": None,
                        "check": False,
                        "index": False,
                        "orders": ["ASC"],
                        "type": "uniq",
                    }
        return constraints
