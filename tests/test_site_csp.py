"""Content-Security-Policy on every page of the public Biruni site (secure/csp.py).

Builds the site into a temporary folder with scripts/build_bridge_page.py, adds paper/ when present,
runs csp.apply_site(), checks every HTML file statically (meta order, hashes, directives, frame-src),
tests add_csp() error cases and idempotency, and loads every offline page in Chromium (QtWebEngine)
to verify no CSP violations occur and an injected Drive iframe + inline script are blocked.

Run:  engine\\bin\\python-qgis.bat tests\\test_site_csp.py
"""
import base64
from functools import partial
import hashlib
import json
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from biruni.field_photos import bridge  # noqa: E402
from biruni.secure import csp  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


# ---- build site into temp folder -----------------------------------------------------------------------------------
WORK = tempfile.mkdtemp(prefix="biruni-csp-")
TMP = os.path.join(WORK, "site")
PYTHON = sys.executable

proc = subprocess.run(
    [PYTHON, os.path.join(ROOT, "scripts", "build_bridge_page.py"), TMP],
    cwd=ROOT,
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
    timeout=120,
)
check(proc.returncode == 0, f"build_bridge_page.py builds the site (exit {proc.returncode})")
if proc.returncode != 0:
    print(proc.stdout[-1500:])
    print(proc.stderr[-1500:])

paper_src = os.path.join(ROOT, "build", "bridge-page", "paper")
has_paper = os.path.isdir(paper_src)
if has_paper:
    shutil.copytree(paper_src, os.path.join(TMP, "paper"), dirs_exist_ok=True)
for name in ("index.html", "privacy.html"):
    dst = os.path.join(TMP, name)
    if not os.path.isfile(dst):
        shutil.copy2(os.path.join(ROOT, "docs", "site", name), dst)

rewritten = csp.apply_site(TMP)
check(len(rewritten) >= 10, f"csp.apply_site() rewrote {len(rewritten)} HTML files")

# the visitors map and the statistics page read /api/*.json: a fixture of what the Worker publishes stands in for it
API_DIR = os.path.join(TMP, "api")
os.makedirs(API_DIR, exist_ok=True)
with open(os.path.join(API_DIR, "visitors.json"), "w", encoding="utf-8", newline="\n") as f:
    f.write(json.dumps({"updated": "2026-12-06T10:15:00Z", "k": 5, "periods": {
        "d30": {"total": 60, "countries": [["EG", 40], ["FR", 15], ["ZZ", 5]],
                "cities": [["Cairo", "EG", 30.0, 31.2, 30], ["Paris", "FR", 48.9, 2.4, 9]]},
        "all": {"total": 90, "countries": [["EG", 60], ["FR", 25], ["ZZ", 5]],
                "cities": [["Cairo", "EG", 30.0, 31.2, 45], ["Paris", "FR", 48.9, 2.4, 15]]}}}))
with open(os.path.join(API_DIR, "installs.json"), "w", encoding="utf-8", newline="\n") as f:
    f.write(json.dumps({"updated": "2026-12-06T10:15:00Z",
                        "daily": [{"day": "2026-12-05", "total": 4, "versions": {"0.3.0": 4}, "countries": {"EG": 3, "FR": 1}},
                                  {"day": "2026-12-06", "total": 5, "versions": {"0.3.0": 4, "0.3.1": 1}, "countries": {"EG": 5}}],
                        "monthly": [{"month": "2026-12", "total": 7, "versions": {"0.3.0": 6, "0.3.1": 1}, "countries": {"EG": 6, "FR": 1}}]}))

PHOTOS = TMP + "-photos"
HELPER_DIR = TMP + "-drive-helper"
rewritten_photos = csp.apply_site(PHOTOS, csp.photos_policies(), keep=("p/index.html",))
check(len(rewritten_photos) == 4, f"csp.apply_site(photos) rewrote {len(rewritten_photos)} HTML files")


