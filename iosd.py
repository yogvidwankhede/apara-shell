#!/usr/bin/env python3
"""iosd: persistent daemon that keeps one iPhone connection open.

Keeps the USB tunnel, the HID touch stream, the virtual keyboard and the
service channels alive, so every gesture is just a few fire-and-forget reports
(~0.03 ms each). Gestures are paced on an absolute 120 Hz clock with easing,
slight arc and sub-pixel jitter so they look like a finger, not a script.

Protocol: newline-delimited JSON over a unix socket.
    -> {"cmd": "tap", "x": 600, "y": 1200}
    <- {"ok": true, "data": {...}}   or   {"ok": false, "error": "..."}
Run under the pymobiledevice3 venv. Normally started by the `apara` client.
"""
import asyncio
import contextlib
import json
import math
import os
import random
import fcntl
import signal
import socket
import sys
import time
from contextlib import AsyncExitStack
from pathlib import Path

from pymobiledevice3 import usbmux
from pymobiledevice3.remote import userspace_tunnel
from pymobiledevice3.remote.core_device.app_service import AppServiceService
from pymobiledevice3.remote.core_device.device_info import DeviceInfoService, select_display
from pymobiledevice3.remote.core_device.vnc_server import VncStreamServer
from pymobiledevice3.remote.core_device.hid_service import (
    UniversalHIDServiceService,
    ASCII_TO_HID,
    HID_BUTTON_STATE_DOWN,
    HID_BUTTON_STATE_UP,
    KEY_BACKSPACE,
    KEY_DOWN,
    KEY_ENTER,
    KEY_ESC,
    KEY_LEFT,
    KEY_LEFT_SHIFT,
    KEY_RIGHT,
    KEY_TAB,
    KEY_UP,
    IndigoHIDService,
    TouchscreenContact,
)
from pymobiledevice3.remote.core_device.pasteboard_service import PasteboardService
from pymobiledevice3.remote.core_device.screen_capture_service import ScreenCaptureService

HOME = Path(os.environ.get("IOS_HOME") or Path(__file__).resolve().parent)
RUN = HOME / "run"
SOCK = RUN / "iosd.sock"
LOG = RUN / "iosd.log"

FPS = 120.0
DT = 1.0 / FPS
NORM = 65535

BUTTONS = {  # name -> (usage_page, usage_code, hold_seconds)
    "home": (0x0C, 0x40, 0.05),
    "lock": (0x0C, 0x30, 0.05),
    "volume-up": (0x0C, 0xE9, 0.05),
    "volume-down": (0x0C, 0xEA, 0.05),
    "mute": (0x0C, 0xE2, 0.05),
    "siri": (0x0C, 0xCF, 1.0),
}
KEYS_ALIAS = {}
KEYS = {
    "backspace": KEY_BACKSPACE, "enter": KEY_ENTER, "escape": KEY_ESC, "tab": KEY_TAB,
    "left": KEY_LEFT, "right": KEY_RIGHT, "up": KEY_UP, "down": KEY_DOWN,
}


MODS = {"cmd": 0xE3, "command": 0xE3, "gui": 0xE3, "win": 0xE3, "ctrl": 0xE0, "control": 0xE0,
        "alt": 0xE2, "opt": 0xE2, "option": 0xE2, "shift": 0xE1,
        "rcmd": 0xE7, "rctrl": 0xE4, "ralt": 0xE6, "rshift": 0xE5}
NAMED = {"enter": 0x28, "return": 0x28, "esc": 0x29, "escape": 0x29, "backspace": 0x2A, "delete": 0x2A,
         "tab": 0x2B, "space": 0x2C, "capslock": 0x39, "forward-delete": 0x4C, "fdelete": 0x4C,
         "home": 0x4A, "end": 0x4D, "pageup": 0x4B, "pagedown": 0x4E,
         "right": 0x4F, "left": 0x50, "down": 0x51, "up": 0x52,
         **{f"f{i}": 0x3A + i - 1 for i in range(1, 13)}}


