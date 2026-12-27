from django.db.backends.base.introspection import BaseDatabaseIntrospection

class DatabaseIntrospection(BaseDatabaseIntrospection):
    def get_table_list(self, cursor):
        return []

    def get_table_description(self, cursor, table_name):
        return []

    def get_relations(self, cursor, table_name):
        return {}

    def get_indexes(self, cursor, table_name):
        return {}

    def get_constraints(self, cursor, table_name):
        return {}
