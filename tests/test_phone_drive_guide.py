"""The phone guides to Google Drive (QWebEngine, no network):
- an older code (no d=1) gets Google Drive when the pinned computer says dr:1, and keeps it after a restart;
- unsigned, unpinned, GPS-page or malformed dr does nothing; dr:0 shows one plain line and sends originals by the line;
- no dr (an older computer): exactly as before;
- the sheet opens by itself once, only when the page is idle; "Later" leaves the strip; the hour of the sign-in ending
  shows the strip, never the sheet; linked: both go.

Run: engine/bin/python-qgis.bat tests/test_phone_drive_guide.py [folder for pictures]"""
import json
import os
import sys
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"
for v in ("API", "HELPER", "PARENT", "GSI", "PICKER"):
    os.environ[f"BIRUNI_DRIVE_{v}"] = "http://127.0.0.1:9"
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from qgis.PyQt.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402
from qgis.PyQt.QtWebEngineCore import QWebEngineSettings  # noqa: E402
from qgis.PyQt.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app = QApplication.instance() or QApplication(sys.argv[:1])

from biruni.field_photos import bridge, server  # noqa: E402

SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
for n in ("RELAYS", "LEGACY_RELAYS", "MQTT", "LEGACY_MQTT"):
    setattr(bridge, n, ())
