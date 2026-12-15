"""Publish My Map through Google Drive, against a fake Google on this PC (never the real one).

The publisher's side: the sign-in (PKCE, state, no secret), upload in pieces, sharing, old versions deleted, pause,
removal, full storage, an organisation that forbids links, a lost sign-in, the limits of the window.
The reader's side, in a browser: one question and one download, the saved copy, a newer version and what changed in
it, a network that Google refuses, the limits, and copies erased when the map is paused.

Run:  engine\\bin\\python-qgis.bat tests\\test_pubmap_drive.py
"""
import base64
import functools
import hashlib
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


# ---- the reader's browser, in a process of its own ------------------------------------------------------------------
def page_main(base, fake, frag, good, out_json):
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = ("--no-sandbox --use-gl=angle --use-angle=swiftshader "
                                                  "--enable-unsafe-swiftshader --ignore-gpu-blocklist")
    from PyQt6.QtCore import QEventLoop, QTimer, QUrl
    from PyQt6.QtWebEngineCore import QWebEnginePage
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    from PyQt6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    res, logs = {}, []

    class Page(QWebEnginePage):
        def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802
            logs.append(message)

    view = QWebEngineView()
    pg = Page(view)
    view.setPage(pg)
    view.resize(420, 800)
    view.show()

    def ctl(what):
        return json.loads(urllib.request.urlopen(fake + "/ctl?do=" + what, timeout=60).read())

    def pump(secs):
        loop = QEventLoop()
        QTimer.singleShot(int(secs * 1000), loop.quit)
        loop.exec()

    def js(expr):
        box = {}
        pg.runJavaScript(expr, 0, lambda v: box.setdefault("v", v))
        t = time.time()
        while "v" not in box and time.time() - t < 20:
            app.processEvents()
            time.sleep(0.01)
        return box.get("v")

    def wait(expr, secs=30):
        t = time.time()
        while time.time() - t < secs:
            if js(expr):
                return True
            pump(0.1)
        return False

    def go(f=frag):
        pg.load(QUrl("about:blank"))
        pump(0.3)
        pg.load(QUrl(base + "#" + f))
        pump(0.3)

    shown = "!!document.getElementById('view') && !document.getElementById('view').hidden && !!window.ready"
    card = "!!document.getElementById('start') && !document.getElementById('start').hidden && document.getElementById('spin').hidden && document.getElementById('sText').textContent.length>5"
    txt = "document.getElementById('sText').textContent"
    note = "document.getElementById('note').textContent"
    panel = "if(document.getElementById('panel').hidden)document.getElementById('bPanel').click()"

    def button(text):
        return js("(()=>{const b=[...document.querySelectorAll('#panel button,#note button,#start button')].find(x=>x.textContent.includes(%s));if(b)b.click();return !!b})()"
                  % json.dumps(text))

    def forget(idb=True):
        js("localStorage.clear()")
        if idb:
            js("indexedDB.deleteDatabase('biruni-maps')")
        pg.load(QUrl("about:blank"))
        pump(0.5)

    def kept():
        js("window.__n=-1;(()=>{const r=indexedDB.open('biruni-maps',1);r.onupgradeneeded=()=>r.result.createObjectStore('maps',{keyPath:'slot'});"
           "r.onsuccess=()=>{const q=r.result.transaction('maps').objectStore('maps').count();q.onsuccess=()=>{window.__n=q.result;r.result.close()}}})()")
        wait("window.__n>=0", 5)
        return js("window.__n")

    ctl("reset")
    go()
    res["first"] = wait(shown)
    res["first_calls"] = ctl("calls")
    res["first_note"] = js(note)
    res["kept"] = kept()
    ctl("reset")
    go()
    res["second"] = wait(shown)
    pump(0.5)
    res["second_calls"] = ctl("calls")

    # a newer version: offered, shown on a tap, with what changed
    ctl("v2")
    js(panel)
    res["check"] = button("Check for a newer version")
    res["offer"] = wait(note + ".includes('newer version')")
    res["still_old"] = js("document.getElementById('title').textContent")
    button("Show it")
    res["swap"] = wait("document.getElementById('title').textContent==='Plots v2'")
    res["changes_note"] = js(note)
    button("See what changed")
    res["changes"] = js("document.getElementById('pBody').innerText")
    js("[...document.querySelectorAll('.hit')].find(x=>x.innerText.includes('Changed')).click()")
    res["change_details"] = js("document.getElementById('pBody').innerText")
    ctl("reset")
    go()
    wait(shown)
    res["v2_again"] = js("document.getElementById('title').textContent")
    # a newer version that waits while the page is closed
    ctl("v3")
    js(panel)
    button("Check for a newer version")
    wait(note + ".includes('newer version')")
    go()
    res["waited"] = wait("document.getElementById('title').textContent==='Plots v3'")
    res["waited_note"] = js(note)
    # the host brings back an old version
    ctl("old")
    js(panel)
    button("Check for a newer version")
    pump(1.5)
    res["old_back"] = [js("document.getElementById('title').textContent"), js(note)]
    ctl("v3")

    # Google refuses this network
    forget()
    ctl("reset")
    ctl("block")
    go()
    wait(card)
    res["block"] = js(txt)
    res["block_dl"] = js("document.getElementById('dl').hidden?'':document.getElementById('dl').href")
    res["block_calls"] = ctl("calls")
    go()
    wait(card)
    res["block_reload_calls"] = ctl("calls")
    js("document.getElementById('again').click()")
    pump(0.2)
    wait(card)
    res["block_again_calls"] = ctl("calls")
    ctl("open")
    js("document.getElementById('again').click()")
    res["unblocked"] = wait(shown)

    # three failures a day for one map, then only by hand
    forget()
    ctl("block")
    ctl("reset")
    for _ in range(5):
        go()
        wait(card)
        js("localStorage.removeItem('biruni-block')")
    res["limit"] = js(txt)
    res["limit_calls"] = ctl("calls")
    ctl("open")

    forget()
    ctl("reset")
    ctl("busy")
    go()
    res["busy"] = wait(shown)
    res["busy_calls"] = ctl("calls")

    # paused: the page says so and the copy is erased
    res["kept_before"] = kept()
    ctl("pause")
    js(panel)
    button("Check for a newer version")
    res["gone"] = wait(card) and js(txt)
    res["gone_kept"] = kept()
    res["gone_title"] = js("document.title")
    ctl("resume")
    js("document.getElementById('again').click()")
    res["resumed"] = wait(shown)
    # reported maps are refused before Google is asked
    ctl("reset")
    ctl("report")
    js("localStorage.clear()")
    go()
    wait(shown)
    js(panel)
    button("Check for a newer version")
    res["reported"] = wait(card) and js(txt)
    res["reported_calls"] = ctl("calls")
    res["reported_kept"] = kept()
    ctl("off")
    go()
    wait(card)
    res["off"] = js(txt)
    res["logs"] = [x for x in logs if "olicy" in x and "CORS" not in x][:10]
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)
    os._exit(0)


