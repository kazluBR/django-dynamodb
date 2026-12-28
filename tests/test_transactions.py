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

    def test_select_for_update_plain_is_noop_variants_refuse(self):
        from django.db import NotSupportedError

        author = Author.objects.create(name="Ada")
        Book.objects.create(title="Notes", pages=1, author=author)
        # Plain form: documented no-op read.
        self.assertEqual(
            len(list(Book.objects.select_for_update())), 1
        )
        for kwargs in (
            {"nowait": True},
            {"skip_locked": True},
            {"of": ("self",)},
        ):
            with self.assertRaises(NotSupportedError):
                list(Book.objects.select_for_update(**kwargs))

    def test_update_or_create_works(self):
        author = Author.objects.create(name="Ada")
        book, created = Book.objects.update_or_create(
            title="Notes", defaults={"pages": 1, "author": author}
        )
        self.assertTrue(created)
        book, created = Book.objects.update_or_create(
            title="Notes", defaults={"pages": 2, "author": author}
        )
        self.assertFalse(created)
        self.assertEqual(book.pages, 2)

    def test_optimistic_locking_pattern(self):
        author = Author.objects.create(name="Ada")
        book = Book.objects.create(title="Notes", pages=1, author=author)
        # pages plays the version role from docs/locking.md.
        updated = Book.objects.filter(pk=book.pk, pages=1).update(pages=2)
        self.assertEqual(updated, 1)
        stale = Book.objects.filter(pk=book.pk, pages=1).update(pages=3)
        self.assertEqual(stale, 0)



class MergeWritesTests(unittest.TestCase):
    """Sequential writes to one item in one transaction."""

    def setUp(self):
        resource = spike._resource()
        spike._delete_tables(resource)
        spike._delete_extra_tables(resource)
        spike._create_tables(resource)
        spike._create_extra_tables(resource)
        self.author = Author.objects.create(name="Ada")
        self.book = Book.objects.create(
            title="Alpha", pages=100, author=self.author
        )

    def test_two_updates_distinct_fields_both_apply(self):
        with transaction.atomic():
            Book.objects.filter(pk=self.book.pk).update(title="Beta")
            Book.objects.filter(pk=self.book.pk).update(pages=200)
        book = Book.objects.get(pk=self.book.pk)
        self.assertEqual((book.title, book.pages), ("Beta", 200))

    def test_put_then_update_merges(self):
        with transaction.atomic():
            book = Book.objects.create(
                title="Gamma", pages=10, author=self.author
            )
            Book.objects.filter(pk=book.pk).update(pages=20)
        book.refresh_from_db()
        self.assertEqual((book.title, book.pages), ("Gamma", 20))

    def test_delete_target_with_fk_in_same_transaction_refuses(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Author.objects.filter(pk=self.author.pk).delete()
                Book.objects.create(
                    title="Delta", pages=1, author_id=self.author.pk
                )

    def test_custom_pk_name_identity(self):
        from tests.testapp.models import Country
        resource = spike._resource()
        client = resource.meta.client
        try:
            client.delete_table(TableName="spike_country")
            resource.Table("spike_country").wait_until_not_exists()
        except client.exceptions.ResourceNotFoundException:
            pass
        with connection.schema_editor() as editor:
            editor.create_model(Country)
        with transaction.atomic():
            Country.objects.create(code="BR", name="Brasil")
            Country.objects.filter(pk="BR").update(name="Brazil")
        self.assertEqual(Country.objects.get(pk="BR").name, "Brazil")


class NothingNodeTests(unittest.TestCase):
    """Impossible conditions, e.g. pk__in=[] (found 2026-12-28)."""

    def setUp(self):
        resource = spike._resource()
        spike._delete_tables(resource)
        spike._delete_extra_tables(resource)
        spike._create_tables(resource)
        spike._create_extra_tables(resource)
        self.author = Author.objects.create(name="Ada")
        Book.objects.create(title="Alpha", pages=100, author=self.author)
        Book.objects.create(title="Beta", pages=200, author=self.author)

    def test_empty_in_returns_nothing_without_scan(self):
        self.assertEqual(list(Book.objects.filter(pk__in=[])), [])
        self.assertEqual(connection.last_query_plan["path"], "empty")

    def test_exclude_empty_in_returns_all(self):
        self.assertEqual(Book.objects.exclude(pk__in=[]).count(), 2)

    def test_or_with_real_condition(self):
        from django.db.models import Q
        rows = Book.objects.filter(Q(pk__in=[]) | Q(title="Alpha"))
        self.assertEqual([b.title for b in rows], ["Alpha"])
