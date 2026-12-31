import json
import os
import threading
import time

import pytest

from puppeteer import vision
from puppeteer.i18n import CATALOG
from puppeteer.engine import Engine
from puppeteer.fake import FakeBackend
from puppeteer.model import Inset, MacroStore, Win, clean_step


@pytest.fixture
def env(tmp_path):
    b = FakeBackend(4)
    e = Engine(b, MacroStore(str(tmp_path)))
    e.set_opts({"lang": "en"}, save=False)
    e.select(101, [102, 103])
    return e, b


def gesture(e, pts, t0=100.0, button=0):
    """pts: [(seconds, x, y), ...] in screen coordinates."""
    e.feed({"kind": "down", "button": button, "x": pts[0][1], "y": pts[0][2], "t": t0})
    for t, x, y in pts[1:-1]:
        e.feed({"kind": "drag", "button": button, "x": x, "y": y, "t": t0 + t})
    t, x, y = pts[-1]
    e.feed({"kind": "up", "button": button, "x": x, "y": y, "t": t0 + t})
    e._events.join()


def click(e, x, y, t0=100.0):
    gesture(e, [(0, x, y), (.08, x, y)], t0)


def kinds(b, wid):
    return [g[1] for g in b.got[wid]]


def wait(cond, sec=6):
    end = time.time() + sec
    while time.time() < end:
        if cond():
            return True
        time.sleep(.01)
    return False


def test_coordinates_scale_between_sizes():
    a, c = Win(1, 1, "a", "", 0, 0, 400, 328), Win(2, 2, "a", "", 500, 100, 800, 628)
    i = Inset(28, 0)
    assert i.to_abs(c, *i.to_rel(a, 200, 178)) == (900, 428)
    x, y = i.to_abs(c, 1.0, 1.0)
    assert c.contains(x, y)


def test_background_sync_hits_same_place(env):
    e, b = env
    e.set_sync(True)
    click(e, 120, 200)
    assert b.got[101] == [] and b.got[104] == []
    for wid in (102, 103):
        w = e.win(wid)
        assert kinds(b, wid) == ["down", "up"]
        assert b.got[wid][0][2:4] == pytest.approx((w.x + 100, w.y + 140))


def test_drag_is_followed(env):
    e, b = env
    e.set_sync(True)
    gesture(e, [(0, 100, 200), (.05, 150, 200), (.1, 200, 200), (.15, 260, 200)])
    assert kinds(b, 102) == ["down", "drag", "drag", "up"]


def test_ignores_titlebar_other_window_and_sync_off(env):
    e, b = env
    click(e, 120, 200)
    e.set_sync(True)
    click(e, 120, 70)            # title bar
    click(e, 620, 200)           # another window
    assert all(not v for v in b.got.values())


def test_unfollowing_every_window_keeps_the_main_one_and_stops_sync(env):
    e, b = env
    e.set_sync(True)
    main = e.master
    e.select(main, [])
    assert (e.master, e.followers, e.sync) == (main, [], False)
    click(e, 120, 200)
    assert not any(b.got.values())


def test_ignores_click_on_window_covering_master(env):
    e, b = env
    e.set_sync(True)
    b.wins.insert(0, Win(999, 1, "Safari", "", 0, 0, 900, 900))
    click(e, 120, 200)
    assert not b.got[102]


def test_stop_mid_drag_releases_button(env):
    e, b = env
    e.set_sync(True)
    e.feed({"kind": "down", "button": 0, "x": 120, "y": 200, "t": 1})
    e._events.join()
    e.stop_all()
    e.feed({"kind": "drag", "button": 0, "x": 130, "y": 200, "t": 1.1})
    e._events.join()
    assert kinds(b, 102) == ["down", "up"]


def test_foreground_sync_touches_each_and_returns(env):
    e, b = env
    e.set_opts({"mode": "foreground"})
    e.set_sync(True)
    b.pos = (120, 200)
    click(e, 120, 200)
    e._fg_queue.join()
    assert kinds(b, 102) == kinds(b, 103) == ["down", "up"]
    assert b.got[101] == []
    assert b.list_windows()[0].id == 101 and b.pos == (120, 200)


