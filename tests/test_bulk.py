"""Task 2.4: bulk_create/bulk_update above DynamoDB batch limits."""

import unittest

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


def _bulk_create_books(author, count=120):
    # Task 3.1: buffered transactions cap at 100 items and
    # bulk_create wraps everything in one atomic on Django
    # 5.2, so large bulk work slices by hand.
    books = []
    for start in range(0, count, 40):
        books.extend(Book.objects.bulk_create(
            [Book(title=f"B{i}", pages=i, author=author)
             for i in range(start, min(start + 40, count))]
        ))
    return books


class BulkTests(unittest.TestCase):
    def setUp(self):
        self.resource = spike._resource()
        spike._delete_tables(self.resource)
        spike._delete_extra_tables(self.resource)
        spike._create_tables(self.resource)
        spike._create_extra_tables(self.resource)
        self.ada = Author.objects.create(name="Ada Lovelace")

    def tearDown(self):
        spike._delete_extra_tables(self.resource)
        spike._delete_tables(self.resource)

    def test_bulk_create_above_batch_limits_returns_pks(self):
        books = _bulk_create_books(self.ada)
        self.assertEqual(len(books), 120)
        self.assertTrue(all(book.pk is not None for book in books))
        self.assertEqual(len({book.pk for book in books}), 120)
        self.assertEqual(Book.objects.count(), 120)

    def test_bulk_update_above_batch_limits(self):
        books = _bulk_create_books(self.ada)
        for book in books:
            book.pages += 1000
        # Task 3.1: buffered transactions cap at 100 items and
        # bulk_update wraps everything in one atomic, so large
        # bulk work slices by hand.
        updated = 0
        for start in range(0, len(books), 40):
            updated += Book.objects.bulk_update(
                books[start:start + 40], ["pages"]
            )
        self.assertEqual(updated, 120)
        self.assertEqual(Book.objects.filter(pages__gte=1000).count(), 120)

    def test_queryset_update_and_delete_in_bulk(self):
        Book.objects.bulk_create(
            [Book(title=f"B{i}", pages=i, author=self.ada)
             for i in range(30)]
        )
        changed = Book.objects.filter(pages__lt=10).update(pages=999)
        self.assertEqual(changed, 10)
        deleted, _ = Book.objects.filter(pages=999).delete()
        self.assertEqual(deleted, 10)
        self.assertEqual(Book.objects.count(), 20)


if __name__ == "__main__":
    unittest.main()
