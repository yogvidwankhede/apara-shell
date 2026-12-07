"""The apara shell: a command line for an iPhone.

A stock iPhone has no Unix shell to log into, so this runs on the Mac. It runs every apara command
and adds a small virtual filesystem: /media (the photo/media area) and /apps/<bundle> (containers of your own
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
screen    look --ocr, ocr, screenshot, record start|stop, size
apps      apps, launch BUNDLE, stop BUNDLE, ps, kill NAME, install APP, uninstall BUNDLE, open URL
device    info, battery, logs, crashes, power sleep|restart|shutdown
shell     help, history, clear, exit        (every other apara command works here too)
"""


class Shell:
    def __init__(self, run_cli, pmd, home):
        self.run_cli = run_cli  # apara's own command runner: argv -> exit code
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
            return self.run_cli(argv) or 0
        except SystemExit as e:  # argparse errors must not end the shell
            return e.code if isinstance(e.code, int) else 2
        except Exception as e:  # noqa: BLE001
            print(f"apara: {e}", file=sys.stderr)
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
            print(f"apara: {e}", file=sys.stderr)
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
                                         "clear", "history"})
            readline.set_completer(lambda text, state: ([n + " " for n in names if n.startswith(text)]
                                                        + [None])[state])
            libedit = "libedit" in (readline.__doc__ or "")
            readline.parse_and_bind("bind ^I rl_complete" if libedit else "tab: complete")
        except (ImportError, OSError):
            readline = None
        print(f"apara on {label}. Type 'help' for commands, 'exit' to release the phone.")
        code = 0
        while True:
            where = "" if self.fs.cwd == "/" else f":{self.fs.cwd}"
            try:
                line = input(f"apara{where} > ").strip()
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
