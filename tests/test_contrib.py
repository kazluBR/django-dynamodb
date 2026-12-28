"""Task 5.1 wrapper: run the contrib smoke in a subprocess."""

import os
import subprocess
import sys
import unittest


class ContribSmokeTests(unittest.TestCase):
    def test_contrib_flow(self):
        env = dict(os.environ)
        result = subprocess.run(
            [sys.executable, "tests/contrib_smoke.py"],
            capture_output=True, text=True, env=env, timeout=300,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("CONTRIB SMOKE OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
