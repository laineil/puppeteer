"""Builds dist/Puppeteer-<version>.pkg: the app with its own Python inside, and the installer around it.

    python3.12 packaging/build.py

Works on macOS and on Linux. Needs Python 3.12 (the version that goes into the app, because the compiled
files must match) with ziglang, pillow and zstandard from pip, plus two programs:
    signing     codesign, part of macOS, or rcodesign (cargo install apple-codesign)
    file list   mkbom, part of macOS, or the one from https://github.com/hogliux/bomutils
macOS ties the permissions that people allow to the signature of the app. With the certificate and private key in
signing/identity.pem, or in the file that PUPPETEER_SIGNING_KEY names, every version has the same signature and the
permissions survive an update. Always use the same file, never publish it, and keep a copy: with a new one everybody has
to allow the permissions again. Without it the app gets a signature that is different every time.
    openssl req -x509 -newkey rsa:2048 -nodes -days 7300 -subj "/CN=Puppeteer" -addext extendedKeyUsage=critical,codeSigning \\
        -addext keyUsage=critical,digitalSignature -addext basicConstraints=critical,CA:FALSE -keyout k.pem -out c.pem
    cat k.pem c.pem > signing/identity.pem
Downloads are kept in build/cache and checked against the checksums in runtime.json and requirements.txt.
"""
from __future__ import annotations

import compileall
import glob
import gzip
import hashlib
import html
import io
import json
import os
import plistlib
import py_compile
import re
import shutil
import ssl
import stat
import struct
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUILD, DIST = os.path.join(ROOT, "build"), os.path.join(ROOT, "dist")
CACHE = os.path.join(BUILD, "cache")
PYTHON = "3.12"
ID = "io.github.laineil.puppeteer"
MIN_MACOS = "13.0"
SIGNING = os.environ.get("PUPPETEER_SIGNING_KEY") or os.path.join(ROOT, "signing", "identity.pem")
VERSION = re.search(r'__version__ = "([^"]+)"', open(os.path.join(ROOT, "puppeteer", "__init__.py"), encoding="utf-8").read()).group(1)
TEXTS = {code: json.load(open(os.path.join(ROOT, "puppeteer", "locales", code + ".json"), encoding="utf-8")) for code in ("en", "zh-TW")}
MAC_LANG = {"en": "en", "zh-TW": "zh-Hant"}
# Parts of Python and its packages that this program never uses
DROP = ("test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "sqlite3", "curses", "dbm", "pydoc_data", "venv",
        "PyObjCTest", "f2py", "distutils", "typing_extensions", "__pycache__", "include", "pkgconfig")
DROP_FILES = re.compile(r"(\.pyi|\.a|\.h|\.pxd|\.c|\.exe)$|^(_tkinter|_sqlite3|_curses|_curses_panel|readline|_dbm|_gdbm|_test\w*|_xx\w*|xxlimited\w*|turtle)\b")


def tool(*names: str) -> str:
    found = next((p for p in map(shutil.which, names) if p), None)
    if not found:
        sys.exit("Missing program: %s. See the top of this file." % " or ".join(names))
    return found


# ---------- the app ----------
def fetch(url: str, sha256: str) -> str:
    path = os.path.join(CACHE, url.rsplit("/", 1)[1])
    if not os.path.exists(path):
        os.makedirs(CACHE, exist_ok=True)
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "puppeteer-build"})) as r, open(path + ".part", "wb") as f:
            shutil.copyfileobj(r, f)
        os.replace(path + ".part", path)
    if hashlib.sha256(open(path, "rb").read()).hexdigest() != sha256:
        sys.exit("Checksum does not match: %s" % path)
    return path


def unpack_conda(path: str, into: str) -> None:
    import zstandard
    with zipfile.ZipFile(path) as z:
        for part in ("pkg-", "info-"):
            name = next(n for n in z.namelist() if n.startswith(part))
            raw = zstandard.ZstdDecompressor().stream_reader(z.open(name))
            with tarfile.open(fileobj=io.BytesIO(raw.read())) as t:
                if part == "pkg-":
                    t.extractall(into, filter="tar")
                else:                                   # only the license texts
                    for m in t.getmembers():
                        if m.isfile() and "/licenses/" in m.name:
                            m.name = "licenses/%s/%s" % (os.path.basename(path).rsplit("-", 2)[0], os.path.basename(m.name))
                            t.extract(m, into, filter="tar")


