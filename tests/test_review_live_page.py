"""The dashboard's viewer page after the sweep, offscreen in QtWebEngine: a language change keeps what the extensions
drew, a sheet that is not known gets no other map, a message too large for the direct link is named and not dropped;
screenshots (light, dark, Arabic, 360 px).

Run:  engine\\bin\\python-qgis.bat tests\\test_review_live_page.py
"""
import json
import os
import re
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"

from PyQt6.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
from PyQt6.QtWebEngineCore import QWebEnginePage  # noqa: E402
from PyQt6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
from biruni.dashboard import host, page as P  # noqa: E402

SHOTS = os.environ.get("BIRUNI_DASH_SHOTS") or tempfile.mkdtemp(prefix="biruni-7f-shots-")
failures, errors = [], []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def pump(seconds, until=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if until and until():
            return True
        time.sleep(0.02)
    return False


class Page(QWebEnginePage):
    def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802
        if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            errors.append(f"{message} (line {line})")


def js(pg, expr):
    out = {}
    pg.runJavaScript(expr, lambda r: out.update(v=r))
    pump(10, lambda: "v" in out)
    return out.get("v")


v = QWebEngineView()
pg = Page(v)
v.setPage(pg)
v.resize(1200, 900)
v.show()
loaded = {}
pg.loadFinished.connect(lambda ok: loaded.update(ok=ok))
pg.setHtml(P.page_html("en", "preview"), QUrl("https://dash.invalid/"))
pump(20, lambda: "ok" in loaded)

NOW = time.time()
ring = [[46.0, 24.0], [46.01, 24.0], [46.01, 24.01], [46.0, 24.01], [46.0, 24.0]]
DEF = {"v": 1, "id": "d", "title": "Survey", "theme": "biruni-light", "columns": 12, "dates": "both", "widgets": [
    {"id": "k1", "type": "kpi", "title": "Parcels", "x": 0, "y": 0, "w": 3, "h": 2, "style": {}},
    {"id": "g1", "type": "gauge", "title": "Percent done", "x": 3, "y": 0, "w": 3, "h": 2,
     "style": {"unit": "%", "min": 0, "max": 100}},
    {"id": "fc", "type": "text", "title": "Forecast", "x": 6, "y": 0, "w": 6, "h": 4,
     "style": {"show": "forecast", "of": "k1"}},
    {"id": "m1", "type": "map", "title": "Map", "x": 0, "y": 4, "w": 12, "h": 5, "style": {}}]}
DATA = {"k1": {"value": 30}, "g1": {"value": 50, "min": 0, "max": 100}, "fc": {"text": "Forecast"},
        "m1": {"geojson": {"type": "FeatureCollection", "features": [
            {"type": "Feature", "id": 1, "properties": {"label": "P1"},
             "geometry": {"type": "Polygon", "coordinates": [ring]}}]}, "bbox": [46.0, 24.0, 46.01, 24.01]}}
FORECAST = {"t": "show_forecast", "widget": "fc", "of": "k1", "zones": [],
            "overall": {"eta": NOW + 86400 * 9, "lo": NOW + 86400 * 7, "hi": NOW + 86400 * 12, "rate": 3.5,
                        "series": [[NOW - 86400 * 2, 20], [NOW, 30]], "cone": []}}
js(pg, "BiruniDash.feed(%s);BiruniDash.feed(%s);BiruniDash.feed(%s);1" % (
    json.dumps({"t": "dash", "def": DEF, "card": {"name": "Viewer"}, "pc": "Office"}),
    json.dumps({"t": "data", "rev": 1, "ts": NOW, "widgets": DATA}), json.dumps(FORECAST)))
pump(1.5)


def shot(name):
    pump(0.8)
    path = os.path.join(SHOTS, f"p7f_{name}.png")
    v.grab().save(path)
    print("shot", path)


def state():
    return js(pg, "JSON.stringify({film:!!document.querySelector('#w_m1 .show-filmb'),"
                  "fc:!!document.querySelector('#w_fc .show-fcbox'),"
                  "meet:(document.getElementById('show_meetBtn')||{}).title||'',"
                  "paper:(document.getElementById('paperBtn')||{}).title||''})")


before = json.loads(state())
check(before["film"] and before["fc"] and before["paper"], f"the extensions drew ({before})")
shot("light")
js(pg, "BiruniDash.setTheme('biruni-dark');1")
shot("dark")
js(pg, "BiruniDash.setTheme('biruni-light');BiruniDash.setLang('ar');1")
pump(1)
after = json.loads(state())
check(after["film"] and after["fc"], f"after a change of language the film button and the forecast stay ({after})")
check(after["paper"] != before["paper"] and after["meet"] != before["meet"],
      f"the header buttons are named in the new language ({after['meet']!r}, {after['paper']!r})")
shot("arabic")
js(pg, "BiruniDash.feed({t:'error',why:'toobig'});1")
banner = js(pg, "document.getElementById('banner').textContent") or ""
check("toobig" not in banner and len(banner) > 20 and not js(pg, "BiruniDash.state.ended"),
      f"a message too large for the link is said, and the page goes on ({banner!r})")
v.resize(360, 780)
pump(0.5)
shot("arabic_360")
wide = js(pg, "document.documentElement.scrollWidth - document.documentElement.clientWidth")
check(wide <= 1, f"nothing wider than a 360 px screen ({wide})")

# ---- the printed map: never another sheet's map ----------------------------------------------------------------------
got = js(pg, """(()=>{const P=BiruniDash.paper,S=P.state,F=%d;const a={id:'a',code:F+1},b={id:'b',code:F+2};
 S.papers=[a,b];S.paper=null;const id=p=>p?p.id:null,m=c=>[{id:c}];
 const r=[id(P.pick(m(F+2))),id(P.pick(m(F+5))),id(P.pick([{id:0}]))];S.paper=a;r.push(id(P.pick([{id:0}])),id(P.pick(m(F+5))));
 S.papers=[b];S.paper=null;r.push(id(P.pick([{id:0}])));S.papers=[];return JSON.stringify(r)})()""" % __import__(
    "biruni.dashboard.paper", fromlist=["x"]).FIXED)
check(json.loads(got or "[]") == ["b", None, None, "a", None, "b"],
      f"a code that is not known gets no other sheet's map ({got})")

# ---- the PC side of the direct link: large messages ------------------------------------------------------------------
put = re.search(r"function put\(ch,o\)\{.*?\n(?=async function onOffer)", host.HOST_JS, re.S).group(0)
got = js(pg, """(()=>{const PART=100;%s
 const sent=[],ch={readyState:'open',send:s=>sent.push(s)},big='x'.repeat(5000),huge='y'.repeat(9000);
 put(ch,{t:'data',rev:1,widgets:{a:{v:big},b:{v:big},c:{v:huge}}});
 const parts={},out=[];for(const s of sent){const m=JSON.parse(s);if(m.t!=='part'){out.push(m);continue}
  (parts[m.id]=parts[m.id]||[]).push(m.d);if(parts[m.id].length===m.n)out.push(JSON.parse(parts[m.id].join('')))}
 return JSON.stringify(out.map(m=>m.t==='data'?'data:'+Object.keys(m.widgets):m.t+':'+m.why))})()""" % put)
check(json.loads(got or "[]") == ["data:a", "data:b", "error:toobig"],
      f"widgets that fit arrive one by one, and the one that cannot is named ({got})")
check(not errors, f"no script error ({errors[:3]})")
print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
