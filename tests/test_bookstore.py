import subprocess
import sys
import unittest
from pathlib import Path


class BookstoreSmokeTests(unittest.TestCase):
    def test_bookstore_sample(self):
        script = Path(__file__).with_name("bookstore_smoke.py")
        result = subprocess.run(
            [sys.executable, str(script)],
            capture_output=True, text=True, timeout=300,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("bookstore smoke OK", result.stdout)
