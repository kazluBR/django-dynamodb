"""Task 3.5: introspection and inspectdb."""

import io
import unittest

from django.core.management import call_command
from django.db import connection

try:
    import test_compiler_spike as spike
except ImportError:
    from tests import test_compiler_spike as spike

from tests.testapp.models import Book, Catalog


def setUpModule():
    spike.setUpModule()


def tearDownModule():
    spike.tearDownModule()


class IntrospectionTests(unittest.TestCase):
    def setUp(self):
        resource = spike._resource()
        spike._delete_tables(resource)
        spike._delete_extra_tables(resource)
        spike._create_tables(resource)
        spike._create_extra_tables(resource)
        client = resource.meta.client
        try:
            client.delete_table(TableName="spike_catalog")
            resource.Table("spike_catalog").wait_until_not_exists()
        except client.exceptions.ResourceNotFoundException:
            pass
        with connection.schema_editor() as editor:
            editor.create_model(Catalog)

    def test_table_list_and_description(self):
        with connection.cursor() as cursor:
            tables = {
                t.name
                for t in connection.introspection.get_table_list(cursor)
            }
            self.assertIn("catalog", tables)
            self.assertIn("book", tables)
            description = connection.introspection.get_table_description(
                cursor, "catalog"
            )
        self.assertEqual(
            [c.name for c in description],
            ["id", "code", "nickname", "team", "seat"],
        )

    def test_relations_and_constraints(self):
        with connection.cursor() as cursor:
            relations = connection.introspection.get_relations(
                cursor, "book"
            )
            constraints = connection.introspection.get_constraints(
                cursor, "catalog"
            )
        self.assertEqual(relations["author_id"], ("id", "author"))
        self.assertTrue(constraints["PRIMARY"]["primary_key"])
        self.assertIn("code-index", constraints)
        self.assertIn("catalog_team_seat_idx", constraints)

    def test_inspectdb_generates_models(self):
        out = io.StringIO()
        call_command("inspectdb", "catalog", stdout=out)
        generated = out.getvalue()
        self.assertIn("class Catalog", generated)
        self.assertIn("code =", generated)


if __name__ == "__main__":
    unittest.main()
