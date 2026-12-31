"""The app's own window. It shows the panel, so no browser is needed.

AppKit may only be used from the main thread, while requests from the panel arrive on others. Everything
that is called from outside therefore goes through on_main.
"""
from __future__ import annotations

import queue
import traceback
from typing import Callable, Optional

from .i18n import T

SIZE, SMALLEST = (1240, 840), (480, 560)
BAR = 28                                                # height of the strip at the top that moves the window
COMMAND, OPTION, CONTROL = 1 << 20, 1 << 19, 1 << 18
# Title, what it does, key and the keys held with it. Names with a colon are done by macOS itself, the others by choose() in app.py
MENUS = (
    ("app.name", (("app.about", "orderFrontStandardAboutPanel:"), ("app.update", "update"), None,
                  ("app.settings", "page:settings", ",", COMMAND), None,
                  ("app.hide", "hide:", "h", COMMAND), ("app.hide_others", "hideOtherApplications:", "h", COMMAND | OPTION),
                  ("app.show_all", "unhideAllApplications:"), None,
                  ("app.restart", "restart"), ("app.uninstall", "uninstall"), None,
                  ("app.quit", "terminate:", "q", COMMAND))),
    ("app.edit", (("app.undo", "undo:", "z", COMMAND), ("app.redo", "redo:", "Z", COMMAND), None,
                  ("app.cut", "cut:", "x", COMMAND), ("app.copy", "copy:", "c", COMMAND),
                  ("app.paste", "paste:", "v", COMMAND), ("app.select_all", "selectAll:", "a", COMMAND))),
    ("app.control", (("ui.sync_start", "sync", "s", CONTROL | OPTION), ("ui.rec_start", "rec", "r", CONTROL | OPTION),
                     ("ui.stop_all", "stop", "x", CONTROL | OPTION), None,
                     ("ui.all_follow", "follow"), ("ui.no_follow", "unfollow"), ("ui.dock", "dock"), ("ui.behind", "behind"), None,
                     ("ui.to_dock", "todock"), ("ui.from_dock", "fromdock"), ("ui.all_to_dock", "alldock"))),
    ("app.go", tuple((title, "page:" + page, str(n), COMMAND) for n, (page, title) in enumerate((
        ("home", "ui.nav_home"), ("sync", "ui.nav_sync"), ("rec", "ui.nav_rec"), ("scripts", "ui.scripts"), ("mix", "ui.nav_mix"),
        ("sched", "ui.sched"), ("ai", "ui.ai"), ("log", "ui.log"), ("settings", "ui.settings")), 1))),
    ("app.window", (("app.show", "show", "0", COMMAND), ("app.reload", "reload:", "r", COMMAND), None,
                    ("app.close", "performClose:", "w", COMMAND), ("app.minimize", "performMiniaturize:", "m", COMMAND),
                    ("app.zoom", "performZoom:"))),
    ("app.help", (("app.guide", "guide"), ("app.news", "news"), ("app.report", "report"), None, ("app.log_file", "log"))))
_win = _web = None
ending = False                                          # uninstalled: closing the window ends the program


def on_main(job: Callable):
    """Run a job on the main thread and return its result."""
    from PyObjCTools import AppHelper
    box: "queue.Queue" = queue.Queue()

    def go():
        try:
            box.put((job(), None))
        except Exception as e:
            box.put((None, e))
    AppHelper.callAfter(go)
    value, error = box.get()
    if error:
        raise error
    return value


def exists() -> bool:
    return _win is not None


def create(url: str, title: str, delegate) -> None:
    """Called on the main thread. Raises when this macOS cannot do it; the panel then opens in the browser."""
    global _win, _web
    import AppKit
    import WebKit
    from Foundation import NSURL, NSMakeRect, NSMakeSize, NSURLRequest

    class PuppeteerDragBar(AppKit.NSView):
        """The panel reaches up to the top edge, so this invisible strip takes over the job of the title bar."""

        def mouseDown_(self, event):
            if event.clickCount() == 2:
                self.window().performZoom_(None)
            else:
                self.window().performWindowDragWithEvent_(event)

    style = (AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskMiniaturizable
             | AppKit.NSWindowStyleMaskResizable | AppKit.NSWindowStyleMaskFullSizeContentView)
    win = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, *SIZE), style, AppKit.NSBackingStoreBuffered, False)
    win.setReleasedWhenClosed_(False)
    win.setTitle_(title)
    win.setTitleVisibility_(AppKit.NSWindowTitleHidden)
    win.setTitlebarAppearsTransparent_(True)
    win.setMinSize_(NSMakeSize(*SMALLEST))
    win.setDelegate_(delegate)
    box = win.contentView()
    web = WebKit.WKWebView.alloc().initWithFrame_configuration_(box.bounds(), WebKit.WKWebViewConfiguration.alloc().init())
    web.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
    web.setNavigationDelegate_(delegate)
    try:
        web.setValue_forKey_(False, "drawsBackground")  # no white flash before the panel is there
    except Exception:
        pass
    box.addSubview_(web)
    size = box.bounds().size
    bar = PuppeteerDragBar.alloc().initWithFrame_(NSMakeRect(0, size.height - BAR, size.width, BAR))
    bar.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewMinYMargin)
    box.addSubview_(bar)
    win.center()
    win.setFrameAutosaveName_("Panel")                  # comes back where it was left
    _win, _web = win, web                               # from here on the server knows that the panel has a window
    web.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(url)))
    win.makeFirstResponder_(web)


