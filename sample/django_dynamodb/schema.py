from django.db.backends.base.schema import BaseDatabaseSchemaEditor

class DatabaseSchemaEditor(BaseDatabaseSchemaEditor):
    def create_model(self, model):
        table_name = model._meta.db_table
        key_field = model._meta.pk.name

        with self.connection.cursor() as cursor:
            create_sql = f"CREATE TABLE {table_name} ({key_field} STRING PRIMARY KEY)"
            cursor.execute(create_sql)