def test_foreground_never_clicks_wrong_window(env):
    e, b = env
    e.set_opts({"mode": "foreground"})
    e.set_sync(True)
    w = e.win(102)
    b.wins.insert(1, Win(999, 1, "Bank", "", w.x, w.y, w.w, w.h))
    b.got[999], b.marks[999] = [], []
    b.stuck.add(102)
    click(e, 120, 200)
    e._fg_queue.join()
    assert b.got[999] == [] and b.got[102] == [] and kinds(b, 103) == ["down", "up"]
    assert any("Covered by" in l["text"] for l in e.log)


def test_keyboard_off_by_default(env):
    e, b = env
    e.set_sync(True)
    k = {"kind": "key", "code": 0, "flags": 0, "down": True, "t": 1}
    e.feed(k); e._events.join()
    assert not b.got[102]
    e.set_opts({"keyboard": True})
    e.feed(k); e.feed(dict(k, down=False)); e._events.join()
    assert [g[1:4] for g in b.got[102]] == [("key", 0, True), ("key", 0, False)]
    b.focus(e.win(104))                      # not sent while another window has focus
    e.feed(k); e._events.join()
    assert len(b.got[102]) == 2


def test_record_and_replay_keeps_timing(env):
    e, b = env
    e.start_recording()
    click(e, 120, 200, 10.0)
    click(e, 300, 250, 10.58)
    gesture(e, [(0, 100, 200), (.1, 200, 200), (.2, 300, 200)], 11.0)
    m = e.stop_recording("Test")
    assert [round(s["delay"], 2) for s in m["steps"]] == [0, .5, .34]
    e.play(m["id"], [102, 104], speed=1)
    assert wait(lambda: all(e.jobs[i]["state"] == "done" for i in (102, 104)))
    for wid in (102, 104):
        assert kinds(b, wid) == ["down", "up", "down", "up", "down", "drag", "up"]
        g = b.got[wid]
        assert g[2][-1] - g[0][-1] == pytest.approx(.58, abs=.06)
    assert not b.got[103]


def test_hotkeys(env):
    e, b = env
    hot = lambda c: e.feed({"kind": "key", "code": c, "flags": 0xC0000, "down": True, "t": 1})
    hot(1); e._events.join(); assert e.sync
    hot(15); e._events.join(); assert e.recording
    click(e, 120, 200)
    hot(15); e._events.join(); assert e.recording is None and len(e.store.list()) == 1
    assert len(e.store.get(e.last_recorded)["steps"]) == 1      # the hotkey itself is not recorded
    hot(7); e._events.join(); assert not e.sync


def test_repeat_forever_and_stop(env):
    e, b = env
    m = e.store.save({"name": "x", "steps": [{"type": "gesture", "points": [[0, .5, .5], [.02, .5, .5]]}]})
    e.play(m["id"], [102], repeat=0)
    assert wait(lambda: e.jobs[102]["round"] >= 3)
    with pytest.raises(ValueError):
        e.play(m["id"], [102])
    e.stop_job(102)
    assert wait(lambda: e.jobs[102]["state"] == "stopped")
    assert kinds(b, 102).count("down") == kinds(b, 102).count("up")


def button_macro(e, b, **kw):
    b.scene[101] = 1
    e.shot(101)
    s = e.make_wait_image(101, [.62, .68, .9, .86])
    s.update(kw)
    return e.store.save({"name": "Wait for start", "steps": [s]})


def test_wait_image_clicks_each_window_when_ready(env):
    e, b = env
    m = button_macro(e, b)
    b.place(e.win(103), 700, 400, 600, 372)          # must also work in windows of another size
    e.play(m["id"], [102, 103])
    time.sleep(.8)
    assert not b.got[102] and not b.got[103]          # still loading, must not tap
    b.scene[102] = 1
    assert wait(lambda: e.jobs[102]["state"] == "done")
    assert not b.got[103]
    b.scene[103] = 1
    assert wait(lambda: e.jobs[103]["state"] == "done")
    for wid in (102, 103):
        w = e.win(wid)
        _, k, x, y, *_ = b.got[wid][0]
        assert .62 < (x - w.x) / w.w < .9 and .68 < (y - w.y) / w.h < .86


@pytest.mark.parametrize("rule,state", [("stop", "failed"), ("skip", "done")])
def test_wait_image_timeout(env, rule, state):
    e, b = env
    m = button_macro(e, b, timeout=1, on_timeout=rule)
    e.play(m["id"], [102])
    assert wait(lambda: e.jobs[102]["state"] != "running")
    assert e.jobs[102]["state"] == state and not b.got[102]