# ---- static checks -------------------------------------------------------------------------------------------------
class _PageAudit(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=False)
        self.html = html
        self.starts = [0]
        pos = 0
        while True:
            idx = html.find("\n", pos)
            if idx < 0:
                break
            pos = idx + 1
            self.starts.append(pos)
        self.csp_metas = []
        self.first_resource_pos = None
        self.script_hashes = []
        self.style_hashes = []
        self._open = None

    def _off(self):
        line, col = self.getpos()
        return self.starts[line - 1] + col

    def _inspect(self, tag, attrs):
        t = tag.lower()
        amap = {k.lower(): v for k, v in attrs}
        if t in ("script", "style", "link") and self.first_resource_pos is None:
            self.first_resource_pos = self._off()
        if t == "meta" and (amap.get("http-equiv") or "").strip().lower() == "content-security-policy":
            self.csp_metas.append((self._off(), amap.get("content") or ""))
        return amap

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        amap = self._inspect(t, attrs)
        if t == "script" and "src" not in amap:
            self._open = ("script", self._off() + len(self.get_starttag_text() or ""))
        elif t == "style":
            self._open = ("style", self._off() + len(self.get_starttag_text() or ""))

    def handle_startendtag(self, tag, attrs):
        self._inspect(tag.lower(), attrs)

    def handle_endtag(self, tag):
        t = tag.lower()
        if self._open and self._open[0] == t:
            body = self.html[self._open[1]:self._off()]
            h = "'sha256-" + base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode("ascii") + "'"
            if t == "script":
                self.script_hashes.append(h)
            else:
                self.style_hashes.append(h)
            self._open = None


BAD_SCRIPT_TOKENS = {"'unsafe-inline'", "'unsafe-eval'", "'unsafe-hashes'", "*", "https:", "data:", "blob:"}

def audit_folder(folder, label, drive_frame_rel=None):
    html_files = []
    for root, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        for name in sorted(names):
            if name.lower().endswith(".html"):
                html_files.append(os.path.join(root, name))

    for path in html_files:
        rel = os.path.relpath(path, folder).replace(os.sep, "/")
        with open(path, "r", encoding="utf-8", newline="") as f:
            html = f.read()
        audit = _PageAudit(html)
        audit.feed(html)
        audit.close()

        one_meta = len(audit.csp_metas) == 1
        before_res = (one_meta and (audit.first_resource_pos is None
                                    or audit.csp_metas[0][0] < audit.first_resource_pos))
        check(one_meta and before_res, f"{label} {rel}: exactly one CSP meta before any <script>, <style> or <link>")

        policy = audit.csp_metas[0][1] if one_meta else ""
        directives = [d.strip() for d in policy.split(";") if d.strip()]
        dmap = {}
        for d in directives:
            parts = d.split()
            dmap[parts[0].lower()] = parts[1:]

        check(
            dmap.get("default-src") == ["'none'"]
            and dmap.get("base-uri") == ["'none'"]
            and dmap.get("form-action") == ["'none'"],
            f"{label} {rel}: default-src 'none', base-uri 'none', form-action 'none'",
        )

        script_tokens = dmap.get("script-src", [])
        check(
            not any(tok in BAD_SCRIPT_TOKENS for tok in script_tokens),
            f"{label} {rel}: script-src has no unsafe or wildcard tokens",
        )

        style_tokens = dmap.get("style-src", [])
        hashes_ok = (all(h in script_tokens for h in audit.script_hashes)
                     and all(h in style_tokens for h in audit.style_hashes))
        check(
            hashes_ok,
            f"{label} {rel}: all inline script ({len(audit.script_hashes)}) "
            f"and style ({len(audit.style_hashes)}) hashes in policy",
        )

        frame_tokens = dmap.get("frame-src", [])
        if rel != drive_frame_rel:
            check(
                frame_tokens in (["'none'"], ["'self'"]) and not any("drive.biruni-gis.com" in t for t in frame_tokens),
                f"{label} {rel}: frame-src is 'none' or 'self' without drive.biruni-gis.com ({frame_tokens})",
            )
        else:
            check(
                any("drive.biruni-gis.com" in t for t in frame_tokens),
                f"{label} {rel}: keeps drive.biruni-gis.com in frame-src",
            )
            check(
                dmap.get("manifest-src") == ["'self'"],
                f"{label} {rel}: has manifest-src 'self'",
            )


audit_folder(TMP, "site")
audit_folder(PHOTOS, "photos", drive_frame_rel="p/index.html")


def read_text(path):
    with open(path, "r", encoding="utf-8", newline="") as f:
        return f.read()


# the visitors map and the statistics page (policies, not the exact markup: the page may be redesigned)
_pol = csp.site_policies()
check("'self'" in _pol["index.html"]["script"] and "'self'" in _pol["index.html"]["style"]
      and _pol["index.html"]["connect"] == ("'self'",), "site_policies(): index.html lets its own script and style files load and connect to itself only")
check("stats/index.html" in _pol and "'self'" in _pol["stats/index.html"]["connect"] and _pol["stats/index.html"]["img"] == ("'self'",)
      and not _pol["stats/index.html"].get("style_attr"), "site_policies(): stats/index.html has its own entry (img 'self', connect 'self', no style attributes)")
