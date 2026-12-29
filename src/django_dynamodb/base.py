import re
from django.core.exceptions import ImproperlyConfigured
from django.db.backends.base.base import BaseDatabaseWrapper
from .operations import DatabaseOperations
from .client import DatabaseClient
from .creation import DatabaseCreation
from .features import DatabaseFeatures
from .introspection import DatabaseIntrospection
from .schema import DatabaseSchemaEditor
from .cursor import DatabaseCursor
from .validation import DatabaseValidation
import boto3
from boto3.dynamodb.types import TypeSerializer
from django.db import IntegrityError

class Database:
    DataError = Exception
 
def _parse_update(op):
    """Parse our generated UpdateExpression into sets/removes."""
    names = op.get("ExpressionAttributeNames") or {}
    values = op.get("ExpressionAttributeValues") or {}
    expression = op["UpdateExpression"]
    sets, removes = {}, []
    set_part = re.search(r"SET (.+?)( REMOVE |$)", expression)
    if set_part:
        for clause in set_part.group(1).split(", "):
            name_ref, value_ref = clause.split(" = ")
            sets[names[name_ref]] = values[value_ref]
    remove_part = re.search(r"REMOVE (.+)$", expression)
    if remove_part:
        removes = [names[ref] for ref in remove_part.group(1).split(", ")]
    return sets, removes


def _build_update(table, key, sets, removes):
    names, values, clauses = {}, {}, []
    for index, (column, value) in enumerate(sets.items()):
        names[f"#c{index}"] = column
        values[f":v{index}"] = value
        clauses.append(f"#c{index} = :v{index}")
    expression = ""
    if clauses:
        expression = "SET " + ", ".join(clauses)
    if removes:
        refs = []
        for index, column in enumerate(removes):
            names[f"#r{index}"] = column
            refs.append(f"#r{index}")
        expression = (expression + " " if expression else "") + (
            "REMOVE " + ", ".join(refs)
        )
    op = {
        "TableName": table,
        "Key": key,
        "UpdateExpression": expression,
        "ExpressionAttributeNames": names,
    }
    if values:
        op["ExpressionAttributeValues"] = values
    return {"Update": op}


def _merge_writes(first, second, identity):
    """Merge two sequential writes to one item, or refuse."""
    table = identity[0]
    fkind = next(iter(first))
    skind = next(iter(second))
    fop, sop = first[fkind], second[skind]
    if skind == "Put":
        merged = dict(second["Put"])
        if fkind == "Put" and fop.get("ConditionExpression"):
            merged["ConditionExpression"] = fop["ConditionExpression"]
            merged["ExpressionAttributeNames"] = fop.get(
                "ExpressionAttributeNames"
            )
        return {"Put": merged}
    if fkind == "Put" and skind == "Update":
        item = dict(fop["Item"])
        sets, removes = _parse_update(sop)
        item.update(sets)
        for column in removes:
            item.pop(column, None)
        merged = dict(fop)
        merged["Item"] = item
        return {"Put": merged}
    if fkind == "Update" and skind == "Update":
        sets, removes = _parse_update(fop)
        sets2, removes2 = _parse_update(sop)
        for column in removes2:
            sets.pop(column, None)
            if column not in removes:
                removes.append(column)
        for column, value in sets2.items():
            sets[column] = value
            if column in removes:
                removes.remove(column)
        return _build_update(table, fop["Key"], sets, removes)
    if skind == "Delete":
        if fkind == "Put" and fop.get("ConditionExpression"):
            raise IntegrityError(
                "Insert followed by delete of the same item in "
                "one transaction cannot preserve the insert "
                "condition; split the transaction."
            )
        return second
    if fkind == "Delete" and skind == "Update":
        sets, removes = _parse_update(sop)
        item = dict(sop["Key"])
        item.update(sets)
        return {"Put": {"TableName": table, "Item": item}}
    raise IntegrityError(
        f"Cannot merge {fkind} followed by {skind} on one item "
        "in a buffered transaction."
    )


