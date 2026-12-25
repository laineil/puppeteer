"""Languages. One locales/*.json per language; a new file shows up in the language menu by itself.

Messages are created with T("key", **params). A T is a normal string that also remembers its key
and parameters, so messages already in the log can be translated again when the language changes.
"""
from __future__ import annotations

import glob
import json
import os
import re
from typing import Any, Dict

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "locales")
DEFAULT = FALLBACK = "en"

CATALOG: Dict[str, dict] = {}
for _p in sorted(glob.glob(os.path.join(_DIR, "*.json"))):
    with open(_p, encoding="utf-8") as _f:
        CATALOG[os.path.basename(_p)[:-5]] = json.load(_f)
if "zh-TW" in CATALOG:                                 # up to 1.0.1 it was called zh-Hant; the old file may still lie in the folder
    CATALOG.pop("zh-Hant", None)
LANGS = {code: data["_name"] for code, data in CATALOG.items()}


def render(lang: str, key: str, params: dict) -> str:
    text = CATALOG.get(lang, {}).get(key) or CATALOG[FALLBACK].get(key) or key
    if isinstance(text, dict):                          # languages with plurals choose by n
        text = text["one"] if params.get("n") == 1 else text["other"]
    sep = CATALOG.get(lang, CATALOG[FALLBACK])["_list"]

    def value(m):
        v = params.get(m.group(1), m.group(0))
        return sep.join(str(localize(i, lang)) for i in v) if isinstance(v, (list, tuple)) else str(localize(v, lang))
    return re.sub(r"\{(\w+)\}", value, text)


class T(str):
    key: str
    params: dict

    def __new__(cls, key: str, **params):
        s = super().__new__(cls, render(DEFAULT, key, params))
        s.key, s.params = key, params
        return s

    def to(self, lang: str) -> str:
        return render(lang, self.key, self.params)


def localize(v: Any, lang: str) -> Any:
    """Translate every T inside the data and leave everything else as it is."""
    if isinstance(v, T):
        return v.to(lang)
    if isinstance(v, dict):
        return {k: localize(x, lang) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [localize(x, lang) for x in v]
    return v


def reason(e: BaseException) -> Any:
    """Explanation of an exception. Keeps the T so it can still be translated."""
    return e.args[0] if e.args and isinstance(e.args[0], str) else str(e) or type(e).__name__


def match(wanted: str) -> str:
    """Pick a supported language from Accept-Language or the system languages."""
    for part in (wanted or "").split(","):
        code = part.split(";")[0].strip().replace("_", "-").split(".")[0].lower()
        if not code or code == "*":
            continue
        for lang in CATALOG:
            if lang.lower() == code:
                return lang
        for lang in CATALOG:
            if lang.lower().split("-")[0] == code.split("-")[0]:
                return lang
    return FALLBACK


def system_language() -> str:
    try:
        from Foundation import NSLocale
        return match(",".join(str(x) for x in NSLocale.preferredLanguages()))
    except Exception:
        return match(os.environ.get("LC_ALL") or os.environ.get("LANG") or "")
