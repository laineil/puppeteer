"""How a script is run: rounds, pauses, time limits, settings kept with the script, and windows on other desktops."""
import json
import time
from dataclasses import replace

import pytest

from puppeteer.engine import Blocked, Engine
from puppeteer.fake import FakeBackend
from puppeteer.model import MacroStore, clean_run

TAP = {"type": "gesture", "delay": 0, "points": [[0, .5, .5], [.05, .5, .5]]}


@pytest.fixture
def env(tmp_path):
    b = FakeBackend(3)
    e = Engine(b, MacroStore(str(tmp_path)))
    e.set_opts({"lang": "en"}, save=False)
    return e, b, e.store.save({"name": "Tap", "steps": [TAP]})


def until(cond, sec=8):
    end = time.time() + sec
    while time.time() < end:
        if cond():
            return True
        time.sleep(.01)
    return False


def done(e, *ids):
    return until(lambda: all(e.jobs[i]["state"] != "running" for i in ids))


def taps(b, wid):
    return sum(g[1] == "down" for g in b.got[wid])


def test_pause_between_rounds(env):
    e, b, m = env
    t = time.monotonic()
    e.play(m["id"], [101], repeat=3, gap=.5)
    assert until(lambda: e.jobs[101]["round"] == 2 and e.jobs[101]["step"] == 0)
    assert taps(b, 101) == 1 and 0 < e.jobs[101]["starts"] - time.time() <= .5
    assert done(e, 101) and taps(b, 101) == 3
    assert 1.0 < time.monotonic() - t < 1.9             # two pauses, none after the last round


def test_runs_for_a_set_time_and_finishes_the_round(env):
    e, b, m = env
    e.play(m["id"], [101], repeat=5, gap=.3, duration=.9)
    assert done(e, 101) and 2 <= taps(b, 101) <= 4 and e.jobs[101]["state"] == "done"
    two = e.store.save({"name": "Two", "steps": [TAP, dict(TAP, delay=.6)]})
    e.play(two["id"], [102], duration=.1)
    assert done(e, 102) and taps(b, 102) == 2           # never cut off in the middle
    e.play(m["id"], [103], repeat=2, gap=60, duration=30)
    t = time.monotonic()
    assert done(e, 103) and taps(b, 103) == 1 and time.monotonic() - t < 1      # no pointless waiting at the end


def test_stopping_during_the_pause(env):
    e, b, m = env
    e.play(m["id"], [101], repeat=0, gap=600)
    assert until(lambda: e.jobs[101]["round"] == 2)
    t = time.monotonic()
    e.stop_job(101)
    assert done(e, 101) and time.monotonic() - t < .5 and e.jobs[101]["state"] == "stopped"


def test_settings_stay_with_each_script(env):
    e, b, m = env
    s = e.store
    other = s.save({"name": "Other", "steps": [TAP]})
    order = [x["name"] for x in s.list()]
    s.set_run(m["id"], {"mode": "count", "times": 20, "gap": 600, "speed": 1, "windows": [{"app": "Demo Player", "title": "Demo 2", "id": 102, "x": 1}]})
    s.set_run(other["id"], {"mode": "endless"})
    assert [x["name"] for x in s.list()] == order       # not an edit
    s.save({"id": m["id"], "name": "New name", "steps": [TAP, TAP]})    # an edit from a panel that knows nothing about it
    r = MacroStore(s.folder).get(m["id"])["run"]
    assert (r["times"], r["gap"], r["windows"]) == (20, 600, [{"app": "Demo Player", "title": "Demo 2", "id": 102}])
    assert s.get(other["id"])["run"]["mode"] == "endless"
    copy = s.import_(json.loads(json.dumps(s.export(m["id"]))))
    assert copy["run"]["gap"] == 600 and copy["run"]["windows"] == []
    assert "run" not in s.save({"name": "Fresh", "steps": [TAP]})


def test_settings_are_checked():
    r = clean_run({"mode": "x", "times": -4, "gap": "nan", "speed": 99, "secs": None, "stagger": 1e9, "windows": ["a", {"app": 1}]})
    assert r == {"mode": "count", "times": 1, "secs": 0, "gap": 0, "speed": 4, "stagger": 86400, "windows": [{"app": "1", "title": "", "id": 0}]}
    assert clean_run(None)["times"] == 1


def leave(b, *ids):
    """The person switches to another desktop: these windows go to the end of the list."""
    b.wins = sorted((replace(w, away=w.id in ids) for w in b.wins), key=lambda w: w.away)


