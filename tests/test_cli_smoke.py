"""The command-line entry point must start: `status` works on a fresh checkout and data goes to the data dir."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class CliSmoke(unittest.TestCase):
    def test_status_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, LEAD_DATA_DIR=tmp, PYTHONUTF8="1")
            out = subprocess.run([sys.executable, str(ROOT / "run.py"), "status"], cwd=ROOT, env=env,
                                 capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("DATA DIR", out.stdout)
            self.assertIn(tmp, out.stdout)


if __name__ == "__main__":
    unittest.main()
