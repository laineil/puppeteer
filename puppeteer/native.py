"""Send mouse events to one specific background window.

A plain CGEventPostToPid does not say which window an event belongs to. Qt apps such as BlueStacks
Air drop events they cannot match to a window, so this adds the window number and the position inside
the window, and sends a move before each click. Some functions are private macOS interfaces; when one
is missing it is skipped or replaced by the public version.
"""
from __future__ import annotations

import ctypes as C
import time

from .i18n import T

CG = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
CF = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
AS = "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
SL = "/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight"

MOVED = 5
TYPES = {"down": (1, 3), "up": (2, 4), "drag": (6, 7), "move": (MOVED, MOVED)}   # left, right
F_CLICKS, F_PRESSURE, F_BUTTON, F_PID, F_USER, F_WIN, F_UNDER, F_CAN = 1, 2, 3, 40, 42, 51, 91, 92

# Window coordinates differ between macOS versions, so both forms exist and the auto test picks one
RECIPES = ("window", "screen", "plain")


class Point(C.Structure):
    _fields_ = [("x", C.c_double), ("y", C.c_double)]


class PSN(C.Structure):
    _fields_ = [("hi", C.c_uint32), ("lo", C.c_uint32)]


def _sym(lib, name, res, *args):
    try:
        f = getattr(lib, name)
    except AttributeError:
        return None
    f.restype, f.argtypes = res, list(args)
    return f


def _load(path):
    try:
        return C.CDLL(path)
    except OSError:
        return None


class Poster:
    def __init__(self, magic: int, load=_load):
        self.magic = magic
        cg, cf, ap, sl = load(CG), load(CF), load(AS), load(SL)
        P, I32, U32, I64 = C.c_void_p, C.c_int32, C.c_uint32, C.c_int64
        self._mk = _sym(cg, "CGEventCreateMouseEvent", P, P, U32, Point, U32)
        self._mkw = _sym(cg, "CGEventCreateScrollWheelEvent2", P, P, U32, U32, I32, I32, I32)
        self._set = _sym(cg, "CGEventSetIntegerValueField", None, P, U32, I64)
        self._loc = _sym(cg, "CGEventSetLocation", None, P, Point)
        self._free = _sym(cf, "CFRelease", None, P)
        self._pub = _sym(cg, "CGEventPostToPid", None, I32, P)
        self._winloc = _sym(cg, "CGEventSetWindowLocation", None, P, Point) or \
            _sym(sl, "SLEventSetWindowLocation", None, P, Point)
        self._sky = _sym(sl, "SLEventPostToPid", None, I32, P)
        self._rec = _sym(sl, "SLPSPostEventRecordTo", I32, C.POINTER(PSN), P)
        self._psn = _sym(ap, "GetProcessForPID", I32, I32, C.POINTER(PSN))
        self._active = {}

    def describe(self) -> list:
        have = [T("cap." + n) for n, f in (("winloc", self._winloc), ("skylight", self._sky),
                                           ("activate", self._rec and self._psn)) if f]
        return have or [T("cap.public")]

    def activate(self, win, every: float) -> bool:
        """Make the target app believe it is active, without switching windows or taking focus. Returns whether it was sent."""
        now = time.monotonic()
        if not (self._rec and self._psn) or now - self._active.get(win.id, -9) < every:
            return False
        psn = PSN()
        if self._psn(win.pid, C.byref(psn)) != 0:
            return False
        b = (C.c_uint8 * 0xF8)()
        b[0x04], b[0x08], b[0x8A] = 0xF8, 0x0D, 0x01
        C.memmove(C.addressof(b) + 0x3C, C.byref(C.c_uint32(win.id)), 4)
        self._rec(C.byref(psn), C.addressof(b))
        self._active[win.id] = now
        return True

    def _finish(self, ev, win, x: float, y: float, recipe: str) -> None:
        self._set(ev, F_USER, self.magic)
        self._set(ev, F_UNDER, win.id)
        self._set(ev, F_CAN, win.id)
        if recipe != "plain":
            self._set(ev, F_PID, win.pid)
            self._set(ev, F_WIN, win.id)
            if self._winloc:
                self._winloc(ev, Point(x - win.x, y - win.y) if recipe == "window" else Point(x, y))
        try:
            # Use one route only. Sending through both could make the app see two clicks
            if recipe != "plain" and self._sky:
                self._sky(win.pid, ev)
            else:
                self._pub(win.pid, ev)
        finally:
            self._free(ev)

    def mouse(self, win, kind: str, x: float, y: float, button: int, recipe: str) -> None:
        """Send a single event without waiting. The engine schedules waking and early moves, so clicks stay fast."""
        if kind == "move" and recipe == "plain":
            return
        ev = self._mk(None, TYPES[kind][button], Point(x, y), button)
        if kind != "move":
            self._set(ev, F_CLICKS, 1)
            self._set(ev, F_BUTTON, button)
        self._finish(ev, win, x, y, recipe)

    def scroll(self, win, x: float, y: float, dx: int, dy: int, recipe: str) -> None:
        ev = self._mkw(None, 0, 2, int(dy), int(dx), 0)
        self._loc(ev, Point(x, y))
        self._finish(ev, win, x, y, recipe)
