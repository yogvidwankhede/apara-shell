# apsh

*The iPhone shell for macOS. Previously called `iphone-control`; the old `ios` command still works.*

[![CI](https://github.com/yogvidwankhede/apsh/actions/workflows/ci.yml/badge.svg)](https://github.com/yogvidwankhede/apsh/actions/workflows/ci.yml)
[![License: GPL v3](https://img.shields.io/badge/license-GPL--3.0--or--later-blue.svg)](LICENSE)

**Drive a real iPhone from your Mac's terminal, the way `adb` drives Android.**
Tap, swipe, type, press buttons, read the screen, record it, and manage apps, over USB or Wi-Fi.
No jailbreak, and no helper app installed on the phone.

```bash
apsh tap-text "Settings"          # tap what the screen says
apsh scroll down                  # a smooth, thumb-like scroll
apsh type "hello 👋"               # keystrokes; unicode goes through the clipboard
apsh screenshot --fresh           # newest frame, in milliseconds
apsh release                      # hand the phone back
```

It is built for people **and** for coding agents: every command has `--json` output, and an
[agent skill](skill/SKILL.md) is included.

## The shell

Run `apsh` on its own for an interactive prompt with history and tab completion. Leaving it
releases the phone.

```text
$ apsh
apsh > tap-text "Settings"
apsh > cd /media/DCIM
apsh:/media/DCIM > ls
apsh:/media/DCIM > exit
```

A stock iPhone has no Unix shell to log into, so this shell runs on your Mac and turns each line
into actions on the phone. You cannot run your own binaries on the device.

- **One-off:** `apsh shell input tap 600 900`, or `apsh shell "cd /media; ls"`
- **Scripts:** `apsh shell < steps.txt`
- **Files:** `pwd`, `cd`, `ls`, `cat`, `pull`, `push`, `rm FILE --yes` in `/media` (the media area)
  and `/apps/<bundle>` (containers of your own development apps)

### If you know adb

These work inside the shell and as `apsh <command>`:

| adb habit | Does |
|---|---|
| `input tap X Y`, `input swipe X1 Y1 X2 Y2 [ms]` | touch |
| `input text hello%sworld`, `input keyevent KEYCODE_HOME` | typing and keys (`BACK`, `ENTER`, `DEL`, volume, `POWER`, `APP_SWITCH`) |
| `pm list packages [-3]`, `pm install`, `pm uninstall` | apps |
| `am start BUNDLE`, `am force-stop BUNDLE` | launch and stop |
| `screencap FILE`, `screenrecord [--time-limit N] FILE` | capture (files are saved on the Mac) |
| `logcat`, `getprop`, `wm size`, `dumpsys battery`, `reboot --yes` | device |

## Why it feels fast

A small background daemon (`iosd`) keeps the connection open, so commands do not pay a
connection setup each time. Input goes through the CoreDevice HID services that Xcode uses,
and gestures are paced at 120 Hz with easing, a slight curve and a little jitter, so they
behave like a finger rather than a script.

Measured on an iPhone 17 Pro (iOS 27.3):

| | USB | Wi-Fi |
|---|---|---|
| Screenshot from the live stream | 6–25 ms | 23–42 ms |
| Lossless screenshot (`--hires`) | 0.2–0.9 s | not measured |
| Daemon cold start | about 2 s (sometimes up to 12 s) | about 3 s |

## Requirements

- **macOS** (video decoding and OCR use Apple frameworks)
- **Xcode** or its command line tools
- **Python 3**
- An **iPhone on iOS 27 or later** (the live video stream needs it)
- Optional: `ffmpeg` for screen recording

Tested on one device: iPhone 17 Pro, iOS 27.3. Other models should work, but the system edge
gestures use screen fractions that have only been checked on that phone, in portrait.

## Install

```bash
git clone https://github.com/yogvidwankhede/apsh.git
cd apsh
./install.sh
```

Then prepare the phone, once:

1. Plug it in and tap **Trust This Computer**.
2. Turn on **Settings → Privacy & Security → Developer Mode** (the phone restarts).
3. Mount Apple's developer disk image: `apsh mounter auto-mount --yes`
4. Check everything: `apsh doctor`

## Commands

Coordinates are screenshot pixels by default. Use `--pt` for points, `--frac` for 0..1 of the
screen, or `--norm` for 0..65535. Run `apsh --help` or `apsh <command> --help` for all options.

### Touch

| Command | What it does |
|---|---|
| `tap X Y [--count 2]` | tap, double tap |
| `long-press X Y` | press and hold |
| `swipe X1 Y1 X2 Y2 [--profile fling]` | swipe, with a choice of velocity curve |
| `scroll up\|down\|left\|right [--fling]` | scroll content like a thumb |
| `drag X1 Y1 X2 Y2` | pick up and move |
| `pinch [--start 0.12 --end 0.32]` | two-finger zoom |
| `gesture home\|back\|switcher\|notifications\|control-center\|spotlight` | system gestures |
| `do 'tap 600 900; sleep 0.3; scroll down'` | several gestures in one call |

### Read the screen and act on it

| Command | What it does |
|---|---|
| `look [--ocr]` | wait for the screen to settle, snapshot it, list its text with positions |
| `ocr [--find TEXT]` | text and coordinates, using Apple Vision |
| `tap-text TEXT [--exact] [--index N] [--wait S]` | tap a piece of text |
| `wait-text TEXT [--gone]`, `settle` | wait until the screen is ready |
| `ui [--find TEXT]` | accessibility labels of the front app (no coordinates, slow) |

### Keys and buttons

| Command | What it does |
|---|---|
| `type "text"` | ASCII as key events; other text is pasted and the clipboard restored |
| `key enter`, `key cmd+a`, `key backspace` | keys and chords |
| `button home\|lock\|volume-up\|volume-down\|mute\|siri` | hardware buttons |
| `button volume-up+lock` | button chords |
| `clipboard [TEXT]` | read or set the clipboard |

### Capture

| Command | What it does |
|---|---|
| `screenshot [-o f.jpg] [--width 800] [--fresh]` | frame from the live stream |
| `screenshot --hires` | lossless PNG from the device |
| `record start` / `record stop` / `record start -d 10` | MP4 recording |
| `view` | live mirror in macOS Screen Sharing |

### Apps, files, logs

`apps` · `launch` · `kill` · `ps` · `install` · `uninstall` · `open URL` ·
`ls` / `pull` / `push` (media folder, or an app container with `-a BUNDLE`) ·
`logs` · `crashes` · `info` · `battery`

### Everything else

The [`pymobiledevice3`](https://github.com/doronz88/pymobiledevice3) command families are
reachable by name (`perf`, `net`, `location`, `profiles`, `diag`, `backup`, `web`, …), and
`apsh raw …` passes anything through. Commands that change or erase device state refuse to run
without `--yes`. That check is a guard against accidents, not a security boundary.

## Wi-Fi

With the cable plugged in, run `apsh lockdown wifi-connections on --yes`. Then unplug, keep the
phone on the same network, and run `apsh daemon restart`. `apsh status` shows `(wifi)`.
Turn it off again with `apsh lockdown wifi-connections off --yes`.

## The camera, and giving the phone back

While the live video stream runs, iOS treats the phone as being mirrored and **keeps the camera
and microphone busy**. So the stream starts only when a command needs it, stops after 20 seconds
without commands, and the daemon exits after 5 idle minutes. To free the phone at once:

```bash
apsh release
```

Settings: `IOS_STREAM_IDLE`, `IOS_IDLE_TIMEOUT` (seconds), `IOS_TRANSPORT` (`usb`, `wifi`, `auto`).

## Limits

- Face ID, the passcode, and App Store purchase confirmation are not automated. The App Store's
  side-button confirmation does not accept a software press.
- Some apps override the system volume, so `button volume-up` may not stick inside them.
- Hardware such as the camera sensor, cellular calls and SMS cannot be driven over this link.
- It depends on private Apple services and on internals of `pymobiledevice3` (pinned in
  `requirements.txt`). An iOS or library update can break it.

[COVERAGE.md](COVERAGE.md) lists what has been verified on a real device and what has not.

## Use it with coding agents

`skill/SKILL.md` teaches an agent the see-then-act loop and the safety rules.
`skill/install.sh` copies it into Claude Code (`~/.claude/skills`), Codex (`~/.codex/skills`)
and Apara LLM (`~/.apara/skills`).

## Responsible use

Use it only on devices you own or are explicitly allowed to test. It can see and touch anything
on an unlocked, trusted phone. Many apps and games forbid automation in their terms; follow them,
and do not use it to cheat other people. See [SECURITY.md](SECURITY.md).

## License

[GPL-3.0-or-later](LICENSE), matching `pymobiledevice3`, which this project imports.

This is an independent project. It is not affiliated with or endorsed by Apple. iPhone, iOS,
macOS and Xcode are trademarks of Apple Inc.
