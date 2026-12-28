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
 
def dedupe_transact_items(buffer):
    """Collapse operations DynamoDB would reject as duplicates.

    Multiple operations on one item are a ValidationException.
    Repeated ConditionChecks collapse into one; a ConditionCheck
    on an item the same transaction also writes is dropped,
    because the write itself is the proof; repeated writes to
    one item keep only the last, the final committed state.
    """
    def op_of(entry):
        for kind in ("Put", "Update", "Delete", "ConditionCheck"):
            if entry.get(kind) is not None:
                return kind, entry[kind]
        return None, None

    def same_item(write, check):
        wkind, wop = op_of(write)
        ckind, cop = op_of(check)
        if wop["TableName"] != cop["TableName"]:
            return False
        key = cop["Key"]
        if wkind == "Put":
            return all(wop["Item"].get(col) == value
                       for col, value in key.items())
        return wop.get("Key") == key

    writes = [e for e in buffer if not e.get("ConditionCheck")]
    seen_checks = []
    result = []
    for entry in buffer:
        if entry.get("ConditionCheck"):
            if any(same_item(w, entry) for w in writes):
                continue
            if any(same_item(c, entry) for c in seen_checks):
                continue
            seen_checks.append(entry)
            result.append(entry)
        else:
            result.append(entry)
    # Repeated writes to one item: keep the last. Two writes
    # target the same item when their keys match, or when a
    # Put item contains the other write's key.
    def _put_pk(op):
        item = op["Item"]
        for candidate in ("id", "key"):
            if candidate in item:
                return (candidate, str(item[candidate]))
        first = next(iter(item))
        return (first, str(item[first]))


    def write_same(a, b):
        akind, aop = op_of(a)
        bkind, bop = op_of(b)
        if aop["TableName"] != bop["TableName"]:
            return False
        if akind == "Put" and bkind == "Put":
            return _put_pk(aop) == _put_pk(bop)
        if akind == "Put":
            return all(aop["Item"].get(c) == v
                       for c, v in bop["Key"].items())
        if bkind == "Put":
            return all(bop["Item"].get(c) == v
                       for c, v in aop["Key"].items())
        return aop.get("Key") == bop.get("Key")

    deduped = []
    for index, entry in enumerate(result):
        if entry.get("ConditionCheck"):
            deduped.append(entry)
            continue
        if any(
            write_same(entry, later)
            for later in result[index + 1:]
            if not later.get("ConditionCheck")
        ):
            continue
        deduped.append(entry)
    return deduped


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
        return params

    def get_new_connection(self, conn_params):
        conn_params = dict(conn_params)
        profile_name = conn_params.pop("profile_name", None)
        self._conn_params = conn_params
        self._profile_name = profile_name
        if profile_name:
            session = boto3.Session(profile_name=profile_name)
            return session.resource("dynamodb", **conn_params)
        return boto3.resource("dynamodb", **conn_params)

    def transact_client(self):
        # The resource's meta client carries DynamoDB transform
        # handlers that mangle already-serialized transact items;
        # transact calls need a plain client.
        if getattr(self, "_profile_name", None):
            session = boto3.Session(profile_name=self._profile_name)
            return session.client("dynamodb", **self._conn_params)
        return boto3.client("dynamodb", **getattr(self, "_conn_params", {}))

    def _set_autocommit(self, autocommit):
        pass

    # Buffered transactions: writes inside atomic() accumulate
    # and flush as one TransactWriteItems at commit. Savepoints
    # are buffer marks. Rollback discards the buffer, so unique
    # shadows never leak.
    @property
    def buffering(self):
        return self.in_atomic_block

    def buffer_write(self, transact_item, overlay=None):
        self._write_buffer.append(transact_item)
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