if len(sys.argv) > 1 and sys.argv[1] == "--page":
    page_main(*sys.argv[2:])


# ---- the fake Google --------------------------------------------------------------------------------------------------
class G:
    files, perms, revs, codes, sessions = {}, {}, {}, {}, {}
    calls, trouble, refresh, access, n = [], [], {"good"}, set(), 0
    mode, ctl, max_piece, forms = "", {}, 0, []
    keep_revs = False


def err(code, reason):
    return code, {"error": {"code": code, "message": reason, "errors": [{"reason": reason}]}}


class Google(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except ConnectionError:                  # the browser closed the line
            self.close_connection = True

    def log_message(self, *a):
        pass

    def out(self, code, obj=None, raw=None, headers=(), cors=True, kind="application/json"):
        data = raw if raw is not None else b"" if obj is None else json.dumps(obj).encode()
        self.send_response(code)
        if cors:
            self.send_header("Access-Control-Allow-Origin", "*")
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(data))), *headers):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def handle_any(self):
        u = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        p, m = u.path, self.command
        if p == "/ctl":
            return self.out(200, G.ctl[q["do"]]())
        if p == "/auth":
            G.forms.append(q)
            G.n += 1
            code = f"code{G.n}"
            G.codes[code] = q
            back = {"error": "access_denied"} if G.mode == "deny" else {"code": code}
            return self.out(302, headers=[("Location", q["redirect_uri"] + "/?" + urllib.parse.urlencode(dict(back, state=q["state"])))])
        if p in ("/token", "/revoke"):
            f = dict(urllib.parse.parse_qsl(body.decode()))
            G.forms.append(f)
            if p == "/revoke":
                G.refresh.discard(f["token"])
                return self.out(200, {})
            if f["grant_type"] == "authorization_code":
                a = G.codes.pop(f["code"], None)
                want = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).rstrip(b"=").decode()
                if not a or a["code_challenge"] != want or a["redirect_uri"] != f["redirect_uri"]:
                    return self.out(400, {"error": "invalid_grant"})
                G.refresh.add("good")
            elif f["refresh_token"] not in G.refresh:
                return self.out(400, {"error": "invalid_grant"})
            G.n += 1
            G.access.add(f"tok{G.n}")
            return self.out(200, {"access_token": f"tok{G.n}", "expires_in": 3599, "refresh_token": "good",
                                  "scope": "openid" if G.mode == "noscope" else "https://www.googleapis.com/auth/drive.file"})
        if "key" in q:
            return self.public(p, q)
        if self.headers.get("Authorization", "")[7:] not in G.access:
            return self.out(*err(401, "authError"))
        G.calls.append((m, p))
        if G.trouble and G.trouble[0][0](m, p):
            return self.out(*G.trouble.pop(0)[1])
        if p == "/drive/v3/about":
            return self.out(200, {"user": {"emailAddress": "office@example.com"}})
        if p == "/session":
            return self.piece(q["s"], body)
        parts = p.replace("/upload", "").split("/")[4:]
        fid = parts[0] if parts else ""
        if fid and fid not in G.files:
            return self.out(*err(404, "notFound"))
        if p.startswith("/upload"):
            meta = json.loads(body)
            G.n += 1
            G.sessions[str(G.n)] = {"fid": fid, "meta": meta, "data": b""}
            return self.out(200, headers=[("Location", f"http://{self.headers['Host']}/session?s={G.n}")])
        if len(parts) == 1 and m == "DELETE":
            del G.files[fid]
            return self.out(204)
        if parts[1] == "permissions":
            if m == "GET":
                return self.out(200, {"permissions": [{"id": "me", "type": "user"}] + [{"id": x, "type": "anyone"} for x in G.perms.get(fid, [])]})
            if m == "POST":
                if G.mode == "org":
                    return self.out(*err(403, "publishOutNotPermitted"))
                G.forms.append(json.loads(body))
                G.perms[fid] = ["anyoneWithLink"]
                return self.out(200, {"id": "anyoneWithLink"})
            G.perms[fid].remove(parts[2])
            return self.out(204)
        if parts[1] == "revisions":
            if m == "GET":
                return self.out(200, {"revisions": [{"id": r} for r in G.revs[fid]]})
            if G.keep_revs or len(G.revs[fid]) == 1:
                return self.out(*err(403, "cannotDelete"))
            G.revs[fid].remove(parts[2])
            return self.out(204)
        self.out(500, {})

    def piece(self, sid, body):
        s = G.sessions[sid]
        rng, total = self.headers["Content-Range"][6:].split("/")
        assert int(rng.split("-")[0]) == len(s["data"])
        G.max_piece = max(G.max_piece, len(body))
        s["data"] += body
        if len(s["data"]) < int(total):
            return self.out(308, headers=[("Range", f"bytes=0-{len(s['data']) - 1}")])
        G.n += 1
        fid, rev = s["fid"] or f"file-{G.n:08d}-abc", f"rev{G.n}"
        old = G.files.get(fid, {})
        G.files[fid] = {**old, **s["meta"], "data": s["data"], "rev": rev}
        G.revs.setdefault(fid, []).append(rev)
        self.out(200, {"id": fid, "headRevisionId": rev})

    def public(self, p, q):
        """What a reader with the browser key gets."""
        fid = p.rsplit("/", 1)[1]
        kind = "media" if q.get("alt") == "media" else "meta"
        G.calls.append((kind, self.headers.get("Referer") or ""))
        f = G.files.get(fid)
        if kind == "media" and G.mode == "block":
            return self.out(403, raw=b"<html>We're sorry... automated queries</html>", cors=False, kind="text/html")
        if G.mode == "busy" and len(G.calls) < 3:
            return self.out(*err(503, "backendError"))
        if q["key"] != "browserkey" or not f or not G.perms.get(fid):
            return self.out(*err(404, "notFound"))
        if kind == "media":
            return self.out(200, raw=f["data"], kind="application/octet-stream")
        self.out(200, {"headRevisionId": f["rev"], "size": str(len(f["data"])), "trashed": bool(f.get("trashed")),
                       "webContentLink": f"https://drive.google.com/uc?id={fid}&export=download"})

    do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = handle_any


