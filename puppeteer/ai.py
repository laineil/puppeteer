"""Connections to the AI services a person already uses.

"plan" runs the official command-line tool that the person installed and signed in to themselves, so it
draws on their subscription. This program never sees that sign-in. "key" calls the service directly with
an API key kept in the macOS Keychain. Google does not allow other programs to use a Gemini subscription,
so Gemini only offers the key.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from typing import Callable, Dict, List, Optional

from .i18n import T

SERVICES = {
    "claude": {"ways": ("plan", "key"), "plan": "sonnet", "key": "claude-sonnet-5-6", "tool": "claude",
               "models": {"plan": ["sonnet", "opus", "haiku"], "key": ["claude-sonnet-5-6", "claude-opus-5-6", "claude-haiku-5-5"]}},
    "chatgpt": {"ways": ("plan", "key"), "plan": "", "key": "gpt-5.6-terra", "tool": "codex",
                "models": {"plan": ["gpt-5.6-terra", "gpt-5.6-sol", "gpt-5.6-luna"], "key": ["gpt-5.6-terra", "gpt-5.6-sol", "gpt-5.6-luna", "gpt-6-astra"]}},
    "gemini": {"ways": ("key",), "key": "gemini-3.8-flash", "tool": "",
               "models": {"key": ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-4-argon"]}},
}
# Without these the tools use the subscription sign-in. With one of them set they would silently bill the API instead.
BILLING = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY", "CLAUDECODE")
PLACES = ("~/.local/bin", "~/.claude/local", "/opt/homebrew/bin", "/usr/local/bin", "~/.npm-global/bin", "~/.bun/bin", "~/.volta/bin")
KEY = r"[A-Za-z0-9_\-.]{16,400}"
MODEL = r"[A-Za-z0-9_\-.:\[\]/]{0,80}"
TIMEOUT = 150


class AIError(Exception):
    """The AI could not answer. The message is meant for the person."""


class Cancelled(Exception):
    pass


def find_tool(name: str) -> Optional[str]:
    path = os.pathsep.join([os.environ.get("PATH", "")] + [os.path.expanduser(p) for p in PLACES])
    return shutil.which(name, path=path)


def _env() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in BILLING}
    env["PATH"] = os.pathsep.join([env.get("PATH", "")] + [os.path.expanduser(p) for p in PLACES])
    return env


def _short(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;]*m", "", str(text))).strip()[:300]


def _run(cmd: List[str], stdin: bytes, stop: threading.Event, cwd: str) -> tuple:
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd, env=_env(),
                         start_new_session=True)
    box: Dict[str, bytes] = {}
    t = threading.Thread(target=lambda: box.update(zip(("out", "err"), p.communicate(stdin))), daemon=True)
    t.start()
    end = time.monotonic() + TIMEOUT
    while t.is_alive():
        t.join(.05)
        if stop.is_set() or time.monotonic() > end:
            p.kill()
            t.join(2)
            if stop.is_set():
                raise Cancelled()
            raise AIError(T("err.ai_slow", s=TIMEOUT))
    return p.returncode, box.get("out", b"").decode("utf-8", "replace"), box.get("err", b"").decode("utf-8", "replace")


def _events(out: str) -> List[dict]:
    rows = []
    for line in out.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


# ---------- the official command-line tools ----------
def _claude_tool(exe: str, model: str, system: str, text: str, png: bytes, stop: threading.Event) -> str:
    """No tools, no project settings, no saved session: it can only look at the picture and answer."""
    cmd = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--tools", "",
           "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence",
           "--max-turns", "1", "--system-prompt", system] + (["--model", model] if model else [])
    msg = {"type": "user", "message": {"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(png).decode()}},
        {"type": "text", "text": text}]}}
    with tempfile.TemporaryDirectory() as empty:
        code, out, err = _run(cmd, (json.dumps(msg) + "\n").encode(), stop, empty)
    rows = _events(out)
    last = next((r for r in reversed(rows) if r.get("type") == "result"), {})
    if code == 0 and not last.get("is_error") and last.get("result"):
        return last["result"]
    said = last.get("result") or next((c.get("text") for r in reversed(rows) if r.get("type") == "assistant"
                                       for c in r.get("message", {}).get("content", []) if c.get("text")), "") or err
    if re.search(r"not logged in|/login|authentication", said, re.I):
        raise AIError(T("err.ai_login", tool="claude"))
    raise AIError(T("err.ai_said", msg=_short(said) or "exit %d" % code))


def _codex_tool(exe: str, model: str, system: str, text: str, png: bytes, stop: threading.Event) -> str:
    """Read-only sandbox in an empty folder, with its own tools switched off."""
    off = ("shell_tool", "unified_exec", "apps", "computer_use", "browser_use", "browser_use_external", "multi_agent")
    with tempfile.TemporaryDirectory() as empty:
        shot = os.path.join(empty, "screen.png")
        with open(shot, "wb") as f:
            f.write(png)
        cmd = [exe, "exec", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "--ignore-rules", "-s", "read-only",
               "-c", 'web_search="disabled"', "-c", 'model_reasoning_effort="low"']
        for name in off:
            cmd += ["-c", "features.%s=false" % name]
        cmd += (["-m", model] if model else []) + ["-i", shot, "--color", "never", "--json", "-"]
        code, out, err = _run(cmd, (system + "\n\n" + text).encode(), stop, empty)
    rows = _events(out)
    said = [r["item"].get("text") for r in rows if r.get("type") == "item.completed" and r.get("item", {}).get("type") == "agent_message"]
    if code == 0 and said and said[-1]:
        return said[-1]
    bad = next((r.get("error", {}).get("message") or r.get("message") for r in reversed(rows) if r.get("type") in ("turn.failed", "error")), "")
    if re.search(r"not logged in|codex login|401", (bad or "") + err, re.I):
        raise AIError(T("err.ai_login", tool="codex"))
    raise AIError(T("err.ai_said", msg=_short(bad or (err.strip().splitlines() or [""])[-1]) or "exit %d" % code))


# ---------- direct calls with an API key ----------
def _ssl():
    try:                                                # Python from python.org has no certificates of its own
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _post(url: str, headers: dict, body: dict, stop: threading.Event) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode(), dict(headers, **{"Content-Type": "application/json"}))
    box: dict = {}

    def go():
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl() if url.startswith("https") else None) as r:
                box["ok"] = json.load(r)
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                d = json.loads(raw)
                raw = (d[0] if isinstance(d, list) else d)["error"]["message"]
            except (ValueError, KeyError, TypeError, IndexError):
                pass
            box["err"] = T("err.ai_key") if e.code in (401, 403) else T("err.ai_said", msg="%d %s" % (e.code, _short(raw)))
        except (OSError, ValueError) as e:
            box["err"] = T("err.ai_net", msg=_short(getattr(e, "reason", e)))
    t = threading.Thread(target=go, daemon=True)
    t.start()
    while t.is_alive():
        t.join(.05)
        if stop.is_set():
            raise Cancelled()
    if "ok" not in box:
        raise AIError(box.get("err") or T("err.ai_empty"))
    return box["ok"]


BASE = {"claude": "https://api.anthropic.com", "chatgpt": "https://api.openai.com", "gemini": "https://generativelanguage.googleapis.com"}


def _claude_key(key: str, model: str, system: str, text: str, png: bytes, stop: threading.Event) -> str:
    r = _post(BASE["claude"] + "/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"},
              {"model": model, "max_tokens": 4000, "system": system, "messages": [{"role": "user", "content": [
                  {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(png).decode()}},
                  {"type": "text", "text": text}]}]}, stop)
    return "".join(c.get("text", "") for c in r.get("content") or [] if c.get("type") == "text")


def _chatgpt_key(key: str, model: str, system: str, text: str, png: bytes, stop: threading.Event) -> str:
    body = {"model": model, "instructions": system, "store": False, "max_output_tokens": 6000, "input": [{"role": "user", "content": [
        {"type": "input_image", "detail": "high", "image_url": "data:image/png;base64," + base64.b64encode(png).decode()},
        {"type": "input_text", "text": text}]}]}
    if re.match(r"gpt-([5-9]|\d\d)", model):
        body["reasoning"] = {"effort": "low"}
    r = _post(BASE["chatgpt"] + "/v1/responses", {"Authorization": "Bearer " + key}, body, stop)
    return "".join(c.get("text", "") for i in r.get("output") or [] if i.get("type") == "message"
                   for c in i.get("content") or [] if c.get("type") == "output_text")


def _gemini_key(key: str, model: str, system: str, text: str, png: bytes, stop: threading.Event) -> str:
    r = _post("%s/v1beta/models/%s:generateContent" % (BASE["gemini"], model), {"x-goog-api-key": key},
              {"system_instruction": {"parts": [{"text": system}]},
               "contents": [{"role": "user", "parts": [{"inline_data": {"mime_type": "image/png", "data": base64.b64encode(png).decode()}},
                                                       {"text": text}]}],
               "generationConfig": {"maxOutputTokens": 8000, "responseMimeType": "application/json"}}, stop)
    parts = ((r.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


CALLS: Dict[tuple, Callable[..., str]] = {
    ("claude", "plan"): _claude_tool, ("chatgpt", "plan"): _codex_tool,
    ("claude", "key"): _claude_key, ("chatgpt", "key"): _chatgpt_key, ("gemini", "key"): _gemini_key}


class AI:
    """Which service to use and how. Keys go to the backend's key store and are never sent back to the panel."""

    def __init__(self, backend, folder: str):
        self.b = backend
        self.path = os.path.join(folder, "ai.json")
        self.use = "claude"
        self.set = {k: {"way": s["ways"][0], "plan": s.get("plan", ""), "key": s["key"]} for k, s in SERVICES.items()}
        self.has_key: Dict[str, bool] = {}
        self.status: Dict[str, dict] = {}
        try:
            with open(self.path, encoding="utf-8") as f:
                self.choose(json.load(f), save=False)
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def choose(self, d: dict, save: bool = True) -> None:
        if d.get("use") in SERVICES:
            self.use = d["use"]
        for name, new in (d.get("set") or {}).items():
            if name not in SERVICES or not isinstance(new, dict):
                continue
            if new.get("way") in SERVICES[name]["ways"]:
                self.set[name]["way"] = new["way"]
            for way in SERVICES[name]["ways"]:
                if isinstance(new.get(way), str) and re.fullmatch(MODEL, new[way].strip()):
                    self.set[name][way] = new[way].strip() or SERVICES[name][way]
        if save:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"use": self.use, "set": self.set}, f)

    def keep_key(self, name: str, key: str) -> None:
        """Save an API key, or remove it when empty."""
        if name not in SERVICES:
            raise ValueError(T("err.bad_request"))
        key = key.strip()
        if key and not re.fullmatch(KEY, key):
            raise ValueError(T("err.ai_key_shape"))
        self.b.keep_secret(name, key)
        self.has_key[name] = bool(self.b.secret(name))
        if key and not self.has_key[name]:
            raise ValueError(T("err.ai_keychain"))
        self.check(name)

    def forget_keys(self) -> None:
        for name in SERVICES:
            if self.b.secret(name):
                self.keep_key(name, "")

    def check(self, name: str) -> dict:
        """Is this service ready? Runs the tool's own status command, which costs nothing."""
        way, ok, tool = self.set[name]["way"], False, SERVICES[name]["tool"]
        if way == "key":
            self.has_key[name] = ok = bool(self.b.secret(name))
            state = "ready" if ok else "nokey"
        else:
            exe = find_tool(tool)
            state = "notool"
            if exe:
                args = ["auth", "status"] if tool == "claude" else ["login", "status"]
                try:
                    ok = subprocess.run([exe] + args, capture_output=True, timeout=20, env=_env(), stdin=subprocess.DEVNULL).returncode == 0
                except (OSError, subprocess.TimeoutExpired):
                    ok = False
                state = "ready" if ok else "nologin"
        self.status[name] = {"way": way, "state": state}
        return self.status[name]

    def check_all(self) -> None:
        ts = [threading.Thread(target=self.check, args=(name,), daemon=True) for name in SERVICES]
        for t in ts:
            t.start()
        for t in ts:
            t.join(25)

    def state(self) -> dict:
        return {"use": self.use, "set": self.set, "status": self.status, "keys": self.has_key,
                "services": {k: {"ways": s["ways"], "models": s["models"]} for k, s in SERVICES.items()}}

    def ask(self, system: str, text: str, png: bytes, stop: threading.Event) -> str:
        name = self.use
        way = self.set[name]["way"]
        model = self.set[name][way]
        if way == "key":
            first = self.b.secret(name)
            if not first:
                raise AIError(T("err.ai_nokey"))
        else:
            first = find_tool(SERVICES[name]["tool"])
            if not first:
                raise AIError(T("err.ai_notool", tool=SERVICES[name]["tool"]))
        out = CALLS[name, way](first, model, system, text, png, stop)
        if not out.strip():
            raise AIError(T("err.ai_empty"))
        return out
