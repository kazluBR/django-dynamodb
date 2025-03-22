from django.db.backends.base.operations import BaseDatabaseOperations

class DatabaseOperations(BaseDatabaseOperations):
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