def test_plain_area_is_rejected(env):
    e, b = env
    e.shot(101)
    with pytest.raises(ValueError, match="one color"):
        e.make_wait_image(101, [.02, .9, .2, .99])


def test_window_closed_fails_cleanly(env):
    e, b = env
    m = e.store.save({"name": "x", "steps": [{"type": "wait", "delay": .3},
                                             {"type": "gesture", "points": [[0, .5, .5]]}]})
    e.play(m["id"], [102, 103])
    b.wins = [w for w in b.wins if w.id != 102]
    assert wait(lambda: e.jobs[103]["state"] == "done" and e.jobs[102]["state"] == "failed")
    assert "closed" in e.jobs[102]["note"]


def test_arrange_same_size_no_overlap(env):
    e, b = env
    e.select(101, [102, 103, 104])
    b.place(e.win(103), 0, 0, 900, 700)
    e.arrange()
    ws = e.windows()
    assert len({(w.w, w.h) for w in ws}) == 1
    for i, a in enumerate(ws):
        for c in ws[i + 1:]:
            assert a.x + a.w <= c.x or c.x + c.w <= a.x or a.y + a.h <= c.y or c.y + c.h <= a.y


def test_store_rejects_bad_input(tmp_path):
    s = MacroStore(str(tmp_path))
    for bad in ("../../etc/passwd", "", "zz"):
        with pytest.raises(KeyError):
            s.get(bad)
    with pytest.raises(ValueError):
        clean_step({"type": "shell"})
    st = clean_step({"type": "gesture", "points": [[0, 9, -3]], "delay": "nan"})
    assert st["points"] == [[0, 1, 0]] and st["delay"] == 0


def test_template_not_found_on_flat_image():
    import numpy as np
    img = np.full((200, 300, 3), 80, np.uint8)
    rng = np.random.default_rng(1)
    tpl = vision.crop_template(rng.integers(0, 255, (100, 100, 3), np.uint8), 0, 0, .5, .5)
    assert vision.find(img, tpl, 300, 200)[0] < .5


@pytest.mark.parametrize("accepts,mode,recipe", [
    ({"window"}, "background", "window"), ({"screen"}, "background", "screen"),
    ({"plain"}, "background", "plain"), ({"fg"}, "foreground", None)])
def test_detect_picks_first_working_way(env, tmp_path, accepts, mode, recipe):
    e, b = env
    b.accepts = accepts
    e.detecting = {"running": True, "text": ""}
    e._detect(102, .93, .93, pause=.01)
    assert e.opts["mode"] == mode and e.opts["tested"] and "now selected" in e.detecting["text"]
    if recipe:
        assert e.opts["recipe"] == b.recipe == recipe
    assert b.page[102] == 1                                     # tapped once, not repeatedly
    again = Engine(FakeBackend(4), MacroStore(str(tmp_path)))   # remembered after a restart
    assert again.opts["mode"] == mode and again.opts["recipe"] == e.opts["recipe"]


def test_detect_restores_settings_when_nothing_works(env):
    e, b = env
    b.accepts = set()
    e.detecting = {"running": True, "text": ""}
    e._detect(102, .93, .93, pause=.01)
    assert e.opts["mode"] == "background" and b.recipe == "window" and not e.opts["tested"]


def test_explains_click_on_wrong_window(env):
    e, b = env
    e.set_sync(True)
    click(e, 620, 200)
    assert any("not the main window" in l["text"] for l in e.log)


def test_keyboard_setting_is_not_remembered(env, tmp_path):
    e, b = env
    e.set_opts({"keyboard": True})
    assert not Engine(FakeBackend(2), MacroStore(str(tmp_path))).opts["keyboard"]


class Slow(FakeBackend):
    """Window lookups take 8 ms, close to a real computer."""
    def list_windows(self):
        time.sleep(.008)
        return super().list_windows()


