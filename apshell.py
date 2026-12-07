"""The apsh shell: an adb-style command line for an iPhone.

A stock iPhone has no Unix shell to log into, so this runs on the Mac. It understands apsh's own
commands, the adb commands people already type (`input tap`, `pm list packages`, ...), and a small
virtual filesystem: /media (the photo/media area) and /apps/<bundle> (containers of your own
development apps).
"""
import json
import os
import posixpath
import shlex
import sys
import tempfile
from pathlib import Path


class ShellError(Exception):
    pass


# ------------------------------------------------------------------ adb vocabulary
KEYEVENTS = {
    "HOME": ["button", "home"], "BACK": ["gesture", "back"], "APP_SWITCH": ["gesture", "switcher"],
    "VOLUME_UP": ["button", "volume-up"], "VOLUME_DOWN": ["button", "volume-down"],
    "VOLUME_MUTE": ["button", "mute"], "POWER": ["button", "lock"], "ENTER": ["key", "enter"],
    "DEL": ["key", "backspace"], "FORWARD_DEL": ["key", "fdelete"], "TAB": ["key", "tab"],
    "ESCAPE": ["key", "escape"], "SPACE": ["key", "space"], "DPAD_UP": ["key", "up"],
    "DPAD_DOWN": ["key", "down"], "DPAD_LEFT": ["key", "left"], "DPAD_RIGHT": ["key", "right"],
}
KEYCODES = {"3": "HOME", "4": "BACK", "19": "DPAD_UP", "20": "DPAD_DOWN", "21": "DPAD_LEFT",
            "22": "DPAD_RIGHT", "24": "VOLUME_UP", "25": "VOLUME_DOWN", "26": "POWER", "61": "TAB",
            "62": "SPACE", "66": "ENTER", "67": "DEL", "111": "ESCAPE", "112": "FORWARD_DEL",
            "164": "VOLUME_MUTE", "187": "APP_SWITCH"}
ADB_HEADS = ("input", "pm", "am", "screencap", "screenrecord", "logcat", "wm", "dumpsys", "reboot")


def translate(argv):
    """Turn one command (adb-style or native) into a list of apsh argv lists."""
    if not argv:
        return []
    if argv[0] == "shell" and len(argv) > 1:
        argv = argv[1:]
    head, rest = argv[0], argv[1:]

    if head == "input" and rest:
        kind, args = rest[0], rest[1:]
        if kind == "tap" and len(args) == 2:
            return [["tap", *args]]
        if kind == "swipe" and len(args) in (4, 5):
            extra = ["--duration", str(int(args[4]) / 1000)] if len(args) == 5 else []
            return [["swipe", *args[:4], *extra]]
        if kind == "text" and args:
            return [["type", " ".join(args).replace("%s", " ")]]
        if kind == "keyevent" and args:
            out = []
            for code in args:
                name = KEYCODES.get(code, code.upper().removeprefix("KEYCODE_"))
                if name not in KEYEVENTS:
                    raise ShellError(f"unknown keyevent {code}")
                out.append(list(KEYEVENTS[name]))
            return out
        raise ShellError("usage: input tap X Y | swipe X1 Y1 X2 Y2 [MS] | text TEXT | keyevent KEY...")
    if head == "pm" and rest:
        if rest[:2] == ["list", "packages"]:
            return [["apps", "--type", "User"] if "-3" in rest else
                    ["apps", "--type", "System"] if "-s" in rest else ["apps"]]
        if rest[0] in ("install", "uninstall") and len(rest) > 1:
            return [[rest[0], *[a for a in rest[1:] if a != "-r"]]]
        raise ShellError("usage: pm list packages [-3|-s] | install APP | uninstall BUNDLE")
    if head == "am" and len(rest) > 1:
        bundle = rest[-1].split("/")[0]
        if rest[0] == "start":
            return [["launch", bundle]]
        if rest[0] == "force-stop":
            return [["force-stop", bundle]]
        raise ShellError("usage: am start [-n] BUNDLE | am force-stop BUNDLE")
    if head == "screencap":
        paths = [a for a in rest if not a.startswith("-")]
        return [["screenshot", "-o", paths[0]] if paths else ["screenshot"]]
    if head == "screenrecord":
        seconds, paths = "180", []
        args = list(rest)
        while args:
            a = args.pop(0)
            if a == "--time-limit" and args:
                seconds = args.pop(0)
            else:
                paths.append(a)
        return [["record", "start", "-d", seconds, *(["-o", paths[0]] if paths else [])]]
    if head == "logcat":
        return [["logs", *[a for a in rest if a != "-d"]]]
    if head == "wm" and rest[:1] == ["size"]:
        return [["size"]]
    if head == "dumpsys" and rest[:1] == ["battery"]:
        return [["battery"]]
    if head == "reboot":
        return [["power", "restart", *rest]]
    return [list(argv)]


