import unittest

from django.db.models import F, OuterRef, Subquery
from django.db.models.functions import Length, Now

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


class SuiteGainTests(unittest.TestCase):
    def setUp(self):
        resource = spike._resource()
        spike._delete_tables(resource)
        spike._delete_extra_tables(resource)
        spike._create_tables(resource)
        spike._create_extra_tables(resource)
        self.ada = Author.objects.create(name="Ada")
        self.bob = Author.objects.create(name="Bob")
        Book.objects.create(title="Notes", pages=10, author=self.ada)
        Book.objects.create(title="Longer title", pages=20, author=self.ada)
        Book.objects.create(title="Notes", pages=30, author=self.bob)

    def test_distinct(self):
        titles = list(
            Book.objects.values_list("title", flat=True).distinct()
        )
        self.assertEqual(sorted(set(titles)), ["Longer title", "Notes"])
        self.assertEqual(len(titles), len(set(titles)))

    def test_ordering_by_expression(self):
        books = list(Book.objects.order_by(Length("title")))
        self.assertEqual(books[0].title, "Notes")
        books = list(Book.objects.order_by(F("pages").desc()))
        self.assertEqual(books[0].pages, 30)

    def test_instance_where_pk_expected(self):
        books = list(Book.objects.filter(author__in=[self.ada, self.bob]))
        self.assertEqual(len(books), 3)
        books = list(Book.objects.filter(author=self.ada))
        self.assertEqual(len(books), 2)

    def test_subquery_in(self):
        authors = Author.objects.filter(name="Ada")
        books = list(Book.objects.filter(author__in=authors))
        self.assertEqual(len(books), 2)



class PublicPathTests(unittest.TestCase):
    def setUp(self):
        resource = spike._resource()
        spike._delete_tables(resource)
        spike._delete_extra_tables(resource)
        spike._create_tables(resource)
        spike._create_extra_tables(resource)

    def test_now_via_insert(self):
        # Insert path resolves Now() instead of storing the
        # expression object; name receives its ISO text form
        # through field preparation.
        author = Author(name=Now())
        author.save()
        stored = Author.objects.get(pk=author.pk)
        self.assertTrue(stored.name)
        self.assertNotIn("Now", stored.name)

    def test_database_default_via_insert(self):
        # Member seat has no db_default; use update with
        # DatabaseDefault wrapping a Value through public ORM.
        from django.db.models import Value
        from django.db.models.expressions import DatabaseDefault
        from tests.testapp.models import Member

        member = Member.objects.create(
            email="a@example.com", team="t", seat=1
        )
        Member.objects.filter(pk=member.pk).update(
            seat=DatabaseDefault(Value(7))
        )
        self.assertEqual(Member.objects.get(pk=member.pk).seat, 7)

    def test_colpairs_via_count_distinct_fields(self):
        from django.db.models import Count
        from tests.testapp.models import Member

        Member.objects.create(email="a@example.com", team="t", seat=1)
        Member.objects.create(email="b@example.com", team="t", seat=2)
        result = Member.objects.aggregate(
            pairs=Count("team", distinct=True)
        )
        self.assertEqual(result["pairs"], 1)
