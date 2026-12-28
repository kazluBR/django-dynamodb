"""Task 5.1: full contrib auth flow on DynamoDB.

Migrate from zero, createsuperuser, groups and permissions
through M2M, sessions as a model, login and permission
checks, all without swapping any contrib app.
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
    SECRET_KEY="smoke",
    DATABASES={"default": {
        "ENGINE": "django_dynamodb",
        "PREFIX_NAME": "contrib",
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
        from django.core.management import call_command
        call_command("migrate", run_syncdb=True, verbosity=0)

        os.environ["DJANGO_SUPERUSER_PASSWORD"] = SMOKE_PASSWORD
        call_command(
            "createsuperuser", username="root",
            email="root@example.com", interactive=False, verbosity=0,
        )

        from django.contrib.auth.models import Group, Permission, User
        from django.contrib.contenttypes.models import ContentType
        from django.contrib.sessions.models import Session

        # Content types and permissions created by post_migrate.
        assert ContentType.objects.filter(app_label="auth").exists()
        assert Permission.objects.count() > 0

        editors = Group.objects.create(name="editors")
        add_book = Permission.objects.get(codename="add_book")
        editors.permissions.add(add_book)

        ana = User.objects.create_user(
            username="ana", password=SMOKE_PASSWORD
        )
        ana.groups.add(editors)
        ana = User.objects.get(username="ana")
        assert ana.has_perm("testapp.add_book")
        assert not ana.has_perm("testapp.delete_book")
        assert list(ana.groups.values_list("name", flat=True)) == ["editors"]

        # Login through the test client writes a session row.
        from django.test import Client
        client = Client()
        assert client.login(username="ana", password=SMOKE_PASSWORD)
        assert Session.objects.count() >= 1
        response = client.get("/admin/")
        assert response.status_code in (200, 302)
        client.logout()

        root = User.objects.get(username="root")
        assert root.is_superuser and root.has_perm("testapp.delete_book")
        print("CONTRIB SMOKE OK")
    finally:
        if mock is not None:
            mock.stop()


if __name__ == "__main__":
    main()
