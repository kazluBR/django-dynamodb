import uuid
from decimal import Decimal

from django.core.management.base import BaseCommand

from bookstore.models import Author, Book, Category


class Command(BaseCommand):
    help = "Seed the bookstore sample with authors, categories and books."

    def handle(self, *args, **options):
        fiction, _ = Category.objects.get_or_create(
            slug="fiction", defaults={"name": "Fiction"}
        )
        tech, _ = Category.objects.get_or_create(
            slug="technology", defaults={"name": "Technology"}
        )
        # Deterministic UUIDs: lookup by PK, no scan on name.
        ada, _ = Author.objects.get_or_create(
            id=uuid.uuid5(uuid.NAMESPACE_DNS, "ada.bookstore.sample"),
            defaults={"name": "Ada Lovelace"},
        )
        alan, _ = Author.objects.get_or_create(
            id=uuid.uuid5(uuid.NAMESPACE_DNS, "alan.bookstore.sample"),
            defaults={"name": "Alan Turing"},
        )
        books = [
            ("Notes on the Analytical Engine", "9780000000001", ada,
             [tech], Decimal("49.90"), 10, 1843),
            ("Computing Machinery and Intelligence", "9780000000002",
             alan, [tech, fiction], Decimal("39.90"), 5, 1950),
        ]
        for title, isbn, author, cats, price, stock, year in books:
            book, _ = Book.objects.get_or_create(
                isbn=isbn,
                defaults={
                    "title": title, "author": author, "price": price,
                    "stock": stock, "published_year": year,
                },
            )
            book.categories.set(cats)
        self.stdout.write(self.style.SUCCESS("Bookstore seeded."))
