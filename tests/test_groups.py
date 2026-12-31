"""Several groups of windows, each following its own main window."""
import pytest

from puppeteer.engine import Engine
from puppeteer.fake import FakeBackend
from puppeteer.model import MacroStore
from test_engine import click, wait


@pytest.fixture
def two(tmp_path):
    """Windows 101 to 106 side by side: 101 leads 102 and 103, 104 leads 105. 106 is in no group."""
    b = FakeBackend(6, 150, 300)
    for i, w in enumerate(b.wins):
        b.place(w, i * 160, 60, 150, 300)
    e = Engine(b, MacroStore(str(tmp_path)))
    e.set_opts({"top": 0, "right": 0})
    e.select(101, [102, 103])
    e.add_group()
    e.select(104, [105])
    return e, b


def tapped(b):
    return {w for w, l in b.got.items() if any(x[1] == "down" for x in l)}


def forget(b):
    for l in b.got.values():
        l.clear()


def test_each_group_follows_its_own_main_window(two):
    e, b = two
    e.set_sync(True)
    assert "2 groups" in e.log[-1]["text"] and "3 windows" in e.log[-1]["text"]
    click(e, 40, 200)
    assert tapped(b) == {102, 103} and e.log[-1]["text"].startswith("Group 1")
    forget(b)
    click(e, 3 * 160 + 40, 200)
    assert tapped(b) == {105} and e.log[-1]["text"].startswith("Group 2")
    down = next(x for x in b.got[105] if x[1] == "down")
    assert abs(down[2] - (4 * 160 + 40)) < 1 and abs(down[3] - 200) < 1               # the same spot in its own window
    forget(b)
    for x in (160 + 40, 5 * 160 + 40):                                              # a follower, and a window in no group
        click(e, x, 200)
    assert tapped(b) == set() and e.state()["sent"] == 2


def test_scrolling_typing_and_the_cursor_stay_in_the_group(two):
    e, b = two
    e.set_opts({"keyboard": True})
    e.set_sync(True)
    b.pos = (3 * 160 + 40, 200)
    e.windows()
    assert wait(lambda: 105 in b.moves) and 102 not in b.moves                      # the cursor goes ahead in its own group
    forget(b)
    e._handle({"kind": "scroll", "x": 40, "y": 200, "dx": 0, "dy": 5, "t": 1})
    assert b.got[102] and b.got[103] and not b.got[105]
    forget(b)
    b.wins.insert(0, b.wins.pop(3))                                                 # 104 comes to the front
    e._handle({"kind": "key", "code": 0, "down": True, "flags": 0, "t": 2})
    assert {w for w, l in b.got.items() if l} == {105}


def test_foreground_mode_goes_back_to_the_right_main_window(two):
    e, b = two
    b.accepts = {"fg"}
    e.set_opts({"mode": "foreground"})
    e.set_sync(True)
    focused = []
    focus = b.focus
    b.focus = lambda w: (focused.append(w.id), focus(w))
    click(e, 3 * 160 + 40, 200)
    assert wait(lambda: focused[-1:] == [104]) and set(focused) == {104, 105} and tapped(b) == {105}


def test_a_window_is_in_one_group_only(two):
    e, b = two
    one, new = [g["id"] for g in e.groups]
    e.select(104, [105, 103])
    assert e.groups[0] == {"id": one, "master": 101, "followers": [102]} and e.followers == [105, 103]
    e.select(104, [105, 101])                                                       # taking a main window: the next one takes over
    assert e.groups[0]["master"] == 102 and e.groups[0]["followers"] == []
    e.select(104, [105, 102])
    assert e.groups[0]["master"] is None
    e.select(101, [101, 105, 105], one)                                             # the panel may still talk about the other group
    assert e.groups[0] == {"id": one, "master": 101, "followers": [105]} and e.groups[1]["followers"] == [102] and e.state()["group"] == new


def test_sync_goes_on_while_any_group_is_left(two):
    e, b = two
    e.set_sync(True)
    e.select(104, [])
    assert e.sync                                                                   # the first group still works
    e.use_group(e.groups[0]["id"])
    e.select(101, [])
    assert not e.sync
    with pytest.raises(ValueError):
        e.set_sync(True)
    e.select(None, [])
    e.select(104, [105], e.groups[1]["id"])
    e.set_sync(True)                                                                # the shown group is empty, the other one is not
    assert e.sync


