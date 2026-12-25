"""The AI agent: reading answers, acting inside the windows only, asking the person, stopping, and the connections."""
import json
import os
import stat
import threading
import time
from dataclasses import replace

import pytest

from puppeteer import ai as ai_mod
from puppeteer.agent import KEYS, parse, to_steps
from puppeteer.ai import AI, AIError, Cancelled
from puppeteer.engine import Engine
from puppeteer.fake import FakeBackend
from puppeteer.model import MacroStore, clean_step
from puppeteer.notes import Notes


class Brain:
    """Answers from a list, or from a function, and remembers what it was asked."""

    def __init__(self, *answers):
        self.answers, self.asked, self.lock = list(answers), [], threading.Lock()

    def __call__(self, system, text, png, stop):
        with self.lock:
            self.asked.append((system, text, png))
            a = self.answers.pop(0) if self.answers else {"status": "done", "say": "ok"}
        if isinstance(a, Exception):
            raise a
        a = a(text, stop) if callable(a) else a
        return a if isinstance(a, str) else json.dumps(a)


@pytest.fixture
def env(tmp_path):
    b = FakeBackend(3)
    e = Engine(b, MacroStore(str(tmp_path)))
    e.set_opts({"lang": "en"}, save=False)
    return e, b


def use(e, *answers):
    e.agent.ai.ask = brain = Brain(*answers)
    return brain


def until(cond, sec=15):
    end = time.time() + sec
    while time.time() < end:
        if cond():
            return True
        time.sleep(.01)
    return False


def finish(e):
    assert until(lambda: all(r["state"] != "running" for r in e.agent.runs.values()))
    return list(e.agent.runs.values())


def tap(x, y, **more):
    return dict({"think": "tap it", "actions": [{"do": "tap", "x": x, "y": y}], "status": "go"}, **more)


def downs(b, wid):
    return [(round(g[2]), round(g[3])) for g in b.got[wid] if g[1] == "down"]


def test_reads_json_wrapped_in_other_text():
    assert parse('Sure {ok}. ```json\n{"status":"done","say":"a } b"}\n``` bye')["say"] == "a } b"
    for bad in ("", "no", "{}", '[{"x":1}]'):
        with pytest.raises(ValueError):
            parse(bad)


def test_actions_become_checked_steps():
    s = to_steps([{"do": "tap", "x": 100, "y": 50}, {"do": "drag", "x": 0, "y": 0, "x2": 200, "y2": 100, "s": 1},
                  {"do": "scroll", "x": 1, "y": 1, "dy": -99999}, {"do": "type", "text": "hi\x07 \u4f60\u597d"}, {"do": "key", "key": "enter"}], 200, 100)
    assert [x["type"] for x in s] == ["gesture", "gesture", "scroll", "text", "key"]
    assert s[0]["points"][0][1:] == [.5, .5] and s[1]["points"][-1][1:] == [1, 1] and s[2]["dy"] == -2000
    assert s[3]["text"] == "hi \u4f60\u597d" and s[4]["code"] == KEYS["enter"]
    for bad in ({"do": "tap", "x": 201, "y": 5}, {"do": "tap", "x": -1, "y": 5}, {"do": "shell", "cmd": "ls"}, {"do": "key", "key": "cmd+q"}, {"do": "tap"}, {"do": "tap", "x": "a", "y": 1}):
        with pytest.raises((ValueError, KeyError)):
            to_steps([bad], 200, 100)
    assert len(to_steps([{"do": "wait", "s": 1}] * 50, 9, 9)) == 5


def test_looks_acts_and_finishes(env):
    e, b = env
    w = b.wins[1]
    brain = use(e, tap(240, 135), {"status": "done", "say": "All mail collected"})
    e.agent.start("Collect mail", [102])
    r = finish(e)[0]
    assert (r["state"], r["say"], r["n"]) == ("done", "All mail collected", 2)
    assert downs(b, 102) == [(round(w.x + 240), round(w.y + 28 + 135))] and not b.got[101] and not b.got[103]
    img = ai_mod  # noqa
    from puppeteer import vision
    assert vision.decode(brain.asked[0][2]).shape == (270, 480, 3)          # the title bar is not sent
    assert "Collect mail" in brain.asked[0][1] and "tap it" in brain.asked[1][1] and "0 to 480" in brain.asked[0][0]
    assert e.jobs[102]["state"] == "done"


def test_each_window_thinks_for_itself_or_all_copy_one(env):
    e, b = env
    brain = use(e, tap(10, 10), tap(10, 10), tap(10, 10))
    e.agent.start("x", [101, 102, 103])
    assert len(finish(e)) == 3 and len(brain.asked) == 6 and all(len(downs(b, w)) == 1 for w in (101, 102, 103))
    brain = use(e, tap(20, 20))
    e.agent.start("x", [101, 102, 103], mirror=True)
    runs = finish(e)
    assert len(runs) == 1 and len(brain.asked) == 2 and all(len(downs(b, w)) == 2 for w in (101, 102, 103))


