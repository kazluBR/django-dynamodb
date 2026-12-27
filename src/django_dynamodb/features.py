from django.db.backends.base.features import BaseDatabaseFeatures

class DatabaseFeatures(BaseDatabaseFeatures):
    supports_transactions = False
    can_introspect_autofield = True
    can_introspect_binary_field = False
    supports_subqueries = False
    supports_timezones = False
    has_bulk_insert = False
    # The insert compiler returns the generated primary key.
    can_return_columns_from_insert = True
    uses_savepoints = False
