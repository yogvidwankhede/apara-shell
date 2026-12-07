import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apshell import Fs, ShellError, one_level, translate  # noqa: E402


class Translate(unittest.TestCase):
    def check(self, line, *expected):
        self.assertEqual(translate(line.split()), [list(e) for e in expected])

    def test_input(self):
        self.check("input tap 10 20", ["tap", "10", "20"])
        self.check("input swipe 1 2 3 4", ["swipe", "1", "2", "3", "4"])
        self.check("input swipe 1 2 3 4 500", ["swipe", "1", "2", "3", "4", "--duration", "0.5"])
        self.assertEqual(translate(["input", "text", "hello%sworld"]), [["type", "hello world"]])

    def test_keyevents(self):
        self.check("input keyevent KEYCODE_HOME", ["button", "home"])
        self.check("input keyevent 4", ["gesture", "back"])
        self.check("input keyevent ENTER DEL", ["key", "enter"], ["key", "backspace"])
        self.check("input keyevent VOLUME_UP", ["button", "volume-up"])
        with self.assertRaises(ShellError):
            translate(["input", "keyevent", "NOPE"])

    def test_package_and_activity(self):
        self.check("pm list packages", ["apps"])
        self.check("pm list packages -3", ["apps", "--type", "User"])
        self.check("pm uninstall a.b", ["uninstall", "a.b"])
        self.check("am start -n a.b/.Main", ["launch", "a.b"])
        self.check("am start a.b", ["launch", "a.b"])
        self.check("am force-stop a.b", ["force-stop", "a.b"])

    def test_misc(self):
        self.check("screencap /tmp/x.png", ["screenshot", "-o", "/tmp/x.png"])
        self.check("logcat", ["logs"])
        self.check("wm size", ["size"])
        self.check("dumpsys battery", ["battery"])
        self.check("shell input tap 1 2", ["tap", "1", "2"])

    def test_destructive_stays_guarded(self):
        self.check("reboot", ["power", "restart"])  # `power restart` still demands --yes

    def test_native_commands_pass_through(self):
        self.check("tap-text Settings", ["tap-text", "Settings"])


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
