"""Exercise the shell picker without a terminal, SSH or the real clipboard."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = """
root=$1
catalog=$2
shift 2
source "$root/bash/clipboard.sh"
source "$root/scripts/lps-cmd"
"""


class CommandPickerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.clipboard = self.home / "clipboard"
        self.catalog = self.home / "commands.tsv"
        self.command = 'printf "%s" "two words" "$(touch executed)"'
        self.catalog.write_text(f"LPS\tGames\tLaunch test\t{self.command}\n")
        self.env = {
            "HOME": str(self.home),
            "XDG_STATE_HOME": str(self.home / "state"),
            "WAYLAND_DISPLAY": "test-display",
            "PATH": f"{self.home}:{os.environ['PATH']}",
        }
        self.mock("wl-copy", 'cat > "$HOME/clipboard"')
        self.mock("fzf", 'if [ -n "$CANCEL" ]; then exit 130; fi\nhead -n 1')

    def mock(self, name, body):
        path = self.home / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o700)

    def cli(self, *args, catalog=None, check=True):
        return subprocess.run(
            ["bash", "-c", SCRIPT, "lps-cmd", ROOT, catalog or self.catalog, *args],
            cwd=self.home, env=self.env, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=5, check=check,
        )

    def test_catalog_has_one_literal_command_per_row(self):
        rows = (ROOT / "data/lps-commands.tsv").read_text().splitlines()
        for row in rows:
            host, category, label, cmd = row.split("\t")
            self.assertIn(host, ("PC", "LPS", "Both"))
            self.assertTrue(category and label and cmd and cmd.isprintable())
            subprocess.run(["bash", "-n", "-c", cmd], check=True)

    def test_missing_last_selection_is_harmless(self):
        result = self.cli("--last", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.clipboard.exists())

    def test_list_does_not_copy(self):
        result = self.cli("--list", catalog=ROOT / "data/lps-commands.tsv")
        self.assertIn("lps-games list", result.stdout)
        self.assertFalse(self.clipboard.exists())

    def test_selection_copies_literal_command_without_newline(self):
        self.cli()
        self.assertEqual(self.clipboard.read_bytes(), self.command.encode())
        self.assertFalse((self.home / "executed").exists())

    def test_cancel_keeps_clipboard_and_last_selection(self):
        self.cli()
        self.clipboard.write_text("unrelated")
        self.env["CANCEL"] = "1"
        self.catalog.write_text("LPS\tGames\tAnother command\tlps-games list\n")
        result = self.cli(check=False)
        self.assertIn(result.returncode, (0, 130))
        self.assertEqual(self.clipboard.read_text(), "unrelated")
        self.cli("--last")
        self.assertEqual(self.clipboard.read_bytes(), self.command.encode())
        self.assertFalse((self.home / "executed").exists())


if __name__ == "__main__":
    unittest.main()