def thin(path: str) -> None:
    """Keep only the Apple Silicon half of a universal file."""
    b = open(path, "rb").read()
    if b[:4] != b"\xca\xfe\xba\xbe":
        return
    for i in range(struct.unpack(">I", b[4:8])[0]):
        cpu, _, off, size, _ = struct.unpack(">5I", b[8 + i * 20:28 + i * 20])
        if cpu == 0x0100000C:
            open(path, "wb").write(b[off:off + size])
            return
    sys.exit("No Apple Silicon code in %s" % path)


def is_binary(path: str) -> bool:
    if os.path.islink(path):
        return False
    with open(path, "rb") as f:
        return f.read(4) in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")


def prune(folder: str) -> None:
    for base, dirs, files in os.walk(folder):
        for d in [d for d in dirs if d in DROP or d.startswith("config-3")]:
            shutil.rmtree(os.path.join(base, d))
            dirs.remove(d)
        for f in files:
            if DROP_FILES.search(f):
                os.remove(os.path.join(base, f))


def python_runtime(into: str) -> None:
    raw = os.path.join(BUILD, "conda")
    shutil.rmtree(raw, ignore_errors=True)
    for item in json.load(open(os.path.join(HERE, "runtime.json"))):
        unpack_conda(fetch(item["url"], item["sha256"]), raw)
    lib = os.path.join(into, "lib")
    std = "python" + PYTHON
    shutil.copytree(os.path.join(raw, "lib", std), os.path.join(lib, std), symlinks=True, ignore=shutil.ignore_patterns("site-packages", "config-3*", "test"))
    os.makedirs(os.path.join(lib, std, "site-packages"))
    prune(os.path.join(lib, std))
    # Then every library that is really needed, followed from file to file
    todo = [os.path.join(raw, "lib", "lib%s.dylib" % std)] + glob.glob(os.path.join(lib, std, "lib-dynload", "*.so"))
    done = set()
    while todo:
        path = todo.pop()
        for name in linked(path) | ({os.path.basename(path)} if path.endswith(".dylib") else set()):
            src = os.path.join(raw, "lib", name)
            if name in done or not os.path.exists(src):
                continue
            done.add(name)
            shutil.copy2(os.path.realpath(src), os.path.join(lib, name))
            todo.append(src)
    shutil.copytree(os.path.join(raw, "licenses"), os.path.join(into, "licenses"))


def linked(path: str) -> set:
    """Names of the libraries a file loads relative to itself."""
    b = open(path, "rb").read()
    out, at = set(), 32
    for _ in range(struct.unpack("<I", b[16:20])[0]):
        cmd, size = struct.unpack("<II", b[at:at + 8])
        if cmd in (0xC, 0x80000018, 0x8000001F):
            name = b[at + struct.unpack("<I", b[at + 8:at + 12])[0]:at + size].split(b"\0")[0].decode()
            if name.startswith("@"):
                out.add(os.path.basename(name))
        at += size
    return out


def packages(into: str) -> None:
    wheels = os.path.join(CACHE, "wheels")
    tags = [x for v in ("10_9", "10_13", "11_0", "12_0", "13_0") for x in ("--platform", "macosx_%s_universal2" % v, "--platform", "macosx_%s_arm64" % v)]
    subprocess.run([sys.executable, "-m", "pip", "download", "-q", "-r", os.path.join(HERE, "requirements.txt"), "--require-hashes", "--no-deps",
                    "--only-binary=:all:", "--python-version", PYTHON, "--implementation", "cp", "--abi", "cp312", "--abi", "abi3", "--abi", "none",
                    "-d", wheels] + tags, check=True)
    wanted = [line.split("==") for line in open(os.path.join(HERE, "requirements.txt")) if "==" in line]
    for name, rest in wanted:
        start = "%s-%s-" % (re.sub(r"[-_.]+", "_", name).lower(), rest.split()[0])
        with zipfile.ZipFile(next(w for w in glob.glob(os.path.join(wheels, "*.whl")) if os.path.basename(w).lower().startswith(start))) as z:
            z.extractall(into)
    prune(into)


def icon(path: str) -> None:
    from PIL import Image
    Image.open(os.path.join(HERE, "icon.png")).save(path, sizes=[(s, s) for s in (16, 32, 64, 128, 256, 512, 1024)])


