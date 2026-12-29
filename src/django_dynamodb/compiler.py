"""Spike compiler: translate the ORM query tree to DynamoDB operations.

This module is the Task 0.2 spike. It proves that a Django database
backend can intercept queries by replacing ``compiler_module`` and
reading ``django.db.models.sql.Query`` objects (WhereNode trees, lookups,
joins in ``alias_map``, ordering and slicing) instead of generating SQL
and parsing it back. No SQL is generated or parsed anywhere here.

Scope of the spike, deliberately narrow:

- ``create`` through the insert compiler, with an atomic counter table
  for auto primary keys.
- ``get`` by primary key through GetItem.
- ``filter`` by an indexed foreign key through a GSI Query (this is also
  the reverse-relation path), and by non-indexed fields through a
  paginated Scan with in-memory predicate evaluation.
- ``filter`` traversing one foreign key (``author__name=...``) by
  resolving matching related primary keys first.
- ``order_by`` and slicing in memory, ``count`` as a Count annotation.
- ``select_related`` for one level through BatchGetItem.

Everything else raises ``NotSupportedError`` with an explicit message
instead of silently returning wrong results. See
``docs/compiler-spike.md`` for what the query tree exposes, what it does
not, and the costs this design hides if left unguarded.
"""

import datetime
import logging
import uuid
from decimal import Decimal

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from django.db import IntegrityError, NotSupportedError
from django.db.models import Case, Count, Value
from django.db.models.expressions import Col, OrderBy
from django.db.models.lookups import Lookup
from django.db.models.sql.compiler import SQLCompiler as BaseSQLCompiler
from django.db.models.sql.compiler import SQLInsertCompiler as BaseInsertCompiler
from django.db.models.sql.constants import CURSOR, MULTI, NO_RESULTS, SINGLE
from django.db.models.sql.where import NothingNode, WhereNode

from .base import dedupe_transact_items

logger = logging.getLogger("django.db.backends.dynamodb")
_warned_scans = set()

COUNTER_TABLE_SUFFIX = "counters"


def table_name_for(connection, model):
    prefix = connection.settings_dict.get("NAME") or ""
    db_table = model._meta.db_table
    return f"{prefix}_{db_table}" if prefix else db_table


def _resource(connection):
    connection.ensure_connection()
    return connection.connection


def _to_dynamo(value):
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    return value


NULL_SENTINEL = "\x00__null__"


def _null_sentinel(field):
    target = getattr(field, "target_field", field)
    if target.get_internal_type() in (
        "IntegerField", "BigIntegerField", "SmallIntegerField",
        "DecimalField", "FloatField", "AutoField", "BigAutoField",
    ):
        return Decimal("-999999999999999999999")
    return NULL_SENTINEL


def _indexed_columns(model):
    columns = set()
    for field in model._meta.fields:
        if getattr(field, "many_to_one", False) or getattr(
            field, "db_index", False
        ):
            columns.add(field.column)
    for index in model._meta.indexes:
        for name in index.fields:
            columns.add(model._meta.get_field(name).column)
    return columns


def _from_dynamo(field, value):
    if field is not None and getattr(field, "null", False):
        if value == _null_sentinel(field):
            return None
    if isinstance(value, str) and field is not None:
        target = getattr(field, "target_field", field)
        internal = target.get_internal_type()
        if internal == "UUIDField":
            return uuid.UUID(value)
        if internal == "DateTimeField":
            return datetime.datetime.fromisoformat(value)
        if internal == "DateField":
            return datetime.date.fromisoformat(value)
        if internal == "TimeField":
            return datetime.time.fromisoformat(value)
    if isinstance(value, Decimal):
        internal = field.get_internal_type() if field is not None else None
        if internal in ("AutoField", "BigAutoField", "SmallAutoField",
                        "IntegerField", "BigIntegerField", "SmallIntegerField",
                        "PositiveIntegerField", "PositiveBigIntegerField",
                        "PositiveSmallIntegerField"):
            return int(value)
        if internal == "FloatField":
            return float(value)
        if value == value.to_integral_value():
            return int(value)
    return value


def _consistent(connection):
    options = connection.settings_dict.get("OPTIONS") or {}
    return bool(options.get("consistent_read"))