def test_adding_and_removing_groups(two):
    e, b = two
    third = e.add_group()
    assert e.add_group() == third and len(e.groups) == 3 and e.master is None      # an empty group is used first
    e.use_group(e.groups[1]["id"])
    e.set_sync(True)
    e.remove_group(e.groups[1]["id"])
    assert [g["master"] for g in e.groups] == [101, None] and e.state()["group"] == third and e.sync
    click(e, 3 * 160 + 40, 200)
    assert tapped(b) == set()
    e.remove_group(third)
    assert e.master == 101
    e.remove_group(e.groups[0]["id"])                                               # the last one is only emptied
    assert len(e.groups) == 1 and e.master is None and not e.sync
    with pytest.raises(KeyError):
        e.use_group(third)
    for i in range(e.MAX_GROUPS):
        e.groups[-1]["master"] = 900 + i
        if i < e.MAX_GROUPS - 1:
            e.add_group()
    with pytest.raises(ValueError):
        e.add_group()


def test_starting_over(two):
    e, b = two
    e.set_sync(True)
    e.clear_groups()
    assert len(e.groups) == 1 and e.master is None and e.followers == [] and not e.sync
    e.select(101, [102])
    assert e.groups == [{"id": e.state()["group"], "master": 101, "followers": [102]}] and e.groups[0]["id"] != e.add_group()


def test_recording_a_window_does_not_change_the_groups(two):
    e, b = two
    before = [dict(g) for g in e.groups]
    assert e.record_win == 104                                                      # the main window of the shown group
    e.record_from(106)
    e.start_recording()
    with pytest.raises(ValueError):
        e.record_from(101)
    e.set_sync(True)
    click(e, 5 * 160 + 40, 200)
    click(e, 40, 200)                                                               # group 1 is synced, but not recorded
    assert e.state()["recording"]["count"] == 1 and tapped(b) == {102, 103} and e.state()["sent"] == 1
    e.stop_recording()
    assert e.groups == before
    b.wins = [w for w in b.wins if w.id != 106]
    e.windows()
    assert e.state()["record_win"] == 104                                           # closed, so back to the main window


def here(b):
    return {w.id for w in b.list_windows()}


def test_a_group_goes_to_the_dock_and_comes_back(two):
    e, b = two
    before = [dict(g) for g in e.groups]
    e.set_sync(True)
    e.to_dock([104, 105])
    assert here(b) == {101, 102, 103, 106} and "2 windows" in e.log[-1]["text"] and e.groups == before
    s = e.state()
    assert {w["id"] for w in s["docked"]} == {104, 105} and not {104, 105} & {w["id"] for w in s["windows"]} and e.any_open()
    click(e, 40, 200)
    assert tapped(b) == {102, 103}                                                  # the other group goes on
    e.to_dock([101, 102, 103])
    assert not e.any_open()
    e.from_dock([101, 102, 103, 104, 105, 106])
    assert here(b) == {101, 102, 103, 104, 105, 106} and "5 windows" in e.log[-1]["text"] and e.state()["docked"] == []
    forget(b)
    click(e, 3 * 160 + 40, 200)
    assert tapped(b) == {105} and e.groups == before                                # everything is as it was


def test_windows_that_cannot_be_minimized_are_named(two):
    e, b = two
    b.wins = [w if w.id != 102 else type(w)(**dict(w.__dict__, away=True)) for w in b.wins]
    e.jobs[103] = {"state": "running"}                                              # a script needs its window
    e.to_dock([101, 102, 103])
    said = [l["text"] for l in list(e.log)[-3:]]
    assert here(b) == {102, 103, 104, 105, 106}
    assert "Minimized 1 window " in said[0] and "1 window is running a script" in said[1] and "Demo 2" in said[2]
    e.jobs.clear()
    b.reopen = lambda w: False                                                      # closed in the meantime
    e.from_dock([101])
    assert "Demo 1" in e.log[-1]["text"] and e.log[-1]["level"] == "warn"


def test_side_by_side_opens_the_group_first(two):
    e, b = two
    b.wins.append(type(b.wins[0])(500, 1, "Puppeteer", "Puppeteer", 900, 400, 560, 600, own=True))
    b.got[500], b.marks[500] = [], []
    e.to_dock([104, 105])
    e.dock()
    assert {104, 105} <= here(b) and e.win(104).w == e.win(105).w and (e.win(104).x, e.win(104).y) != (e.win(105).x, e.win(105).y)


def test_side_by_side_arranges_the_shown_group(two):
    e, b = two
    others = {w.id: (w.x, w.y, w.w, w.h) for w in e.windows() if w.id in (101, 102, 103, 106)}
    e.arrange()
    assert {w.id: (w.x, w.y, w.w, w.h) for w in e.windows() if w.id in others} == others
    assert e.win(104).x != 3 * 160