def relabel(lang: str) -> None:
    """Another language was chosen in the panel."""
    if exists():
        on_main(lambda: (_win.setTitle_(T("app.name").to(lang)), menu(lang, _win.delegate())))


def menu(lang: str, delegate) -> None:
    import AppKit
    shared, bar = AppKit.NSApplication.sharedApplication(), AppKit.NSMenu.alloc().init()
    for name, items in MENUS:
        one = AppKit.NSMenu.alloc().initWithTitle_(T(name).to(lang))
        for item in items:
            if item is None:
                one.addItem_(AppKit.NSMenuItem.separatorItem())
                continue
            key, does, letter, held = (item + ("", 0))[:4] if len(item) == 2 else item
            own = not does.endswith(":")
            entry = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(T(key).to(lang), "choose:" if own else does, letter)
            if letter:
                entry.setKeyEquivalentModifierMask_(held)
            if own:
                entry.setRepresentedObject_(does)
                entry.setTarget_(delegate)
            elif does == "reload:":
                entry.setTarget_(_web)
            one.addItem_(entry)
        if name == "app.window":
            shared.setWindowsMenu_(one)                 # macOS adds its own items, such as the list of windows
        elif name == "app.help":
            shared.setHelpMenu_(one)                    # with the field that searches the menus
        slot = AppKit.NSMenuItem.alloc().init()
        slot.setSubmenu_(one)
        bar.addItem_(slot)
    shared.setMainMenu_(bar)


def show() -> None:
    import AppKit
    if _win.isMiniaturized():
        _win.deminiaturize_(None)
    _win.makeKeyAndOrderFront_(None)
    AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)


def drop() -> None:
    """The window cannot show the panel. Without a window the panel opens in the browser."""
    global _win, _web
    win, _win, _web = _win, None, None
    if win is not None:
        win.orderOut_(None)


def script(code: str) -> None:
    """Run a line of JavaScript in the panel. Called on the main thread."""
    if _web is not None:
        _web.evaluateJavaScript_completionHandler_(code, None)


def reload() -> None:
    if _web is not None:
        _web.reload()


# ---------- called by the panel ----------
def look(color, mode: str) -> None:
    """Let the window follow the theme. With the theme "auto" the window follows the system, and the panel follows the window."""
    r, g, b = (min(max(float(c), 0), 255) / 255 for c in color[:3])

    def go():
        import AppKit
        name = {"light": "NSAppearanceNameAqua", "dark": "NSAppearanceNameDarkAqua"}.get(mode)
        _win.setAppearance_(AppKit.NSAppearance.appearanceNamed_(name) if name else None)
        _win.setBackgroundColor_(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, 1.0))
    if exists():
        on_main(go)


def move(x: float, y: float, w: float, h: float) -> bool:
    """Coordinates count from the top left corner of the main screen, AppKit counts from the bottom left."""
    def go():
        import AppKit
        from Foundation import NSMakeRect
        full = AppKit.NSScreen.screens()[0].frame().size.height
        _win.setFrame_display_(NSMakeRect(x, full - y - h, w, h), True)
        _win.orderFront_(None)
        return True
    try:
        return exists() and on_main(go)
    except Exception:
        traceback.print_exc()
        return False


def back(idle: bool = False) -> None:
    """Behind all other windows. With idle only while another app is in use, so that a window that was just called up stays."""
    def go():
        import AppKit
        # A window that was closed or minimized would be opened by this
        if _win.isVisible() and not (idle and AppKit.NSApplication.sharedApplication().isActive()):
            _win.orderBack_(None)
    if exists():
        on_main(go)


def save_file(name: str, data: str) -> Optional[str]:
    """Ask where to save. Returns the path, or None when the person cancels."""
    def go():
        import AppKit
        box = AppKit.NSSavePanel.savePanel()
        box.setNameFieldStringValue_(name)
        return str(box.URL().path()) if box.runModal() == AppKit.NSModalResponseOK else None
    path = on_main(go)
    if path:
        with open(path, "w", encoding="utf-8") as f:
            f.write(data)
    return path


def open_file(limit: int) -> Optional[str]:
    """Ask for a file and return its text, or None when the person cancels."""
    def go():
        import AppKit
        box = AppKit.NSOpenPanel.openPanel()
        return str(box.URL().path()) if box.runModal() == AppKit.NSModalResponseOK else None
    path = on_main(go)
    if not path:
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read(limit)


def copy(text: str) -> None:
    def go():
        import AppKit
        board = AppKit.NSPasteboard.generalPasteboard()
        board.clearContents()
        board.setString_forType_(text, AppKit.NSPasteboardTypeString)
    on_main(go)
