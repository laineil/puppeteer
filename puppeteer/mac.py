"""macOS backend: list windows, listen to input, send clicks, capture and arrange windows.

The app, or the terminal when run from source, needs these in System Settings, Privacy & Security:
Accessibility (send clicks, arrange windows), Input Monitoring (read actions in the main
window) and Screen Recording (capture).
"""
from __future__ import annotations

import os
import platform
import subprocess
import tempfile
import threading
import time
from typing import Callable, List, Optional

from Foundation import NSBundle, NSProcessInfo

from .app import BUNDLE

# Must be set before AppKit loads: marks this as a background tool so no Python icon shows in the Dock.
# The installed app has an icon of its own and does show it.
_info = NSBundle.mainBundle().infoDictionary()
if _info is not None and not BUNDLE:
    _info["LSUIElement"] = "1"

import AppKit
import ApplicationServices as AX
import numpy as np
import Quartz as Q

from . import vision, window
from .engine import Blocked
from .i18n import T, reason
from .model import Win
from .native import RECIPES, Poster

MAGIC = 0x4D50494C                      # marks our own events so the listener skips them and never loops
MIN_W, MIN_H = 200, 200

_DOWN = (Q.kCGEventLeftMouseDown, Q.kCGEventRightMouseDown)
_UP = (Q.kCGEventLeftMouseUp, Q.kCGEventRightMouseUp)
_DRAG = (Q.kCGEventLeftMouseDragged, Q.kCGEventRightMouseDragged)
_BTN = (Q.kCGMouseButtonLeft, Q.kCGMouseButtonRight)


KEYCHAIN = "Puppeteer AI"


