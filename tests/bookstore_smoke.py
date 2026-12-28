"""Task 6.1: bookstore sample on DynamoDB.

Migrate from zero, seed, order flow in a transaction,
unique ISBN, M2M categories, Admin changelist.
"""

import os
import secrets
import sys
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sample"))
os.environ.setdefault("AWS_ACCESS_KEY_ID", "fake")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "fake")
os.environ.setdefault("AWS_REGION", "us-east-1")

import django
from django.conf import settings

ENDPOINT_URL = os.environ.get("DYNAMODB_ENDPOINT_URL")
PASSWORD = secrets.token_urlsafe(24)
settings.configure(
    DEBUG=True,
    SECRET_KEY="smoke",
    DATABASES={"default": {
        "ENGINE": "django_dynamodb",
        "PREFIX_NAME": "bookstore",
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
        "bookstore",
    ],
    MIDDLEWARE=[
        "django.contrib.sessions.middleware.SessionMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
        "django.contrib.messages.middleware.MessageMiddleware",
    ],
    ROOT_URLCONF="sample.urls",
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
    USE_TZ=True,
    STATIC_URL="static/",
    ALLOWED_HOSTS=["testserver"],
)
django.setup()


def main():
    mock = None
    if not ENDPOINT_URL:
        from moto import mock_aws
        mock = mock_aws()
        mock.start()
    try:
        from django.contrib.auth.models import User
        from django.core.management import call_command
        from django.db import IntegrityError, transaction
        from django.test import Client

        from bookstore.models import Book, Category, Order, OrderItem

        call_command("migrate", run_syncdb=True, verbosity=0)
        call_command("seed_bookstore", verbosity=0)
        assert Book.objects.count() == 2
        tech = Category.objects.get(slug="technology")
        assert tech.books.count() == 2

        customer = User.objects.create_user(
            username="reader", password=PASSWORD
        )
        book = Book.objects.get(isbn="9780000000001")
        with transaction.atomic():
            order = Order.objects.create(customer=customer)
            OrderItem.objects.create(
                order=order, book=book, quantity=2,
                unit_price=book.price,
            )
        assert order.total == Decimal("99.80"), order.total

        try:
            Book.objects.create(
                title="Duplicate", isbn="9780000000001",
                author=book.author, price=Decimal("1.00"),
            )
            raise AssertionError("duplicate ISBN accepted")
        except IntegrityError:
            pass

        admin = User.objects.create_superuser(
            username="admin", password=PASSWORD
        )
        client = Client()
        assert client.login(username="admin", password=PASSWORD)
        response = client.get("/admin/bookstore/book/")
        assert response.status_code == 200, response.status_code
        # UI flow: catalog, search, category filter, login,
        # order creation, my orders.
        response = client.get("/")
        assert response.status_code == 200
        assert b"Analytical Engine" in response.content
        response = client.get("/", {"q": "Turing"})
        assert b"Computing Machinery" in response.content
        assert b"Analytical Engine" not in response.content
        response = client.get("/", {"category": "fiction"})
        assert b"Computing Machinery" in response.content
        response = client.get(f"/books/{book.pk}/")
        assert response.status_code == 200

        client.logout()
        response = client.get(f"/books/{book.pk}/order/")
        assert response.status_code == 302  # login required
        assert client.login(username="reader", password=PASSWORD)
        response = client.post(
            f"/books/{book.pk}/order/", {"quantity": "3"}
        )
        assert response.status_code == 302
        response = client.get("/my-orders/")
        assert response.status_code == 200
        assert b"149.70" in response.content, response.content
        print("bookstore smoke OK")
    finally:
        if mock is not None:
            mock.stop()


if __name__ == "__main__":
    main()
