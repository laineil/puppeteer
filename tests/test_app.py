"""The installed app: starting without a terminal, quitting and removing itself. macOS parts are stand-ins."""
import hashlib
import importlib.util
import json
import os
import re
import ssl
import subprocess
import sys
import threading
import time
import types
import urllib.error
import urllib.request

import pytest

from puppeteer import __version__, app, update, window
from puppeteer.engine import Engine
from puppeteer.fake import FakeBackend
from puppeteer.model import MacroStore
from puppeteer.server import make_server

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(app.__file__)))


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """An installed app with scripts, a key and one app that was set to full speed."""
    home = tmp_path / "home"
    bundle, data = home / "Applications" / "Puppeteer.app", home / "Library" / "Application Support" / "Puppeteer"
    for d in (bundle, data, home / "Library" / "Logs"):
        d.mkdir(parents=True)
    (home / "Library" / "Logs" / "Puppeteer.log").write_text("x")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(app, "BUNDLE", str(bundle))
    monkeypatch.setattr(app, "SUPPORT", str(data.parent))
    e = Engine(FakeBackend(2), MacroStore(str(data)))
    e.store.save({"name": "Mail", "steps": []})
    e.agent.ai.keep_key("gemini", "k" * 30)
    e.select(101, [102])
    e.full_speed(True)
    gone, ran = [], []

    def trash(p):
        gone.append(p)
        os.rename(p, str(tmp_path / ("trash%d" % len(gone))))
        return True
    return types.SimpleNamespace(e=e, home=home, bundle=str(bundle), data=str(data), gone=gone, ran=ran, trash=trash,
                                 run=lambda cmd, **k: ran.append(cmd))


def test_uninstall_keeps_scripts_unless_asked(mac):
    assert mac.e.opts["fast"] == ["demo.app"]
    assert app.uninstall(mac.e, False, mac.trash, mac.run) == []
    assert mac.gone == [mac.bundle] and len(MacroStore(mac.data).list()) == 1
    assert not mac.e.b.secrets and mac.e.b.fast is False and json.load(open(mac.e._opts_path))["fast"] == []
    assert mac.ran == [["/usr/bin/tccutil", "reset", "All", app.BUNDLE_ID], ["/usr/bin/defaults", "delete", app.BUNDLE_ID]]
    assert not (mac.home / "Library" / "Logs" / "Puppeteer.log").exists()


def test_uninstall_with_scripts_also_moves_the_older_folder(mac):
    old = os.path.join(app.SUPPORT, "MultiPilot")
    os.mkdir(old)
    assert app.uninstall(mac.e, True, mac.trash, mac.run) == []
    assert mac.gone == [mac.data, old, mac.bundle] and not os.path.exists(mac.data)


def test_uninstall_says_what_is_left(mac):
    assert app.uninstall(mac.e, True, lambda p: False, mac.run) == [mac.data, mac.bundle] and os.path.isdir(mac.data)


def call(srv, path, body=None):
    r = urllib.request.Request("http://127.0.0.1:%d/%s" % (srv.server_address[1], path), None if body is None else json.dumps(body).encode(),
                               {"X-Token": srv.token})
    return urllib.request.urlopen(r).read()


