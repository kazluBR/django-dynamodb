"""Task 2.5 wrapper: run the Admin smoke in its own process.

The smoke needs full contrib apps and middleware, which cannot
share the minimal settings of the other test modules.
"""

import os
import subprocess
import sys
import unittest


class AdminSmokeTests(unittest.TestCase):
    def test_admin_smoke(self):
        root = os.path.join(os.path.dirname(__file__), "..")
        result = subprocess.run(
            [sys.executable, os.path.join("tests", "admin_smoke.py")],
            cwd=root,
            capture_output=True,
            text=True,
            env=os.environ.copy(),
        )
        self.assertEqual(
            result.returncode, 0, result.stdout + result.stderr
        )
        self.assertIn("ADMIN SMOKE OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
