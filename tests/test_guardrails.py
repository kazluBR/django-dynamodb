import logging
import unittest

from django.db import NotSupportedError, connection

try:
    import test_compiler_spike as spike
except ImportError:
    from tests import test_compiler_spike as spike

Author = spike.Author
from tests.testapp.models import Member


def setUpModule():
    spike.setUpModule()


def tearDownModule():
    spike.tearDownModule()


class GuardrailTests(unittest.TestCase):
    def setUp(self):
        resource = spike._resource()
        spike._delete_tables(resource)
        spike._delete_extra_tables(resource)
        spike._create_tables(resource)
        spike._create_extra_tables(resource)
        self.options = connection.settings_dict.setdefault("OPTIONS", {})

    def tearDown(self):
        self.options.pop("strict_scan", None)
        self.options.pop("consistent_read", None)

    def test_logger_name_and_scan_warning_dedupe(self):
        from django_dynamodb import compiler

        compiler._warned_scans.clear()
        Author.objects.create(name="Ada")
        with self.assertLogs(
            "django.db.backends.dynamodb", level="WARNING"
        ) as logs:
            list(Author.objects.filter(name="Ada"))
            list(Author.objects.filter(name="Ada"))
        scans = [line for line in logs.output if "scan" in line]
        self.assertEqual(len(scans), 1)

    def test_strict_scan_refuses(self):
        self.options["strict_scan"] = True
        with self.assertRaises(NotSupportedError):
            list(Author.objects.filter(name="Ada"))
        # Full listing still works under strict mode.
        Author.objects.create(name="Ada")
        self.assertEqual(len(list(Author.objects.all())), 1)

    def test_full_listing_scan_is_debug_not_warning(self):
        Author.objects.create(name="Ada")
        with self.assertLogs(
            "django.db.backends.dynamodb", level="DEBUG"
        ) as logs:
            list(Author.objects.all())
        self.assertFalse(
            any("WARNING" in line for line in logs.output)
        )

    def test_unique_lookup_via_shadow_no_scan(self):
        Member.objects.create(
            email="lucas@example.com", team="t", seat=1
        )
        found = Member.objects.filter(email="lucas@example.com").first()
        self.assertIsNotNone(found)
        self.assertEqual(
            connection.last_query_plan["path"], "unique_shadow"
        )
        missing = Member.objects.filter(email="nobody@example.com").first()
        self.assertIsNone(missing)
        self.assertEqual(
            connection.last_query_plan["path"], "unique_shadow"
        )

    def test_consistent_read_option(self):
        self.options["consistent_read"] = True
        author = Author.objects.create(name="Ada")
        self.assertEqual(Author.objects.get(pk=author.pk).name, "Ada")
        self.assertEqual(
            len(list(Author.objects.filter(name="Ada"))), 1
        )


class BatchGetInTests(unittest.TestCase):
    def setUp(self):
        resource = spike._resource()
        spike._delete_tables(resource)
        spike._create_tables(resource)

    def test_pk_in_uses_batch_get_and_dedupes(self):

        first = Author.objects.create(name="Ada")
        Author.objects.create(name="Alan")
        result = list(
            Author.objects.filter(pk__in=[first.pk, first.pk])
        )
        self.assertEqual([a.pk for a in result], [first.pk])
        self.assertEqual(
            connection.last_query_plan["path"], "batch_get_in"
        )


class IexactShadowTests(unittest.TestCase):
    def setUp(self):
        resource = spike._resource()
        spike._delete_tables(resource)
        spike._delete_extra_tables(resource)
        spike._create_tables(resource)
        spike._create_extra_tables(resource)

    def test_iexact_unique_lookup_no_scan(self):
        Member.objects.create(email="Ada@Example.com", team="core", seat=1)
        result = list(
            Member.objects.filter(email__iexact="ada@example.com")
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(
            connection.last_query_plan["path"], "iexact_shadow"
        )


class WaitGsiTests(unittest.TestCase):
    def test_wait_gsi_expiry_raises(self):
        from unittest.mock import MagicMock

        from django.db import OperationalError

        from django_dynamodb.schema import DatabaseSchemaEditor

        editor = DatabaseSchemaEditor(connection)
        client = MagicMock()
        client.describe_table.return_value = {"Table": {
            "GlobalSecondaryIndexes": [
                {"IndexName": "channel-index",
                 "IndexStatus": "CREATING"}
            ]
        }}
        editor._resource = lambda: MagicMock(
            meta=MagicMock(client=client)
        )
        options = connection.settings_dict.setdefault("OPTIONS", {})
        options["gsi_wait_timeout"] = 0.2
        try:
            with self.assertRaises(OperationalError):
                editor._wait_gsi("t", "channel-index", present=True)
        finally:
            options.pop("gsi_wait_timeout", None)


class WaitGsiRerunTests(unittest.TestCase):
    def _editor(self, status):
        from unittest.mock import MagicMock

        from django_dynamodb.schema import DatabaseSchemaEditor

        editor = DatabaseSchemaEditor(connection)
        client = MagicMock()
        client.describe_table.return_value = {"Table": {
            "GlobalSecondaryIndexes": [
                {"IndexName": "source-index",
                 "IndexStatus": status}
            ]
        }}
        editor._resource = lambda: MagicMock(
            meta=MagicMock(client=client)
        )
        editor._table_name = lambda model: "t"
        return editor, client

    def test_existing_creating_gsi_waits_and_expires(self):
        from django.db import OperationalError

        editor, client = self._editor("CREATING")
        options = connection.settings_dict.setdefault("OPTIONS", {})
        options["gsi_wait_timeout"] = 0.2
        try:
            with self.assertRaises(OperationalError):
                editor._add_gsi(object(), "source-index", None, None)
        finally:
            options.pop("gsi_wait_timeout", None)
        client.update_table.assert_not_called()

    def test_existing_active_gsi_returns_fast(self):
        editor, client = self._editor("ACTIVE")
        editor._add_gsi(object(), "source-index", None, None)
        client.update_table.assert_not_called()
