"""Task 1.4 comparative battery: same dataset, DynamoDB vs SQLite.

Every query runs against both backends and must return the same
result. Divergence is a backend bug or a documented refusal,
never a silent difference.
"""

import unittest

from django.db import connections, models
from django.db.models import Q

try:
    import test_compiler_spike as spike
except ImportError:  # package-style invocation
    from tests import test_compiler_spike as spike

Author = spike.Author
Book = spike.Book
_create_tables = spike._create_tables
_delete_tables = spike._delete_tables
_resource = spike._resource


def setUpModule():
    spike.setUpModule()


def tearDownModule():
    spike.tearDownModule()

AUTHORS = ["Ada Lovelace", "Alan Turing", "Grace Hopper"]
BOOKS = [
    ("Notes on the Analytical Engine", 120, 0),
    ("Computing Machinery", 80, 1),
    ("Sketch of the Analytical Engine", 200, 0),
    ("Compilers and Cobol", 340, 2),
    ("On Computable Numbers", 36, 1),
]


class ComparativeQueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from django.apps import apps

        with connections["sqlite"].schema_editor() as editor:
            for model in apps.get_app_config("testapp").get_models():
                editor.create_model(model)

    def setUp(self):
        self.resource = _resource()
        _delete_tables(self.resource)
        _create_tables(self.resource)
        Book.objects.using("sqlite").all().delete()
        Author.objects.using("sqlite").all().delete()
        self.authors = {}
        for using in ("default", "sqlite"):
            authors = [Author.objects.using(using).create(name=name)
                       for name in AUTHORS]
            self.authors[using] = authors
            for title, pages, author_index in BOOKS:
                Book.objects.using(using).create(
                    title=title, pages=pages, author=authors[author_index]
                )

    def tearDown(self):
        _delete_tables(self.resource)

    def titles(self, using, queryset):
        return sorted(queryset.using(using).values_list("title", flat=True))

    def assert_same_titles(self, make_queryset):
        self.assertEqual(
            self.titles("default", make_queryset()),
            self.titles("sqlite", make_queryset()),
        )

    def test_lookups_match_sqlite(self):
        queries = [
            lambda: Book.objects.filter(pages__gt=100),
            lambda: Book.objects.filter(pages__gte=120),
            lambda: Book.objects.filter(pages__lt=100),
            lambda: Book.objects.filter(pages__lte=80),
            lambda: Book.objects.filter(pages__in=[80, 120, 999]),
            lambda: Book.objects.filter(pages__range=(80, 200)),
            lambda: Book.objects.filter(title__contains="Engine"),
            lambda: Book.objects.filter(title__icontains="engine"),
            lambda: Book.objects.filter(title__startswith="On"),
            lambda: Book.objects.filter(title__endswith="Numbers"),
            lambda: Book.objects.filter(title__isnull=True),
            lambda: Book.objects.exclude(pages__gt=100),
            lambda: Book.objects.filter(
                Q(pages__lt=100) | Q(pages__gt=300)
            ),
            lambda: Book.objects.filter(
                Q(pages__gt=50) & ~Q(title__contains="Engine")
            ),
            lambda: Book.objects.filter(author__name="Ada Lovelace"),
            lambda: Book.objects.exclude(author__name="Ada Lovelace"),
        ]
        for make_queryset in queries:
            self.assert_same_titles(make_queryset)

    def test_ordering_slice_count_exists_match_sqlite(self):
        for using in ("default", "sqlite"):
            ordered = list(
                Book.objects.using(using)
                .order_by("pages")
                .values_list("pages", flat=True)
            )
            self.assertEqual(ordered, [36, 80, 120, 200, 340], using)
            sliced = list(
                Book.objects.using(using)
                .order_by("-pages")[1:3]
                .values_list("pages", flat=True)
            )
            self.assertEqual(sliced, [200, 120], using)
            self.assertEqual(Book.objects.using(using).count(), 5, using)
            self.assertTrue(
                Book.objects.using(using).filter(pages__gt=300).exists()
            )
            self.assertFalse(
                Book.objects.using(using).filter(pages__gt=999).exists()
            )
            self.assertEqual(
                Book.objects.using(using).order_by("pages").first().pages,
                36,
            )
            self.assertEqual(
                Book.objects.using(using).order_by("pages").last().pages,
                340,
            )

    def test_values_match_sqlite(self):
        for using in ("default", "sqlite"):
            rows = sorted(
                Book.objects.using(using).values("title", "pages"),
                key=lambda row: row["title"],
            )
            self.assertEqual(len(rows), 5, using)
            self.assertEqual(rows[0]["pages"], 340, using)


if __name__ == "__main__":
    unittest.main()
