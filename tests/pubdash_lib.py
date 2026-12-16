"""Shared by the published-dashboard tests: the test dashboard, a fake Google on this PC (never the real one), the viewer's
site, and a browser (QtWebEngine, offscreen) that runs in a process of its own.
"""
import functools
import http.server
import json
import os
import random
import sys
import threading
import time
import urllib.parse
import urllib.request

NAMES = ["North", "South", "East", "West"]
RARE = "Rarest"                                  # a district with 3 parcels: never in a totals-only file


def make_layers(prj, n=400, seed=1):
    """Zones (4 squares) and parcels (points): a status, an area, a day, a crew, a personal owner and phone, and a
    district that only 3 parcels have. -> (zones, parcels)"""
    from qgis.core import QgsFeature, QgsField, QgsGeometry, QgsPointXY, QgsVectorLayer
    from qgis.PyQt.QtCore import QDate, QMetaType

    zones = QgsVectorLayer("Polygon?crs=EPSG:4326&field=name:string", "districts", "memory")
    zf = []
    for i, nm in enumerate(NAMES):
        f = QgsFeature(zones.fields())
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({i} 0,{i + 1} 0,{i + 1} 1,{i} 1,{i} 0))"))
        f.setAttributes([nm])
        zf.append(f)
    zones.dataProvider().addFeatures(zf)
    lyr = QgsVectorLayer("Point?crs=EPSG:4326", "parcels", "memory")
    pr = lyr.dataProvider()
    pr.addAttributes([QgsField("district", QMetaType.Type.QString), QgsField("status", QMetaType.Type.QString),
                      QgsField("area", QMetaType.Type.Double), QgsField("day", QMetaType.Type.QDate),
                      QgsField("owner_name", QMetaType.Type.QString), QgsField("crew", QMetaType.Type.QString),
                      QgsField("phone", QMetaType.Type.QString)])
    lyr.updateFields()
    rnd = random.Random(seed)
    feats = []
    for i in range(n):
        d = rnd.randrange(4)
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(d + rnd.uniform(0.05, 0.95), rnd.uniform(0.05, 0.95))))
        dist = RARE if i < 3 else NAMES[d]
        f.setAttributes([dist, "done" if rnd.random() < 0.6 else "open", round(rnd.uniform(200, 900), 2),
                         QDate(2026, 1, 1).addDays(rnd.randrange(60)), f"SECRET-OWNER-{i}",
                         ["Mona", "Sami", "Hadi"][rnd.randrange(3)], f"05{rnd.randrange(10 ** 8, 10 ** 9)}"])
        feats.append(f)
    pr.addFeatures(feats)
    prj.addMapLayers([zones, lyr])
    return zones, lyr


def W(id_, type_, **k):
    w = {"id": id_, "type": type_, "title": id_, "x": 0, "y": 0, "w": 3, "h": 2, "source": "s1"}
    w.update(k)
    return w


LAYOUT = {"kpi": (0, 0, 3, 2), "gauge": (3, 0, 3, 2), "ratio": (6, 0, 3, 2), "owners": (6, 0, 3, 2), "spark": (9, 0, 3, 2),
          "line": (0, 2, 6, 3), "area": (6, 2, 6, 3), "bar": (0, 5, 4, 3), "pie": (4, 5, 4, 3), "prog": (8, 5, 4, 3),
          "map": (0, 8, 6, 4), "table": (6, 8, 6, 4), "gtable": (0, 12, 4, 3), "lead": (4, 12, 4, 3), "flt": (8, 12, 4, 1),
          "flt2": (8, 13, 4, 1), "text": (8, 14, 4, 1)}


def make_dashboard(model, zones, parcels, **extra):
    D = model.blank("Survey")
    D.update({"id": "d_pub", "sources": {"s1": {"layer": parcels.id(), "filter": ""}},
              "filters": [{"id": "f1", "source": "s1", "field": "district", "label": "District"},
                          {"id": "f2", "source": "s1", "field": "crew", "label": "Crew"}],
              "widgets": [
                  W("kpi", "kpi", measure={"op": "count", "where": "status = 'done'"}),
                  W("gauge", "gauge", measure={"op": "sum", "field": "area"}, style={"target": 500000}),
                  W("spark", "sparkline", measure={"op": "count"}, group={"field": "day", "time": "week"}),
                  W("line", "line", measure={"op": "sum", "field": "area"}, group={"field": "day", "time": "month"},
                    options={"split": "status"}),
                  W("area", "area", measure={"op": "count"}, group={"field": "day", "time": "day"}),
                  W("bar", "bar", measure={"op": "count"}, group={"field": "district"}),
                  W("pie", "pie", measure={"op": "avg", "field": "area"}, group={"field": "status"}),
                  W("table", "table", options={"fields": ["district", "status", "area", "owner_name"], "limit": 20}),
                  W("gtable", "table", measure={"op": "count"}, group={"field": "crew"}),
                  W("map", "map", options={"fields": ["status"]}, style={"by": "status"}),
                  W("prog", "progress", group={"field": "district"}, options={"done": "status = 'done'"}),
                  W("lead", "leaderboard", measure={"op": "count"}, group={"field": "crew"}),
                  W("owners", "kpi", measure={"op": "distinct", "field": "owner_name"}),
                  W("ratio", "kpi", measure={"op": "ratio", "where": "status = 'done'", "denominator": {"op": "count"}}),
                  W("text", "text", source=None, options={"text": "Hello **team**"}),
                  W("flt", "filter", source=None, options={"filter": "f1"}),
                  W("flt2", "filter", source=None, options={"filter": "f2"}),
              ]})
    for w in D["widgets"]:
        w["x"], w["y"], w["w"], w["h"] = LAYOUT[w["id"]]
    D.update(extra)
    return D