def test_gemini_points_in_thousandths(env):
    e, b = env
    e.agent.ai.use = "gemini"
    brain = use(e, tap(500, 500))
    e.agent.start("x", [101])
    finish(e)
    w = b.wins[0]
    assert downs(b, 101) == [(round(w.x + 240), round(w.y + 28 + 135))] and "1000" in brain.asked[0][0]


def test_asks_the_person_and_uses_the_reply(env):
    e, b = env
    brain = use(e, {"status": "ask", "say": "Spend 500 gems?"}, {"status": "ask", "say": "Sure?"})
    e.agent.start("x", [101])
    r = list(e.agent.runs.values())[0]
    assert until(lambda: r["wait"]) and r["wait"]["text"] == "Spend 500 gems?" and not b.got[101]
    e.agent.reply(r["id"], True, "No, only free ones")
    assert until(lambda: r["wait"] and r["wait"]["text"] == "Sure?")
    assert "No, only free ones" in brain.asked[1][1]
    e.agent.reply(r["id"], False)
    assert finish(e)[0]["state"] == "stopped"
    with pytest.raises(ValueError):
        e.agent.reply(r["id"], True)


def test_confirm_mode_acts_only_after_yes(env):
    e, b = env
    brain = use(e, tap(10, 10), tap(20, 20))
    e.agent.start("x", [101], confirm=True)
    r = list(e.agent.runs.values())[0]
    assert until(lambda: r["wait"]) and r["wait"]["kind"] == "confirm" and r["wait"]["steps"] and not b.got[101]
    e.agent.reply(r["id"], False, "wrong button")
    assert until(lambda: len(brain.asked) == 2 and r["wait"]) and not b.got[101] and "wrong button" in brain.asked[1][1]
    e.agent.reply(r["id"], True)
    finish(e)
    assert len(downs(b, 101)) == 1


def test_stopping_limits_and_getting_stuck(env):
    e, b = env

    def slow(text, stop):
        stop.wait(20)
        raise Cancelled()
    use(e, slow)
    e.agent.start("x", [101])
    with pytest.raises(ValueError):
        e.agent.start("again", [101])                   # one job per window
    t = time.time()
    e.stop_all()
    assert finish(e)[0]["state"] == "stopped" and time.time() - t < 1
    use(e, *[tap(10 + i, 10) for i in range(9)])
    e.agent.start("x", [101], limit=2)
    r = finish(e)[0]
    assert r["state"] == "failed" and r["n"] == 2 and "2" in r["say"]
    b.accepts = set()                                   # nothing reacts any more
    brain = use(e, *[tap(10, 10) for i in range(20)])
    e.agent.start("x", [102])
    r = [x for x in finish(e) if x["wins"] == [102]][0]
    assert r["state"] == "failed" and len(brain.asked) == 6 and "did not change" in brain.asked[-1][1]


def test_bad_answers_are_asked_again_once(env):
    e, b = env
    brain = use(e, "I cannot do JSON", tap(9999, 1), tap(10, 10))
    e.agent.start("x", [101])
    r = finish(e)[0]
    assert r["state"] == "failed" and len(brain.asked) == 2 and "could not be used" in brain.asked[1][1] and not b.got[101]
    use(e, "nope", tap(10, 10))
    e.agent.start("x", [101])
    assert finish(e)[0]["state"] == "done" and len(downs(b, 101)) == 1
    use(e, AIError("limit reached"))
    e.agent.start("x", [101])
    assert finish(e)[0]["say"] == "limit reached"


def test_becomes_a_script_that_replays_without_the_ai(env):
    e, b = env
    use(e, {"think": "a", "status": "go", "actions": [{"do": "tap", "x": 10, "y": 10}, {"do": "type", "text": "ab"}, {"do": "wait", "s": .5}]})
    e.agent.start("Say ab", [101])
    r = finish(e)[0]
    m = e.agent.save(r["id"])
    assert m["name"] == "Say ab" and [s["type"] for s in m["steps"]] == ["gesture", "text", "wait"] and all(s["delay"] < 5 for s in m["steps"])
    e.play(m["id"], [103])
    assert until(lambda: e.jobs[103]["state"] == "done")
    assert "".join(g[2] for g in b.got[103] if g[1] == "text") == "ab" and len(downs(b, 103)) == 1
    with pytest.raises(ValueError):
        clean_step({"type": "text", "text": "\n"})


