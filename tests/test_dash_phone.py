r"""The dashboard page on a phone (QtWebEngine, 360 px): the title and the office keep their room beside the buttons,
and the line about the link stays inside the header instead of lying over the first card.

Run:  engine\bin\python-qgis.bat tests\test_dash_phone.py
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"

from PyQt6.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
from PyQt6.QtWebEngineCore import QWebEnginePage  # noqa: E402
from PyQt6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
from biruni.dashboard import page as P  # noqa: E402

SHOTS = os.environ.get("BIRUNI_DASH_SHOTS") or tempfile.mkdtemp(prefix="biruni_dashphone_")
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)


def js(pg, expr):
    out = {}
    pg.runJavaScript(expr, lambda r: out.update(v=r))
    end = time.monotonic() + 10
    while "v" not in out and time.monotonic() < end:
        pump(0.02)
    return out.get("v")


DEF = {"v": 1, "id": "d_phone", "title": "Survey progress — Al Narjis district", "columns": 12,
       "widgets": [{"id": "k1", "type": "kpi", "title": "Parcels surveyed", "x": 0, "y": 0, "w": 3, "h": 2}]}
MEASURE = """(()=>{const r=id=>document.getElementById(id).getBoundingClientRect(),top=r('top'),o={vw:innerWidth,
 sw:document.documentElement.scrollWidth,title:r('title').width,sub:r('sub').width,out:[],overlap:false};
 const boxes=[...document.querySelectorAll('.status button:not(.hide),#conn')].filter(e=>e.offsetWidth&&!e.closest('.hide'));
 const logo=document.querySelector('.logo').getBoundingClientRect();
 for(const e of boxes){const b=e.getBoundingClientRect();
  if(b.left<-1||b.right>innerWidth+1||b.top<top.top-1||b.bottom>top.bottom+1)o.out.push(e.id);
  if(b.left<logo.right&&b.right>logo.left&&b.top<logo.bottom&&b.bottom>logo.top)o.overlap=true}
 o.connH=r('conn').height;return JSON.stringify(o)})()"""

for lang in ("en", "ar"):
    for theme in ("biruni-light", "biruni-dark"):
        v = QWebEngineView()
        pg = QWebEnginePage(v)
        v.setPage(pg)
        v.resize(360, 800)
        v.show()
        done = []
        pg.loadFinished.connect(done.append)
        pg.setHtml(P.page_html(lang, "preview"), QUrl("https://dash.invalid/d/"))
        end = time.monotonic() + 20
        while not done and time.monotonic() < end:
            pump(0.02)
        pump(0.8)
        js(pg, "BiruniDash.feed(%s);1" % json.dumps({"t": "dash", "def": dict(DEF, theme=theme), "pc": "Office PC",
                                                     "card": {"name": "Supervisor", "exp": time.time() + 86400}}))
        js(pg, "BiruniDash.feed(%s);1" % json.dumps({"t": "data", "rev": 1, "ts": time.time(),
                                                     "widgets": {"k1": {"value": 1043}}}))
        # every optional header button, and the longest state of the line about the link
        js(pg, "document.querySelectorAll('.status button').forEach(b=>{if(b.id!=='xpill')b.classList.remove('hide')});"
               "document.getElementById('conn').className='conn wait';1")
        pump(0.8)
        m = json.loads(js(pg, MEASURE) or "{}")
        v.grab().save(os.path.join(SHOTS, f"header_{lang}_{theme}.png"))
        check(m.get("vw", 999) <= 360 and m.get("sw", 999) <= m.get("vw", 0), f"{lang} {theme}: no sideways scroll ({m})")
        check(m.get("title", 0) >= 200, f"{lang} {theme}: the title has its own room ({m.get('title')})")
        check(not m.get("overlap") and m.get("out") == [] and m.get("connH", 99) < 40,
              f"{lang} {theme}: buttons and the link state stay inside the header ({m.get('out')}, {m.get('connH')})")
        v.close()

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