class MacBackend:
    demo = False
    settle = 0.6                                        # seconds without a change before a resized window counts as done
    recipes = RECIPES

    def __init__(self):
        AppKit.NSApplication.sharedApplication().setActivationPolicy_(
            AppKit.NSApplicationActivationPolicyRegular if BUNDLE else AppKit.NSApplicationActivationPolicyAccessory)
        self.recipe = RECIPES[0]
        self._bg = Poster(MAGIC)
        # This tool has no window, so macOS could treat it as idle and slow it down, delaying clicks. Declare that it is busy.
        self._awake = NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
            Q.NSActivityUserInitiatedAllowingIdleSystemSleep | Q.NSActivityLatencyCritical, "Puppeteer")
        self._hold = None
        self._fast = True
        self._seen, self._far, self._far_lock = set(), (-9.0, set(), []), threading.Lock()
        self._docked: List[Win] = []                    # known windows that are minimized or hidden
        self._src = Q.CGEventSourceCreate(Q.kCGEventSourceStateHIDSystemState)
        self._tap = None
        self._me = os.getpid()

    def keep_awake(self, on: bool) -> None:
        """Hold off idle sleep of the Mac and its display while something is scheduled."""
        info = NSProcessInfo.processInfo()
        if on and self._hold is None:
            self._hold = info.beginActivityWithOptions_reason_(
                Q.NSActivityIdleDisplaySleepDisabled | Q.NSActivityIdleSystemSleepDisabled, "Puppeteer schedule")
        elif not on and self._hold is not None:
            info.endActivity_(self._hold)
            self._hold = None

    # ---------- permissions ----------
    def permissions(self) -> dict:
        return {"accessibility": bool(AX.AXIsProcessTrusted()),
                "input": self._tap is not None,
                "screen": bool(Q.CGPreflightScreenCaptureAccess())}

    def about(self) -> str:
        return T("log.about", ver=platform.mac_ver()[0] or "?", list=self._bg.describe())

    def request_permissions(self) -> None:
        AX.AXIsProcessTrustedWithOptions({"AXTrustedCheckOptionPrompt": True})
        Q.CGRequestListenEventAccess()
        Q.CGRequestScreenCaptureAccess()

    # ---------- windows ----------
    def list_windows(self) -> List[Win]:
        """Windows on this desktop from front to back, then known ones that are on another desktop.

        macOS leaves windows out of the first list as soon as the person switches to another desktop or a
        full-screen app. Jobs must go on then, so every window seen once is looked up in the full list.
        """
        out = [w for w in map(self._window, self._info(Q.kCGWindowListOptionOnScreenOnly)) if w]
        here = {w.id for w in out if not w.own}
        with self._far_lock:
            self._seen |= here
            lost = self._seen - here
            if not lost:
                self._docked = []
                return out
            when, asked, far = self._far
            if time.monotonic() - when > 1.5 or lost - asked:
                every = {int(d["kCGWindowNumber"]): d for d in self._info(Q.kCGWindowListOptionAll)}
                self._seen &= here | set(every)         # closed for good
                gone = [w for w in (self._window(every[i], True) for i in lost if i in every) if w]
                docked = {w.id for w in gone if self._parked(w)}
                far, self._docked = [w for w in gone if w.id not in docked], [w for w in gone if w.id in docked]
                self._far = (time.monotonic(), lost, far)
            return out + [w for w in far if w.id in lost]

    @staticmethod
    def _info(which: int):
        return Q.CGWindowListCopyWindowInfo(which | Q.kCGWindowListExcludeDesktopElements, Q.kCGNullWindowID) or []

    def _window(self, d, away: bool = False) -> Optional[Win]:
        if d.get("kCGWindowLayer", 1) != 0 or d.get("kCGWindowAlpha", 1) == 0:
            return None
        b = d["kCGWindowBounds"]
        pid = int(d["kCGWindowOwnerPID"])
        own = pid == self._me                           # a click on the panel must not count as a click on the window behind it
        if not own and (b["Width"] < MIN_W or b["Height"] < MIN_H):
            return None
        return Win(int(d["kCGWindowNumber"]), pid, d.get("kCGWindowOwnerName") and str(d["kCGWindowOwnerName"]) or T("name.unknown_app"),
                   str(d.get("kCGWindowName") or ""), float(b["X"]), float(b["Y"]), float(b["Width"]), float(b["Height"]), away, own)

    def _parked(self, win: Win) -> bool:
        """Hidden or minimized to the Dock. Such windows do not draw, so they do not count as being on another desktop."""
        try:
            ra = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(win.pid)
            if ra is not None and ra.isHidden():
                return True
            app = AX.AXUIElementCreateApplication(win.pid)
            w = self._ax_window(app, win)               # lists this desktop and the Dock only
            if w is None:
                return self._in_dock(app, win) is not None
            err, small = AX.AXUIElementCopyAttributeValue(w, "AXMinimized", None)
            return not err and bool(small)
        except Exception:
            return False

    def docked(self) -> List[Win]:
        """Minimized and hidden windows, as of the last look at the windows."""
        with self._far_lock:
            return list(self._docked)

    def park(self, win: Win) -> bool:
        """Minimize a window to the Dock. Windows on another desktop cannot be reached."""
        w = self._ax_window(AX.AXUIElementCreateApplication(win.pid), win)
        if w is None:
            return False
        AX.AXUIElementSetAttributeValue(w, "AXMinimized", True)
        with self._far_lock:
            self._far = (-9.0, set(), [])
        return True

    def _find_docked(self) -> None:
        """Windows that were minimized before this program started were never on screen, so look for them once."""
        found = set()
        for d in self._info(Q.kCGWindowListOptionAll):
            w = self._window(d, True)
            ra = w and not w.own and AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(w.pid)
            if not ra or ra.activationPolicy() != AppKit.NSApplicationActivationPolicyRegular or w.id in self._seen:
                continue
            ax = self._ax_window(AX.AXUIElementCreateApplication(w.pid), w)
            if ax is not None:
                err, small = AX.AXUIElementCopyAttributeValue(ax, "AXMinimized", None)
                if not err and small:
                    found.add(w.id)
        with self._far_lock:
            self._seen |= found

    def reopen(self, win: Win) -> bool:
        """Show a window again that was hidden or minimized to the Dock. False means that it was closed."""
        ra = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(win.pid)
        if ra is None or not any(int(d["kCGWindowNumber"]) == win.id for d in self._info(Q.kCGWindowListOptionAll)):
            return False
        if ra.isHidden():
            ra.unhide()
        app = AX.AXUIElementCreateApplication(win.pid)
        w = self._ax_window(app, win) or self._in_dock(app, win)
        if w is not None:
            AX.AXUIElementSetAttributeValue(w, "AXMinimized", False)
        with self._far_lock:
            self._far = (-9.0, set(), [])               # look again at once
        return True

    @staticmethod
    def _in_dock(app, win: Win):
        """The minimized window with this title, in case its position no longer matches."""
        err, wins = AX.AXUIElementCopyAttributeValue(app, "AXWindows", None)
        for w in [] if err or not wins else wins:
            e1, small = AX.AXUIElementCopyAttributeValue(w, "AXMinimized", None)
            e2, title = AX.AXUIElementCopyAttributeValue(w, "AXTitle", None)
            if not e1 and small and not e2 and win.title and str(title) == win.title:
                return w
        return None

    def _ax_window(self, app, win: Win):
        """The Accessibility API has no window numbers, so match by position and size."""
        err, wins = AX.AXUIElementCopyAttributeValue(app, "AXWindows", None)
        if err or not wins:
            return None
        best, best_d = None, 1e9
        for w in wins:
            e1, p = AX.AXUIElementCopyAttributeValue(w, "AXPosition", None)
            e2, s = AX.AXUIElementCopyAttributeValue(w, "AXSize", None)
            if e1 or e2:
                continue
            ok1, pt = AX.AXValueGetValue(p, AX.kAXValueCGPointType, None)
            ok2, sz = AX.AXValueGetValue(s, AX.kAXValueCGSizeType, None)
            if not (ok1 and ok2):
                continue
            d = abs(pt.x - win.x) + abs(pt.y - win.y) + abs(sz.width - win.w) + abs(sz.height - win.h)
            if d < best_d:
                best, best_d = w, d
        return best if best_d < 12 else None

    def focus(self, win: Win) -> None:
        app = AX.AXUIElementCreateApplication(win.pid)
        w = self._ax_window(app, win)
        if w is not None:
            AX.AXUIElementPerformAction(w, "AXRaise")
        AX.AXUIElementSetAttributeValue(app, "AXFrontmost", True)
        ra = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(win.pid)
        if ra is not None:
            ra.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
        end = time.monotonic() + 0.6
        while time.monotonic() < end:
            wins = self.list_windows()
            if wins and wins[0].id == win.id:
                time.sleep(0.05)        # an app needs a moment after coming to the front before it takes clicks
                return
            time.sleep(0.02)
        # No error here: before a click is sent, the spot is checked against the target window once more

    def place(self, win: Win, x: float, y: float, w: float, h: float) -> bool:
        if win.own:
            return window.move(x, y, w, h)
        app = AX.AXUIElementCreateApplication(win.pid)
        ax = self._ax_window(app, win)
        if ax is None:
            return False
        pos = AX.AXValueCreate(AX.kAXValueCGPointType, Q.CGPointMake(x, y))
        size = AX.AXValueCreate(AX.kAXValueCGSizeType, Q.CGSizeMake(w, h))
        AX.AXUIElementSetAttributeValue(ax, "AXSize", size)
        err = AX.AXUIElementSetAttributeValue(ax, "AXPosition", pos)
        AX.AXUIElementSetAttributeValue(ax, "AXSize", size)   # set again after the move, in case the screen edge limited it
        AX.AXUIElementPerformAction(ax, "AXRaise")
        return err == 0

    def send_back(self, win: Win, idle: bool = False) -> None:
        """Put the panel behind all other windows. With idle only while Puppeteer is not the app in use."""
        if win.own:
            window.back(idle)

    def screen_area(self):
        """Usable area of the main screen, without the menu bar and Dock."""
        try:
            s = AppKit.NSScreen.screens()[0]
            full, use = s.frame(), s.visibleFrame()     # origin is bottom left, convert to top left
            return (use.origin.x, full.size.height - use.origin.y - use.size.height,
                    use.size.width, use.size.height)
        except (AttributeError, IndexError):
            b = Q.CGDisplayBounds(Q.CGMainDisplayID())
            return b.origin.x, b.origin.y + 38, b.size.width, b.size.height - 38 - 80

    # ---------- App Nap ----------
    @staticmethod
    def bundles(pids) -> set:
        apps = (AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(p) for p in set(pids))
        return {str(a.bundleIdentifier()) for a in apps if a is not None and a.bundleIdentifier()}

    def full_speed(self, pids, on: Optional[bool] = None) -> Optional[bool]:
        """Whether App Nap is disabled for these apps. Pass on to change it; takes effect after the app restarts."""
        ids = self.bundles(pids)
        if not ids:
            return None
        key = "NSAppSleepDisabled"
        if on is not None:
            for b in ids:
                Q.CFPreferencesSetAppValue(key, True if on else None, b)
                Q.CFPreferencesAppSynchronize(b)
        return all(bool(Q.CFPreferencesCopyAppValue(key, b)) for b in ids)

    def normal_speed(self, ids) -> None:
        for b in ids:
            Q.CFPreferencesSetAppValue("NSAppSleepDisabled", None, b)
            Q.CFPreferencesAppSynchronize(b)

    def frame(self, win: Win) -> np.ndarray:
        """Current picture of a window. Reads it directly (much faster) and falls back to the screencapture command."""
        if self._fast:
            img = None
            try:
                img = self._read(win)
            except Exception:
                pass
            if img is not None:
                return img
            self._fast = win.away                       # one failure on another desktop says nothing about the method
        return vision.decode(self.capture(win))

    @staticmethod
    def _read(win: Win) -> Optional[np.ndarray]:
        ref = Q.CGWindowListCreateImage(
            Q.CGRectNull, Q.kCGWindowListOptionIncludingWindow, win.id,
            Q.kCGWindowImageBoundsIgnoreFraming | Q.kCGWindowImageNominalResolution)
        if ref is None:
            return None
        w, h, row = Q.CGImageGetWidth(ref), Q.CGImageGetHeight(ref), Q.CGImageGetBytesPerRow(ref)
        raw = np.frombuffer(bytes(Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(ref))), np.uint8)
        if w < 50 or h < 50 or raw.size < row * h or row < w * 4:
            return None
        img = raw[:row * h].reshape(h, row)[:, :w * 4].reshape(h, w, 4)[:, :, :3].copy()
        return img if img.std() > 1 else None           # all black means the system refused

    def capture(self, win: Win) -> bytes:
        fd, path = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            r = subprocess.run(["/usr/sbin/screencapture", "-x", "-o", "-t", "png",
                                "-l%d" % win.id, path], capture_output=True, timeout=10)
            with open(path, "rb") as f:
                data = f.read()
            if r.returncode or not data:
                raise Blocked(T("err.capture"))
            return data
        finally:
            os.unlink(path)

    # ---------- sending ----------
    def _mouse(self, kind: str, x: float, y: float, button: int):
        t = {"down": _DOWN, "up": _UP, "drag": _DRAG}[kind][button]
        ev = Q.CGEventCreateMouseEvent(self._src, t, Q.CGPointMake(x, y), _BTN[button])
        Q.CGEventSetIntegerValueField(ev, Q.kCGMouseEventClickState, 1)
        Q.CGEventSetIntegerValueField(ev, Q.kCGEventSourceUserData, MAGIC)
        return ev

    def prepare(self, wins: List[Win], every: float = 1.5) -> bool:
        """Wake the target apps. Returns whether any was just woken, since those need a moment before they take clicks."""
        return self.recipe != "plain" and any([self._bg.activate(w, every) for w in wins])

    def post_mouse(self, win: Win, kind: str, x: float, y: float, button: int) -> None:
        self._bg.mouse(win, kind, x, y, button, self.recipe)

    def hid_mouse(self, win: Win, kind: str, x: float, y: float, button: int) -> None:
        if kind == "down":
            mv = Q.CGEventCreateMouseEvent(self._src, Q.kCGEventMouseMoved, Q.CGPointMake(x, y), 0)
            Q.CGEventSetIntegerValueField(mv, Q.kCGEventSourceUserData, MAGIC)
            Q.CGEventPost(Q.kCGHIDEventTap, mv)
            time.sleep(0.015)
        Q.CGEventPost(Q.kCGHIDEventTap, self._mouse(kind, x, y, button))

    def _wheel(self, x: float, y: float, dx: int, dy: int):
        ev = Q.CGEventCreateScrollWheelEvent(self._src, Q.kCGScrollEventUnitPixel, 2, int(dy), int(dx))
        Q.CGEventSetLocation(ev, Q.CGPointMake(x, y))
        Q.CGEventSetIntegerValueField(ev, Q.kCGEventSourceUserData, MAGIC)
        return ev

    def post_scroll(self, win: Win, x: float, y: float, dx: int, dy: int) -> None:
        self._bg.scroll(win, x, y, dx, dy, self.recipe)

    def hid_scroll(self, win: Win, x: float, y: float, dx: int, dy: int) -> None:
        self.move_cursor(x, y)
        time.sleep(0.015)
        Q.CGEventPost(Q.kCGHIDEventTap, self._wheel(x, y, dx, dy))

    def _keyev(self, code: int, down: bool, flags: int):
        ev = Q.CGEventCreateKeyboardEvent(self._src, code, down)
        Q.CGEventSetFlags(ev, flags)
        Q.CGEventSetIntegerValueField(ev, Q.kCGEventSourceUserData, MAGIC)
        return ev

    def post_key(self, win: Win, code: int, down: bool, flags: int) -> None:
        Q.CGEventPostToPid(win.pid, self._keyev(code, down, flags))

    def hid_key(self, win: Win, code: int, down: bool, flags: int) -> None:
        Q.CGEventPost(Q.kCGHIDEventTap, self._keyev(code, down, flags))

    def type_char(self, win: Win, ch: str, fg: bool) -> None:
        """Type one character of any language. It is sent as text, so the keyboard layout does not matter."""
        for down in (True, False):
            ev = self._keyev(0, down, 0)
            Q.CGEventKeyboardSetUnicodeString(ev, len(ch.encode("utf-16-le")) // 2, ch)
            Q.CGEventPost(Q.kCGHIDEventTap, ev) if fg else Q.CGEventPostToPid(win.pid, ev)

    # ---------- API keys, kept in the login keychain ----------
    def secret(self, name: str) -> str:
        r = subprocess.run(["/usr/bin/security", "find-generic-password", "-a", name, "-s", KEYCHAIN, "-w"], capture_output=True, timeout=30)
        return r.stdout.decode().strip() if r.returncode == 0 else ""

    def keep_secret(self, name: str, value: str) -> None:
        """The key goes in through standard input, because command arguments are visible to other programs."""
        cmd = ('add-generic-password -U -a "%s" -s "%s" -w "%s"\n' if value else 'delete-generic-password -a "%s" -s "%s"\n') % (
            (name, KEYCHAIN, value) if value else (name, KEYCHAIN))
        subprocess.run(["/usr/bin/security", "-i"], input=cmd.encode(), capture_output=True, timeout=30)

    def cursor(self):
        p = Q.CGEventGetLocation(Q.CGEventCreate(None))
        return p.x, p.y

    def move_cursor(self, x: float, y: float) -> None:
        Q.CGWarpMouseCursorPosition(Q.CGPointMake(x, y))

    # ---------- listening ----------
    def start(self, feed: Callable[[dict], None]) -> None:
        threading.Thread(target=self._listen, args=(feed,), daemon=True).start()
        threading.Thread(target=self._find_docked, daemon=True).start()

    def _listen(self, feed: Callable[[dict], None]) -> None:
        kinds = {}
        for k, types in (("down", _DOWN), ("up", _UP), ("drag", _DRAG)):
            for i, t in enumerate(types):
                kinds[t] = (k, i)
        mask = 0
        for t in list(kinds) + [Q.kCGEventScrollWheel, Q.kCGEventKeyDown, Q.kCGEventKeyUp]:
            mask |= 1 << t
        get = Q.CGEventGetIntegerValueField

        def on_event(proxy, etype, ev, refcon):
            try:
                if etype in (Q.kCGEventTapDisabledByTimeout, Q.kCGEventTapDisabledByUserInput):
                    if self._tap is not None:
                        Q.CGEventTapEnable(self._tap, True)
                    return ev
                if get(ev, Q.kCGEventSourceUserData) == MAGIC:
                    return ev
                now = time.monotonic()
                if etype in kinds:
                    p = Q.CGEventGetLocation(ev)
                    k, b = kinds[etype]
                    feed({"kind": k, "button": b, "x": p.x, "y": p.y, "t": now})
                elif etype == Q.kCGEventScrollWheel:
                    p = Q.CGEventGetLocation(ev)
                    feed({"kind": "scroll", "x": p.x, "y": p.y, "t": now,
                          "dy": get(ev, Q.kCGScrollWheelEventPointDeltaAxis1),
                          "dx": get(ev, Q.kCGScrollWheelEventPointDeltaAxis2)})
                elif etype in (Q.kCGEventKeyDown, Q.kCGEventKeyUp):
                    feed({"kind": "key", "down": etype == Q.kCGEventKeyDown, "t": now,
                          "code": get(ev, Q.kCGKeyboardEventKeycode),
                          "flags": int(Q.CGEventGetFlags(ev)),
                          "repeat": bool(get(ev, Q.kCGKeyboardEventAutorepeat))})
            except Exception as e:
                print("Error while listening to input: %s" % reason(e))
            return ev

        while True:                     # fails until permission is granted, so retry every 3 seconds
            tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap,
                                     Q.kCGEventTapOptionListenOnly, mask, on_event, None)
            if tap is not None:
                break
            time.sleep(3)
        self._tap = tap
        src = Q.CFMachPortCreateRunLoopSource(None, tap, 0)
        Q.CFRunLoopAddSource(Q.CFRunLoopGetCurrent(), src, Q.kCFRunLoopCommonModes)
        Q.CGEventTapEnable(tap, True)
        Q.CFRunLoopRun()
