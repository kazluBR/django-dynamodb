from django.db.backends.base.operations import BaseDatabaseOperations

class DatabaseOperations(BaseDatabaseOperations):
    # The spike compiler reads the ORM query tree directly; no SQL is
    # generated or parsed. See django_dynamodb/compiler.py.
    compiler_module = "django_dynamodb.compiler"

    def quote_name(self, name):
        return name

    def no_limit_value(self):
        return None

    def last_insert_id(self, cursor, table_name, pk_name):
        return None

    def sql_flush(self, style, tables, sequences=None, allow_cascade=False, reset_sequences=False):
        # Flush by scan-delete, executed here; no SQL exists
        # to return. Used by TransactionTestCase and the
        # flush command.
        self.connection.ensure_connection()
        resource = self.connection.connection
        prefix = self.connection.settings_dict.get("PREFIX_NAME") or ""
        for name in tables:
            physical = f"{prefix}_{name}" if prefix else name
            table = resource.Table(physical)
            try:
                key_schema = table.key_schema
            except resource.meta.client.exceptions.ResourceNotFoundException:
                continue
            pk = key_schema[0]["AttributeName"]
            kwargs = {"ProjectionExpression": "#pk",
                      "ExpressionAttributeNames": {"#pk": pk}}
            while True:
                response = table.scan(**kwargs)
                for item in response.get("Items", []):
                    table.delete_item(Key={pk: item[pk]})
                if "LastEvaluatedKey" not in response:
                    break
                kwargs["ExclusiveStartKey"] = response["LastEvaluatedKey"]
        # Unique shadows and counters reset with the data.
        for suffix, key in (("unique", "key"), ("counters", "name")):
            physical = f"{prefix}_{suffix}" if prefix else suffix
            table = resource.Table(physical)
            try:
                response = table.scan(ProjectionExpression="#k",
                                  ExpressionAttributeNames={"#k": key})
            except resource.meta.client.exceptions.ResourceNotFoundException:
                continue
            for item in response.get("Items", []):
                table.delete_item(Key={key: item[key]})
        return []

    def adapt_boolean_value(self, value):
        return bool(value)