gs = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Google)
threading.Thread(target=gs.serve_forever, daemon=True).start()
FAKE = f"http://127.0.0.1:{gs.server_port}"
os.environ.update(BIRUNI_PUBMAP_CLIENT="test-client", BIRUNI_PUBMAP_API=FAKE, BIRUNI_PUBMAP_AUTH=FAKE + "/auth", BIRUNI_PUBMAP_OAUTH=FAKE)

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsSettings,  # noqa: E402
                       QgsVectorLayer)
from qgis.PyQt.QtCore import QSettings, Qt  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = root = tempfile.mkdtemp(prefix="pubmap_drive_")
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, root)      # never the user's own settings
app = QgsApplication([], True)
app.initQgis()
app.setOrganizationName("BiruniTest")
app.setApplicationName("pubmapdrive")
check(root.replace("\\", "/").lower() in QgsSettings().fileName().replace("\\", "/").lower(), "settings of the test only")
from biruni import i18n  # noqa: E402
from biruni.mapservice import core as ms  # noqa: E402
from biruni.pubmap import dialog, gdrive, maps, pack, page  # noqa: E402

ms._TEST_SEED.append(b"\x05" * 32)
gdrive.RETRY = (0.01, 0.01)
lyr = QgsVectorLayer("Polygon?crs=EPSG:4326&field=plot:string&field=status:string&field=owner_name:string", "Plots", "memory")


