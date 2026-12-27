"""Test database creation by table prefix (Task 3.6).

There is no database to create in DynamoDB; isolation is
a ``test_`` prefix on every table. create_test_db swaps
the prefix and migrates, destroy_test_db deletes the
prefixed tables and restores the original prefix.

Rollback isolation is honest: TestCase wraps each test
in atomic(), and buffered writes that never commit are
discarded, so rollback works within the transaction
limits. TransactionTestCase flush empties tables by
scan-delete through sql_flush.
"""

from django.db.backends.base.creation import BaseDatabaseCreation


class DatabaseCreation(BaseDatabaseCreation):
    def _test_prefix(self):
        original = self.connection.settings_dict.get("PREFIX_NAME") or ""
        test = self.connection.settings_dict.get("TEST") or {}
        return test.get("PREFIX_NAME") or f"test_{original}".rstrip("_")

    def create_test_db(self, verbosity=1, autoclobber=False,
                       serialize=True, keepdb=False):
        self._original_prefix = self.connection.settings_dict.get(
            "PREFIX_NAME"
        )
        self.connection.settings_dict["PREFIX_NAME"] = self._test_prefix()
        from django.core.management import call_command

        call_command(
            "migrate", run_syncdb=True, verbosity=0,
            database=self.connection.alias,
        )
        return self.connection.settings_dict["PREFIX_NAME"]

    def destroy_test_db(self, old_database_name=None, verbosity=1,
                        keepdb=False, suffix=None):
        if keepdb:
            return
        prefix = self.connection.settings_dict.get("PREFIX_NAME") or ""
        self.connection.ensure_connection()
        client = self.connection.connection.meta.client
        kwargs = {}
        names = []
        while True:
            response = client.list_tables(**kwargs)
            names.extend(
                name for name in response.get("TableNames", [])
                if name.startswith(f"{prefix}_")
            )
            if "LastEvaluatedTableName" not in response:
                break
            kwargs["ExclusiveStartTableName"] = response[
                "LastEvaluatedTableName"
            ]
        for name in names:
            client.delete_table(TableName=name)
        for name in names:
            self.connection.connection.Table(name).wait_until_not_exists()
        if hasattr(self, "_original_prefix"):
            if self._original_prefix is None:
                self.connection.settings_dict.pop("PREFIX_NAME", None)
            else:
                self.connection.settings_dict["PREFIX_NAME"] = (
                    self._original_prefix
                )