def test_sync_is_immediate_and_keeps_hold_time(tmp_path):
    b = Slow(4)
    e = Engine(b, MacroStore(str(tmp_path)))
    e.select(101, [102, 103, 104])
    b.pos = (120, 200)
    e.set_sync(True)
    assert wait(lambda: len(b.moves) == 3)                      # cursors have moved ahead before the press
    t = time.monotonic()
    e.feed({"kind": "down", "button": 0, "x": 120, "y": 200, "t": t})
    time.sleep(.09)
    e.feed({"kind": "up", "button": 0, "x": 120, "y": 200, "t": time.monotonic()})
    e._events.join()
    downs = [b.got[w][0][-1] for w in (102, 103, 104)]
    assert max(downs) - t < .02 and max(downs) - min(downs) < .005
    for w in (102, 103, 104):
        assert b.got[w][1][-1] - b.got[w][0][-1] == pytest.approx(.09, abs=.02)


def test_very_short_tap_is_held_long_enough(env):
    e, b = env
    e.set_sync(True)
    t = time.monotonic()
    e.feed({"kind": "down", "button": 0, "x": 120, "y": 200, "t": t})
    e.feed({"kind": "up", "button": 0, "x": 120, "y": 200, "t": t + .01})
    e._events.join()
    assert b.got[102][1][-1] - b.got[102][0][-1] >= .045


def test_playback_windows_stay_together(tmp_path):
    b = Slow(4)
    e = Engine(b, MacroStore(str(tmp_path)))
    e.select(101, [102, 103, 104])
    m = e.store.save({"name": "x", "steps": [
        {"type": "gesture", "delay": .15, "points": [[0, .3, .3], [.06, .3, .3]]}] * 10})
    e.play(m["id"], [101, 102, 103, 104])
    assert wait(lambda: all(j["state"] == "done" for j in e.jobs.values()))
    downs = [[g[-1] for g in b.got[w] if g[1] == "down"] for w in (101, 102, 103, 104)]
    for same_step in zip(*downs):
        assert max(same_step) - min(same_step) < .02
    assert downs[0][-1] - downs[0][0] == pytest.approx(9 * .21, abs=.05)    # no growing drift


def test_covered_window_is_reported(env):
    e, b = env
    w = e.win(103)
    b.wins.insert(0, Win(999, 1, "Safari", "", w.x - 5, w.y - 5, w.w + 10, w.h + 10))
    time.sleep(.55)
    st = {x["id"]: x["covered"] for x in e.state()["windows"]}
    assert st[103] == 100 and st[101] == 0


def test_old_scripts_are_copied_once(tmp_path):
    from puppeteer.__main__ import data_folder
    older, home = (str(tmp_path / "MultiPilot"), str(tmp_path / "macros")), str(tmp_path / "home")
    MacroStore(older[1]).save({"name": "Very old", "steps": [{"type": "wait", "delay": 1}]})
    m = MacroStore(older[0]).save({"name": "Old script", "steps": [{"type": "wait", "delay": 1}]})
    with open(os.path.join(older[0], "schedules.json"), "w") as f:
        f.write("[]")
    assert [x["name"] for x in MacroStore(data_folder(home, older)).list()] == ["Old script"]
    assert os.path.exists(os.path.join(home, "schedules.json")) and MacroStore(older[0]).get(m["id"])      # the original stays
    MacroStore(home).delete(m["id"])
    data_folder(home, older)                            # a second start does not bring deleted scripts back
    assert MacroStore(home).list() == []


# ---------- combined scripts ----------
def tap_at(x, delay=0.0):
    return {"type": "gesture", "delay": delay, "points": [[0, x, .5], [.05, x, .5]]}


def part(mid, times=1, delay=0.0):
    return {"type": "macro", "id": mid, "times": times, "delay": delay}


def xs(e, b, wid):
    w = e.win(wid)
    return [round((g[2] - w.x) / w.w, 1) for g in b.got[wid] if g[1] == "down"]


def test_combined_script_runs_parts_in_order(env):
    e, b = env
    s = e.store
    a = s.save({"name": "Mailbox", "steps": [tap_at(.1), tap_at(.2)]})
    c = s.save({"name": "Bag", "steps": [tap_at(.3)]})
    m = s.save({"name": "Daily", "steps": [part(a["id"]), part(c["id"], times=2, delay=.1), tap_at(.9), part(a["id"])]})
    e.play(m["id"], [102, 103])
    assert wait(lambda: all(e.jobs[i]["state"] == "done" for i in (102, 103)))
    assert xs(e, b, 102) == xs(e, b, 103) == [.1, .2, .3, .3, .9, .1, .2]
    assert e.jobs[102]["total"] == 4


