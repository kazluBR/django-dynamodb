"""Task 3.3: schema editor, billing, GSI conventions."""

import os
import subprocess
import sys
import unittest

from django.db import connection

try:
    import test_compiler_spike as spike
except ImportError:
    from tests import test_compiler_spike as spike

from tests.testapp.models import Catalog


def setUpModule():
    spike.setUpModule()


def tearDownModule():
    spike.tearDownModule()


class SchemaEditorTests(unittest.TestCase):
    def setUp(self):
        self.resource = spike._resource()
        client = self.resource.meta.client
        for name in ("spike_catalog", "spike_counters", "spike_unique"):
            try:
                client.delete_table(TableName=name)
                self.resource.Table(name).wait_until_not_exists()
            except client.exceptions.ResourceNotFoundException:
                pass

    def test_create_model_gsis_keys_only_and_idempotent(self):
        with connection.schema_editor() as editor:
            editor.create_model(Catalog)
            editor.create_model(Catalog)  # idempotent
        table = self.resource.meta.client.describe_table(
            TableName="spike_catalog"
        )["Table"]
        self.assertEqual(table["BillingModeSummary"]["BillingMode"],
                         "PAY_PER_REQUEST")
        gsis = {g["IndexName"]: g for g in table["GlobalSecondaryIndexes"]}
        self.assertIn("code-index", gsis)
        self.assertIn("nickname-index", gsis)
        self.assertIn("catalog_team_seat_idx", gsis)
        self.assertEqual(
            gsis["code-index"]["Projection"]["ProjectionType"], "KEYS_ONLY"
        )
        self.assertEqual(
            [k["KeyType"] for k in gsis["code-index"]["KeySchema"]],
            ["HASH", "RANGE"],
        )
        # Aux tables bootstrapped.
        for name in ("spike_counters", "spike_unique"):
            self.resource.meta.client.describe_table(TableName=name)

    def test_db_index_and_meta_index_reads_use_gsi(self):
        with connection.schema_editor() as editor:
            editor.create_model(Catalog)
        Catalog.objects.create(code="A1", nickname=None, team="t", seat=1)
        Catalog.objects.create(code="A2", nickname="bee", team="t", seat=2)
        found = list(Catalog.objects.filter(code="A1"))
        self.assertEqual(connection.last_query_plan["path"], "gsi_query")
        self.assertEqual(found[0].team, "t")  # full item via BatchGet
        found = list(Catalog.objects.filter(team="t", seat=2))
        self.assertEqual(connection.last_query_plan["index"],
                         "catalog_team_seat_idx")
        self.assertEqual(found[0].code, "A2")

    def test_nullable_indexed_key_uses_sentinel(self):
        with connection.schema_editor() as editor:
            editor.create_model(Catalog)
        Catalog.objects.create(code="A1", nickname=None, team="t", seat=1)
        found = list(Catalog.objects.filter(nickname__isnull=True))
        self.assertEqual(len(found), 1)
        self.assertIsNone(found[0].nickname)

    def test_provisioned_billing_applies_to_table_and_gsis(self):
        original = connection.settings_dict.get("OPTIONS")
        connection.settings_dict["OPTIONS"] = {
            "BILLING_MODE": "PROVISIONED",
            "READ_CAPACITY": 7,
            "WRITE_CAPACITY": 3,
        }
        try:
            with connection.schema_editor() as editor:
                editor.create_model(Catalog)
        finally:
            if original is None:
                connection.settings_dict.pop("OPTIONS", None)
            else:
                connection.settings_dict["OPTIONS"] = original
        table = self.resource.meta.client.describe_table(
            TableName="spike_catalog"
        )["Table"]
        throughput = table["ProvisionedThroughput"]
        self.assertEqual(throughput["ReadCapacityUnits"], 7)
        self.assertEqual(throughput["WriteCapacityUnits"], 3)
        for gsi in table["GlobalSecondaryIndexes"]:
            self.assertEqual(
                gsi["ProvisionedThroughput"]["ReadCapacityUnits"], 7
            )

    def test_migrate_from_zero_subprocess(self):
        root = os.path.join(os.path.dirname(__file__), "..")
        result = subprocess.run(
            [sys.executable, os.path.join("tests", "migrate_smoke.py")],
            cwd=root, capture_output=True, text=True,
            env=os.environ.copy(),
        )
        self.assertEqual(result.returncode, 0,
                         result.stdout + result.stderr)
        self.assertIn("MIGRATE SMOKE OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