check(os.path.isfile(os.path.join(TMP, "stats", "index.html")), "the built site has stats/index.html")
_home = read_text(os.path.join(TMP, "index.html"))
_meta = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)"', _home).group(1)
_dm = {d.split()[0]: d.split()[1:] for d in _meta.split("; ")}
check("'self'" in _dm["script-src"] and "'self'" in _dm["style-src"] and _dm.get("connect-src") == ["'self'"]
      and "'unsafe-inline'" not in _meta and "style-src-attr" not in _meta,
      f"home page policy: script/style 'self', connect 'self', still no unsafe-inline and no style attributes ({_meta[:160]}...)")
check(re.search(r'<section[^>]*id="visitors"', _home) is not None, "the built home page has the visitors section")
_stats_meta = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)"', read_text(os.path.join(TMP, "stats", "index.html"))).group(1)
check("connect-src 'self'" in _stats_meta and "api.github.com" not in _stats_meta
      and "noindex" in read_text(os.path.join(TMP, "stats", "index.html")),
      "stats page policy connects to itself only (no api.github.com), and is noindex")

check(
    read_text(os.path.join(TMP, "_headers")) == (
        "/*\n"
        "  Content-Security-Policy: frame-ancestors 'self'\n"
        "  X-Content-Type-Options: nosniff\n"
        "  Strict-Transport-Security: max-age=15552000\n"
    ),
    "main site _headers sets frame-ancestors 'self', nosniff and HSTS (six months)",
)
_ph = read_text(os.path.join(PHOTOS, "_headers"))
check(
    _ph.startswith(
        "/*\n"
        "  Content-Security-Policy: frame-ancestors 'none'\n"
        "  X-Content-Type-Options: nosniff\n"
        "  Referrer-Policy: no-referrer\n"
        "  Strict-Transport-Security: max-age=15552000\n"
        "  Permissions-Policy: camera=(self), geolocation=(self), microphone=()\n"
        "\n")
    and "/p/sw.js\n  Cache-Control: no-cache\n" in _ph
    and _ph.endswith(
        "/p/scan.js\n"
        "  Content-Security-Policy: default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'none'\n"
        "  Content-Type: text/javascript\n"),
    "photos site _headers: frame-ancestors 'none', nosniff, no-referrer, HSTS, Permissions-Policy, sw.js no-cache, the barcode worker's own CSP",
)
_pm = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)"', read_text(os.path.join(PHOTOS, "p", "index.html")))
check(_pm is not None and "require-trusted-types-for 'script'" in _pm.group(1) and "trusted-types biruni" in _pm.group(1),
      "the phone page's policy asks for Trusted Types (one policy: biruni)")
# the photo log's map background: pictures may come from the page itself, blob: (the photos) and OpenStreetMap's tile server only
_img = re.search(r"(?:^|; )img-src ([^;]+)", _pm.group(1)) if _pm else None
check(_img is not None and _img.group(1) == "'self' blob: https://tile.openstreetmap.org",
      "the phone page's img-src is 'self', blob: and the OpenStreetMap tile host only (the photo log's map) -> %s" % (_img and _img.group(1)))
check(_pm is not None and "default-src 'none'" in _pm.group(1) and "connect-src" in _pm.group(1)
      and "tile.openstreetmap.org" not in re.sub(r"(?:^|; )img-src [^;]+", "", _pm.group(1)),
      "the tile host appears in img-src only: it can neither be connected to nor framed nor load scripts")
_pg = read_text(os.path.join(PHOTOS, "p", "index.html"))
check('<meta name="referrer" content="no-referrer">' in _pg and "referrerPolicy='strict-origin'" in _pg,
      "the page keeps its no-referrer policy and each map tile asks for strict-origin on its own (OpenStreetMap needs a Referer)")
check(_pg.count("id=\"dayScreen\"") == 1 and "style=\"" not in _pg.split("<body>", 1)[1].split("<script>", 1)[0],
      "the photo log's screen is in the published page once, and the page's markup has no style attributes (the policy forbids them)")
_sw = read_text(os.path.join(PHOTOS, "p", "sw.js"))
_idx = open(os.path.join(PHOTOS, "p", "index.html"), "rb").read()
import hashlib as _hl  # noqa: E402
_bid = _hl.sha256(_idx).hexdigest()[:12]
check(f"const C='biruni-p-{_bid}';" in _sw and "k.startsWith('biruni-p-')&&k!==C" in _sw
      and "ignoreSearch:nav" in _sw and "@BUILD@" not in _sw,
      "the offline worker has one cache per release (named by the page's hash), drops the older ones, and ignores the query only for pages")
