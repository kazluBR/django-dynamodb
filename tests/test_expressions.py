"""Task 4.2: expression matrix, supported and refused."""

import unittest

from django.db import NotSupportedError
from django.db.models import Case, F, Q, Value, When
from django.db.models.functions import Cast, Coalesce, Length, Lower

try:
    import test_compiler_spike as spike
except ImportError:
    from tests import test_compiler_spike as spike

from tests.testapp.models import Author, Book, Catalog


def setUpModule():
    spike.setUpModule()


def tearDownModule():
    spike.tearDownModule()


class ExpressionTests(unittest.TestCase):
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
        from django.db import connection
        with connection.schema_editor() as editor:
            editor.create_model(Catalog)
        self.ada = Author.objects.create(name="Ada")
        Book.objects.create(title="Alpha", pages=100, author=self.ada)
        Book.objects.create(title="Beta", pages=200, author=self.ada)

    def test_f_in_update_and_filter(self):
        Book.objects.filter(title="Alpha").update(pages=F("pages") + 5)
        self.assertEqual(Book.objects.get(title="Alpha").pages, 105)
        rows = list(Book.objects.filter(pages__gt=F("id")))
        self.assertEqual(len(rows), 2)

    def test_case_when_coalesce_cast_annotate(self):
        Catalog.objects.create(code="A1", nickname=None, team="t", seat=1)
        rows = list(Catalog.objects.annotate(
            label=Coalesce("nickname", Value("none")),
            seat_text=Cast("seat", output_field=__import__(
                "django.db.models", fromlist=["CharField"]
            ).CharField()),
            size=Case(
                When(seat__gte=1, then=Value("big")),
                default=Value("small"),
            ),
        ))
        self.assertEqual(rows[0].label, "none")
        self.assertEqual(rows[0].seat_text, "1")
        self.assertEqual(rows[0].size, "big")

    def test_functions_annotate(self):
        rows = list(
            Book.objects.annotate(
                lowered=Lower("title"), title_len=Length("title")
            ).order_by("title")
        )
        self.assertEqual(rows[0].lowered, "alpha")
        self.assertEqual(rows[0].title_len, 5)

    def test_unsupported_expression_refuses(self):
        from django.db.models import Exists, OuterRef
        with self.assertRaises(NotSupportedError):
            list(Book.objects.annotate(
                has_author=Exists(
                    Author.objects.filter(pk=OuterRef("author"))
                )
            ))


if __name__ == "__main__":
    unittest.main()
