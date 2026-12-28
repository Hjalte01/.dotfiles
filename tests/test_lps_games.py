import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "scripts" / "lps_games.py"


class GameLibraryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.games = self.home / "Games"
        self.games.mkdir()

    def cli(self, *args, check=True):
        return subprocess.run(
            [sys.executable, CLI, *args],
            cwd=self.home,
            env=dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config")),
            capture_output=True, text=True, check=check, timeout=5,
        )

    def folder(self, name, *files):
        folder = self.games / name
        folder.mkdir()
        for filename in files:
            (folder / filename).touch(mode=0o644)
        return folder

    def test_prefers_executable_shell_launcher_to_matching_python(self):
        folder = self.folder("Title-2.0-pc", "Title.sh", "Title.py")
        (folder / "Title.sh").chmod(0o755)
        listing = self.cli("list").stdout
        self.assertIn(folder.name, listing)
        self.assertIn("steam-run ./Title.sh", listing)
        self.assertNotIn("Title.py", listing)

    def test_interpreters_and_spaces(self):
        self.folder("One", "Play Game.sh")
        self.folder("Two", "foo.py")
        listing = self.cli("list").stdout
        self.assertIn("steam-run bash './Play Game.sh'", listing)
        self.assertIn("steam-run python3 ./foo.py", listing)

    def test_ambiguous_scripts_need_a_choice(self):
        self.folder("Puzzle", "a.sh", "b.sh")
        self.assertIn("Choose launcher", self.cli("list").stdout)

    def test_only_direct_visible_game_folders_and_launchers(self):
        self.folder(".hidden", "secret.sh")
        outside = self.folder("../outside", "other.sh")
        (self.games / "link").symlink_to(outside)
        self.folder("Empty")
        self.folder("Empty/lib", "helper.py")
        listing = self.cli("list").stdout
        self.assertIn("Empty", listing)
        self.assertIn("No launcher", listing)
        for excluded in (".hidden", "link", "helper.py", "other.sh", "secret.sh"):
            self.assertNotIn(excluded, listing)

    def test_override_preserves_literal_arguments_and_reset_restores_default(self):
        folder = self.folder("Board Game", "start.sh")
        command = ["custom", "two words", "--name", "$(touch unexpected)", "it's fine"]
        self.cli("set", folder.name, *command)
        self.assertIn(shlex.join(command), self.cli("list").stdout)
        self.assertFalse(any(self.home.rglob("unexpected")))
        self.cli("reset", folder.name)
        self.assertIn("steam-run bash ./start.sh", self.cli("list").stdout)

    def test_rejects_parent_traversal_to_existing_folder(self):
        self.folder("../outside", "start.sh")
        result = self.cli("set", "../outside", "custom", check=False)
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
