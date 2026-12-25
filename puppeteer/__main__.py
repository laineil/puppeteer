from __future__ import annotations

import argparse
import os
import platform
import shutil
import sys
import tempfile
import threading
import webbrowser

from .engine import Engine
from .i18n import LANGS
from .model import MacroStore
from .server import make_server


SUPPORT = os.path.expanduser("~/Library/Application Support")
HOME = os.path.join(SUPPORT, "Puppeteer")
# Where versions before 0.9.3 kept scripts, newest first
OLDER = (os.path.join(SUPPORT, "MultiPilot"), os.path.join(os.getcwd(), "macros"))


def data_folder(home: str = HOME, older=OLDER) -> str:
    """Keep data in the user folder so updates never lose scripts.

    The first start copies everything from the previous version. The old folder is left as it was.
    """
    if not os.path.isdir(home):
        old = next((p for p in older if os.path.isdir(p)), None)
        if old:
            shutil.copytree(old, home)
            print("Copied your scripts and settings from %s to %s" % (old, home))
        else:
            os.makedirs(home)
    return home


def main() -> int:
    """Terminal output is always English; only the panel is translated."""
    ap = argparse.ArgumentParser(prog="puppeteer", description="Control several app windows at once and record scripts")
    ap.add_argument("--port", type=int, default=8777)
    ap.add_argument("--data", default=None, help="folder where scripts are stored")
    ap.add_argument("--demo", action="store_true", help="try the panel with simulated windows, no real window is touched")
    ap.add_argument("--no-open", action="store_true", help="do not open the browser")
    ap.add_argument("--lang", choices=sorted(LANGS), help="panel language")
    a = ap.parse_args()
    sys.setswitchinterval(0.001)        # let the click thread get scheduled sooner
    if a.demo:
        from .fake import FakeBackend
        backend = FakeBackend()
    elif platform.system() != "Darwin":
        print("This tool controls windows on macOS only. Add --demo to try the panel.")
        return 1
    else:
        from .mac import MacBackend
        backend = MacBackend()
    engine = Engine(backend, MacroStore(a.data or (tempfile.mkdtemp() if a.demo else data_folder())))
    if a.lang:
        engine.set_opts({"lang": a.lang})
    backend.start(engine.feed)
    engine.sched.start()
    try:
        srv = make_server(engine, a.port)
    except OSError:
        print("Port %d is in use. It may already be running, or choose another with --port." % a.port)
        return 1
    url = "http://127.0.0.1:%d/" % a.port
    print("Control panel: %s\nPress Control + C to quit" % url)
    if not a.no_open:
        threading.Timer(0.5, webbrowser.open, (url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        engine.stop_all()
        print("\nStopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
