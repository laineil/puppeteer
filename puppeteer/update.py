"""Looks for a newer version on GitHub and opens its installer. Only for the installed app.

Nothing is sent or downloaded until the person asks for it. A download is only used when its checksum is
the one that GitHub lists for that version.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import traceback
import urllib.error
import urllib.request
from typing import Callable, Optional

from . import __version__, ai, app
from .i18n import T

REPO = "laineil/puppeteer"
LATEST = "https://api.github.com/repos/%s/releases/latest" % REPO
FILES = "https://github.com/%s/releases/download/" % REPO
PAGES = "https://github.com/%s/releases" % REPO
FOLDER = os.path.join("~/Library/Caches", app.BUNDLE_ID, "Updates")
LIMIT = 500_000_000                                     # more than any installer will ever need


def number(version: str) -> tuple:
    """"v2.10.0" is newer than "2.9", so compare numbers and not text."""
    found = re.fullmatch(r"v?(\d+(?:\.\d+)*)", version.strip())
    if not found:
        raise ValueError("not a version: %r" % version[:40])
    parts = [int(x) for x in found.group(1).split(".")]
    while parts and not parts[-1]:                      # 2.1 and 2.1.0 are the same
        parts.pop()
    return tuple(parts)


def fetch(url: str):
    ask = urllib.request.Request(url, headers={"User-Agent": "Puppeteer/" + __version__, "Accept": "application/vnd.github+json, */*"})
    return urllib.request.urlopen(ask, timeout=30, context=ai._ssl())


class Stopped(Exception):
    pass


class Updater:
    """One step at a time: "" -> check -> newest or found -> load -> ready. A failure goes back to the step before."""

    def __init__(self, folder: str = FOLDER, now: str = __version__, get: Callable = fetch, run: Callable = subprocess.run):
        self.folder, self.now, self.get, self.run = folder, now, get, run
        self.lock = threading.Lock()
        self.step, self.error, self.percent = "", None, 0
        self.new: Optional[dict] = None                 # version, page, url, size and sha256 of the newer version
        self._stop = threading.Event()

    def state(self) -> dict:
        with self.lock:
            new = self.new or {}
            return {"step": self.step, "now": self.now, "error": self.error, "percent": self.percent,
                    "version": new.get("version"), "size": new.get("size"), "page": new.get("page")}

    def _start(self, step: str, job: Callable[[], str], back: str) -> bool:
        """Run a step in the background. Pressing the button twice does not start it twice."""
        with self.lock:
            if self.step in ("check", "load"):
                return False
            self.step, self.error, self.percent = step, None, 0
            self._stop.clear()

        def go():
            error, after = None, back
            try:
                after = job()
            except Stopped:
                pass
            except urllib.error.HTTPError as e:
                error = T("err.up_busy") if e.code in (403, 429) else T("err.up_net")
                traceback.print_exc()
            except Exception as e:                      # whatever it was, the button has to work again
                error = e.args[0] if e.args and isinstance(e.args[0], T) else T("err.up_net")
                traceback.print_exc()
            with self.lock:
                self.step, self.error = after, error
        threading.Thread(target=go, daemon=True).start()
        return True

    # ---------- is there something newer ----------
    def check(self) -> bool:
        return self._start("check", self._check, "")

    def _check(self) -> str:
        self.new = None
        try:
            with self.get(LATEST) as r:
                d = json.loads(r.read(2_000_000))
        except urllib.error.HTTPError as e:
            if e.code == 404:                           # nothing was ever published
                return "newest"
            raise
        version = str(d["tag_name"]).lstrip("v")
        if number(version) <= number(self.now):
            return "newest"
        new = {"version": version, "page": "%s/tag/%s" % (PAGES, d["tag_name"])}
        for a in d["assets"]:
            if (a["name"] == "Puppeteer-%s.pkg" % version and str(a["browser_download_url"]).startswith(FILES)
                    and re.fullmatch(r"sha256:[0-9a-f]{64}", a.get("digest") or "") and 0 < a["size"] < LIMIT):
                self.new = dict(new, url=a["browser_download_url"], size=a["size"], sha256=a["digest"][7:])
                return "found"
        raise ValueError(T("err.up_none", v=version))

    # ---------- download and hand over to the installer ----------
    def install(self) -> bool:
        if not self.new:
            return self.check()
        return self._start("load", self._load, "found")

    def cancel(self) -> None:
        self._stop.set()

    @property
    def file(self) -> str:
        return os.path.join(os.path.expanduser(self.folder), "Puppeteer-%s.pkg" % self.new["version"])

    def _good(self, path: str) -> bool:
        sha = hashlib.sha256()
        try:
            with open(path, "rb") as f:
                for data in iter(lambda: f.read(1 << 20), b""):
                    sha.update(data)
        except OSError:
            return False
        return sha.hexdigest() == self.new["sha256"]

    def _load(self) -> str:
        if not self._good(self.file):
            try:
                self._fetch()
            except urllib.error.URLError:
                raise
            except OSError as e:
                if e.errno is None or isinstance(e, (ConnectionError, TimeoutError)):
                    raise
                raise ValueError(T("err.up_save", err=e.strerror or e))
        self.percent = 100
        self.run(["/usr/bin/open", self.file], check=True, capture_output=True, timeout=30)
        return "ready"

    def _fetch(self) -> None:
        shutil.rmtree(os.path.dirname(self.file), ignore_errors=True)       # an older download is of no use any more
        os.makedirs(os.path.dirname(self.file))
        part, size, have, sha = self.file + ".part", self.new["size"], 0, hashlib.sha256()
        try:
            with self.get(self.new["url"]) as r, open(part, "wb") as f:
                while have <= size:
                    data = r.read(1 << 18)
                    if self._stop.is_set():
                        raise Stopped
                    if not data:
                        break
                    f.write(data)
                    sha.update(data)
                    have += len(data)
                    self.percent = min(99, have * 100 // size)
            if have != size or sha.hexdigest() != self.new["sha256"]:
                raise ValueError(T("err.up_broken"))
            os.replace(part, self.file)
        finally:
            if os.path.exists(part):
                os.remove(part)

    def tidy(self) -> None:
        """The installer of a version that is already in use only takes up space."""
        folder = os.path.expanduser(self.folder)
        for f in os.listdir(folder) if os.path.isdir(folder) else ():
            found = re.fullmatch(r"Puppeteer-([\d.]+)\.pkg", f)
            if self.step != "load" and (not found or number(found.group(1)) <= number(self.now)):
                os.remove(os.path.join(folder, f))


updater = Updater()
