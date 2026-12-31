"""Sync, record and replay. Nothing here calls macOS directly; it all goes through the backend, so the tests can run every path."""
from __future__ import annotations

import json
import os
import queue
import threading
import time
from collections import deque
from typing import Dict, List, Optional

from . import vision
from .agent import Agent
from .i18n import CATALOG, LANGS, T, localize, match, reason, system_language
from .model import DAY, Inset, MacroStore, Win
from .schedule import MAX_STAGGER, Scheduler
from .native import RECIPES

REOPEN = 60             # seconds a reopened app gets for loading before the next round
REOPEN_WAIT = 1800      # how long a script waits for a closed window to be opened again
GAP = 0.012             # pause between arriving at a spot and pressing
MIN_HOLD = 0.05         # shortest press; some games miss anything quicker
HOTKEY_FLAGS = 0x40000 | 0x80000          # control + option
HOTKEYS = {1: "sync", 15: "record", 7: "stop"}   # S, R, X


FONTS = ("standard", "round", "kai", "serif")           # panel fonts, files live in assets
SCALES = ("small", "normal", "large", "huge")
THEMES = ("auto", "light", "dark", "dusk")              # auto follows the system appearance


class Blocked(Exception):
    """The target window is covered by another window, or has been closed."""


class Gone(Blocked):
    """The window is not there any more: minimized, hidden or closed."""


class Closed(Blocked):
    """The window of a running script was closed. `begun` tells whether the round had already done something."""
    def __init__(self, begun: bool):
        super().__init__(T("err.window_closed"))
        self.begun = begun


class Stopped(Exception):
    pass


