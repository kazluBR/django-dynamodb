"""Task 3.3: migrate from zero, contrib included, idempotent."""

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
        "PREFIX_NAME": "mig",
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
        call_command("migrate", run_syncdb=True, verbosity=0)
        from django.contrib.auth.models import User
        User.objects.create_superuser(
            username="lucas", email="l@example.com", password=SMOKE_PASSWORD
        )
        assert User.objects.filter(username="lucas").exists()
        print("MIGRATE SMOKE OK")
    finally:
        if mock is not None:
            mock.stop()


if __name__ == "__main__":
    main()
