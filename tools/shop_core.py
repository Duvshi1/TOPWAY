"""Add, change and remove shop apps. No window code here: see publish_gui.py.

The shop list (manifest.json) is read online by every unit, so nothing here needs an app update.
"""
import html
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile

from PIL import Image

import publish_app as engine

SELF = "com.uzeb.topway.tools"      # the support app itself: published separately, never from here
MAX_BYTES = 1900 * 1024 * 1024      # GitHub refuses release files of 2 GB and more
UA = {"User-Agent": "Mozilla/5.0"}
NOWINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ShopError(Exception):
    """A problem the person can read and act on."""


def _die(msg):
    raise ShopError(msg)


engine.die = _die                   # the engine normally exits the program


# ---------------------------------------------------------------- links and files
def _open(url):
    if not re.match(r"https?://", url, re.I):
        raise ShopError("This is not a web link: %s" % url)
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60)
    except Exception as e:
        raise ShopError("The link did not open (%s)." % e)


def drive_id(url):
    p = urllib.parse.urlparse(url)
    if p.hostname not in ("drive.google.com", "docs.google.com", "drive.usercontent.google.com"):
        return None
    m = re.search(r"/d/([\w-]{10,})", p.path)
    return m.group(1) if m else (urllib.parse.parse_qs(p.query).get("id") or [None])[0]


def open_link(url):
    """Open a direct link or a Google Drive sharing link."""
    host = urllib.parse.urlparse(url).hostname or ""
    if host == "play.google.com":
        raise ShopError("This is a Google Play page, not a file. It would need a Google account. "
                        "Use a link to the APK file, or choose the file.")
    did = drive_id(url)
    if not did:
        return _open(url)
    r = _open("https://drive.google.com/uc?export=download&id=" + did)
    if "text/html" not in (r.headers.get("Content-Type") or ""):
        return r
    page = r.read(500000).decode("utf-8", "replace")
    form = re.search(r'id="download-form"[^>]*action="([^"]+)"', page)
    action = html.unescape(form.group(1)) if form else ""
    if urllib.parse.urlparse(action).hostname != "drive.usercontent.google.com":
        raise ShopError("Google Drive did not give the file. Set its sharing to 'Anyone with the link'.")
    fields = {html.unescape(k): html.unescape(v) for k, v in
              re.findall(r'type="hidden" name="([^"]+)" value="([^"]*)"', page)}
    return _open(action + "?" + urllib.parse.urlencode(fields))


def fetch(source, folder, progress=lambda pct: None):
    """Return a local copy of `source`, which is a file path or a link."""
    source = source.strip().strip('"')
    if os.path.isfile(source):
        return source
    dest = os.path.join(folder, "app.apk")
    with open_link(source) as r, open(dest, "wb") as f:
        want = int(r.headers.get("Content-Length") or 0)
        got, last = 0, -1
        while True:
            block = r.read(1 << 20)
            if not block:
                break
            f.write(block)
            got += len(block)
            if got > MAX_BYTES:
                raise ShopError("The file is too big (over 1.9 GB).")
            if want and got * 100 // want != last:
                last = got * 100 // want
                progress(last)
    if want and got != want:
        raise ShopError("The download stopped in the middle. Try again.")
    return dest


def _tool(name):
    return os.path.join(os.path.dirname(engine.find_aapt2()), name)


