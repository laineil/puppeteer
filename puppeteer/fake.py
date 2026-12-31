"""Simulated desktop for the tests and --demo. Does not need macOS."""
from __future__ import annotations

import os
import threading
import time
from typing import Callable, List

import cv2
import numpy as np

from . import vision
from .engine import Blocked
from .i18n import T
from .model import Win
from .native import RECIPES


class FakeBackend:
    demo = True
    settle = 0.0
    recipes = RECIPES

    def __init__(self, n: int = 4, w: int = 480, h: int = 298):
        self.lock = threading.RLock()
        self.wins = [Win(101 + i, 900 + i, "Demo Player", "Demo %d" % (i + 1),
                         20 + (i % 2) * (w + 20), 60 + (i // 2) * (h + 20), w, h) for i in range(n)]
        self.got = {w.id: [] for w in self.wins}
        self.marks = {w.id: [] for w in self.wins}
        self.scene = {w.id: 0 for w in self.wins}       # 0: loading, 1: the start button is visible
        self.pos = (5.0, 5.0)
        self.woken = 0
        self.fast = False
        self.secrets = {}
        self.moves = {}
        self.recipe = RECIPES[0]
        self.accepts = set(RECIPES) | {"fg"}            # delivery methods this fake app reacts to
        self.page = {w.id: 0 for w in self.wins}        # tapping "bag" switches the whole screen
        self.dock = {}                                  # minimized windows
        self.stuck = set()                              # windows that cannot be brought to the front

    def permissions(self):
        return {"accessibility": True, "input": True, "screen": True}

    def keep_awake(self, on):
        self.awake = on

    def request_permissions(self):
        pass

    def list_windows(self) -> List[Win]:
        with self.lock:
            return list(self.wins)

    def minimize(self, wid):
        with self.lock:
            self.dock[wid] = next(w for w in self.wins if w.id == wid)
            self.wins = [w for w in self.wins if w.id != wid]

    def docked(self):
        with self.lock:
            return list(self.dock.values())

    def park(self, win):
        self.minimize(win.id)
        return True

    def reopen(self, win):
        with self.lock:
            back = self.dock.pop(win.id, None)
            if back:
                self.wins.append(back)
            return back is not None

    def start(self, feed: Callable[[dict], None]):
        self.feed = feed

    def focus(self, win):
        with self.lock:
            if win.id not in self.stuck:
                self.wins.sort(key=lambda w: w.id != win.id)

    def place(self, win, x, y, w, h):
        with self.lock:
            self.wins = [Win(v.id, v.pid, v.app, v.title, x, y, w, h, own=v.own) if v.id == win.id else v
                         for v in self.wins]
        return True

    def send_back(self, win, idle=False):
        with self.lock:
            self.wins.sort(key=lambda w: w.id == win.id)

    def screen_area(self):
        return 0, 38, 1920, 962

    def about(self):
        return T("log.about_demo")

    def _log(self, win, how, *data):
        if (self.recipe if how == "bg" else "fg") not in self.accepts:
            return
        with self.lock:
            if data[0] == "up" and (data[1] - win.x) / win.w > .85 and (data[2] - win.y) / win.h > .85:
                self.page[win.id] ^= 1
            self.got[win.id].append((how,) + data + (time.monotonic(),))
            if data[0] in ("down", "drag"):
                self.marks[win.id] = (self.marks[win.id] + [(data[1] - win.x, data[2] - win.y)])[-12:]

    def prepare(self, wins, every=1.5):
        self.woken += len(wins)
        return False

    def post_mouse(self, win, kind, x, y, button):
        if kind == "move":
            self.moves[win.id] = (x, y)
            return
        self._log(win, "bg", kind, x, y, button)

    def hid_mouse(self, win, kind, x, y, button):
        """The real system delivers to the frontmost window under the cursor, so do the same here."""
        self.pos = (x, y)
        for w in self.list_windows():
            if w.contains(x, y):
                return self._log(w, "fg", kind, x, y, button)

    def post_scroll(self, win, x, y, dx, dy):
        self._log(win, "bg", "scroll", x, y, dx, dy)

    def hid_scroll(self, win, x, y, dx, dy):
        self._log(win, "fg", "scroll", x, y, dx, dy)

    def post_key(self, win, code, down, flags):
        self._log(win, "bg", "key", code, down, flags)

    def hid_key(self, win, code, down, flags):
        self._log(self.list_windows()[0], "fg", "key", code, down, flags)

    def type_char(self, win, ch, fg):
        self._log(win, "fg" if fg else "bg", "text", ch)

    def secret(self, name):
        return self.secrets.get(name, "")

    def keep_secret(self, name, value):
        self.secrets.pop(name, None)
        if value:
            self.secrets[name] = value

    def cursor(self):
        return self.pos

    def move_cursor(self, x, y):
        self.pos = (x, y)

    def panel_at(self, x, y, w, h):
        """Put the panel's own window in front, as in the installed app."""
        self.wins.insert(0, Win(900, os.getpid(), "Puppeteer", "Puppeteer", x, y, w, h, own=True))

    def bundles(self, pids):
        return {"demo.app"} if pids else set()

    def normal_speed(self, ids):
        self.fast = False

    def full_speed(self, pids, on=None):
        if on is not None:
            self.fast = on
        return self.fast

    def frame(self, win):
        return vision.decode(self.capture(win))

    def capture(self, win) -> bytes:
        W, H = int(win.w) * 2, int(win.h) * 2           # like Retina: captures are twice the point size
        img = np.zeros((H, W, 3), np.uint8)
        img[:] = (74, 58, 40)
        cv2.rectangle(img, (0, 0), (W, 56), (225, 225, 225), -1)
        cv2.putText(img, "Demo Player %d" % (win.id - 100), (W // 2 - 110, 38),
                    cv2.FONT_HERSHEY_SIMPLEX, .9, (70, 70, 70), 2, cv2.LINE_AA)
        for i in range(5):
            cv2.circle(img, (int(W * (.12 + .19 * i)), int(H * .38)), int(H * .07),
                       (90 + 30 * i, 150, 210 - 30 * i), -1, cv2.LINE_AA)
        if self.scene[win.id]:
            a, b = (int(W * .62), int(H * .68)), (int(W * .9), int(H * .86))
            cv2.rectangle(img, a, b, (60, 170, 90), -1)
            cv2.putText(img, "START", (a[0] + int(W * .05), b[1] - int(H * .06)),
                        cv2.FONT_HERSHEY_SIMPLEX, W / 700, (255, 255, 255), 3, cv2.LINE_AA)
        else:
            cv2.putText(img, "Loading...", (int(W * .64), int(H * .8)), cv2.FONT_HERSHEY_SIMPLEX,
                        W / 900, (200, 200, 200), 2, cv2.LINE_AA)
        if self.page[win.id]:
            cv2.rectangle(img, (0, 56), (W, H), (150, 190, 215), -1)
            cv2.putText(img, "BAG", (60, 160), cv2.FONT_HERSHEY_SIMPLEX, 2.4, (60, 60, 60), 5, cv2.LINE_AA)
        for x, y in self.marks[win.id]:
            cv2.circle(img, (int(x * 2), int(y * 2)), 14, (40, 200, 255), 4, cv2.LINE_AA)
        return cv2.imencode(".png", img)[1].tobytes()
