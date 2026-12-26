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

    def sql_flush(self, style, tables, sequences, allow_cascade=False):
        return []

    def adapt_boolean_value(self, value):
        return bool(value)
