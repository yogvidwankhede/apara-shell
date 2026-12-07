# Coverage

Tested on an iPhone 17 Pro, iOS 27.3, from macOS.

**Verified**: run on the device and the effect confirmed. **Ran**: succeeded, effect not
independently confirmed. **Not run**: implemented, never exercised.

| Area | Commands | Status |
|---|---|---|
| Tap, double tap, batches | `tap`, `do` | Verified |
| Scroll, swipe, long press, drag, pinch | `scroll`, `swipe`, `long-press`, `drag`, `pinch` | Verified |
| System gestures | `gesture home/back/notifications/control-center/spotlight` | Verified |
| App switcher gesture | `gesture switcher` | Not run |
| Text, unicode, key chords | `type`, `key` | Verified |
| Buttons | `home`, `lock`, `volume-up/down`, `siri`, `volume-up+lock` | Verified |
| Mute button | `button mute` | Ran |
| Screenshots, recording | `screenshot`, `screenshot --hires`, `record` | Verified |
| Live mirror | `view` | Verified (VNC handshake only; viewer window not opened) |
| OCR and tap by text | `ocr`, `tap-text`, `wait-text`, `look` | Verified (it can miss text on some button styles) |
| Accessibility labels | `ui` | Verified (labels only) |
| Apps | `apps`, `launch`, `kill`, `ps`, `uninstall`, `install`, `open` | Verified (`install` needs a signed app) |
| Files | `ls`, `pull`, `push` | Verified (media folder) |
| Logs, crashes, info, battery | `logs`, `crashes`, `info`, `battery` | Verified |
| Clipboard, appearance | `clipboard`, `appearance` | Verified |
| Rotation | `rotate` | Ran |
| Network capture, CPU stats | `net`, `perf sysmon` | Verified |
| Simulated location | `location set/clear` | Ran (not checked inside a maps app) |
| Wi-Fi without a cable | `daemon start --wifi` | Verified |
| Interactive shell, one-off and piped use | `shell` | Verified (history file and `screenrecord`, `pm install` spellings not exercised) |
| adb-style commands | `input`, `pm list`, `am`, `getprop`, `wm`, `dumpsys`, `screencap` | Verified; unit-tested translation |
| Shell file commands | `cd`, `ls`, `cat`, `push`, `rm` | Verified in `/media`; `ls` verified in an app container |
| Releasing the phone | `release` | Verified |
| Power off, restart, erase, restore, backup, profile changes | `power`, `backup`, `profiles` | Not run (destructive or disruptive) |

## Not possible over this link

Face ID or Touch ID, entering the passcode (deliberately not automated), the App Store's
side-button confirmation, the camera sensor, calls and SMS.
