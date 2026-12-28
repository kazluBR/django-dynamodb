"""Compiler spike tests (Task 0.2).

Proves the ORM operations listed in the plan against a DynamoDB API
endpoint, with no SQL generated or parsed:

    create, get by PK, filter by indexed and non-indexed fields,
    filter traversing a foreign key, order_by, slice, count,
    select_related via BatchGetItem, reverse relation via GSI.

Run from the repository root with Django and boto3 installed. Without
DYNAMODB_ENDPOINT_URL set, the tests run against moto in-process. With
it set (for example http://localhost:8000 for DynamoDB Local) and fake
AWS credentials in the environment, they run against that endpoint:

    python -m unittest discover -s tests -v
"""

import os
import sys
import uuid
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sample"))

os.environ.setdefault("AWS_ACCESS_KEY_ID", "fake")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "fake")
os.environ.setdefault("AWS_REGION", "us-east-1")

import django
from django.conf import settings

ENDPOINT_URL = os.environ.get("DYNAMODB_ENDPOINT_URL")

if not settings.configured:
    settings.configure(
        DEBUG=True,
        DATABASES={
            "default": {
                "ENGINE": "django_dynamodb",
                "PREFIX_NAME": "spike",
                "REGION": "us-east-1",
                "ENDPOINT_URL": ENDPOINT_URL,
            },
            "sqlite": {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": ":memory:",
            },
        },
        INSTALLED_APPS=["django.contrib.contenttypes", "tests.testapp"],
    )
    django.setup()

import boto3
from django.db import IntegrityError, NotSupportedError, connection, models
from django.db.models import Count, Q


from tests.testapp.models import Author, Book, Country, Tag


_mock = None


def setUpModule():
    global _mock
    if not ENDPOINT_URL:
        from moto import mock_aws

        _mock = mock_aws()
        _mock.start()


def tearDownModule():
    if _mock is not None:
        _mock.stop()


def _resource():
    kwargs = {"region_name": "us-east-1"}
    if ENDPOINT_URL:
        kwargs["endpoint_url"] = ENDPOINT_URL
    return boto3.resource("dynamodb", **kwargs)