def inspect(apk):
    """Check that `apk` is one complete, correctly signed Android app and read its details."""
    if not zipfile.is_zipfile(apk):
        raise ShopError("The link gave a web page or another kind of file, not an app (APK).")
    with zipfile.ZipFile(apk) as z:
        names = z.namelist()
    if "AndroidManifest.xml" not in names:
        if any(n.endswith(".apk") for n in names):
            raise ShopError("This is a bundle of several APKs (XAPK/APKM). The shop needs one single APK.")
        raise ShopError("This file is not an Android app.")
    out = subprocess.run([engine.find_aapt2(), "dump", "badging", apk], capture_output=True,
                         encoding="utf-8", errors="replace", creationflags=NOWINDOW).stdout
    if "isSplitRequired='true'" in out:
        raise ShopError("This is only one part of an app. The shop needs one full APK.")
    info = engine.badging(engine.find_aapt2(), apk)
    java = shutil.which("java")
    if not java:
        raise ShopError("Java was not found, so the app's signature could not be checked.")
    v = subprocess.run([java, "-jar", _tool(os.path.join("lib", "apksigner.jar")), "verify",
                        "--print-certs", apk], capture_output=True, encoding="utf-8",
                       errors="replace", creationflags=NOWINDOW)
    if v.returncode:
        raise ShopError("The app's signature is broken. Units would refuse to install it.")
    info["certs"] = set(re.findall(r"certificate SHA-256 digest: (\w+)", v.stdout))
    info["size"] = os.path.getsize(apk)
    info["sha256"] = engine.sha256_of(apk)
    info["badging"] = out
    return info