def test_editing_a_part_updates_the_combined_script(env):
    e, b = env
    a = e.store.save({"name": "a", "steps": [tap_at(.1)]})
    m = e.store.save({"name": "m", "steps": [part(a["id"]), part(a["id"])]})
    e.store.save(dict(a, steps=[tap_at(.7)]))
    e.play(m["id"], [102])
    assert wait(lambda: e.jobs[102]["state"] == "done") and xs(e, b, 102) == [.7, .7]


def test_script_cannot_contain_itself(env):
    s = env[0].store
    a = s.save({"name": "a", "steps": [tap_at(.1)]})
    m = s.save({"name": "m", "steps": [part(a["id"])]})
    for steps in ([part(m["id"])], [part(a["id"])]):
        with pytest.raises(ValueError, match="itself"):
            s.save(dict(a, steps=steps))
    assert s.get(a["id"])["steps"][0]["type"] == "gesture"       # unchanged after a failure
    with pytest.raises(ValueError, match="no longer exists"):
        s.save({"name": "x", "steps": [part("0" * 12)]})


def test_part_in_use_cannot_be_deleted(env):
    s = env[0].store
    a = s.save({"name": "a", "steps": [tap_at(.1)]})
    m = s.save({"name": "Daily", "steps": [part(a["id"])]})
    with pytest.raises(ValueError, match="Daily"):
        s.delete(a["id"])
    s.delete(m["id"])
    s.delete(a["id"])
    assert s.list() == []


def test_too_many_steps_is_refused(env):
    s = env[0].store
    a = s.save({"name": "a", "steps": [tap_at(.1)] * 30})
    m = s.save({"name": "m", "steps": [part(a["id"], times=999)]})
    with pytest.raises(ValueError, match="Over"):
        env[0].play(m["id"], [102])


def test_export_carries_parts_to_another_computer(env, tmp_path):
    s = env[0].store
    a = s.save({"name": "a", "steps": [tap_at(.1)]})
    inner = s.save({"name": "inner", "steps": [part(a["id"]), tap_at(.2)]})
    m = s.save({"name": "m", "steps": [part(inner["id"]), part(a["id"])]})
    data = json.loads(json.dumps(s.export(m["id"])))
    other = MacroStore(str(tmp_path / "other"))
    got = other.import_(data)
    assert len(other.list()) == 3
    assert [f["s"]["points"][0][1] for f in other.expand(got["id"]) if f["s"]["type"] == "gesture"] == [.1, .2, .1]
    s.import_(data)
    assert len(s.list()) == 6                                    # importing back does not overwrite the originals


def test_restart_only_repeats_current_part(env):
    e, b = env
    b.scene[101] = 1
    e.shot(101)
    w = e.make_wait_image(101, [.62, .68, .9, .86])
    w.update(timeout=1, on_timeout="restart", then="continue")
    a = e.store.save({"name": "Part one", "steps": [tap_at(.1)]})
    c = e.store.save({"name": "Part two", "steps": [tap_at(.3), w]})
    m = e.store.save({"name": "m", "steps": [part(a["id"]), part(c["id"])]})
    e.play(m["id"], [102])
    assert wait(lambda: xs(e, b, 102).count(.3) == 2, 8)
    assert "Part two" in e.jobs[102]["where"]
    b.scene[102] = 1
    assert wait(lambda: e.jobs[102]["state"] == "done")
    assert xs(e, b, 102).count(.1) == 1


def test_failure_names_the_part(env):
    e, b = env
    b.scene[101] = 1
    e.shot(101)
    w = e.make_wait_image(101, [.62, .68, .9, .86])
    w["timeout"] = 1
    c = e.store.save({"name": "Rewards", "steps": [tap_at(.3), w]})
    m = e.store.save({"name": "m", "steps": [part(c["id"])]})
    e.play(m["id"], [102])
    assert wait(lambda: e.jobs[102]["state"] == "failed")
    assert "Rewards" in e.jobs[102]["note"] and "step 2/2" in e.jobs[102]["note"]


def test_recording_uses_custom_name_even_with_hotkey(env):
    e, b = env
    e.record_name = "Mail"
    e.start_recording()
    click(e, 120, 200)
    e.feed({"kind": "key", "code": 15, "flags": 0xC0000, "down": True, "t": 1})
    e._events.join()
    assert e.store.get(e.last_recorded)["name"] == "Mail"
    assert e.record_name == "" and e.last_named                 # the next recording does not reuse the old name
    e.start_recording()
    click(e, 120, 200)
    e.stop_recording()
    assert e.store.get(e.last_recorded)["name"].startswith("Recording ") and not e.last_named


