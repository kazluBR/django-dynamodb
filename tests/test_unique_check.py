"""Task 2.3: unique shadow items and client-side check constraints."""

import unittest

from django.db import IntegrityError

try:
    import test_compiler_spike as spike
except ImportError:
    from tests import test_compiler_spike as spike

from tests.testapp.models import Member


def setUpModule():
    spike.setUpModule()


def tearDownModule():
    spike.tearDownModule()


class UniqueAndCheckTests(unittest.TestCase):
    def setUp(self):
        self.resource = spike._resource()
        spike._delete_tables(self.resource)
        spike._delete_extra_tables(self.resource)
        spike._create_tables(self.resource)
        spike._create_extra_tables(self.resource)

    def tearDown(self):
        spike._delete_extra_tables(self.resource)
        spike._delete_tables(self.resource)

    def make(self, email, nickname=None, team="core", seat=1):
        return Member.objects.create(
            email=email, nickname=nickname, team=team, seat=seat
        )

    def test_duplicate_unique_field_refused(self):
        self.make("ada@example.com")
        with self.assertRaises(IntegrityError):
            self.make("ada@example.com", seat=2)

    def test_duplicate_composite_unique_refused(self):
        self.make("ada@example.com", seat=1)
        with self.assertRaises(IntegrityError):
            self.make("alan@example.com", seat=1)

    def test_nulls_are_distinct(self):
        self.make("ada@example.com", nickname=None, seat=1)
        self.make("alan@example.com", nickname=None, seat=2)
        self.assertEqual(Member.objects.count(), 2)

    def test_delete_releases_unique_value(self):
        member = self.make("ada@example.com")
        member.delete()
        self.make("ada@example.com")
        self.assertEqual(Member.objects.count(), 1)

    def test_update_to_duplicate_refused(self):
        self.make("ada@example.com", seat=1)
        alan = self.make("alan@example.com", seat=2)
        with self.assertRaises(IntegrityError):
            Member.objects.filter(pk=alan.pk).update(
                email="ada@example.com"
            )

    def test_update_releases_old_value(self):
        ada = self.make("ada@example.com", seat=1)
        Member.objects.filter(pk=ada.pk).update(email="ada2@example.com")
        self.make("ada@example.com", seat=2)
        self.assertEqual(Member.objects.count(), 2)

    def test_check_constraint_enforced(self):
        with self.assertRaises(IntegrityError):
            self.make("ada@example.com", seat=0)


if __name__ == "__main__":
    unittest.main()
