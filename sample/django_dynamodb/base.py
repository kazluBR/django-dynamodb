from django.db.backends.base.base import BaseDatabaseWrapper
import boto3

class DatabaseWrapper(BaseDatabaseWrapper):
    vendor = "dynamodb"

    def __init__(self, settings_dict, alias="default"):
        super().__init__(settings_dict, alias)
        self.settings_dict = settings_dict
        self.connection = None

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