def one_level(paths):
    """A recursive listing ('a/b/c', ...) reduced to its immediate children, directories marked '/'."""
    children = {}
    for path in paths:
        name, deeper, _ = path.strip("/").partition("/")
        if name:
            children[name] = children.get(name, False) or bool(deeper)
    return sorted(name + ("/" if is_dir else "") for name, is_dir in children.items())


# ------------------------------------------------------------------ virtual filesystem
class Fs:
    """/media/... and /apps/<bundle>/... mapped onto the file services."""

    def __init__(self):
        self.cwd = "/"

    def absolute(self, path="."):
        joined = path if path.startswith("/") else posixpath.join(self.cwd, path)
        return posixpath.normpath("/" + joined.lstrip("/"))

    def resolve(self, path="."):
        parts = [p for p in self.absolute(path).split("/") if p]
        if not parts:
            return ("root", None, "/")
        if parts[0] == "media":
            return ("media", None, "/" + "/".join(parts[1:]))
        if parts[0] == "apps":
            if len(parts) == 1:
                return ("apps", None, "/")
            return ("app", parts[1], "/" + "/".join(parts[2:]))
        raise ShellError(f"no such directory: {self.absolute(path)} (only /media and /apps exist)")


HELP = """\
files     pwd, cd DIR, ls [DIR], cat FILE, pull REMOTE [LOCAL], push LOCAL [REMOTE], rm FILE --yes
          /media is the media area, /apps/<bundle> is a development app's container
touch     tap X Y, tap-text TEXT, swipe, scroll down, long-press, drag, pinch, gesture back
keys      type TEXT, key cmd+a, button home|lock|volume-up
screen    look --ocr, ocr, screenshot, record start|stop
adb-like  input tap|swipe|text|keyevent, pm list packages, am start|force-stop, getprop,
          screencap, screenrecord, logcat, wm size, dumpsys battery, ps, kill, reboot --yes
shell     help, history, clear, exit        (every other apsh command works here too)
"""


