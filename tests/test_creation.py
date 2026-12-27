"""Task 3.6: test creation by prefix, flush, rollback."""

import time
import unittest

from django.db import connection, transaction

try:
    import test_compiler_spike as spike
except ImportError:
    from tests import test_compiler_spike as spike

from tests.testapp.models import Author


def setUpModule():
    spike.setUpModule()


def tearDownModule():
    spike.tearDownModule()


class CreationTests(unittest.TestCase):
    def test_create_flush_destroy_cycle(self):
        started = time.monotonic()
        name = connection.creation.create_test_db(verbosity=0)
        try:
            self.assertEqual(name, "test_spike")
            Author.objects.create(name="Ada")
            self.assertEqual(Author.objects.count(), 1)
            # Flush empties data, shadows and counters.
            connection.ops.sql_flush(None, ["author"], [])
            self.assertEqual(Author.objects.count(), 0)
            # Rollback isolation through the buffer.
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    Author.objects.create(name="Grace")
                    raise RuntimeError("rollback")
            self.assertEqual(Author.objects.count(), 0)
        finally:
            connection.creation.destroy_test_db(verbosity=0)
        self.assertEqual(
            connection.settings_dict.get("PREFIX_NAME"), "spike"
        )
        print(f"test db cycle: {time.monotonic() - started:.2f}s")


if __name__ == "__main__":
    unittest.main()