def dedupe_transact_items(pairs):
    """Collapse a buffered transaction to one operation per item.

    pairs are (transact_item, identity) where identity is
    (table, pk_column, pk_value) known by the compiler, never
    guessed from the item shape. Repeated ConditionChecks
    collapse; a check on an item the transaction also Puts or
    Updates is dropped because the write is the proof; a check
    against a Delete raises, since the FK target would dangle.
    Repeated writes merge with sequential semantics.
    """
    writes = {}
    order = []
    checks = []
    for entry, identity in pairs:
        if entry.get("ConditionCheck"):
            checks.append((entry, identity))
            continue
        if identity in writes:
            writes[identity] = _merge_writes(
                writes[identity], entry, identity
            )
        else:
            writes[identity] = entry
            order.append(identity)
    result = []
    seen_checks = set()
    for entry, identity in checks:
        if identity in seen_checks:
            continue
        seen_checks.add(identity)
        write = writes.get(identity)
        if write is not None:
            if write.get("Delete"):
                raise IntegrityError(
                    "Foreign key target is deleted in the same "
                    "transaction that references it."
                )
            continue
        result.append(entry)
    result.extend(writes[identity] for identity in order)
    return result


class DatabaseWrapper(BaseDatabaseWrapper):
    vendor = "dynamodb"

    # DynamoDB attribute types behind Django field types. Values
    # are stored natively where DynamoDB has the type (S, N, B,
    # BOOL) and as ISO 8601 strings for temporal types.
    data_types = {
        "AutoField": "N",
        "BigAutoField": "N",
        "SmallAutoField": "N",
        "BinaryField": "B",
        "BooleanField": "BOOL",
        "CharField": "S",
        "DateField": "S",
        "DateTimeField": "S",
        "DecimalField": "N",
        "DurationField": "N",
        "FloatField": "N",
        "IntegerField": "N",
        "BigIntegerField": "N",
        "SmallIntegerField": "N",
        "JSONField": "S",
        "TextField": "S",
        "TimeField": "S",
        "UUIDField": "S",
    }
    display_name = "DynamoDB"

    Database = Database
    SchemaEditorClass = DatabaseSchemaEditor

    client_class = DatabaseClient
    creation_class = DatabaseCreation
    features_class = DatabaseFeatures
    introspection_class = DatabaseIntrospection
    ops_class = DatabaseOperations
    validation_class = DatabaseValidation
    
    operators = {
        "exact": "= %s",
        "iexact": "= %s",
        "contains": "CONTAINS %s",
        "icontains": "CONTAINS %s",
        "gt": "> %s",
        "gte": ">= %s",
        "lt": "< %s",
        "lte": "<= %s",
        "startswith": "BEGINS_WITH %s",
        "istartswith": "BEGINS_WITH %s",
        "endswith": "ENDS_WITH %s",
        "iendswith": "ENDS_WITH %s",
        "isnull": "attribute_exists(%s) = false",
    }

    def __init__(self, settings_dict, alias="default"):
        super().__init__(settings_dict, alias)
        self.settings_dict = settings_dict
        self.ops = self.ops_class(self)
        self.client = self.client_class(self)
        self.creation = self.creation_class(self)
        self.features = self.features_class(self)
        self.introspection = self.introspection_class(self)
        self.connection = None
        # Observability for the compiler spike: the access path chosen
        # for the most recent query (get_item, gsi_query, scan, ...).
        self.last_query_plan = None
        # Buffered transaction state (Task 3.1).
        self._write_buffer = []
        self._overlay = []
        self._savepoints = {}

    def get_connection_params(self):
        # Credentials are deliberately not accepted here. boto3 resolves
        # them through its default credential chain: environment
        # variables, shared config/credentials files (optionally via a
        # named profile), or an IAM role. Keeping keys out of Django
        # settings prevents them from being committed to source control.
        for legacy_key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
            if self.settings_dict.get(legacy_key):
                raise ImproperlyConfigured(
                    f"{legacy_key} must not be set in DATABASES. Provide "
                    "credentials through the default boto3 credential "
                    "chain instead (environment variables, a named "
                    "profile, or an IAM role)."
                )
        options = self.settings_dict.get("OPTIONS") or {}
        params = {}
        region = options.get("region_name") or self.settings_dict.get("REGION")
        if region:
            params["region_name"] = region
        endpoint_url = options.get("endpoint_url") or self.settings_dict.get(
            "ENDPOINT_URL"
        )
        if endpoint_url:
            params["endpoint_url"] = endpoint_url
        profile_name = options.get("profile_name") or self.settings_dict.get(
            "PROFILE_NAME"
        )
        if profile_name:
            params["profile_name"] = profile_name
        for key in (
            "role_arn", "role_session_name", "external_id",
            "duration_seconds",
        ):
            if options.get(key):
                params[key] = options[key]
        return params

    def _boto_session(self, conn_params):
        """One session shared by resource and transact client.

        Explicit IAM role via OPTIONS role_arn (with optional
        role_session_name, external_id, duration_seconds),
        combinable with profile_name as the source credential.
        Credentials refresh automatically through botocore's
        AssumeRole fetcher. Without role_arn, boto3's default
        chain covers the implicit environment role (Lambda,
        ECS, EC2, EKS IRSA), which stays the recommended
        production path.
        """
        profile_name = conn_params.pop("profile_name", None)
        role_arn = conn_params.pop("role_arn", None)
        role_session_name = conn_params.pop(
            "role_session_name", "django-dynamodb"
        )
        external_id = conn_params.pop("external_id", None)
        duration = conn_params.pop("duration_seconds", None)
        self._conn_params = conn_params
        session = boto3.Session(profile_name=profile_name)
        if role_arn:
            from botocore.credentials import (
                AssumeRoleCredentialFetcher,
                DeferredRefreshableCredentials,
            )

            fetcher = AssumeRoleCredentialFetcher(
                client_creator=session.client,
                source_credentials=session.get_credentials(),
                role_arn=role_arn,
                extra_args={
                    key: value
                    for key, value in {
                        "RoleSessionName": role_session_name,
                        "ExternalId": external_id,
                        "DurationSeconds": duration,
                    }.items()
                    if value
                },
            )
            credentials = DeferredRefreshableCredentials(
                method="assume-role",
                refresh_using=fetcher.fetch_credentials,
            )
            session._session._credentials = credentials
        self._session = session
        return session

    def get_new_connection(self, conn_params):
        session = self._boto_session(dict(conn_params))
        return session.resource("dynamodb", **self._conn_params)

    def transact_client(self):
        # The resource's meta client carries DynamoDB transform
        # handlers that mangle already-serialized transact items;
        # transact calls need a plain client from the same session.
        # Cached: building a client per transaction is pure RTT
        # and setup cost on the write path.
        client = getattr(self, "_transact_client", None)
        if client is None:
            session = getattr(self, "_session", None) or boto3.Session()
            client = session.client(
                "dynamodb", **getattr(self, "_conn_params", {})
            )
            self._transact_client = client
        return client

    def _set_autocommit(self, autocommit):
        pass

    # Buffered transactions: writes inside atomic() accumulate
    # and flush as one TransactWriteItems at commit. Savepoints
    # are buffer marks. Rollback discards the buffer, so unique
    # shadows never leak.
    @property
    def buffering(self):
        return self.in_atomic_block

    def buffer_write(self, transact_item, overlay=None, identity=None):
        self._write_buffer.append((transact_item, identity))
        if overlay is not None:
            self._overlay.append(overlay)

    def overlay_for(self, table_name):
        return [o for o in self._overlay if o[0] == table_name]

    def _start_transaction_under_autocommit(self):
        self._write_buffer = []
        self._overlay = []
        self._savepoints = {}

    def _savepoint(self, sid):
        self._savepoints[sid] = (len(self._write_buffer),
                                 len(self._overlay))

    def _savepoint_rollback(self, sid):
        writes, overlay = self._savepoints[sid]
        del self._write_buffer[writes:]
        del self._overlay[overlay:]

    def _savepoint_commit(self, sid):
        self._savepoints.pop(sid, None)

    def _commit(self):
        buffer, self._write_buffer = self._write_buffer, []
        self._overlay = []
        self._savepoints = {}
        buffer = dedupe_transact_items(buffer)
        if not buffer:
            return
        if len(buffer) > 100:
            raise IntegrityError(
                f"Buffered transaction has {len(buffer)} items; "
                "DynamoDB TransactWriteItems allows at most 100."
            )
        import json
        size = len(json.dumps(buffer, default=str).encode())
        if size > 4 * 1024 * 1024:
            raise IntegrityError(
                "Buffered transaction exceeds the 4 MB "
                "TransactWriteItems limit."
            )
        client = self.transact_client()
        try:
            client.transact_write_items(TransactItems=buffer)
        except client.exceptions.TransactionCanceledException as exc:
            raise IntegrityError(
                "Buffered transaction was canceled by DynamoDB "
                f"(condition check failed): {exc}"
            ) from exc

    def _rollback(self):
        self._write_buffer = []
        self._overlay = []
        self._savepoints = {}

    def serialize_item(self, item):
        serializer = TypeSerializer()
        return {k: serializer.serialize(v) for k, v in item.items()
                if v is not None}

    def close(self):
        self.connection = None

    def is_usable(self):
        return self._connection is not None
    
    def create_cursor(self, name=None):
        return DatabaseCursor(self.connection)