def square(i, w=0.0008):
    x = 31 + i / 1000
    return QgsGeometry.fromWkt(f"POLYGON(({x} 30,{x + w} 30,{x + w} 30.0008,{x} 30.0008,{x} 30))")


for i in range(20):
    f = QgsFeature(lyr.fields())
    f.setGeometry(square(i))
    f.setAttributes([f"P{i}", "new", "Mona Elsayed"])
    lyr.dataProvider().addFeatures([f])
prj = QgsProject.instance()
prj.addMapLayers([lyr])
app.processEvents()


class Plugin:
    pass


class Dlg(dialog.PublishMapDialog):
    said, asked, answer = [], [], True

    def _tell(self, text, quiet=False):
        self.said.append(text)

    def _ask(self, text):
        self.asked.append(text)
        return self.answer

    def _open_browser(self, url):
        def go():
            for junk in ("/favicon.ico", "/?code=evil&state=" + "0" * 32):       # not Google's answer: ignored
                try:
                    urllib.request.urlopen("http://127.0.0.1:%s%s" % (urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
                                           ["redirect_uri"][0].rsplit(":", 1)[1], junk), timeout=5)
                except OSError:
                    pass
            urllib.request.urlopen(url, timeout=10).read()
        threading.Thread(target=go, daemon=True).start()


def said():
    r = " | ".join(Dlg.said)
    Dlg.said.clear()
    return r


