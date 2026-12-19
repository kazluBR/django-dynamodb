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
            }
        },
        INSTALLED_APPS=["django.contrib.contenttypes"],
    )
    django.setup()

import boto3
from django.db import NotSupportedError, connection, models


class Author(models.Model):
    name = models.CharField(max_length=100)

    class Meta:
        app_label = "spike"
        db_table = "author"


class Book(models.Model):
    title = models.CharField(max_length=200)
    pages = models.IntegerField()
    author = models.ForeignKey(Author, on_delete=models.CASCADE)

    class Meta:
        app_label = "spike"
        db_table = "book"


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
    for name in ("spike_author", "spike_book", "spike_counters"):
        resource.Table(name).wait_until_exists()


def _delete_tables(resource):
    for name in ("spike_author", "spike_book", "spike_counters"):
        try:
            resource.Table(name).delete()
            resource.Table(name).wait_until_not_exists()
        except resource.meta.client.exceptions.ResourceNotFoundException:
            pass


class CompilerSpikeTests(unittest.TestCase):
    def setUp(self):
        self.resource = _resource()
        _delete_tables(self.resource)
        _create_tables(self.resource)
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

    def test_unsupported_operations_refuse_explicitly(self):
        with self.assertRaises(NotSupportedError):
            Book.objects.filter(pk=self.book_a.pk).update(pages=1)
        with self.assertRaises(NotSupportedError):
            list(Book.objects.distinct())
        with self.assertRaises(NotSupportedError):
            Book.objects.aggregate(avg=models.Avg("pages"))


if __name__ == "__main__":
    unittest.main()
