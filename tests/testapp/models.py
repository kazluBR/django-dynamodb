import uuid

from django.db import models


class Author(models.Model):
    name = models.CharField(max_length=100)

    class Meta:
        app_label = "testapp"
        db_table = "author"


class Book(models.Model):
    title = models.CharField(max_length=200)
    pages = models.IntegerField()
    author = models.ForeignKey(Author, on_delete=models.CASCADE)

    class Meta:
        app_label = "testapp"
        db_table = "book"


class Tag(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    label = models.CharField(max_length=50)

    class Meta:
        app_label = "testapp"
        db_table = "tag"


class Country(models.Model):
    code = models.CharField(max_length=2, primary_key=True)
    name = models.CharField(max_length=100)

    class Meta:
        app_label = "testapp"
        db_table = "country"


class Publisher(models.Model):
    name = models.CharField(max_length=100)

    class Meta:
        app_label = "testapp"
        db_table = "publisher"


class Edition(models.Model):
    title = models.CharField(max_length=200)
    publisher = models.ForeignKey(
        Publisher, on_delete=models.PROTECT, related_name="editions"
    )
    editor = models.ForeignKey(
        Author, on_delete=models.SET_NULL, null=True, related_name="edited"
    )
    tags = models.ManyToManyField(Tag, related_name="editions")

    class Meta:
        app_label = "testapp"
        db_table = "edition"


class Member(models.Model):
    email = models.EmailField(unique=True)
    nickname = models.CharField(max_length=50, null=True, unique=True)
    team = models.CharField(max_length=50)
    seat = models.IntegerField()

    class Meta:
        app_label = "testapp"
        db_table = "member"
        constraints = [
            models.UniqueConstraint(
                fields=["team", "seat"], name="unique_team_seat"
            ),
            models.CheckConstraint(
                condition=models.Q(seat__gte=1), name="seat_positive"
            ),
        ]


class Catalog(models.Model):
    code = models.CharField(max_length=50, db_index=True)
    nickname = models.CharField(max_length=50, null=True, db_index=True)
    team = models.CharField(max_length=50)
    seat = models.IntegerField()

    class Meta:
        app_label = "testapp"
        db_table = "catalog"
        indexes = [
            models.Index(fields=["team", "seat"], name="catalog_team_seat_idx")
        ]