def test_keys_stay_out_of_files_and_the_panel(env, tmp_path):
    e, b = env
    a = e.agent.ai
    a.choose({"use": "gemini", "set": {"gemini": {"way": "plan"}, "claude": {"way": "key", "key": "claude-x"}, "evil": {}}})
    assert a.set["gemini"]["way"] == "key"              # Google does not allow the subscription here
    a.keep_key("gemini", " secret-key-1234567890 ")
    assert a.status["gemini"]["state"] == "ready" and b.secret("gemini") == "secret-key-1234567890"
    assert "secret-key" not in json.dumps(e.state())
    assert not any("secret-key" in open(os.path.join(tmp_path, f)).read() for f in os.listdir(tmp_path))
    with pytest.raises(ValueError):
        a.keep_key("gemini", 'x" -s other "; rm -rf ~')
    a.keep_key("gemini", "")
    assert a.status["gemini"]["state"] == "nokey"
    again = AI(b, str(tmp_path))
    assert (again.use, again.set["claude"]["way"], again.set["claude"]["key"]) == ("gemini", "key", "claude-x")


def fake_tool(folder, name, body):
    p = os.path.join(folder, name)
    with open(p, "w") as f:
        f.write("#!/usr/bin/env python3\nimport sys, json, os, time\n" + body)
    os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)


def test_command_line_tools(env, tmp_path, monkeypatch):
    e, b = env
    d = tmp_path / "bin"
    d.mkdir()
    monkeypatch.setenv("PATH", "%s%s%s" % (d, os.pathsep, os.environ["PATH"]))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "would-bill-the-api")
    monkeypatch.setenv("OPENAI_API_KEY", "would-bill-the-api")
    monkeypatch.setattr(ai_mod, "PLACES", ())
    a = e.agent.ai
    fake_tool(d, "claude", """
if sys.argv[1] == "auth": sys.exit(0)
m = json.loads(sys.stdin.readline())["message"]["content"]
ok = sys.argv[sys.argv.index("--tools") + 1] == "" and "ANTHROPIC_API_KEY" not in os.environ and m[0]["source"]["data"] and os.listdir(".") == []
print(json.dumps({"type": "result", "is_error": not ok, "result": "seen " + m[1]["text"]}))
""")
    assert a.check("claude")["state"] == "ready" and a.ask("s", "hello", b"png", threading.Event()) == "seen hello"
    fake_tool(d, "claude", 'print(json.dumps({"type":"result","is_error":True,"result":"Not logged in"})); sys.exit(1)')
    with pytest.raises(AIError) as x:
        a.ask("s", "hello", b"png", threading.Event())
    assert "claude" in str(x.value) and a.check("claude")["state"] == "nologin"
    fake_tool(d, "claude", "time.sleep(30)")
    stop = threading.Event()
    threading.Timer(.3, stop.set).start()
    t = time.time()
    with pytest.raises(Cancelled):
        a.ask("s", "hello", b"png", stop)
    assert time.time() - t < 3
    a.choose({"use": "chatgpt"})
    fake_tool(d, "codex", """
if sys.argv[1] == "login": sys.exit(1)
v = sys.argv
ok = open(v[v.index("-i") + 1], "rb").read() == b"png" and "read-only" in v and "features.shell_tool=false" in v and "OPENAI_API_KEY" not in os.environ
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "seen " + sys.stdin.read().split()[-1] if ok else "bad"}}))
""")
    assert a.ask("s", "hello", b"png", threading.Event()) == "seen hello" and a.check("chatgpt")["state"] == "nologin"


def test_calls_with_a_key(env, monkeypatch):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    seen = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, dict(self.headers), d))
            code, out = 200, {"content": [{"type": "text", "text": "A"}], "output": [{"type": "reasoning"}, {"type": "message", "content": [{"type": "output_text", "text": "B"}]}],
                              "candidates": [{"content": {"parts": [{"text": "hmm", "thought": True}, {"text": "C"}]}}]}
            if d.get("model") == "bad":
                code, out = 429, {"error": {"message": "Too many requests"}}
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(out).encode())
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(ai_mod, "BASE", {k: "http://127.0.0.1:%d" % srv.server_port for k in ai_mod.BASE})
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    e, b = env
    a = e.agent.ai
    for name, want in (("claude", "A"), ("chatgpt", "B"), ("gemini", "C")):
        a.choose({"use": name, "set": {name: {"way": "key"}}})
        with pytest.raises(AIError):
            a.ask("s", "t", b"png", threading.Event())  # no key yet
        a.keep_key(name, "k" * 20)
        assert a.ask("s", "t", b"png", threading.Event()) == want
        assert "cG5n" in json.dumps(seen[-1][2]) and "k" * 20 not in seen[-1][0]
    a.choose({"use": "claude", "set": {"claude": {"key": "bad"}}})
    with pytest.raises(AIError) as x:
        a.ask("s", "t", b"png", threading.Event())
    assert "Too many requests" in str(x.value)