def chord_usages(spec):
    """'cmd+shift+4' -> [0xE3, 0xE1, 0x21]. Single printable chars use their unshifted key."""
    out = []
    for part in spec.lower().split("+") if spec != "+" else ["+"]:
        if part in MODS:
            out.append(MODS[part])
        elif part in NAMED:
            out.append(NAMED[part])
        elif len(part) == 1 and part in ASCII_TO_HID:
            u, shifted = ASCII_TO_HID[part]
            if shifted:
                out.append(MODS["shift"])
            out.append(u)
        elif len(part) == 1 and part.upper() in ASCII_TO_HID:
            out.append(ASCII_TO_HID[part.upper()][0])
        else:
            raise ValueError(f"unknown key {part!r} in {spec!r}")
    return out


def log(*a):
    with contextlib.suppress(Exception):
        with open(LOG, "a") as f:
            f.write(time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a) + "\n")


# ----------------------------------------------------------------- easing
def smootherstep(t):  # slow-fast-slow, zero velocity at both ends
    return t * t * t * (t * (6 * t - 15) + 10)


def ease_out(t):  # fast start, gentle stop (precise scroll, no inertia)
    return 1 - (1 - t) ** 3


def ease_in(t):  # accelerating, leaves the glass fast (fling => inertial scroll)
    return t ** 1.35


PROFILES = {"sine": lambda t: 0.5 - 0.5 * math.cos(math.pi * t), "smooth": smootherstep, "out": ease_out, "fling": ease_in, "linear": lambda t: t}


