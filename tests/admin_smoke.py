"""Task 2.5: Admin smoke test on DynamoDB, standalone process.

Provisions contrib tables by hand following backend conventions
(one prefixed table per model, GSI per FK, unique shadow table,
counter table), then drives the real Admin with the test client:
login/logout, changelist with search/filter, add, edit, delete.
No ModelAdmin, auth, sessions or contenttypes changes.
"""

import os
import secrets
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

os.environ.setdefault("AWS_ACCESS_KEY_ID", "fake")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "fake")
os.environ.setdefault("AWS_REGION", "us-east-1")

import django
from django.conf import settings

ENDPOINT_URL = os.environ.get("DYNAMODB_ENDPOINT_URL")

if not settings.configured:
    SMOKE_PASSWORD = secrets.token_urlsafe(24)
settings.configure(
        DEBUG=True,
        SECRET_KEY="smoke-test-only",
        ALLOWED_HOSTS=["testserver"],
        DATABASES={
            "default": {
                "ENGINE": "django_dynamodb",
                "PREFIX_NAME": "smoke",
                "REGION": "us-east-1",
                "ENDPOINT_URL": ENDPOINT_URL,
            }
        },
        INSTALLED_APPS=[
            "django.contrib.admin",
            "django.contrib.auth",
            "django.contrib.contenttypes",
            "django.contrib.sessions",
            "django.contrib.messages",
            "django.contrib.staticfiles",
            "tests.testapp",
        ],
        MIDDLEWARE=[
            "django.contrib.sessions.middleware.SessionMiddleware",
            "django.middleware.common.CommonMiddleware",
            "django.middleware.csrf.CsrfViewMiddleware",
            "django.contrib.auth.middleware.AuthenticationMiddleware",
            "django.contrib.messages.middleware.MessageMiddleware",
        ],
        ROOT_URLCONF="tests.admin_smoke_urls",
        TEMPLATES=[{
            "BACKEND": "django.template.backends.django.DjangoTemplates",
            "DIRS": [],
            "APP_DIRS": True,
            "OPTIONS": {"context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]},
        }],
        STATIC_URL="static/",
        USE_TZ=True,
    )
    django.setup()

import boto3
from django.apps import apps
from django.contrib import admin
from django.test import Client

from tests.testapp.models import Author, Book

admin.site.register(Author)
admin.site.register(Book, list_display=["title", "pages", "author"],
                    search_fields=["title"], list_filter=["author"])


def resource():
    kwargs = {"region_name": "us-east-1"}
    if ENDPOINT_URL:
        kwargs["endpoint_url"] = ENDPOINT_URL
    return boto3.resource("dynamodb", **kwargs)


def all_models():
    models = []
    for app_config in apps.get_app_configs():
        models.extend(app_config.get_models())
    # M2M through models
    seen = {m._meta.db_table for m in models}
    for model in list(models):
        for field in model._meta.many_to_many:
            through = field.remote_field.through
            if through._meta.db_table not in seen:
                models.append(through)
                seen.add(through._meta.db_table)
    return models


def attr_type(field):
    target = getattr(field, "target_field", field)
    internal = target.get_internal_type()
    if internal in ("AutoField", "BigAutoField", "SmallAutoField",
                    "IntegerField", "BigIntegerField", "SmallIntegerField"):
        return "N"
    return "S"


def provision(res):
    for model in all_models():
        table_name = f"smoke_{model._meta.db_table}"
        try:
            res.Table(table_name).delete()
            res.Table(table_name).wait_until_not_exists()
        except res.meta.client.exceptions.ResourceNotFoundException:
            pass
    for extra in ("smoke_counters", "smoke_unique"):
        try:
            res.Table(extra).delete()
            res.Table(extra).wait_until_not_exists()
        except res.meta.client.exceptions.ResourceNotFoundException:
            pass
    for model in all_models():
        pk = model._meta.pk
        definitions = [{"AttributeName": pk.column,
                        "AttributeType": attr_type(pk)}]
        gsis = []
        for field in model._meta.fields:
            if getattr(field, "many_to_one", False):
                definitions.append({"AttributeName": field.column,
                                    "AttributeType": attr_type(field)})
                gsis.append({
                    "IndexName": f"{field.column}-index",
                    "KeySchema": [{"AttributeName": field.column,
                                   "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"},
                })
        kwargs = {
            "TableName": f"smoke_{model._meta.db_table}",
            "KeySchema": [{"AttributeName": pk.column, "KeyType": "HASH"}],
            "AttributeDefinitions": definitions,
            "BillingMode": "PAY_PER_REQUEST",
        }
        if gsis:
            kwargs["GlobalSecondaryIndexes"] = gsis
        res.create_table(**kwargs)
    res.create_table(
        TableName="smoke_counters",
        KeySchema=[{"AttributeName": "name", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "name", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    res.create_table(
        TableName="smoke_unique",
        KeySchema=[{"AttributeName": "key", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "key", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    for model in all_models():
        res.Table(f"smoke_{model._meta.db_table}").wait_until_exists()


def main():
    mock = None
    if not ENDPOINT_URL:
        from moto import mock_aws
        mock = mock_aws()
        mock.start()
    try:
        provision(resource())
        from django.contrib.auth.models import User
        from django.contrib.contenttypes.models import ContentType

        # Content types are normally created by post_migrate.
        for model in all_models():
            ContentType.objects.get_or_create(
                app_label=model._meta.app_label, model=model._meta.model_name
            )
        user = User.objects.create_superuser(
            username="lucas", email="lucas@example.com", password=SMOKE_PASSWORD
        )
        ada = Author.objects.create(name="Ada Lovelace")
        Book.objects.create(title="Notes on the Analytical Engine",
                            pages=120, author=ada)
        client = Client()
        checks = []

        response = client.post("/admin/login/", {
            "username": "lucas", "password": SMOKE_PASSWORD, "next": "/admin/",
        })
        checks.append(("login", response.status_code == 302))

        response = client.get("/admin/")
        checks.append(("admin index", response.status_code == 200))

        response = client.get("/admin/testapp/book/")
        checks.append(("changelist", response.status_code == 200
                       and b"Notes on the Analytical Engine" in response.content))

        response = client.get("/admin/testapp/book/?q=Analytical")
        checks.append(("changelist search", response.status_code == 200
                       and b"Notes" in response.content))

        response = client.post("/admin/testapp/book/add/", {
            "title": "Sketch of the Analytical Engine",
            "pages": "200", "author": str(ada.pk), "_save": "Save",
        })
        checks.append(("add object", response.status_code == 302
                       and Book.objects.count() == 2))

        book = Book.objects.get(title="Sketch of the Analytical Engine")
        response = client.post(f"/admin/testapp/book/{book.pk}/change/", {
            "title": "Sketch, revised", "pages": "201",
            "author": str(ada.pk), "_save": "Save",
        })
        checks.append(("edit object", response.status_code == 302
                       and Book.objects.get(pk=book.pk).pages == 201))

        response = client.post(f"/admin/testapp/book/{book.pk}/delete/",
                               {"post": "yes"})
        checks.append(("delete object", response.status_code == 302
                       and Book.objects.count() == 1))

        from django.contrib.admin.models import LogEntry
        checks.append(("log entries", LogEntry.objects.count() >= 3))

        response = client.post("/admin/logout/")
        checks.append(("logout", response.status_code == 200))

        failed = [name for name, ok in checks if not ok]
        for name, ok in checks:
            print(f"{'PASS' if ok else 'FAIL'} {name}")
        if failed:
            raise SystemExit(f"admin smoke failed: {failed}")
        print("ADMIN SMOKE OK")
    finally:
        if mock is not None:
            mock.stop()


if __name__ == "__main__":
    main()