d = Dlg(Plugin())
d.show()
check(d.ok.text().replace("&", "") == i18n.tr("Publish") and not d.file_btn.isHidden(), "publishing is the main button, the file a side one")
check([b for b in d.findChildren(dialog.QPushButton) if b.autoDefault() or b.isDefault()] == [d.ok], "Enter publishes, nothing else")
check(d.publish() is None and "Save the project" in said() and not G.calls, "a project that was never saved is not published")
prj.setFileName(os.path.join(root, "p.qgz"))

G.mode = "deny"
check(d.publish() is None and "permission" in said() and not G.files, "permission refused at Google: nothing is uploaded")
G.mode = "noscope"
check(d.publish() is None and "not ticked" in said() and not G.files, "the box was not ticked: said so")
G.mode = "org"
check(d.publish() is None and "does not allow sharing" in said() and not G.files and not d.map["file"],
      "the organisation forbids links: the new file is deleted again")
G.mode = ""
gdrive.CHUNK, G.max_piece = 256 * 16, 0
link = d.publish()
check(link and not said(), "published")
fid = d.map["file"]
F = G.files[fid]
check(f"#f={fid}&k=" in link and d.link == link and not d.result_box.isHidden(), "one link, with the file's address in it")
check(F["name"].startswith("biruni-map-") and "Plots" not in json.dumps({k: v for k, v in F.items() if k != "data"}) and b"P7" not in F["data"],
      "Google sees a name that says nothing and encrypted content")
check(G.max_piece <= 4096 < len(F["data"]), "uploaded in pieces")
check({"role": "reader", "type": "anyone", "allowFileDiscovery": False} in G.forms and G.perms[fid] == ["anyoneWithLink"], "shared by link, read only, not searchable")
auth = next(x for x in G.forms if "code_challenge" in x)
check(auth["scope"] == gdrive.SCOPE and auth["code_challenge_method"] == "S256" and auth["redirect_uri"].startswith("http://127.0.0.1:")
      and not any("client_secret" in x for x in G.forms), "the sign-in asks for Biruni's own files only, with PKCE and no secret")
kept = QgsSettings().value(gdrive.SETTING, "")
check(kept and "good" not in kept and base64.b64encode(b"good").decode() not in kept and gdrive.Drive._kept() == "good", "the sign-in is kept encrypted")
check("office@example.com" in d.account.text() and "office@" not in open(QgsSettings().fileName(), encoding="utf-8").read(), "the account is shown, not stored")

check(d.publish() is None and "moment ago" in said(), "two publishes in a minute are refused")
d.map["pubs"] = [time.time() - 4000] * 30
check(d.publish() is None and "30" in said(), "thirty a day")
d.map["pubs"] = []
v1 = dict(F)
lyr.dataProvider().changeAttributeValues({8: {1: "approved"}})
lyr.dataProvider().changeGeometryValues({12: square(11, 0.0005)})
lyr.dataProvider().deleteFeatures([3])
f = QgsFeature(lyr.fields())
f.setGeometry(square(40))
f.setAttributes(["P40", "new", "x"])
lyr.dataProvider().addFeatures([f])
d.title.setText("Plots v2")
gdrive.Drive._memory["until"] = 0                # an hour later
check(d.publish() == link and G.revs[fid] == [G.files[fid]["rev"]], "the next version: same link, the old version deleted from Drive")
v2 = dict(G.files[fid])
d.map["pubs"] = []
G.keep_revs = True
d.title.setText("Plots v3")
check(d.publish() == link and "30 days" in d.done.text(), "an old version that Drive keeps is reported")
G.keep_revs = False
v3 = dict(G.files[fid])
check([pack.unpack(v["data"], d.map["key"], d.map["pub"][:32])[0]["rev"] for v in (v1, v2, v3)] == sorted(
    {pack.read_header(v["data"])[0]["rev"] for v in (v1, v2, v3)}), "the version numbers grow")

