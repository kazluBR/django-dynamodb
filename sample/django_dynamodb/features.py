from django.db.backends.base.features import BaseDatabaseFeatures

class DatabaseFeatures(BaseDatabaseFeatures):
    supports_transactions = False
    can_introspect_autofield = True
    can_introspect_binary_field = False
    supports_subqueries = False
    supports_timezones = False
    has_bulk_insert = False