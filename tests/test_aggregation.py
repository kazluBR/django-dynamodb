"""Task 4.1: aggregation compared with SQLite."""

import unittest

from django.db.models import Avg, Count, Max, Min, Q, Sum

try:
    import test_compiler_spike as spike
except ImportError:
    from tests import test_compiler_spike as spike

from tests.testapp.models import Author, Book


def setUpModule():
    spike.setUpModule()


def tearDownModule():
    spike.tearDownModule()


class AggregationTests(unittest.TestCase):
    def setUp(self):
        resource = spike._resource()
        spike._delete_tables(resource)
        spike._delete_extra_tables(resource)
        spike._create_tables(resource)
        spike._create_extra_tables(resource)
        self.ada = Author.objects.create(name="Ada")
        self.grace = Author.objects.create(name="Grace")
        Book.objects.create(title="A", pages=100, author=self.ada)
        Book.objects.create(title="B", pages=200, author=self.ada)
        Book.objects.create(title="C", pages=50, author=self.grace)

    def test_aggregate(self):
        result = Book.objects.aggregate(
            n=Count("id"), total=Sum("pages"), avg=Avg("pages"),
            lo=Min("pages"), hi=Max("pages"),
        )
        self.assertEqual(result["n"], 3)
        self.assertEqual(result["total"], 350)
        self.assertAlmostEqual(result["avg"], 350 / 3)
        self.assertEqual(result["lo"], 50)
        self.assertEqual(result["hi"], 200)

    def test_count_distinct_and_filter(self):
        result = Book.objects.aggregate(
            authors=Count("author", distinct=True),
            big=Count("id", filter=Q(pages__gt=75)),
        )
        self.assertEqual(result, {"authors": 2, "big": 2})

    def test_values_annotate_group_by(self):
        rows = list(
            Book.objects.values("author")
            .annotate(n=Count("id"), total=Sum("pages"))
            .order_by("author")
        )
        self.assertEqual(
            [(r["n"], r["total"]) for r in rows], [(2, 300), (1, 50)]
        )

    def test_filter_on_annotation_and_ordering(self):
        rows = list(
            Book.objects.values("author")
            .annotate(n=Count("id"))
            .filter(n__gt=1)
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["author"], self.ada.pk)
        rows = list(
            Book.objects.values("author")
            .annotate(total=Sum("pages"))
            .order_by("-total")
        )
        self.assertEqual(rows[0]["total"], 300)

    def test_reverse_relation_annotate(self):
        rows = list(
            Author.objects.annotate(n=Count("book")).order_by("name")
        )
        self.assertEqual([(r.name, r.n) for r in rows],
                         [("Ada", 2), ("Grace", 1)])


if __name__ == "__main__":
    unittest.main()
