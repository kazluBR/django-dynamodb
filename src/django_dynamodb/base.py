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

class Database:
    DataError = Exception
 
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
        if profile_name:
            session = boto3.Session(profile_name=profile_name)
            return session.resource("dynamodb", **conn_params)
        return boto3.resource("dynamodb", **conn_params)

    def _set_autocommit(self, autocommit):
        pass

    def commit(self):
        pass

    def rollback(self):
        # Transactions are not supported yet (supports_transactions is
        # False); there is nothing to roll back. Buffered transactions
        # are planned for a later phase, and this must become a real
        # rollback or an explicit error then, never a silent fake.
        pass

    def close(self):
        self.connection = None

    def is_usable(self):
        return self._connection is not None
    
    def create_cursor(self, name=None):
        return DatabaseCursor(self.connection)