"""Every language must be complete, and no text may be hard-coded in the program."""
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys

import pytest

from puppeteer import __version__, i18n
from puppeteer.engine import Engine
from puppeteer.fake import FakeBackend
from puppeteer.i18n import CATALOG, T, localize, match
from puppeteer.model import MacroStore

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(i18n.__file__)))
CJK = re.compile("[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]")
ZH = CATALOG["zh-TW"]
SOURCES = sorted(glob.glob(os.path.join(ROOT, "puppeteer", "*.py")))
PANEL = open(os.path.join(ROOT, "puppeteer", "panel.html"), encoding="utf-8").read()


def forms(v):
    return list(v.values()) if isinstance(v, dict) else [v]


@pytest.mark.parametrize("lang", sorted(CATALOG))
def test_every_language_is_complete(lang):
    base = CATALOG["zh-TW"]
    assert set(CATALOG[lang]) == set(base)
    for key, text in CATALOG[lang].items():
        want = set(re.findall(r"\{(\w+)\}", forms(base[key])[0]))
        for f in forms(text):
            assert f.strip() and set(re.findall(r"\{(\w+)\}", f)) == want, key


def test_english_has_no_chinese():
    assert [k for k, v in CATALOG["en"].items() if any(CJK.search(f) for f in forms(v))] == []


def used_keys():
    keys = set()
    for f in SOURCES:
        keys |= set(re.findall(r"""["']((?:log|err|job|name|way|cap|detect|cli)\.[a-z_]+)["']""", open(f, encoding="utf-8").read()))
    keys |= {"ui." + k for k in re.findall(r'data-l[ap]?="(\w+)"', PANEL)}
    keys |= {"ui.h_" + k for k in re.findall(r'data-h="(\w+)"', PANEL)}
    script = PANEL[PANEL.index("<script>"):]
    for call in re.findall(r"\bt\(([^(){}]*)", script):
        keys |= {"ui." + k for k in re.findall(r'"([a-z_]{2,})"', call) if "ui." + k in CATALOG["en"] or call.startswith('"')}
    return keys


def test_all_used_texts_exist():
    assert sorted(k for k in used_keys() if k not in CATALOG["en"] and not k.endswith((".", "_"))) == []