def test_scripts_go_on_when_the_person_switches_to_another_desktop(env):
    e, b, m = env
    e.play(m["id"], [101, 102], repeat=4, gap=.3)
    assert until(lambda: taps(b, 101) == 1)
    leave(b, 101, 102, 103)
    assert done(e, 101, 102) and (taps(b, 101), taps(b, 102)) == (4, 4)
    assert {e.jobs[i]["state"] for i in (101, 102)} == {"done"}
    assert {w["id"]: w["away"] for w in e.state()["windows"]}[101] is True
    e.play(m["id"], [103])                              # can also be started from there
    assert done(e, 103) and taps(b, 103) == 1


def test_real_clicks_never_count_for_a_window_on_another_desktop(env):
    e, b, m = env
    e.select(101, [102])
    leave(b, 101)
    e.set_sync(True)
    w = b.wins[-1]
    e.feed({"kind": "down", "button": 0, "x": w.x + 200, "y": w.y + 150, "t": 1})
    e.feed({"kind": "up", "button": 0, "x": w.x + 200, "y": w.y + 150, "t": 1.1})
    e._events.join()
    assert taps(b, 102) == 0
    for f in (e.arrange, e.dock):
        with pytest.raises(ValueError):
            f()
    e.set_opts({"mode": "foreground"}, save=False)
    e.play(m["id"], [101])                              # would pull the person over there
    assert done(e, 101) and e.jobs[101]["state"] == "failed" and taps(b, 101) == 0
    b.wins = [x for x in b.wins if x.id != 101]
    with pytest.raises(Blocked):
        e.win(101)


def three_taps(e, **more):
    tap = {"type": "gesture", "delay": .25, "points": [[0, .5, .5]]}
    return e.store.save(dict({"name": "taps", "steps": [tap, dict(tap), dict(tap)]}, **more))


def test_minimized_window_is_opened_again_and_nothing_is_skipped(env):
    e, b, _ = env
    e.play(three_taps(e)["id"], [102])
    assert until(lambda: taps(b, 102) == 1)
    b.minimize(102)
    assert until(lambda: e.jobs[102]["held"]) and "gain" in e.jobs[102]["note"]
    assert until(lambda: e.jobs[102]["state"] == "done"), e.jobs[102]
    assert taps(b, 102) == 3 and any(w.id == 102 for w in e.windows()) and not e.jobs[102]["held"]


def test_stop_works_while_waiting_for_a_window(env):
    e, b, _ = env
    b.reopen = lambda win: True                         # exists, but does not come back
    e.play(three_taps(e)["id"], [102])
    assert until(lambda: taps(b, 102) == 1)
    b.minimize(102)
    assert until(lambda: e.jobs[102]["held"])
    e.stop_job(102)
    assert until(lambda: e.jobs[102]["state"] == "stopped")


def test_closed_window_goes_on_with_the_next_round_after_reopening(env, monkeypatch):
    from puppeteer import engine
    monkeypatch.setattr(engine, "REOPEN", .5)
    e, b, _ = env
    old = e.win(102)
    b.wins = [replace(w, title=old.title) if w.id == 103 else w for w in b.wins]    # a neighbor with the same name
    e.play(three_taps(e)["id"], [102], repeat=2)
    job = e.jobs[102]
    assert until(lambda: taps(b, 102) == 1)
    b.wins = [w for w in b.wins if w.id != 102]
    assert until(lambda: job["held"]) and "Closed" in job["note"]
    time.sleep(1.2)
    assert job["state"] == "running" and not b.got[103]                             # the neighbor is not taken for it
    b.got[202], b.marks[202], b.scene[202], b.page[202] = [], [], 1, 0
    b.wins = b.wins + [replace(old, id=202, pid=990)]
    assert until(lambda: job["state"] == "done"), job
    assert job["round"] == 2 and taps(b, 202) == 3 and e.jobs[202] is job and 102 not in e.jobs and not b.got[103]


def test_closed_window_gives_up_after_a_while(env, monkeypatch):
    from puppeteer import engine
    monkeypatch.setattr(engine, "REOPEN_WAIT", .5)
    e, b, _ = env
    e.play(three_taps(e)["id"], [102], repeat=0)
    assert until(lambda: taps(b, 102) == 1)
    b.wins = [w for w in b.wins if w.id != 102]
    assert until(lambda: e.jobs[102]["state"] == "failed") and "The window was closed" in e.jobs[102]["note"]
    assert not e.jobs[102]["held"]