class Shell:
    def __init__(self, run_cli, pmd, home):
        self.run_cli = run_cli  # apsh's own command runner: argv -> exit code
        self.pmd = pmd          # pymobiledevice3 runner: *args -> stdout
        self.home = Path(home)
        self.fs = Fs()

    # -------------------------------------------------------------- file commands
    def _ls(self, args):
        kind, bundle, sub = self.fs.resolve(args[0] if args else ".")
        if kind == "root":
            print("apps/\nmedia/")
        elif kind == "media":
            print(self.pmd("afc", "ls", sub).rstrip())
        elif kind == "apps":
            return self.run_cli(["apps", "--type", "User"])
        else:
            out = self.pmd("developer", "core-device", "list-directory", "appDataContainer", sub,
                           "--identifier", bundle)
            print("\n".join(one_level(json.loads(out))))
        return 0

    def _cd(self, args):
        target = args[0] if args else "/"
        kind, _, sub = self.fs.resolve(target)
        if kind == "media" and sub != "/":
            self.pmd("afc", "ls", sub)  # fails if it is not a directory
        self.fs.cwd = self.fs.absolute(target)
        return 0

    def _pull(self, remote, local):
        kind, bundle, sub = self.fs.resolve(remote)
        if kind == "media":
            self.pmd("afc", "pull", sub, local)
        elif kind == "app":
            self.pmd("apps", "pull", bundle, sub, local)
        else:
            raise ShellError("pick a file under /media or /apps/<bundle>")

    def _push(self, local, remote):
        kind, bundle, sub = self.fs.resolve(remote)
        if not os.path.exists(local):
            raise ShellError(f"no such file on this Mac: {local}")
        if kind == "media":
            self.pmd("afc", "push", local, sub)
        elif kind == "app":
            self.pmd("apps", "push", bundle, local, sub)
        else:
            raise ShellError("the destination must be under /media or /apps/<bundle>")

    def builtin(self, argv):
        """Run a shell builtin; None means argv is not one."""
        head, args = argv[0], argv[1:]
        if head == "help":
            print(HELP, end="")
        elif head == "pwd":
            print(self.fs.cwd)
        elif head == "cd":
            return self._cd(args)
        elif head == "ls":
            return self._ls([a for a in args if not a.startswith("-")])
        elif head == "cat" and len(args) == 1:
            with tempfile.TemporaryDirectory() as tmp:
                local = os.path.join(tmp, "file")
                self._pull(args[0], local)
                sys.stdout.flush()
                sys.stdout.buffer.write(Path(local).read_bytes())
                sys.stdout.flush()
        elif head == "pull" and len(args) in (1, 2):
            local = args[1] if len(args) == 2 else posixpath.basename(self.fs.absolute(args[0]))
            self._pull(args[0], local)
            print(f"pulled {self.fs.absolute(args[0])} -> {local}")
        elif head == "push" and len(args) in (1, 2):
            self._push(args[0], args[1] if len(args) == 2 else os.path.basename(args[0]))
            print("pushed")
        elif head == "rm":
            paths = [a for a in args if not a.startswith("-")]
            if len(paths) != 1:
                raise ShellError("usage: rm FILE --yes")
            if "--yes" not in args:
                raise ShellError("rm deletes from the phone; add --yes if you mean it")
            kind, bundle, sub = self.fs.resolve(paths[0])
            if sub == "/" or kind not in ("media", "app"):
                raise ShellError("refusing to remove a top-level directory")
            if kind == "media":
                self.pmd("afc", "rm", sub)
            else:
                self.pmd("apps", "rm", bundle, sub)
            print("removed")
        elif head == "clear":
            print("\033[2J\033[H", end="")
        else:
            return None
        return 0

    # -------------------------------------------------------------- running lines
    def run_argv(self, argv):
        try:
            if argv and argv[0] == "shell":
                argv = argv[1:]
            if not argv:
                return 0
            done = self.builtin(argv)
            if done is not None:
                return done
            code = 0
            for command in translate(argv):
                code = self.run_cli(command) or code
            return code
        except SystemExit as e:  # argparse errors must not end the shell
            return e.code if isinstance(e.code, int) else 2
        except Exception as e:  # noqa: BLE001
            print(f"apsh: {e}", file=sys.stderr)
            return 1

    @staticmethod
    def split(line):
        lex = shlex.shlex(line, posix=True, punctuation_chars=";")
        lex.whitespace_split = True
        commands, current = [], []
        for token in lex:
            if set(token) == {";"}:
                commands.append(current)
                current = []
            else:
                current.append(token)
        commands.append(current)
        return [c for c in commands if c]

    def run_line(self, line):
        try:
            commands = self.split(line)
        except ValueError as e:
            print(f"apsh: {e}", file=sys.stderr)
            return 2
        code = 0
        for argv in commands:
            code = self.run_argv(argv)
        return code

    def interact(self, label, words):
        """Read-eval loop. Returns the last exit code."""
        history = self.home / "run" / "history"
        try:
            import readline
            history.parent.mkdir(parents=True, exist_ok=True)
            if history.exists():
                readline.read_history_file(history)
            names = sorted(set(words) | {"help", "pwd", "cd", "ls", "cat", "pull", "push", "rm", "exit",
                                         "clear", "history", *ADB_HEADS})
            readline.set_completer(lambda text, state: ([n + " " for n in names if n.startswith(text)]
                                                        + [None])[state])
            libedit = "libedit" in (readline.__doc__ or "")
            readline.parse_and_bind("bind ^I rl_complete" if libedit else "tab: complete")
        except (ImportError, OSError):
            readline = None
        print(f"apsh on {label}. Type 'help' for commands, 'exit' to release the phone.")
        code = 0
        while True:
            where = "" if self.fs.cwd == "/" else f":{self.fs.cwd}"
            try:
                line = input(f"apsh{where} > ").strip()
            except EOFError:
                print()
                break
            except KeyboardInterrupt:
                print()
                continue
            if line in ("exit", "quit"):
                break
            if line == "history" and readline:
                for i in range(max(1, readline.get_current_history_length() - 30),
                               readline.get_current_history_length() + 1):
                    print(readline.get_history_item(i))
                continue
            try:
                code = self.run_line(line)
            except KeyboardInterrupt:
                print()
        if readline:
            try:
                readline.write_history_file(history)
            except OSError:
                pass
        return code