class Phone:
    def __init__(self):
        self.stack = AsyncExitStack()
        self.rsd = None
        self.hid = None
        self.indigo = None
        self.capture = None
        self.apps = None
        self.touch_id = None
        self.kb_id = None
        self.vnc = None
        self.vnc_task = None
        self.vnc_port = None
        self.frame_t = 0.0
        self.frames = 0
        self.W = self.H = 0
        self.scale = 3.0
        self.udid = None
        self.transport = "usb"
        self.lock = asyncio.Lock()  # one gesture at a time, like one hand
        self.stream_lock = asyncio.Lock()
        self.rng = random.Random()
        self.started = time.time()

    # ---------------------------------------------------------- lifecycle
    async def start(self, udid=None):
        mode = os.environ.get("IOS_TRANSPORT", "auto")  # usb | wifi | auto (USB if plugged in, else Wi-Fi)
        devs = await usbmux.list_devices()
        if udid:
            devs = [x for x in devs if x.matches_udid(udid)]
        usb = [x for x in devs if x.is_usb]
        if mode == "usb" and not usb:
            raise RuntimeError("no iPhone connected over USB (IOS_TRANSPORT=usb)")
        if not devs:
            raise RuntimeError("no iPhone found over USB or Wi-Fi")
        use_wifi = mode == "wifi" or (mode == "auto" and not usb)
        self.udid = (devs if use_wifi else usb)[0].serial
        self.transport = "wifi" if use_wifi else "usb"
        t = time.perf_counter()
        # Over Wi-Fi the tunnel goes through RemotePairing (same phone, no cable)
        # Without a cable usbmuxd offers the phone as a "Network" device, so the normal tunnel works over
        # Wi-Fi. If that fails (no network entry), fall back to RemotePairing when a record exists.
        try:
            self.rsd = await userspace_tunnel.establish_userspace_rsd(serial=self.udid)
        except Exception as first:
            if not use_wifi:
                raise
            log("wifi: normal tunnel failed:", repr(first)[:200], "- trying RemotePairing")
            self.rsd = await userspace_tunnel.establish_userspace_rsd(serial=self.udid, remotepairing=True)
        # The video stream is what opens the device's HID auth gate. The library's VNC server also
        # sends the RTCP keepalives (without them the device drops the stream after ~25 s and
        # touches go nowhere), decodes frames for fast screenshots, and serves a live mirror.
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.vnc_port = s.getsockname()[1]
        await self.start_stream()
        self.hid = await self.stack.enter_async_context(UniversalHIDServiceService(self.rsd))
        self.touch_id = await self.hid.active_touchscreen_service_id()
        self.indigo = await self.stack.enter_async_context(IndigoHIDService(self.rsd))
        self.capture = await self.stack.enter_async_context(ScreenCaptureService(self.rsd))
        self.apps = await self.stack.enter_async_context(AppServiceService(self.rsd))
        async with DeviceInfoService(self.rsd) as info:
            d = select_display(await info.get_display_info())
        self.W, self.H = int(d["nativeSize"][0]), int(d["nativeSize"][1])
        self.scale = float(d.get("pointScale") or 3)
        log(f"ready transport={self.transport} udid={self.udid} screen={self.W}x{self.H} in {time.perf_counter() - t:.2f}s")

    # ---------------------------------------------------------- the video stream (on demand)
    # While it runs, iOS treats the phone as being mirrored and holds the camera/microphone, so the
    # Camera app does not work. It is started only when a command needs it (touch, keys, fast
    # screenshots, recording) and stopped again after STREAM_IDLE seconds without commands.
    async def start_stream(self):
        self.vnc = VncStreamServer(self.rsd, bind="127.0.0.1", port=self.vnc_port)
        orig = self.vnc._broadcast_frame

        def tap_frame(*a, **k):
            self.frame_t = time.monotonic()
            self.frames += 1
            return orig(*a, **k)

        self.vnc._broadcast_frame = tap_frame
        self.vnc_task = asyncio.create_task(self.vnc.serve())
        for _ in range(100):  # up to 10 s for the first decoded frame
            if self.vnc._ready.is_set() or self.vnc_task.done():
                break
            await asyncio.sleep(0.1)
        if self.vnc_task.done():
            self.vnc_task.result()
            raise RuntimeError("video stream stopped during startup")
        await asyncio.sleep(0.3)  # let backboardd re-match HID surfaces against the stream
        log("stream started")

    async def stop_stream(self):
        task, self.vnc_task, self.vnc = self.vnc_task, None, None
        if task:
            task.cancel()  # the server's own cleanup releases the device media session
            with contextlib.suppress(BaseException):
                await task
            log("stream stopped (camera/mic released)")

    async def ensure_stream(self):
        async with self.stream_lock:
            if self.vnc_task is None or self.vnc_task.done():
                await self.start_stream()

    async def close(self):
        await self.stop_stream()
        with contextlib.suppress(BaseException):
            await self.stack.aclose()

    # ---------------------------------------------------------- coords
    def norm(self, x, y, unit="px"):
        """Convert (x, y) in px / pt / norm to 0..65535."""
        if unit == "norm":
            nx, ny = x, y
        elif unit == "frac":  # 0..1 of the screen
            nx, ny = x * NORM, y * NORM
        else:
            scale = self.scale if unit == "pt" else 1.0
            nx, ny = x * scale / self.W * NORM, y * scale / self.H * NORM
        return int(min(NORM, max(0, round(nx)))), int(min(NORM, max(0, round(ny))))

    def px_jitter(self, amount=1.2):
        """Tiny random offset in normalised units (a finger is never exact)."""
        return (self.rng.uniform(-amount, amount) / self.W * NORM,
                self.rng.uniform(-amount, amount) / self.H * NORM)

    # ---------------------------------------------------------- touch core
    async def _send(self, contacts):
        await self.hid.send_multitouch(contacts, self.touch_id)

    async def _paced(self, duration, frame_fn, hold_last=True):
        """Run frame_fn(progress 0..1) at 120 Hz against an absolute clock."""
        loop = asyncio.get_running_loop()
        n = max(1, int(round(duration * FPS)))
        t0 = loop.time()
        for i in range(1, n + 1):
            target = t0 + i * (duration / n)
            delay = target - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            await frame_fn(i / n)

    async def gesture(self, path_fn, duration, fingers=1):
        """path_fn(p) -> list of (nx, ny) per finger for progress p in 0..1."""
        start = path_fn(0.0)
        await self._send([TouchscreenContact(i, int(x), int(y)) for i, (x, y) in enumerate(start)])

        async def frame(p):
            pts = path_fn(p)
            await self._send([TouchscreenContact(i, int(x), int(y)) for i, (x, y) in enumerate(pts)])

        await self._paced(duration, frame)
        end = path_fn(1.0)
        await self._send([TouchscreenContact(i, int(x), int(y), False) for i, (x, y) in enumerate(end)])

    # ---------------------------------------------------------- gestures
    async def tap(self, x, y, unit="px", hold=None, human=True, count=1, gap=0.09):
        for k in range(count):
            nx, ny = self.norm(x, y, unit)
            h = hold if hold is not None else self.rng.uniform(0.045, 0.085)
            jx, jy = self.px_jitter(1.5) if human else (0, 0)
            bx, by = nx + jx, ny + jy
            mx, my = self.px_jitter(0.6) if human else (0, 0)

            def path(p, bx=bx, by=by, mx=mx, my=my):
                return [(bx + mx * p, by + my * p)]

            await self.gesture(path, h)
            if k + 1 < count:
                await asyncio.sleep(gap)

    async def long_press(self, x, y, unit="px", duration=0.9, human=True):
        nx, ny = self.norm(x, y, unit)

        def path(p):
            if not human:
                return [(nx, ny)]
            # sub-pixel tremor so the OS sees a live finger, not a frozen one
            a = 0.35 / self.W * NORM
            return [(nx + a * math.sin(p * 40), ny + a * math.cos(p * 37))]

        await self.gesture(path, duration)

    async def swipe(self, x1, y1, x2, y2, unit="px", duration=None, profile="smooth", human=True):
        a, b = self.norm(x1, y1, unit), self.norm(x2, y2, unit)
        dx, dy = b[0] - a[0], b[1] - a[1]
        dist_px = math.hypot(dx / NORM * self.W, dy / NORM * self.H)
        if duration is None:
            duration = {"fling": 0.14, "out": 0.30}.get(profile, min(0.9, 0.22 + dist_px / 2600))
        ease = PROFILES[profile]
        # a human swipe bends a little; arc is perpendicular to the motion
        bend = (self.rng.uniform(-0.025, 0.025) * math.hypot(dx, dy)) if human else 0
        length = math.hypot(dx, dy) or 1
        px_, py_ = -dy / length, dx / length

        def path(p):
            e = ease(p)
            arc = math.sin(math.pi * e) * bend
            return [(a[0] + dx * e + px_ * arc, a[1] + dy * e + py_ * arc)]

        await self.gesture(path, duration)

    async def scroll(self, direction, amount=0.45, x=0.5, y=0.55, duration=None, momentum=False):
        """Scroll the *content* in `direction` (down = see what is below).
        amount is a fraction of screen height (or width for left/right)."""
        sign = {"down": (0, -1), "up": (0, 1), "right": (-1, 0), "left": (1, 0)}[direction]
        frac_x, frac_y = x, y
        span = amount * (0.5 if sign[0] else 1.0)
        x1 = frac_x - sign[0] * span / 2
        y1 = frac_y - sign[1] * span / 2
        x2 = frac_x + sign[0] * span / 2
        y2 = frac_y + sign[1] * span / 2
        await self.swipe(x1, y1, x2, y2, unit="frac", profile="fling" if momentum else "out",
                         duration=duration)

    async def drag(self, x1, y1, x2, y2, unit="px", duration=0.7, hold_start=0.15):
        """Press, hold briefly (to pick things up), then move: reorder icons, sliders."""
        a, b = self.norm(x1, y1, unit), self.norm(x2, y2, unit)

        def path(p):
            return [(a[0], a[1])] if p < 0.0 else [(a[0] + (b[0] - a[0]) * smootherstep(p),
                                                    a[1] + (b[1] - a[1]) * smootherstep(p))]

        await self._send([TouchscreenContact(0, int(a[0]), int(a[1]))])
        await asyncio.sleep(hold_start)
        await self._paced(duration, lambda p: self._send(
            [TouchscreenContact(0, *map(int, path(p)[0]))]))
        await self._send([TouchscreenContact(0, int(b[0]), int(b[1]), False)])

    async def pinch(self, x, y, start=0.12, end=0.32, duration=0.6, unit="frac", angle=0.0):
        """Two fingers move apart (zoom in, end>start) or together (zoom out). start/end are
        finger separation as a fraction of screen width."""
        cx, cy = self.norm(x, y, unit)
        ca, sa = math.cos(angle), math.sin(angle)

        def path(p):
            e = smootherstep(p)
            half = (start + (end - start) * e) / 2 * NORM
            ox, oy = half * ca, half * sa * (self.W / self.H)
            return [(cx - ox, cy - oy), (cx + ox, cy + oy)]

        await self.gesture(path, duration, fingers=2)

    # ---------------------------------------------------------- gestures by name
    async def system_gesture(self, name):
        W, H = self.W, self.H
        if name == "home":
            await self.swipe(0.5, 0.996, 0.5, 0.55, unit="frac", profile="fling", duration=0.16, human=False)
        elif name == "switcher":
            await self.swipe(0.5, 0.996, 0.5, 0.62, unit="frac", profile="out", duration=0.5, human=False)
            await asyncio.sleep(0.35)
        elif name == "notifications":
            await self.swipe(0.30, 0.004, 0.30, 0.55, unit="frac", profile="linear", duration=0.35, human=False)
        elif name == "control-center":
            await self.swipe(0.85, 0.004, 0.85, 0.50, unit="frac", profile="out", duration=0.30, human=False)
        elif name == "back":
            await self.swipe(0.008, 0.55, 0.60, 0.55, unit="frac", profile="linear", duration=0.30, human=False)
        elif name == "spotlight":
            await self.swipe(0.5, 0.35, 0.5, 0.70, unit="frac", profile="linear", duration=0.35, human=False)
        else:
            raise ValueError(f"unknown gesture {name!r}")

    # ---------------------------------------------------------- buttons / keys
    async def button(self, name, hold=None, raw=None):
        """name: home|lock|volume-up|volume-down|mute|siri, chords with '+', e.g. volume-up+lock.
        raw: (usage_page, usage_code) for any other HID consumer/button usage."""
        if raw:
            specs = [(int(raw[0]), int(raw[1]), 0.05)]
        else:
            specs = [BUTTONS[n] for n in name.split("+")]
        for page, code, _ in specs:
            await self.indigo.send_button(page, code, HID_BUTTON_STATE_DOWN)
        await asyncio.sleep(hold if hold is not None else max(h for _, _, h in specs))
        for page, code, _ in reversed(specs):
            await self.indigo.send_button(page, code, HID_BUTTON_STATE_UP)

    async def _kb(self):
        if self.kb_id is None:
            self.kb_id = await self.hid.create_keyboard_service()
        return self.kb_id

    async def type_text(self, text, cps=28.0, human=True):
        if any(ch not in ASCII_TO_HID for ch in text):
            return await self.paste_text(text)
        kb = await self._kb()
        for ch in text:
            usage, shift = ASCII_TO_HID[ch]
            per = 1.0 / cps
            if shift:
                await self.hid.send_keyboard(kb, (KEY_LEFT_SHIFT,))
                await asyncio.sleep(0.02)
            await self.hid.send_keyboard(kb, (KEY_LEFT_SHIFT, usage) if shift else (usage,))
            await asyncio.sleep(per * 0.45)
            await self.hid.send_keyboard(kb, ())
            await asyncio.sleep(per * 0.55 * (self.rng.uniform(0.6, 1.5) if human else 1))
        return {"mode": "keys", "chars": len(text)}

    async def paste_text(self, text):
        """Unicode / emoji: put it on the device clipboard, press Cmd+V, restore the clipboard."""
        old = await self.clip_get()
        await self.clip_set(text)
        await asyncio.sleep(0.15)
        await self.key("cmd+v")
        await asyncio.sleep(0.25)
        if old is not None:
            await self.clip_set(old)
        return {"mode": "paste", "chars": len(text)}

    async def key(self, spec, count=1, hold=0.04):
        kb = await self._kb()
        usages = chord_usages(KEYS_ALIAS.get(spec, spec))
        for _ in range(count):
            # modifiers first, in their own report, so iOS registers them before the key
            mods = [u for u in usages if u >= 0xE0]
            if mods:
                await self.hid.send_keyboard(kb, mods)
                await asyncio.sleep(0.03)
            await self.hid.send_keyboard(kb, usages)
            await asyncio.sleep(hold)
            await self.hid.send_keyboard(kb, mods)
            await asyncio.sleep(0.02)
            await self.hid.send_keyboard(kb, ())
            await asyncio.sleep(0.02)

    # ---------------------------------------------------------- clipboard
    async def clip_get(self):
        async with PasteboardService(self.rsd) as pb:
            return await pb.get_text()

    async def clip_set(self, text):
        async with PasteboardService(self.rsd) as pb:
            await pb.set_text(text)

    # ---------------------------------------------------------- screen recording
    async def record_start(self, path, fps=30, scale=0.5):
        if getattr(self, "rec", None):
            raise RuntimeError("already recording; run `apara record stop`")
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        w, h = self.vnc._fb_width, self.vnc._fb_height
        ow, oh = max(2, int(w * scale) // 2 * 2), max(2, int(h * scale) // 2 * 2)
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{ow}x{oh}",
            "-use_wallclock_as_timestamps", "1", "-i", "-", "-vf", f"fps={fps}", "-c:v", "libx264",
            "-preset", "veryfast", "-pix_fmt", "yuv420p", str(path),
            stdin=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        self.rec = {"proc": proc, "path": str(path), "size": (ow, oh), "frames": 0, "t0": time.time(),
                    "last_n": -1, "stop": False}

        async def pump():
            from PIL import Image
            r = self.rec
            try:
                while not r["stop"]:
                    n = self.frames
                    # re-send the latest frame at `fps` so a static screen still advances in the video
                    bgra = self.vnc._latest_frame
                    fw, fh = self.vnc._fb_width, self.vnc._fb_height
                    if bgra is not None:
                        def enc():
                            im = Image.frombuffer("RGBA", (fw, fh), bgra, "raw", "BGRA", 0, 1).convert("RGB")
                            return im.resize(r["size"], Image.BILINEAR).tobytes()
                        r["proc"].stdin.write(await asyncio.to_thread(enc))
                        await r["proc"].stdin.drain()
                        r["frames"] += 1
                    await asyncio.sleep(max(0, 1 / fps - 0.012))
            except (BrokenPipeError, ConnectionResetError):
                pass

        self.rec["task"] = asyncio.create_task(pump())
        return {"recording": str(path), "size": [ow, oh], "fps": fps}

    async def record_stop(self):
        r = getattr(self, "rec", None)
        if not r:
            raise RuntimeError("not recording")
        r["stop"] = True
        await r["task"]
        r["proc"].stdin.close()
        _, err = await r["proc"].communicate()
        self.rec = None
        if r["proc"].returncode:
            raise RuntimeError(err.decode().strip()[-300:])
        return {"path": r["path"], "frames": r["frames"], "seconds": round(time.time() - r["t0"], 1),
                "bytes": Path(r["path"]).stat().st_size}

    # ---------------------------------------------------------- screen / apps
    async def screenshot(self, path, fast=True, width=None, fresh=False, quality=80):
        """fast: newest decoded frame from the live stream (~15 ms, lossy HEVC).
        hires: the device's own capture service (lossless PNG, ~0.2-0.9 s)."""
        t = time.perf_counter()
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not fast or self.vnc is None or getattr(self.vnc, "_latest_frame", None) is None:
            r = await self.capture.capture_screenshot()
            path.write_bytes(r["image"])
            return {"path": str(path), "bytes": len(r["image"]), "source": "capture-service",
                    "ms": round((time.perf_counter() - t) * 1000)}
        if fresh:  # wait for a frame newer than now (a static screen sends none, so time out)
            start = time.monotonic()
            while self.frame_t < start and time.monotonic() - start < 0.4:
                await asyncio.sleep(0.004)
        bgra, w, h = self.vnc._latest_frame, self.vnc._fb_width, self.vnc._fb_height
        age = round((time.monotonic() - self.frame_t) * 1000)

        def encode():
            from PIL import Image
            im = Image.frombuffer("RGBA", (w, h), bgra, "raw", "BGRA", 0, 1).convert("RGB")
            if width and max(w, h) > width:
                k = width / max(w, h)
                im = im.resize((max(1, round(w * k)), max(1, round(h * k))), Image.BILINEAR)
            if path.suffix.lower() in (".jpg", ".jpeg"):
                im.save(path, "JPEG", quality=quality)
            else:
                im.save(path, "PNG", compress_level=1)
            return im.size

        size = await asyncio.to_thread(encode)
        return {"path": str(path), "bytes": path.stat().st_size, "size": list(size), "source": "live-stream",
                "frame_age_ms": age, "ms": round((time.perf_counter() - t) * 1000)}

    async def launch(self, bundle, args=None, kill_existing=True):
        r = await self.apps.launch_application(bundle, args or [], kill_existing)
        return r

    async def ps(self):
        return await self.apps.list_processes()

    async def kill(self, pid, sig=9):
        return await self.apps.send_signal_to_process(int(pid), int(sig))


# ----------------------------------------------------------------- server
NEEDS_STREAM = {"tap", "long-press", "swipe", "scroll", "drag", "pinch", "gesture", "type", "key", "settle",
                "record-start"}


async def dispatch(ph: Phone, req: dict):
    c = req["cmd"]
    u = req.get("unit", "px")
    h = req.get("human", True)
    if c == "ping":
        return {"udid": ph.udid, "screen": [ph.W, ph.H], "uptime_s": round(time.time() - ph.started, 1),
                "vnc_port": ph.vnc_port, "frames": ph.frames, "transport": ph.transport}
    if c == "size":
        return {"width_px": ph.W, "height_px": ph.H, "width_pt": round(ph.W / ph.scale), "height_pt": round(ph.H / ph.scale)}
    if c == "quit":
        return {}
    if c in NEEDS_STREAM or (c == "screenshot" and req.get("fast", True)):
        await ph.ensure_stream()
    if c == "settle":  # wait until the screen stops changing (animations done)
        quiet, limit = float(req.get("quiet", 0.3)), float(req.get("timeout", 3.0))
        start = time.monotonic()
        while time.monotonic() - start < limit:
            if time.monotonic() - ph.frame_t >= quiet:
                break
            await asyncio.sleep(0.02)
        return {"waited_ms": round((time.monotonic() - start) * 1000), "settled": time.monotonic() - ph.frame_t >= quiet}
    if c == "sleep":
        await asyncio.sleep(float(req["seconds"]))
        return {}
    if c == "batch":
        out = []
        for op in req["ops"]:
            out.append(await dispatch(ph, op))
        return out
    async with ph.lock:
        if c == "tap":
            await ph.tap(req["x"], req["y"], u, req.get("hold"), h, req.get("count", 1))
        elif c == "long-press":
            await ph.long_press(req["x"], req["y"], u, req.get("duration", 0.9), h)
        elif c == "swipe":
            await ph.swipe(req["x1"], req["y1"], req["x2"], req["y2"], u, req.get("duration"),
                           req.get("profile", "smooth"), h)
        elif c == "scroll":
            await ph.scroll(req["direction"], req.get("amount", 0.45), req.get("x", 0.5),
                            req.get("y", 0.55), req.get("duration"), req.get("momentum", False))
        elif c == "drag":
            await ph.drag(req["x1"], req["y1"], req["x2"], req["y2"], u, req.get("duration", 0.7),
                          req.get("hold", 0.15))
        elif c == "pinch":
            await ph.pinch(req.get("x", 0.5), req.get("y", 0.5), req.get("start", 0.12),
                           req.get("end", 0.32), req.get("duration", 0.6), u if u != "px" else "frac")
        elif c == "gesture":
            await ph.system_gesture(req["name"])
        elif c == "button":
            await ph.button(req.get("name", ""), req.get("hold"), req.get("raw"))
        elif c == "type":
            return await ph.type_text(req["text"], req.get("cps", 28.0), h)
        elif c == "key":
            await ph.key(req["name"], req.get("count", 1), req.get("hold", 0.04))
        elif c == "clip-get":
            return {"text": await ph.clip_get()}
        elif c == "clip-set":
            await ph.clip_set(req["text"])
        elif c == "record-start":
            return await ph.record_start(req["path"], req.get("fps", 30), req.get("scale", 0.5))
        elif c == "record-stop":
            return await ph.record_stop()
        elif c == "screenshot":
            return await ph.screenshot(req["path"], req.get("fast", True), req.get("width"),
                                       req.get("fresh", False), req.get("quality", 80))
        elif c == "launch":
            return await ph.launch(req["bundle"], req.get("args"), req.get("kill_existing", True))
        elif c == "ps":
            return await ph.ps()
        elif c == "kill":
            return await ph.kill(req["pid"], req.get("signal", 9))
        else:
            raise ValueError(f"unknown command {c!r}")
    return {}


FATAL = (ConnectionError, BrokenPipeError, EOFError)


IDLE_LIMIT = float(os.environ.get("IOS_IDLE_TIMEOUT", "300"))  # seconds with no commands, then exit (0 = never)
STREAM_IDLE = float(os.environ.get("IOS_STREAM_IDLE", "20"))  # seconds with no commands, then release the camera
LAST_ACTIVITY = time.monotonic()


async def idle_watch(ph: "Phone", stop: asyncio.Event):
    """Release the phone (video stream, HID) when nobody has used it for a while, so it never
    holds the camera / media hardware indefinitely. The `ios` client restarts the daemon on demand."""
    while not stop.is_set():
        await asyncio.sleep(1.0)
        busy = getattr(ph, "rec", None) is not None  # never stop in the middle of a recording
        idle = time.monotonic() - LAST_ACTIVITY
        if not busy and ph.vnc_task is not None and idle > STREAM_IDLE and not ph.lock.locked():
            async with ph.stream_lock:
                await ph.stop_stream()
        if IDLE_LIMIT > 0 and not busy and idle > IDLE_LIMIT:
            log(f"idle for {IDLE_LIMIT:.0f}s: shutting down to release the phone")
            stop.set()


async def serve(ph: Phone, stop: asyncio.Event):
    async def handle(reader, writer):
        try:
            global LAST_ACTIVITY
            while line := await reader.readline():
                LAST_ACTIVITY = time.monotonic()
                t = time.perf_counter()
                try:
                    req = json.loads(line)
                    data = await dispatch(ph, req)
                    resp = {"ok": True, "data": data, "ms": round((time.perf_counter() - t) * 1000, 1)}
                except Exception as e:  # noqa: BLE001
                    log("error", repr(e))
                    resp = {"ok": False, "error": f"{type(e).__name__}: {e}"}
                    if isinstance(e, FATAL):
                        stop.set()
                writer.write((json.dumps(resp, default=str) + "\n").encode())
                await writer.drain()
                if req.get("cmd") == "quit":
                    stop.set()
        finally:
            writer.close()

    RUN.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileNotFoundError):
        SOCK.unlink()
    server = await asyncio.start_unix_server(handle, path=str(SOCK))
    watcher = asyncio.create_task(idle_watch(ph, stop))
    os.chmod(SOCK, 0o600)
    async with server:
        await stop.wait()


async def main():
    RUN.mkdir(parents=True, exist_ok=True)
    # one daemon only: a second copy would orphan a video stream that keeps the camera busy
    lock_fd = os.open(RUN / "iosd.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("another iosd is already running; exiting")
        return
    udid = os.environ.get("IOS_UDID")
    ph = Phone()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for s in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(s, stop.set)
    try:
        await ph.start(udid)
        for s_ in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(s_, stop.set)
        (RUN / "iosd.pid").write_text(str(os.getpid()))
        await serve(ph, stop)
    except Exception as e:  # noqa: BLE001
        log("startup/serve failed", repr(e))
        (RUN / "iosd.error").write_text(f"{type(e).__name__}: {e}")
        raise
    finally:
        await ph.close()
        for f in (SOCK, RUN / "iosd.pid"):
            with contextlib.suppress(FileNotFoundError):
                f.unlink()


if __name__ == "__main__":
    asyncio.run(main())