def test_same_name_gets_a_number(env):
    s = env[0].store
    a, c, d = (s.save({"name": "Mail", "steps": [tap_at(.1)]}) for _ in range(3))
    assert [a["name"], c["name"], d["name"]] == ["Mail", "Mail 2", "Mail 3"]
    assert s.save(a)["name"] == "Mail"                         # saving it again adds no number
    long = [s.save({"name": "x" * 60, "steps": [tap_at(.1)]})["name"] for _ in range(2)]
    assert long[0] != long[1] and max(map(len, long)) <= 60


# ---------- side by side, full speed, click marks ----------
def overlap(a, b):
    return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h


@pytest.mark.parametrize("n,w,h", [(1, 445, 768), (3, 445, 768), (6, 445, 768), (4, 960, 568)])
@pytest.mark.parametrize("min_browser", [0, 700])
def test_dock_never_overlaps(tmp_path, n, w, h, min_browser):
    b = FakeBackend(n, w, h)
    b.wins.insert(0, Win(500, 1, "Safari", CATALOG["zh-TW"]["ui.title"], 0, 38, 1920, 962))
    b.got[500], b.marks[500] = [], []
    place = b.place
    b.place = lambda win, x, y, ww, hh: place(win, x, y, max(ww, min_browser) if win.id == 500 else ww, hh)
    e = Engine(b, MacroStore(str(tmp_path)))
    e.select(101, [101 + i for i in range(1, n)])
    e.dock()
    wins = e.windows()
    assert all(not overlap(a, c) for i, a in enumerate(wins) for c in wins[i + 1:])
    assert all(0 <= v.x and v.x + v.w <= 1920 and 38 <= v.y and v.y + v.h <= 1000 for v in wins)
    games = [v for v in wins if v.id != 500]
    assert len({(v.w, v.h) for v in games}) == 1
    assert abs(games[0].w / games[0].h - w / h) < .02
    assert all(x["covered"] == 0 for x in e.state()["windows"])


def test_dock_fits_users_screen_without_shrinking(tmp_path):
    b = FakeBackend(3, 445, 768)
    b.wins.insert(0, Win(500, 1, "Safari", CATALOG["zh-TW"]["ui.title"], 0, 38, 1920, 962))
    e = Engine(b, MacroStore(str(tmp_path)))
    e.select(101, [102, 103])
    e.dock()
    assert e.win(101).w == 445 and e.win(500).w == 585


class Stubborn(FakeBackend):
    """Windows that do not simply take the size they are given, as seen with BlueStacks."""
    settle = 0.25

    def __init__(self, smallest, late=0.0, deaf=0):
        super().__init__(4, 445, 768)
        self.smallest, self.late, self.deaf, self.order = smallest, late, {w.id: deaf for w in self.wins}, []
        self.wins.insert(0, Win(500, 1, "Puppeteer", "Puppeteer", 300, 100, 1240, 840, own=True))
        self.got[500], self.marks[500] = [], []

    def place(self, win, x, y, w, h):
        if self.deaf.get(win.id):
            self.deaf[win.id] -= 1
            return False
        now = next(w for w in self.wins if w.id == win.id)
        if not win.own and abs(now.x - win.x) + abs(now.y - win.y) + abs(now.w - win.w) + abs(now.h - win.h) >= 12:
            return False                                                           # macOS finds a window by where it is now
        self.order = [i for i in self.order if i != win.id] + [win.id]
        low_w, low_h = self.smallest.get(win.id, (0, 0))
        real = (max(w, low_w), max(h, low_h))
        super().place(win, x, y, *((w, h) if self.late else real))
        if self.late and real != (w, h):
            threading.Timer(self.late, super().place, (win, x, y, *real)).start()
        return True


