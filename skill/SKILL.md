---
name: iphone
description: Control the user's physical iPhone from this Mac with `apsh`, an adb-style CLI and shell (tap, swipe, type, buttons, screenshots, OCR, app install/launch, files, logs), over USB or Wi-Fi. Use when asked to operate, test, screenshot, record, or automate anything on the iPhone, open an app on it, play a game on it, or read what is on its screen.
---

# iPhone control (`apsh`)

Non-interactive agents should run commands directly (`apsh tap 1 2`, `apsh shell "cd /media; ls"`)
rather than opening the interactive prompt. adb spellings work: `apsh input tap X Y`,
`apsh pm list packages`, `apsh am start BUNDLE`.

`apsh` is on the PATH (installed by the apsh repo's `install.sh`). A background daemon (`iosd`) holds the phone connection, so commands are quick after the first. See the repo's `README.md` and `COVERAGE.md`.

## Start of every task

```bash
apsh doctor          # all [ok]? If the daemon is stopped it starts itself.
apsh status          # shows transport: usb or wifi
```
If the phone was unplugged/rebooted: `apsh daemon restart` (add `--wifi` or `--usb`). Wi-Fi needs the phone unlocked and on the same network; USB is the default when plugged in.

## The see-act loop (use this for any app)

1. `apsh look --ocr` : settles the screen, saves a small JPEG (path printed), and lists every on-screen text with its tap coordinates. Open the image with your image-viewing tool when layout matters.
2. Act: prefer by name, fall back to coordinates.
   - `apsh tap-text "Play" --exact` (add `--index N` for the Nth match top to bottom, `--wait S` to keep looking)
   - `apsh tap X Y` (screenshot pixels, see `apsh size`; `--frac 0.5 0.9` for fractions)
3. `apsh wait-text "Done" --timeout 8` or `apsh settle` before the next look.
4. Batch known sequences in one call: `apsh do 'tap 600 900; sleep 0.3; scroll down'`.

## Commands you will use

| Need | Command |
|---|---|
| tap / double tap / long press | `tap X Y [--count 2]`, `long-press X Y` |
| scroll / swipe / drag / pinch | `scroll down [--fling]`, `swipe x1 y1 x2 y2 [--profile fling]`, `drag ...`, `pinch --end 0.4` |
| system gestures | `gesture home\|back\|notifications\|control-center\|switcher\|spotlight` |
| type | `type "text"` (ASCII by key events, unicode/emoji by clipboard paste) |
| keys / chords | `key enter`, `key cmd+a`, `key backspace` |
| hardware buttons | `button home\|lock\|volume-up\|volume-down\|mute\|siri`, chord `volume-up+lock` (device screenshot) |
| screenshot | `screenshot --fresh --width 700 -o f.jpg` (live frame, ~15 ms); `--hires` for lossless |
| record | `record start` ... `record stop`, or `record -d 10` |
| apps | `apps [grep]`, `launch BUNDLE`, `kill NAME`, `ps`, `install X.app\|X.ipa`, `uninstall BUNDLE`, `open URL` |
| files / logs | `ls`, `pull`, `push`, `logs -m text -n 50`, `crashes` |
| anything else | `apsh raw <pymobiledevice3 args>`; risky verbs need `--yes` |

`--json` before the command gives machine-readable output.

## Finishing: always hand the phone back

The user must be able to pick up the phone and use it normally the moment you stop.
At the end of every task, and before any long pause or when the user says wait:

```bash
apsh release   # stops the daemon, frees camera/mic, removes the virtual keyboard, verifies; all lines must say [ok]
```

Also leave the screen the way the user would expect: close dialogs or editors you opened, undo any
temporary change you made (volume, appearance, rotation, simulated location), and do not leave a
half-typed field. If something could not be restored, say exactly what.

## Rules

- **Never type the passcode or confirm Apple ID / App Store / purchase prompts.** Tell the user to do it on the phone (the App Store "double click to install" needs the physical side button).
- Do not change phone settings, install/uninstall apps, restart, shut down, erase, restore, or spoof GPS without the user's explicit OK for that action. Reversible tests (e.g. volume up then down) are fine only when asked.
- Screenshots contain private content. Do not read or display more of the screen than the task needs, delete captures you no longer need (the repo's `shots/` folder), and never paste on-screen personal data elsewhere.
- Before installing over an installed app, compare its name/icon/version with `apsh apps NAME`; an unsigned `.app` is rejected (sign a copy with `codesign` using the user's Apple Development identity + the app's embedded profile).
- `apsh location set` keeps running until Ctrl+C: always run `apsh location clear --yes` afterwards.

## Known quirks

- `apsh ui` returns labels but no coordinates and takes ~5 s; use `ocr`/`look --ocr` instead.
- System edge gestures have only been checked on an iPhone 17 Pro in portrait.
- If the UI looks stuck after a taps burst, `apsh settle` then `apsh look`.
