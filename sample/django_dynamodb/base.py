from django.db.backends.base.base import BaseDatabaseWrapper
from .operations import DatabaseOperations
from .client import DatabaseClient
from .creation import DatabaseCreation
from .features import DatabaseFeatures
from .introspection import DatabaseIntrospection
from .schema import DatabaseSchemaEditor
from .cursor import DatabaseCursor
import boto3

class Database:
    DataError = Exception
 
class DatabaseWrapper(BaseDatabaseWrapper):
    vendor = "dynamodb"
    display_name = "DynamoDB"

    Database = Database
    SchemaEditorClass = DatabaseSchemaEditor

    client_class = DatabaseClient
    creation_class = DatabaseCreation
    features_class = DatabaseFeatures
    introspection_class = DatabaseIntrospection
    ops_class = DatabaseOperations
    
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

    def get_connection_params(self):
        return {
            "region_name": self.settings_dict.get("REGION", "us-east-1"),
            "aws_access_key_id": self.settings_dict.get("AWS_ACCESS_KEY_ID"),
            "aws_secret_access_key": self.settings_dict.get("AWS_SECRET_ACCESS_KEY"),
        }

    def get_new_connection(self, conn_params):
        return boto3.resource("dynamodb", **conn_params)

    def _set_autocommit(self, autocommit):
        pass

    def commit(self):
        pass

    def close(self):
        self.connection = None

    def is_usable(self):
        return self._connection is not None
    
    def create_cursor(self, name=None):
        return DatabaseCursor(self.connection)