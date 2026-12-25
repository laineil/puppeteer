"""Schedules: next run times, finding windows again, waiting, and what survives a restart."""
import time

import pytest

from puppeteer.engine import Engine
from puppeteer.fake import FakeBackend
from puppeteer.model import MacroStore, Win
from puppeteer.schedule import GRACE, PATIENCE, Scheduler, locate, match, next_time

TAP = {"type": "gesture", "delay": 0, "points": [[0, .5, .5], [.05, .5, .5]]}
ALL = [0, 1, 2, 3, 4, 5, 6]


def at(y, mo, d, h=0, mi=0):
    return time.mktime((y, mo, d, h, mi, 0, 0, 0, -1))


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def env(tmp_path):
    b = FakeBackend(4)
    e = Engine(b, MacroStore(str(tmp_path)))
    e.set_opts({"lang": "en"}, save=False)
    c = Clock(at(2026, 12, 25, 18, 0))                  # a Friday
    e.sched = Scheduler(e, c)
    return e, b, c, e.store.save({"name": "Mail", "steps": [TAP]})


def ref(b, *ids):
    return [{"app": w.app, "title": w.title, "id": w.id} for w in b.wins if w.id in ids]


def settle(e, sec=5):
    end = time.time() + sec
    while time.time() < end and any(j["state"] == "running" for j in e.jobs.values()):
        time.sleep(.01)
    e.sched.tick()


def ran(b):
    return {w: sum(g[1] == "down" for g in v) for w, v in b.got.items() if v}


def test_next_time_for_each_kind():
    now = at(2026, 12, 25, 18, 0)
    daily = {"kind": "daily", "times": ["08:00", "20:30"], "days": ALL}
    assert next_time(daily, now) == at(2026, 12, 25, 20, 30)
    assert next_time(daily, at(2026, 12, 25, 20, 30)) == at(2026, 12, 26, 8, 0)
    assert next_time(dict(daily, days=[4]), at(2026, 12, 25, 21, 0)) == at(2027, 1, 1, 8, 0)     # next Friday, over new year
    assert next_time(dict(daily, days=[0]), now) == at(2026, 12, 28, 8, 0)
    every = {"kind": "every", "minutes": 90, "start": now}
    assert next_time(every, now) == now + 5400
    assert next_time(every, now + 5400) == now + 10800 and next_time(every, now + 20000) == now + 21600
    assert next_time({"kind": "once", "at": now}, now) is None


def test_runs_in_chosen_windows_once(env):
    e, b, c, m = env
    s = e.sched.save({"macro": m["id"], "windows": ref(b, 102, 104), "kind": "once", "at": c.t + 60})
    e.sched.tick()
    assert not ran(b)
    c.t += 61
    e.sched.tick()
    settle(e)
    assert ran(b) == {102: 1, 104: 1}
    s = e.sched.get(s["id"])
    assert (s["on"], s["next"], s["last"]["state"], s["last"]["n"]) == (False, None, "done", 2)
    c.t += 3600
    e.sched.tick()
    assert ran(b) == {102: 1, 104: 1}


def test_repeats_and_can_be_switched_off(env):
    e, b, c, m = env
    s = e.sched.save({"macro": m["id"], "windows": ref(b, 101), "kind": "every", "minutes": 30, "repeat": 2})
    for _ in range(3):
        c.t += 1800
        e.sched.tick()
        settle(e)
    assert ran(b) == {101: 6}
    e.sched.switch(s["id"], False)
    c.t += 7200
    e.sched.tick()
    assert ran(b) == {101: 6} and e.sched.get(s["id"])["next"] is None
    assert e.sched.switch(s["id"], True)["next"] == c.t + 1800          # counts again from now


def test_finds_windows_after_the_game_was_reopened(env):
    e, b, c, m = env
    e.sched.save({"macro": m["id"], "windows": ref(b, 101, 102, 103), "kind": "once", "at": c.t + 60})
    a, d = b.wins[0], b.wins[1]
    b.wins = [Win(201, 9, a.app, a.title, a.x, a.y, a.w, a.h), Win(202, 9, d.app, d.title, d.x, d.y, d.w, d.h)]
    b.got.update({201: [], 202: []})
    b.marks.update({201: [], 202: []})
    c.t += 60
    e.sched.tick()
    settle(e)
    assert ran(b) == {201: 1, 202: 1}
    assert any("Demo 3" in line["text"] for line in e.log)              # the one that is not open is named


