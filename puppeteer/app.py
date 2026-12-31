"""Runs Puppeteer as a normal Mac app: own Dock icon, menu and log file, no terminal needed.

The app in Applications contains its own Python. Its small starter sets PUPPETEER_APP to the path of the
app, which is how this program knows that it was not started with start.sh.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from typing import Callable, List

from . import __version__, window
from .i18n import T

BUNDLE = os.environ.get("PUPPETEER_APP") or ""          # /Applications/Puppeteer.app, or empty when run from source
BUNDLE_ID = "io.github.laineil.puppeteer"
LOG = os.path.expanduser("~/Library/Logs/Puppeteer.log")
SUPPORT = os.path.expanduser("~/Library/Application Support")
LEFTOVERS = ("~/Library/Logs/Puppeteer.log", "~/Library/Logs/Puppeteer.old.log",
             "~/Library/Preferences/%s.plist" % BUNDLE_ID,
             "~/Library/Caches/%s" % BUNDLE_ID,
             "~/Library/WebKit/%s" % BUNDLE_ID,
             "~/Library/HTTPStorages/%s" % BUNDLE_ID,
             "~/Library/Saved Application State/%s.savedState" % BUNDLE_ID)


HUB = "https://github.com/laineil/puppeteer/"
PAGES = {"guide": (HUB + "blob/master/README.md", HUB + "blob/master/README.zh-TW.md"),
         "news": (HUB + "blob/master/CHANGELOG.md", HUB + "blob/master/CHANGELOG.zh-TW.md"),
         "report": (HUB + "issues",) * 2}
# With several groups these say which one they are about
NAMES = {"follow": ("ui.all_follow", "ui.group_rest"), "unfollow": ("ui.no_follow", "ui.group_leave"),
         "todock": ("ui.to_dock", "ui.group_to_dock"), "fromdock": ("ui.from_dock", "ui.group_from_dock")}
HOTKEYS = ("sync", "rec", "stop")
WHERE = {"update": "update", "sync": "sync", "follow": "sync", "unfollow": "sync", "dock": "sync", "behind": "sync", "todock": "sync", "fromdock": "sync", "alldock": "sync",
         "rec": "rec", "restart": "settings", "uninstall": "settings"}


# ---------- start ----------
def prepare() -> None:
    """Without a terminal nobody would see the output, so it goes to a log file."""
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    if os.path.exists(LOG) and os.path.getsize(LOG) > 1_000_000:
        os.replace(LOG, LOG[:-4] + ".old.log")
    sys.stdout = sys.stderr = open(LOG, "a", encoding="utf-8", buffering=1)
    for k in [k for k in os.environ if k.startswith("PYTHON")]:     # meant for this program, not for tools it starts
        del os.environ[k]
    threading.Thread(target=shell_path, daemon=True).start()


def renew_permissions(folder: str, trusted: Callable = None, run: Callable = None) -> bool:
    """macOS ties permissions to the signature of the app. When an update has another signature, the old entries
    still look allowed but do nothing. Clear them then, so that they can be allowed again. Returns whether that was needed.
    """
    note, info = os.path.join(folder, "last-start.txt"), os.path.join(BUNDLE, "Contents", "Info.plist")
    now = "%s %d" % (__version__, os.path.getmtime(info) if os.path.exists(info) else 0)
    try:
        with open(note, encoding="utf-8") as f:
            if f.read() == now:
                return False
    except OSError:
        pass
    if trusted is None:
        from ApplicationServices import AXIsProcessTrusted as trusted
    lost = not trusted()
    if lost:
        try:
            (run or subprocess.run)(["/usr/bin/tccutil", "reset", "All", BUNDLE_ID], capture_output=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            traceback.print_exc()
    with open(note, "w", encoding="utf-8") as f:
        f.write(now)
    return lost


def shell_path() -> None:
    """Apps opened from Finder do not get the PATH of the person's shell, so the AI tools would not be found."""
    try:
        r = subprocess.run([os.environ.get("SHELL") or "/bin/zsh", "-ilc", 'printf "<<%s>>" "$PATH"'], capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=10, start_new_session=True)
        found = re.findall(r"<<(.*?)>>", r.stdout.decode(errors="replace"), re.S)
    except (OSError, subprocess.SubprocessError):
        return
    if found:
        have = os.environ.get("PATH", "").split(os.pathsep)
        os.environ["PATH"] = os.pathsep.join(have + [p for p in found[-1].split(os.pathsep) if p and p not in have])


def answers(port: int) -> bool:
    """Is it another Puppeteer that holds this port, for example one started in a terminal?"""
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        c.request("GET", "/favicon.ico")
        return (c.getresponse().getheader("Server") or "").startswith("Puppeteer")
    except (OSError, http.client.HTTPException):
        return False


