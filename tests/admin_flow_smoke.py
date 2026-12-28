"""Task 5.2: Admin critical path, schema from migrations.

List, search, filters, ordering, pagination, add, edit and
delete through the real Admin, without swapping ModelAdmin
and without the manual provisioning of Task 2.5.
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
SMOKE_PASSWORD = secrets.token_urlsafe(24)
settings.configure(
    DEBUG=True,
    ALLOWED_HOSTS=["testserver"],
    SECRET_KEY="smoke",
    DATABASES={"default": {
        "ENGINE": "django_dynamodb",
        "PREFIX_NAME": "adminflow",
        "REGION": "us-east-1",
        "ENDPOINT_URL": ENDPOINT_URL,
    }},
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


def main():
    mock = None
    if not ENDPOINT_URL:
        from moto import mock_aws
        mock = mock_aws()
        mock.start()
    try:
        from django.contrib import admin
        from django.contrib.auth.models import User
        from django.core.management import call_command
        from django.test import Client

        from tests.testapp.models import Author, Book

        call_command("migrate", run_syncdb=True, verbosity=0)

        class BookAdmin(admin.ModelAdmin):
            list_display = ("title", "pages", "author")
            search_fields = ("title",)
            list_filter = ("author",)
            ordering = ("title",)
            list_per_page = 10

        if not admin.site.is_registered(Book):
            admin.site.register(Book, BookAdmin)
        if not admin.site.is_registered(Author):
            admin.site.register(Author)

        User.objects.create_superuser(
            username="root", email="r@example.com",
            password=SMOKE_PASSWORD,
        )
        ada = Author.objects.create(name="Ada")
        grace = Author.objects.create(name="Grace")
        for index in range(25):
            Book.objects.create(
                title=f"Book {index:02d}", pages=100 + index,
                author=ada if index % 2 == 0 else grace,
            )

        client = Client()
        assert client.login(username="root", password=SMOKE_PASSWORD)
        base = "/admin/testapp/book/"

        # List + pagination: 25 books, 10 per page.
        response = client.get(base)
        assert response.status_code == 200, response.status_code
        assert b"Book 00" in response.content
        response = client.get(base + "?p=3")
        assert b"Book 24" in response.content

        # Search and FK filter.
        response = client.get(base + "?q=Book+07")
        assert b"Book 07" in response.content
        assert b"Book 08" not in response.content
        response = client.get(base + f"?author__id__exact={ada.pk}")
        assert b"Book 00" in response.content
        assert b"Book 01" not in response.content

        # Ordering by pages descending.
        response = client.get(base + "?o=-2")
        content = response.content
        assert content.index(b"Book 24") < content.index(b"Book 23")

        # Add through the form.
        response = client.post(base + "add/", {
            "title": "Added Book", "pages": 321, "author": str(ada.pk),
            "_save": "Save",
        })
        assert response.status_code == 302, response.status_code
        added = Book.objects.get(title="Added Book")
        assert added.pages == 321

        # Edit through the form.
        response = client.post(f"{base}{added.pk}/change/", {
            "title": "Added Book", "pages": 654, "author": str(grace.pk),
            "_save": "Save",
        })
        assert response.status_code == 302
        added.refresh_from_db()
        assert added.pages == 654 and added.author_id == grace.pk

        # Delete through the confirmation page.
        response = client.post(f"{base}{added.pk}/delete/", {"post": "yes"})
        assert response.status_code == 302
        assert not Book.objects.filter(title="Added Book").exists()
        # Group with every permission through the Admin form:
        # many M2M rows in one atomic block (found 2026-12-28).
        from django.contrib.auth.models import Group, Permission
        permission_ids = list(
            Permission.objects.values_list("pk", flat=True)[:20]
        )
        response = client.post("/admin/auth/group/add/", {
            "name": "admins",
            "permissions": [str(pk) for pk in permission_ids],
            "_save": "Save",
        })
        assert response.status_code == 302, response.status_code
        admins = Group.objects.get(name="admins")
        assert admins.permissions.count() == len(permission_ids)
        # Edit the superuser with an empty M2M side, the
        # NothingNode case found in manual validation.
        root = User.objects.get(username="root")
        response = client.post(f"/admin/auth/user/{root.pk}/change/", {
            "username": "root", "first_name": "Root", "last_name": "",
            "email": "r@example.com", "is_active": "on",
            "is_staff": "on", "is_superuser": "on",
            "groups": [], "user_permissions": [],
            "date_joined_0": "2026-12-28", "date_joined_1": "00:00:00",
            "_save": "Save",
        })
        assert response.status_code == 302, response.status_code
        root.refresh_from_db()
        assert root.first_name == "Root"
        print("ADMIN FLOW SMOKE OK")
    finally:
        if mock is not None:
            mock.stop()


if __name__ == "__main__":
    main()