@pytest.mark.parametrize("late", [0, 0.12])
@pytest.mark.parametrize("deaf", [0, 1])
def test_dock_keeps_one_size_when_some_windows_refuse_to_shrink(tmp_path, late, deaf):
    b = Stubborn({i: (400, 686) for i in (101, 103, 104)}, late, deaf)
    e = Engine(b, MacroStore(str(tmp_path)))
    e.select(101, [102, 103, 104])
    e.dock()
    time.sleep(.2)
    wins = {w.id: w for w in e.windows()}
    games, panel = [wins[i] for i in (102, 103, 104, 101)], wins[500]
    assert {(w.w, w.h) for w in games} == {(400, 686)}
    assert panel.w == 480 and not any(overlap(w, panel) for w in games)
    steps = {b.x - a.x for a, b in zip(games, games[1:])}
    assert min(steps) > 340 and max(steps) - min(steps) <= 1                       # every window shows the same share
    assert [i for i in b.order if i != 500][-1] == 101 and games[-1].x + 400 <= panel.x        # the main window is on top and whole
    assert e.log[-1]["level"] != "warn" and "400\u00d7686" in str(e.log[-1]["text"].to("en"))


def test_dock_asks_again_when_an_app_did_not_listen(tmp_path):
    b = Stubborn({}, deaf=2)
    e = Engine(b, MacroStore(str(tmp_path)))
    e.select(101, [102, 103, 104])
    e.dock()
    games = [w for w in e.windows() if not w.own]
    assert len({(w.w, w.h) for w in games}) == 1 and games[0].w == 340
    assert not any(overlap(a, c) for i, a in enumerate(games) for c in games[i + 1:])
    assert e.log[-1]["level"] != "warn"


def test_dock_names_the_window_that_never_follows(tmp_path):
    b = Stubborn({}, deaf=0)
    b.deaf[103] = 99
    e = Engine(b, MacroStore(str(tmp_path)))
    e.select(101, [102, 103, 104])
    e.dock()
    said = e.log[-1]
    assert said["level"] == "warn" and "Demo 3 (445\u00d7768)" in said["text"].to("en") and "Demo 2" not in said["text"].to("en")


class Shaped(Stubborn):
    """Windows that keep the proportions of their content under a title bar of 28 points, and have a largest size."""
    def __init__(self, most=9999, **k):
        super().__init__({}, **k)
        self.most = most

    def place(self, win, x, y, w, h):
        if not win.own:
            w = min(w, self.most)
            h = round(w * 740 / 445) + 28
        return super().place(win, x, y, w, h)


@pytest.mark.parametrize("n,screen,size", [(4, (0, 38, 1920, 962), None), (2, (0, 38, 1440, 800), None), (3, (0, 25, 1280, 700), None), (1, (0, 38, 1920, 962), None)])
def test_with_the_panel_behind_the_windows_get_the_whole_screen(tmp_path, n, screen, size):
    def go(behind):
        b = Shaped()
        b.wins = b.wins[:n + 1]
        b.screen_area = lambda: screen
        e = Engine(b, MacroStore(str(tmp_path)))
        e.select(101, [101 + i for i in range(1, n)])
        e.set_opts({"behind": behind})
        e.dock()
        return e, [w for w in e.windows() if not w.own], b.wins[-1]
    beside = go(False)[1][0].h
    e, games, last = go(True)
    x, y, w, h = screen
    assert len({(v.w, v.h) for v in games}) == 1 and games[0].h >= beside
    assert games[0].h > beside * 1.05 or n < 3                                # few windows had enough room before
    assert not any(overlap(a, c) for i, a in enumerate(games) for c in games[i + 1:])
    assert all(x <= v.x and v.x + v.w <= x + w + 3 and y <= v.y and v.y + v.h <= y + h + 3 for v in games)
    assert last.own and (last.w, last.h) == (1240, 840) and games[0].id == 101     # the panel keeps its size, the main window is ready for clicks
    assert e.behind and e.log[-1]["level"] != "warn" and "behind" in e.log[-1]["text"].to("en")


def test_windows_made_small_before_grow_again(tmp_path):
    b = Shaped()
    e = Engine(b, MacroStore(str(tmp_path)))
    e.select(101, [102, 103, 104])
    e.dock()
    small = e.win(101).h
    e.set_opts({"behind": True})
    e.dock()
    large = e.win(101).h
    assert large > small * 1.3
    e.set_opts({"behind": False})
    e.dock()
    assert not e.behind and e.win(101).h <= small + 3 and not any(overlap(e.win(500), e.win(i)) for i in (101, 102, 103, 104))


