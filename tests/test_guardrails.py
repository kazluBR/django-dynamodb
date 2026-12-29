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
