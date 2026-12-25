"""Script folders: filing, renaming, deleting without losing scripts, and what an edit may not change."""
import json
import os

import pytest

from puppeteer.engine import Engine
from puppeteer.fake import FakeBackend
from puppeteer.model import MacroStore

WAIT = [{"type": "wait", "delay": 1}]


@pytest.fixture
def store(tmp_path):
    return MacroStore(str(tmp_path))


def where(s):
    return {m["name"]: m["folder"] for m in s.list()}


def test_file_rename_and_delete_keep_every_script(store):
    a, b = store.save({"name": "a", "steps": WAIT}), store.save({"name": "b", "steps": WAIT})
    assert store.add_folder("  Daily   work ") == "Daily work" and store.folders() == ["Daily work"]
    store.move(a["id"], "Daily work")
    assert where(store) == {"a": "Daily work", "b": ""}
    order = [m["name"] for m in store.list()]
    assert store.rename_folder("Daily work", "Every day") == "Every day"
    assert where(store) == {"a": "Every day", "b": ""} and store.folders() == ["Every day"]
    assert [m["name"] for m in store.list()] == order                   # filing does not count as an edit
    assert store.delete_folder("Every day") == 1
    assert where(store) == {"a": "", "b": ""} and store.folders() == []
    assert store.get(a["id"])["steps"] == a["steps"] and store.get(b["id"])


def test_an_edit_that_was_open_does_not_move_the_script_back(store):
    a = store.save({"name": "a", "steps": WAIT})
    store.add_folder("X")
    store.move(a["id"], "X")
    store.save(dict(a, name="renamed"))                                 # the panel still holds the old copy
    assert where(store) == {"renamed": "X"}
    assert store.save({"name": "n", "steps": WAIT, "folder": "X"})["folder"] == "X"
    assert store.save({"name": "m", "steps": WAIT, "folder": "gone"})["folder"] == ""


def test_bad_names_and_missing_folders(store):
    store.add_folder("X")
    store.add_folder("Y")
    for f in (lambda: store.add_folder("X"), lambda: store.add_folder("  "), lambda: store.rename_folder("X", "Y")):
        with pytest.raises(ValueError):
            f()
    a = store.save({"name": "a", "steps": WAIT})
    for f in (lambda: store.rename_folder("Z", "Q"), lambda: store.delete_folder("Z"), lambda: store.move(a["id"], "Z"), lambda: store.move("0" * 12, "X")):
        with pytest.raises(KeyError):
            f()
    assert store.rename_folder("X", "X") == "X"


def test_older_scripts_and_a_damaged_list_still_open(store):
    a = store.save({"name": "a", "steps": WAIT})
    path = os.path.join(store.folder, a["id"] + ".json")
    d = json.load(open(path))
    del d["folder"]
    json.dump(d, open(path, "w"))
    store._listed = (None, [])
    assert where(store) == {"a": ""}
    with open(os.path.join(store.folder, "folders.json"), "w") as f:
        f.write("oops")
    assert store.folders() == [] and len(store.list()) == 1
    assert store.import_(dict(store.export(a["id"]), folder="elsewhere"))["folder"] == ""


def test_recordings_go_into_the_chosen_folder(tmp_path):
    b = FakeBackend(2)
    e = Engine(b, MacroStore(str(tmp_path)))
    e.select(101, [102])
    e.store.add_folder("Rec")
    e.record_folder = "Rec"
    e.start_recording()
    e.feed({"kind": "down", "button": 0, "x": 100, "y": 200, "t": 1})
    e.feed({"kind": "up", "button": 0, "x": 100, "y": 200, "t": 1.1})
    assert e.stop_recording("r")["folder"] == "Rec"
    e.store.delete_folder("Rec")
    assert e.state()["record_folder"] == "" and e.state()["macros"][0]["folder"] == ""
