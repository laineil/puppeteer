"""Windows, gestures and scripts. Positions are stored as fractions of the content area, so windows of different sizes still match."""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass, asdict
from .i18n import DEFAULT, T
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class Win:
    id: int
    pid: int
    app: str
    title: str
    x: float
    y: float
    w: float
    h: float
    away: bool = False          # on another desktop; it still takes background clicks and can be captured
    own: bool = False           # the panel itself: it can cover other windows, but is never controlled

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px < self.x + self.w and self.y <= py < self.y + self.h


@dataclass(frozen=True)
class Inset:
    """Parts of the window outside the app picture (title bar, side toolbar), in points."""
    top: float = 28
    right: float = 0

    def rect(self, win: Win) -> Tuple[float, float, float, float]:
        return (win.x, win.y + self.top,
                max(1.0, win.w - self.right), max(1.0, win.h - self.top))

    def to_rel(self, win: Win, px: float, py: float) -> Tuple[float, float]:
        x, y, w, h = self.rect(win)
        return (px - x) / w, (py - y) / h

    def to_abs(self, win: Win, rx: float, ry: float) -> Tuple[float, float]:
        x, y, w, h = self.rect(win)
        rx = min(max(rx, 0.0), 1.0)
        ry = min(max(ry, 0.0), 1.0)
        # keep 1 point of margin so that 1.0 does not fall just outside the window
        return min(x + rx * w, x + w - 1), min(y + ry * h, y + h - 1)

    def inside(self, win: Win, px: float, py: float) -> bool:
        rx, ry = self.to_rel(win, px, py)
        return 0 <= rx < 1 and 0 <= ry < 1


STEP_TYPES = ("gesture", "scroll", "key", "wait", "wait_image", "macro", "text")
MACRO_ID = r"[0-9a-f]{12}"
MAX_EXPANDED = 20000


