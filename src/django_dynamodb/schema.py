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
            existing = resource.meta.client.describe_table(
                TableName=table_name
            )["Table"]
            # Idempotent rerun: GSIs may still be CREATING,
            # or missing after an interrupted creation.
            names = {
                g["IndexName"]
                for g in existing.get("GlobalSecondaryIndexes", [])
            }
            for name, hash_field, range_field in specs:
                if name in names:
                    self._wait_gsi(table_name, name, present=True)
                else:
                    self._add_gsi(model, name, hash_field, range_field)
            return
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
        elif was_indexed and not is_indexed:
            self._delete_gsi(model, f"{old_field.column}-index")
        if (
            old_field.get_internal_type()
            != new_field.get_internal_type()
            or old_field.null != new_field.null
        ):
            from .compiler import _from_dynamo, _null_sentinel, _to_dynamo

            def convert(item):
                if new_field.column not in item:
                    return None
                value = _from_dynamo(old_field, item[new_field.column])
                if value is None:
                    if new_field.null:
                        item[new_field.column] = _null_sentinel(new_field)
                    else:
                        del item[new_field.column]
                    return item
                item[new_field.column] = _to_dynamo(
                    new_field.get_prep_value(value)
                )
                return item

            # Changing the type of a GSI key column is a type
            # mismatch while the index exists: drop affected
            # GSIs, rewrite, then recreate them.
            affected = [
                (name, hash_field, range_field)
                for name, hash_field, range_field in index_specs(model)
                if new_field.column
                in (hash_field.column, range_field.column)
            ]
            for name, _, _ in affected:
                self._delete_gsi(model, name)
            self._rewrite(model, convert)
            for name, hash_field, range_field in affected:
                if hash_field.column == new_field.column:
                    hash_field = new_field
                if range_field.column == new_field.column:
                    range_field = new_field
                self._add_gsi(model, name, hash_field, range_field)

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
            # Rerun after a timeout: index may still be
            # CREATING. Wait for it to settle, never report
            # success early.
            self._wait_gsi(table_name, name, present=True)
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
        # DynamoDB Local requires AttributeDefinitions on
        # every GSI create, even for already-defined columns.
        definitions = []
        seen = set()
        for field in (hash_field, range_field):
            if field.column not in seen:
                seen.add(field.column)
                definitions.append({
                    "AttributeName": field.column,
                    "AttributeType": _attr_type(field),
                })
        kwargs = {
            "TableName": table_name,
            "AttributeDefinitions": definitions,
            "GlobalSecondaryIndexUpdates": [gsi],
        }
        client.update_table(**kwargs)
        self._wait_gsi(table_name, name, present=True)

    def _wait_gsi(self, table_name, index_name, present):
        """GSI create/delete is async; wait until it settles.

        Real AWS can take minutes. OPTIONS["gsi_wait_timeout"]
        seconds, default 900; expiry raises instead of
        reporting success before the index settles.
        """
        import time

        from django.db import OperationalError

        options = self.connection.settings_dict.get("OPTIONS") or {}
        timeout = float(options.get("gsi_wait_timeout", 900))
        deadline = time.monotonic() + timeout
        client = self._resource().meta.client
        while True:
            table = client.describe_table(TableName=table_name)["Table"]
            gsis = {
                g["IndexName"]: g.get("IndexStatus", "ACTIVE")
                for g in table.get("GlobalSecondaryIndexes", [])
            }
            if present and gsis.get(index_name) == "ACTIVE":
                return
            if not present and index_name not in gsis:
                return
            if time.monotonic() >= deadline:
                raise OperationalError(
                    f"GSI {index_name} on {table_name} did not "
                    f"settle within {timeout:g}s "
                    f"(status {gsis.get(index_name, 'absent')}); "
                    "raise OPTIONS gsi_wait_timeout and rerun "
                    "migrate."
                )
            time.sleep(min(2.0, max(0.1, deadline - time.monotonic())))

    # -- alteration (Task 3.4) -----------------------------------
    def _scan_items(self, table):
        items = []
        kwargs = {}
        while True:
            response = table.scan(**kwargs)
            items.extend(response.get("Items", []))
            if "LastEvaluatedKey" not in response:
                return items
            kwargs["ExclusiveStartKey"] = response["LastEvaluatedKey"]

    def _table(self, model):
        return self._resource().Table(self._table_name(model))

    def _rewrite(self, model, transform):
        """Scan and rewrite items where transform returns a dict."""
        table = self._table(model)
        pk_column = model._meta.pk.column
        for item in self._scan_items(table):
            new_item = transform(dict(item))
            if new_item is not None and new_item != item:
                table.put_item(Item=new_item)

    def _delete_gsi(self, model, name):
        client = self._resource().meta.client
        table_name = self._table_name(model)
        existing = client.describe_table(TableName=table_name)["Table"]
        names = {
            g["IndexName"]
            for g in existing.get("GlobalSecondaryIndexes", [])
        }
        if name not in names:
            return
        client.update_table(
            TableName=table_name,
            GlobalSecondaryIndexUpdates=[{"Delete": {"IndexName": name}}],
        )
        self._wait_gsi(table_name, name, present=False)

    def add_field(self, model, field):
        if getattr(field, "many_to_many", False):
            through = field.remote_field.through
            if through._meta.auto_created:
                self.create_model(through)
            return
        if field.has_default():
            default = field.get_default()
            from .compiler import _to_dynamo

            def fill(item):
                if field.column not in item:
                    if default is not None:
                        item[field.column] = _to_dynamo(
                            field.get_prep_value(default)
                        )
                    return item
                return None

            self._rewrite(model, fill)
        if getattr(field, "db_index", False) or getattr(
            field, "many_to_one", False
        ):
            self._add_gsi(model, f"{field.column}-index",
                          field, model._meta.pk)

    def remove_field(self, model, field):
        if getattr(field, "many_to_many", False):
            through = field.remote_field.through
            if through._meta.auto_created:
                self.delete_model(through)
            return
        if getattr(field, "db_index", False) or getattr(
            field, "many_to_one", False
        ):
            self._delete_gsi(model, f"{field.column}-index")

        def strip(item):
            if field.column in item:
                del item[field.column]
                return item
            return None

        self._rewrite(model, strip)

    def rename_field(self, model, old_field, new_field):
        was_indexed = getattr(old_field, "db_index", False) or getattr(
            old_field, "many_to_one", False
        )
        if was_indexed:
            self._delete_gsi(model, f"{old_field.column}-index")

        def move(item):
            if old_field.column in item:
                item[new_field.column] = item.pop(old_field.column)
                return item
            return None

        self._rewrite(model, move)
        if was_indexed:
            self._add_gsi(model, f"{new_field.column}-index",
                          new_field, model._meta.pk)

    def add_index(self, model, index):
        if getattr(index, "expressions", None):
            raise NotSupportedError(
                "Indexes with expressions are not supported by "
                "the DynamoDB backend."
            )
        fields = [model._meta.get_field(name) for name in index.fields]
        range_field = fields[1] if len(fields) > 1 else model._meta.pk
        self._add_gsi(model, index.name, fields[0], range_field)

    def remove_index(self, model, index):
        self._delete_gsi(model, index.name)

    def add_constraint(self, model, constraint):
        from django.db import IntegrityError

        from .compiler import _check_constraints, _claim_shadows

        if constraint.__class__.__name__ == "UniqueConstraint":
            # Claim shadows for existing rows; a duplicate in
            # existing data fails the migration loudly.
            for item in self._scan_items(self._table(model)):
                _claim_shadows(self.connection, model, item)
        elif constraint.__class__.__name__ == "CheckConstraint":
            for item in self._scan_items(self._table(model)):
                _check_constraints(model, item)
        else:
            raise NotSupportedError(
                f"Constraint {constraint.__class__.__name__} is not "
                "supported by the DynamoDB backend."
            )

    def remove_constraint(self, model, constraint):
        from .compiler import _release_shadows, _shadow_key

        if constraint.__class__.__name__ != "UniqueConstraint":
            return
        fields = [model._meta.get_field(name) for name in constraint.fields]
        keys = []
        for item in self._scan_items(self._table(model)):
            key = _shadow_key(model, constraint.name, fields, item)
            if key:
                keys.append(key)
        _release_shadows(self.connection, keys)

    def execute_sql(self, sql, params=()):
        raise NotSupportedError(
            "RunSQL is not supported by the DynamoDB backend; "
            "use RunPython with the ORM instead."
        )