def _create_tables(resource):
    resource.create_table(
        TableName="spike_author",
        KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "N"}],
        BillingMode="PAY_PER_REQUEST",
    )
    resource.create_table(
        TableName="spike_book",
        KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
        AttributeDefinitions=[
            {"AttributeName": "id", "AttributeType": "N"},
            {"AttributeName": "author_id", "AttributeType": "N"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "author_id-index",
                "KeySchema": [{"AttributeName": "author_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    resource.create_table(
        TableName="spike_counters",
        KeySchema=[{"AttributeName": "name", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "name", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    resource.create_table(
        TableName="spike_tag",
        KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    resource.create_table(
        TableName="spike_country",
        KeySchema=[{"AttributeName": "code", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "code", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    for name in ("spike_author", "spike_book", "spike_counters",
                 "spike_tag", "spike_country"):
        resource.Table(name).wait_until_exists()


def _delete_tables(resource):
    for name in ("spike_author", "spike_book", "spike_counters",
                 "spike_tag", "spike_country"):
        try:
            resource.Table(name).delete()
            resource.Table(name).wait_until_not_exists()
        except resource.meta.client.exceptions.ResourceNotFoundException:
            pass


def _create_extra_tables(resource):
    resource.create_table(
        TableName="spike_publisher",
        KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "N"}],
        BillingMode="PAY_PER_REQUEST",
    )
    resource.create_table(
        TableName="spike_edition",
        KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
        AttributeDefinitions=[
            {"AttributeName": "id", "AttributeType": "N"},
            {"AttributeName": "publisher_id", "AttributeType": "N"},
            {"AttributeName": "editor_id", "AttributeType": "N"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "publisher_id-index",
                "KeySchema": [{"AttributeName": "publisher_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": "editor_id-index",
                "KeySchema": [{"AttributeName": "editor_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            },
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    resource.create_table(
        TableName="spike_edition_tags",
        KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
        AttributeDefinitions=[
            {"AttributeName": "id", "AttributeType": "N"},
            {"AttributeName": "edition_id", "AttributeType": "N"},
            {"AttributeName": "tag_id", "AttributeType": "S"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "edition_id-index",
                "KeySchema": [{"AttributeName": "edition_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": "tag_id-index",
                "KeySchema": [{"AttributeName": "tag_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            },
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    for name, key_type in (("spike_member", "N"), ("spike_unique", "S")):
        resource.create_table(
            TableName=name,
            KeySchema=[{"AttributeName": "id" if key_type == "N" else "key",
                        "KeyType": "HASH"}],
            AttributeDefinitions=[
                {"AttributeName": "id" if key_type == "N" else "key",
                 "AttributeType": key_type}
            ],
            BillingMode="PAY_PER_REQUEST",
        )
    for name in ("spike_publisher", "spike_edition", "spike_edition_tags",
                 "spike_member", "spike_unique"):
        resource.Table(name).wait_until_exists()


def _delete_extra_tables(resource):
    for name in ("spike_publisher", "spike_edition", "spike_edition_tags",
                 "spike_member", "spike_unique"):
        try:
            resource.Table(name).delete()
            resource.Table(name).wait_until_not_exists()
        except resource.meta.client.exceptions.ResourceNotFoundException:
            pass


class CompilerSpikeTests(unittest.TestCase):
    def setUp(self):
        self.resource = _resource()
        _delete_tables(self.resource)
        _delete_extra_tables(self.resource)
        _create_tables(self.resource)
        _create_extra_tables(self.resource)
        self.ada = Author.objects.create(name="Ada Lovelace")
        self.alan = Author.objects.create(name="Alan Turing")
        self.book_a = Book.objects.create(
            title="Notes on the Analytical Engine", pages=120, author=self.ada
        )
        self.book_b = Book.objects.create(
            title="Computing Machinery", pages=80, author=self.alan
        )
        self.book_c = Book.objects.create(
            title="Sketch of the Analytical Engine", pages=200, author=self.ada
        )

    def tearDown(self):
        _delete_extra_tables(self.resource)
        _delete_tables(self.resource)

    def test_create_assigns_primary_key(self):
        self.assertIsNotNone(self.ada.pk)
        self.assertEqual(connection.last_query_plan["path"], "put_item")
        self.assertNotEqual(self.book_a.pk, self.book_b.pk)

    def test_get_by_primary_key_uses_get_item(self):
        book = Book.objects.get(pk=self.book_b.pk)
        self.assertEqual(book.title, "Computing Machinery")
        self.assertEqual(book.pages, 80)
        self.assertEqual(book.author_id, self.alan.pk)
        self.assertEqual(connection.last_query_plan["path"], "get_item")

    def test_filter_by_indexed_foreign_key_uses_gsi(self):
        books = list(Book.objects.filter(author=self.ada))
        self.assertEqual({b.pk for b in books}, {self.book_a.pk, self.book_c.pk})
        self.assertEqual(connection.last_query_plan["path"], "gsi_query")
        self.assertEqual(connection.last_query_plan["index"], "author_id-index")

    def test_reverse_relation_uses_gsi(self):
        books = list(self.ada.book_set.all())
        self.assertEqual({b.pk for b in books}, {self.book_a.pk, self.book_c.pk})
        self.assertEqual(connection.last_query_plan["path"], "gsi_query")

    def test_filter_by_non_indexed_field_uses_scan(self):
        books = list(Book.objects.filter(pages__gt=100))
        self.assertEqual({b.pk for b in books}, {self.book_a.pk, self.book_c.pk})
        self.assertEqual(connection.last_query_plan["path"], "scan")

        books = list(Book.objects.filter(title__contains="Analytical"))
        self.assertEqual({b.pk for b in books}, {self.book_a.pk, self.book_c.pk})
        self.assertEqual(connection.last_query_plan["path"], "scan")

    def test_filter_traversing_foreign_key(self):
        books = list(Book.objects.filter(author__name="Alan Turing"))
        self.assertEqual([b.pk for b in books], [self.book_b.pk])

    def test_order_by_and_slice(self):
        books = list(Book.objects.order_by("-pages"))
        self.assertEqual(
            [b.pages for b in books], [200, 120, 80]
        )
        page = list(Book.objects.order_by("pages")[1:3])
        self.assertEqual([b.pages for b in page], [120, 200])

    def test_count(self):
        self.assertEqual(Book.objects.count(), 3)
        self.assertEqual(Book.objects.filter(author=self.ada).count(), 2)
        self.assertEqual(Book.objects.order_by("pages")[:2].count(), 2)

    def test_select_related_uses_batch_get_item(self):
        books = list(Book.objects.select_related("author").order_by("pages"))
        self.assertEqual(
            [b.author.name for b in books],
            ["Alan Turing", "Ada Lovelace", "Ada Lovelace"],
        )
        for book in books:
            self.assertIn("author", book._state.fields_cache)
        self.assertEqual(
            connection.last_query_plan["select_related"], "batch_get_item"
        )
        self.assertEqual(connection.last_query_plan["batch_get_keys"], 2)

    def test_count_variations_refuse_explicitly(self):
        # Count('*') and Count(pk) are honest row counts in the spike.
        self.assertEqual(
            Book.objects.aggregate(c=Count("*"))["c"], 3
        )
        self.assertEqual(
            Book.objects.aggregate(c=Count("id"))["c"], 3
        )
        # Distinct and filtered counts are supported since
        # Task 4.1 and must not miscount.
        self.assertEqual(
            Book.objects.aggregate(c=Count("author", distinct=True))["c"],
            2,
        )
        self.assertEqual(
            Book.objects.aggregate(
                c=Count("id", filter=Q(pages__gt=100))
            )["c"],
            2,
        )
        self.assertEqual(
            Book.objects.aggregate(c=Count("author"))["c"], 3
        )

    def test_select_for_update_refuses_explicitly(self):
        # Plain form is a documented no-op since the 5.3
        # review; variants still refuse.
        self.assertTrue(list(Book.objects.select_for_update()))
        with self.assertRaises(NotSupportedError):
            list(Book.objects.select_for_update(nowait=True))

    def test_insert_does_not_overwrite_existing_pk(self):
        with self.assertRaises(IntegrityError):
            Book.objects.create(
                id=self.book_a.pk, title="Overwrite", pages=1, author=self.ada
            )
        book = Book.objects.get(pk=self.book_a.pk)
        self.assertEqual(book.title, "Notes on the Analytical Engine")

    def test_explicit_pk_advances_auto_counter(self):
        explicit = Book.objects.create(
            id=1000, title="Explicit", pages=10, author=self.ada
        )
        auto = Book.objects.create(title="Auto", pages=10, author=self.ada)
        self.assertGreater(auto.pk, explicit.pk)

    def test_on_conflict_options_refuse_explicitly(self):
        with self.assertRaises(NotSupportedError):
            Book.objects.bulk_create(
                [Book(title="Bulk", pages=1, author=self.ada)],
                ignore_conflicts=True,
            )

    def test_update_by_pk_and_filter(self):
        changed = Book.objects.filter(pk=self.book_a.pk).update(pages=121)
        self.assertEqual(changed, 1)
        self.book_a.refresh_from_db()
        self.assertEqual(self.book_a.pages, 121)
        changed = Book.objects.filter(author=self.ada).update(pages=999)
        self.assertEqual(changed, 2)

    def test_save_existing_object_updates(self):
        self.book_b.pages = 81
        self.book_b.save()
        self.book_b.refresh_from_db()
        self.assertEqual(self.book_b.pages, 81)

    def test_delete_by_pk_and_filter(self):
        deleted, _ = Book.objects.filter(pk=self.book_b.pk).delete()
        self.assertEqual(deleted, 1)
        self.assertEqual(Book.objects.count(), 2)
        self.book_a.delete()
        self.assertEqual(Book.objects.count(), 1)

    def test_update_expression_refuses_explicitly(self):
        # F() in update is supported since Task 4.2.
        before = Book.objects.get(pk=self.book_a.pk).pages
        Book.objects.filter(pk=self.book_a.pk).update(
            pages=models.F("pages") + 1
        )
        self.assertEqual(
            Book.objects.get(pk=self.book_a.pk).pages, before + 1
        )

    def test_uuid_primary_key_round_trip(self):
        tag = Tag.objects.create(label="python")
        self.assertIsInstance(tag.pk, uuid.UUID)
        fetched = Tag.objects.get(pk=tag.pk)
        self.assertEqual(fetched.label, "python")
        tag.label = "django"
        tag.save()
        self.assertEqual(Tag.objects.get(pk=tag.pk).label, "django")
        tag.delete()
        self.assertEqual(Tag.objects.count(), 0)

    def test_natural_primary_key_round_trip(self):
        Country.objects.create(code="BR", name="Brasil")
        self.assertEqual(Country.objects.get(pk="BR").name, "Brasil")
        with self.assertRaises(IntegrityError):
            Country.objects.create(code="BR", name="Duplicate")

    def test_unsupported_operations_refuse_explicitly(self):
        # distinct() is supported since Task 5.6.
        self.assertTrue(list(Book.objects.distinct()))
        # Avg is supported since Task 4.1.
        self.assertIsNotNone(
            Book.objects.aggregate(avg=models.Avg("pages"))["avg"]
        )


if __name__ == "__main__":
    unittest.main()
