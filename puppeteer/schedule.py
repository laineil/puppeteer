"""Run scripts at set times: once, on chosen weekdays, or at a fixed interval.

Windows are remembered by app and title, so a schedule still finds them after the app was reopened.
All times are local. Nothing runs while this program is closed or the Mac is asleep; such runs are
marked as missed instead of being made up for later.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from typing import Callable, Dict, List, Optional

from .i18n import T
from .model import Win

KINDS = ("once", "daily", "every")
GRACE = 120                 # still run when at most this many seconds late
PATIENCE = 1800             # how long to wait for a busy window before giving up
LIMIT = 100
MIN_EVERY, MAX_EVERY = 10, 7 * 86400        # shortest and longest interval, in seconds
MAX_STAGGER = 86400.0        # longest delay between two windows, in seconds


def clean(d: dict, now: float) -> dict:
    """Check one schedule from the panel or the saved file and keep only known fields."""
    kind = d.get("kind")
    if kind not in KINDS:
        raise ValueError(T("err.bad_request"))
    wins = [{"app": str(w.get("app") or "")[:100], "title": str(w.get("title") or "")[:200], "id": int(w.get("id") or 0)}
            for w in d.get("windows") or []][:50]
    if not wins:
        raise ValueError(T("err.pick_target"))
    out = {"id": d["id"] if re.fullmatch(r"[0-9a-f]{12}", str(d.get("id") or "")) else uuid.uuid4().hex[:12],
           "macro": str(d.get("macro") or ""), "windows": wins, "kind": kind, "on": bool(d.get("on", True)),
           "repeat": min(max(int(d.get("repeat") or 1), 1), 100000), "speed": min(max(float(d.get("speed") or 1), .25), 4.0),
           "stagger": min(max(float(d.get("stagger") or 0), 0.0), MAX_STAGGER),
           "gap": min(max(float(d.get("gap") or 0), 0.0), MAX_STAGGER)}
    if kind == "once":
        out["at"] = float(d["at"])
    elif kind == "daily":
        times = sorted({t for t in map(str, d.get("times") or []) if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t)})
        days = sorted({int(x) for x in d.get("days") or [] if 0 <= int(x) <= 6})
        if not times or not days:
            raise ValueError(T("err.sched_time"))
        out.update(times=times[:24], days=days)
    else:
        every = float(d.get("every") or 0) or float(d.get("minutes") or 0) * 60     # files up to 0.9.3 and 1.0.0 hold minutes
        out["every"] = min(max(round(every), MIN_EVERY), MAX_EVERY)
        out["start"] = float(d.get("start") or now)
    return out


def next_time(s: dict, after: float) -> Optional[float]:
    """The first time later than the given moment, or None. Days are 0 to 6 from Monday."""
    if s["kind"] == "once":
        return s["at"] if s["at"] > after else None
    if s["kind"] == "every":
        return s["start"] if after < s["start"] else s["start"] + s["every"] * (int((after - s["start"]) // s["every"]) + 1)
    t = time.localtime(after)
    best = None
    for ahead in range(8):                              # mktime handles month ends and clock changes
        noon = time.localtime(time.mktime((t.tm_year, t.tm_mon, t.tm_mday + ahead, 12, 0, 0, 0, 0, -1)))
        if noon.tm_wday not in s["days"]:
            continue
        for hm in s["times"]:
            at = time.mktime((noon.tm_year, noon.tm_mon, noon.tm_mday, int(hm[:2]), int(hm[3:]), 0, 0, 0, -1))
            if at > after and (best is None or at < best):
                best = at
        if best:
            return best
    return None


def locate(wanted: List[dict], wins: List[Win]) -> List[int]:
    """The open window for each saved one, or 0. The same window first, then one with the same app and title."""
    found = [w["id"] if any(v.id == w["id"] and v.app == w["app"] and v.title == w["title"] for v in wins) else 0
             for w in wanted]
    for i, w in enumerate(wanted):
        if not found[i] and w["title"]:
            found[i] = next((v.id for v in wins if v.app == w["app"] and v.title == w["title"] and v.id not in found), 0)
    return found


def match(wanted: List[dict], wins: List[Win]) -> tuple:
    """Returns (window ids to run in, names of the windows that are not open)."""
    found = locate(wanted, wins)
    return [i for i in found if i], [w["title"] or "%s #%d" % (w["app"], w["id"]) for w, i in zip(wanted, found) if not i]


class Scheduler:
    def __init__(self, engine, clock: Callable[[], float] = time.time):
        self.e = engine
        self.clock = clock
        self.lock = threading.RLock()
        self.path = os.path.join(engine.store.folder, "schedules.json")
        self.items: Dict[str, dict] = {}
        self.waiting: Dict[str, float] = {}             # due, but a window is still busy
        self.running: Dict[str, List[dict]] = {}
        self.told = set()                               # skipped runs already reported
        self._load()

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        while True:
            try:
                self.tick()
            except Exception as e:                      # one bad schedule must not stop the others
                self.e.say(T("log.sched_error", err=str(e) or type(e).__name__), "error")
            time.sleep(.5)

    # ---------- storage ----------
    def _load(self) -> None:
        now = self.clock()
        try:
            with open(self.path, encoding="utf-8") as f:
                saved = json.load(f)
        except (OSError, ValueError):
            saved = []
        for d in saved if isinstance(saved, list) else []:
            try:
                s = clean(d, now)
                s["last"] = d.get("last") if isinstance(d.get("last"), dict) else None
                if s["last"] and s["last"].get("state") in ("running", "waiting"):
                    s["last"]["state"] = "stopped"      # the program was closed in the middle of it
                if s["on"] and s["kind"] == "once" and s["at"] < now:
                    s["on"], s["last"] = False, {"t": s["at"], "state": "missed"}
                s["next"] = next_time(s, now) if s["on"] else None
                self.items[s["id"]] = s
            except (ValueError, KeyError, TypeError):
                continue

    def _store(self) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(list(self.items.values()), f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)
        self.awake()

    # ---------- changes from the panel ----------
    def save(self, d: dict) -> dict:
        now = self.clock()
        with self.lock:
            s = clean(d, now)
            self.e.store.get(s["macro"])                # the script must exist
            if s["kind"] == "once" and s["on"] and s["at"] <= now:
                raise ValueError(T("err.sched_past"))
            if s["id"] not in self.items and len(self.items) >= LIMIT:
                raise ValueError(T("err.sched_many", n=LIMIT))
            if s["kind"] == "every":
                first = d.get("first")
                if first == "now" or not d.get("start"):
                    s["start"] = now
                elif first == "at" and s["on"] and s["start"] <= now:
                    raise ValueError(T("err.sched_past"))
            s["last"] = self.items.get(s["id"], {}).get("last")
            s["next"] = None if not s["on"] else now if s["kind"] == "every" and d.get("first") == "now" else next_time(s, now)
            self.waiting.pop(s["id"], None)
            self.items[s["id"]] = s
            self._store()
            return s

    def switch(self, sid: str, on: bool) -> dict:
        return self.save(dict(self.get(sid), on=on))

    def get(self, sid: str) -> dict:
        if sid not in self.items:
            raise KeyError(T("err.no_schedule"))
        return self.items[sid]

    def delete(self, sid: str) -> None:
        with self.lock:
            self.get(sid)
            del self.items[sid]
            self.waiting.pop(sid, None)
            self.running.pop(sid, None)
            self._store()

    def run_now(self, sid: str) -> None:
        with self.lock:
            self.get(sid)
            self.waiting.setdefault(sid, self.clock())
        self.tick()

    def uses(self, macro: str) -> int:
        return sum(s["macro"] == macro for s in self.items.values())

    def cancel_waiting(self) -> None:
        with self.lock:
            for sid in list(self.waiting):
                self._note(sid, "stopped")
            self.waiting.clear()

    def awake(self) -> None:
        """Keep the Mac from sleeping, only when asked to and only while something is scheduled."""
        self.e.b.keep_awake(bool(self.e.opts["awake"]) and any(s["on"] for s in self.items.values()))

    # ---------- the clock ----------
    def _note(self, sid: str, state: str, **more) -> None:
        self.items[sid]["last"] = dict(more, t=self.clock(), state=state)

    def tick(self) -> None:
        now = self.clock()
        with self.lock:
            changed = False
            for sid, jobs in list(self.running.items()):
                if all(j["state"] != "running" for j in jobs):
                    states = {j["state"] for j in jobs}
                    self.items[sid]["last"]["state"] = "done" if states == {"done"} else "failed" if "failed" in states else "stopped"
                    del self.running[sid]
                    self.told.discard(sid)
                    changed = True
            for sid, s in self.items.items():
                due = s["next"]
                if not s["on"] or due is None or now < due:
                    continue
                s["next"] = next_time(s, now)
                if s["next"] is None:
                    s["on"] = False
                changed = True
                if now - due > GRACE:
                    self._note(sid, "missed")
                    self.e.say(T("log.sched_missed", name=self._name(s)), "warn")
                elif sid in self.waiting or sid in self.running:
                    if sid not in self.told:            # once per run is enough
                        self.told.add(sid)
                        self.e.say(T("log.sched_overlap", name=self._name(s)), "warn")
                else:
                    self.waiting[sid] = now
            for sid, since in list(self.waiting.items()):
                changed |= self._try(sid, since, now)
            if changed:
                self._store()

    def _name(self, s: dict) -> str:
        try:
            return self.e.store.get(s["macro"])["name"]
        except (KeyError, ValueError):
            return "?"

    def _try(self, sid: str, since: float, now: float) -> bool:
        """Start it if every window is free. Returns whether the schedule changed."""
        s, e = self.items[sid], self.e
        ids, lost = match(s["windows"], e.windows())
        name = self._name(s)
        busy = [i for i in ids if e.jobs.get(i, {}).get("state") == "running"]
        if ids and (busy or e.recording or (e.detecting and e.detecting["running"])):
            if now - since <= PATIENCE:
                if (s.get("last") or {}).get("state") != "waiting":
                    self._note(sid, "waiting")
                    return True
                return False
            self._note(sid, "busy")
            e.say(T("log.sched_busy", name=name), "warn")
        elif not ids:
            self._note(sid, "nowindow")
            e.say(T("log.sched_nowindow", name=name, list=lost), "warn")
        else:
            try:
                e.play(s["macro"], ids, s["repeat"], s["speed"], s["stagger"], s["gap"])
                self.running[sid] = [e.jobs[i] for i in ids]
                self._note(sid, "running", n=len(ids))
                e.say(T("log.sched_run", name=name, n=len(ids)))
                if lost:
                    e.say(T("log.sched_lost", name=name, list=lost), "warn")
            except (ValueError, KeyError) as x:
                self._note(sid, "failed")
                e.say(T("log.sched_failed", name=name, err=x.args[0] if x.args else ""), "warn")
        del self.waiting[sid]
        return True

    def state(self, wins: List[Win]) -> List[dict]:
        with self.lock:
            return [dict(s, open=locate(s["windows"], wins)) for s in sorted(self.items.values(), key=lambda s: (not s["on"], s["next"] or 0, s["id"]))]
