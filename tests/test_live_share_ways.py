r"""See My Map, the ways in, end to end on this PC: the real hidden host page and real viewer pages (Chromium, under the
published page's own security policy) over a relay on this PC.

* approval, code, removal, the link's end, "full";
* links that never open and messages without end do not keep others out;
* a page of 0.3.17 with this PC, and this page with a PC of 0.3.17 (tests/fixtures).

Run:  engine\bin\python-qgis.bat tests\test_live_share_ways.py
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
RELAY_PORT, SHARE_PORT = 10197, 10196
os.environ["BIRUNI_BRIDGE_RELAYS"] = f"ws://127.0.0.1:{RELAY_PORT}"
os.environ["BIRUNI_BRIDGE_NTFY"] = "https://127.0.0.1:9/"
os.environ["BIRUNI_BRIDGE_OWN"] = ""
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox --disable-features=WebRtcHideLocalIpsWithMdns"
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

from qgis.PyQt.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile  # noqa: E402
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY,  # noqa: E402
                       QgsProject, QgsRectangle, QgsVectorLayer)

app = QgsApplication([sys.argv[0].encode()], True)
app.initQgis()
from qgis.gui import QgsMapCanvas  # noqa: E402

from biruni.field_photos.bridge import pin  # noqa: E402
from biruni.live_share import gate as G  # noqa: E402
from biruni.live_share import server as S  # noqa: E402
from biruni.live_share.share import LiveShare  # noqa: E402
from biruni.live_share.viewer import public_page  # noqa: E402
from biruni.secure import csp  # noqa: E402
from live_share_relay import Relay  # noqa: E402

fails = []
relay = Relay(RELAY_PORT)
policy = dict(csp.site_policies()["s/index.html"])
NEW = csp.add_csp(public_page(), **policy)
with open(os.path.join(HERE, "fixtures", "live_share_page_0317.html"), encoding="utf-8") as f:
    OLD = f.read()
with open(os.path.join(HERE, "fixtures", "live_share_host_0317.html"), encoding="utf-8") as f:
    OLD_HOST = f.read()
import re  # noqa: E402

for _name in ("OLD", "OLD_HOST"):   # the frozen pages know the public relays: here they use this PC's
    _h = globals()[_name]
    globals()[_name] = re.sub(r"relays:\[[^\]]*\],legacyRelays:\[[^\]]*\]",
                              f"relays:['ws://127.0.0.1:{RELAY_PORT}'],legacyRelays:['ws://127.0.0.1:{RELAY_PORT}']",
                              re.sub(r"mqtt:\[[^\]]*\],legacyMqtt:\[[^\]]*\]", "mqtt:[],legacyMqtt:[]",
                                     re.sub(r"own:'[^']*'", "own:''", _h)))
    assert "nos.lol" not in globals()[_name], "the frozen page must not reach the internet"


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        fails.append(what)


share = None


def wait(cond, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if share is not None:
            share.poll()
        if cond():
            return True
        time.sleep(0.02)
    return False


class Viewer(QWebEnginePage):
    refused = []

    def __init__(self, key, html=NEW, extra=""):
        self.profile_ = QWebEngineProfile()   # its own browser: nothing kept from another viewer
        super().__init__(self.profile_)
        self.setHtml(html, QUrl(f"https://viewer.invalid/s/#k={key}&i={pin(key)}&l=ar&p=2{extra}"))

    def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802
        if "Refused to" in message or "Content Security Policy" in message:
            Viewer.refused.append(message[:200])

    def js(self, expr):
        out = {}
        self.runJavaScript(expr, lambda v: out.update(v=v))
        wait(lambda: "v" in out, 10)
        return out.get("v")

    def st(self):
        return self.js("ST")

    def close(self):
        self.setHtml("<p>gone</p>")


def start(entry, seconds=None):
    global share
    share = LiveShare(canvas, os.path.join(tempfile.mkdtemp(), "c"), True, SHARE_PORT, entry, seconds)
    share.start()
    wait(lambda: share.relays_up, 60)
    return share


lyr = QgsVectorLayer("Point?crs=EPSG:3857&field=owner:string", "SECRET LAYER", "memory")
f = QgsFeature(lyr.fields())
f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(0, 0)))
f.setAttributes(["x"])
lyr.dataProvider().addFeatures([f])
lyr.updateExtents()
QgsProject.instance().addMapLayer(lyr)
QgsProject.instance().setTitle("SECRET TITLE")
canvas = QgsMapCanvas()
canvas.resize(600, 400)
canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
canvas.setLayers([lyr])
canvas.setExtent(QgsRectangle(-500, -500, 500, 500))

# ---- approval ---------------------------------------------------------------------------------------------------
start("approve")
a = Viewer(share.key)
check(wait(lambda: a.js("GATE&&GATE.s") == "ask", 40), "a viewer waits to be let in")
row = next(p for p in share.gate.snapshot())
check(a.js("$('gNum').textContent") == row["tag"] and a.js("!$('gate').classList.contains('hide')"),
      f"the same number is on both screens: {row['tag']}")
check(a.js("INFO") is None and a.js("!!LAST") is False and "SECRET" not in (a.js("document.documentElement.innerHTML") or ""),
      "before that it has nothing of the map")
a.js("send({t:'info',id:1});send({t:'render',id:9,x0:-500,y0:-500,x1:500,y1:500,w:300,h:300,d:1});send({t:'identify',id:1,x:0,y:0,r:9});1")
wait(lambda: False, 2)
check(a.js("INFO") is None and share.maps.renders == 0, "asking anyway brings nothing")
a.js("$('gIn').value='سارة';gateGo();1")
check(wait(lambda: any(p["name"] == "سارة" for p in share.gate.snapshot()), 10), "the owner sees the name typed")
share.gate.approve(row["vid"])
check(wait(lambda: a.js("INFO&&INFO.title") == "SECRET TITLE", 15) and wait(lambda: a.js("!!LAST"), 20),
      "let in: the map arrives")
check(a.js("$('gate').classList.contains('hide')&&ST") == "connected", "and the waiting screen is gone")
a.js("dc.close();1")
check(wait(lambda: a.js("live()&&GATE&&GATE.s") == "in", 40), "after a dropped line it is in again without asking")
vid = next(p["vid"] for p in share.gate.snapshot() if p["state"] == "in")
share.gate.refuse(vid)
check(wait(lambda: a.st() == "removed", 10) and a.js("live()") is False, "removed: the page says so")
b = Viewer(share.key)
check(wait(lambda: b.js("GATE&&GATE.s") == "ask", 40), "another person asks")
share.gate.refuse(share.gate.snapshot()[0]["vid"])
check(wait(lambda: b.st() == "refused", 10), "refused: the page says so")
wait(lambda: False, 6)
check(b.js("live()") is False and not share.gate.snapshot(), "and does not knock again by itself")

# a page of 0.3.17 at a PC that asks for approval
o = Viewer(share.key, OLD)
check(wait(lambda: share.gate.snapshot(), 40), "an older page asks too")
check(o.js("INFO") is None, "and gets nothing before")
share.gate.approve(share.gate.snapshot()[0]["vid"])
check(wait(lambda: o.js("INFO&&INFO.title") == "SECRET TITLE" and o.js("!!LAST"), 30), "let in, the older page shows the map")
share.gate.refuse(share.gate.snapshot()[0]["vid"])
check(wait(lambda: o.st() == "ended", 10), "removed, the older page says that sharing ended")
share.stop()
for x in (a, b, o):
    x.close()

# ---- the code -----------------------------------------------------------------------------------------------------
start("code")
a, o = Viewer(share.key), Viewer(share.key, OLD)
check(wait(lambda: a.js("GATE&&GATE.s") == "code", 40), "a code is asked for")
bad = "000000" if share.gate.code != "000000" else "111111"
a.js(f"$('gIn').value='{bad}';gateGo();1")
check(wait(lambda: "2" in (a.js("$('gBad').textContent") or ""), 10) and a.js("INFO") is None, "a wrong one: two tries left")
arabic = "".join(chr(0x660 + int(d)) for d in share.gate.code)
a.js(f"$('gIn').value='{arabic}';gateGo();1")
check(wait(lambda: a.js("INFO&&INFO.title") == "SECRET TITLE", 15), "the right one, typed in Arabic digits, opens the map")
check(wait(lambda: any(p["state"] == "ask" for p in share.gate.snapshot()), 40), "an older page, which has no place to type it, asks the owner")
share.stop()
check(wait(lambda: a.st() == "ended", 15), "stopping is told as before")
for x in (a, o):
    x.close()

# ---- full, links that never open, messages without end ----------------------------------------------------------------
G.MAX_IN = 1
html = S.host_page
S.host_page = lambda: html().replace(b"MAXV=20", b"MAXV=1")
start("open")
a = Viewer(share.key)
check(wait(lambda: a.js("!!LAST"), 40), "the first viewer watches")
b = Viewer(share.key)
t = time.monotonic()
check(wait(lambda: b.st() == "full", 30), f"the next one reads that the map is full ({time.monotonic() - t:.0f} s)")
c = Viewer(share.key)
c.js("SIG.on=o=>{};1")
wait(lambda: c.js("!!BK&&SIG.up()>0"), 20)
c.js("window._o=0;onSignal({t:'full',sid:sid,ip:'x',is:'y'}).then(()=>window._o=1);1")
wait(lambda: c.js("window._o") == 1, 5)
check(c.st() != "full", "a 'full' that the computer did not sign is ignored")
c.close()
b.close()
a.js("for(let i=0;i<600;i++)send({t:'identify',id:i,x:0,y:0,r:12,s:1});1")
check(wait(lambda: a.js("live()") is False, 15), "a viewer that floods is cut off")
a.close()
share.stop()
G.MAX_IN = 20
S.host_page = html
start("open")
flood = Viewer(share.key)
wait(lambda: flood.js("live()"), 40)
flood.js("""(async()=>{for(let i=0;i<40;i++){const p=new RTCPeerConnection();p.createDataChannel('x');
 await p.setLocalDescription(await p.createOffer());await SIG.send({t:'offer',sid:rid(),sdp:p.localDescription.sdp},true);p.close()}
 window._done=1})();1""")
wait(lambda: flood.js("window._done") == 1, 30)
t = time.monotonic()
g = Viewer(share.key)
check(wait(lambda: g.js("!!LAST"), 75), f"40 links that never open: a real viewer still comes in ({time.monotonic() - t:.0f} s)")
share.set_lifetime(0.5)
check(wait(lambda: g.st() == "expired", 15) and share.expired(), "when the link's time is over, the page says so")
share.stop()
for x in (flood, g):
    x.close()

# ---- this page with a PC of 0.3.17: no gate at all ---------------------------------------------------------------------
from biruni.live_share.server import ShareServer  # noqa: E402

S.host_page = lambda: OLD_HOST.encode("utf-8")
plain_told, plain_ask = ShareServer.told, ShareServer.ask


def old_told(self, route, ev):
    return plain_told(self, route, ev)


def old_ask(self, kind, args, timeout, vid=""):   # the server of 0.3.17 asked nobody who they are
    self.gate.take = lambda *_a: 200
    return plain_ask(self, kind, args, timeout, vid)


ShareServer.told, ShareServer.ask = old_told, old_ask
start("open")
n = Viewer(share.key)
check(wait(lambda: n.js("INFO&&INFO.title") == "SECRET TITLE" and n.js("!!LAST"), 40), "the new page shows the map of an older Biruni")
check(n.js("GATE") is None and n.js("$('gate').classList.contains('hide')"), "without any waiting screen")
share.stop(wait=0.2)
check(not Viewer.refused, f"the page's own security policy allows everything it does {Viewer.refused[:2]}")

print("ALL PASS" if not fails else f"{len(fails)} FAILED", flush=True)
os._exit(1 if fails else 0)