def test_only_the_installed_app_can_be_quit_or_removed(mac, monkeypatch):
    srv = make_server(mac.e, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    done = []
    monkeypatch.setattr(app, "quit_app", lambda after=0: done.append("quit"))
    monkeypatch.setattr(app, "restart", lambda: done.append("restart"))
    monkeypatch.setattr(app, "to_trash", mac.trash)
    monkeypatch.setattr(app.subprocess, "run", mac.run)
    assert b'"app": "browser"' in call(srv, "panel")
    call(srv, "api/app/restart", {})
    call(srv, "api/app/quit", {})
    assert json.loads(call(srv, "api/app/uninstall", {"scripts": False})) == {"left": [], "stay": False}
    assert done == ["restart", "quit", "quit"] and mac.gone == [mac.bundle]
    monkeypatch.setattr(app, "BUNDLE", "")
    assert b'"app": ""' in call(srv, "panel")
    for p in ("quit", "restart", "uninstall"):
        with pytest.raises(urllib.error.HTTPError):
            call(srv, "api/app/" + p, {})
    assert len(done) == 3
    srv.shutdown()


def test_another_puppeteer_is_recognized(mac):
    srv = make_server(mac.e, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    from puppeteer.__main__ import free
    assert app.answers(port) and not free(port)
    srv.shutdown()
    srv.server_close()
    assert not app.answers(port) and free(port)


@pytest.mark.parametrize("deaf", [False, True])
def test_an_older_copy_makes_room(monkeypatch, deaf):
    from puppeteer.__main__ import free
    port, asked = 8764 + deaf, []
    code = "import signal,sys;%ssys.argv=['x','--demo','--no-open','--port','%d'];from puppeteer.__main__ import main;main()" % (
        "signal.signal(signal.SIGINT,signal.SIG_IGN);" if deaf else "", port)
    old = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        if app.answers(port):
            break
        time.sleep(.1)
    monkeypatch.setattr(app, "ask", lambda *a: asked.append(a) or False)
    assert not app.take_over(port, "en", free) and old.poll() is None      # cancelled, so nothing was closed
    monkeypatch.setattr(app, "ask", lambda *a: asked.append(a) or True)
    assert app.take_over(port, "en", free) and old.wait(timeout=5) == (-15 if deaf else 0)
    assert free(port) and len(asked) == 2 and "Close It and Continue" in asked[0]


def test_tools_of_the_login_shell_are_found(tmp_path, monkeypatch):
    shell = tmp_path / "sh"
    shell.write_text('#!/bin/sh\necho welcome\nPATH="/opt/tools:$PATH:/usr/bin"\neval "$2"\n')
    shell.chmod(0o755)
    monkeypatch.setenv("SHELL", str(shell))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    app.shell_path()
    assert os.environ["PATH"] == "/usr/bin:/bin:/opt/tools"
    monkeypatch.setenv("SHELL", str(tmp_path / "none"))
    app.shell_path()                                       # a broken shell changes nothing
    assert os.environ["PATH"] == "/usr/bin:/bin:/opt/tools"


def test_restart_waits_for_this_program_to_end(monkeypatch, tmp_path):
    ran = []
    monkeypatch.setattr(app, "quit_app", lambda *a: ran.append("quit"))
    monkeypatch.setattr(app, "BUNDLE", "/Applications/Puppeteer.app")
    app.restart(lambda cmd, **k: ran.append(cmd))
    cmd = ran[0]
    assert ran[1] == "quit" and cmd[-2:] == [str(os.getpid()), "/Applications/Puppeteer.app"]
    p = subprocess.Popen(["sleep", "1"])
    threading.Thread(target=p.wait, daemon=True).start()
    out = subprocess.run(cmd[:2] + [cmd[2].replace("exec /usr/bin/open", "echo")] + ["sh", str(p.pid), "X.app"], capture_output=True, timeout=10)
    assert out.stdout.strip() == b"X.app" and p.returncode == 0


class Any:
    """Stands in for AppKit objects: accepts every call and writes it down."""
    def __init__(self, name, log, **known):
        self.__dict__.update(known, _name=name, _log=log)

    def __getattr__(self, k):
        if k.startswith("__"):
            raise AttributeError(k)
        return lambda *a: (self._log.append((self._name, k, a)), self)[1]


@pytest.fixture
def cocoa(monkeypatch):
    """Just enough of macOS to run the window code."""
    log, kit, found, web, helper = [], types.ModuleType("AppKit"), types.ModuleType("Foundation"), types.ModuleType("WebKit"), types.ModuleType("AppHelper")
    rect = types.SimpleNamespace(size=types.SimpleNamespace(width=1240, height=840), origin=types.SimpleNamespace(x=0, y=0))
    app_ = Any("app", log, currentEvent=lambda: None, isActive=lambda: False)
    box = Any("box", log, bounds=lambda: rect)
    win = Any("win", log, contentView=lambda: box, isMiniaturized=lambda: True, isVisible=lambda: True, delegate=lambda: "delegate")
    kit.NSWorkspace = types.SimpleNamespace(sharedWorkspace=lambda: types.SimpleNamespace(notificationCenter=lambda: Any("center", log)))
    kit.NSWorkspaceDidActivateApplicationNotification, kit.NSWorkspaceApplicationKey = "switched", "app"
    for n in ("NSMenu", "NSMenuItem", "NSAppearance", "NSColor", "NSPasteboard"):
        setattr(kit, n, Any(n, log))
    kit.NSApplication = types.SimpleNamespace(sharedApplication=lambda: app_)
    kit.NSWindow = types.SimpleNamespace(alloc=lambda: types.SimpleNamespace(initWithContentRect_styleMask_backing_defer_=lambda *a: (log.append(("win", "init", a)), win)[1]))
    kit.NSScreen = types.SimpleNamespace(screens=lambda: [types.SimpleNamespace(frame=lambda: types.SimpleNamespace(size=types.SimpleNamespace(height=1080)))])
    kit.NSView = type("NSView", (), {"alloc": classmethod(lambda c: c()), "initWithFrame_": lambda s, r: s, "setAutoresizingMask_": lambda s, m: None})
    for n, v in dict(NSApplicationActivationPolicyRegular=0, NSTerminateNow=1, NSEventTypeKeyDown=10, NSWindowStyleMaskTitled=1, NSWindowStyleMaskClosable=2,
                     NSWindowStyleMaskMiniaturizable=4, NSWindowStyleMaskResizable=8, NSWindowStyleMaskFullSizeContentView=32768, NSBackingStoreBuffered=2,
                     NSWindowTitleHidden=1, NSViewWidthSizable=2, NSViewHeightSizable=16, NSViewMinYMargin=8, NSModalResponseOK=1, NSPasteboardTypeString="text").items():
        setattr(kit, n, v)
    found.NSObject = type("NSObject", (), {"alloc": classmethod(lambda c: c()), "init": lambda s: s})
    found.NSURL = types.SimpleNamespace(URLWithString_=str)
    found.NSURLRequest = types.SimpleNamespace(requestWithURL_=str)
    found.NSMakeRect, found.NSMakeSize = (lambda *a: a), (lambda *a: a)
    web.WKWebView, web.WKWebViewConfiguration = Any("web", log), Any("conf", log)
    helper.callAfter = lambda f: threading.Thread(target=f).start()
    tools = types.ModuleType("PyObjCTools")
    tools.AppHelper = helper
    for n, m in (("AppKit", kit), ("Foundation", found), ("WebKit", web), ("PyObjCTools", tools), ("PyObjCTools.AppHelper", helper)):
        monkeypatch.setitem(sys.modules, n, m)
    for n in ("_win", "_web"):
        monkeypatch.setattr(window, n, None)
    monkeypatch.setattr(window, "ending", False)
    return types.SimpleNamespace(log=log, kit=kit, app=app_, win=win, web=web, did=lambda k: [a for n, x, a in log if x == k])


def test_the_app_has_its_own_window(mac, cocoa, monkeypatch):
    opened = []
    monkeypatch.setattr(app, "open_url", opened.append)
    app.serve(mac.e, "http://x/")
    assert window.exists() and cocoa.did("loadRequest_") == [("http://x/",)] and cocoa.log[-1][1] == "run" and opened == []
    assert cocoa.did("init")[0][1] == 32783 and ("app", "setActivationPolicy_", (0,)) in cocoa.log
    actions = [a[1] for a in cocoa.did("initWithTitle_action_keyEquivalent_")]
    assert {"terminate:", "copy:", "paste:", "selectAll:", "performClose:", "hideOtherApplications:", "choose:"} <= set(actions)
    d = cocoa.did("setDelegate_")[0][0]
    for again in (lambda: d.applicationDidFinishLaunching_(None), lambda: d.applicationShouldHandleReopen_hasVisibleWindows_(None, False), lambda: d.choose_(entry("show"))):
        cocoa.log.clear()
        again()
        assert cocoa.did("makeKeyAndOrderFront_") and cocoa.did("deminiaturize_")
    assert not d.applicationShouldTerminateAfterLastWindowClosed_(None)      # closing the window keeps scripts running
    mac.e.set_sync(True)
    assert d.applicationShouldTerminate_(None) == 1 and not mac.e.sync


def test_without_a_window_the_browser_is_used(mac, cocoa, monkeypatch):
    opened = []
    monkeypatch.setattr(app, "open_url", opened.append)
    del cocoa.web.WKWebView
    app.serve(mac.e, "http://x/")
    cocoa.did("setDelegate_")[0][0].applicationDidFinishLaunching_(None)
    assert opened == ["http://x/"] and not window.exists() and cocoa.log[-1][1] == "run"


def test_a_panel_that_does_not_load_opens_in_the_browser(mac, cocoa, monkeypatch):
    opened = []
    monkeypatch.setattr(app, "open_url", opened.append)
    app.serve(mac.e, "http://x/")
    d = cocoa.did("setDelegate_")[0][0]
    failed = lambda code: d.webView_didFailProvisionalNavigation_withError_(None, None, types.SimpleNamespace(code=lambda: code))
    failed(-999)                                                              # cancelled by a reload
    assert window.exists() and opened == []
    failed(-1022)                                                             # blocked by macOS
    assert not window.exists() and opened == ["http://x/"] and cocoa.did("orderOut_")
    d.choose_(entry("show"))
    assert opened == ["http://x/"] * 2


def entry(does):
    """A menu item of our own."""
    said = types.SimpleNamespace(title=None)
    said.representedObject, said.setTitle_ = (lambda: does), (lambda t: setattr(said, "title", t))
    return said


def test_every_menu_command_reaches_the_panel(mac, cocoa, monkeypatch):
    panel = open(os.path.join(ROOT, "puppeteer", "panel.html"), encoding="utf-8").read()
    buttons = dict(re.findall(r'(\w+):\["\w+","#(\w+)"\]', re.search(r"const MENU=\{(.*?)\};", panel).group(1)))
    opened, ran, stopped = [], [], threading.Event()
    monkeypatch.setattr(app, "open_url", opened.append)
    monkeypatch.setattr(app.subprocess, "Popen", lambda cmd, **k: ran.append(cmd))
    monkeypatch.setattr(mac.e, "stop_all", stopped.set)
    monkeypatch.setattr(update.updater, "check", lambda: None)
    app.serve(mac.e, "http://x/")
    d = cocoa.did("setDelegate_")[0][0]
    own = [i[1] for _, items in window.MENUS for i in items if i and not i[1].endswith(":")]
    assert [x for x in set(own) if own.count(x) > 1] == ["page:settings"] and set(app.WHERE) <= set(own)
    scripts = lambda: [a[0] for a in cocoa.did("evaluateJavaScript_completionHandler_")]
    for does in own:
        n = len(scripts()), len(opened), len(ran)
        d.choose_(entry(does))
        if does in buttons:
            assert scripts()[-1] == 'menuDo("%s")' % does and 'id="%s"' % buttons[does] in panel
        elif does.startswith("page:"):
            assert scripts()[-1] == 'go("%s")' % does[5:] and 'data-p="%s"' % does[5:] in panel
        else:
            assert does in ("update", "stop", "show") or (len(opened), len(ran)) != n[1:], does
    assert stopped.wait(2) and ran == [["/usr/bin/open", "-R", app.LOG]]
    assert opened == [app.HUB + "blob/master/README.md", app.HUB + "blob/master/CHANGELOG.md", app.HUB + "issues"]
    mac.e.set_opts({"lang": "zh-TW"})
    d.choose_(entry("guide"))
    assert opened[-1].endswith("README.zh-TW.md") and os.path.exists(os.path.join(ROOT, "README.zh-TW.md"))
    window.drop()                                                             # in the browser it only opens the right page
    for does in own:
        d.choose_(entry(does))
    assert {"http://x/#sync", "http://x/#rec", "http://x/#ai", "http://x/#settings", "http://x/#update"} <= set(opened)


def test_menu_items_say_what_they_will_do(mac, cocoa):
    app.serve(mac.e, "http://x/")
    d, item = cocoa.did("setDelegate_")[0][0], entry("sync")
    said = []
    for on in (False, True):
        mac.e.sync = on
        assert d.validateMenuItem_(item) is True
        said.append(item.title)
    assert said == ["Start sync", "Stop sync"]
    mac.e.sync = False
    assert d.validateMenuItem_(entry("unfollow")) is True
    follow, leave = entry("follow"), entry("unfollow")
    assert d.validateMenuItem_(follow) and d.validateMenuItem_(leave) and (follow.title, leave.title) == ("All follow", "Unfollow all")
    mac.e.add_group()
    assert d.validateMenuItem_(follow) and not d.validateMenuItem_(leave)     # the new group is empty, and the names say which one it is
    assert (follow.title, leave.title) == ("The rest follow group 2", "Unfollow all in group 2")
    marks, behind = [], entry("behind")
    behind.setState_ = marks.append
    assert d.validateMenuItem_(behind)
    mac.e.set_opts({"behind": True})
    assert d.validateMenuItem_(behind) and marks == [0, 1]


def test_a_shortcut_that_works_everywhere_is_not_done_twice(mac, cocoa):
    app.serve(mac.e, "http://x/")
    d = cocoa.did("setDelegate_")[0][0]
    event = types.SimpleNamespace(type=lambda: 10, modifierFlags=lambda: window.CONTROL | window.OPTION | 256)
    cocoa.app.currentEvent = lambda: event
    d.choose_(entry("sync"))
    assert cocoa.did("evaluateJavaScript_completionHandler_") == []           # the hotkey has already done it
    mac.e.b.permissions = lambda: {"input": False}
    d.choose_(entry("sync"))                                                  # hotkeys are not allowed, so the menu has to
    event.type = lambda: 2
    mac.e.b.permissions = lambda: {"input": True}
    d.choose_(entry("sync"))                                                  # chosen with the mouse
    assert cocoa.did("evaluateJavaScript_completionHandler_") == [('menuDo("sync")', None)] * 2


def test_permissions_are_only_cleared_when_macos_does_not_know_the_app_any_more(mac, monkeypatch):
    info = os.path.join(mac.bundle, "Contents", "Info.plist")
    os.makedirs(os.path.dirname(info))
    open(info, "w").close()
    asked = []

    def start(version, built, trusted):
        monkeypatch.setattr(app, "__version__", version)
        os.utime(info, (built, built))
        mac.ran.clear()
        said = app.renew_permissions(mac.data, lambda: (asked.append(1), trusted)[1], mac.run)
        assert mac.ran == ([["/usr/bin/tccutil", "reset", "All", app.BUNDLE_ID]] if said else [])
        return said
    assert start("2.3.0", 100, False)                                         # the first start, or an update with another signature
    assert not start("2.3.0", 100, False) and len(asked) == 1                 # still not allowed: leave the entries alone
    assert not start("2.4.0", 200, True)                                      # an update that macOS recognizes keeps them
    assert start("2.4.0", 300, False)                                         # the same version built again without the certificate
    assert len(mac.e.store.list()) == 1                                       # the note is not taken for a script


def test_the_signature_is_the_same_for_every_version():
    """The rule must say: this ID and this certificate. Compared with what Apple's format looks like."""
    spec = importlib.util.spec_from_file_location("build", os.path.join(ROOT, "packaging", "build.py"))
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    der = b"pretend certificate"
    rule = build.requirement("-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n" + ssl.DER_cert_to_PEM_cert(der))
    name = app.BUNDLE_ID.encode()
    assert rule[:12] == b"\xfa\xde\x0c\x00" + len(rule).to_bytes(4, "big") + b"\0\0\0\1" and len(rule) % 4 == 0
    assert rule[12:24] == b"\0\0\0\6\0\0\0\2" + len(name).to_bytes(4, "big") and name in rule
    assert rule.endswith(b"\0\0\0\4\0\0\0\0\0\0\0\x14" + hashlib.sha1(der).digest())


def test_updates_from_the_menu_and_from_the_panel(mac, cocoa, monkeypatch):
    did, opened, u = [], [], update.updater
    for n in ("check", "install", "cancel"):
        monkeypatch.setattr(u, n, lambda n=n: did.append(n))
    monkeypatch.setattr(app, "open_url", opened.append)
    app.serve(mac.e, "http://x/")
    assert ("Check for Updates\u2026", "choose:", "") in cocoa.did("initWithTitle_action_keyEquivalent_")
    d = cocoa.did("setDelegate_")[0][0]
    d.choose_(entry("update"))
    assert did == ["check"] and cocoa.did("evaluateJavaScript_completionHandler_") == [("showUpdate()", None)] and opened == []
    window.drop()
    d.choose_(entry("update"))                                                      # without a window the browser shows it
    assert did == ["check"] * 2 and opened == ["http://x/#update"]
    srv = make_server(mac.e, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    assert json.loads(call(srv, "api/state"))["update"]["now"] == __version__
    for do in ("install", "cancel"):
        call(srv, "api/app/update", {"do": do})
    with pytest.raises(urllib.error.HTTPError):
        call(srv, "api/app/update", {"do": "remove"})
    assert did[2:] == ["install", "cancel"]
    monkeypatch.setattr(app, "BUNDLE", "")
    assert json.loads(call(srv, "api/state"))["update"] is None
    with pytest.raises(urllib.error.HTTPError):
        call(srv, "api/app/update", {"do": "check"})
    srv.shutdown()


def test_what_the_panel_asks_of_its_window(mac, cocoa, monkeypatch, tmp_path):
    opened = []
    monkeypatch.setattr(app, "open_url", opened.append)
    monkeypatch.setattr(app, "quit_app", lambda *a: opened.append("quit"))
    monkeypatch.setattr(app, "to_trash", mac.trash)
    monkeypatch.setattr(app.subprocess, "run", mac.run)
    app.serve(mac.e, "http://x/")
    srv = make_server(mac.e, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    assert b'data-app="window"' in call(srv, "panel") and b'"app": "window"' in call(srv, "panel")

    call(srv, "api/app/look", {"color": [255, 0, 300], "mode": "dark"})
    assert cocoa.did("appearanceNamed_") == [("NSAppearanceNameDarkAqua",)] and cocoa.did("colorWithSRGBRed_green_blue_alpha_") == [(1.0, 0.0, 1.0, 1.0)]
    call(srv, "api/app/look", {"color": [0, 0, 0], "mode": "auto"})
    assert cocoa.did("setAppearance_")[-1] == (None,)                        # follow the system
    call(srv, "api/app/copy", {"text": "ls"})
    assert cocoa.did("setString_forType_") == [("ls", "text")]
    call(srv, "api/app/open", {"url": "https://example.com/"})
    for bad in ("file:///etc/passwd", "http://x/", ""):
        with pytest.raises(urllib.error.HTTPError):
            call(srv, "api/app/open", {"url": bad})
    assert opened == ["https://example.com/"]

    def chooser(path):
        return types.SimpleNamespace(setNameFieldStringValue_=lambda n: opened.append(n), runModal=lambda: 1 if path else 0,
                                     URL=lambda: types.SimpleNamespace(path=lambda: str(path)))
    mid, file = mac.e.store.list()[0]["id"], tmp_path / "mail.json"
    cocoa.kit.NSSavePanel = types.SimpleNamespace(savePanel=lambda: chooser(file))
    cocoa.kit.NSOpenPanel = types.SimpleNamespace(openPanel=lambda: chooser(file))
    assert json.loads(call(srv, "api/app/export", {"id": mid, "name": "Mail"})) == {"path": str(file)} and opened[-1] == "Mail.json"
    assert json.loads(call(srv, "api/app/import", {}))["macro"]["name"].startswith("Mail") and len(mac.e.store.list()) == 2
    file.write_text("not json")
    with pytest.raises(urllib.error.HTTPError) as e:
        call(srv, "api/app/import", {})
    assert e.value.code == 400
    cocoa.kit.NSOpenPanel = types.SimpleNamespace(openPanel=lambda: chooser(None))
    assert json.loads(call(srv, "api/app/import", {})) == {"macro": None}

    call(srv, "api/lang", {"lang": "zh-TW"})
    assert cocoa.did("setTitle_")[-1] == ("Puppeteer",) and cocoa.did("initWithTitle_action_keyEquivalent_")[-1][0] != "Show Log File in Finder"
    assert json.loads(call(srv, "api/app/uninstall", {"scripts": False})) == {"left": [], "stay": True}
    d = cocoa.did("setDelegate_")[0][0]
    assert "quit" not in opened and d.applicationShouldTerminateAfterLastWindowClosed_(None)      # the last page stays until it is closed
    srv.shutdown()


def test_the_panel_window_is_never_controlled(mac, cocoa):
    """It lies on top of the main window. Clicks and typing there belong to the panel, not to the window behind it."""
    e, b = mac.e, mac.e.b
    w = b.list_windows()[0]
    e.set_opts({"keyboard": True})
    e.select(101, [102])
    e.set_sync(True)

    def use(x, y):
        n = sum(map(len, b.got.values()))
        for k in ("down", "up"):
            e.feed({"kind": k, "button": 0, "x": x, "y": y, "t": time.monotonic()})
        for down in (True, False):
            e.feed({"kind": "key", "down": down, "code": 0, "flags": 0, "t": time.monotonic(), "repeat": False})
        e._events.join()
        return sum(map(len, b.got.values())) - n
    x, y = w.x + w.w / 2, w.y + w.h / 2
    assert use(x, y) > 0
    b.panel_at(w.x, w.y, w.w, w.h)
    e.windows()
    assert use(x, y) == 0
    st = e.state()
    assert [v["id"] for v in st["windows"]] == [101, 102] and st["windows"][0]["covered"] == 100


def test_side_by_side_moves_the_panel_window(mac):
    mac.e.b.panel_at(0, 38, 800, 700)
    mac.e.select(101, [102])
    mac.e.dock()
    wins = {w.id: w for w in mac.e.b.list_windows()}
    sx, sy, sw, sh = mac.e.b.screen_area()
    assert wins[900].x + wins[900].w == sx + sw and wins[900].h == sh and wins[900].own
    assert max(wins[101].x + wins[101].w, wins[102].x + wins[102].w) <= wins[900].x


def test_the_panel_goes_behind_again_when_the_person_returns_to_the_windows(mac, cocoa, monkeypatch):
    app.serve(mac.e, "http://x/")
    d, b = cocoa.did("setDelegate_")[0][0], mac.e.b
    assert cocoa.did("addObserver_selector_name_object_") == [(d, "switched:", "switched", None)]
    b.panel_at(0, 38, 800, 700)
    monkeypatch.setattr(b, "send_back", lambda w, idle=False: window.back(idle))

    def switch(pid):
        cocoa.log.clear()
        d.switched_(types.SimpleNamespace(userInfo=lambda: {"app": types.SimpleNamespace(processIdentifier=lambda: pid)}))
        time.sleep(.15)
        return len(cocoa.did("orderBack_"))
    game = next(w.pid for w in b.wins if w.id == 101)
    assert switch(game) == 0                                                 # not side by side yet
    mac.e.set_opts({"behind": True})
    assert switch(game) == 0
    mac.e.dock()
    assert cocoa.did("orderBack_") == [(None,)]
    assert switch(game) == 1 and switch(4242) == 0 and switch(os.getpid()) == 0      # another app leaves the panel alone
    cocoa.app.isActive = lambda: True                                        # called up again in the meantime
    assert switch(game) == 0
    cocoa.app.isActive, cocoa.win.isVisible = (lambda: False), (lambda: False)
    assert switch(game) == 0                                                 # closed by the person, so it stays closed
    cocoa.win.isVisible = lambda: True
    mac.e.set_opts({"behind": False})
    assert switch(game) == 0


def test_moving_counts_from_the_top_left(mac, cocoa):
    assert window.move(1, 2, 3, 4) is False                                  # no window yet
    app.serve(mac.e, "http://x/")
    assert window.move(1335, 38, 585, 962) is True and cocoa.did("setFrame_display_") == [((1335, 80, 585, 962), True)]


def test_a_crash_is_shown(capsys):
    ran = []
    try:
        raise OSError("no disk")
    except OSError as e:
        app.crashed(e, "en", lambda cmd, **k: ran.append(cmd))
    assert ran[0][-1].startswith("OSError: no disk. Details are in ") and "Traceback" in capsys.readouterr().err


def test_installer_and_program_agree():
    read = lambda f: open(os.path.join(ROOT, "packaging", f), encoding="utf-8").read()
    assert 'ID = "%s"' % app.BUNDLE_ID in read("build.py") and '"$REGISTER" -f "$APP"' in read("postinstall")
    assert not any("tccutil" in read(f) for f in ("preinstall", "postinstall"))      # an update must not take permissions away
    assert "signing/" in open(os.path.join(ROOT, ".gitignore"), encoding="utf-8").read().split()
    pinned = re.findall(r"^([\w-]+)==\S+ --hash=sha256:[0-9a-f]{64}$", read("requirements.txt"), re.M)
    needed = re.findall(r"^([\w-]+)", open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8").read(), re.M)
    assert {n.lower() for n in needed} <= set(pinned)
    assert all(re.fullmatch(r"[0-9a-f]{64}", i["sha256"]) for i in json.loads(read("runtime.json")))