def test_goes_on_when_the_person_switches_to_another_desktop(env):
    from dataclasses import replace
    e, b = env

    def leave(text, stop):
        b.wins = [replace(w, away=True) for w in b.wins]
        return json.dumps(tap(240, 135))
    use(e, leave, tap(20, 20))
    e.agent.start("x", [101])
    r = finish(e)[0]
    assert (r["state"], r["n"], len(downs(b, 101))) == ("done", 3, 2)


def test_minimized_window_is_opened_again_and_a_closed_one_ends_the_work(env):
    e, b = env[0], env[1]
    gate = threading.Event()

    def ask(system, text, png, stop):
        gate.wait(5)
        return json.dumps({"think": "x", "actions": [{"do": "tap", "x": 100, "y": 100}], "status": "go"})
    e.agent.ai.ask = ask
    e.agent.start("do it", [102])
    r = list(e.agent.runs.values())[0]
    time.sleep(.3)
    b.minimize(102)
    gate.set()
    assert until(lambda: any(g[1] == "down" for g in b.got[102])) and any(w.id == 102 for w in e.windows())
    b.wins = [w for w in b.wins if w.id != 102]
    assert until(lambda: r["state"] == "failed") and "closed" in str(r["say"])


def test_earlier_runs_can_be_cleared(env):
    e, b = env[0], env[1]
    use(e, {"status": "done", "say": "a"}, {"status": "done", "say": "b"})
    e.agent.start("one", [101])
    finish(e)
    e.agent.start("two", [102])
    finish(e)
    a, c = e.agent.runs.values()
    assert a["batch"] != c["batch"] and len(e.agent.state()["runs"]) == 2
    e.agent.forget()
    assert [r["goal"] for r in e.agent.runs.values()] == ["two"]                # the latest one stays


def test_answers_are_remembered_for_the_next_task(env):
    e, b = env[0], env[1]
    brain = use(e, {"status": "ask", "say": "Which team?"}, {"status": "done", "say": "sent"}, {"status": "done"}, {"status": "done"}, {"status": "done"})
    e.agent.start("summon and rally", [102])
    assert until(lambda: any(r["wait"] for r in e.agent.runs.values()))
    e.agent.reply(list(e.agent.runs)[0], True, "Team 2")
    finish(e)
    assert "Already known" not in brain.asked[0][1] and 'The user answered: "Team 2"' in brain.asked[1][1]
    e.agent.start("summon and rally", [102])                                    # the same task in the same window
    finish(e)
    text = brain.asked[2][1]
    assert 'You asked: "Which team?" The user answered: "Team 2"' in text and "The same task as now: finished after 2 steps. Result: sent" in text
    b.wins = [replace(w, app="Other") if w.id == 103 else w for w in b.wins]
    e.agent.start("read mail", [103])                                           # another app knows nothing about it
    finish(e)
    assert "Team 2" not in brain.asked[3][1]
    again = Engine(b, MacroStore(e.store.folder))                               # and it survives a restart
    assert again.agent.notes.about(b.wins[0].app, "x")[0].endswith('(That was for the task "summon and rally".)')
    e.agent.notes.remove(e.agent.notes.items[0]["id"])
    e.agent.start("summon and rally", [102])
    finish(e)
    assert "Team 2" not in brain.asked[4][1]


def test_notes_leave_out_secrets_and_stay_short(tmp_path):
    n = Notes(str(tmp_path))
    for q, a in (("What is the password?", "hunter2"), ("\u8acb\u8f38\u5165\u9a57\u8b49\u78bc", "123456"), ("Go on?", "my password is x")):
        assert not n.add("ask", a, q, "g", "app")
    assert not n.add("told", "  ") and not n.add("no", "", "tap it") and n.items == []
    assert n.add("ask", "", "Go on?", "g", "app") and n.about("app", "g") == ['- You asked: "Go on?" The user answered: "Yes."']
    n.add("ask", "no", "Go on?", "g", "app")                                    # a new answer replaces the old one
    assert len(n.items) == 1 and n.items[0]["a"] == "no"
    for i in range(120):
        n.add("told", "%d %s" % (i, "x" * 200), app="app")
    n.add("ask", "Team 2", "Which team?", "g", "app")
    lines = n.about("app", "g")
    assert len(n.items) == 80 and sum(map(len, lines)) <= 6000 and "Team 2" in lines[-1] and "119" in " ".join(lines)
    n.remove("")
    assert Notes(str(tmp_path)).items == []


def test_long_waits_are_for_countdowns_only():
    assert to_steps([{"do": "wait", "s": 556}], 100, 100)[0]["delay"] == 556
    assert to_steps([{"do": "wait", "s": 99999}], 100, 100)[0]["delay"] == 900
    assert to_steps([{"do": "hold", "x": 1, "y": 1, "s": 556}], 100, 100)[0]["points"][-1][0] == 10