def _num(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    if v != v:
        return default
    return min(max(v, lo), hi)


def clean_step(raw: dict) -> dict:
    """Check and normalize one step. Everything from the panel or an imported file goes through here."""
    t = raw.get("type")
    if t not in STEP_TYPES:
        raise ValueError(T("err.step_type", type=str(t)[:40]))
    s = {"type": t, "delay": round(_num(raw.get("delay"), 0, 3600, 0), 3)}
    if t == "gesture":
        pts = raw.get("points") or []
        if not pts:
            raise ValueError(T("err.no_points"))
        s["points"] = [[round(_num(p[0], 0, 600, 0), 3),
                        round(_num(p[1], 0, 1, 0), 5),
                        round(_num(p[2], 0, 1, 0), 5)] for p in pts]
        s["button"] = 1 if raw.get("button") == 1 else 0
    elif t == "scroll":
        s.update(x=round(_num(raw.get("x"), 0, 1, .5), 5),
                 y=round(_num(raw.get("y"), 0, 1, .5), 5),
                 dx=int(_num(raw.get("dx"), -5000, 5000, 0)),
                 dy=int(_num(raw.get("dy"), -5000, 5000, 0)))
    elif t == "key":
        s.update(code=int(_num(raw.get("code"), 0, 255, 0)),
                 flags=int(_num(raw.get("flags"), 0, 2 ** 32, 0)))
    elif t == "text":
        s["text"] = "".join(c for c in str(raw.get("text") or "") if c.isprintable())[:300]
        if not s["text"]:
            raise ValueError(T("err.no_text"))
    elif t == "macro":
        if not re.fullmatch(MACRO_ID, str(raw.get("id") or "")):
            raise ValueError(T("err.part_id"))
        s.update(id=raw["id"], times=int(_num(raw.get("times"), 1, 999, 1)))
    elif t == "wait_image":
        if not isinstance(raw.get("image"), str) or not raw["image"]:
            raise ValueError(T("err.no_image"))
        s.update(image=raw["image"],
                 ref=[int(_num(raw["ref"][0], 1, 20000, 1)),
                      int(_num(raw["ref"][1], 1, 20000, 1))],
                 threshold=round(_num(raw.get("threshold"), .5, .999, .88), 3),
                 timeout=round(_num(raw.get("timeout"), 1, 3600, 30), 1),
                 then="continue" if raw.get("then") == "continue" else "click",
                 on_timeout=raw.get("on_timeout")
                 if raw.get("on_timeout") in ("stop", "skip", "restart") else "stop")
    return s


DAY = 86400.0


def clean_run(d) -> dict:
    """How a script is run: kept with the script, so that it comes back with the same settings."""
    d = d if isinstance(d, dict) else {}

    def num(key: str, low: float, high: float, other: float) -> float:
        try:
            v = float(d.get(key, other))
        except (TypeError, ValueError):
            v = other
        return min(max(v, low), high) if v == v else other
    return {"mode": d.get("mode") if d.get("mode") in ("count", "time", "endless") else "count",
            "times": int(num("times", 1, 100000, 1)), "secs": num("secs", 0, 7 * DAY, 0), "gap": num("gap", 0, DAY, 0),
            "speed": num("speed", .25, 4, 1), "stagger": num("stagger", 0, DAY, 0),
            "windows": [{"app": str(w.get("app") or "")[:100], "title": str(w.get("title") or "")[:200], "id": int(w.get("id") or 0)}
                        for w in d.get("windows") or [] if isinstance(w, dict)][:50]}


class MacroStore:
    """One JSON file per script. File names are random IDs and the script name is stored inside, so any language works."""

    def __init__(self, folder: str):
        self.folder = folder
        self._io = threading.RLock()
        os.makedirs(folder, exist_ok=True)
        self._listed = (None, [])
        self.lang = DEFAULT                 # language used for automatic names

    def _path(self, mid: str) -> str:
        if not re.fullmatch(MACRO_ID, mid or ""):
            raise KeyError(T("err.script_id"))
        return os.path.join(self.folder, mid + ".json")

    def save(self, macro: dict) -> dict:
        with self._io:
            return self._save(macro)

    def set_run(self, mid: str, run: dict) -> dict:
        """Remember the run settings. This is not an edit, so the date and the order in the list stay."""
        with self._io:
            self._write(dict(self.get(mid), run=clean_run(run)))
            return self.get(mid)["run"]

    def _save(self, macro: dict) -> dict:
        mid = macro.get("id") or uuid.uuid4().hex[:12]
        name = self._free_name(str(macro.get("name") or "").strip()[:60] or T("name.untitled").to(self.lang), mid)
        try:                                # an existing script stays in its folder; only move() changes that
            old = self.get(mid)
            folder, run = old.get("folder") or "", old.get("run")
        except KeyError:
            folder, run = macro.get("folder") if macro.get("folder") in self.folders() else "", macro.get("run")
        out = {"id": mid, "version": 1, "name": name, "folder": folder, "updated": time.time(),
               "steps": [clean_step(s) for s in macro.get("steps", [])]}
        if run:
            out["run"] = clean_run(run)
        self._check_parts(out)
        self._write(out)
        return out

    def _write(self, out: dict) -> None:
        path = self._path(out["id"])
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        self._listed = (None, [])

    # ---------- folders: a name on each script, plus a list so that empty folders are kept ----------
    def folders(self) -> List[str]:
        try:
            with open(os.path.join(self.folder, "folders.json"), encoding="utf-8") as f:
                names = [n for n in json.load(f) if isinstance(n, str) and n]
        except (OSError, ValueError, TypeError):
            names = []
        return list(dict.fromkeys(names))

    def _keep_folders(self, names: List[str]) -> None:
        path = os.path.join(self.folder, "folders.json")
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(names, f, ensure_ascii=False)
        os.replace(path + ".tmp", path)
        self._listed = (None, [])

    def _folder_name(self, name: str, old: str = "") -> str:
        name = re.sub(r"\s+", " ", str(name or "")).strip()[:40]
        if not name:
            raise ValueError(T("err.folder_name"))
        if name != old and name in self.folders():
            raise ValueError(T("err.folder_same", name=name))
        return name

    def add_folder(self, name: str) -> str:
        name = self._folder_name(name)
        self._keep_folders(self.folders() + [name])
        return name

    def rename_folder(self, old: str, new: str) -> str:
        names = self.folders()
        if old not in names:
            raise KeyError(T("err.no_folder"))
        new = self._folder_name(new, old)
        self._keep_folders([new if n == old else n for n in names])
        self._refile(lambda m: m.get("folder") == old, new)
        return new

    def delete_folder(self, name: str) -> int:
        """Remove the folder only. Its scripts stay and go back to the unsorted ones."""
        names = self.folders()
        if name not in names:
            raise KeyError(T("err.no_folder"))
        self._keep_folders([n for n in names if n != name])
        return self._refile(lambda m: m.get("folder") == name, "")

    def move(self, mid: str, folder: str) -> None:
        if folder and folder not in self.folders():
            raise KeyError(T("err.no_folder"))
        self.get(mid)
        self._refile(lambda m: m["id"] == mid, folder)

    def _refile(self, pick, folder: str) -> int:
        with self._io:
            found = [m for m in self._all() if pick(m)]
            for m in found:
                self._write(dict(m, folder=folder))         # the date stays, so the order in the list does not change
        return len(found)

    # ---------- combined scripts: a step can refer to another script ----------
    def _check_parts(self, macro: dict) -> None:
        """Every referenced script must exist and must not lead back to itself, or it would never finish."""
        def walk(steps, trail):
            for s in steps:
                if s["type"] != "macro":
                    continue
                if s["id"] in trail:
                    raise ValueError(T("err.self"))
                try:
                    part = self.get(s["id"])
                except KeyError:
                    raise ValueError(T("err.part_gone"))
                walk(part["steps"], trail + (s["id"],))
        walk(macro["steps"], (macro["id"],))

    def used_by(self, mid: str) -> List[str]:
        """Combined scripts that refer to this one directly."""
        return [m["name"] for m in self._all()
                if any(s["type"] == "macro" and s["id"] == mid for s in m["steps"])]

    def expand(self, mid: str) -> List[dict]:
        """Flatten a combined script into actual steps. Each one carries top (its outermost step number),
        where (which part it is in) and start (where that part begins)."""
        flat: List[dict] = []

        def walk(macro, top, where, trail):
            start = len(flat)
            total = len(macro["steps"])
            for i, s in enumerate(macro["steps"]):
                t = i if top is None else top
                here = T("job.part_step", part=where, i=i + 1, total=total) if where else ""
                if s["type"] != "macro":
                    flat.append({"s": s, "top": t, "where": here, "start": start})
                else:
                    if s["id"] in trail:
                        raise ValueError(T("err.self"))
                    part = self.get(s["id"])
                    for k in range(s["times"]):
                        name = T("job.part_n" if s["times"] > 1 else "job.part",
                                 name=part["name"], k=k + 1, n=s["times"])
                        flat.append({"s": {"type": "wait", "delay": s["delay"]}, "top": t,
                                     "where": name, "start": len(flat)})
                        walk(part, t, name, trail + (s["id"],))
                if len(flat) > MAX_EXPANDED:
                    raise ValueError(T("err.too_long", n=MAX_EXPANDED))

        macro = self.get(mid)
        walk(macro, None, "", (mid,))
        return flat

    def export(self, mid: str) -> dict:
        """Export together with every referenced script, so it works on another computer."""
        parts: Dict[str, dict] = {}

        def collect(macro):
            for s in macro["steps"]:
                if s["type"] == "macro" and s["id"] not in parts:
                    parts[s["id"]] = self.get(s["id"])
                    collect(parts[s["id"]])
        macro = self.get(mid)
        if macro.get("run"):                # window names mean nothing on another computer
            macro["run"]["windows"] = []
        collect(macro)
        return dict(macro, parts=list(parts.values())) if parts else macro

    def import_(self, data: dict) -> dict:
        """Import as new scripts, including the bundled ones. Nothing existing is overwritten."""
        parts = {p["id"]: p for p in data.get("parts") or []}
        new_id: Dict[str, str] = {}

        def put(macro, trail):
            steps = []
            for s in macro.get("steps", []):
                if s.get("type") == "macro" and s.get("id") in parts:
                    if s["id"] in trail:
                        raise ValueError(T("err.import_loop"))
                    if s["id"] not in new_id:
                        new_id[s["id"]] = put(parts[s["id"]], trail + (s["id"],))["id"]
                    s = dict(s, id=new_id[s["id"]])
                steps.append(s)
            return self.save({"name": macro.get("name"), "steps": steps, "run": macro.get("run")})
        return put(data, ())

    def _free_name(self, name: str, mid: str) -> str:
        """Scripts with the same name cannot be told apart in lists, so add a number."""
        used = {m["name"] for m in self._all() if m["id"] != mid}
        if name not in used:
            return name
        n = 2
        while "%s %d" % (name[:56], n) in used:
            n += 1
        return "%s %d" % (name[:56], n)

    def _all(self) -> List[dict]:
        out = []
        for fn in os.listdir(self.folder):
            if re.fullmatch(MACRO_ID + r"\.json", fn):
                try:
                    m = self.get(fn[:-5])
                    m["steps"], m["name"], m["id"]
                    out.append(m)
                except (ValueError, KeyError, TypeError):
                    continue
        return out

    def _seconds(self, mid: str) -> Optional[float]:
        """Approximate length, not counting waits for an image."""
        try:
            return round(sum(f["s"]["delay"] + (f["s"]["points"][-1][0] if f["s"]["type"] == "gesture" else 0)
                             for f in self.expand(mid)), 1)
        except (ValueError, KeyError):
            return None

    def get(self, mid: str) -> dict:
        try:
            with open(self._path(mid), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            raise KeyError(T("err.no_script"))

    def delete(self, mid: str) -> None:
        users = self.used_by(mid)
        if users:
            raise ValueError(T("err.in_use", names=users))
        try:
            os.remove(self._path(mid))
            self._listed = (None, [])
        except FileNotFoundError:
            raise KeyError(T("err.no_script"))

    def list(self) -> List[dict]:
        """The panel asks every 0.7 seconds, so files are only read again when the folder changed."""
        stamp = os.stat(self.folder).st_mtime_ns
        if stamp == self._listed[0]:
            return self._listed[1]
        out = [{"id": m["id"], "name": m["name"], "updated": m.get("updated", 0),
                "folder": m.get("folder") or "", "count": len(m["steps"]), "secs": self._seconds(m["id"]),
                "parts": sum(1 for s in m["steps"] if s["type"] == "macro")} for m in self._all()]
        out.sort(key=lambda m: -m["updated"])
        self._listed = (stamp, out)
        return out