def build_app(app: str) -> None:
    inside = os.path.join(app, "Contents")
    res = os.path.join(inside, "Resources")
    os.makedirs(os.path.join(inside, "MacOS"))
    python_runtime(os.path.join(res, "python"))
    packages(os.path.join(res, "packages"))
    shutil.copytree(os.path.join(ROOT, "puppeteer"), os.path.join(res, "app", "puppeteer"), ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    for f in ("LICENSE", "NOTICE"):
        shutil.copy(os.path.join(ROOT, f), res)
    subprocess.run([sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-macos.%s" % MIN_MACOS, "-O2", '-DPYTHON="%s"' % PYTHON,
                    os.path.join(HERE, "launcher.c"), "-o", os.path.join(inside, "MacOS", "Puppeteer")], check=True)
    icon(os.path.join(res, "Puppeteer.icns"))
    with open(os.path.join(inside, "Info.plist"), "wb") as f:
        plistlib.dump({
            "CFBundleIdentifier": ID, "CFBundleName": "Puppeteer", "CFBundleDisplayName": "Puppeteer", "CFBundleExecutable": "Puppeteer",
            "CFBundleIconFile": "Puppeteer", "CFBundlePackageType": "APPL", "CFBundleInfoDictionaryVersion": "6.0",
            "CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION, "CFBundleDevelopmentRegion": "en",
            "CFBundleLocalizations": list(MAC_LANG.values()), "LSMinimumSystemVersion": MIN_MACOS,
            "LSApplicationCategoryType": "public.app-category.utilities", "LSMultipleInstancesProhibited": True, "NSHighResolutionCapable": True,
            # The window shows the panel from this computer over plain http
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True, "NSAllowsArbitraryLoadsInWebContent": True},
            "NSHumanReadableCopyright": "Copyright (c) 2026 Laineil. Apache License 2.0.",
            "NSAppleEventsUsageDescription": "Puppeteer asks Finder to move the app to the Trash when you uninstall it."}, f)
    for code, mac in MAC_LANG.items():
        os.makedirs(os.path.join(res, mac + ".lproj"))
        with open(os.path.join(res, mac + ".lproj", "InfoPlist.strings"), "w", encoding="utf-8") as f:
            # No translated name here: the Dock, Finder and the menu bar say Puppeteer in every language
            f.write('"NSAppleEventsUsageDescription" = "%s";\n' % TEXTS[code]["app.finder"])
    for base, _, files in os.walk(res):
        for f in files:
            if is_binary(os.path.join(base, f)):
                thin(os.path.join(base, f))
    ok = compileall.compile_dir(res, quiet=2, workers=0, stripdir=res, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    print("Compiled Python files" if ok else "Some files that are never used could not be compiled")
    sign(app)


# ---------- signature ----------
def requirement(pem: str) -> bytes:
    """What macOS remembers about the app: this ID and this certificate. In Apple's words
    identifier "..." and certificate leaf = H"...", in the compiled form that ends up in the signature.
    """
    cert = re.search(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", pem, re.S).group(0)
    data = lambda b: struct.pack(">I", len(b)) + b + b"\0" * (-len(b) % 4)
    both, name_is, cert_is, leaf = 6, 2, 4, 0
    rule = struct.pack(">II", both, name_is) + data(ID.encode()) + struct.pack(">II", cert_is, leaf) + data(hashlib.sha1(ssl.PEM_cert_to_DER_cert(cert)).digest())
    return struct.pack(">III", 0xfade0c00, 12 + len(rule), 1) + rule


def sign(app: str) -> None:
    if os.path.exists(SIGNING):
        rule = os.path.join(BUILD, "requirement.bin")
        with open(SIGNING, encoding="ascii") as key, open(rule, "wb") as f:
            f.write(requirement(key.read()))
        cmd = [tool("rcodesign"), "sign", "--pem-file", SIGNING, "--timestamp-url", "none", "--code-requirements-file", rule, app]
        print("Signed with the certificate, permissions survive updates")
    else:
        cmd = ["/usr/bin/codesign", "--force", "--deep", "--sign", "-", app] if sys.platform == "darwin" else [tool("rcodesign"), "sign", app]
        print("No certificate in %s, permissions have to be allowed again after this update" % SIGNING)
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---------- the installer ----------
def cpio(folder: str) -> tuple:
    """Everything in a folder as a compressed archive owned by root, plus the number of entries and their size."""
    raw, n, total = io.BytesIO(), 0, 0

    def add(name: str, mode: int, data: bytes, when: int) -> None:
        nonlocal n
        n += 1
        head = "070707%06o%06o%06o%06o%06o%06o%06o%011o%06o%011o" % (0, n & 0o777777, mode, 0, 80 if mode else 0, 1, 0, when, len(name.encode()) + 1, len(data))
        raw.write(head.encode() + name.encode() + b"\0" + data)
    for path in walk(folder):
        s = os.lstat(path)
        data = os.readlink(path).encode() if stat.S_ISLNK(s.st_mode) else open(path, "rb").read() if stat.S_ISREG(s.st_mode) else b""
        total += len(data)
        add("." if path == folder else "./" + os.path.relpath(path, folder), s.st_mode, data, int(s.st_mtime))
    entries = n
    add("TRAILER!!!", 0, b"", 0)
    raw.write(b"\0" * (-raw.tell() % 512))
    return gzip.compress(raw.getvalue(), 9, mtime=0), entries, total


def walk(folder: str) -> list:
    out = [folder]
    for base, dirs, files in os.walk(folder):
        dirs.sort()
        out += [os.path.join(base, x) for x in sorted(dirs + files)]
    return out


def file_list(folder: str) -> str:
    """What mkbom needs to know about each file. It is written here because the Linux mkbom skips names that start with a dot."""
    files = [p for p in walk(folder) if os.path.isfile(p) and not os.path.islink(p)]
    sums = {}
    for i in range(0, len(files), 200):
        for line in subprocess.run(["cksum"] + files[i:i + 200], capture_output=True, check=True).stdout.decode().splitlines():
            crc, size, name = line.split(" ", 2)
            sums[name] = (size, crc)
    out = []
    for p in walk(folder):
        s = os.lstat(p)
        if os.path.islink(p):
            sys.exit("Links are not expected here: %s" % p)
        row = ["." if p == folder else "./" + os.path.relpath(p, folder), "%o" % s.st_mode, "0/80"]
        if sys.platform != "darwin":                    # only the Linux mkbom wants the time
            row.append("%d" % s.st_mtime)
        out.append("\t".join(row + list(sums.get(p, ()))))
    return "\n".join(out) + "\n"


def xar(path: str, files: dict) -> None:
    """The container format of installers. files maps a path to its content."""
    heap, tree, count = io.BytesIO(b"\0" * 20), {}, 0
    heap.seek(20)
    for name, data in files.items():
        spot = tree
        *folders, last = name.split("/")
        for f in folders:
            spot = spot.setdefault(f, {})
        spot[last] = data

    def entry(name: str, item) -> str:
        nonlocal count
        count += 1
        me = count
        if isinstance(item, dict):
            body, kind, mode = "".join(entry(k, v) for k, v in item.items()), "directory", "0755"
        else:
            sha = hashlib.sha1(item).hexdigest()
            body = ('<data><length>%d</length><offset>%d</offset><size>%d</size><encoding style="application/octet-stream"/>'
                    '<extracted-checksum style="sha1">%s</extracted-checksum><archived-checksum style="sha1">%s</archived-checksum></data>'
                    % (len(item), heap.tell(), len(item), sha, sha))
            heap.write(item)
            kind, mode = "file", "0644"
        return '<file id="%d"><name>%s</name><type>%s</type><mode>%s</mode><uid>0</uid><gid>0</gid>%s</file>' % (me, html.escape(name), kind, mode, body)
    toc = ('<?xml version="1.0" encoding="UTF-8"?>\n<xar><toc><checksum style="sha1"><offset>0</offset><size>20</size></checksum>%s</toc></xar>'
           % "".join(entry(k, v) for k, v in tree.items())).encode()
    small = zlib.compress(toc, 9)
    body = bytearray(heap.getvalue())
    body[:20] = hashlib.sha1(small).digest()
    with open(path, "wb") as f:
        f.write(struct.pack(">4sHHQQI", b"xar!", 28, 1, len(small), len(toc), 1) + small + body)


def page(code: str, key: str) -> bytes:
    title, *lines = TEXTS[code][key].split("\n")
    return ('<!DOCTYPE html><html><head><meta charset="utf-8"><style>:root{color-scheme:light dark}body{font:13px/1.6 -apple-system,sans-serif}'
            'h1{font-size:20px;margin:0 0 12px}p{margin:0 0 10px}</style></head><body><h1>%s</h1>%s</body></html>'
            % (html.escape(title), "".join("<p>%s</p>" % html.escape(x) for x in lines))).encode()


def build_pkg(root: str, out: str) -> None:
    payload, entries, size = cpio(root)
    kb = size // 1024 + entries * 2
    scripts = os.path.join(BUILD, "scripts")
    shutil.rmtree(scripts, ignore_errors=True)
    os.makedirs(scripts)
    for f in ("preinstall", "postinstall"):
        shutil.copy(os.path.join(HERE, f), scripts)
        os.chmod(os.path.join(scripts, f), 0o755)
    bom = os.path.join(BUILD, "Bom")
    with open(bom + ".txt", "w", encoding="utf-8") as f:
        f.write(file_list(root))
    subprocess.run([tool("mkbom"), "-i", bom + ".txt", bom], check=True)
    info = ('<?xml version="1.0" encoding="utf-8"?>\n<pkg-info overwrite-permissions="true" relocatable="false" identifier="{id}" postinstall-action="none" '
            'version="{v}" format-version="2" install-location="/Applications" auth="root">\n    <payload numberOfFiles="{n}" installKBytes="{kb}"/>\n'
            '    <bundle path="./Puppeteer.app" id="{id}" CFBundleShortVersionString="{v}" CFBundleVersion="{v}"/>\n    <bundle-version/>\n    <upgrade-bundle/>\n'
            '    <update-bundle/>\n    <atomic-update-bundle/>\n    <strict-identifier/>\n    <relocate/>\n'
            '    <scripts>\n        <preinstall file="./preinstall"/>\n        <postinstall file="./postinstall"/>\n    </scripts>\n</pkg-info>\n')
    dist = ('<?xml version="1.0" encoding="utf-8"?>\n<installer-gui-script minSpecVersion="2">\n    <title>TITLE</title>\n'
            '    <background file="background.png" mime-type="image/png" alignment="bottomleft" scaling="none"/>\n'
            '    <background-darkAqua file="background.png" mime-type="image/png" alignment="bottomleft" scaling="none"/>\n'
            '    <welcome file="welcome.html" mime-type="text/html"/>\n    <conclusion file="conclusion.html" mime-type="text/html"/>\n'
            '    <options customize="never" require-scripts="false" hostArchitectures="arm64"/>\n'
            '    <domains enable_anywhere="false" enable_currentUserHome="false" enable_localSystem="true"/>\n'
            '    <volume-check>\n        <allowed-os-versions>\n            <os-version min="{os}"/>\n        </allowed-os-versions>\n    </volume-check>\n'
            '    <choices-outline>\n        <line choice="default">\n            <line choice="app"/>\n        </line>\n    </choices-outline>\n'
            '    <choice id="default"/>\n    <choice id="app" visible="false">\n        <pkg-ref id="{id}"/>\n    </choice>\n'
            '    <pkg-ref id="{id}" version="{v}" onConclusion="none" installKBytes="{kb}">#Puppeteer.pkg</pkg-ref>\n</installer-gui-script>\n')
    fill = lambda t: t.format(id=ID, v=VERSION, n=entries, kb=kb, os=MIN_MACOS).encode()
    files = {"Distribution": fill(dist), "Resources/background.png": open(os.path.join(HERE, "background.png"), "rb").read()}
    for code, mac in MAC_LANG.items():
        at = "Resources/%s.lproj/" % mac
        files[at + "welcome.html"], files[at + "conclusion.html"] = page(code, "pkg.welcome"), page(code, "pkg.conclusion")
        files[at + "Localizable.strings"] = ('"TITLE" = "%s";\n' % TEXTS[code]["ui.title"]).encode()
    files.update({"Puppeteer.pkg/PackageInfo": fill(info), "Puppeteer.pkg/Bom": open(bom, "rb").read(),
                  "Puppeteer.pkg/Payload": payload, "Puppeteer.pkg/Scripts": cpio(scripts)[0]})
    os.makedirs(DIST, exist_ok=True)
    xar(out, files)


def main() -> None:
    if "%d.%d" % sys.version_info[:2] != PYTHON:
        sys.exit("Run this with Python %s, the version that goes into the app." % PYTHON)
    root = os.path.join(BUILD, "root")
    shutil.rmtree(root, ignore_errors=True)
    build_app(os.path.join(root, "Puppeteer.app"))
    os.chmod(root, 0o775)                               # the same as /Applications, so installing never changes that folder
    out = os.path.join(DIST, "Puppeteer-%s.pkg" % VERSION)
    build_pkg(root, out)
    print("%s  %.0f MB" % (os.path.relpath(out, ROOT), os.path.getsize(out) / 1e6))


if __name__ == "__main__":
    main()
