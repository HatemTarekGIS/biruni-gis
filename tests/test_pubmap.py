"""Publish my map (pubmap/, SPEC.md): the encrypted and signed file, what is never published (columns that were not
chosen, also through labels and legends), and the viewer page in a browser under the site's own security headers.

Run:  engine\\bin\\python-qgis.bat tests\\test_pubmap.py
Keep the site and the sample file:  set BIRUNI_PUBMAP_OUT=<folder>
"""
import functools
import gzip
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


# ---- the page, in a browser process of its own -----------------------------------------------------------------
def page_main(base, frag, good, bad, out_json):
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = ("--no-sandbox --use-gl=angle --use-angle=swiftshader "
                                                  "--enable-unsafe-swiftshader --ignore-gpu-blocklist")
    from PyQt6.QtCore import QEventLoop, QTimer, QUrl
    from PyQt6.QtWebEngineCore import QWebEnginePage
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    from PyQt6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    logs, res, choose = [], {}, [good]

    class Page(QWebEnginePage):
        def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802
            logs.append(f"{message} ({source}:{line})")

        def chooseFiles(self, mode, old, accepted):  # noqa: N802
            return [choose[0]]

    view = QWebEngineView()
    pg = Page(view)
    view.setPage(pg)
    view.resize(1000, 750)
    view.show()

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

    def wait(expr, secs=40):
        t = time.time()
        while time.time() - t < secs:
            if js(expr):
                return True
            pump(0.1)
        return False

    def pick(path):
        choose[0] = path
        # a file chooser needs a real click: give the input focus and press space on the button
        js("document.getElementById('open').focus()")
        from PyQt6.QtCore import QEvent, Qt
        from PyQt6.QtGui import QKeyEvent
        w = view.focusProxy() or view
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(w, QKeyEvent(kind, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, " "))

    text = "document.getElementById('sText').textContent"
    opened = "!!document.getElementById('view') && !document.getElementById('view').hidden && !!window.ready"
    pg.load(QUrl(base))
    wait("!!document.getElementById('sText') && %s.length>5" % text)
    res["nolink"] = js(text)
    pg.load(QUrl("about:blank"))
    pump(0.3)
    pg.load(QUrl(base + "#" + frag))
    wait("!document.getElementById('open').hidden")
    pick(bad)
    wait("document.getElementById('sHead').textContent.length && !document.getElementById('open').hidden")
    pump(1.5)
    res["bad"] = js(text)
    res["bad_view"] = js("document.getElementById('view').hidden")
    pick(good)
    res["opened"] = wait(opened)
    res["title"] = js("document.getElementById('title').textContent")
    res["webgl"] = js("!!window.birunimap")
    js("if(document.getElementById('panel').hidden)document.getElementById('bPanel').click()")
    res["panel"] = js("document.getElementById('pBody').innerText")
    js("(()=>{const f=document.getElementById('find');f.value='%s';f.oninput()})()" % "قطعة 7")
    wait("!!document.querySelector('.hit')", 5)
    res["hits"] = js("document.querySelectorAll('.hit').length")
    js("document.querySelector('.hit').click()")
    pump(0.3)
    res["details"] = js("document.getElementById('pBody').innerText")
    pump(1.5)
    if res["webgl"]:
        js("document.getElementById('pClose').click();window.birunimap.jumpTo({center:[31.0002,30.0002],zoom:17})")
        pump(2)
        js("(()=>{const p=window.birunimap.project([31.0002,30.0002]);window.birunimap.fire('click',{point:p})})()")
        pump(0.5)
        res["tap"] = js("document.getElementById('pBody').innerText")
    pg.load(QUrl("about:blank"))
    pump(0.3)
    pg.load(QUrl(base + "#" + frag))
    res["again"] = wait(opened)
    res["note"] = js("document.getElementById('note').textContent")
    for lang in ("ar", "fr"):
        js("(()=>{const s=document.getElementById('lang');s.value='%s';s.onchange()})()" % lang)
        res["dir_" + lang] = js("document.documentElement.dir")
    res["logs"] = [x for x in logs if "about:blank" not in x and "rror" in x and "WebGL2" not in x or "olicy" in x or "refused" in x.lower()][:20]
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)
    app.quit()


