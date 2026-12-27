"""Schema editor: CreateModel/DeleteModel as DynamoDB tables.

Conventions (Task 3.3 decisions):
- One prefixed table per model, HASH on the PK, no sort key
  on the base table.
- FK and db_index=True fields get a GSI ``<column>-index``
  with HASH on the column and RANGE on the PK.
- Meta.indexes become GSIs with HASH on the first field
  and RANGE on the second (or the PK); condition makes a
  sparse GSI, expressions are refused.
- Billing is on-demand by default; provisioned capacity is
  configurable via DATABASES OPTIONS and applies to the
  table and every GSI.
- GSI projection defaults to KEYS_ONLY and is configurable
  per index via OPTIONS["GSI_PROJECTION"].
- More than 20 GSIs on one table is a clear migration
  error, never a silent Scan fallback.
"""

from django.db import NotSupportedError
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

MAX_GSIS = 20


def _attr_type(field):
    target = getattr(field, "target_field", field)
    internal = target.get_internal_type()
    if internal in (
        "AutoField", "BigAutoField", "SmallAutoField",
        "IntegerField", "BigIntegerField", "SmallIntegerField",
        "DecimalField", "FloatField",
    ):
        return "N"
    if internal == "BinaryField":
        return "B"
    return "S"


def index_specs(model):
    """(name, hash_field, range_field) per GSI for a model."""
    specs = []
    seen = set()
    for field in model._meta.fields:
        is_fk = getattr(field, "many_to_one", False)
        if is_fk or getattr(field, "db_index", False):
            if field.primary_key:
                continue
            name = f"{field.column}-index"
            if name in seen:
                continue
            seen.add(name)
            specs.append((name, field, model._meta.pk))
    for index in model._meta.indexes:
        if getattr(index, "expressions", None):
            raise NotSupportedError(
                "Meta.indexes with expressions are not supported "
                "by the DynamoDB backend."
            )
        fields = [model._meta.get_field(name) for name in index.fields]
        name = index.name or "_".join(f.column for f in fields) + "-index"
        range_field = fields[1] if len(fields) > 1 else model._meta.pk
        specs.append((name, fields[0], range_field))
    return specs