def test_terminal_output_is_always_english():
    env = dict(os.environ, LANG="zh_TW.UTF-8", LC_ALL="zh_TW.UTF-8", PYTHONPATH=ROOT, PYTHONIOENCODING="utf-8")
    p = subprocess.Popen([sys.executable, "-u", "-m", "puppeteer", "--demo", "--no-open", "--port", "8761", "--lang", "zh-TW"], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    first = p.stdout.readline().decode() + p.stdout.readline().decode()
    p.send_signal(signal.SIGINT)
    out = first + p.communicate(timeout=10)[0].decode()
    assert "Control panel: http://127.0.0.1:8761/" in out and "Stopped" in out and CJK.findall(out) == []
    assert CJK.findall(subprocess.run([sys.executable, "-m", "puppeteer", "--help"], env=env, capture_output=True).stdout.decode()) == []


def test_code_and_comments_are_in_english():
    files = SOURCES + glob.glob(os.path.join(ROOT, "tests", "*.py")) + [p for p in glob.glob(os.path.join(ROOT, "packaging", "*")) if os.path.isfile(p) and not p.endswith(".png")] + [
        os.path.join(ROOT, "puppeteer", "panel.html"), os.path.join(ROOT, "start.sh"), os.path.join(ROOT, "requirements.txt")]
    for f in files:
        assert CJK.findall(open(f, encoding="utf-8").read()) == [], f


def test_panel_script_has_no_syntax_error(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    f = tmp_path / "panel.js"
    f.write_text(PANEL[PANEL.rindex("<script>") + 8:PANEL.rindex("</script>")].replace("__I18N__", "{}"), encoding="utf-8")
    assert subprocess.run([node, "--check", str(f)], capture_output=True).stderr.decode() == ""


def test_nested_messages_and_plurals():
    m = T("job.failed", where=T("job.where_in", step=2, where=T("job.part", name="Mail")), err=T("err.window_gone"))
    where = ZH["job.where_in"].format(step=2, where=ZH["job.part"].format(name="Mail"))
    assert m.to("zh-TW") == ZH["job.failed"].format(where=where, err=ZH["err.window_gone"])
    assert m.to("en").startswith("Step 2 (“Mail”): The window was closed")
    assert T("log.sync_on", n=1).to("en") == "Sync on, 1 window following"
    assert T("log.sync_on", n=3).to("en") == "Sync on, 3 windows following"
    assert T("err.in_use", names=["A", "B"]).to("en").startswith("This script is used in: A, B.")
    assert localize({"a": [T("ui.stop")]}, "en") == {"a": ["Stop"]}
    assert T("log.saved", name="{n}", n=2).to("en") == "Saved “{n}”, 2 steps"      # braces inside a name are left alone


@pytest.mark.parametrize("wanted,lang", [
    ("zh-TW,zh;q=0.9,en;q=0.8", "zh-TW"), ("zh-Hant-TW", "zh-TW"), ("en-US,en;q=0.9", "en"),
    ("zh_TW.UTF-8", "zh-TW"), ("fr-FR,zh-TW;q=0.5", "zh-TW"), ("fr-FR", "en"), ("", "en"), ("C.UTF-8", "en")])
def test_language_is_matched(wanted, lang):
    assert match(wanted) == lang


def test_switching_retranslates_old_log_and_is_remembered(tmp_path):
    e = Engine(FakeBackend(2), MacroStore(str(tmp_path)))
    e.set_opts({"lang": "zh-TW"})
    e.select(101, [102])
    e.set_sync(True)
    assert e.state()["log"][-1]["text"] == ZH["log.sync_on"].format(n=1)
    e.set_opts({"lang": "en"})
    st = e.state()
    assert st["lang"] == "en" and st["log"][-1]["text"] == "Sync on, 1 window following"
    json.dumps(st)
    assert Engine(FakeBackend(2), MacroStore(str(tmp_path))).lang == "en"
    e.set_opts({"lang": "xx"})
    assert e.lang == "en"


def test_both_readmes_are_in_step():
    text = {f: open(os.path.join(ROOT, f), encoding="utf-8").read() for f in ("README.md", "README.zh-TW.md")}
    english, chinese = text.values()
    assert "README.zh-TW.md" in english and "README.md" in chinese
    assert CJK.findall(re.sub(r'(<a href="README.zh-TW.md">).*?</a>', "", english)) == []
    outline = [len(re.findall(r"^#{2} ", body, re.M)) for body in (english, chinese)]
    assert abs(outline[0] - outline[1]) <= 3, outline
    for body in (english, chinese):
        links = re.findall(r'(?:src|href)="([^"]+)"', body)
        assert len(links) > 15 and all(os.path.isfile(os.path.join(ROOT, f)) for f in links)


def test_both_changelogs_list_the_same_versions():
    text = {f: open(os.path.join(ROOT, f), encoding="utf-8").read() for f in ("CHANGELOG.md", "CHANGELOG.zh-TW.md")}
    english, chinese = [re.findall(r"^## ([\d.]+) ?[(\uff08](\d{4}-\d\d-\d\d)", body, re.M) for body in text.values()]
    assert english == chinese and english[0][0] == __version__
    assert len(english) == len(re.findall("^## ", text["CHANGELOG.md"], re.M))
    assert [CJK.findall(line) for line in text["CHANGELOG.md"].splitlines() if CJK.search(line) and "zh-TW.md" not in line] == []
    for name in ("README.md", "README.zh-TW.md"):
        assert f"({name.replace('README', 'CHANGELOG')})" in open(os.path.join(ROOT, name), encoding="utf-8").read()


def test_language_saved_by_an_older_version_is_kept(tmp_path):
    e = Engine(FakeBackend(1), MacroStore(str(tmp_path)))
    with open(e._opts_path, "w", encoding="utf-8") as f:
        json.dump({"lang": "zh-Hant"}, f)
    e = Engine(FakeBackend(1), MacroStore(str(tmp_path)))
    assert e.lang == "zh-TW"


def test_leftover_file_of_an_older_version_is_ignored(tmp_path):
    import shutil
    shutil.copytree(os.path.join(ROOT, "puppeteer"), tmp_path / "puppeteer")
    folder = tmp_path / "puppeteer" / "locales"
    shutil.copy(folder / "zh-TW.json", folder / "zh-Hant.json")
    out = subprocess.run([sys.executable, "-c", "from puppeteer.i18n import LANGS; print(sorted(LANGS))"], cwd=tmp_path, capture_output=True,
                         env=dict(os.environ, PYTHONPATH=str(tmp_path)))
    assert out.stdout.decode().strip() == "['en', 'zh-TW']", out.stderr