if len(sys.argv) > 2 and sys.argv[1] == "--page":
    page_main(*sys.argv[2:7])
    sys.exit(0)

from qgis.core import (QgsApplication, QgsCategorizedSymbolRenderer, QgsFeature, QgsFillSymbol, QgsGeometry,  # noqa: E402
                       QgsPalLayerSettings, QgsPointXY, QgsProject, QgsRendererCategory, QgsVectorLayer,
                       QgsVectorLayerSimpleLabeling)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from biruni.pubmap import build, pack, page  # noqa: E402
from biruni.secure import crypto  # noqa: E402

root = os.environ.get("BIRUNI_PUBMAP_OUT") or tempfile.mkdtemp(prefix="pubmap_test_")
SEED, KEY, MID = b"\x07" * 32, bytes(range(32)), "ab" * 16
SECRETS = ("منى السيد", "29801011234567", "01001234567", "owner@example.com")

lyr = QgsVectorLayer("Polygon?crs=EPSG:4326&field=plot:string&field=status:string&field=area:double"
                     "&field=owner_name:string&field=ref:string&field=contact:string&field=ok:boolean", "قطع الأراضي", "memory")
feats = []
for i in range(60):
    x, y = 31 + (i % 10) * 0.0005, 30 + (i // 10) * 0.0005
    f = QgsFeature(lyr.fields())
    f.setGeometry(QgsGeometry.fromPolygonXY([[QgsPointXY(x, y), QgsPointXY(x + .0004, y), QgsPointXY(x + .0004, y + .0004),
                                              QgsPointXY(x, y + .0004), QgsPointXY(x, y)]]))
    f.setAttributes([f"قطعة {i}", "معتمدة" if i % 3 else "تحت المراجعة", 400.5 + i, SECRETS[0], SECRETS[1],
                     SECRETS[2] if i % 2 else SECRETS[3], bool(i % 2)])
    feats.append(f)
lyr.dataProvider().addFeatures(feats)
lyr.updateExtents()
pts = QgsVectorLayer("Point?crs=EPSG:32636&field=kind:string", "Valves", "memory")
p = QgsFeature(pts.fields())
p.setGeometry(QgsGeometry.fromWkt("POINT(307200 3320300)"))
p.setAttributes(["<img src=x onerror=alert(1)>"])
pts.dataProvider().addFeatures([p])
pts.updateExtents()
prj = QgsProject.instance()
prj.addMapLayers([lyr, pts])


def style(field):
    cats = [QgsRendererCategory(v, QgsFillSymbol.createSimple({"color": c, "outline_color": "#333333"}), v)
            for v, c in (("معتمدة", "#4caf50"), ("تحت المراجعة", "#ff9800"), (SECRETS[0], "#9c27b0"))
            if field == "owner_name" or v != SECRETS[0]]
    lyr.setRenderer(QgsCategorizedSymbolRenderer(field, cats))


def label(expr, is_expr=False):
    s = QgsPalLayerSettings()
    s.fieldName, s.isExpression = expr, is_expr
    lyr.setLabeling(QgsVectorLayerSimpleLabeling(s))
    lyr.setLabelsEnabled(True)


def everything(res):
    """All the plain text of a file: the index, the attributes and every vector tile."""
    from biruni.share import pmtiles as pm

    index, parts = pack.unpack(res["data"], KEY)
    path = os.path.join(root, "plain.pmtiles")
    with open(path, "wb") as f:
        f.write(parts["map.pmtiles"])
    out = json.dumps(index, ensure_ascii=False).encode() + gzip.decompress(parts["attrs.json.gz"])
    for data in pm.read_all(path)[1].values() if isinstance(pm.read_all(path), tuple) else pm.read_all(path).values():
        out += gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data
    os.remove(path)
    return index, json.loads(gzip.decompress(parts["attrs.json.gz"])), out


def make(fields=None, **kw):
    f = {lyr.id(): fields if fields is not None else build.default_fields(lyr), pts.id(): ["kind"]}
    return build.build([lyr, pts], f, "مخطط تجريبي", KEY, MID, kw.pop("rev", 1), by="Survey office", seed=SEED, **kw)


# ---- what is chosen by default, and what is never published ----
style("status")
label("plot")
d = {x["name"]: x["personal"] for x in build.fields_of(lyr)}
check(d == {"plot": False, "status": False, "area": False, "owner_name": True, "ref": True, "contact": True, "ok": False},
      f"personal columns are found by name and by their values: {d}")
res = make()
index, table, plain = everything(res)
check(table["l0"]["fields"] == ["plot", "status", "area", "ok"] and len(table["l0"]["rows"]) == 60, "only the chosen columns")
check(not any(s.encode() in plain for s in SECRETS), "no personal value anywhere in the file")
check("قطعة 7".encode() in plain and index["layers"][0]["legend"][0]["label"] == "معتمدة", "labels and legend of chosen columns stay")
for expr, is_expr in (("owner_name", False), ("plot || ' ' || \"owner_name\"", True), ("attribute('owner_name')", True),
                      ("represent_attributes()['owner_name']", True), ("attributes(@feature)['owner_name']", True),
                      ("eval('owner_name')", True), ("OWNER_NAME || ''", True), ("concatenate(\"owner_name\")", True)):
    label(expr, is_expr)
    r = make()
    check(not any(s.encode() in everything(r)[2] for s in SECRETS) and r["warnings"], f"label {expr}: left out, with a warning")
label("plot")
style("owner_name")
r = make()
check(SECRETS[0].encode() not in everything(r)[2] and r["warnings"], "a legend made of owners' names is left out")
r = make(fields=["plot", "owner_name"])
check(SECRETS[0].encode() in everything(r)[2] and not r["warnings"], "the user can still choose the column")
style("status")
r = make(fields=[])
check(SECRETS[0].encode() not in everything(r)[2] and everything(r)[1]["l0"]["fields"] == [], "a map with no columns")

from biruni.share import webmap  # noqa: E402

old, webmap.MAX_LABELS = webmap.MAX_LABELS, 5
label("'L' || \"plot\"", True)
check(all(f"Lقطعة {i}".encode() in everything(make())[2] for i in (6, 59)), "the web map's label limit does not apply here")
webmap.MAX_LABELS = old
label("plot")

# ---- the file ----
res = make()
blob = res["data"]
check(b"plot" not in blob and "مخطط".encode() not in blob and res["pub"].encode() not in blob, "the host sees neither the title, the columns nor the signer")
check(set(pack.read_header(blob)[0]) == {"v", "id", "rev", "n"}, "the open header holds only the id, the revision and the nonce")
check(pack.unpack(blob, KEY, res["pub"][:32])[0]["title"] == "مخطط تجريبي", "opens with the key")


def refused(b, key=KEY, pub=None):
    try:
        pack.unpack(b, key, pub)
    except (pack.PackError, ValueError) as e:
        return str(e) or "refused"
    return ""


mid = len(blob) // 2
check(refused(blob[:mid] + bytes([blob[mid] ^ 1]) + blob[mid + 1:]), "one changed bit is refused")
check(refused(blob.replace(b'"rev":1', b'"rev":9', 1)), "a changed revision number is refused")
check(refused(blob[:-5]) and refused(b"hello") and refused(b""), "a cut file and a foreign file are refused")
check(refused(blob, bytes(32)), "another key is refused")
check(refused(blob, KEY, "0" * 32), "another signer than the link names is refused")
forged = pack.pack({"map.pmtiles": b"x", "attrs.json.gz": b"x"}, {"title": "forged"}, KEY, b"\x09" * 32, MID, 2)
check(refused(forged, KEY, res["pub"][:32]), "whoever has the link cannot forge a map of the publisher")
check(make()["data"] != make()["data"], "two files of the same map share no nonce")
url = pack.link(KEY, res["pub"])
check(url.startswith("https://map.biruni-gis.com/#k=") and "?" not in url, "the key is after '#'")

# ---- the limits ----
old, build.MAX_FEATURES = build.MAX_FEATURES, 10
try:
    make()
    check(False, "too many features must be refused")
except build.BuildError:
    check(True, "too many features are refused before any work")
build.MAX_FEATURES = old
old, pack.MAX_FILE = pack.MAX_FILE, 1_001_000
try:
    make()
    check(False, "a file over the limit must be refused")
except build.BuildError:
    check(True, "a file over the limit is refused")
pack.MAX_FILE = old

# ---- the page ----
site = os.path.join(root, "site")
page.write_site(site)
check("default-src 'none'" in page.headers_file() and "unsafe" not in page.headers_file(), "a strict policy")
html = open(os.path.join(site, "index.html"), encoding="utf-8").read()
check(html.count("?v=") == 4 and '.js"' not in html and '.css"' not in html, "scripts and styles carry their version")
texts = json.load(open(os.path.join(page.WEB, "texts.json"), encoding="utf-8"))
check(len({tuple(sorted(t)) for t in texts.values()}) == 1 and all(all(t.values()) for t in texts.values()), "every language has every text")


class Site(http.server.SimpleHTTPRequestHandler):
    extensions_map = dict(http.server.SimpleHTTPRequestHandler.extensions_map, **{".mjs": "text/javascript", ".js": "text/javascript"})

    def end_headers(self):
        for k, v in page.HEADERS.items():
            self.send_header(k, v)
        super().end_headers()

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Site, directory=site))
threading.Thread(target=srv.serve_forever, daemon=True).start()
good, bad, out = (os.path.join(root, n) for n in ("sample.bmap", "bad.bmap", "page.json"))
open(good, "wb").write(blob)
open(bad, "wb").write(blob[:-40] + b"\0" * 40)
frag = url.split("#")[1]
open(os.path.join(root, "link.txt"), "w").write(frag)
pr = subprocess.run([sys.executable, os.path.abspath(__file__), "--page", f"http://localhost:{srv.server_port}/", frag, good, bad, out],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
R = json.load(open(out, encoding="utf-8")) if os.path.exists(out) else {}
if not R:
    print(pr.stdout[-2000:], pr.stderr[-2000:])
print(json.dumps(R, ensure_ascii=False, indent=1))
check(len(R.get("nolink") or "") > 5, "without a link the page says what to do")
check(R.get("bad") == texts["en"]["nomatch"] and R.get("bad_view"), "a damaged file is refused in plain words")
check(R.get("opened") and R.get("title") == "مخطط تجريبي", "the file opens in the page")
check("قطع الأراضي" in (R.get("panel") or "") and "Valves" in R["panel"] and "معتمدة" in R["panel"], "layers and legend")
check(R.get("hits") == 1 and "قطعة 7" in (R.get("details") or ""), "search finds the plot and shows its details")
if R.get("webgl"):
    check("قطعة 0" in (R.get("tap") or ""), "a tap shows the feature there")
    check(R.get("note") != texts["en"]["nodraw"], "the date of the copy is shown")
else:
    print("note: no WebGL in this browser - the drawing itself was not checked")
    check(R.get("note") == texts["en"]["nodraw"], "without WebGL the page says so and the data still works")
check(R.get("again") and (R.get("note") or ""), "the next time it opens from the copy on the device")
check(R.get("dir_ar") == "rtl" and R.get("dir_fr") == "ltr", "the language changes the direction")
check(R.get("logs") == [], f"no errors and nothing blocked by the policy: {R.get('logs')}")
print("\nFAILED: " + "; ".join(failures) if failures else "\nALL PASSED", flush=True)
sys.stdout.flush()
os._exit(1 if failures else 0)
