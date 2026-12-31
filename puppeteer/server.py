"""Local control panel.

Listens on 127.0.0.1 only and checks the Host header and a token, so other sites cannot drive it
through the browser.
"""
from __future__ import annotations

import json
import os
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__, app, update, window
from .engine import Blocked, Engine
from .i18n import CATALOG, FALLBACK, LANGS, T, localize, match, reason

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_BODY = 20 * 1024 * 1024
TYPES = {".woff2": "font/woff2", ".jpg": "image/jpeg", ".webp": "image/webp", ".png": "image/png"}
ASSETS = {f for f in os.listdir(os.path.join(HERE, "assets")) if os.path.splitext(f)[1] in TYPES}


def texts(lang: str) -> dict:
    """Texts for the panel. Missing translations fall back to English, never to blanks."""
    return {k: v for k, v in dict(CATALOG[FALLBACK], **CATALOG[lang]).items() if k.startswith("ui.")}


def said(e: Exception):
    """Only show our own explanations; built-in Python errors mean nothing to users."""
    return e.args[0] if e.args and isinstance(e.args[0], T) else T("err.bad_request")


def make_server(engine: Engine, port: int) -> ThreadingHTTPServer:
    token = secrets.token_urlsafe(24)

    def api(path: str, d: dict):
        e = engine
        if path == "select":
            e.select(d.get("master"), [int(x) for x in d.get("followers", [])], d.get("group"))
        elif path == "group/add":
            e.add_group()
        elif path == "group/use":
            e.use_group(d["id"])
        elif path == "group/remove":
            e.remove_group(d["id"])
        elif path == "group/clear":
            e.clear_groups()
        elif path in ("windows/park", "windows/open"):
            (e.to_dock if path == "windows/park" else e.from_dock)([int(x) for x in d["ids"]])
        elif path == "record/window":
            e.record_from(d.get("id"))
        elif path == "opts":
            e.set_opts(d)
        elif path == "lang":
            if d["lang"] not in LANGS:
                raise ValueError(T("err.bad_request"))
            e.set_opts({"lang": d["lang"]})
            window.relabel(d["lang"])
            return {"text": texts(d["lang"])}
        elif path == "sync":
            e.set_sync(bool(d["on"]))
        elif path == "arrange":
            e.arrange(int(d.get("cols") or 0))
        elif path == "dock":
            e.dock()
        elif path == "fullspeed":
            e.full_speed(bool(d["on"]))
        elif path == "texts":                           # returns texts only, changes nothing
            return {"text": texts(d["lang"] if d.get("lang") in LANGS else FALLBACK)}
        elif path == "record/start":
            e.start_recording()
        elif path == "record/stop":
            return e.stop_recording(str(d.get("name") or ""))
        elif path == "record/name":
            e.record_name = str(d.get("name") or "")[:60]
        elif path == "macro/get":
            return e.store.get(d["id"])
        elif path == "macro/save":
            return e.store.save(d["macro"])
        elif path == "macro/move":
            e.store.move(d["id"], str(d.get("folder") or ""))
        elif path == "folder/add":
            return {"name": e.store.add_folder(d.get("name"))}
        elif path == "folder/rename":
            return {"name": e.store.rename_folder(str(d["old"]), d.get("name"))}
        elif path == "folder/delete":
            return {"n": e.store.delete_folder(str(d["name"]))}
        elif path == "record/folder":
            e.record_folder = str(d.get("folder") or "")
        elif path == "macro/import":
            return e.store.import_(d["macro"])
        elif path == "macro/export":
            return e.store.export(d["id"])
        elif path == "macro/delete":
            if e.sched.uses(d["id"]):
                raise ValueError(T("err.in_schedule"))
            e.store.delete(d["id"])
        elif path == "play":
            e.play(d["id"], [int(x) for x in d["targets"]], d.get("repeat", 1),
                   d.get("speed", 1), d.get("stagger", 0), d.get("gap", 0), d.get("duration", 0))
        elif path == "macro/run":
            return e.store.set_run(d["id"], d["run"])
        elif path == "schedule/save":
            return e.sched.save(d["schedule"])
        elif path == "schedule/switch":
            return e.sched.switch(d["id"], bool(d["on"]))
        elif path == "schedule/run":
            e.sched.run_now(d["id"])
        elif path == "schedule/delete":
            e.sched.delete(d["id"])
        elif path == "ai/choose":
            e.agent.ai.choose(d)
            e.agent.ai.check(e.agent.ai.use)
        elif path == "ai/check":
            e.agent.ai.check_all()
        elif path == "ai/key":
            e.agent.ai.keep_key(str(d.get("name")), str(d.get("key") or ""))
        elif path == "ai/test":
            return e.agent.test()
        elif path == "ai/start":
            e.agent.start(str(d.get("goal") or ""), [int(x) for x in d["windows"]], bool(d.get("mirror")), bool(d.get("confirm")), d.get("limit", 40))
        elif path == "ai/reply":
            e.agent.reply(str(d["id"]), bool(d.get("ok")), str(d.get("text") or ""))
        elif path == "ai/stop":
            e.agent.stop(str(d["id"]))
        elif path == "ai/note":
            if not e.agent.notes.add("told", str(d.get("text") or ""), app=str(d.get("app") or "")):
                raise ValueError(T("err.ai_note"))
        elif path == "ai/unnote":
            e.agent.notes.remove(str(d.get("id") or ""))
        elif path == "ai/forget":
            e.agent.forget()
        elif path == "ai/save":
            return e.agent.save(str(d["id"]), str(d.get("name") or ""))
        elif path == "stop":
            e.stop_job(int(d["win"]))
        elif path == "stopall":
            e.stop_all()
        elif path == "detect":
            e.detect(int(d["win"]), float(d["x"]), float(d["y"]))
        elif path == "waitimage":
            return e.make_wait_image(int(d["win"]), [float(v) for v in d["box"]])
        elif path == "permissions":
            e.b.request_permissions()
        elif path.startswith("app/") and app.BUNDLE:    # run from source there is no app to quit or remove
            return in_app(path[4:], d)
        else:
            raise KeyError(T("err.no_action"))
        return {"ok": True}

    def in_app(path: str, d: dict):
        """Requests that only the installed app can fulfil."""
        if path == "quit":
            app.quit_app()
        elif path == "restart":
            app.restart()
        elif path == "uninstall":
            left = app.uninstall(engine, bool(d.get("scripts")))
            window.ending = window.exists()             # the last page stays until the person closes the window
            if not window.ending:
                app.quit_app(1.5)
            return {"left": left, "stay": window.ending}
        elif path == "update":
            do = {"check": update.updater.check, "install": update.updater.install, "cancel": update.updater.cancel}.get(d.get("do"))
            if do is None:
                raise ValueError(T("err.bad_request"))
            do()
        elif path == "look":
            window.look(d["color"], str(d.get("mode")))
        elif path == "export":
            data = engine.store.export(d["id"])
            return {"path": window.save_file(str(d.get("name") or "script")[:80] + ".json", json.dumps(data, ensure_ascii=False, indent=1))}
        elif path == "import":
            text = window.open_file(MAX_BODY)
            if text is None:
                return {"macro": None}
            try:
                return {"macro": engine.store.import_(json.loads(text))}
            except json.JSONDecodeError:
                raise ValueError(T("ui.bad_file"))
        elif path == "copy":
            window.copy(str(d.get("text") or "")[:2000])
        elif path == "open":
            if not str(d.get("url")).startswith("https://"):
                raise ValueError(T("err.bad_request"))
            app.open_url(str(d["url"]))
        else:
            raise KeyError(T("err.no_action"))
        return {"ok": True}

    class Handler(BaseHTTPRequestHandler):
        server_version = "Puppeteer"

        def log_message(self, *a):
            pass

        def _send(self, code: int, body: bytes, ctype: str, cache: str = "no-store") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(localize(obj, engine.lang), ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _host_ok(self) -> bool:
            p = self.server.server_address[1]
            return self.headers.get("Host") in ("127.0.0.1:%d" % p, "localhost:%d" % p)

        def _token_ok(self) -> bool:
            return secrets.compare_digest(self.headers.get("X-Token") or "", token)

        def do_GET(self):
            u = urlparse(self.path)
            if not self._host_ok():
                return self._json(403, {"error": T("err.refused")})
            if u.path == "/":                           # Safari keeps an old tab icon per address for good, so the panel moved to a new one
                self.send_response(302)
                self.send_header("Location", "/panel")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            if u.path in ("/favicon.ico", "/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):
                with open(os.path.join(HERE, "assets", "icon-32.png" if "fav" in u.path else "icon-180.png"), "rb") as f:
                    return self._send(200, f.read(), "image/png")
            if u.path == "/panel":
                if not engine.opts["lang"]:             # follow the browser until a language is chosen
                    engine.set_opts({"lang": match(self.headers.get("Accept-Language") or "")}, save=False)
                start = json.dumps({"lang": engine.lang, "langs": LANGS, "text": texts(engine.lang), "app": ("window" if window.exists() else "browser") if app.BUNDLE else ""},
                                   ensure_ascii=False).replace("</", "<\\/")
                with open(os.path.join(HERE, "panel.html"), encoding="utf-8") as f:
                    html = f.read()
                for name, value in (("TOKEN", token), ("VERSION", __version__), ("LANG", engine.lang),
                                    ("THEME", engine.opts["theme"]),
                                    ("FONT", engine.opts["font"]), ("SCALE", engine.opts["scale"]), ("I18N", start), ("APP", "window" if window.exists() else "")):
                    html = html.replace("__%s__" % name, value)
                return self._send(200, html.encode(), "text/html; charset=utf-8")
            if u.path.startswith("/assets/"):           # fonts and artwork: fixed content, no token needed
                name = u.path[len("/assets/"):]
                if name not in ASSETS:
                    return self._json(404, {"error": T("err.not_found")})
                with open(os.path.join(HERE, "assets", name), "rb") as f:
                    return self._send(200, f.read(), TYPES[os.path.splitext(name)[1]], "max-age=604800")
            if not self._token_ok():
                return self._json(403, {"error": T("err.expired")})
            try:
                q = parse_qs(u.query)
                if u.path == "/api/state":
                    return self._json(200, dict(engine.state(), update=update.updater.state() if app.BUNDLE else None))
                if u.path == "/api/shot":
                    wid = int(q["win"][0])
                    return self._send(200, engine.shot(wid), "image/png")
                self._json(404, {"error": T("err.not_found")})
            except (Blocked, ValueError, KeyError) as e:
                self._json(400, {"error": said(e)})

        def do_POST(self):
            if not self._host_ok() or not self._token_ok():
                return self._json(403, {"error": T("err.expired")})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n > MAX_BODY:
                    return self._json(413, {"error": T("err.too_big")})
                d = json.loads(self.rfile.read(n) or b"{}")
                if not self.path.startswith("/api/"):
                    return self._json(404, {"error": T("err.not_found")})
                self._json(200, api(self.path[5:], d))
            except (Blocked, ValueError, KeyError, TypeError, IndexError, AttributeError) as e:
                self._json(400, {"error": said(e)})
            except Exception as e:
                self._json(500, {"error": T("err.failed", err=reason(e))})

    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    srv.token = token
    return srv