check(all(n in _sw for n in ("'index.html'", "'scan.js'", "'zxing_reader.wasm'", "'manifest.webmanifest'", "'icon.png'", "'icon-512.png'"))
      and "/p/drive/" not in _sw,
      "the offline worker keeps only the page and its own files (an allow-list), never the Drive return page")
check(("/p/\n  Content-Security-Policy: " + _pm.group(1) + "\n") in _ph if len(_pm.group(1)) < 2000 else "/p/\n  Content-Security-Policy" not in _ph,
      "the page's own policy is also a header when it fits a header line (%d chars)" % len(_pm.group(1)))
check(
    read_text(os.path.join(HELPER_DIR, "_headers")) == (
        "/*\n"
        "  Content-Security-Policy: frame-ancestors https://photos.biruni-gis.com\n"
        "  X-Content-Type-Options: nosniff\n"
        "  Strict-Transport-Security: max-age=15552000\n"
        "/desktop/*\n"
        "  Content-Security-Policy: frame-ancestors 'none'\n"
    ),
    "drive helper _headers sets frame-ancestors https://photos.biruni-gis.com and nosniff; nobody may frame the computer sign-in page",
)


# ---- unit checks ---------------------------------------------------------------------------------------------------
BASE_HTML = (
    '<!doctype html><html><head><meta charset="utf-8"><style>body{margin:0}</style></head>'
    "<body><script>1+1</script></body></html>"
)


def raises_value_error(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


check(
    raises_value_error(lambda: csp.add_csp(BASE_HTML.replace("<body>", '<body onclick="alert(1)">'))),
    "add_csp raises on onclick= attribute",
)
check(
    raises_value_error(
        lambda: csp.add_csp(BASE_HTML.replace("</head>", '<script src="https://evil.invalid/x.js"></script></head>'))
    ),
    "add_csp raises on unknown external script",
)
check(
    raises_value_error(lambda: csp.add_csp(BASE_HTML.replace("<head>", "<head>\r\n"))),
    "add_csp raises on CR (\\r)",
)
once = csp.add_csp(BASE_HTML)
twice = csp.add_csp(once)
check(once == twice, "add_csp is idempotent (running twice gives the same result)")

old_relays, old_ntfy, old_mqtt, old_own = bridge.RELAYS, bridge.NTFY, bridge.MQTT, bridge.OWN
try:
    bridge.RELAYS = ("wss://relay.example.test/nostr",)
    bridge.NTFY = "https://ntfy.example.test/topic"
    bridge.MQTT = ()
    bridge.OWN = ""
    pol = csp.site_policies()
    check(
        pol["s/index.html"]["connect"]
        == ("wss://relay.example.test", "https://ntfy.example.test", "wss://ntfy.example.test"),
        "site_policies() reflects bridge.RELAYS and bridge.NTFY at call time",
    )
finally:
    bridge.RELAYS, bridge.NTFY, bridge.MQTT, bridge.OWN = old_relays, old_ntfy, old_mqtt, old_own


# ---- dynamic checks in offscreen Chromium --------------------------------------------------------------------------
from PyQt6.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
from PyQt6.QtGui import QGuiApplication  # noqa: E402
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile  # noqa: E402

app = QGuiApplication(sys.argv[:1])


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=TMP))
threading.Thread(target=srv.serve_forever, daemon=True).start()
PORT = srv.server_address[1]
BASE_URL = f"http://127.0.0.1:{PORT}"

srv_photos = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=PHOTOS))
threading.Thread(target=srv_photos.serve_forever, daemon=True).start()
PHOTOS_URL = f"http://127.0.0.1:{srv_photos.server_address[1]}"


def wait(cond, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


class CspPage(QWebEnginePage):
    def __init__(self, profile):
        super().__init__(profile)
        self.console = []

    def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802
        self.console.append(message)


class MovedPage(CspPage):
    def __init__(self, profile):
        super().__init__(profile)
        self.blocked = []

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):  # noqa: N802
        if url.host() != "127.0.0.1":
            self.blocked.append(url.toString())
            return False
        return True


def run_js(page, expr):
    box = {}
    page.runJavaScript(expr, lambda v: box.update(v=v))
    wait(lambda: "v" in box, 10)
    return box.get("v")


profile = QWebEngineProfile.defaultProfile()
routes = [(BASE_URL, r, "site") for r in ("/", "/v/", "/s/", "/d/", "/portal/", "/privacy.html", "/stats/")]
if has_paper:
    routes.append((BASE_URL, "/paper/", "site"))
routes.extend((PHOTOS_URL, r, "photos") for r in ("/", "/p/", "/r/", "/p/drive/",
                                                  "/p/drive/#access_token=ya29.x-y&expires_in=3599&state=" + "a" * 32))

