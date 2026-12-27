"""Task 3.4: schema editor alteration, data preserved."""

import unittest

from django.db import NotSupportedError, connection, models

try:
    import test_compiler_spike as spike
except ImportError:
    from tests import test_compiler_spike as spike

from tests.testapp.models import Catalog


def setUpModule():
    spike.setUpModule()


def tearDownModule():
    spike.tearDownModule()


class SchemaAlterTests(unittest.TestCase):
    def setUp(self):
        self.resource = spike._resource()
        client = self.resource.meta.client
        for name in ("spike_catalog", "spike_counters", "spike_unique"):
            try:
                client.delete_table(TableName=name)
                self.resource.Table(name).wait_until_not_exists()
            except client.exceptions.ResourceNotFoundException:
                pass
        with connection.schema_editor() as editor:
            editor.create_model(Catalog)
        Catalog.objects.create(code="A1", nickname="bee", team="t", seat=1)
        Catalog.objects.create(code="A2", nickname=None, team="t", seat=2)

    def _raw(self):
        table = self.resource.Table("spike_catalog")
        return sorted(table.scan()["Items"], key=lambda i: i["code"])

    def test_add_field_with_default_backfills(self):
        field = models.CharField(max_length=20, default="new")
        field.set_attributes_from_name("status")
        with connection.schema_editor() as editor:
            editor.add_field(Catalog, field)
        self.assertEqual([i["status"] for i in self._raw()],
                         ["new", "new"])

    def test_remove_field_strips_attribute_and_gsi(self):
        field = Catalog._meta.get_field("nickname")
        with connection.schema_editor() as editor:
            editor.remove_field(Catalog, field)
        self.assertTrue(all("nickname" not in i for i in self._raw()))
        table = self.resource.meta.client.describe_table(
            TableName="spike_catalog"
        )["Table"]
        names = {g["IndexName"]
                 for g in table.get("GlobalSecondaryIndexes", [])}
        self.assertNotIn("nickname-index", names)

    def test_rename_field_moves_values(self):
        old = Catalog._meta.get_field("team")
        new = models.CharField(max_length=50)
        new.set_attributes_from_name("squad")
        with connection.schema_editor() as editor:
            editor.rename_field(Catalog, old, new)
        raw = self._raw()
        self.assertEqual([i["squad"] for i in raw], ["t", "t"])
        self.assertTrue(all("team" not in i for i in raw))

    def test_alter_field_type_rewrite(self):
        old = Catalog._meta.get_field("seat")
        new = models.CharField(max_length=10)
        new.set_attributes_from_name("seat")
        with connection.schema_editor() as editor:
            editor.alter_field(Catalog, old, new)
        self.assertEqual([i["seat"] for i in self._raw()], ["1", "2"])

    def test_add_and_remove_index(self):
        index = models.Index(fields=["seat"], name="catalog_seat_idx")
        with connection.schema_editor() as editor:
            editor.add_index(Catalog, index)
        table = self.resource.meta.client.describe_table(
            TableName="spike_catalog"
        )["Table"]
        names = {g["IndexName"] for g in table["GlobalSecondaryIndexes"]}
        self.assertIn("catalog_seat_idx", names)
        with connection.schema_editor() as editor:
            editor.remove_index(Catalog, index)
        table = self.resource.meta.client.describe_table(
            TableName="spike_catalog"
        )["Table"]
        names = {g["IndexName"]
                 for g in table.get("GlobalSecondaryIndexes", [])}
        self.assertNotIn("catalog_seat_idx", names)

    def test_runsql_refuses(self):
        with connection.schema_editor() as editor:
            with self.assertRaises(NotSupportedError):
                editor.execute_sql("SELECT 1")


if __name__ == "__main__":
    unittest.main()
