import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apara_shell import Fs, Shell, one_level  # noqa: E402


class Running(unittest.TestCase):
    def setUp(self):
        self.ran = []
        self.shell = Shell(lambda argv: self.ran.append(argv) or 0, lambda *a: "", "/nonexistent")

    def test_commands_reach_the_cli_unchanged(self):
        self.shell.run_line('tap-text "Sign in"; scroll down')
        self.assertEqual(self.ran, [["tap-text", "Sign in"], ["scroll", "down"]])

    def test_shell_prefix_is_ignored(self):
        self.shell.run_argv(["shell", "tap", "1", "2"])
        self.assertEqual(self.ran, [["tap", "1", "2"]])

    def test_rm_needs_yes(self):
        self.assertEqual(self.shell.run_line("rm /media/a"), 1)
        self.assertEqual(self.ran, [])


class Listing(unittest.TestCase):
    def test_one_level(self):
        tree = ["Library/Caches/a", "Library/Preferences", "tmp", "Documents/x.txt", "readme"]
        self.assertEqual(one_level(tree), ["Documents/", "Library/", "readme", "tmp"])


class Paths(unittest.TestCase):
    def test_resolve(self):
        fs = Fs()
        self.assertEqual(fs.resolve("media/DCIM"), ("media", None, "/DCIM"))
        fs.cwd = "/media/DCIM"
        self.assertEqual(fs.resolve(".."), ("media", None, "/"))
        self.assertEqual(fs.resolve("/apps/a.b/Documents"), ("app", "a.b", "/Documents"))
        self.assertEqual(fs.resolve("/apps"), ("apps", None, "/"))
        self.assertEqual(fs.resolve("/"), ("root", None, "/"))
        self.assertEqual(fs.resolve("../../../.."), ("root", None, "/"))


if __name__ == "__main__":
    unittest.main()