print("NOTE skipping /m/ in dynamic check (needs internet)", flush=True)

for base, route, label in routes:
    pg = CspPage(profile)
    loaded = {"ok": False}
    pg.loadFinished.connect(lambda ok, d=loaded: d.update(ok=ok))
    pg.load(QUrl(base + route))
    wait(lambda d=loaded: d["ok"], 15)
    wait(lambda: False, 3.0)

    csp_msgs = [m for m in pg.console if re.search(r"Content Security Policy", m)]
    check(not csp_msgs, f"dynamic {label} {route}: no Content Security Policy console errors ({csp_msgs[:2]})")

    run_js(
        pg,
        "document.body.insertAdjacentHTML('beforeend','<iframe src=\"https://drive.biruni-gis.com/link/\"></iframe>');"
        "var s=document.createElement('script');s.textContent='window._inj=1';document.body.appendChild(s);1",
    )
    wait(lambda: False, 0.3)
    check(
        run_js(pg, "typeof window._inj") == "undefined",
        f"dynamic {label} {route}: injected inline script blocked (window._inj undefined)",
    )
    if label == "site" and route == "/":
        info = run_js(pg, "var v=document.getElementById('visitors');"
                          "JSON.stringify({shown: !!v && !v.hidden, dots: document.querySelectorAll('#visitors .vm-dots circle').length,"
                          "sum: (document.querySelector('#visitors .vm-sum')||{}).textContent||''})")
        info = json.loads(info) if info else {}
        check(info.get("shown") and info.get("dots") == 4 and "60" in info.get("sum", ""),
              f"dynamic site /: the visitors map shows from the fixture with its dots and no CSP error ({info})")
        run_js(pg, "var b=document.querySelector('#visitors .vm-tab[data-p=all]'); if(b) b.click(); 1")
        wait(lambda: False, 0.3)
        check("90" in (run_js(pg, "document.querySelector('#visitors .vm-sum').textContent") or ""),
              "dynamic site /: the all-time tab re-draws without CSP errors")
    if label == "site" and route == "/stats/":
        rows = run_js(pg, "document.querySelectorAll('#out table tr').length")
        bars = run_js(pg, "document.querySelectorAll('#out svg.bars rect').length")
        check((rows or 0) > 5 and bars == 2, f"dynamic site /stats/: tables ({rows}) and bars ({bars}) built from the fixture")
    if label == "photos" and route == "/p/":
        p5_dom_ok = run_js(pg, "!!document.getElementById('consSheet') && !!document.getElementById('trkPill') && typeof plTake==='function'")
        check(p5_dom_ok is True, "dynamic photos /p/: P5 consent sheet, trkPill and plTake present with zero CSP errors")
    if label == "photos" and route.startswith("/p/drive/"):
        got = json.loads(run_js(pg, "JSON.stringify({href:document.getElementById('back').getAttribute('href'),"
                                    "shown:!document.getElementById('back').classList.contains('hide'),"
                                    "hash:location.hash,msg:document.getElementById('m').textContent})") or "{}")
        if "#" in route:
            href = got.get("href", "")
            check(got.get("shown") and href.startswith("intent://photos.biruni-gis.com/p/drive/?access_token=ya29.x-y&")
                  and "state=" + "a" * 32 in href and "package=com.biruni_gis.field" in href and got.get("hash") == "",
                  f"dynamic photos /p/drive/ with an answer: a Return to Biruni intent link, address wiped ({got})")
        else:
            check(not got.get("shown") and got.get("msg"), f"dynamic photos /p/drive/ alone: only the explanation ({got})")
    pg.deleteLater()

for src_path, want_target in (
    ("/p/#k=abc&i=xyz", "https://photos.biruni-gis.com/p/#k=abc&i=xyz"),
    ("/r/#u=1", "https://photos.biruni-gis.com/r/#u=1"),
):
    mpg = MovedPage(profile)
    mpg.load(QUrl(BASE_URL + src_path))
    wait(lambda p=mpg: bool(p.blocked), 10)
    wait(lambda: False, 0.2)
    csp_msgs = [m for m in mpg.console if re.search(r"Content Security Policy", m)]
    check(
        mpg.blocked == [want_target] and not csp_msgs,
        f"moved {src_path} forwards to {want_target} without CSP errors (got {mpg.blocked})",
    )
    mpg.deleteLater()

srv.shutdown()
srv_photos.shutdown()
shutil.rmtree(WORK, ignore_errors=True)

print(f"\n{'FAILED ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
sys.exit(1 if failures else 0)
