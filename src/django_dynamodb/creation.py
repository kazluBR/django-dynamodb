from django.db.backends.base.creation import BaseDatabaseCreation

class DatabaseCreation(BaseDatabaseCreation):
    def create_test_db(self, *args, **kwargs):
        pass  # DynamoDB doesn't need to create a database

    def destroy_test_db(self, *args, **kwargs):
        pass  # DynamoDB doesn't need to destroy a database