def test_windows_with_a_largest_size_stay_equal(tmp_path):
    b = Shaped(most=460)
    e = Engine(b, MacroStore(str(tmp_path)))
    e.select(101, [102])
    e.set_opts({"behind": True})
    e.dock()
    assert {(w.w, w.h) for w in e.windows() if w.id in (101, 102)} == {(460, 793)} and e.log[-1]["level"] != "warn"


def test_behind_works_without_a_panel_window_and_is_remembered(tmp_path):
    e = Engine(FakeBackend(2), MacroStore(str(tmp_path)))
    e.select(101, [102])
    e.set_opts({"behind": True})
    e.dock()                                                                  # the panel is in a browser that shows another tab
    assert e.behind and e.windows()[0].id == 101
    again = Engine(FakeBackend(2), MacroStore(str(tmp_path)))
    assert again.opts["behind"] is True and again.behind is False


def test_dock_without_panel_window_explains(env):
    with pytest.raises(ValueError, match="browser window"):
        env[0].dock()


def test_full_speed_setting(env):
    e, b = env
    assert e.state()["full_speed"] is False
    e.full_speed(True)
    assert b.fast and e.state()["full_speed"] is True
    e.select(None, [])
    assert e.state()["full_speed"] is None


def test_clicks_are_reported_for_every_screen(env):
    e, b = env
    e.set_sync(True)
    click(e, 260, 209)
    h = e.state()["hits"][-1]
    assert sorted(h["w"]) == [101, 102, 103] and h["x"] == .5 and h["y"] == .5
    m = e.store.save({"name": "x", "steps": [tap_at(.25)]})
    e.play(m["id"], [103])
    assert wait(lambda: e.jobs[103]["state"] == "done")
    assert e.state()["hits"][-1]["w"] == [103] and e.state()["hits"][-1]["x"] == .25


# ---------- panel look, live recording list, local files ----------
def test_font_and_text_size_are_remembered(tmp_path):
    e = Engine(FakeBackend(2), MacroStore(str(tmp_path)))
    assert [e.opts[k] for k in ("theme", "font", "scale")] == ["auto", "standard", "normal"]
    assert e.opts["steps"] is False                             # steps stay folded until asked for
    e.set_opts({"theme": "light", "font": "round", "scale": "large", "steps": True})
    e.set_opts({"font": "../secret", "scale": 99})              # unknown values are ignored
    again = Engine(FakeBackend(2), MacroStore(str(tmp_path)))
    assert [again.opts[k] for k in ("theme", "font", "scale")] == ["light", "round", "large"] and again.opts["steps"] is True


def test_recorded_steps_are_visible_while_recording(env):
    e, b = env
    e.start_recording()
    for x in range(30):
        click(e, 100 + x, 200)
    rec = e.state()["recording"]
    assert rec["count"] == 30 and len(rec["steps"]) == 24 and rec["steps"][-1]["type"] == "gesture"
    e.stop_recording()


def test_only_bundled_files_are_served(env):
    import threading
    import urllib.error
    import urllib.request
    from puppeteer.server import ASSETS, make_server
    srv = make_server(env[0], 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d/assets/" % srv.server_address[1]
    assert {"scene-light.jpg", "scene-dark.jpg", "scene-dusk.jpg", "title.woff2", "round.woff2", "kai.woff2", "serif.woff2",
            "logo.webp", "logo-small.webp", "icon-16.png", "icon-32.png", "icon-180.png"} | {
            "%s-%s.webp" % (k, c) for k in ("card", "crest")
            for c in ("main", "jade", "azure", "violet", "rose", "amber", "ice", "idle")} <= ASSETS
    assert urllib.request.urlopen(base + "scene-dusk.jpg").headers["Content-Type"] == "image/jpeg"
    for bad in ("../server.py", "FONT-LICENSES.txt", "%2e%2e/engine.py"):
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(base + bad)
    srv.shutdown()


def test_panel_address_and_tab_icon(env):
    import threading
    import urllib.request
    from puppeteer.server import make_server
    srv = make_server(env[0], 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]
    page = urllib.request.urlopen(base + "/")                       # the plain address still opens the panel
    assert page.geturl() == base + "/panel" and b"/assets/icon-32.png" in page.read()
    for path in ("/favicon.ico", "/apple-touch-icon.png", "/assets/icon-16.png", "/assets/icon-180.png"):
        icon = urllib.request.urlopen(base + path)
        assert icon.headers["Content-Type"] == "image/png" and icon.read(4) == b"\x89PNG"
    srv.shutdown()