class Engine:
    def __init__(self, backend, store: MacroStore):
        self.b = backend
        self.store = store
        self.lock = threading.RLock()
        # Each group has a main window and the ones that follow it. A window is in one group at most.
        # The panel shows and changes one group at a time; master and followers are those of that group
        self.groups: List[dict] = [{"id": 1, "master": None, "followers": []}]
        self._at = self._group_n = 1
        self.sync = False
        self.opts = {"mode": "background", "recipe": RECIPES[0], "keyboard": False,
                     "top": 28, "right": 0, "tested": False, "steps": False, "awake": False, "behind": False, "lang": "", "fast": [],
                     "theme": THEMES[0], "font": FONTS[0], "scale": SCALES[1]}
        self.behind = False                             # side by side was done with the panel behind the app windows
        self.sched: Optional[Scheduler] = None
        self._system_lang = store.lang = system_language()
        self._opts_path = os.path.join(store.folder, "settings.json")
        self._load_opts()
        self.detecting: Optional[dict] = None
        self._missed = 0.0
        self._snap = (-9.0, [])
        self._snap_lock = threading.Lock()
        self._post_lock = threading.Lock()
        self._hover = (-9.0, 0.0, 0.0)
        self._lat = deque(maxlen=50)
        self._sent = 0
        self._hits = deque(maxlen=30)
        self._hit_n = 0
        self.recording: Optional[dict] = None
        self._record_win: Optional[int] = None          # window to record, or None for the main window
        self.last_recorded: Optional[str] = None
        self.last_named = False
        self.record_folder = ""         # folder that new recordings go into
        self.record_name = ""           # name chosen up front, also used when the hotkey stops a recording
        self.jobs: Dict[int, dict] = {}
        self._last: Dict[int, Win] = {}                 # every window as it was last seen
        self.shots: Dict[int, object] = {}
        self.log = deque(maxlen=200)
        self._log_n = 0
        self._gesture: Optional[dict] = None
        self._events: "queue.Queue" = queue.Queue()
        self._fg_queue: "queue.Queue" = queue.Queue()
        self._fg_lock = threading.Lock()
        self._fg_epoch = 0
        self._pump_thread = threading.Thread(target=self._pump, daemon=True)
        self._pump_thread.start()
        threading.Thread(target=self._fg_worker, daemon=True).start()
        threading.Thread(target=self._keep_ready, daemon=True).start()
        self.sched = Scheduler(self)
        self.agent = Agent(self)
        self.sched.awake()

    # ---------- helpers ----------
    @property
    def group(self) -> dict:
        return self._group(self._at)

    @property
    def master(self) -> Optional[int]:
        return self.group["master"]

    @property
    def followers(self) -> List[int]:
        return self.group["followers"]

    def _group(self, gid: int) -> dict:
        for g in self.groups:
            if g["id"] == gid:
                return g
        raise KeyError(T("err.no_group"))

    def _led_by(self, wid: int) -> Optional[dict]:
        """The group that follows this window."""
        return next((g for g in self.groups if g["master"] == wid and g["followers"]), None)

    def _grouped(self) -> set:
        """Every window of every group."""
        return {i for g in self.groups for i in [g["master"], *g["followers"]] if i is not None}

    @property
    def record_win(self) -> Optional[int]:
        return self.master if self._record_win is None else self._record_win

    @property
    def lang(self) -> str:
        return self.opts["lang"] or self._system_lang

    def _load_opts(self) -> None:
        try:
            with open(self._opts_path, encoding="utf-8") as f:
                self.set_opts({k: v for k, v in json.load(f).items() if k != "keyboard"}, save=False)
        except (OSError, ValueError, AttributeError):
            pass
        self.b.recipe = self.opts["recipe"]

    @property
    def inset(self) -> Inset:
        return Inset(self.opts["top"], self.opts["right"])

    def say(self, text: str, level: str = "info") -> None:
        with self.lock:
            self._log_n += 1
            self.log.append({"n": self._log_n, "t": time.time(), "level": level, "text": text})

    def windows(self) -> List[Win]:
        wins = self.b.list_windows()
        self._snap = (time.monotonic(), wins)
        self._last.update((w.id, w) for w in wins)
        return wins

    def recent(self, age: float = 0.3) -> List[Win]:
        """Recently fetched window list. A fresh lookup takes several milliseconds, too long to wait for during a click."""
        t, wins = self._snap
        if time.monotonic() - t <= age:
            return wins
        with self._snap_lock:                           # one lookup even when several scripts ask at once
            t, wins = self._snap
            return wins if time.monotonic() - t <= age else self.windows()

    def _keep_ready(self) -> None:
        """Prepare in the background while syncing: refresh window positions, wake the followers and
        move their cursors ahead, so that a real press only has to send the click."""
        n = 0
        while True:
            if not (self.sync or self.recording):
                time.sleep(0.1)
                continue
            try:
                if n % 4 == 0:
                    self.windows()
                n += 1
                if self._live():
                    self._follow_cursor()
            except Exception as e:
                self.say(T("log.prepare_failed", err=reason(e)), "error")
                time.sleep(1)
            time.sleep(0.03)

    def _follow_cursor(self) -> None:
        x, y = self.b.cursor()
        top = next((w for w in self.recent() if not w.away and w.contains(x, y)), None)
        if not top or not self._led_by(top.id) or not self.inset.inside(top, x, y):
            return
        targets = self._targets(top.id)
        self.b.prepare(targets, 0.8)
        t, hx, hy = self._hover
        if (x, y) == (hx, hy) and time.monotonic() - t < 0.4:
            return
        rx, ry = self.inset.to_rel(top, x, y)
        with self._post_lock:
            if self._gesture:                           # no extra moves while the button is held
                return
            for w in targets:
                self.b.post_mouse(w, "move", *self.inset.to_abs(w, rx, ry), 0)
            self._hover = (time.monotonic(), x, y)

    def win(self, wid: int, age: float = 0) -> Win:
        for w in (self.recent(age) if age else self.windows()):
            if w.id == wid:
                return w
        raise Gone(T("err.window_gone"))

    def label(self, wid: int) -> str:
        for w in self.windows():
            if w.id == wid:
                return w.title or "%s #%d" % (w.app, w.id)
        return T("name.window", id=wid)

    def _hit(self, win: Win, rx: float, ry: float, ids: List[int]) -> None:
        """Remember where a click landed, as fractions of the whole window, so the panel can mark it."""
        x, y = self.inset.to_abs(win, rx, ry)
        self._hit_n += 1
        self._hits.append({"n": self._hit_n, "w": ids, "x": round((x - win.x) / win.w, 4),
                           "y": round((y - win.y) / win.h, 4)})

    # ---------- user input ----------
    def feed(self, ev: dict) -> None:
        """Called by the backend for user input. Only queues, so system input is never slowed down."""
        self._events.put(ev)

    def _pump(self) -> None:
        while True:
            ev = self._events.get()
            try:
                self._handle(ev)
            except Blocked as e:
                self.say(reason(e), "warn")
            except Exception as e:                      # one bad event must not stop the listener
                self.say(T("log.input_failed", err=reason(e)), "error")
            finally:
                self._events.task_done()

    def _handle(self, ev: dict) -> None:
        kind = ev["kind"]
        if kind == "key":
            if (ev["flags"] & HOTKEY_FLAGS) == HOTKEY_FLAGS:
                if ev["down"] and not ev.get("repeat"):
                    self._hotkey(HOTKEYS.get(ev["code"]))
                return
        if not (self.sync or self.recording):
            self._release()
            return
        if kind == "down":
            self._begin(ev)
        elif kind == "drag":
            self._move(ev)
        elif kind == "up":
            self._end(ev)
        elif kind == "scroll":
            self._scroll(ev)
        elif kind == "key" and self.opts["keyboard"]:
            self._key(ev)

    def _release(self) -> None:
        """Release the button in the followers if sync is turned off mid-press."""
        g, self._gesture = self._gesture, None
        if g:
            for t in g["live"]:
                self.b.post_mouse(t, "up", *self.inset.to_abs(t, *g["points"][-1][1:]), g["button"])

    def _hotkey(self, name: Optional[str]) -> None:
        if name == "stop":
            self.stop_all()
        elif name == "sync":
            try:
                self.set_sync(not self.sync)
            except ValueError as e:
                self.say(reason(e), "warn")
        elif name == "record":
            try:
                self.stop_recording() if self.recording else self.start_recording()
            except ValueError as e:
                self.say(reason(e), "warn")

    def _counts(self, wid: int) -> bool:
        """Is this window used right now: as a main window while syncing, or as the one that is recorded?"""
        return bool(self.sync and self._led_by(wid) or self.recording and wid == self.record_win)

    def _master_hit(self, x: float, y: float) -> Optional[Win]:
        """Counts only if the click is really on the app area of a main window, not on its title bar or on a window covering it."""
        for w in self.recent():                         # front to back
            if not w.away and w.contains(x, y):
                if not self._counts(w.id):
                    if self.recording or w.id in self._grouped():
                        self._explain(T("log.not_master", name=w.title or w.app))
                    return None
                if not self.inset.inside(w, x, y):
                    self._explain(T("log.on_edge"))
                    return None
                return w
        return None

    def _explain(self, text: str) -> None:
        if time.monotonic() - self._missed > 3:
            self._missed = time.monotonic()
            self.say(text, "warn")

    def _targets(self, master: int) -> List[Win]:
        g = self._led_by(master)
        return [w for w in self.recent() if w.id in g["followers"]] if g else []

    def _live(self) -> bool:
        return self.sync and self.opts["mode"] == "background"

    def _begin(self, ev: dict) -> None:
        self._gesture = None
        w = self._master_hit(ev["x"], ev["y"])
        if not w:
            return
        rx, ry = self.inset.to_rel(w, ev["x"], ev["y"])
        g = {"win": w, "t0": ev["t"], "button": ev.get("button", 0),
             "points": [[0.0, rx, ry]], "live": self._targets(w.id) if self._live() else [], "ms": 0}
        at = [(t,) + self.inset.to_abs(t, rx, ry) for t in g["live"]]
        with self._post_lock:
            self._gesture = g
            if not at:
                return
            cold = self.b.prepare(g["live"])
            for t, x, y in at:
                self.b.post_mouse(t, "move", x, y, g["button"])
            if cold or time.monotonic() - self._hover[0] > 0.6:
                time.sleep(GAP)                         # rare: the cursors have normally moved ahead already
            for t, x, y in at:                          # send to every window back to back
                self.b.post_mouse(t, "down", x, y, g["button"])
        g["sent"] = time.monotonic()
        g["ms"] = max(0.0, (g["sent"] - ev["t"]) * 1000)
        self._lat.append(g["ms"])

    def _move(self, ev: dict) -> None:
        g = self._gesture
        if not g:
            return
        dt = ev["t"] - g["t0"]
        if dt - g["points"][-1][0] < 0.008:
            return
        rx, ry = self.inset.to_rel(g["win"], ev["x"], ev["y"])
        g["points"].append([dt, rx, ry])
        for t in g["live"]:
            self.b.post_mouse(t, "drag", *self.inset.to_abs(t, rx, ry), g["button"])

    def _end(self, ev: dict) -> None:
        g, self._gesture = self._gesture, None
        if not g:
            return
        rx, ry = self.inset.to_rel(g["win"], ev["x"], ev["y"])
        g["points"].append([max(ev["t"] - g["t0"], g["points"][-1][0]), rx, ry])
        if g["live"]:
            held = time.monotonic() - g["sent"]
            if held < MIN_HOLD:
                time.sleep(MIN_HOLD - held)
        for t in g["live"]:
            self.b.post_mouse(t, "up", *self.inset.to_abs(t, rx, ry), g["button"])
        step = {"type": "gesture", "points": self._thin(g["points"]), "button": g["button"]}
        ids = [w.id for w in g["live"]]
        leads = self._led_by(g["win"].id)
        if self.sync and leads and self.opts["mode"] == "foreground":
            ids = [w.id for w in self._targets(g["win"].id)]
            self._fg_queue.put((self._fg_epoch, step, ids, g["win"].id))
        if self.sync and leads:
            self._sent += 1
            self._hit(g["win"], *step["points"][0][1:], ids + [g["win"].id])
            said = T("log.sent_ms" if g["live"] else "log.sent", x=int(step["points"][0][1] * 100),
                     y=int(step["points"][0][2] * 100), n=len(ids), ms=round(g["ms"]))
            self.say(T("log.pair", a=T("ui.group_n", n=self.groups.index(leads) + 1), b=said) if len(self.groups) > 1 else said)
        self._record(step, g["t0"], ev["t"], g["win"].id)

    @staticmethod
    def _thin(points: List[list]) -> List[list]:
        """Treat a press that barely moved as a plain tap, which keeps scripts clean."""
        x0, y0 = points[0][1:]
        if all(abs(p[1] - x0) < .006 and abs(p[2] - y0) < .006 for p in points):
            return [points[0], [points[-1][0], x0, y0]]
        return points

    def _scroll(self, ev: dict) -> None:
        w = self._master_hit(ev["x"], ev["y"])
        if not w:
            return
        rx, ry = self.inset.to_rel(w, ev["x"], ev["y"])
        step = {"type": "scroll", "x": rx, "y": ry, "dx": ev["dx"], "dy": ev["dy"]}
        if self._live():
            targets = self._targets(w.id)
            self.b.prepare(targets)
            for t in targets:
                self.b.post_scroll(t, *self.inset.to_abs(t, rx, ry), ev["dx"], ev["dy"])
        elif self.sync and self._led_by(w.id):
            self._fg_queue.put((self._fg_epoch, step, [t.id for t in self._targets(w.id)], w.id))
        self._record(step, ev["t"], ev["t"], w.id)

    def _key(self, ev: dict) -> None:
        # Needs fresh data: right after a window switch, stale data would send keys to the wrong place
        wins = self.windows()
        if not wins or wins[0].away or not self._counts(wins[0].id):        # only keys typed into a main window
            return
        wid = wins[0].id
        if self._live():
            for t in self._targets(wid):
                self.b.post_key(t, ev["code"], ev["down"], ev["flags"])
        if not ev["down"]:
            return
        step = {"type": "key", "code": ev["code"], "flags": ev["flags"]}
        if self.sync and self._led_by(wid) and self.opts["mode"] == "foreground":
            self._fg_queue.put((self._fg_epoch, step, [t.id for t in self._targets(wid)], wid))
        self._record(step, ev["t"], ev["t"], wid)

    # ---------- delivery ----------
    def _perform(self, wid: int, step: dict, mode: str, stop: threading.Event,
                 speed: float = 1.0, at: Optional[float] = None) -> None:
        if mode == "foreground":
            with self._fg_lock:
                if stop.is_set():
                    raise Stopped()
                win = self.win(wid)
                if win.away:                            # going there would pull the person to another desktop
                    raise Blocked(T("err.away_front"))
                self.b.focus(win)
                self._send(win, step, True, stop, speed)
        else:
            self._send(self.win(wid, 0.25), step, False, stop, speed, at)

    def _require_top(self, win: Win, x: float, y: float) -> None:
        for w in self.windows():
            if not w.away and w.contains(x, y):
                if w.id == win.id:
                    return
                raise Blocked(T("err.blocked", name=w.title or w.app))
        raise Blocked(T("err.off_window"))

    def _send(self, win: Win, step: dict, fg: bool, stop: threading.Event, speed: float,
              at: Optional[float] = None) -> None:
        kind = step["type"]
        if kind == "gesture":
            pts, btn = step["points"], step.get("button", 0)
            x, y = self.inset.to_abs(win, pts[0][1], pts[0][2])
            post = self.b.hid_mouse if fg else self.b.post_mouse
            if fg:
                self._require_top(win, x, y)
            else:
                self.b.prepare([win])
                post(win, "move", x, y, btn)
                self._until(max(at or 0, time.monotonic() + GAP), stop)
            post(win, "down", x, y, btn)
            self._hit(win, pts[0][1], pts[0][2], [win.id])
            t0 = time.monotonic()
            try:
                for dt, rx, ry in pts[1:-1]:
                    self._until(t0 + dt / speed, stop)
                    x, y = self.inset.to_abs(win, rx, ry)
                    post(win, "drag", x, y, btn)
                end = pts[-1]
                self._until(t0 + max(end[0] / speed, MIN_HOLD), stop)
                x, y = self.inset.to_abs(win, end[1], end[2])
            finally:
                post(win, "up", x, y, btn)              # always release, even when stopped midway
        elif kind == "scroll":
            x, y = self.inset.to_abs(win, step["x"], step["y"])
            if fg:
                self._require_top(win, x, y)
                self.b.hid_scroll(win, x, y, step["dx"], step["dy"])
            else:
                self.b.prepare([win])
                self._until(at or 0, stop)
                self.b.post_scroll(win, x, y, step["dx"], step["dy"])
        elif kind == "key":
            post = self.b.hid_key if fg else self.b.post_key
            if fg and self.windows()[0].id != win.id:
                raise Blocked(T("err.not_front"))
            post(win, step["code"], True, step["flags"])
            time.sleep(0.03)
            post(win, step["code"], False, step["flags"])
        elif kind == "text":
            if fg and self.windows()[0].id != win.id:
                raise Blocked(T("err.not_front"))
            if not fg:
                self.b.prepare([win])
            for ch in step["text"]:
                if stop.is_set():
                    raise Stopped()
                self.b.type_char(win, ch, fg)
                time.sleep(0.02)

    @staticmethod
    def _until(when: float, stop: threading.Event) -> None:
        left = when - time.monotonic()
        if left > 0 and stop.wait(left):
            raise Stopped()
        if stop.is_set():
            raise Stopped()

    def _fg_worker(self) -> None:
        """Foreground sync: after the mouse is released, repeat the action in each window in turn, then return to the main one."""
        never = threading.Event()
        while True:
            epoch, step, ids, master = self._fg_queue.get()
            try:
                if epoch != self._fg_epoch:
                    continue
                pos = self.b.cursor()
                for wid in ids:
                    if epoch != self._fg_epoch:
                        break
                    try:
                        self._perform(wid, step, "foreground", never)
                    except Blocked as e:
                        self.say(T("log.pair", a=self.label(wid), b=reason(e)), "warn")
                try:
                    self.b.focus(self.win(master))
                except Blocked:
                    pass
                self.b.move_cursor(*pos)
            except Exception as e:
                self.say(T("log.sync_failed", err=reason(e)), "error")
            finally:
                self._fg_queue.task_done()

    # ---------- settings ----------
    MAX_GROUPS = 9

    def select(self, master: Optional[int], followers: List[int], group: Optional[int] = None) -> None:
        """Set the windows of a group. A window that was in another group leaves it."""
        with self.lock:
            mine = self._group(self._at if group is None else group)
            taken = {master, *followers}
            for g in self.groups:
                if g is mine:
                    continue
                g["followers"] = [f for f in g["followers"] if f not in taken]
                if g["master"] in taken:                # the next one takes over, so the group goes on working
                    g["master"] = g["followers"].pop(0) if g["followers"] else None
            mine["master"], mine["followers"] = master, [f for f in dict.fromkeys(followers) if f != master]
            self._check_sync()

    def _check_sync(self) -> None:
        if self.sync and not any(self._led_by(g["master"]) for g in self.groups):
            self.sync = False
            self.say(T("log.sync_none"), "warn")

    def add_group(self) -> int:
        """Start a new group and show it. An empty one is used before another is made."""
        with self.lock:
            free = next((g for g in self.groups if g["master"] is None and not g["followers"]), None)
            if free is None:
                if len(self.groups) >= self.MAX_GROUPS:
                    raise ValueError(T("err.groups_full", n=self.MAX_GROUPS))
                self._group_n += 1
                free = {"id": self._group_n, "master": None, "followers": []}
                self.groups.append(free)
            self._at = free["id"]
            return self._at

    def use_group(self, gid: int) -> None:
        with self.lock:
            self._at = self._group(gid)["id"]

    def remove_group(self, gid: int) -> None:
        """Its windows are free again. The last group is only emptied."""
        with self.lock:
            g = self._group(gid)
            if len(self.groups) == 1:
                g["master"], g["followers"] = None, []
            else:
                at = self.groups.index(g)
                self.groups.remove(g)
                if self._at == gid:
                    self._at = self.groups[min(at, len(self.groups) - 1)]["id"]
            self._check_sync()

    def set_opts(self, new: dict, save: bool = True) -> None:
        with self.lock:
            if new.get("mode") in ("background", "foreground"):
                self.opts["mode"] = new["mode"]
            if new.get("recipe") in RECIPES:
                self.opts["recipe"] = self.b.recipe = new["recipe"]
            if new.get("lang") and new["lang"] not in LANGS:
                new = dict(new, lang=match(new["lang"]))        # up to 1.0.1 Chinese was called zh-Hant
            if new.get("lang") in LANGS:
                self.opts["lang"] = self.store.lang = new["lang"]
            for k, allowed in (("theme", THEMES), ("font", FONTS), ("scale", SCALES)):
                if new.get(k) in allowed:
                    self.opts[k] = new[k]
            if isinstance(new.get("fast"), list):
                self.opts["fast"] = [str(x) for x in new["fast"]][:50]
            if "tested" in new:
                self.opts["tested"] = bool(new["tested"])
            if "steps" in new:                           # whether the script page shows every step
                self.opts["steps"] = bool(new["steps"])
            if "behind" in new:                          # takes effect the next time the windows go side by side
                self.opts["behind"] = bool(new["behind"])
                self.behind = self.behind and self.opts["behind"]
            if "awake" in new:
                self.opts["awake"] = bool(new["awake"])
                if self.sched:
                    self.sched.awake()
            if "keyboard" in new:
                self.opts["keyboard"] = bool(new["keyboard"])
            for k, hi in (("top", 200), ("right", 400)):
                if k in new:
                    try:
                        self.opts[k] = min(max(int(new[k]), 0), hi)
                    except (TypeError, ValueError):
                        raise ValueError(T("err.edge_number"))
            if save:
                with open(self._opts_path, "w", encoding="utf-8") as f:
                    json.dump(self.opts, f, ensure_ascii=False)

    def clear_groups(self) -> None:
        """Start over with one empty group."""
        with self.lock:
            self.groups[:] = [{"id": self._at, "master": None, "followers": []}]
            self._check_sync()

    def set_sync(self, on: bool) -> None:
        with self.lock:
            ready = [g for g in self.groups if g["master"] is not None and g["followers"]]
            if on and not ready:
                raise ValueError(T("err.pick_main" if self.master is None else "err.pick_follower"))
            if on == self.sync:
                return
            self.sync = on
            self._fg_epoch += 1
        n = sum(len(g["followers"]) for g in ready)
        self.say(T("log.sync_off") if not on else T("log.sync_on", n=n) if len(ready) == 1 else T("log.sync_on_groups", g=len(ready), n=n))

    # ---------- recording ----------
    def start_recording(self) -> None:
        with self.lock:
            if self.record_win is None:
                raise ValueError(T("err.rec_pick_main"))
            if self.recording:
                return
            self.recording = {"steps": [], "last": None, "start": time.time()}
        self.say(T("log.rec_start"))

    def record_from(self, wid: Optional[int]) -> None:
        """Choose the window to record. The groups for syncing stay as they are."""
        with self.lock:
            if self.recording:
                raise ValueError(T("err.rec_running"))
            self._record_win = wid

    def _record(self, step: dict, t0: float, t1: float, wid: int) -> None:
        with self.lock:
            r = self.recording
            if not r or wid != self.record_win:
                return
            s = dict(step)
            s["delay"] = 0 if r["last"] is None else max(0, t0 - r["last"])
            prev = r["steps"][-1] if r["steps"] else None
            if (s["type"] == "scroll" and prev and prev["type"] == "scroll"
                    and s["delay"] < 0.12):             # merge continuous scrolling into one step
                prev["dx"] += s["dx"]
                prev["dy"] += s["dy"]
            else:
                r["steps"].append(s)
            r["last"] = t1

    def stop_recording(self, name: str = "") -> Optional[dict]:
        if threading.current_thread() is not self._pump_thread:
            self._events.join()                         # finish the input received so far
        with self.lock:
            r, self.recording = self.recording, None
        if not r:
            return None
        if not r["steps"]:
            self.say(T("log.rec_empty"), "warn")
            return None
        name = (name or self.record_name).strip()
        auto = T("name.recording", time=time.strftime("%m-%d %H%M%S")).to(self.lang)
        m = self.store.save({"name": name or auto, "folder": self.record_folder, "steps": r["steps"]})
        self.record_name, self.last_named = "", bool(name)
        self.last_recorded = m["id"]
        self.say(T("log.saved", name=m["name"], n=len(m["steps"])))
        return m

    # ---------- playback ----------
    def play(self, macro_id: str, targets: List[int], repeat: int = 1, speed: float = 1.0,
             stagger: float = 0.0, gap: float = 0.0, duration: float = 0.0) -> None:
        """Run a script in several windows. Rounds are `gap` seconds apart. With a duration, no new round starts after it is over."""
        macro = self.store.get(macro_id)
        flat = self.store.expand(macro_id)
        if not any(f["s"]["type"] != "wait" for f in flat) and not macro["steps"]:
            raise ValueError(T("err.empty_script"))
        if not targets:
            raise ValueError(T("err.pick_target"))
        if self.recording:
            raise ValueError(T("err.recording"))
        repeat = min(max(int(repeat), 0), 100000)
        speed = min(max(float(speed), 0.25), 4.0)
        stagger = min(max(float(stagger), 0.0), MAX_STAGGER)
        gap, duration = min(max(float(gap), 0.0), DAY), min(max(float(duration), 0.0), 7 * DAY)
        if duration:
            repeat = 0
        with self.lock:
            busy = [t for t in targets if self.jobs.get(t, {}).get("state") == "running"]
            if busy:
                raise ValueError(T("err.busy", name=self.label(busy[0])))
            others = {w.id for w in self.windows()}
            begin = time.monotonic() + 0.15             # one shared start time for all windows
            for i, wid in enumerate(targets):
                job = {"win": wid, "label": self.label(wid), "macro": macro["name"], "mid": macro_id,
                       "where": "", "step": 0,
                       "total": len(macro["steps"]), "round": 1, "repeat": repeat,
                       "state": "running", "note": "", "held": False, "starts": time.time() + 0.15 + i * stagger,
                       "others": others, "stop": threading.Event()}
                self.jobs[wid] = job
                threading.Thread(target=self._run, daemon=True,
                                 args=(job, flat, speed, begin + i * stagger, self.opts["mode"], gap, duration)).start()
        self.say(T("log.playing", n=len(targets), name=macro["name"]))

    def _run(self, job: dict, flat: List[dict], speed: float, clock: float, mode: str, gap: float = 0.0, duration: float = 0.0) -> None:
        """Follow one shared timeline instead of waiting after each step, so windows never drift apart."""
        stop = job["stop"]
        try:
            self._until(clock, stop)
            n, end = 1, clock + duration if duration else None
            while True:
                job["round"], pause = n, gap
                try:
                    clock = self._round(job, flat, speed, clock, mode)
                except Closed as x:
                    if x.begun and job["repeat"] and n >= job["repeat"]:
                        raise                           # no round left that could go ahead in a new window
                    self._wait_reopened(job, x)
                    n -= not x.begun
                    pause = max(gap if x.begun else 0, REOPEN)
                    self.say(T("log.reopened", win=job["label"], s=round(pause)))
                n += 1
                if job["repeat"] and n > job["repeat"]:
                    self._until(clock + 0.05, stop)
                    break
                clock = max(clock, time.monotonic()) + pause if pause else clock + 0.05
                if end and clock >= end:                # the next round would start too late
                    break
                if pause:
                    job.update(round=n, step=0, where="", starts=time.time() + clock - time.monotonic())
                self._until(clock, stop)
            job["state"] = "done"
            job["note"] = T("job.done")
            self.say(T("log.finished", win=job["label"], name=job["macro"]))
        except Stopped:
            job["state"], job["note"] = "stopped", T("job.stopped")
        except Blocked as e:
            job["state"], job["note"] = "failed", T("job.failed", where=self._where(job), err=reason(e))
            self.say(T("log.pair", a=job["label"], b=job["note"]), "warn")
        except Exception as e:
            job["state"], job["note"] = "failed", T("job.crashed", where=self._where(job), err=reason(e))
            self.say(T("log.pair", a=job["label"], b=job["note"]), "error")

    def _round(self, job: dict, flat: List[dict], speed: float, clock: float, mode: str) -> float:
        """Go through the steps once and return the time on the shared clock."""
        stop, i, restarts = job["stop"], 0, 0
        while i < len(flat):
            s = flat[i]["s"]
            job["step"], job["where"] = flat[i]["top"] + 1, flat[i]["where"]
            clock += s["delay"] / speed
            if time.monotonic() - clock > 0.15:         # too far behind: resync the clock instead of rushing
                clock = time.monotonic()
            try:
                if s["type"] == "wait_image":
                    self._until(clock, stop)
                    r = self._wait_image(job, s, mode, stop)
                    clock = time.monotonic()            # each window finds the image at its own time, so restart the clock here
                    if r == "restart":
                        restarts += 1
                        if restarts > 20:
                            raise Blocked(T("err.restarts"))
                        i = flat[i]["start"]            # in a combined script, redo only this part
                        continue
                elif s["type"] == "wait":
                    self._until(clock, stop)
                else:
                    self._until(clock - (0.05 if mode == "background" else 0), stop)
                    self._perform(job["win"], s, mode, stop, speed, clock)
                    if s["type"] == "gesture":
                        clock += max(s["points"][-1][0] / speed, MIN_HOLD)
            except Gone:                                # nothing was sent yet, so the same step can be done again
                if not self.bring_back(job["win"], job["label"], stop, job):
                    raise Closed(i > 0)
                clock = time.monotonic()
                continue
            i += 1
        return clock

    def bring_back(self, wid: int, label: str, stop: threading.Event, job: Optional[dict] = None) -> bool:
        """Open a window again that was minimized or hidden, and wait until it is there. False: it was closed."""
        old, told = self._last.get(wid), False
        try:
            while not any(w.id == wid for w in self.windows()):
                if old is None or not self.b.reopen(old):
                    return False
                if not told:
                    told = True
                    self.say(T("log.opening", win=label))
                    if job:
                        job.update(held=True, note=T("job.opening"))
                self._until(time.monotonic() + 0.4, stop)
            if told:
                self._until(time.monotonic() + 0.6, stop)           # let the opening animation finish
            return True
        finally:
            if job:
                job.update(held=False, note="")

    def _wait_reopened(self, job: dict, closed: Exception) -> None:
        """Take over the window that the person opens in place of a closed one. It is known by app and title."""
        old = self._last.get(job["win"])
        if old is None or not old.title:
            raise closed
        self.say(T("log.closed", win=job["label"], m=round(REOPEN_WAIT / 60)), "warn")
        job.update(held=True, note=T("job.closed"))
        until = time.monotonic() + REOPEN_WAIT
        try:
            while True:
                wins = self.windows()
                with self.lock:
                    new = next((w for w in wins if (w.app, w.title) == (old.app, old.title) and w.id not in job["others"]
                                and self.jobs.get(w.id, {}).get("state") != "running"), None)
                    if new:
                        if self.jobs.get(job["win"]) is job:
                            del self.jobs[job["win"]]
                        self.jobs[new.id] = job
                        job["win"] = new.id
                        return
                if time.monotonic() > until:
                    raise closed
                self._until(time.monotonic() + 1, job["stop"])
        finally:
            job.update(held=False, note="")

    @staticmethod
    def _where(job: dict) -> str:
        return T("job.where_in" if job["where"] else "job.where", step=job["step"], where=job["where"])

    def _wait_image(self, job: dict, s: dict, mode: str, stop: threading.Event) -> str:
        end = time.monotonic() + s["timeout"]
        best = 0.0
        job["note"] = T("job.waiting")
        try:
            while True:
                win = self.win(job["win"])
                img = self.b.frame(win)
                score, fx, fy = vision.find(img, s["image"], *s["ref"])
                best = max(best, score)
                if score >= s["threshold"]:
                    if s["then"] == "click":
                        rx, ry = self.inset.to_rel(win, win.x + fx * win.w, win.y + fy * win.h)
                        self._perform(win.id, {"type": "gesture", "button": 0,
                                               "points": [[0, rx, ry], [.06, rx, ry]]}, mode, stop)
                    return "found"
                if time.monotonic() >= end:
                    break
                self._until(time.monotonic() + 0.6, stop)
        finally:
            job["note"] = ""
        msg = T("err.wait_timeout", s=round(s["timeout"]), best=round(best * 100), need=round(s["threshold"] * 100))
        if s["on_timeout"] == "stop":
            raise Blocked(msg)
        self.say(T("log.timeout_next", win=job["label"], where=self._where(job), msg=msg,
                   next=T("log.do_" + s["on_timeout"])), "warn")
        return s["on_timeout"]

    def stop_job(self, wid: int) -> None:
        j = self.jobs.get(wid)
        if j:
            j["stop"].set()

    def stop_all(self) -> None:
        with self.lock:
            self.sync = False
            self._fg_epoch += 1
            for j in self.jobs.values():
                j["stop"].set()
        self.sched.cancel_waiting()
        if self.recording:
            threading.Thread(target=self.stop_recording, daemon=True).start()
        self.say(T("log.stopped_all"))

    # ---------- capture ----------
    def shot(self, wid: int) -> bytes:
        win = self.win(wid)
        img = vision.fit(self.b.frame(win), win.w, win.h)
        self.shots[wid] = img
        return vision.encode(img)

    def make_wait_image(self, wid: int, box: List[float]) -> dict:
        img = self.shots.get(wid)
        if img is None:
            raise ValueError(T("err.shot_first"))
        return {"type": "wait_image", "delay": 0, "image": vision.crop_template(img, *box),
                "ref": [img.shape[1], img.shape[0]], "threshold": .88, "timeout": 30,
                "then": "click", "on_timeout": "stop"}

    def tap(self, wid: int, fx: float, fy: float, quiet: bool = False) -> None:
        """Tap one window with the current delivery method, to check that the app reacts."""
        win = self.win(wid)
        x, y = win.x + fx * win.w, win.y + fy * win.h
        if not self.inset.inside(win, x, y):
            raise ValueError(T("err.tap_edge"))
        rx, ry = self.inset.to_rel(win, x, y)
        pos = self.b.cursor()
        self._perform(wid, {"type": "gesture", "button": 0, "points": [[0, rx, ry], [.06, rx, ry]]},
                      self.opts["mode"], threading.Event())
        if self.opts["mode"] == "foreground":
            self.b.move_cursor(*pos)
        if not quiet:
            self.say(T("log.tested_bg" if self.opts["mode"] == "background" else "log.tested_fg",
                       win=self.label(wid)))

    # ---------- find a delivery method that works ----------
    def detect(self, wid: int, fx: float, fy: float) -> None:
        win = self.win(wid)
        if not self.inset.inside(win, win.x + fx * win.w, win.y + fy * win.h):
            raise ValueError(T("err.tap_edge"))
        if self.detecting and self.detecting["running"]:
            raise ValueError(T("err.detecting"))
        self.detecting = {"running": True, "text": T("detect.start")}
        self.set_sync(False)
        threading.Thread(target=self._detect, args=(wid, fx, fy), daemon=True).start()

    def _look(self, wid: int):
        win = self.win(wid)
        img = vision.fit(self.b.frame(win), win.w, win.h)
        return img[int(self.opts["top"]):]

    def _detect(self, wid: int, fx: float, fy: float, pause: float = 1.4) -> None:
        d = self.detecting
        old = dict(self.opts)
        found = None
        try:
            self.say(self.b.about())
            a = self._look(wid)
            time.sleep(pause)
            ref = self._look(wid)
            still = vision.change(a, ref)               # games are always animating, so measure the usual change first
            for mode, recipe in [("background", r) for r in self.b.recipes] + [("foreground", None)]:
                name = T("way." + (recipe or "fg"))
                d["text"] = T("detect.trying", way=name)
                self.opts["mode"] = mode
                if recipe:
                    self.opts["recipe"] = self.b.recipe = recipe
                try:
                    self.tap(wid, fx, fy, quiet=True)
                except Blocked as e:
                    self.say(T("log.pair", a=name, b=reason(e)), "warn")
                    continue
                time.sleep(pause)
                now = self._look(wid)
                diff = vision.change(ref, now)
                ok = diff > still + 0.12
                self.say(T("log.try_yes" if ok else "log.try_no", way=name,
                           a=int(diff * 100), b=int(still * 100)))
                if ok:                                  # stop at the first success, no extra taps
                    found = name
                    break
                ref, still = now, max(still, diff)
            if found:
                self.set_opts({"tested": True})
                d["text"] = T("detect.found", way=found)
            else:
                d["text"] = T("detect.none")
            self.say(d["text"], "info" if found else "warn")
        except Exception as e:
            d["text"] = T("detect.failed", err=reason(e))
            self.say(d["text"], "error")
        finally:
            if not found:
                self.opts.update(mode=old["mode"], recipe=old["recipe"])
                self.b.recipe = old["recipe"]
            d["running"] = False

    CLOSE = 3                                           # differences this small, in points, do not matter

    @staticmethod
    def _spots(n: int, w: float, h: float, room: float, high: float, cols: int):
        """Offsets for n windows of one size. They only overlap when there is no room, and then as little as possible."""
        best = None
        for c in sorted(range(1, n + 1), key=lambda c: c != cols):
            rows = -(-n // c)
            dx = min(w, max(0, room - w) / (c - 1)) if c > 1 else w
            dy = min(h, max(0, high - h) / (rows - 1)) if rows > 1 else h
            hidden = 2 - dx / w - dy / h
            if best is None or hidden < best[0] - 1e-6:
                best = (hidden, c, int(dx), int(dy))
        hidden, c, dx, dy = best
        return max(w - dx, h - dy) > Engine.CLOSE + 1, [((i % c) * dx, (i // c) * dy) for i in range(n)]

    def _settled(self, ids) -> Dict[int, Win]:
        """The windows as they really are, once they stopped changing. Some apps answer late or correct their size afterwards."""
        look = lambda: {w.id: w for w in self.windows() if w.id in ids}
        now, end, since = look(), time.monotonic() + 3, time.monotonic()
        while time.monotonic() - since < self.b.settle and time.monotonic() < end:
            time.sleep(0.1)
            last, now = now, look()
            if any(i not in last or (w.x, w.y, w.w, w.h) != (last[i].x, last[i].y, last[i].w, last[i].h) for i, w in now.items()):
                since = time.monotonic()
        return now

    def _line_up(self, wins: List[Win], area, w: int, h: int, cols: int):
        """Give every window the same size and its own place. Returns (width, height, whether they overlap, windows that did not follow).

        An app may refuse to get that small. Then all windows take the smallest size that every one of them accepts.
        """
        sx, sy, room, high = area
        near = lambda a, b: abs(a - b) <= self.CLOSE
        real = {v.id: v for v in wins}                  # always the latest frames: macOS finds a window by where it is now
        real.update((v.id, v) for v in self.windows() if v.id in real)
        frame = lambda i: (real[i].x, real[i].y, real[i].w, real[i].h)
        for turn in range(3):
            tight, spots = self._spots(len(wins), w, h, room, high, cols)
            # When they overlap, the main window goes last: on top and fully visible
            order = wins[1:] + wins[:1] if tight else wins
            goal = {v.id: (sx + dx, sy + dy) for v, (dx, dy) in zip(order, spots)}
            moved = lambda i: all(map(near, frame(i)[:2], goal[i]))
            todo, sizes = order, None
            for again in range(4):
                for v in todo:
                    self.b.place(real[v.id], *goal[v.id], w, h)
                real = {**real, **self._settled(goal)}
                todo = [v for v in order if not all(map(near, frame(v.id), (*goal[v.id], w, h)))]
                before, sizes = sizes, {v.id: frame(v.id) for v in todo}
                if sizes == before and all(moved(i) for i in sizes) or not todo:     # done, or the size is refused for good
                    break
            if tight and again:                         # a second try changed which window is on top
                for v in order:
                    self.b.place(real[v.id], *goal[v.id], w, h)
            heard = [v for v in real.values() if moved(v.id)] or list(real.values())  # one that never reacts must not decide the size
            # Too big for one of them: all take what that one needs. Otherwise all take what the smallest can fill
            fit = max if any(v.w > w + self.CLOSE or v.h > h + self.CLOSE for v in heard) else min
            wide, tall = fit(v.w for v in heard), fit(v.h for v in heard)
            if near(wide, w) and near(tall, h) or turn == 2:
                break
            w, h = int(round(wide)), int(round(tall))
        return w, h, tight, [real[v.id] for v in todo]

    def arrange(self, cols: int = 0) -> None:
        ids = ([self.master] if self.master else []) + self.followers
        wins = {w.id: w for w in self.windows()}
        wins = [wins[i] for i in ids if i in wins]
        if any(w.away for w in wins):
            raise ValueError(T("err.away_place"))
        if len(wins) < 1:
            raise ValueError(T("err.pick_windows"))
        n = len(wins)
        sx, sy, sw, sh = self.b.screen_area()
        base = wins[0]
        best = None
        for c in ([cols] if cols else range(1, n + 1)):
            c = min(max(int(c), 1), n)
            rows = -(-n // c)
            k = min(sw / c / base.w, sh / rows / base.h, 1.0)
            if best is None or k > best[0]:
                best = (k, c)
        k, c = best
        w, h, tight, off = self._line_up(wins, (sx, sy, sw, sh), int(base.w * k), int(base.h * k), c)
        self._tell_placed(off, T("log.placed_tight" if tight else "log.placed", n=n, w=w, h=h))

    def _tell_placed(self, off: List[Win], text) -> None:
        if off:
            self.say(T("log.place_failed", n=len(off), list=", ".join("%s (%d\u00d7%d)" % (w.title or w.app, w.w, w.h) for w in off)), "warn")
        else:
            self.say(text)

    # ---------- minimize to the Dock and open again ----------
    def _in_dock(self) -> Dict[int, Win]:
        here = {w.id for w in self.windows()}
        return {w.id: w for w in self.b.docked() if w.id not in here}

    def _all_at_once(self, do, wins: List[Win], there: bool) -> List[Win]:
        """Do something with several windows together, since each app takes its time. Returns those where it did not work."""
        jobs = [threading.Thread(target=do, args=(w,), daemon=True) for w in wins]
        for j in jobs:
            j.start()
        end = time.monotonic() + 4
        for j in jobs:
            j.join(max(0, end - time.monotonic()))
        while True:
            here = {w.id for w in self.windows() if not w.away}
            left = [w for w in wins if (w.id in here) != there]
            if not left or time.monotonic() > end:
                return left
            time.sleep(0.1)

    def any_open(self) -> bool:
        """Is any window of any group open? Otherwise they are all in the Dock."""
        return bool(self._grouped() & {w.id for w in self.recent()})

    def to_dock(self, ids: List[int]) -> None:
        wins = [w for w in self.windows() if w.id in ids and not w.own]
        busy = {i for i, j in self.jobs.items() if j["state"] == "running"}     # a script would only open it again
        todo = [w for w in wins if w.id not in busy and not w.away]
        left = self._all_at_once(self.b.park, todo, False)
        done, skipped = len(todo) - len(left), sum(w.id in busy for w in wins)
        left += [w for w in wins if w.away and w.id not in busy]
        if done or not (left or skipped):
            self.say(T("log.to_dock", n=done))
        if skipped:
            self.say(T("log.dock_busy", n=skipped), "warn")
        if left:
            self.say(T("log.dock_failed", n=len(left), list=", ".join(w.title or w.app for w in left)), "warn")

    def from_dock(self, ids: List[int]) -> None:
        todo = [w for i, w in self._in_dock().items() if i in ids]
        left = self._all_at_once(self.b.reopen, todo, True)
        if len(todo) > len(left) or not left:
            self.say(T("log.from_dock", n=len(todo) - len(left)))
        if left:
            self.say(T("log.open_failed", n=len(left), list=", ".join(w.title or w.app for w in left)), "warn")

    # ---------- side by side: games and panel all visible, nothing covered ----------
    PANEL_MIN, PANEL_MAX = 560, 980
    PANEL_LEAST = 480                                   # the smallest size of the panel's own window

    def dock(self) -> None:
        ids = ([self.master] if self.master else []) + self.followers
        if set(ids) & set(self._in_dock()):                 # they have to be open to stand side by side
            self.from_dock(ids)
        wins = self.windows()
        games = [w for i in ids for w in wins if w.id == i]
        if not games:
            raise ValueError(T("err.pick_windows"))
        if any(w.away for w in games):
            raise ValueError(T("err.away_place"))
        self.behind = False
        if self.opts["behind"]:
            return self._dock_over(games)
        names = {c["ui.title"] for c in CATALOG.values()}
        panel = next((w for w in wins if w.own), None) or next(
            (w for w in wins if w.id not in ids and any(n in w.title for n in names)), None)
        if panel is None:
            raise ValueError(T("err.no_panel"))
        sx, sy, sw, sh = self.b.screen_area()
        base, plan = games[0], lambda room: self._largest(games, room, sh)
        k, cols = plan(sw - self.PANEL_MIN)
        width = min(max(sw - int(base.w * k) * cols, self.PANEL_MIN), self.PANEL_MAX)
        if not self.b.place(panel, sx + sw - width, sy, width, sh):
            raise ValueError(T("err.panel_stuck"))
        time.sleep(0.25)
        try:
            real = self.win(panel.id)                   # browsers have a minimum width and may end up wider than asked
        except Blocked:
            real = panel
        if real.w > width + 2:
            k, cols = plan(sw - real.w)
            self.b.place(real, sx + sw - real.w, sy, real.w, sh)
            width = real.w
        w, h, tight, off = self._line_up(games, (sx, sy, sw - width, sh), int(base.w * k), int(base.h * k), cols)
        if tight and panel.own and width > self.PANEL_LEAST:    # every bit of room helps now
            self.b.place(real, sx + sw - self.PANEL_LEAST, sy, self.PANEL_LEAST, sh)
            w, h, tight, off = self._line_up(games, (sx, sy, sw - self.PANEL_LEAST, sh), w, h, cols)
        self._tell_placed(off, T("log.docked_tight" if tight else "log.docked", n=len(games), w=w, h=h))

    @staticmethod
    def _largest(games: List[Win], room: float, high: float, most: float = 1.0):
        """Pick the number per row that keeps the windows largest within this space. Returns (scale, number per row)."""
        base, best = games[0], (0.0, 1)
        for c in range(1, len(games) + 1):
            rows = -(-len(games) // c)
            best = max(best, (min(room / c / base.w, high / rows / base.h, most), -c))
        return best[0], -best[1]

    def _dock_over(self, games: List[Win]) -> None:
        """The app windows get the whole screen, also when they were made small before, and the panel waits behind them."""
        sx, sy, sw, sh = area = self.b.screen_area()
        k, cols = self._largest(games, sw, sh, float("inf"))
        w, h, rows, asked = int(games[0].w * k), int(games[0].h * k), -(-len(games) // cols), None
        for _ in range(3):
            w, h, tight, off = self._line_up(games, area, w, h, cols)
            less = min(sw / cols / w, sh / rows / h)
            if not tight or less < 0.9 or asked == (w, h):
                break
            asked = w, h                                # an app that keeps its own proportions may end up a little too big
            w, h = int(w * less), int(h * less)
        self.behind = True
        self._panel_back()
        try:
            self.b.focus(self.win(games[0].id))         # the first click then goes to the main window
        except Blocked:
            pass
        self._tell_placed(off, T("log.docked_over_tight" if tight else "log.docked_over", n=len(games), w=w, h=h))

    def _panel_back(self, idle: bool = False) -> None:
        own = next((w for w in self.windows() if w.own), None)
        if own is not None:                             # a browser is covered anyway once the app windows came forward
            self.b.send_back(own, idle)

    def step_back(self, pid: int) -> None:
        """The person switched to another app. If its windows are the ones side by side, the panel goes behind them again."""
        if self.behind and pid in {w.pid for w in self.windows() if w.id in self._grouped()}:
            self._panel_back(idle=True)

    def full_speed(self, on: Optional[bool] = None) -> Optional[bool]:
        """Keep the chosen app at full speed when covered. The panel asks often, so the answer is cached."""
        ids = self._grouped()
        pids = tuple(sorted({w.pid for w in self.recent(0.5) if w.id in ids}))
        if on is not None or getattr(self, "_speed", (None, None))[0] != pids:
            self._speed = (pids, self.b.full_speed(pids, on) if pids else None)
            if on is not None:
                self.say(T("log.speed_on" if on else "log.speed_off"))
            if self._speed[1]:                              # remember these, so uninstalling can undo it
                fast = sorted(set(self.opts["fast"]) | self.b.bundles(pids))
                if fast != self.opts["fast"]:
                    self.opts["fast"] = fast
                    self.set_opts({})
        return self._speed[1]

    def normal_speed(self) -> None:
        self.b.normal_speed(self.opts["fast"])
        self.opts["fast"] = []
        self.set_opts({})

    # ---------- state for the panel ----------
    @staticmethod
    def _covered(wins: List[Win], i: int) -> int:
        """Percentage covered by windows in front. macOS may slow down an app that is almost fully covered."""
        w, n, hit = wins[i], 10, 0
        if w.away:
            return 0
        for a in range(n):
            for c in range(n):
                x, y = w.x + (a + .5) * w.w / n, w.y + (c + .5) * w.h / n
                hit += any(f.contains(x, y) for f in wins[:i])
        return round(hit * 100 / n / n)

    def state(self) -> dict:
        wins = self.recent(0.5)
        macros = self.store.list()
        folders = self.store.folders()
        if self.record_folder not in folders:
            self.record_folder = ""
        lat = sorted(self._lat)
        speed = self.full_speed()
        used, here = self._grouped(), {w.id for w in wins}
        if self._record_win is not None and not self.recording and all(w.id != self._record_win for w in wins):
            self._record_win = None                     # that window is gone, so go back to the main one
        schedules = self.sched.state(wins)
        with self.lock:
            data = {
                "lang": self.lang, "sent": self._sent, "hits": list(self._hits), "full_speed": speed,
                "windows": [{"id": w.id, "app": w.app, "title": w.title,
                             "w": round(w.w), "h": round(w.h),
                             "away": w.away, "covered": self._covered(wins, i) if w.id in used else 0}
                            for i, w in enumerate(wins) if not w.own],
                "docked": [{"id": w.id, "app": w.app, "title": w.title, "docked": True} for w in self.b.docked() if w.id not in here],
                "latency": [round(lat[len(lat) // 2]), round(lat[-1])] if lat else None,
                "master": self.master, "followers": self.followers, "sync": self.sync, "group": self._at,
                "groups": [dict(g, followers=list(g["followers"])) for g in self.groups], "record_win": self.record_win,
                "opts": dict(self.opts),
                "recording": None if not self.recording else
                {"count": len(self.recording["steps"]), "start": self.recording["start"],
                 "steps": self.recording["steps"][-24:]},
                "last_recorded": self.last_recorded, "last_named": self.last_named,
                "record_name": self.record_name, "record_folder": self.record_folder, "folders": folders, "detect": self.detecting,
                "jobs": [{k: v for k, v in j.items() if k not in ("stop", "others")} for j in self.jobs.values()],
                "macros": macros, "schedules": schedules, "agent": self.agent.state(), "now": time.time(), "log": list(self.log)[-60:],
                "perms": self.b.permissions(), "demo": getattr(self.b, "demo", False),
            }
        return localize(data, self.lang)