bridge.NTFY = bridge.OWN = ""
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def wait(pred, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if pred():
            return True
        time.sleep(0.03)
    return bool(pred())


view = QWebEngineView()
view.resize(360, 740)
view.show()   # on the offscreen platform only
page = view.page()
page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
HTML = bridge.phone_page(server.all_phone_texts())
BASE = "https://photos.driveguide.invalid/p/"
PK = "B" + "A" * 86


def js(code):
    box = []
    page.runJavaScript(code, box.append)
    wait(lambda: bool(box), 10)
    return box[0] if box else None


def load(link, calm=300, fresh=False):
    ready = []
    page.loadFinished.connect(ready.append)
    page.setHtml(HTML, QUrl("about:blank"))
    wait(lambda: bool(ready), 20)
    if fresh:   # another phone: nothing remembered
        ready.clear()
        page.setHtml("<html></html>", QUrl(BASE))
        wait(lambda: bool(ready), 20)
        js("localStorage.clear();1")
    ready.clear()
    page.setHtml(HTML, QUrl(link))
    wait(lambda: bool(ready), 20)
    page.loadFinished.disconnect(ready.append)
    wait(lambda: js("typeof KEYB==='string'&&!!KEYB&&typeof driveGuide==='function'&&!!T.driveStrip") is True, 15)
    js(f"DRV.CALM={calm};$('work').classList.remove('hide');driveStart();1")


def state():
    return json.loads(js("""JSON.stringify({on:DRIVE_ON,card:!!DRV.card,strip:!!$('driveStrip'),sheet:!!$('driveSheet'),off:!!$('driveOff'),
      kept:kept('biruni-dr-'+ROOM),seen:kept('biruni-drive-seen-'+ROOM),pk:PCKEY,pin:ID.pin||''})"""))


def hello(how, **kw):
    js(f"hello({json.dumps(dict({'t': 'hello'}, **kw))},{json.dumps(how) if how else 'undefined'});1")
    wait(lambda: False, 0.4)


def shot(name):
    if SHOTS:
        wait(lambda: False, 0.5)
        view.grab().save(os.path.join(SHOTS, name + ".png"))


def link(k, extra="", pin=True, lang="ar"):
    return f"{BASE}#k={k}" + (f"&i={bridge.pin(k)}" if pin else "") + f"&l={lang}&p=2&c=2{extra}"


# 1. what is not authenticated does nothing
k = bridge.new_key()
load(link(k))
s = state()
check(not s["on"] and not s["card"] and s["pin"], f"an older code: no Google Drive at first ({s})")
for how, kw, why in ((None, {"pk": PK, "dr": 1}, "an unsigned hello"), ("other", {"pk": PK, "dr": 1}, "an unknown way"),
                     ("chan", {"pk": PK}, "an older computer without dr"), ("chan", {"pk": PK, "dr": "1"}, "dr that is not a number"),
                     ("signed", {"pk": PK, "dr": 2}, "dr of another value"), ("chan", {"dr": 1}, "dr without the computer's key")):
    hello(how, **kw)
    s = state()
    check(not s["on"] and not s["card"] and not s["kept"] and not s["off"], f"{why} changes nothing")
wait(lambda: False, 2)
check(not state()["strip"] and not state()["sheet"], "no strip and no sheet without Google Drive")

# 2. the pinned computer says the project takes photos through Google Drive
js("DRV.CALM=300;$('work').classList.add('hide');1")
hello("signed", pk=PK, dr=1)
s = state()
check(s["on"] and s["card"] and s["kept"] == "1" and s["pk"] == PK, f"a signed dr:1 turns the offer on ({s})")
wait(lambda: False, 5)
check(state()["strip"] and not state()["sheet"], "while the main view is hidden only the strip is there")
js("$('work').classList.remove('hide');window.__i=document.createElement('input');document.body.appendChild(__i);__i.focus();1")
wait(lambda: False, 4.5)
check(not state()["sheet"], "nothing opens over somebody writing")
js("__i.remove();$('langs')&&$('sheet').classList.remove('hide');1")
wait(lambda: False, 4.5)
check(not state()["sheet"], "nothing opens over another sheet")
js("$('sheet').classList.add('hide');1")
check(wait(lambda: state()["sheet"], 8), "idle: the sheet opens by itself")
t = js("$('driveSheet').innerText")
check("١" in t or "1" in t and "Google" in t, "the sheet has its numbered steps")
check(js("$('driveSheet').querySelectorAll('.dsteps li').length") == 3, "three steps")
check(js("Math.min(...[...$('driveSheet').querySelectorAll('button')].map(b=>b.offsetHeight))>=44") is True, "buttons are at least 44 px high")
check(js("document.documentElement.scrollWidth<=360") is True, "nothing is wider than a 360 px phone")
js("window.__w=[];window.open=(u,n)=>{__w.push([u,n]);return {closed:false,postMessage(){},close(){}}};$('driveSheet').querySelector('.primary').click();1")
check(js("__w.length===1&&__w[0][0].endsWith('/link/')&&DRV.wantPick===true") is True, "one button: the sign-in and the folder in one window")
shot("e_sheet_light")
js("$('driveSheet').querySelector('.dlater').click();1")
wait(lambda: False, 5)
s = state()
check(not s["sheet"] and s["strip"] and s["seen"] == "1", "Later: the sheet stays closed, the strip stays")
shot("e_strip_light")
js("$('driveStrip').querySelector('button').click();1")
check(state()["sheet"], "the strip opens the sheet again")

# 3. linked, then the hour ends
js("DRV.tok='tok';DRV.exp=Date.now()+3600000;DRV.fold={t:DRV.tag,r:'folder12345',k:1,p:'p12345',v:Date.now()};driveSay('idle');1")
s = state()
check(not s["sheet"] and not s["strip"], "linked: the sheet and the strip go")
js("driveDead();1")
wait(lambda: False, 4.5)
s = state()
check(s["strip"] and not s["sheet"], "the hour ended: the strip only")
shot("e_expired_light")
js("window.__w=[];$('driveStrip').querySelector('button').click();1")
check(js("__w.length") == 1 and not state()["sheet"], "and its button links again at once")

# 4. a restart with the older code keeps Google Drive; the sheet does not open again
load(link(k))
s = state()
check(s["on"] and s["card"] and s["pk"] == PK, f"after a restart the older code still has Google Drive ({s})")
wait(lambda: False, 5)
check(not state()["sheet"], "the sheet opens by itself once for a room")

# 5. the office turns it off
js("DRV.tok='tok';DRV.exp=Date.now()+3600000;DRV.fold={t:DRV.tag,r:'folder12345',k:1,p:'p12345',v:Date.now()};window.__it={st:0,meta:{sealed:true},blob:new Blob(['x']),id:'x1'};1")
check(js("driveFirst(__it)") is True, "linked: originals go through Google Drive")
hello("chan", pk=PK, dr=0)
s = state()
check(s["off"] and not s["strip"] and not s["kept"], f"dr:0: a plain line, no strip ({s})")
check(js("driveFirst(__it)") is False, "and originals go over the line")
shot("e_off_light")
hello("chan", pk=PK, dr=1)
check(not state()["off"] and js("driveFirst(__it)") is True, "on again: the line goes away")

# 6. no pin: never; the GPS page: never
k2 = bridge.new_key()
load(link(k2, pin=False), fresh=True)
hello("chan", pk=PK, dr=1)
s = state()
check(not s["on"] and not s["kept"], "without a pinned computer dr is not believed")
k3 = bridge.new_key()
load(link(k3, "&m=gps"), fresh=True)
hello("chan", pk=PK, dr=1)
check(not state()["on"], "the GPS page does not take photos through Google Drive")

# 7. a code with d=1, dark, in English; then the older code of the same room does not lose it
k4 = bridge.new_key()
load(link(k4, f"&d=1&pk={PK}", lang="en"), fresh=True)
js("1")
check(wait(lambda: state()["sheet"], 12), "a code with Google Drive: the sheet opens too")
load(link(k4, lang="en"))
check(state()["on"], "an older code of the same room opened later does not take Google Drive away")

# 8. in another app's browser there is no button that cannot work
js("DRV.calm=true;driveSay('inapp');keep('biruni-drive-seen-'+ROOM,null);driveSheetOpen();1")
check(js("$('driveSheet').querySelector('.primary').classList.contains('hide')&&$('driveStrip').lastChild.classList.contains('hide')") is True,
      "in another app's browser: the advice, without a button")
shot("e_inapp_en")

# the server says dr only after the panel has said which
srv = type("S", (), {})()
srv.__dict__.update(bridge_config=b'{"pk":"x"}', eod_hour=18, ladder=None, drive_on=None)
for v, want in ((None, None), (True, 1), (False, 0)):
    srv.drive_on = v
    d = json.loads(server.PhotoServer._bridge_config_bytes(srv))
    check(d.get("dr") == want and ("dr" in d) == (want is not None), f"drive_on={v}: dr={want}")

print("\nFAILED: " + "; ".join(failures) if failures else "\nALL PASSED")
view.setParent(None)
os._exit(1 if failures else 0)