# troubles while publishing
d.map["pubs"] = []
rev = d.map["rev"]
G.trouble[:] = [(lambda m, p: p.startswith("/upload"), err(403, "storageQuotaExceeded"))]
check(d.publish() is None and "full" in said() and d.map["state"] == "live" and G.files[fid]["rev"] == v3["rev"], "a full Drive: said so, the old version stays online")
check(maps.load()["rev"] == rev + 1, "a number that was tried is not used again")
G.trouble[:] = [(lambda m, p: m == "PUT", err(503, "backendError"))] * 2
check(d.publish() == link and not said(), "a busy Google is tried again")
d.map["pubs"] = []
G.refresh.clear()
G.access.clear()
check(d.publish() == link and not said(), "a lost sign-in asks for a new one and goes on")
d.map["pubs"] = []
d2 = Dlg(Plugin())
check(d2.link == link and not d2.result_box.isHidden() and d2.map["file"] == fid, "the window shows the published map when it opens again")

d2.pause_or_resume()
check(G.perms[fid] == [] and d2.map["state"] == "paused" and maps.load()["state"] == "paused", "paused: the link is closed at Google")
d2.pause_or_resume()
check(G.perms[fid] and d2.map["state"] == "live", "resumed")

# ---- the reader ----
site = os.path.join(root, "site")
page.write_site(site)
check("https://www.googleapis.com" in page.headers_file() and "AIza" not in open(os.path.join(site, "build.sh")).read(), "the policy names Google's file service; no key in the site's sources")


def conf(**kw):
    with open(os.path.join(site, "config.json"), "w") as fh:
        json.dump(dict({"key": "browserkey", "driveEnabled": True, "blocked": [], "api": FAKE, "wait": 0.02}, **kw), fh)
    return {}


class Site(http.server.SimpleHTTPRequestHandler):
    def handle_one_request(self):
        try:
            super().handle_one_request()
        except ConnectionError:
            self.close_connection = True

    extensions_map = dict(http.server.SimpleHTTPRequestHandler.extensions_map, **{".mjs": "text/javascript", ".js": "text/javascript"})

    def end_headers(self):
        for k, v in page.HEADERS.items():
            self.send_header(k, v.replace(page.DRIVE, FAKE))
        super().end_headers()

    def log_message(self, *a):
        pass


def use(v):
    def go():
        G.files[fid] = dict(v)
        return {}
    return go


def setmode(m):
    def go():
        G.mode = m
        return {}
    return go


def calls():
    return [k for k, _r in G.calls]


G.ctl = {"reset": lambda: G.calls.clear() or {}, "calls": calls, "v2": use(v2), "v3": use(v3), "old": use(dict(v1, rev="odd")),
         "block": setmode("block"), "open": setmode(""), "busy": setmode("busy"),
         "pause": lambda: G.perms.update({fid: []}) or setmode("")(), "resume": lambda: G.perms.update({fid: ["anyoneWithLink"]}) or {},
         "report": lambda: conf(blocked=[hashlib.sha256(fid.encode()).hexdigest()]), "off": lambda: conf(driveEnabled=False)}
conf()
use(v1)()
G.mode = ""
ws = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Site, directory=site))
threading.Thread(target=ws.serve_forever, daemon=True).start()
out = os.path.join(root, "page.json")
pr = subprocess.run([sys.executable, os.path.abspath(__file__), "--page", f"http://localhost:{ws.server_port}/", FAKE, link.split("#")[1], "", out],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=500)
R = json.load(open(out, encoding="utf-8")) if os.path.exists(out) else {}
if not R:
    print(pr.stdout[-3000:], pr.stderr[-3000:])
