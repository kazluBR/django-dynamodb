from django.db.backends.base.schema import BaseDatabaseSchemaEditor

class DatabaseSchemaEditor(BaseDatabaseSchemaEditor):
    
    def alter_field(self, model, old_field, new_field, strict=False):
        return