def test_untitled_windows_only_match_the_same_window():
    wins = [Win(5, 1, "Game", "", 0, 0, 9, 9), Win(6, 1, "Game", "", 0, 0, 9, 9)]
    assert match([{"app": "Game", "title": "", "id": 6}], wins) == ([6], [])
    assert match([{"app": "Game", "title": "", "id": 7}], wins) == ([], ["Game #7"])
    twins = [Win(5, 1, "Game", "A", 0, 0, 9, 9), Win(6, 1, "Game", "A", 0, 0, 9, 9)]
    assert locate([{"app": "Game", "title": "A", "id": 9}, {"app": "Game", "title": "A", "id": 5}], twins) == [6, 5]    # never the same one twice


def test_waits_for_a_busy_window_then_gives_up(env):
    e, b, c, m = env
    slow = e.store.save({"name": "Long", "steps": [{"type": "wait", "delay": 500}, TAP]})
    s = e.sched.save({"macro": m["id"], "windows": ref(b, 101), "kind": "once", "at": c.t + 60})
    e.play(slow["id"], [101])
    c.t += 60
    e.sched.tick()
    assert e.sched.get(s["id"])["last"]["state"] == "waiting" and not ran(b)
    e.stop_job(101)
    settle(e)
    settle(e)
    assert ran(b) == {101: 1}
    s = e.sched.save({"macro": m["id"], "windows": ref(b, 102), "kind": "once", "at": c.t + 60})
    e.play(slow["id"], [102])
    c.t += 60
    e.sched.tick()
    c.t += PATIENCE + 1
    e.sched.tick()
    assert e.sched.get(s["id"])["last"]["state"] == "busy" and not e.sched.waiting
    e.stop_all()


def test_missed_runs_are_not_made_up_for(env, tmp_path):
    e, b, c, m = env
    s = e.sched.save({"macro": m["id"], "windows": ref(b, 101), "kind": "daily", "times": ["20:00"], "days": ALL})
    c.t = at(2026, 12, 25, 20, 0) + GRACE + 1                           # the Mac was asleep
    e.sched.tick()
    assert not ran(b) and e.sched.get(s["id"])["last"]["state"] == "missed"
    assert e.sched.get(s["id"])["next"] == at(2026, 12, 26, 20, 0)
    once = e.sched.save({"macro": m["id"], "windows": ref(b, 101), "kind": "once", "at": c.t + 60})
    c.t += 86400
    again = Scheduler(e, c)                                             # restarted a day later
    assert again.items[once["id"]]["on"] is False and again.items[once["id"]]["last"]["state"] == "missed"
    assert again.items[s["id"]]["next"] == at(2026, 12, 27, 20, 0)
    assert [x["name"] for x in e.store.list()] == ["Mail"]              # the schedule file is not a script


def test_run_now_stop_all_and_awake(env):
    e, b, c, m = env
    s = e.sched.save({"macro": m["id"], "windows": ref(b, 103), "kind": "daily", "times": ["07:00"], "days": [2]})
    assert b.awake is False
    e.set_opts({"awake": True}, save=False)
    assert b.awake is True
    e.sched.run_now(s["id"])
    settle(e)
    assert ran(b) == {103: 1} and e.sched.get(s["id"])["next"] == at(2026, 12, 30, 7, 0)
    slow = e.store.save({"name": "Long", "steps": [{"type": "wait", "delay": 500}]})
    e.play(slow["id"], [103])
    e.sched.run_now(s["id"])
    e.stop_all()
    assert not e.sched.waiting and e.sched.get(s["id"])["last"]["state"] == "stopped"
    e.sched.switch(s["id"], False)
    assert b.awake is False
    assert e.sched.uses(m["id"]) == 1
    e.sched.delete(s["id"])
    assert e.sched.uses(m["id"]) == 0 and e.state()["schedules"] == []


@pytest.mark.parametrize("bad", [
    {"kind": "daily", "times": ["25:00"], "days": [1]}, {"kind": "daily", "times": ["08:00"], "days": []},
    {"kind": "once", "at": 1000}, {"kind": "weekly"}, {"kind": "every", "minutes": 5, "windows": []}])
def test_bad_schedules_are_refused(env, bad):
    e, b, c, m = env
    with pytest.raises(ValueError):
        e.sched.save(dict({"macro": m["id"], "windows": ref(b, 101)}, **bad))
    with pytest.raises(KeyError):
        e.sched.save({"macro": "0" * 12, "windows": ref(b, 101), "kind": "every", "minutes": 5})
    assert e.sched.items == {}
