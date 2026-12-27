"""Task 2.1: FK, reverse relation, select/prefetch with cost checks.

The access path is part of the contract: relationship queries
must hit GetItem, GSI Query or BatchGetItem, never a silent
Scan. Tests assert connection.last_query_plan, not just results.
"""

import unittest

from django.db import connection

try:
    import test_compiler_spike as spike
except ImportError:
    from tests import test_compiler_spike as spike

Author = spike.Author
Book = spike.Book


def setUpModule():
    spike.setUpModule()


def tearDownModule():
    spike.tearDownModule()


class RelationshipTests(unittest.TestCase):
    def setUp(self):
        self.resource = spike._resource()
        spike._delete_tables(self.resource)
        spike._create_tables(self.resource)
        self.ada = Author.objects.create(name="Ada Lovelace")
        self.alan = Author.objects.create(name="Alan Turing")
        Book.objects.create(title="Notes", pages=120, author=self.ada)
        Book.objects.create(title="Sketch", pages=200, author=self.ada)
        Book.objects.create(title="Machinery", pages=80, author=self.alan)

    def tearDown(self):
        spike._delete_tables(self.resource)

    def test_reverse_relation_uses_gsi(self):
        titles = sorted(b.title for b in self.ada.book_set.all())
        self.assertEqual(titles, ["Notes", "Sketch"])
        self.assertEqual(connection.last_query_plan["path"], "gsi_query")

    def test_prefetch_related_uses_gsi_not_scan(self):
        authors = list(Author.objects.prefetch_related("book_set"))
        counts = {a.name: len(a.book_set.all()) for a in authors}
        self.assertEqual(counts, {"Ada Lovelace": 2, "Alan Turing": 1})
        self.assertEqual(connection.last_query_plan["path"], "gsi_query_in")

    def test_select_related_uses_batch_get(self):
        books = list(Book.objects.select_related("author"))
        self.assertEqual(
            sorted(b.author.name for b in books),
            ["Ada Lovelace", "Ada Lovelace", "Alan Turing"],
        )
        plan = connection.last_query_plan
        self.assertEqual(plan["select_related"], "batch_get_item")
        self.assertEqual(plan["batch_get_keys"], 2)

    def test_fk_traversal_filter(self):
        titles = sorted(
            b.title for b in Book.objects.filter(author__name="Ada Lovelace")
        )
        self.assertEqual(titles, ["Notes", "Sketch"])

    def test_fk_traversal_exclude(self):
        titles = [b.title for b in Book.objects.exclude(
            author__name="Ada Lovelace"
        )]
        self.assertEqual(titles, ["Machinery"])


if __name__ == "__main__":
    unittest.main()
