import unittest

from django.db import IntegrityError, connection, transaction

try:
    import test_compiler_spike as spike
except ImportError:
    from tests import test_compiler_spike as spike

Author = spike.Author
Book = spike.Book
from tests.testapp.models import Member


def setUpModule():
    spike.setUpModule()


def tearDownModule():
    spike.tearDownModule()


class TransactionTests(unittest.TestCase):
    def setUp(self):
        resource = spike._resource()
        spike._delete_tables(resource)
        spike._delete_extra_tables(resource)
        spike._create_tables(resource)
        spike._create_extra_tables(resource)

    def test_rollback_discards_writes_and_shadows(self):
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                Member.objects.create(email="a@example.com", team="t", seat=1)
                raise RuntimeError("boom")
        self.assertEqual(Member.objects.count(), 0)
        # Shadow did not leak: same unique value works now.
        Member.objects.create(email="a@example.com", team="t", seat=1)

    def test_commit_flushes_and_reads_own_writes(self):
        with transaction.atomic():
            author = Author.objects.create(name="Ada")
            self.assertEqual(Author.objects.count(), 1)
            self.assertEqual(Author.objects.get(pk=author.pk).name, "Ada")
        self.assertEqual(Author.objects.count(), 1)

    def test_savepoint_rollback(self):
        with transaction.atomic():
            Author.objects.create(name="Ada")
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    Author.objects.create(name="Grace")
                    raise RuntimeError("inner")
            self.assertEqual(Author.objects.count(), 1)
        self.assertEqual(Author.objects.count(), 1)

    def test_on_commit_runs_after_flush(self):
        seen = []
        with transaction.atomic():
            Author.objects.create(name="Ada")
            transaction.on_commit(
                lambda: seen.append(Author.objects.count())
            )
            self.assertEqual(seen, [])
        self.assertEqual(seen, [1])

    def test_fk_to_missing_target_raises(self):
        with self.assertRaises(IntegrityError):
            Book.objects.create(title="Orphan", pages=1, author_id=9999)

    def test_item_limit_is_explicit(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                for index in range(60):
                    Member.objects.create(
                        email=f"m{index}@example.com", team="t",
                        seat=index + 1,
                    )


if __name__ == "__main__":
    unittest.main()


class LockingTests(unittest.TestCase):
    def setUp(self):
        resource = spike._resource()
        spike._delete_tables(resource)
        spike._delete_extra_tables(resource)
        spike._create_tables(resource)
        spike._create_extra_tables(resource)

    def test_select_for_update_variants_refuse(self):
        from django.db import NotSupportedError

        for kwargs in ({}, {"nowait": True}, {"skip_locked": True}):
            with self.assertRaises(NotSupportedError):
                list(Book.objects.select_for_update(**kwargs))

    def test_optimistic_locking_pattern(self):
        author = Author.objects.create(name="Ada")
        book = Book.objects.create(title="Notes", pages=1, author=author)
        # pages plays the version role from docs/locking.md.
        updated = Book.objects.filter(pk=book.pk, pages=1).update(pages=2)
        self.assertEqual(updated, 1)
        stale = Book.objects.filter(pk=book.pk, pages=1).update(pages=3)
        self.assertEqual(stale, 0)