print(json.dumps(R, ensure_ascii=False, indent=1))
T = json.load(open(os.path.join(page.WEB, "texts.json"), encoding="utf-8"))["en"]
g = R.get
check(g("first") and g("first_calls") == ["meta", "media"] and g("kept") == 1, "the link alone opens the map: one question, one download")
check(g("second") and g("second_calls") == [], "opened again soon after: from the device, Google is not asked")
check(g("check") and g("offer") and g("still_old") != "Plots v2" and g("swap"), "a newer version is offered and shown on a tap")
check("Added: 1 · Changed: 2 · Removed: 1" in (g("changes") or "") and all(x in g("changes") for x in ("P40", "P7", "P11", "P2")), "what changed is listed")
check("Before: new" in (g("change_details") or "") and "approved" in g("change_details"), "the value before and after")
check(g("v2_again") == "Plots v2" and g("waited"), "a version that arrived before the page was closed shows next time")
check((g("old_back") or [""])[0] == "Plots v3", "an old version from the host never replaces a newer one")
check(g("block") == T["netblock"] and g("block_dl", "").startswith("https://drive.google.com/uc?"), "a refused network: plain words and a download by hand")
check(g("block_calls") == ["meta", "media"], "a refusal is never retried")
check((g("block_reload_calls") or []).count("media") == 1, "opening the page again does not knock again")
check((g("block_again_calls") or []).count("media") == 2 and g("unblocked"), "a tap tries once; another network opens the map")
check(g("limit") == T["limit"] and g("limit_calls").count("media") == 3, "three failures a day for a map, then by hand only")
check(g("busy") and len(g("busy_calls")) <= 4, "a busy service is tried again, twice at most")
check(g("kept_before") == 1 and g("gone") == T["gone"] and g("gone_kept") == 0 and g("gone_title") == "Biruni GIS", "paused: the copy on the device is erased")
check(g("resumed"), "resumed: it opens again")
check(g("reported") == T["gone"] and g("reported_calls") == [] and g("reported_kept") == 0, "a reported map is refused before Google is asked")
check(g("off") == T["needfile"], "with Drive switched off the page asks for the file")
check(g("logs") == [], "nothing blocked by the page's policy")
check(all(not ref or ref.rstrip("/") == f"http://localhost:{ws.server_port}" for k, ref in G.calls if k in ("meta", "media")), "the link's key never reaches Google")

# ---- the end of a map ----
Dlg.answer = False
d2.new_link()
check(fid in G.files and d2.map["file"] == fid, "a new link: the question can be refused")
Dlg.answer = True
G.trouble[:] = [(lambda m, p: m == "DELETE", err(500, "x"))] * 3
d2.new_link()
check(fid in G.files and d2.map["file"] == fid and said(), "Google did not delete it: the map keeps its record")
d2.new_link()
check(fid not in G.files and not d2.map["file"] and d2.map["key"] != d.map["key"], "a new link closes the old one")
d2.map["pubs"] = []
link2 = d2.publish()
check(link2 and link2 != link, "and publishes under another")
del G.files[d2.map["file"]]
d2.map["pubs"] = []
link3 = d2.publish()
check(link3 not in (None, link2) and "not found" in Dlg.asked[-1], "a file deleted by hand in Drive: offers a new link")
d2.remove()
check(not G.files and not maps.load()["file"] and d2.result_box.isHidden(), "removed for good")
d2.sign_out()
check("good" not in G.refresh and not gdrive.Drive.signed_in() and not QgsSettings().value(gdrive.SETTING, ""), "signed out, at Google too")

SHOTS = os.environ.get("BIRUNI_SHOTS", "")
if SHOTS:
    from qgis.PyQt.QtGui import QFont
    from qgis.PyQt.QtWidgets import QMainWindow

    from biruni.theme import ThemeManager

    app.setFont(QFont("Segoe UI", 9))
    mw = QMainWindow()
    th = ThemeManager(mw)
    d2.map["pubs"] = []
    for lang, mode in (("ar", "light"), ("ar", "dark"), ("en", "light")):
        i18n.init(lang)
        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft if lang == "ar" else Qt.LayoutDirection.LeftToRight)
        th.set_mode(mode)
        w = Dlg(Plugin(), mw)
        w.map["pubs"] = []
        w.show()
        w.publish()
        w.resize(640, 900)
        app.processEvents()
        w.grab().save(os.path.join(SHOTS, f"drv_{lang}_{mode}.png"))
        if mode == "dark":                       # switched while open
            th.set_mode("light")
            app.processEvents()
            w.grab().save(os.path.join(SHOTS, "drv_live_switch.png"))
        w.close()
print("\nFAILED: " + "; ".join(failures) if failures else "\nALL PASSED", flush=True)
sys.stdout.flush()
os._exit(1 if failures else 0)
