from django.db.backends.base.base import BaseDatabaseWrapper
from .operations import DatabaseOperations
from .client import DatabaseClient
from .creation import DatabaseCreation
from .features import DatabaseFeatures
from .introspection import DatabaseIntrospection
import boto3

class DatabaseWrapper(BaseDatabaseWrapper):
    vendor = "dynamodb"
    client_class = DatabaseClient
    creation_class = DatabaseCreation
    features_class = DatabaseFeatures
    introspection_class = DatabaseIntrospection
    ops_class = DatabaseOperations

    def __init__(self, settings_dict, alias="default"):
        super().__init__(settings_dict, alias)
        self.settings_dict = settings_dict
        self.connection = None
        self.ops = self.ops_class(self)
        self.client = self.client_class(self)
        self.creation = self.creation_class(self)
        self.features = self.features_class(self)
        self.introspection = self.introspection_class(self)

    def get_connection_params(self):
        return {
            "region_name": self.settings_dict.get("REGION", "us-east-1"),
            "aws_access_key_id": self.settings_dict.get("AWS_ACCESS_KEY_ID"),
            "aws_secret_access_key": self.settings_dict.get("AWS_SECRET_ACCESS_KEY"),
        }

    def get_new_connection(self, conn_params):
        return boto3.resource("dynamodb", **conn_params)

    def connect(self):
        if self.connection is None:
            self.connection = self.get_new_connection(self.get_connection_params())

    def close(self):
        self.connection = None

    def is_usable(self):
        return self.connection is not None