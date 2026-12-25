"""What the person has told the AI. It is kept between tasks, so that the same question is not asked twice."""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from typing import Dict, List

LIMIT = 80                  # notes kept, the oldest go first
ROOM = 6000                 # characters of notes sent along with a task
# Answers to such questions are never written down (the escapes are the Chinese words)
SECRET = re.compile("pass ?(word|code|phrase)|(verification|security|login|one-time) code|card number|\\bpin\\b|\\bcvv\\b|"
                    "\u5bc6\u78bc|\u9a57\u8b49\u78bc|\u5b89\u5168\u78bc|\u5361\u865f", re.I)


class Notes:
    def __init__(self, folder: str):
        self.path = os.path.join(folder, "ai-notes.json")
        self.lock = threading.Lock()
        self.items: List[Dict] = []
        try:
            with open(self.path, encoding="utf-8") as f:
                self.items = [self._clean(d) for d in json.load(f) if isinstance(d, dict) and d.get("a") is not None][-LIMIT:]
        except (OSError, ValueError, TypeError):
            pass

    @staticmethod
    def _clean(d: Dict) -> Dict:
        return {"id": str(d.get("id") or uuid.uuid4().hex[:12])[:12], "t": float(d.get("t") or time.time()),
                "kind": d.get("kind") if d.get("kind") in ("ask", "no", "told") else "told",
                "app": str(d.get("app") or "")[:100], "goal": str(d.get("goal") or "")[:300],
                "q": str(d.get("q") or "").strip()[:600], "a": str(d.get("a") or "").strip()[:1000]}

    def _save(self) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.items, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def add(self, kind: str, a: str, q: str = "", goal: str = "", app: str = "") -> bool:
        if SECRET.search(q) or SECRET.search(a) or kind != "ask" and not a.strip():
            return False
        n = self._clean({"kind": kind, "a": a, "q": q, "goal": goal, "app": app})
        with self.lock:
            self.items = [i for i in self.items if (i["kind"], i["app"], i["goal"], i["q"], i["a"] if kind == "told" else "")
                          != (n["kind"], n["app"], n["goal"], n["q"], n["a"] if kind == "told" else "")][-LIMIT + 1:] + [n]
            self._save()
        return True

    def remove(self, nid: str) -> None:
        """Forget one note, or all of them when no number is given."""
        with self.lock:
            self.items = [i for i in self.items if nid and i["id"] != nid]
            self._save()

    def about(self, app: str, goal: str) -> List[str]:
        """The notes for a task, as lines for the AI. Those from the same task matter most, then the newest."""
        goal = goal[:300]
        out, room = [], ROOM
        for i in sorted((i for i in self.items if i["app"] in ("", app)), key=lambda i: (i["goal"] == goal, i["t"]), reverse=True):
            said = i["a"] or "Yes."
            line = ('- The user told you: "%s"' % said if i["kind"] == "told" else
                    '- You wanted to: "%s" The user refused and said: "%s"' % (i["q"], said) if i["kind"] == "no" else
                    '- You asked: "%s" The user answered: "%s"' % (i["q"], said))
            if i["goal"] and i["goal"] != goal:
                line += ' (That was for the task "%s".)' % i["goal"][:120]
            room -= len(line)
            if room < 0:
                break
            out.append(line)
        return out[::-1]
