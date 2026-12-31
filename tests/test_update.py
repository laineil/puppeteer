"""Looking for a newer version, with a pretended GitHub."""
import hashlib
import io
import json
import os
import re
import subprocess
import threading
import time
import urllib.error

import pytest

from puppeteer import __version__, app, update
from puppeteer.update import FILES, LATEST, Updater, number

DATA = os.urandom(900_000)


def release(version="2.10.0", data=DATA, **change):
    """The parts of GitHub's answer that matter, in the form it really has."""
    a = {"name": "Puppeteer-%s.pkg" % version, "size": len(data), "state": "uploaded", "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
         "browser_download_url": "%sv%s/Puppeteer-%s.pkg" % (FILES, version, version)}
    return {"tag_name": "v" + version, "draft": False, "prerelease": False, "assets": [{"name": "notes.txt", "size": 3}, dict(a, **change)]}


class Hub:
    """Answers like GitHub. slow holds the download until it is released."""

    def __init__(self, answer, data=DATA):
        self.answer, self.data, self.asked, self.slow = answer, data, [], None

    def __call__(self, url):
        self.asked.append(url)
        if url != LATEST:
            if self.slow:
                self.slow.wait(5)
            return io.BytesIO(self.data)
        if isinstance(self.answer, Exception):
            raise self.answer
        return io.BytesIO(json.dumps(self.answer).encode())


def http(code):
    return urllib.error.HTTPError(LATEST, code, "no", {}, None)


def until(u, *steps):
    end = time.monotonic() + 5
    while u.state()["step"] not in steps:
        assert time.monotonic() < end, u.state()
        time.sleep(.005)
    return u.state()


@pytest.fixture
def make(tmp_path):
    def new(answer, data=DATA, now="2.9.1"):
        hub, ran = Hub(answer, data), []
        u = Updater(str(tmp_path / "Updates"), now, hub, lambda cmd, **k: ran.append(cmd))
        u.hub, u.ran, u.path = hub, ran, tmp_path / "Updates"
        return u
    return new


def test_versions_are_compared_as_numbers():
    assert number("v2.10.0") > number("2.9.9") > number("2.9") and number("2.1") == number("v2.1.0")
    for bad in ("", "v", "2.x", "latest", "2.1/../../x"):
        with pytest.raises(ValueError):
            number(bad)
    assert number(__version__)


def test_a_newer_version_is_downloaded_checked_and_opened(make):
    u = make(release())
    assert u.state()["step"] == "" and not u.hub.asked                          # nothing is asked before the button is pressed
    u.check()
    s = until(u, "found")
    assert (s["version"], s["size"], s["error"]) == ("2.10.0", len(DATA), None) and s["page"].endswith("/releases/tag/v2.10.0")
    u.install()
    assert until(u, "ready")["error"] is None
    file = u.path / "Puppeteer-2.10.0.pkg"
    assert file.read_bytes() == DATA and u.ran == [["/usr/bin/open", str(file)]] and os.listdir(u.path) == [file.name]
    u.install()                                                                 # once more: the file is there, only open it
    time.sleep(.05)
    until(u, "ready")
    assert len(u.hub.asked) == 2 and len(u.ran) == 2


@pytest.mark.parametrize("answer", [release("2.9.1"), release("2.8"), http(404)])
def test_nothing_newer(make, answer):
    u = make(answer)
    u.check()
    assert until(u, "newest")["error"] is None and u.state()["version"] is None


@pytest.mark.parametrize("answer,key", [
    (http(403), "err.up_busy"), (http(500), "err.up_net"), (urllib.error.URLError("no network"), "err.up_net"), ({"odd": 1}, "err.up_net"),
    ({"tag_name": "v3.0", "assets": []}, "err.up_none"), (release(name="Other-2.10.0.pkg"), "err.up_none"),
    (release(digest=None), "err.up_none"), (release(browser_download_url="https://example.com/Puppeteer-2.10.0.pkg"), "err.up_none")])
def test_a_check_that_fails_says_why_and_can_be_repeated(make, answer, key):
    u = make(answer)
    u.check()
    end = time.monotonic() + 5
    while not u.state()["error"] and time.monotonic() < end:
        time.sleep(.005)
    assert (u.state()["step"], u.state()["error"].key) == ("", key)
    u.hub.answer = release()
    u.check()
    assert until(u, "found")["error"] is None


@pytest.mark.parametrize("data", [DATA[:-1], DATA + b"x", b"y" + DATA[1:], b""])
def test_a_wrong_file_is_never_opened(make, data):
    u = make(release(), data)
    u.check()
    until(u, "found")
    u.install()
    while not u.state()["error"]:
        time.sleep(.005)
    assert (u.state()["step"], u.state()["error"].key) == ("found", "err.up_broken") and u.ran == [] and os.listdir(u.path) == []


def test_a_download_can_be_cancelled_and_runs_only_once(make):
    u = make(release())
    u.check()
    until(u, "found")
    u.hub.slow = threading.Event()
    assert u.install() and not u.install() and not u.check()
    u.cancel()
    u.hub.slow.set()
    assert until(u, "found")["error"] is None and u.ran == [] and os.listdir(u.path) == []


def test_an_installer_that_does_not_open_leaves_the_button_working(make):
    u = make(release())
    u.check()
    until(u, "found")

    def fail(cmd, **k):
        raise subprocess.CalledProcessError(1, cmd)
    u.run = fail
    u.install()
    while not u.state()["error"]:
        time.sleep(.005)
    assert u.state()["step"] == "found"


def test_installers_that_were_used_are_removed(make):
    u = make(release())
    u.tidy()                                                                    # no folder yet
    u.path.mkdir()
    for n in ("Puppeteer-2.9.0.pkg", "Puppeteer-2.9.1.pkg", "Puppeteer-2.10.0.pkg", "Puppeteer-2.10.0.pkg.part"):
        (u.path / n).write_text("x")
    u.tidy()
    assert os.listdir(u.path) == ["Puppeteer-2.10.0.pkg"]


def test_downloads_go_with_the_app_when_it_is_removed():
    assert any(update.FOLDER.startswith(p + "/") for p in app.LEFTOVERS)
    readme = open(os.path.join(os.path.dirname(os.path.dirname(app.__file__)), "README.md"), encoding="utf-8").read()
    assert re.search(r"https://github\.com/%s/releases" % update.REPO, readme)