class DatabaseSchemaEditor(BaseDatabaseSchemaEditor):
    atomic_migration = False


    # -- helpers -------------------------------------------------
    def _options(self):
        return self.connection.settings_dict.get("OPTIONS") or {}

    def _table_name(self, model):
        prefix = self.connection.settings_dict.get("PREFIX_NAME") or ""
        name = model._meta.db_table
        return f"{prefix}_{name}" if prefix else name

    def _billing_kwargs(self):
        options = self._options()
        mode = options.get("BILLING_MODE", "PAY_PER_REQUEST")
        if mode == "PAY_PER_REQUEST":
            return {"BillingMode": "PAY_PER_REQUEST"}, None
        if mode == "PROVISIONED":
            throughput = {
                "ReadCapacityUnits": int(options.get("READ_CAPACITY", 5)),
                "WriteCapacityUnits": int(options.get("WRITE_CAPACITY", 5)),
            }
            return {"BillingMode": "PROVISIONED",
                    "ProvisionedThroughput": throughput}, throughput
        raise NotSupportedError(f"Unknown BILLING_MODE {mode!r}.")

    def _projection(self, index_name):
        config = self._options().get("GSI_PROJECTION", "KEYS_ONLY")
        if isinstance(config, dict):
            config = config.get(index_name, "KEYS_ONLY")
        if config in ("KEYS_ONLY", "ALL"):
            return {"ProjectionType": config}
        if isinstance(config, (list, tuple)):
            return {"ProjectionType": "INCLUDE",
                    "NonKeyAttributes": list(config)}
        raise NotSupportedError(
            f"Unknown GSI_PROJECTION {config!r} for {index_name}."
        )

    def _resource(self):
        self.connection.ensure_connection()
        return self.connection.connection

    def _ensure_aux_tables(self, resource):
        prefix = self.connection.settings_dict.get("PREFIX_NAME") or ""
        billing, throughput = self._billing_kwargs()
        for suffix, key in (("counters", "name"), ("unique", "key")):
            name = f"{prefix}_{suffix}" if prefix else suffix
            try:
                resource.meta.client.describe_table(TableName=name)
                continue
            except resource.meta.client.exceptions.ResourceNotFoundException:
                pass
            kwargs = {
                "TableName": name,
                "KeySchema": [{"AttributeName": key, "KeyType": "HASH"}],
                "AttributeDefinitions": [
                    {"AttributeName": key, "AttributeType": "S"}
                ],
                **billing,
            }
            resource.create_table(**kwargs)

    # -- operations ----------------------------------------------
    def create_model(self, model):
        specs = index_specs(model)
        if len(specs) > MAX_GSIS:
            raise NotSupportedError(
                f"{model._meta.label} needs {len(specs)} GSIs; "
                f"DynamoDB allows at most {MAX_GSIS} per table. "
                "Reduce indexed fields instead of falling back "
                "to Scan."
            )
        resource = self._resource()
        table_name = self._table_name(model)
        try:
            resource.meta.client.describe_table(TableName=table_name)
            return  # idempotent: table already exists
        except resource.meta.client.exceptions.ResourceNotFoundException:
            pass
        pk = model._meta.pk
        definitions = {}

        def define(field):
            definitions[field.column] = {
                "AttributeName": field.column,
                "AttributeType": _attr_type(field),
            }

        define(pk)
        billing, throughput = self._billing_kwargs()
        gsis = []
        for name, hash_field, range_field in specs:
            define(hash_field)
            define(range_field)
            gsi = {
                "IndexName": name,
                "KeySchema": [
                    {"AttributeName": hash_field.column, "KeyType": "HASH"},
                    {"AttributeName": range_field.column, "KeyType": "RANGE"},
                ],
                "Projection": self._projection(name),
            }
            if throughput is not None:
                gsi["ProvisionedThroughput"] = throughput
            gsis.append(gsi)
        kwargs = {
            "TableName": table_name,
            "KeySchema": [
                {"AttributeName": pk.column, "KeyType": "HASH"}
            ],
            "AttributeDefinitions": list(definitions.values()),
            **billing,
        }
        if gsis:
            kwargs["GlobalSecondaryIndexes"] = gsis
        table = resource.create_table(**kwargs)
        table.wait_until_exists()
        self._ensure_aux_tables(resource)
        # M2M through tables are models of their own.
        for field in model._meta.many_to_many:
            through = field.remote_field.through
            if through._meta.auto_created:
                self.create_model(through)

    def delete_model(self, model):
        resource = self._resource()
        for field in model._meta.many_to_many:
            through = field.remote_field.through
            if through._meta.auto_created:
                self.delete_model(through)
        table = resource.Table(self._table_name(model))
        try:
            table.delete()
            table.wait_until_not_exists()
        except resource.meta.client.exceptions.ResourceNotFoundException:
            pass

    def alter_field(self, model, old_field, new_field, strict=False):
        # DynamoDB is schemaless for non-key attributes, so most
        # AlterField operations are metadata-only. A newly
        # indexed field needs its GSI created; rewrites and
        # renames are Task 3.4.
        was_indexed = getattr(old_field, "db_index", False) or getattr(
            old_field, "many_to_one", False
        )
        is_indexed = getattr(new_field, "db_index", False) or getattr(
            new_field, "many_to_one", False
        )
        if is_indexed and not was_indexed:
            self._add_gsi(model, f"{new_field.column}-index",
                          new_field, model._meta.pk)

    def _add_gsi(self, model, name, hash_field, range_field):
        resource = self._resource()
        client = resource.meta.client
        table_name = self._table_name(model)
        existing = client.describe_table(TableName=table_name)["Table"]
        names = {
            g["IndexName"]
            for g in existing.get("GlobalSecondaryIndexes", [])
        }
        if name in names:
            return
        if len(names) >= MAX_GSIS:
            raise NotSupportedError(
                f"{model._meta.label} already has {MAX_GSIS} GSIs; "
                "DynamoDB allows no more per table."
            )
        billing, throughput = self._billing_kwargs()
        gsi = {
            "Create": {
                "IndexName": name,
                "KeySchema": [
                    {"AttributeName": hash_field.column, "KeyType": "HASH"},
                    {"AttributeName": range_field.column,
                     "KeyType": "RANGE"},
                ],
                "Projection": self._projection(name),
            }
        }
        if throughput is not None:
            gsi["Create"]["ProvisionedThroughput"] = throughput
        definitions = []
        known = {
            d["AttributeName"]
            for d in existing.get("AttributeDefinitions", [])
        }
        for field in (hash_field, range_field):
            if field.column not in known:
                definitions.append({
                    "AttributeName": field.column,
                    "AttributeType": _attr_type(field),
                })
        kwargs = {
            "TableName": table_name,
            "GlobalSecondaryIndexUpdates": [gsi],
        }
        if definitions:
            kwargs["AttributeDefinitions"] = definitions
        client.update_table(**kwargs)
        resource.Table(table_name).wait_until_exists()
