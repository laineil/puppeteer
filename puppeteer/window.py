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
MENUS = (("app.name", (("app.about", "orderFrontStandardAboutPanel:", ""), ("app.update", "checkUpdate:", ""), None, ("app.hide", "hide:", "h"), ("app.quit", "terminate:", "q"))),
         ("app.edit", (("app.undo", "undo:", "z"), ("app.redo", "redo:", "Z"), None, ("app.cut", "cut:", "x"), ("app.copy", "copy:", "c"),
                       ("app.paste", "paste:", "v"), ("app.select_all", "selectAll:", "a"))),
         ("app.window", (("app.show", "showPanel:", "0"), ("app.reload", "reload:", "r"), None, ("app.close", "performClose:", "w"),
                         ("app.minimize", "performMiniaturize:", "m"), ("app.zoom", "performZoom:", ""))))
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
    bar = AppKit.NSMenu.alloc().init()
    for name, items in MENUS:
        one = AppKit.NSMenu.alloc().initWithTitle_(T(name).to(lang))
        for item in items:
            if item is None:
                one.addItem_(AppKit.NSMenuItem.separatorItem())
                continue
            key, action, letter = item
            entry = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(T(key).to(lang), action, letter)
            if action in ("showPanel:", "checkUpdate:"):
                entry.setTarget_(delegate)
            elif action == "reload:":
                entry.setTarget_(_web)
            one.addItem_(entry)
        slot = AppKit.NSMenuItem.alloc().init()
        slot.setSubmenu_(one)
        bar.addItem_(slot)
    AppKit.NSApplication.sharedApplication().setMainMenu_(bar)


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
