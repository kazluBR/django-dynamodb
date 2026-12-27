import unittest

from django_dynamodb.features import DatabaseFeatures


class HonestFeaturesTests(unittest.TestCase):
    def setUp(self):
        self.features = DatabaseFeatures(connection=None)

    def test_unimplemented_capabilities_are_declared_false(self):
        for flag in [
            "atomic_transactions",
            "supports_select_union",
            "supports_partial_indexes",
            "supports_expression_indexes",
            "supports_json_field",
            "supports_foreign_keys",
            "supports_ignore_conflicts",
            "supports_timezones",
        ]:
            self.assertFalse(getattr(self.features, flag), flag)

    def test_bulk_insert_is_declared(self):
        self.assertTrue(self.features.has_bulk_insert)
        self.assertTrue(self.features.can_return_rows_from_bulk_insert)

    def test_buffered_transactions_are_declared(self):
        self.assertTrue(self.features.supports_transactions)
        self.assertTrue(self.features.uses_savepoints)

    def test_insert_returning_pk_is_declared(self):
        self.assertTrue(self.features.can_return_columns_from_insert)


if __name__ == "__main__":
    unittest.main()
