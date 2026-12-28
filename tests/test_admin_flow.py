"""Task 5.2 wrapper: run the admin flow smoke in a subprocess."""

import os
import subprocess
import sys
import unittest


class AdminFlowSmokeTests(unittest.TestCase):
    def test_admin_flow(self):
        result = subprocess.run(
            [sys.executable, "tests/admin_flow_smoke.py"],
            capture_output=True, text=True, env=dict(os.environ),
            timeout=300,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ADMIN FLOW SMOKE OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