# ---- the fake Google ------------------------------------------------------------------------------------------------------
class G:
    files, perms, revs, sessions = {}, {}, {}, {}
    calls, trouble, access, n, pages, junk = [], [], set(), 0, [], []
    mode, ctl, max_piece, forms = "", {}, 0, []
    keep_revs = False


def err(code, reason):
    return code, {"error": {"code": code, "message": reason, "errors": [{"reason": reason}]}}


class Google(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except ConnectionError:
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


def start_google():
    gs = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Google)
    threading.Thread(target=gs.serve_forever, daemon=True).start()
    G.server = gs
    return f"http://127.0.0.1:{gs.server_port}"


def start_site(site, headers, fake):
    """The viewer's site, with the policy the real host sends (the Drive address swapped for the fake one)."""
    class Site(http.server.SimpleHTTPRequestHandler):
        extensions_map = dict(http.server.SimpleHTTPRequestHandler.extensions_map,
                              **{".mjs": "text/javascript", ".js": "text/javascript"})

        def handle_one_request(self):
            try:
                super().handle_one_request()
            except ConnectionError:
                self.close_connection = True

        def end_headers(self):
            for k, v in headers["HEADERS"].items():
                self.send_header(k, v.replace(headers["DRIVE"], fake))
            super().end_headers()

        def log_message(self, *a):
            pass

    ws = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Site, directory=site))
    threading.Thread(target=ws.serve_forever, daemon=True).start()
    return ws


def write_config(site, fake, **kw):
    with open(os.path.join(site, "config.json"), "w") as fh:
        json.dump(dict({"key": "browserkey", "driveEnabled": True, "blocked": [], "api": fake, "wait": 0.02}, **kw), fh)


# ---- the browser (call from the process started with --page) --------------------------------------------------------------
class Chrome:
    def __init__(self, width=420, height=800, fake="", flags=""):
        os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox " + flags       # software drawing: pictures can be taken
        from PyQt6.QtCore import QEventLoop, QTimer, QUrl
        from PyQt6.QtWebEngineCore import QWebEnginePage
        from PyQt6.QtWebEngineWidgets import QWebEngineView
        from PyQt6.QtWidgets import QApplication

        self._loop, self._timer, self._url = QEventLoop, QTimer, QUrl
        self.app = QApplication(sys.argv[:1])
        self.logs, self.fake = [], fake

        class Page(QWebEnginePage):
            def javaScriptConsoleMessage(s, level, message, line, source):  # noqa: N805, N802
                self.logs.append(message)

        self.view = QWebEngineView()
        self.pg = Page(self.view)
        self.view.setPage(self.pg)
        self.view.resize(width, height)
        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            raise RuntimeError("the page tests run offscreen only")                    # never on the user's screen
        self.view.show()

    def ctl(self, what):
        return json.loads(urllib.request.urlopen(self.fake + "/ctl?do=" + what, timeout=60).read())

    def pump(self, secs):
        loop = self._loop()
        self._timer.singleShot(int(secs * 1000), loop.quit)
        loop.exec()

    def js(self, expr):
        box = {}
        self.pg.runJavaScript(expr, 0, lambda v: box.setdefault("v", v))
        t = time.time()
        while "v" not in box and time.time() - t < 30:
            self.app.processEvents()
            time.sleep(0.01)
        return box.get("v")

    def wait(self, expr, secs=30):
        t = time.time()
        while time.time() - t < secs:
            if self.js(expr):
                return True
            self.pump(0.1)
        return False

    def go(self, url):
        self.pg.load(self._url("about:blank"))
        self.pump(0.3)
        self.pg.load(self._url(url))
        self.pump(0.3)

    def resize(self, w, h):
        self.view.resize(w, h)
        self.pump(0.4)

    def shot(self, path):
        self.pump(0.4)
        self.view.grab().save(path)

    def save(self, res, out_json):
        res["logs"] = [x for x in self.logs if "olicy" in x and "CORS" not in x][:10]
        res["errors"] = [x for x in self.logs if "rror" in x][:10]
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False)
        os._exit(0)


SHOWN = "!!document.getElementById('gate') && document.getElementById('gate').hidden && !!window.ready"