def crashed(e: BaseException, lang: str, run: Callable = subprocess.run) -> None:
    """Without a terminal an error would go unnoticed, so say it in a window."""
    traceback.print_exc()
    run(["/usr/bin/osascript", "-e", "on run a", "-e", "display alert (item 1 of a) message (item 2 of a)", "-e", "end run",
         T("app.crash").to(lang), T("app.crash_hint", err="%s: %s" % (type(e).__name__, e), log=LOG).to(lang)], capture_output=True)


def open_url(url: str) -> None:
    import AppKit
    from Foundation import NSURL
    AppKit.NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(url))


def ask(title: str, text: str, *buttons: str) -> bool:
    """A small window in front of everything. True when the first button was chosen."""
    import AppKit
    AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
    box = AppKit.NSAlert.alloc().init()
    box.setMessageText_(title)
    box.setInformativeText_(text)
    for b in buttons:
        box.addButtonWithTitle_(b)
    return box.runModal() == AppKit.NSAlertFirstButtonReturn


def end_other(port: int, free: Callable[[int], bool]) -> bool:
    """End the Puppeteer that holds this port. It is asked first, so it can stop its scripts, and ended if it does not react."""
    lsof = shutil.which("lsof", path="/usr/sbin:/usr/bin") or "lsof"
    try:
        found = subprocess.run([lsof, "-nP", "-a", "-u", str(os.getuid()), "-iTCP:%d" % port, "-sTCP:LISTEN", "-t"], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    pids = [int(p) for p in found.stdout.split() if p.isdigit() and int(p) != os.getpid()]
    for sig, wait in ((signal.SIGINT, 4), (signal.SIGTERM, 3), (signal.SIGKILL, 3)):
        for p in pids:
            try:
                os.kill(p, sig)
            except OSError:
                pass
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if free(port):
                return True
            time.sleep(.1)
    return False


def take_over(port: int, lang: str, free: Callable[[int], bool]) -> bool:
    """An older copy, often one started in a terminal, is still running. Offer to end it and go on with this one."""
    if not ask(T("app.twice").to(lang), T("app.twice_hint").to(lang), T("app.twice_yes").to(lang), T("ui.cancel").to(lang)):
        return False
    if end_other(port, free):
        return True
    ask(T("app.twice_stuck").to(lang), T("app.twice_stuck_hint").to(lang), T("ui.close").to(lang))
    return False


def serve(engine, url: str, show: bool = True) -> None:
    """Keep the app alive on the main thread, with the panel in a window of its own.

    Closing the window does not stop anything; clicking the Dock icon brings it back.
    """
    import AppKit
    from Foundation import NSObject
    from .update import updater

    def panel():
        window.show() if window.exists() else open_url(url)

    def by_key() -> bool:
        """Was it chosen with its shortcut, and not with the mouse?"""
        e = AppKit.NSApplication.sharedApplication().currentEvent()
        held = window.CONTROL | window.OPTION
        return e is not None and e.type() == AppKit.NSEventTypeKeyDown and e.modifierFlags() & held == held

    class PuppeteerDelegate(NSObject):
        def applicationDidFinishLaunching_(self, note):
            if show:
                panel()

        def applicationShouldHandleReopen_hasVisibleWindows_(self, app, seen):
            panel()
            return False

        def applicationShouldTerminateAfterLastWindowClosed_(self, app):
            return window.ending

        def applicationShouldTerminate_(self, app):
            engine.stop_all()
            return AppKit.NSTerminateNow

        def choose_(self, item):
            """A command from the menu bar. The panel does what it has a button for, so both always behave the same."""
            does = str(item.representedObject())
            if does in HOTKEYS and by_key() and engine.b.permissions()["input"]:
                return                                  # the shortcut works in every app, so it was already heard
            if does in PAGES:
                open_url(PAGES[does][engine.lang == "zh-TW"])
            elif does == "log":
                subprocess.Popen(["/usr/bin/open", "-R", LOG])
            elif does == "stop":
                threading.Thread(target=engine.stop_all, daemon=True).start()
            elif not window.exists():
                if does == "update":
                    updater.check()
                page = does[5:] if does.startswith("page:") else WHERE.get(does)
                open_url(url + "#" + page if page else url)
            else:
                window.show()
                if does == "update":
                    updater.check()
                    window.script("showUpdate()")
                elif does.startswith("page:"):
                    window.script("go(%s)" % json.dumps(does[5:]))
                elif does != "show":
                    window.script("menuDo(%s)" % json.dumps(does))

        def validateMenuItem_(self, item):
            """Called each time a menu opens, so that its items say what they will do now."""
            does, lang = str(item.representedObject()), engine.lang
            if does == "sync":
                item.setTitle_(T("ui.sync_stop" if engine.sync else "ui.sync_start").to(lang))
            elif does == "rec":
                item.setTitle_(T("app.rec_stop" if engine.recording else "ui.rec_start").to(lang))
            elif does in NAMES:
                many, n = len(engine.groups) > 1, engine.groups.index(engine.group) + 1
                item.setTitle_(T(NAMES[does][many], n=n).to(lang))
                return does != "unfollow" or bool(engine.followers)
            elif does == "alldock":
                item.setTitle_(T("ui.all_to_dock" if engine.any_open() else "ui.all_from_dock").to(lang))
                return len(engine.groups) > 1
            elif does == "behind":
                item.setState_(int(engine.opts["behind"]))      # a check mark
            return True

        def switched_(self, note):
            """Another app came to the front."""
            pid = note.userInfo()[AppKit.NSWorkspaceApplicationKey].processIdentifier()
            if engine.behind and pid != os.getpid():
                threading.Thread(target=engine.step_back, args=(pid,), daemon=True).start()

        def webViewWebContentProcessDidTerminate_(self, web):
            window.reload()                             # macOS ended the part that draws the page; draw it again

        def webView_didFailProvisionalNavigation_withError_(self, web, nav, error):
            if error.code() == -999:                    # only replaced by a newer load, such as Reload
                return
            print("The window could not load the panel: %s" % error)
            window.drop()
            open_url(url)

    ns = AppKit.NSApplication.sharedApplication()
    ns.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
    delegate = PuppeteerDelegate.alloc().init()
    ns.setDelegate_(delegate)
    AppKit.NSWorkspace.sharedWorkspace().notificationCenter().addObserver_selector_name_object_(
        delegate, "switched:", AppKit.NSWorkspaceDidActivateApplicationNotification, None)
    try:
        window.create(url, T("app.name").to(engine.lang), delegate)
    except Exception:                                   # rather the browser than no panel at all
        traceback.print_exc()
    window.menu(engine.lang, delegate)
    later = threading.Timer(600, updater.tidy)          # by then the installer that may have opened this app is done
    later.daemon = True
    later.start()
    ns.run()


# ---------- stop ----------
def quit_app(after: float = .4) -> None:
    """Quit a moment later, so the panel still gets its answer."""
    def go():
        import AppKit
        AppKit.NSApplication.sharedApplication().performSelectorOnMainThread_withObject_waitUntilDone_("terminate:", None, False)
    t = threading.Timer(after, go)
    t.daemon = True
    t.start()


def restart(run: Callable = subprocess.Popen) -> None:
    """Open the app again as soon as this one has ended. New permissions often need this."""
    run(["/bin/sh", "-c", 'while kill -0 "$1" 2>/dev/null; do sleep .2; done; exec /usr/bin/open "$2"', "sh", str(os.getpid()), BUNDLE],
        start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    quit_app()


# ---------- uninstall ----------
def to_trash(path: str) -> bool:
    """Move to the Trash, so nothing is lost for good. Finder is asked when macOS does not let this app do it."""
    from Foundation import NSURL, NSFileManager
    ok = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(NSURL.fileURLWithPath_(path), None, None)
    if (ok[0] if isinstance(ok, tuple) else ok) and not os.path.exists(path):
        return True
    try:
        subprocess.run(["/usr/bin/osascript", "-e", "on run a", "-e", 'tell application "Finder" to delete (POSIX file (item 1 of a) as alias)',
                        "-e", "end run", path], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass
    return not os.path.exists(path)


def uninstall(engine, scripts: bool, trash: Callable[[str], bool] = None, run: Callable = None) -> List[str]:
    """Undo everything this app put on the Mac. Returns what could not be removed.

    Scripts and settings stay unless the person asked to remove them too, and even then go to the Trash.
    """
    trash, run = trash or to_trash, run or subprocess.run
    engine.stop_all()
    engine.normal_speed()                                   # other apps get their own App Nap setting back
    engine.agent.ai.forget_keys()
    for cmd in (["/usr/bin/tccutil", "reset", "All", BUNDLE_ID], ["/usr/bin/defaults", "delete", BUNDLE_ID]):
        try:
            run(cmd, capture_output=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            pass
    left = []
    if scripts:
        for p in (engine.store.folder, os.path.join(SUPPORT, "MultiPilot")):      # the second is from versions before 0.9.3
            if os.path.isdir(p) and not trash(p):
                left.append(p)
    for p in map(os.path.expanduser, LEFTOVERS):
        shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.path.exists(p) and os.remove(p)
    if BUNDLE and os.path.isdir(BUNDLE) and not trash(BUNDLE):
        left.append(BUNDLE)
    return left