def _scan_all(table, consistent=False):
    items = []
    kwargs = {"ConsistentRead": True} if consistent else {}
    while True:
        response = table.scan(**kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            return items
        kwargs["ExclusiveStartKey"] = last_key


def _query_all(table, index_name, key_name, key_value):
    items = []
    kwargs = {
        "IndexName": index_name,
        "KeyConditionExpression": Key(key_name).eq(_to_dynamo(key_value)),
    }
    while True:
        response = table.query(**kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            return items
        kwargs["ExclusiveStartKey"] = last_key


def _apply_lookup(lookup_name, value, rhs):
    if isinstance(rhs, uuid.UUID):
        rhs = str(rhs)
    if isinstance(value, uuid.UUID):
        value = str(value)
    if isinstance(rhs, (list, tuple)):
        rhs = [str(item) if isinstance(item, uuid.UUID) else item
               for item in rhs]
    if isinstance(value, Decimal) and value == value.to_integral_value():
        value = int(value)
    if isinstance(rhs, Decimal) and rhs == rhs.to_integral_value():
        rhs = int(rhs)
    if lookup_name == "isnull":
        return (value is None) == bool(rhs)
    if value is None:
        return lookup_name == "exact" and rhs is None
    if lookup_name == "exact":
        return value == rhs
    if lookup_name == "iexact":
        return str(value).lower() == str(rhs).lower()
    if lookup_name == "in":
        return value in rhs
    if lookup_name == "range":
        return rhs[0] <= value <= rhs[1]
    if lookup_name == "gt":
        return value > rhs
    if lookup_name == "gte":
        return value >= rhs
    if lookup_name == "lt":
        return value < rhs
    if lookup_name == "lte":
        return value <= rhs
    if lookup_name == "contains":
        return rhs in value
    if lookup_name == "icontains":
        return str(rhs).lower() in str(value).lower()
    if lookup_name == "startswith":
        return str(value).startswith(str(rhs))
    if lookup_name == "istartswith":
        return str(value).lower().startswith(str(rhs).lower())
    if lookup_name == "endswith":
        return str(value).endswith(str(rhs))
    if lookup_name == "iendswith":
        return str(value).lower().endswith(str(rhs).lower())
    raise NotSupportedError(
        f"Lookup {lookup_name!r} is not supported by the DynamoDB backend."
    )


def _validate_count(aggregate, model):
    """Only Count('*') and Count(pk) are honest in the spike.

    Count with distinct, with a filter, or over a nullable field has
    different semantics from counting rows, so it refuses explicitly
    until Phase 3 implements it properly.
    """
    if not isinstance(aggregate, Count):
        raise NotSupportedError(
            f"Aggregate {type(aggregate).__name__} is not supported "
            "by the spike; only Count is."
        )
    if aggregate.distinct:
        raise NotSupportedError(
            "Count(distinct=True) is not supported by the spike yet."
        )
    if aggregate.filter is not None:
        raise NotSupportedError(
            "Count(filter=...) is not supported by the spike yet."
        )
    source = aggregate.get_source_expressions()[0]
    if isinstance(source, Col) and source.target.column != model._meta.pk.column:
        raise NotSupportedError(
            "Count over a field other than the primary key is not "
            "supported by the spike yet, because nullable fields count "
            "only non-null values."
        )
    if not isinstance(source, Col) and source != "*":
        # Star expression for Count('*'); anything else is unsupported.
        if type(source).__name__ != "Star":
            raise NotSupportedError(
                "Only Count('*') and Count of the primary key are "
                "supported by the spike."
            )


def _eval_expression(expression, item, model):
    """Evaluate a Django expression against one item (Task 4.2)."""
    name = expression.__class__.__name__
    if name == "Value":
        return expression.value
    if name == "F":
        field = model._meta.get_field(expression.name)
        return _from_dynamo(field, item.get(field.column))
    if name == "ColPairs":
        return tuple(
            _from_dynamo(target, item.get(target.column))
            for target in expression.targets
        )
    if name == "DatabaseDefault":
        return _eval_expression(expression.expression, item, model)
    if isinstance(expression, Col):
        field = expression.target
        return _from_dynamo(field, item.get(field.column))
    if name == "CombinedExpression":
        left = _eval_expression(expression.lhs, item, model)
        right = _eval_expression(expression.rhs, item, model)
        if left is None or right is None:
            return None
        connector = expression.connector
        if connector == "+":
            return left + right
        if connector == "-":
            return left - right
        if connector == "*":
            return left * right
        if connector == "/":
            return left / right
        if connector == "%":
            return left % right
        raise NotSupportedError(
            f"Operator {connector!r} is not supported."
        )
    if name == "Case":
        for when in expression.cases:
            if _eval_q(when.condition, model, item):
                return _eval_expression(when.result, item, model)
        if expression.default is not None:
            return _eval_expression(expression.default, item, model)
        return None
    if name == "Coalesce":
        for source in expression.source_expressions:
            value = _eval_expression(source, item, model)
            if value is not None:
                return value
        return None
    if name == "Cast":
        value = _eval_expression(
            expression.source_expressions[0], item, model
        )
        if value is None:
            return None
        internal = expression.output_field.get_internal_type()
        if internal in ("IntegerField", "BigIntegerField",
                        "SmallIntegerField"):
            return int(value)
        if internal in ("FloatField", "DecimalField"):
            return float(value)
        return str(value)
    if name.startswith("Extract"):
        value = _eval_expression(
            expression.source_expressions[0], item, model
        )
        if value is None:
            return None
        if isinstance(value, str):
            import datetime as _dt
            value = _dt.datetime.fromisoformat(value)
        attr = {
            "ExtractYear": "year", "ExtractMonth": "month",
            "ExtractDay": "day", "ExtractHour": "hour",
            "ExtractMinute": "minute", "ExtractSecond": "second",
            "ExtractWeekDay": None, "ExtractQuarter": None,
        }.get(name)
        if name == "ExtractWeekDay":
            return value.isoweekday() % 7 + 1
        if name == "ExtractQuarter":
            return (value.month - 1) // 3 + 1
        if attr is None:
            raise NotSupportedError(
                f"Expression {name} is not supported by the "
                "DynamoDB backend."
            )
        return getattr(value, attr)
    if name == "Now":
        import datetime as _dt
        from django.utils import timezone
        return timezone.now()
    if name in ("Lower", "Upper", "Length", "Abs", "Concat"):
        values = [
            _eval_expression(source, item, model)
            for source in expression.source_expressions
        ]
        if name == "Concat":
            return "".join("" if v is None else str(v) for v in values)
        value = values[0]
        if value is None:
            return None
        if name == "Lower":
            return str(value).lower()
        if name == "Upper":
            return str(value).upper()
        if name == "Length":
            return len(value)
        return abs(value)
    raise NotSupportedError(
        f"Expression {name} is not supported by the DynamoDB "
        "backend."
    )


def _static_where(node):
    """Tri-state static evaluation: True, False or None."""
    if isinstance(node, NothingNode):
        return False
    if isinstance(node, Lookup):
        if node.lookup_name == "in" and not node.rhs:
            return False
        return None
    if not isinstance(node, WhereNode):
        return None
    values = [_static_where(child) for child in node.children]
    if node.connector == "OR":
        result = True if any(v is True for v in values) else (
            False if values and all(v is False for v in values) else None
        )
    else:
        result = False if any(v is False for v in values) else (
            True if values and all(v is True for v in values) else None
        )
    if result is not None and node.negated:
        return not result
    return result


class _WhereEvaluator:
    """Evaluate a WhereNode tree against DynamoDB items, in memory."""

    def __init__(self, compiler):
        self.compiler = compiler
        self.query = compiler.query
        self.base_alias = self.query.get_initial_alias()
        self._related_pk_cache = {}

    def matches(self, item):
        return self._eval_node(self.query.where, item)

    def _eval_node(self, node, item):
        if not isinstance(node, WhereNode):
            raise NotSupportedError(
                f"Unsupported where node {type(node).__name__} in DynamoDB backend."
            )
        results = []
        for child in node.children:
            if isinstance(child, WhereNode):
                results.append(self._eval_node(child, item))
            elif isinstance(child, NothingNode):
                # Impossible condition, e.g. pk__in=[].
                results.append(False)
            elif isinstance(child, Lookup):
                if child.lhs.__class__.__name__ in (
                    "Count", "Sum", "Avg", "Min", "Max",
                ):
                    # Having clause on an annotation; evaluated
                    # after grouping, not per item.
                    results.append(True)
                else:
                    results.append(self._eval_lookup(child, item))
            else:
                raise NotSupportedError(
                    f"Unsupported where child {type(child).__name__} "
                    "in DynamoDB backend."
                )
        if not results:
            result = True
        elif node.connector == "OR":
            result = any(results)
        else:
            result = all(results)
        return not result if node.negated else result

    def _rhs_value(self, lookup):
        rhs = lookup.rhs
        field = lookup.lhs.target
        if hasattr(rhs, "pk"):
            rhs = rhs.pk
        if isinstance(rhs, (list, tuple)):
            rhs = [getattr(v, "pk", v) for v in rhs]
        try:
            return field.get_prep_value(rhs)
        except Exception:
            return rhs

    def _eval_lookup(self, lookup, item):
        lhs = lookup.lhs
        if not isinstance(lhs, Col):
            # Expression on the left, e.g. filter(pages__gt=F("x"))
            # resolves the other way; annotate-style expressions
            # arrive here as the lhs itself.
            value = _eval_expression(lhs, item, self.query.model)
            rhs = lookup.rhs
            if hasattr(rhs, "resolve_expression"):
                rhs = _eval_expression(rhs, item, self.query.model)
            return _apply_lookup(lookup.lookup_name, value, rhs)
        if lookup.rhs.__class__.__name__ in ("Query", "QuerySet"):
            # Subquery, e.g. has_perm() permission lookup:
            # evaluate it once and test membership.
            cache_key = ("subquery", id(lookup))
            if cache_key not in self._related_pk_cache:
                sub = (
                    lookup.rhs.query.clone()
                    if lookup.rhs.__class__.__name__ == "QuerySet"
                    else lookup.rhs.clone()
                )
                compiler = sub.get_compiler(
                    using=self.compiler.connection.alias
                )
                rows = compiler.execute_sql()
                flat = [row for chunk in rows for row in chunk]
                self._related_pk_cache[cache_key] = [
                    row[0] for row in flat
                ]
            values = self._related_pk_cache[cache_key]
            if lhs.alias != self.base_alias:
                matching = self._chain_matching_base_pks(
                    lookup, rhs_override=values
                )
                pk_field = self.query.model._meta.pk
                own = _from_dynamo(pk_field, item.get(pk_field.column))
                return own in matching
            value = _from_dynamo(lhs.target, item.get(lhs.target.column))
            return _apply_lookup(lookup.lookup_name, value, values)
        if hasattr(lookup.rhs, "resolve_expression"):
            value = _from_dynamo(lhs.target, item.get(lhs.target.column))
            rhs = _eval_expression(
                lookup.rhs, item, self.query.model
            )
            return _apply_lookup(lookup.lookup_name, value, rhs)
        rhs = self._rhs_value(lookup)
        if isinstance(rhs, (list, tuple)):
            rhs = [getattr(v, "pk", v) for v in rhs]
        if lhs.alias == self.base_alias:
            value = _from_dynamo(lhs.target, item.get(lhs.target.column))
            return _apply_lookup(lookup.lookup_name, value, rhs)
        # Related traversal, any depth: resolve the set of
        # base primary keys reachable through the join chain
        # (has_perm walks four joins), then test membership.
        matching = self._chain_matching_base_pks(lookup)
        pk_field = self.query.model._meta.pk
        own_value = _from_dynamo(pk_field, item.get(pk_field.column))
        return own_value in matching

    def _alias_model(self, alias):
        if alias == self.base_alias:
            return self.query.model
        join = self.query.alias_map[alias]
        field = join.join_field
        if hasattr(field, "column"):
            return field.related_model
        return field.related_model

    def _query_model_by(self, model, field, values):
        """GSI Query per value, in parallel; None if no index."""
        if not (
            getattr(field, "many_to_one", False)
            or getattr(field, "db_index", False)
            or field.primary_key
        ):
            return None
        resource = _resource(self.compiler.connection)
        table_name = table_name_for(self.compiler.connection, model)
        table = resource.Table(table_name)
        if field.primary_key:
            keys = [
                {field.column: _to_dynamo(field.get_prep_value(value))}
                for value in dict.fromkeys(values)
            ]
            rows = []
            for start in range(0, len(keys), 100):
                response = resource.batch_get_item(
                    RequestItems={table_name: {
                        "Keys": keys[start:start + 100],
                    }}
                )
                rows.extend(
                    response["Responses"].get(table_name, [])
                )
            return self.compiler._apply_overlay(
                rows, table_name, model._meta.pk.column
            )
        index_name = f"{field.column}-index"

        def fetch(value):
            return _query_all(
                table, index_name, field.column,
                _to_dynamo(field.get_prep_value(value)),
            )

        values = list(dict.fromkeys(values))
        if len(values) <= 1:
            rows = fetch(values[0]) if values else []
        else:
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(
                max_workers=min(8, len(values))
            ) as pool:
                rows = [
                    row
                    for chunk in pool.map(fetch, values)
                    for row in chunk
                ]
        return self.compiler._apply_overlay(
            rows, table_name, model._meta.pk.column
        )

    def _scan_model(self, model):
        resource = _resource(self.compiler.connection)
        table_name = table_name_for(self.compiler.connection, model)
        table = resource.Table(table_name)
        return self.compiler._apply_overlay(
            _scan_all(table), table_name, model._meta.pk.column
        )

    def _chain_matching_base_pks(self, lookup, rhs_override=None):
        cache_key = ("chain", id(lookup), rhs_override is not None)
        if cache_key in self._related_pk_cache:
            return self._related_pk_cache[cache_key]
        alias = lookup.lhs.alias
        model = self._alias_model(alias)
        rhs = rhs_override if rhs_override is not None else self._rhs_value(lookup)
        if isinstance(rhs, (list, tuple)):
            rhs = [getattr(v, "pk", v) for v in rhs]
        pk_field = model._meta.pk
        rows = None
        if lookup.lookup_name == "exact":
            rows = self._query_model_by(
                model, lookup.lhs.target, [rhs]
            )
        if rows is None:
            rows = self._scan_model(model)
        current = {
            _from_dynamo(pk_field, row.get(pk_field.column))
            for row in rows
            if _apply_lookup(
                lookup.lookup_name,
                _from_dynamo(
                    lookup.lhs.target,
                    row.get(lookup.lhs.target.column),
                ),
                rhs,
            )
        }
        while alias != self.base_alias:
            join = self.query.alias_map[alias]
            parent_alias = join.parent_alias
            parent_model = self._alias_model(parent_alias)
            parent_pk = parent_model._meta.pk
            field = join.join_field
            if hasattr(field, "column"):
                # FK lives on the parent model pointing at the
                # current alias: parent rows whose FK is in the
                # current set.
                rows = self._query_model_by(
                    parent_model, field, current
                )
                if rows is None:
                    rows = self._scan_model(parent_model)
                current = {
                    _from_dynamo(parent_pk, row.get(parent_pk.column))
                    for row in rows
                    if _from_dynamo(field, row.get(field.column))
                    in current
                }
            else:
                # Reverse/M2M: FK lives on the current model
                # pointing at the parent.
                fk = field.field
                rows = self._query_model_by(model, pk_field, current)
                if rows is None:
                    rows = self._scan_model(model)
                current = {
                    _from_dynamo(fk, row.get(fk.column))
                    for row in rows
                    if _from_dynamo(pk_field, row.get(pk_field.column))
                    in current
                }
            alias = parent_alias
            model = parent_model
            pk_field = parent_pk
        self._related_pk_cache[cache_key] = current
        return current

UNIQUE_TABLE_SUFFIX = "unique"


def _unique_specs(model):
    """Unique declarations: field unique, unique_together, UniqueConstraint."""
    specs = []
    for field in model._meta.fields:
        if getattr(field, "unique", False) and not field.primary_key:
            specs.append((field.name, (field,)))
    for fields in model._meta.unique_together:
        specs.append(
            ("_".join(fields),
             tuple(model._meta.get_field(name) for name in fields))
        )
    for constraint in model._meta.constraints:
        if constraint.__class__.__name__ == "UniqueConstraint" and not getattr(
            constraint, "condition", None
        ):
            specs.append(
                (constraint.name,
                 tuple(model._meta.get_field(name)
                       for name in constraint.fields))
            )
    return specs


def _shadow_key(model, spec_name, fields, item):
    values = []
    for field in fields:
        value = item.get(field.column)
        if value is None:
            # SQL semantics: NULLs are distinct, no shadow item.
            return None
        values.append(str(value))
    return "|".join([model._meta.label, spec_name] + values)


def _iexact_keys(model, item):
    """Lowercase shadow keys for single-field string uniques.

    Lets username__iexact resolve without Scan; the item
    is an index entry, not a uniqueness claim.
    """
    keys = []
    for spec_name, fields in _unique_specs(model):
        if len(fields) != 1:
            continue
        value = item.get(fields[0].column)
        if isinstance(value, str):
            keys.append(
                f"{model._meta.label}|{spec_name}|iexact|"
                f"{value.lower()}"
            )
    return keys


def _all_shadow_keys(model, item):
    keys = {
        key
        for spec_name, fields in _unique_specs(model)
        if (key := _shadow_key(model, spec_name, fields, item))
    }
    return keys | set(_iexact_keys(model, item))


def _unique_table(connection):
    prefix = connection.settings_dict.get("NAME") or ""
    name = f"{prefix}_{UNIQUE_TABLE_SUFFIX}" if prefix else UNIQUE_TABLE_SUFFIX
    return _resource(connection).Table(name)


def _claim_shadows(connection, model, item):
    """Conditional PutItem per unique spec; rollback on conflict."""
    claimed = []
    table = None
    for spec_name, fields in _unique_specs(model):
        key = _shadow_key(model, spec_name, fields, item)
        if key is None:
            continue
        if table is None:
            table = _unique_table(connection)
        if connection.buffering:
            connection.buffer_write({"Put": {
                "TableName": table.name,
                "Item": connection.serialize_item(
                    {"key": key, "pk": str(item.get(model._meta.pk.column))}
                ),
                "ConditionExpression": "attribute_not_exists(#k)",
                "ExpressionAttributeNames": {"#k": "key"},
            }}, identity=(table.name, "key", key))
            claimed.append(key)
            continue
        try:
            table.put_item(
                Item={
                    "key": key,
                    "pk": str(item.get(model._meta.pk.column)),
                },
                ConditionExpression="attribute_not_exists(#k)",
                ExpressionAttributeNames={"#k": "key"},
            )
            claimed.append(key)
        except ClientError as error:
            if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
            _release_shadows(connection, claimed)
            raise IntegrityError(
                f"Duplicate value for unique constraint {spec_name!r} "
                f"on {model._meta.label}."
            ) from error
    for key in _iexact_keys(model, item):
        if table is None:
            table = _unique_table(connection)
        payload = {
            "key": key,
            "pk": str(item.get(model._meta.pk.column)),
        }
        if connection.buffering:
            connection.buffer_write({"Put": {
                "TableName": table.name,
                "Item": connection.serialize_item(payload),
            }}, identity=(table.name, "key", key))
        else:
            table.put_item(Item=payload)
        claimed.append(key)
    return claimed


def _release_shadows(connection, keys):
    if not keys:
        return
    table = _unique_table(connection)
    for key in keys:
        if connection.buffering:
            connection.buffer_write({"Delete": {
                "TableName": table.name,
                "Key": connection.serialize_item({"key": key}),
            }}, identity=(table.name, "key", key))
        else:
            table.delete_item(Key={"key": key})


def _check_constraints(model, item):
    """CheckConstraint evaluated client-side before writing."""
    for constraint in model._meta.constraints:
        if constraint.__class__.__name__ != "CheckConstraint":
            continue
        if not _eval_q(constraint.condition, model, item):
            raise IntegrityError(
                f"Check constraint {constraint.name!r} violated "
                f"on {model._meta.label}."
            )


def _eval_q(q, model, item):
    results = []
    for child in q.children:
        if hasattr(child, "children"):
            results.append(_eval_q(child, model, item))
        elif isinstance(child, Lookup):
            field = child.lhs.target
            value = _from_dynamo(field, item.get(field.column))
            results.append(
                _apply_lookup(child.lookup_name, value, child.rhs)
            )
        else:
            key, rhs = child
            parts = key.split("__")
            field = model._meta.get_field(parts[0])
            lookup = parts[1] if len(parts) > 1 else "exact"
            value = _from_dynamo(field, item.get(field.column))
            results.append(_apply_lookup(lookup, value, rhs))
    result = any(results) if q.connector == "OR" else all(results)
    return not result if q.negated else result


def _fk_checks(connection, model, item):
    """ConditionCheck per non-null FK, unless disabled in OPTIONS."""
    options = connection.settings_dict.get("OPTIONS") or {}
    if not options.get("fk_integrity_check", True):
        return []
    prefix = connection.settings_dict.get("NAME") or ""
    checks = []
    for field in model._meta.fields:
        if not getattr(field, "many_to_one", False):
            continue
        value = item.get(field.column)
        if value is None:
            continue
        target = field.related_model
        table_name = target._meta.db_table
        if prefix:
            table_name = f"{prefix}_{table_name}"
        pk_column = target._meta.pk.column
        checks.append(({
            "ConditionCheck": {
                "TableName": table_name,
                "Key": connection.serialize_item({pk_column: value}),
                "ConditionExpression": "attribute_exists(#pk)",
                "ExpressionAttributeNames": {"#pk": pk_column},
            }
        }, (table_name, pk_column,
            str(connection.serialize_item({pk_column: value})[pk_column]))))
    return checks


def _transact_or_buffer(connection, transact_items, overlay=None):
    """Buffer inside atomic(); otherwise one TransactWriteItems."""
    if connection.buffering:
        for index, (item, identity) in enumerate(transact_items):
            connection.buffer_write(
                item,
                overlay if index == len(transact_items) - 1 else None,
                identity=identity,
            )
        return
    client = connection.transact_client()
    try:
        client.transact_write_items(
            TransactItems=dedupe_transact_items(transact_items)
        )
    except client.exceptions.TransactionCanceledException as exc:
        raise IntegrityError(
            "Write canceled by DynamoDB (condition check "
            f"failed): {exc}"
        ) from exc


class SQLCompiler(BaseSQLCompiler):
    """Read compiler for the spike. See module docstring for scope."""

    def _record_plan(self, plan):
        self.connection.last_query_plan = plan
        logger.debug("dynamodb query plan: %s", plan)
        if self.connection.queries_logged:
            self.connection.queries_log.append(
                {"sql": f"dynamodb {plan}", "time": "0.000"}
            )

    def _top_level_in_lookups(self, base_alias):
        found = []

        def visit(node):
            if not isinstance(node, WhereNode) or node.negated:
                return
            if node.connector != "AND":
                return
            for child in node.children:
                if isinstance(child, WhereNode):
                    visit(child)
                elif (
                    isinstance(child, Lookup)
                    and child.lookup_name == "in"
                    and isinstance(child.lhs, Col)
                    and child.lhs.alias == base_alias
                ):
                    found.append(child)

        visit(self.query.where)
        return found

    def _top_level_exact_lookups(self, base_alias):
        """Exact lookups on the base table joined by AND at the top level."""
        found = []

        def visit(node):
            if not isinstance(node, WhereNode) or node.negated:
                return
            if node.connector != "AND":
                return
            for child in node.children:
                if isinstance(child, WhereNode):
                    visit(child)
                elif (
                    isinstance(child, Lookup)
                    and child.lookup_name == "exact"
                    and isinstance(child.lhs, Col)
                    and child.lhs.alias == base_alias
                ):
                    found.append(child)

        visit(self.query.where)
        return found

    def _related_exact_lookups(self, base_alias):
        found = []

        def visit(node):
            if not isinstance(node, WhereNode) or node.negated:
                return
            if node.connector != "AND":
                return
            for child in node.children:
                if isinstance(child, WhereNode):
                    visit(child)
                elif (
                    isinstance(child, Lookup)
                    and child.lookup_name == "exact"
                    and isinstance(child.lhs, Col)
                    and child.lhs.alias != base_alias
                ):
                    found.append(child)

        visit(self.query.where)
        return found

    def _fetch_items(self, for_aggregation=False):
        """Fetch base-table items for this query, applying where/order/slice."""
        query = self.query
        if query.combinator:
            raise NotSupportedError(
                f"Query combinator {query.combinator!r} is not supported "
                "by the spike."
            )
        if query.group_by and not for_aggregation:
            raise NotSupportedError(
                "Grouped aggregation requires the aggregate path."
            )
        if query.select_for_update and (
            query.select_for_update_nowait
            or query.select_for_update_skip_locked
            or query.select_for_update_of
        ):
            raise NotSupportedError(
                "select_for_update(nowait, skip_locked, of) is "
                "not supported by the DynamoDB backend; "
                "pessimistic locking has no DynamoDB equivalent. "
                "The plain form is a documented no-op read; see "
                "docs/locking.md."
            )
        # Plain select_for_update() is a documented no-op:
        # update_or_create calls it internally without checking
        # has_select_for_update, and refusing it breaks common
        # API. There is no pessimistic lock; see docs/locking.md.
        if _static_where(query.where) is False:
            # Impossible condition: empty without touching
            # DynamoDB, like WHERE 1=0 in SQL.
            self._record_plan({
                "table": table_name_for(self.connection, query.model),
                "path": "empty",
            })
            return []
        model = query.model
        base_alias = query.get_initial_alias()
        resource = _resource(self.connection)
        table_name = table_name_for(self.connection, model)
        table = resource.Table(table_name)
        pk_field = model._meta.pk
        exact_lookups = self._top_level_exact_lookups(base_alias)

        items = None
        plan = {"table": table_name}
        for lookup in exact_lookups:
            if lookup.lhs.target.column == pk_field.column:
                rhs = lookup.lhs.target.get_prep_value(
                    getattr(lookup.rhs, "pk", lookup.rhs)
                )
                response = table.get_item(Key={pk_field.column: _to_dynamo(rhs)}, ConsistentRead=_consistent(self.connection))
                item = response.get("Item")
                items = [item] if item else []
                plan.update(path="get_item", key=pk_field.column)
                break
        if items is None:
            for lookup in exact_lookups:
                field = lookup.lhs.target
                index_name = None
                if getattr(field, "many_to_one", False) or getattr(
                    field, "db_index", False
                ):
                    index_name = f"{field.column}-index"
                else:
                    for index in self.query.model._meta.indexes:
                        if index.fields and index.fields[0] == field.name:
                            index_name = index.name
                            break
                if index_name:
                    rhs = field.get_prep_value(
                        getattr(lookup.rhs, "pk", lookup.rhs)
                    )
                    if rhs is None:
                        rhs = _null_sentinel(field)
                    items = _query_all(
                        table, index_name, field.column, _to_dynamo(rhs)
                    )
                    items = self._batch_get_full(table, items)
                    plan.update(path="gsi_query", index=index_name)
                    break
        if items is None:
            for lookup in self._top_level_in_lookups(base_alias):
                field = lookup.lhs.target
                if field.column == pk_field.column and isinstance(
                    lookup.rhs, (list, tuple, set, frozenset)
                ):
                    # pk__in: BatchGetItem, never Scan. M2M set()
                    # arrives here.
                    seen = set()
                    keys = []
                    for value in lookup.rhs:
                        prepared = _to_dynamo(pk_field.get_prep_value(
                            getattr(value, "pk", value)
                        ))
                        marker = repr(prepared)
                        if marker not in seen:
                            seen.add(marker)
                            keys.append({pk_field.column: prepared})
                    items = []
                    resource = _resource(self.connection)
                    for start in range(0, len(keys), 100):
                        response = resource.batch_get_item(
                            RequestItems={table_name: {
                                "Keys": keys[start:start + 100],
                                "ConsistentRead": _consistent(
                                    self.connection
                                ),
                            }}
                        )
                        items.extend(
                            response["Responses"].get(table_name, [])
                        )
                    plan.update(path="batch_get_in", values=len(keys))
                    break
                if getattr(field, "many_to_one", False):
                    # prefetch_related arrives as fk__in=[...]:
                    # one GSI Query per value instead of a Scan.
                    index_name = f"{field.column}-index"
                    items = []
                    rhs_values = lookup.rhs
                    if rhs_values.__class__.__name__ in (
                        "Query", "QuerySet",
                    ):
                        sub = (
                            rhs_values.query.clone()
                            if rhs_values.__class__.__name__ == "QuerySet"
                            else rhs_values.clone()
                        )
                        compiler = sub.get_compiler(
                            using=self.connection.alias
                        )
                        rows = compiler.execute_sql()
                        rhs_values = [
                            row[0]
                            for chunk in rows for row in chunk
                        ]
                    prepared = list(dict.fromkeys(
                        field.get_prep_value(getattr(value, "pk", value))
                        for value in rhs_values
                    ))

                    def fetch(rhs):
                        return _query_all(
                            table, index_name, field.column, rhs
                        )

                    if len(prepared) <= 1:
                        items = fetch(prepared[0]) if prepared else []
                    else:
                        from concurrent.futures import ThreadPoolExecutor

                        with ThreadPoolExecutor(
                            max_workers=min(16, len(prepared))
                        ) as pool:
                            items = [
                                row
                                for chunk in pool.map(fetch, prepared)
                                for row in chunk
                            ]
                    items = self._batch_get_full(table, items)
                    plan.update(
                        path="gsi_query_in",
                        index=index_name,
                        values=len(rhs_values),
                    )
                    break
        if items is None:
            for lookup in self._related_exact_lookups(base_alias):
                evaluator = _WhereEvaluator(self)
                matching = evaluator._chain_matching_base_pks(lookup)
                keys = [
                    {pk_field.column: _to_dynamo(
                        pk_field.get_prep_value(pk)
                    )}
                    for pk in dict.fromkeys(matching)
                ]
                items = []
                resource = _resource(self.connection)
                for start in range(0, len(keys), 100):
                    response = resource.batch_get_item(
                        RequestItems={table_name: {
                            "Keys": keys[start:start + 100],
                            "ConsistentRead": _consistent(
                                self.connection
                            ),
                        }}
                    )
                    items.extend(
                        response["Responses"].get(table_name, [])
                    )
                plan.update(path="related_chain_batch_get")
                break
        if items is None:
            items = self._iexact_shadow_lookup(model, table, plan)
        if items is None:
            items = self._unique_shadow_lookup(
                model, table, exact_lookups, plan
            )
        if items is None:
            options = self.connection.settings_dict.get("OPTIONS") or {}
            # Filtered scan: an index could fix it, warn (and
            # strict mode refuses). Full listing has no
            # corrective action, DEBUG only, strict allows.
            filtered = bool(query.where.children)
            if filtered and options.get("strict_scan"):
                raise NotSupportedError(
                    f"Filtered scan on {table_name} refused by "
                    "strict_scan; add an index or a unique field "
                    "lookup."
                )
            items = _scan_all(table, _consistent(self.connection))
            plan.update(path="scan", evaluated=len(items))
            max_items = options.get("scan_max_items")
            if max_items and len(items) > int(max_items):
                raise NotSupportedError(
                    f"Scan on {table_name} evaluated {len(items)} "
                    f"items, above scan_max_items={max_items}."
                )
            if filtered:
                shape = (table_name, tuple(sorted(
                    lookup.lhs.target.column
                    for lookup in exact_lookups
                )))
                if shape not in _warned_scans:
                    _warned_scans.add(shape)
                    def _has_substring(node):
                        if isinstance(node, Lookup):
                            return node.lookup_name in (
                                "contains", "icontains",
                                "startswith", "istartswith",
                                "endswith", "iendswith",
                            )
                        return any(
                            _has_substring(child)
                            for child in getattr(node, "children", [])
                        )

                    substring = _has_substring(query.where)
                    hint = (
                        "text search scans; design a search index "
                        "or use an external search service"
                        if substring else
                        "add an index for this filter"
                    )
                    logger.warning(
                        "dynamodb scan on %s (%s): evaluated %s "
                        "items; %s",
                        table_name, model._meta.label, len(items),
                        hint,
                    )
            else:
                logger.debug(
                    "dynamodb full listing scan on %s (%s): "
                    "evaluated %s items",
                    table_name, model._meta.label, len(items),
                )
        self._record_plan(plan)
        items = self._apply_overlay(items, table_name)
        evaluator = _WhereEvaluator(self)
        items = [item for item in items if evaluator.matches(item)]
        if for_aggregation:
            return items
        items = self._apply_ordering(items)
        if query.distinct:
            seen = set()
            unique_items = []
            for item in items:
                key = tuple(sorted(
                    (k, str(v)) for k, v in item.items()
                ))
                if key not in seen:
                    seen.add(key)
                    unique_items.append(item)
            items = unique_items
        if query.is_sliced:
            items = items[query.low_mark:query.high_mark]
        return items

    def _iexact_shadow_lookup(self, model, table, plan):
        """username__iexact via lowercase shadow, no Scan."""
        found = []

        def visit(node):
            if not isinstance(node, WhereNode) or node.negated:
                return
            if node.connector != "AND":
                return
            for child in node.children:
                if isinstance(child, WhereNode):
                    visit(child)
                elif (
                    isinstance(child, Lookup)
                    and child.lookup_name == "iexact"
                    and isinstance(child.lhs, Col)
                ):
                    found.append(child)

        visit(self.query.where)
        for lookup in found:
            field = lookup.lhs.target
            for spec_name, fields in _unique_specs(model):
                if tuple(fields) != (field,):
                    continue
                key = (
                    f"{model._meta.label}|{spec_name}|iexact|"
                    f"{str(lookup.rhs).lower()}"
                )
                try:
                    response = _unique_table(
                        self.connection
                    ).get_item(
                        Key={"key": key},
                        ConsistentRead=_consistent(self.connection),
                    )
                except Exception:
                    return None
                shadow = response.get("Item")
                if not shadow or "pk" not in shadow:
                    if shadow:
                        return None
                    plan.update(path="iexact_shadow", key=spec_name)
                    return []
                pk_field = model._meta.pk
                response = table.get_item(
                    Key={pk_field.column: _to_dynamo(
                        pk_field.get_prep_value(shadow["pk"])
                    )},
                    ConsistentRead=_consistent(self.connection),
                )
                found_item = response.get("Item")
                plan.update(path="iexact_shadow", key=spec_name)
                return [found_item] if found_item else []
        return None

    def _unique_shadow_lookup(self, model, table, exact_lookups, plan):
        """Exact unique lookup via shadow item, no Scan, no GSI."""
        by_column = {
            lookup.lhs.target.column: lookup for lookup in exact_lookups
        }
        for spec_name, fields in _unique_specs(model):
            if not all(field.column in by_column for field in fields):
                continue
            item = {}
            for field in fields:
                lookup = by_column[field.column]
                item[field.column] = field.get_prep_value(
                    getattr(lookup.rhs, "pk", lookup.rhs)
                )
            key = _shadow_key(model, spec_name, fields, item)
            if key is None:
                continue
            unique_table = _unique_table(self.connection)
            try:
                response = unique_table.get_item(
                    Key={"key": key},
                    ConsistentRead=_consistent(self.connection),
                )
            except Exception:
                return None
            shadow = response.get("Item")
            if not shadow or "pk" not in shadow:
                if shadow:
                    return None  # legacy shadow without pk: scan
                plan.update(path="unique_shadow", key=spec_name)
                return []
            pk_field = model._meta.pk
            pk_value = pk_field.get_prep_value(shadow["pk"])
            response = table.get_item(
                Key={pk_field.column: _to_dynamo(pk_value)},
                ConsistentRead=_consistent(self.connection),
            )
            found = response.get("Item")
            plan.update(path="unique_shadow", key=spec_name)
            return [found] if found else []

    def _batch_get_full(self, table, items):
        """ALL projection returns full items; KEYS_ONLY needs
        a BatchGet round trip to hydrate them."""
        if not items:
            return items
        model_columns = {
            field.column for field in self.query.model._meta.fields
        }
        if any(len(set(item) & model_columns) > 2 for item in items):
            return items
        pk_column = self.query.model._meta.pk.column
        keys = []
        seen = set()
        for item in items:
            key = _to_dynamo(item.get(pk_column))
            if key not in seen:
                seen.add(key)
                keys.append({pk_column: key})
        resource = _resource(self.connection)
        full = []
        for start in range(0, len(keys), 100):
            response = resource.batch_get_item(
                RequestItems={table.name: {"Keys": keys[start:start+100], "ConsistentRead": _consistent(self.connection)}}
            )
            full.extend(response["Responses"].get(table.name, []))
        return full

    def _apply_overlay(self, items, table_name, pk_column=None):
        """Read your own buffered writes inside atomic()."""
        overlay = self.connection.overlay_for(table_name)
        if not overlay:
            return items
        pk_column = pk_column or self.query.model._meta.pk.column
        by_pk = {}
        for item in items:
            by_pk[_to_dynamo(item.get(pk_column))] = dict(item)
        for _, pk_value, new_item, patch in overlay:
            key = _to_dynamo(pk_value)
            if new_item is not None:
                by_pk[key] = dict(new_item)
            elif patch is not None:
                if key in by_pk:
                    for column, value in patch.items():
                        if value is None:
                            by_pk[key].pop(column, None)
                        else:
                            by_pk[key][column] = value
            else:
                by_pk.pop(key, None)
        return list(by_pk.values())

    def _apply_ordering(self, items):
        ordering = list(self.query.order_by)
        if not ordering and self.query.get_meta().ordering:
            ordering = list(self.query.get_meta().ordering)
        if not ordering:
            return items
        model = self.query.model
        keys = []
        for entry in ordering:
            descending = False
            if isinstance(entry, OrderBy):
                descending = entry.descending
                if not self.query.standard_ordering:
                    descending = not descending
                expression = entry.expression
                items.sort(
                    key=lambda item, e=expression: (
                        _eval_expression(e, item, model) is None,
                        _eval_expression(e, item, model),
                    ),
                    reverse=descending,
                )
                continue
            elif isinstance(entry, str):
                name = entry
                if name.startswith("-"):
                    descending = True
                    name = name[1:]
                if name == "?":
                    raise NotSupportedError(
                        "Random ordering is not supported by the spike."
                    )
            elif hasattr(entry, "resolve_expression"):
                descending = getattr(entry, "descending", False)
                if not self.query.standard_ordering:
                    descending = not descending
                items.sort(
                    key=lambda item, e=entry: (
                        _eval_expression(e, item, model) is None,
                        _eval_expression(e, item, model),
                    ),
                    reverse=descending,
                )
                continue
            else:
                raise NotSupportedError(
                    f"Unsupported ordering entry {entry!r} in DynamoDB backend."
                )
            if not self.query.standard_ordering:
                descending = not descending
            if "__" in name:
                # Ordering across an FK, e.g. content_type__app_label
                # in post_migrate permission creation.
                fk_name, related_name = name.split("__", 1)
                fk_field = model._meta.get_field(fk_name)
                related_model = fk_field.related_model
                related_field = related_model._meta.get_field(related_name)
                prefix = self.connection.settings_dict.get(
                    "NAME"
                ) or ""
                table_name = related_model._meta.db_table
                if prefix:
                    table_name = f"{prefix}_{table_name}"
                pk_column = related_model._meta.pk.column
                wanted = {
                    _to_dynamo(item.get(fk_field.column))
                    for item in items
                    if item.get(fk_field.column) is not None
                }
                related_by_pk = {}
                if wanted:
                    resource = _resource(self.connection)
                    keys_list = [{pk_column: value} for value in wanted]
                    for start in range(0, len(keys_list), 100):
                        response = resource.batch_get_item(RequestItems={
                            table_name: {
                                "Keys": keys_list[start:start + 100],
                                "ConsistentRead": _consistent(self.connection),
                            }
                        })
                        for related in response["Responses"].get(
                            table_name, []
                        ):
                            related_by_pk[
                                _to_dynamo(related.get(pk_column))
                            ] = related
                keys.append(("__related__", fk_field, related_field,
                             related_by_pk, descending))
                continue
            field = (
                model._meta.pk
                if name == "pk"
                else model._meta.get_field(name)
            )
            column = getattr(field, "column", name)
            keys.append((column, field, None, None, descending))
        for column, field, related_field, related_by_pk, descending in reversed(keys):
            if column == "__related__":
                def related_key(item, f=field, rf=related_field,
                                by_pk=related_by_pk):
                    related = by_pk.get(_to_dynamo(item.get(f.column)), {})
                    value = _from_dynamo(rf, related.get(rf.column))
                    return (value is None, value)
                items.sort(key=related_key, reverse=descending)
            else:
                items.sort(
                    key=lambda item, c=column, f=field: (
                        _from_dynamo(f, item.get(c)) is None,
                        _from_dynamo(f, item.get(c)),
                    ),
                    reverse=descending,
                )
        return items

    def has_results(self):
        return bool(self._fetch_items())

    def _count_items(self):
        annotations = self.query.annotation_select
        if len(annotations) != 1:
            raise NotSupportedError(
                "Only a single Count aggregate is supported by the spike."
            )
        (aggregate,) = annotations.values()
        if isinstance(aggregate, Value):
            # exists() annotates Value(1) and slices to one row.
            return 1 if self._fetch_items() else 0
        _validate_count(aggregate, self.query.model)
        return len(self._fetch_items())

    def execute_sql(self, result_type=MULTI, chunked_fetch=False,
                    chunk_size=2000):
        if result_type == CURSOR:
            raise NotSupportedError(
                "Cursor results are not supported by the DynamoDB backend."
            )
        # QuerySet.count() arrives here as a Count annotation on a plain
        # Query (no subquery) when the queryset is not sliced/distinct.
        if self.query.annotations and not any(
            expr.__class__.__name__ in ("Count", "Sum", "Avg", "Min", "Max")
            for expr in self.query.annotation_select.values()
        ):
            self.setup_query()
            items = self._fetch_items()
            rows = []
            for item in items:
                row = []
                for entry in self.select:
                    col = entry[0]
                    if isinstance(col, Col):
                        row.append(_from_dynamo(
                            col.target, item.get(col.target.column)
                        ))
                    else:
                        row.append(_eval_expression(
                            col, item, self.query.model
                        ))
                rows.append(tuple(row))
            if result_type == SINGLE:
                return rows[0] if rows else None
            if result_type == NO_RESULTS:
                return None
            return [rows]
        if self.query.annotations:
            self.setup_query()
            rows = self._execute_aggregate()
            if result_type == SINGLE:
                return rows[0] if rows else None
            if result_type == NO_RESULTS:
                return None
            return [rows]
        if self.query.annotation_select:
            annotations = self.query.annotation_select
            only = next(iter(annotations.values())) if len(annotations) == 1 else None
            if only is not None and (
                isinstance(only, Value)
                or only.__class__.__name__ == "Count"
            ):
                self.col_count = 1
                count = self._count_items()
                if result_type == SINGLE:
                    return (count,)
                if result_type == NO_RESULTS:
                    return None
                return [[(count,)]]
            self.setup_query()
            rows = self._execute_aggregate(single=True)
            if result_type == SINGLE:
                return rows[0] if rows else None
            if result_type == NO_RESULTS:
                return None
            return [rows]

        self.setup_query()
        items = self._fetch_items()
        rows = self._build_rows(items)
        if self.query.distinct:
            seen = set()
            unique_rows = []
            for row in rows:
                key = tuple(str(value) for value in row)
                if key not in seen:
                    seen.add(key)
                    unique_rows.append(row)
            rows = unique_rows
        if result_type == SINGLE:
            return rows[0] if rows else None
        if result_type == NO_RESULTS:
            return None
        # MULTI results are an iterable of chunks of rows; results_iter()
        # flattens them with chain.from_iterable.
        return [rows]

    # -- aggregation (Task 4.1) ----------------------------------
    def _aggregate_value(self, expression, items, group_item):
        name = expression.__class__.__name__
        if name not in ("Count", "Sum", "Avg", "Min", "Max"):
            raise NotSupportedError(
                f"Aggregate {name} is not supported by the "
                "DynamoDB backend."
            )
        source = expression.source_expressions[0]
        base_alias = self.query.get_initial_alias()
        values = []
        if isinstance(source, Col) and source.alias != base_alias:
            # Reverse relation, e.g. Author.annotate(Count("book")).
            join = self.query.alias_map[source.alias]
            related_model = source.target.model
            prefix = self.connection.settings_dict.get("NAME") or ""
            table_name = related_model._meta.db_table
            if prefix:
                table_name = f"{prefix}_{table_name}"
            table = _resource(self.connection).Table(table_name)
            fk_column = getattr(join.join_field, "column", None) or join.join_field.field.column
            pk_value = group_item.get(self.query.model._meta.pk.column)
            related = _query_all(
                table, f"{fk_column}-index", fk_column, pk_value
            )
            values = [item.get(source.target.column) for item in related]
        elif source.__class__.__name__ == "Star":
            values = [1] * len(items)
        elif isinstance(source, Col):
            field = source.target
            values = [
                _from_dynamo(field, item.get(field.column))
                for item in items
            ]
        else:
            raise NotSupportedError(
                "Aggregate over expressions is not supported yet."
            )
        filter_q = getattr(expression, "filter", None)
        if filter_q is not None and not hasattr(filter_q, "children"):
            filter_q = getattr(filter_q, "condition", None)
        if filter_q is not None:
            values = [
                value for value, item in zip(values, items)
                if _eval_q(filter_q, self.query.model, item)
            ]
        values = [value for value in values if value is not None]
        if name == "Count":
            if getattr(expression, "distinct", False):
                return len(set(values))
            return len(values)
        if not values:
            return None
        if name == "Sum":
            return sum(values)
        if name == "Avg":
            return sum(values) / len(values)
        if name == "Min":
            return min(values)
        return max(values)

    def _execute_aggregate(self, single=False):
        options = self.connection.settings_dict.get("OPTIONS") or {}
        limit = int(options.get("aggregate_max_items", 10000))
        items = self._fetch_items(for_aggregation=True)
        if len(items) > limit:
            raise NotSupportedError(
                f"Aggregation over {len(items)} items exceeds "
                f"aggregate_max_items={limit}; narrow the query "
                "or raise the configured limit."
            )
        annotations = self.query.annotation_select
        if single:
            group_item = items[0] if items else {}
            return [tuple(
                self._aggregate_value(expr, items, group_item)
                for expr in annotations.values()
            )]
        # Group by the plain columns in select.
        base_alias = self.query.get_initial_alias()
        group_cols = [
            entry[0] for entry in self.select
            if isinstance(entry[0], Col) and entry[0].alias == base_alias
        ]
        groups = {}
        order = []
        for item in items:
            key = tuple(
                _from_dynamo(col.target, item.get(col.target.column))
                for col in group_cols
            )
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append(item)
        rows = []
        for key in order:
            group_items = groups[key]
            computed = {
                alias: self._aggregate_value(
                    expr, group_items, group_items[0]
                )
                for alias, expr in annotations.items()
            }
            if not self._having_matches(computed):
                continue
            row = []
            col_index = 0
            for entry in self.select:
                col = entry[0]
                if isinstance(col, Col):
                    row.append(key[col_index])
                    col_index += 1
                else:
                    alias = entry[2]
                    row.append(computed[alias])
            rows.append((key, computed, tuple(row)))
        rows = self._order_aggregate_rows(rows, group_cols)
        result = [row for _, _, row in rows]
        if self.query.is_sliced:
            result = result[self.query.low_mark:self.query.high_mark]
        return result

    def _having_matches(self, computed):
        def has_annotation_lookup(node):
            for child in node.children:
                if isinstance(child, WhereNode):
                    if has_annotation_lookup(child):
                        return True
                elif isinstance(child, Lookup) and not hasattr(
                    child.lhs, "target"
                ):
                    return True
            return False

        if not has_annotation_lookup(self.query.where):
            # Plain filters already applied while fetching;
            # re-evaluating here would double-apply negation.
            return True

        def eval_node(node):
            results = []
            for child in node.children:
                if isinstance(child, WhereNode):
                    results.append(eval_node(child))
                elif isinstance(child, Lookup) and not hasattr(
                    child.lhs, "target"
                ):
                    # Match the annotation by expression type
                    # and source; computed holds one per alias.
                    value = None
                    for alias, expr in (
                        self.query.annotation_select.items()
                    ):
                        if str(expr) == str(child.lhs):
                            value = computed[alias]
                            break
                    results.append(
                        _apply_lookup(child.lookup_name, value, child.rhs)
                    )
                else:
                    results.append(True)
            if not results:
                result = True
            elif node.connector == "OR":
                result = any(results)
            else:
                result = all(results)
            return not result if node.negated else result

        return eval_node(self.query.where)

    def _order_aggregate_rows(self, rows, group_cols):
        ordering = list(self.query.order_by)
        if not ordering:
            return rows
        for entry in reversed(ordering):
            descending = False
            if isinstance(entry, OrderBy):
                name = getattr(entry.expression, "name", None)
                descending = entry.descending
            else:
                name = entry
                if name.startswith("-"):
                    descending = True
                    name = name[1:]
            def sort_key(row, name=name):
                key, computed, _ = row
                if name in computed:
                    value = computed[name]
                else:
                    index = [
                        col.target.name for col in group_cols
                    ].index(name)
                    value = key[index]
                return (value is None, value)
            rows.sort(key=sort_key, reverse=descending)
        return rows


    def _build_rows(self, items):
        base_alias = self.query.get_initial_alias()
        select_aliases = {
            entry[0].alias for entry in self.select
            if isinstance(entry[0], Col)
        } - {base_alias}
        deep = any(
            self.query.alias_map[alias].parent_alias != base_alias
            or not hasattr(self.query.alias_map[alias].join_field, "column")
            for alias in select_aliases
        )
        if deep:
            return self._build_rows_expanded(items, base_alias)
        related_by_alias = self._fetch_related(items, base_alias)
        rows = []
        for item in items:
            row = []
            for entry in self.select:
                col = entry[0]
                if not isinstance(col, Col):
                    raise NotSupportedError(
                        "Only plain field columns are supported by the "
                        f"DynamoDB backend, got {type(col).__name__}."
                    )
                if col.alias == base_alias:
                    source = item
                else:
                    join = self.query.alias_map[col.alias]
                    fk_value = _from_dynamo(
                        join.join_field, item.get(join.join_field.column)
                    )
                    source = related_by_alias.get(col.alias, {}).get(fk_value) or {}
                row.append(_from_dynamo(col.target, source.get(col.target.column)))
            rows.append(tuple(row))
        return rows

    def _build_rows_expanded(self, items, base_alias):
        """Join expansion for select traversal through relations.

        values_list("permissions__codename") on Group expands
        one row per related permission, like SQL. Each alias
        in the chain expands contexts: FK on the parent is a
        single related row, reverse/M2M is one row per match.
        """
        needed = []
        for entry in self.select:
            col = entry[0]
            if isinstance(col, Col) and col.alias != base_alias:
                alias = col.alias
                chain = []
                while alias != base_alias:
                    chain.append(alias)
                    alias = self.query.alias_map[alias].parent_alias
                for step in reversed(chain):
                    if step not in needed:
                        needed.append(step)
        scans = {}
        rows = []
        for item in items:
            contexts = [{base_alias: item}]
            for alias in needed:
                join = self.query.alias_map[alias]
                parent_alias = join.parent_alias
                field = join.join_field
                related_model = field.related_model
                if related_model not in scans:
                    resource = _resource(self.connection)
                    table = resource.Table(
                        table_name_for(self.connection, related_model)
                    )
                    scans[related_model] = self._apply_overlay(
                        _scan_all(table), table.name,
                        related_model._meta.pk.column,
                    )
                related_rows = scans[related_model]
                expanded = []
                for context in contexts:
                    parent = context.get(parent_alias) or {}
                    if hasattr(field, "column"):
                        fk_value = _from_dynamo(
                            field, parent.get(field.column)
                        )
                        pk = related_model._meta.pk
                        match = next(
                            (
                                row for row in related_rows
                                if _from_dynamo(pk, row.get(pk.column))
                                == fk_value
                            ),
                            {},
                        )
                        expanded.append({**context, alias: match})
                    else:
                        fk = field.field
                        parent_model = fk.related_model
                        parent_pk = parent_model._meta.pk
                        parent_value = _from_dynamo(
                            parent_pk, parent.get(parent_pk.column)
                        )
                        matches = [
                            row for row in related_rows
                            if _from_dynamo(fk, row.get(fk.column))
                            == parent_value
                        ] or [{}]
                        for match in matches:
                            expanded.append({**context, alias: match})
                contexts = expanded
            for context in contexts:
                row = []
                for entry in self.select:
                    col = entry[0]
                    source = context.get(col.alias) or {}
                    row.append(_from_dynamo(
                        col.target, source.get(col.target.column)
                    ))
                rows.append(tuple(row))
        return rows


    def _fetch_related(self, items, base_alias):
        """select_related support: one BatchGetItem per related table."""
        related_aliases = []
        for entry in self.select:
            col = entry[0]
            if isinstance(col, Col) and col.alias != base_alias:
                if col.alias not in related_aliases:
                    related_aliases.append(col.alias)
        related_by_alias = {}
        for alias in related_aliases:
            join = self.query.alias_map[alias]
            if join.parent_alias != base_alias:
                raise NotSupportedError(
                    "Nested select_related is not supported by the spike."
                )
            related_model = getattr(
            join.join_field, "related_model", None
        ) or join.join_field.field.model
            pk_column = related_model._meta.pk.column
            ids = []
            for item in items:
                value = _from_dynamo(
                    join.join_field, item.get(join.join_field.column)
                )
                if value is not None and value not in ids:
                    ids.append(value)
            fetched = {}
            if ids:
                resource = _resource(self.connection)
                table_name = table_name_for(self.connection, related_model)
                # BatchGetItem accepts at most 100 keys per request.
                for start in range(0, len(ids), 100):
                    chunk = ids[start:start + 100]
                    response = resource.batch_get_item(
                        RequestItems={
                            table_name: {
                                "Keys": [{pk_column: _to_dynamo(pk)} for pk in chunk],
                                "ConsistentRead": _consistent(self.connection),
                            }
                        }
                    )
                    for related_item in response.get("Responses", {}).get(
                        table_name, []
                    ):
                        key = _from_dynamo(
                            related_model._meta.pk, related_item.get(pk_column)
                        )
                        fetched[key] = related_item
                plan = dict(getattr(self.connection, "last_query_plan", {}) or {})
                plan["select_related"] = "batch_get_item"
                plan["batch_get_keys"] = len(ids)
                self._record_plan(plan)
            related_by_alias[alias] = fetched
        return related_by_alias


class SQLAggregateCompiler(SQLCompiler):
    """Aggregate over a subquery, e.g. count() on a sliced queryset."""

    def execute_sql(self, result_type=MULTI, chunked_fetch=False,
                    chunk_size=2000):
        annotations = self.query.annotation_select
        if len(annotations) != 1:
            raise NotSupportedError(
                "Only a single Count aggregate is supported by the spike."
            )
        (aggregate,) = annotations.values()
        _validate_count(aggregate, self.query.model)
        inner_query = self.query.inner_query
        inner_compiler = SQLCompiler(inner_query, self.connection, self.using)
        count = len(inner_compiler._fetch_items())
        self.col_count = 1
        if result_type == SINGLE:
            return (count,)
        if result_type == NO_RESULTS:
            return None
        return [[(count,)]]


class SQLInsertCompiler(BaseInsertCompiler):
    """Insert compiler: PutItem per object, atomic counter for auto PKs."""

    def _next_pk(self, model):
        prefix = self.connection.settings_dict.get("NAME") or ""
        counter_table_name = (
            f"{prefix}_{COUNTER_TABLE_SUFFIX}" if prefix else COUNTER_TABLE_SUFFIX
        )
        resource = _resource(self.connection)
        table = resource.Table(counter_table_name)
        response = table.update_item(
            Key={"name": table_name_for(self.connection, model)},
            UpdateExpression="ADD #value :one",
            ExpressionAttributeNames={"#value": "value"},
            ExpressionAttributeValues={":one": 1},
            ReturnValues="UPDATED_NEW",
        )
        return int(response["Attributes"]["value"])

    def _advance_counter(self, model, pk_value):
        """Keep the auto-PK counter ahead of an explicit numeric PK."""
        if not isinstance(pk_value, int):
            return
        prefix = self.connection.settings_dict.get("NAME") or ""
        counter_table_name = (
            f"{prefix}_{COUNTER_TABLE_SUFFIX}" if prefix else COUNTER_TABLE_SUFFIX
        )
        resource = _resource(self.connection)
        table = resource.Table(counter_table_name)
        try:
            table.update_item(
                Key={"name": table_name_for(self.connection, model)},
                UpdateExpression="SET #value = :pk",
                ConditionExpression=(
                    "attribute_not_exists(#value) OR #value < :pk"
                ),
                ExpressionAttributeNames={"#value": "value"},
                ExpressionAttributeValues={":pk": pk_value},
            )
        except ClientError as error:
            if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise

    def execute_sql(self, returning_fields=None):
        if getattr(self.query, "on_conflict", None):
            raise NotSupportedError(
                "on_conflict insert options (ignore_conflicts, "
                "update_conflicts) are not supported by the spike yet."
            )
        model = self.query.model
        resource = _resource(self.connection)
        table = resource.Table(table_name_for(self.connection, model))
        rows = []
        for obj in self.query.objs:
            item = {}
            for field in self.query.fields:
                value = self.pre_save_val(field, obj)
                if value.__class__.__name__ in (
                    "Now", "DatabaseDefault",
                ) or hasattr(value, "resolve_expression"):
                    value = _eval_expression(value, {}, model)
                value = self.prepare_value(field, value)
                target = getattr(field, "target_field", field)
                if (
                    isinstance(value, str)
                    and target.get_internal_type() == "UUIDField"
                ):
                    # prepare_value yields hex without dashes; store
                    # the canonical dashed form everywhere.
                    value = str(uuid.UUID(value))
                if value is not None:
                    item[field.column] = _to_dynamo(value)
                elif field.column in _indexed_columns(model):
                    # Nullable GSI key: sentinel keeps the item
                    # visible in the index instead of vanishing.
                    item[field.column] = _null_sentinel(field)
            pk_field = model._meta.pk
            if item.get(pk_field.column) is None:
                if not getattr(pk_field, "auto_created", False) and not hasattr(
                    pk_field, "get_pk_value_on_save"
                ):
                    raise NotSupportedError(
                        "Insert without a primary key value is only "
                        "supported for auto primary keys in the spike."
                    )
                item[pk_field.column] = self._next_pk(model)
            else:
                self._advance_counter(model, item[pk_field.column])
            _check_constraints(model, item)
            claimed = _claim_shadows(self.connection, model, item)
            try:
                _transact_or_buffer(
                    self.connection,
                    _fk_checks(self.connection, model, item) + [({
                        "Put": {
                            "TableName": table.name,
                            "Item": self.connection.serialize_item(item),
                            "ConditionExpression": "attribute_not_exists(#pk)",
                            "ExpressionAttributeNames": {
                                "#pk": pk_field.column
                            },
                        }
                    }, (table.name, pk_field.column, str(
                        self.connection.serialize_item(
                            {pk_field.column: item[pk_field.column]}
                        )[pk_field.column]
                    )))],
                    overlay=(table.name, item[pk_field.column],
                             dict(item), None),
                )
            except IntegrityError:
                if not self.connection.buffering:
                    _release_shadows(self.connection, claimed)
                raise
            if returning_fields:
                rows.append(
                    tuple(
                        _from_dynamo(field, item.get(field.column))
                        for field in returning_fields
                    )
                )
        self._record_plan_insert(model)
        return rows

    def _record_plan_insert(self, model):
        plan = {
            "path": "put_item",
            "table": table_name_for(self.connection, model),
            "objects": len(self.query.objs),
        }
        self.connection.last_query_plan = plan
        logger.debug("dynamodb query plan: %s", plan)
        if self.connection.queries_logged:
            self.connection.queries_log.append(
                {"sql": f"dynamodb {plan}", "time": "0.000"}
            )


class SQLUpdateCompiler(SQLCompiler):
    """Update compiler: resolve matching items, UpdateItem per item.

    Plain values only; F() and other expressions are refused
    explicitly until expression support is designed (Phase 3).
    """

    def execute_sql(self, result_type=MULTI, chunked_fetch=False,
                    chunk_size=2000):
        model = self.query.model
        pk_field = model._meta.pk
        plain = {}
        case_fields = {}
        for field, _model, value in self.query.values:
            if isinstance(value, Case):
                # bulk_update() sends Case(When(pk=..., then=Value)).
                case_fields[field] = value
            elif hasattr(value, "resolve_expression"):
                case_fields[field] = value
            else:
                plain[field] = value
        items = self._fetch_items()
        resource = _resource(self.connection)
        table = resource.Table(table_name_for(self.connection, model))
        for item in items:
            updates = {}
            removes = []
            values_by_field = dict(plain)
            for field, case in case_fields.items():
                if not isinstance(case, Case):
                    values_by_field[field] = _eval_expression(
                        case, item, model
                    )
                    continue
                # General Case/When, with the bulk_update pk
                # shape handled by the same evaluator when the
                # condition is a plain Q.
                try:
                    values_by_field[field] = _eval_expression(
                        case, item, model
                    )
                    continue
                except Exception:
                    pass
                for when in case.cases:
                    matched = any(
                        (
                            isinstance(child, tuple)
                            and child[0] in ("pk", "pk__exact")
                            and _from_dynamo(
                                pk_field, item.get(pk_field.column)
                            ) == child[1]
                        )
                        or (
                            isinstance(child, Lookup)
                            and child.lhs.target.column == pk_field.column
                            and _from_dynamo(
                                pk_field, item.get(pk_field.column)
                            ) == child.rhs
                        )
                        for child in when.condition.children
                    )
                    if matched:
                        result = when.result
                        values_by_field[field] = (
                            result.value
                            if isinstance(result, Value)
                            else result
                        )
                        break
            for field, value in values_by_field.items():
                prepared = field.get_prep_value(value)
                if prepared is None:
                    removes.append(field.column)
                else:
                    updates[field.column] = _to_dynamo(prepared)
            if not updates and not removes:
                continue
            names, values, clauses = {}, {}, []
            for index, (column, value) in enumerate(updates.items()):
                names[f"#c{index}"] = column
                values[f":v{index}"] = value
                clauses.append(f"#c{index} = :v{index}")
            expression = ""
            if clauses:
                expression = "SET " + ", ".join(clauses)
            if removes:
                remove_names = []
                for index, column in enumerate(removes):
                    key = f"#r{index}"
                    names[key] = column
                    remove_names.append(key)
                expression = (expression + " " if expression else "") + (
                    "REMOVE " + ", ".join(remove_names)
                )
            merged = dict(item)
            for column, value in updates.items():
                merged[column] = value
            for column in removes:
                merged.pop(column, None)
            _check_constraints(model, merged)
            old_keys = _all_shadow_keys(model, item)
            new_keys = _all_shadow_keys(model, merged)
            for key in new_keys - old_keys:
                table_unique = _unique_table(self.connection)
                payload = {
                    "key": key,
                    "pk": str(item.get(pk_field.column)),
                }
                iexact = "|iexact|" in key
                if self.connection.buffering:
                    put = {
                        "TableName": table_unique.name,
                        "Item": self.connection.serialize_item(payload),
                    }
                    if not iexact:
                        put["ConditionExpression"] = (
                            "attribute_not_exists(#k)"
                        )
                        put["ExpressionAttributeNames"] = {"#k": "key"}
                    self.connection.buffer_write(
                        {"Put": put},
                        identity=(table_unique.name, "key", key),
                    )
                    continue
                try:
                    kwargs = {"Item": payload}
                    if not iexact:
                        kwargs["ConditionExpression"] = (
                            "attribute_not_exists(#k)"
                        )
                        kwargs["ExpressionAttributeNames"] = {
                            "#k": "key"
                        }
                    table_unique.put_item(**kwargs)
                except ClientError as error:
                    if error.response["Error"]["Code"] != (
                        "ConditionalCheckFailedException"
                    ):
                        raise
                    raise IntegrityError(
                        "Duplicate value for a unique constraint "
                        f"on {model._meta.label}."
                    ) from error
            patch = dict(updates)
            for column in removes:
                patch[column] = None
            update_item = {
                "TableName": table.name,
                "Key": self.connection.serialize_item(
                    {pk_field.column: _to_dynamo(item[pk_field.column])}
                ),
                "UpdateExpression": expression,
                "ExpressionAttributeNames": names,
            }
            if values:
                update_item["ExpressionAttributeValues"] = (
                    self.connection.serialize_item(values)
                )
            _transact_or_buffer(
                self.connection,
                _fk_checks(self.connection, model, merged) + [
                    ({"Update": update_item},
                     (table.name, pk_field.column, str(
                         update_item["Key"][pk_field.column]
                     )))
                ],
                overlay=(table.name, item[pk_field.column], None, patch),
            )
            _release_shadows(self.connection, list(old_keys - new_keys))
        self._record_plan({
            "path": "update_item",
            "table": table_name_for(self.connection, model),
            "objects": len(items),
        })
        return len(items)

    def execute_returning_sql(self, returning_fields):
        # save() reads returned rows to know the update matched.
        items = self._fetch_items()
        self.execute_sql()
        return [
            tuple(
                _from_dynamo(field, item.get(field.column))
                for field in returning_fields
            )
            for item in items
        ]


class SQLDeleteCompiler(SQLCompiler):
    """Delete compiler: resolve matching items, DeleteItem per item."""

    def execute_sql(self, result_type=MULTI, chunked_fetch=False,
                    chunk_size=2000):
        model = self.query.model
        pk_field = model._meta.pk
        items = self._fetch_items()
        resource = _resource(self.connection)
        table = resource.Table(table_name_for(self.connection, model))
        for item in items:
            _transact_or_buffer(
                self.connection,
                [({"Delete": {
                    "TableName": table.name,
                    "Key": self.connection.serialize_item(
                        {pk_field.column: _to_dynamo(item[pk_field.column])}
                    ),
                }}, (table.name, pk_field.column, str(
                    self.connection.serialize_item(
                        {pk_field.column: _to_dynamo(item[pk_field.column])}
                    )[pk_field.column]
                )))],
                overlay=(table.name, item[pk_field.column], None, None),
            )
            _release_shadows(
                self.connection, list(_all_shadow_keys(model, item))
            )
        self._record_plan({
            "path": "delete_item",
            "table": table_name_for(self.connection, model),
            "objects": len(items),
        })
        return len(items)
