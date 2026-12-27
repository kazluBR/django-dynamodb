"""Task 2.2: M2M through table and on_delete collector behavior."""

import unittest

from django.db.models import ProtectedError

try:
    import test_compiler_spike as spike
except ImportError:
    from tests import test_compiler_spike as spike

from tests.testapp.models import Author, Book, Edition, Publisher, Tag


def setUpModule():
    spike.setUpModule()


def tearDownModule():
    spike.tearDownModule()


class M2MAndCascadeTests(unittest.TestCase):
    def setUp(self):
        self.resource = spike._resource()
        spike._delete_tables(self.resource)
        spike._delete_extra_tables(self.resource)
        spike._create_tables(self.resource)
        spike._create_extra_tables(self.resource)
        self.ada = Author.objects.create(name="Ada Lovelace")
        self.publisher = Publisher.objects.create(name="Analytical Press")
        self.edition = Edition.objects.create(
            title="Notes, 2nd edition",
            publisher=self.publisher,
            editor=self.ada,
        )
        self.tag_python = Tag.objects.create(label="python")
        self.tag_django = Tag.objects.create(label="django")

    def tearDown(self):
        spike._delete_extra_tables(self.resource)
        spike._delete_tables(self.resource)

    def test_m2m_add_remove_and_reverse(self):
        self.edition.tags.add(self.tag_python, self.tag_django)
        self.assertEqual(
            sorted(t.label for t in self.edition.tags.all()),
            ["django", "python"],
        )
        self.assertEqual(
            [e.title for e in self.tag_python.editions.all()],
            ["Notes, 2nd edition"],
        )
        self.edition.tags.remove(self.tag_python)
        self.assertEqual(
            [t.label for t in self.edition.tags.all()], ["django"]
        )
        self.edition.tags.clear()
        self.assertEqual(self.edition.tags.count(), 0)

    def test_cascade_delete(self):
        Book.objects.create(title="Notes", pages=120, author=self.ada)
        deleted, detail = self.ada.delete()
        self.assertEqual(detail["testapp.Book"], 1)
        self.assertEqual(Book.objects.count(), 0)

    def test_protect_blocks_delete(self):
        with self.assertRaises(ProtectedError):
            self.publisher.delete()
        self.assertEqual(Publisher.objects.count(), 1)

    def test_set_null_on_delete(self):
        self.ada.delete()
        self.edition.refresh_from_db()
        self.assertIsNone(self.edition.editor_id)


if __name__ == "__main__":
    unittest.main()
