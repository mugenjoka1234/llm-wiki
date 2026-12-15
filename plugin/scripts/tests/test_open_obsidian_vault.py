"""Tests for scripts/open_obsidian_vault.py. Stdlib only."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "open_obsidian_vault.py"


class TestRegisterVault(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.config = Path(self.tmpdir) / "obsidian.json"
        self.config.write_text(json.dumps({
            "vaults": {
                "existingid1234567": {
                    "path": "/Users/someone/other-vault",
                    "ts": 1700000000000,
                    "open": True,
                }
            }
        }))

    def tearDown(self):
        shutil.rmtree(self.tmpdir)

    def _run(self, vault_path: str):
        return subprocess.run(
            [sys.executable, str(SCRIPT), vault_path, "--config", str(self.config)],
            capture_output=True, text=True,
        )

    def test_new_vault_gets_registered(self):
        result = self._run("/Users/someone/new-wiki")
        self.assertEqual(result.returncode, 0, f"stderr: {result.stderr}")
        self.assertEqual(result.stdout.strip(), "registered")

        data = json.loads(self.config.read_text())
        paths = [v["path"] for v in data["vaults"].values()]
        self.assertIn("/Users/someone/new-wiki", paths)
        self.assertIn("/Users/someone/other-vault", paths)  # untouched
        self.assertEqual(len(data["vaults"]), 2)

    def test_registering_twice_is_idempotent(self):
        self._run("/Users/someone/new-wiki")
        result = self._run("/Users/someone/new-wiki")
        self.assertEqual(result.returncode, 0, f"stderr: {result.stderr}")
        self.assertEqual(result.stdout.strip(), "already-registered")

        data = json.loads(self.config.read_text())
        matching = [v for v in data["vaults"].values() if v["path"] == "/Users/someone/new-wiki"]
        self.assertEqual(len(matching), 1, "must not create a duplicate entry")

    def test_new_entry_has_required_fields(self):
        self._run("/Users/someone/new-wiki")
        data = json.loads(self.config.read_text())
        entry = next(v for v in data["vaults"].values() if v["path"] == "/Users/someone/new-wiki")
        self.assertTrue(entry["open"])
        self.assertIsInstance(entry["ts"], int)
        self.assertGreater(entry["ts"], 1700000000000)

    def test_missing_config_returns_no_config_and_exits_1(self):
        missing = Path(self.tmpdir) / "does-not-exist.json"
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "/Users/someone/new-wiki", "--config", str(missing)],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.strip(), "no-config")


if __name__ == "__main__":
    unittest.main()
