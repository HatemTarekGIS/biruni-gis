"""The phone page does not follow a different link silently (plan C1/C2/C7), QWebEngine:
- a first link is adopted and remembered; the same link again changes nothing;
- a link of another room (different key) or another office computer (different pin / relay host) for the same room
  asks first (the link sheet): "Stay" keeps everything as it was, "Switch" stores the new pin and link;
- a pin stored for a room is never overwritten by a link; the page keeps the link it works with;
- a link handed over by the app (ev:link) or a hashchange goes through the same question;
- the key does not stay in the address bar after the page started."""
import json
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from qgis.PyQt.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402
from qgis.PyQt.QtWebEngineCore import QWebEnginePage, QWebEngineSettings  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

from biruni.field_photos import bridge, server  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app = QApplication.instance() or QApplication(sys.argv)

failures = []


def check(cond, msg):
    print(f"  [{'PASS' if cond else 'FAIL'}] {msg}", flush=True)
    if not cond:
        failures.append(msg)


def wait(pred, timeout=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.processEvents()
        v = pred()
        if v:
            return v
        time.sleep(0.03)
    return pred()


print("=== phone link switch (QWebEngine) ===", flush=True)
bridge.RELAYS = ()
bridge.LEGACY_RELAYS = ()
bridge.MQTT = ()
bridge.LEGACY_MQTT = ()
bridge.NTFY = ""
bridge.OWN = ""

k1, k2 = bridge.new_key(), bridge.new_key()
p1, p2 = bridge.pin(k1), bridge.pin(k2)
p1b = bridge.pin(bridge.new_key())   # another office computer's pin
BASE = "https://photos.linkswitch.invalid/p/"
csp_page = bridge.with_csp(bridge.phone_page(server.all_phone_texts()))

page = QWebEnginePage()
page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
violations = []


def _console(lv, msg, ln, src):
    if "Content Security Policy" in msg or "TrustedScript" in msg or "Trusted Type" in msg:
        violations.append(msg)


page.javaScriptConsoleMessage = _console


def load(link):
    ready = []
    page.loadFinished.connect(ready.append)
    page.setHtml(csp_page, QUrl(link))
    ok = wait(lambda: bool(ready), 20)
    page.loadFinished.disconnect(ready.append)
    wait(lambda: js("typeof linkConsider==='function'&&typeof KEYB==='string'&&!!KEYB") is True, 15)
    return ok


def js(code):
    box = []
    page.runJavaScript(code, box.append)
    wait(lambda: bool(box), 10)
    return box[0] if box else None


def ajs(expr):
    page.runJavaScript("window.__r=undefined;(async()=>{try{window.__r=JSON.stringify(await (%s))}"
                       "catch(e){window.__r=JSON.stringify('error '+e)}})()" % expr)
    wait(lambda: js("window.__r!==undefined") is True, 10)
    v = js("window.__r")
    return json.loads(v) if isinstance(v, str) else None


def state():
    return ajs("""(async()=>({room:ROOM,key:KEYB,
     last:localStorage.getItem('biruni-last-link')||'',
     pin:localStorage.getItem('biruni-pin-'+KEYB.slice(0,16))||'',
     sheet:!!$('linkSheet')&&!$('linkSheet').classList.contains('hide'),
     pend:LINK_PEND?LINK_PEND.diff:'',
     hash:location.hash}))()""")


def l(k, pin=None, extra=""):
    return f"{BASE}#k={k}" + (f"&i={pin}" if pin else "") + f"&l=en&p=2&c=2{extra}"


# 0. a page that has no link yet takes the first one handed to it (the app's ev:link) and starts with it
ready = []
page.loadFinished.connect(ready.append)
page.setHtml(csp_page, QUrl(BASE))
wait(lambda: bool(ready), 20)
page.loadFinished.disconnect(ready.append)
wait(lambda: js("typeof linkFromApp==='function'&&typeof KEYB==='string'") is True, 15)
js("localStorage.clear();1")
js(f"linkFromApp({json.dumps(l(k1, p1))});1")
wait(lambda: False, 1.5)
load(BASE)
check(js("KEYB") == k1, "the first link handed to a page without one is taken, and the page starts with it")
js("localStorage.clear();1")

# 1. the first link is adopted
check(load(l(k1, p1)), "the page opens with the first link")
s = state()
check(s and k1 in s["last"] and s["pin"] == p1 and not s["sheet"] and s["key"] == k1,
      f"the first link is adopted and remembered, nothing is asked ({s})")
check(wait(lambda: js("location.hash") == "", 8), "the key does not stay in the address bar after the page started")

# 2. the same link again: nothing changes
load(l(k1, p1))
s = state()
check(s and not s["sheet"] and s["key"] == k1 and s["pin"] == p1, f"the same link again is not asked about ({s})")

# 3. a link of another room: the page keeps its own, and asks
load(l(k2, p2))
wait(lambda: (state() or {}).get("sheet") is True, 6)
s = state()
check(s and s["sheet"] and s["pend"] == "room", f"a link of another room opens the question ({s})")
check(s and s["key"] == k1 and k1 in s["last"] and k2 not in s["last"],
      "meanwhile the page stays in the room it works in and keeps its remembered link")
js("$('linkStay').click();1")
s = state()
check(s and not s["sheet"] and s["key"] == k1 and k1 in s["last"], f"Stay: nothing changed ({s})")

# 4. the same room with another office computer's pin
load(l(k1, p1b))
wait(lambda: (state() or {}).get("sheet") is True, 6)
s = state()
check(s and s["sheet"] and s["pend"] == "office" and s["pin"] == p1,
      f"another pin for the same room asks, and the stored pin is not overwritten ({s})")
js("$('linkStay').click();1")
s = state()
check(s and s["pin"] == p1 and not s["sheet"], "Stay: the stored pin stays")

# 5. the same room with another relay host
load(l(k1, p1, "&o=other-relay.acme.workers.dev"))
wait(lambda: (state() or {}).get("sheet") is True, 6)
s = state()
check(s and s["sheet"] and s["pend"] == "office", f"another relay host for the same room asks ({s})")
js("$('linkStay').click();1")

# 6. a link handed over by the app, and a hashchange, go through the same question
load(l(k1, p1))
js(f"linkFromApp({json.dumps(l(k2, p2))});1")
s = state()
check(s and s["sheet"] and s["pend"] == "room", f"a link from the app for another room asks ({s})")
js("$('linkStay').click();1")
js(f"linkFromApp({json.dumps(l(k1, p1))});1")
s = state()
check(s and not s["sheet"], "a link from the app that is the page's own link asks nothing")
js(f"location.hash={json.dumps('#k=' + k2 + '&i=' + p2 + '&l=en&p=2&c=2')};1")
wait(lambda: (state() or {}).get("sheet") is True, 6)
s = state()
check(s and s["sheet"] and s["pend"] == "room" and s["hash"] == "", f"a changed address (hashchange) asks, and is cleared ({s})")
js("$('linkStay').click();1")
js("linkFromApp('https://evil.example/p/#k=abc');1")
s = state()
check(s and not s["sheet"], "a link that is not a Biruni link is refused without a question")

# 7. Switch: the new link is stored (the page then reloads)
load(l(k1, p1))
js(f"linkFromApp({json.dumps(l(k2, p2))});1")
wait(lambda: (state() or {}).get("sheet") is True, 6)
js("$('linkGo').click();1")
wait(lambda: False, 1.5)
load(l(k2, p2))
s = state()
check(s and s["key"] == k2 and s["pin"] == p2 and k2 in s["last"] and not s["sheet"],
      f"Switch: the page works with the new link and its pin, nothing is asked again ({s})")
check(not violations, "no Content Security Policy or Trusted Types violation on the way: " + " | ".join(violations)[:300])

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