# ---------------------------------------------------------------- icons
def _square_png(data):
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        raise ShopError("The icon is not a picture I can read. Use a PNG or JPG.")
    im = im.convert("RGBA")
    side = max(im.size)
    box = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    box.paste(im, ((side - im.width) // 2, (side - im.height) // 2), im)
    return box.resize((192, 192), Image.LANCZOS)


def icon_from_source(source):
    source = source.strip().strip('"')
    if os.path.isfile(source):
        with open(source, "rb") as f:
            return _square_png(f.read())
    with open_link(source) as r:
        return _square_png(r.read(20 * 1024 * 1024))


def icon_from_apk(apk, badging):
    """The biggest launcher picture inside the APK, or None when it only has a drawn icon."""
    best = None
    with zipfile.ZipFile(apk) as z:
        have = set(z.namelist())
        named = re.findall(r"icon(?:-\d+)?[:=]'([^']+)'", badging)
        named += [n for n in have if re.search(r"/(ic_launcher|launch_icon)(_round)?\.(png|webp)$", n)]
        for n in named:
            if n in have and n.lower().endswith((".png", ".webp", ".jpg")):
                try:
                    im = _square_png(z.read(n))
                    width = Image.open(io.BytesIO(z.read(n))).width
                except Exception:
                    continue
                if best is None or width > best[0]:
                    best = (width, im)
    return best[1] if best else None


# ---------------------------------------------------------------- the list
def load():
    with open(engine.MANIFEST, encoding="utf-8") as f:
        return json.load(f)


def save(m):
    tmp = engine.MANIFEST + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(m, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, engine.MANIFEST)


def apps(m=None):
    return [a for a in (m or load())["apps"] if a.get("package") != SELF]


def _git(*args, **kw):
    return engine.run(["git"] + list(args), cwd=engine.REPO, **kw)


def pull():
    """Take changes made elsewhere before editing, so nobody's work is overwritten."""
    try:
        _git("fetch", "-q", "origin", "main")
        if _git("rev-list", "--count", "HEAD..origin/main") != "0":
            _git("merge", "--ff-only", "origin/main")
    except ShopError:
        raise ShopError("Could not get the newest shop list from the internet. Nothing was changed.")


def push_changes(message, files=()):
    """Commit what changed and send it. Safe to call again after a failed attempt."""
    files = ["manifest.json"] + list(files)
    if _git("status", "--porcelain", "--", *files):
        who = _git("log", "-1", "--format=%an%n%ae").split("\n")
        env = {"GIT_AUTHOR_NAME": who[0], "GIT_AUTHOR_EMAIL": who[1],
               "GIT_COMMITTER_NAME": who[0], "GIT_COMMITTER_EMAIL": who[1]}
        _git("add", "--", *files)
        _git("commit", "-m", message, "--", *files, env_extra=env)
    _git("-c", "credential.helper=", "-c", "credential.helper=!f() { echo username=%s; "
         "echo password=$GH_TOKEN; }; f" % engine.GH_OWNER,
         "push", "https://github.com/%s/%s.git" % (engine.GH_OWNER, engine.GH_REPO), "main",
         env_extra={"GH_TOKEN": engine.token()})
    for f in files:
        try:
            urllib.request.urlopen(engine.PURGE_URL.replace("manifest.json", f), timeout=20).read()
        except Exception:
            pass                    # only a cache: it refreshes by itself


def wait_live(seconds=45, sleep=time.sleep):
    """True once units are being given the new list."""
    want = load()
    for _ in range(max(1, seconds // 5)):
        try:
            with urllib.request.urlopen(engine.CDN_MANIFEST, timeout=15) as r:
                if json.loads(r.read().decode("utf-8")) == want:
                    return True
        except Exception:
            pass
        sleep(5)
    return False


def add_or_update(name, source="", icon="", category="", package=None,
                  log=print, progress=lambda pct: None, confirm=lambda question: True):
    """Add an app, replace its file, or only change its name/category/icon.

    `source` may be empty only when `package` is an app already in the shop.
    """
    name, source, icon, category = (s.strip() for s in (name, source, icon, category))
    if not name:
        raise ShopError("Write the app's name.")
    if not source and not package:
        raise ShopError("Paste a link to the app, or choose the APK file.")
    pull()
    with tempfile.TemporaryDirectory(prefix="shop_") as tmp:
        info, picture = None, icon_from_source(icon) if icon else None
        if source:
            log("Getting the app...")
            apk = fetch(source, tmp, progress)
            log("Checking the app...")
            info = inspect(apk)
            if info["package"] == SELF:
                raise ShopError("This is TARGET תמיכה itself. It is not published from here.")
            if package and info["package"] != package:
                raise ShopError("This file is a different app (%s). Use 'New app' for it." % info["package"])
            package = info["package"]
            log("Found: %s, version %s, %.1f MB" % (info["label"] or package, info["versionName"],
                                                    info["size"] / 1048576.0))
        old = next((a for a in load()["apps"] if a.get("package") == package), None)
        if old is None and info is None:
            raise ShopError("This app is no longer in the shop. Add it again with a link.")
        if info and old and (old.get("versionCode") or 0) > info["versionCode"]:
            if not confirm("The shop already has a NEWER version (%s). Replace it with the older %s?"
                           % (old.get("versionName"), info["versionName"])):
                raise ShopError("Cancelled. Nothing was changed.")
        if picture is None and info and not (old or {}).get("icon"):
            picture = icon_from_apk(apk, info["badging"])
            if picture is None:
                log("No picture found inside the app: it will show a plain icon. You can add one later.")
        url = (old or {}).get("url")
        if info and (old or {}).get("sha256") != info["sha256"]:
            log("Uploading (this can take a few minutes)...")
            url = engine.upload_asset(apk, package + ".apk")

        m = load()                  # nothing above touched the list: a failure so far changes nothing
        entry = next((a for a in m["apps"] if a.get("package") == package), None)
        if entry is None:
            entry = {"name": name, "url": url, "package": package}
            m["apps"].append(entry)
        entry["name"] = name
        if category:
            entry["category"] = category
        else:
            entry.pop("category", None)
        if info:
            entry.update(url=url, versionCode=info["versionCode"], size=info["size"], sha256=info["sha256"])
            for key in ("versionName", "minSdk"):
                if info[key]:
                    entry[key] = info[key]
                else:
                    entry.pop(key, None)
            entry.pop("store", None)
        files = []
        if picture is not None:
            # A new file name each time, so units never keep showing the old cached picture.
            files.append("icons/%s-%d.png" % (package, int(time.time())))
            picture.save(os.path.join(engine.REPO, files[0]))
            entry["icon"] = files[0]
        save(m)
    log("Putting it in the shop...")
    push_changes("%s %s in the shop" % ("Update" if old else "Add", package), files)
    return entry


def remove(package, log=print):
    if package == SELF:
        raise ShopError("The support app itself cannot be removed.")
    pull()
    m = load()
    left = [a for a in m["apps"] if a.get("package") != package]
    if len(left) == len(m["apps"]):
        raise ShopError("This app is not in the shop.")
    m["apps"] = left
    save(m)
    log("Removing it from the shop...")
    push_changes("Remove %s from the shop" % package)
