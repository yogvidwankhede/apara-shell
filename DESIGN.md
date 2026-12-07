# Design

## Input without a helper app

`pymobiledevice3` can talk to the CoreDevice HID services Xcode uses
(`com.apple.coredevice.hid.universalhidservice` and `...hid.indigo`). They give real touch,
multitouch, keyboard and hardware-button input, so no WebDriverAgent build or signing is needed.

## Two processes

- `apsh` is a standard-library client that starts quickly and talks JSON over a Unix socket.
- `iosd.py` holds the tunnel, the HID services and the video stream. Slow or rare operations
  (app lists, files, logs) call the `pymobiledevice3` CLI instead.

Only one daemon may run (a file lock enforces it): a second copy once orphaned a video stream.

## The shell

`apshell.py` runs on the Mac: a stock iPhone has no shell to attach to. It is a pure translation
layer (adb spellings and a two-root virtual filesystem onto the same commands), so it is unit
tested without a device.

## The video stream

The device only accepts HID input while a media stream is open. The library's VNC server is
used for that stream because it sends the keepalives the device requires and decodes frames,
which makes screenshots nearly free.

The same stream makes iOS keep the camera and microphone busy. It is therefore started on
demand and stopped after a short idle period.

## Gestures

Frames are scheduled against an absolute 120 Hz clock. Swipes use selectable velocity curves
(slow-fast-slow, ease-out without inertia, accelerating fling) with a slight arc. System edge
gestures use linear motion, because iOS reads a slow start at the edge as a press.

## Safety

Verbs that change or erase device state require `--yes`. `apsh release` stops everything and
checks that no mirroring session or virtual keyboard is left.
