r"""Phone page directions tests (Task 05, QWebEngine).

Covers:
1. navDist / navBrg against an independent Python haversine and initial bearing.
2. The job's place becomes the target: card, name, distance; "waiting" before a fix.
3. No compass and not moving: no fake north - the arrows hide and the bearing is given as text (directions card
   and guide card).
4. Compass heading drives the arrow; a turned screen is corrected; the GPS course is used while walking.
5. Arrival within max(10 m, accuracy): message, vibration, once per target; re-armed after moving away.
6. "Guide me here" pins the target (kept across reloads), "Stop guiding" clears it.
7. Maps links appear only on tap, carry only the coordinates, rel noopener noreferrer; one-time privacy note.
8. guide.opt.nav = false hides the maps links; the nearest guide point is the target when there is no job.
9. Zero CSP violations; the page still has one script and one style.

Run:  engine\bin\python-qgis.bat tests\test_phone_nav.py
"""
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from qgis.PyQt.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402
from qgis.PyQt.QtWebEngineCore import (  # noqa: E402
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
)
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

from biruni.field_photos import bridge, drive_page, handover, page_nav, server  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app = QApplication.instance() or QApplication(sys.argv)

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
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


def py_dist(a, b):
    r = 6371008.8
    f1, f2 = math.radians(a[0]), math.radians(b[0])
    df, dl = f2 - f1, math.radians(b[1] - a[1])
    h = math.sin(df / 2) ** 2 + math.cos(f1) * math.cos(f2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


def py_brg(a, b):
    f1, f2, dl = math.radians(a[0]), math.radians(b[0]), math.radians(b[1] - a[1])
    y = math.sin(dl) * math.cos(f2)
    x = math.cos(f1) * math.sin(f2) - math.sin(f1) * math.cos(f2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


print("=== Directions Feature 4 Test (QWebEngine) ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_nav_")
try:
    en = page_nav.texts(lambda s: s)
    check(all(k in en for k in ("navDir", "navOpen", "navPin", "navUnpin", "navTarget", "navArrived", "navNote", "navCal")),
          "page_nav.texts exposes the directions strings")

    key = bridge.new_key()
    sk_b64, pin = bridge.identity(key)
    hk = handover.HandoverKey(os.path.join(work, "cert"))
    bridge.RELAYS = ()
    bridge.LEGACY_RELAYS = ()
    bridge.MQTT = ()
    bridge.LEGACY_MQTT = ()
    bridge.NTFY = ""
    bridge.OWN = ""

    raw_page = bridge.phone_page(server.all_phone_texts())
    csp_page = bridge.with_csp(raw_page, connect=(drive_page.API,), frames=(drive_page.HELPER,))
    check(len(re.findall(r"<script\b", csp_page)) == 1 and len(re.findall(r"<style\b", csp_page)) == 1,
          "the phone page still has one script and one style")
    check(csp_page.count('id="navCard"') == 1, "the directions card is in the page once")

    class _OfflineInterceptor(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            host = info.requestUrl().host().lower()
            if host and host not in ("127.0.0.1", "localhost"):
                info.block(True)

    profile = QWebEngineProfile()
    interceptor = _OfflineInterceptor()
    profile.setUrlRequestInterceptor(interceptor)
    page = QWebEnginePage(profile)
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
    csp_errors, js_errors = [], []

    def _on_console(lv, msg, ln, src):
        if "Content Security Policy" in msg:
            csp_errors.append(msg)
        if "Uncaught" in msg:
            js_errors.append(f"{msg} @{ln}")

    page.javaScriptConsoleMessage = _on_console
    full_link = f"https://photos.biruni-gis.com/p/#k={key}&i={pin}&l=en&d=1&pk={hk.public}"

    def load_page():
        ready = []
        page.loadFinished.connect(ready.append)
        page.setHtml(csp_page, QUrl(full_link))
        ok = wait(lambda: bool(ready), 15)
        try:
            page.loadFinished.disconnect(ready.append)
        except Exception:
            pass
        return ok

    def js(code):
        box = []
        page.runJavaScript(code, box.append)
        wait(lambda: bool(box), 10)
        return box[0] if box else None

    def jj(code):
        v = js("JSON.stringify((()=>{%s})())" % code)
        return json.loads(v) if isinstance(v, str) else None

    check(load_page(), "phone page loaded in QWebEngine with strict CSP")
    check(wait(lambda: js("typeof navJob==='function'&&typeof navDraw==='function'&&!!document.getElementById('navCard')") is True, 10),
          "directions hooks and card are present")
    # make the page testable: stub vibrate and toast, and let the card live outside the hidden work area
    js("window.__vib=[];navigator.vibrate=p=>{window.__vib.push(p);return true};"
       "window.__toasts=[];const _t=toast;toast=s=>{window.__toasts.push(s);try{_t(s)}catch(e){}};"
       "try{localStorage.removeItem(navPinKey());localStorage.removeItem('biruni-nav-note')}catch(e){}"
       "NAV.pin=null;fix=null;compass=null;")

    # ---- 1. maths ----------------------------------------------------------------------------------------------
    pairs = [((30.0444, 31.2357), (29.9792, 31.1342)), ((24.7136, 46.6753), (21.4858, 39.1925)),
             ((0.0, 0.0), (0.0, 1.0)), ((51.5007, -0.1246), (40.6892, -74.0445)), ((-33.8568, 151.2153), (-33.8523, 151.2108))]
    bad = []
    for a, b in pairs:
        r = jj(f"return [navDist({{lat:{a[0]},lon:{a[1]}}},{{lat:{b[0]},lon:{b[1]}}}),navBrg({{lat:{a[0]},lon:{a[1]}}},{{lat:{b[0]},lon:{b[1]}}})]")
        dd, bb = py_dist(a, b), py_brg(a, b)
        if not r or abs(r[0] - dd) > max(0.01, dd * 1e-9) or abs(((r[1] - bb + 540) % 360) - 180) > 1e-6:
            bad.append((a, b, r, dd, bb))
    check(not bad, f"navDist / navBrg match the Python haversine and initial bearing ({bad})")

    # ---- 2. job target ------------------------------------------------------------------------------------------
    T_LAT, T_LON = 30.0500, 31.2400
    r = jj("navJob({id:'j1',title:'Pump station 7',loc:[%r,%r]});navDraw();"
           "return {hid:$('navCard').classList.contains('hide'),to:$('navTo').textContent,tx:$('navText').textContent,"
           "inCap:$('navCard').previousElementSibling&&$('navCard').previousElementSibling.id}" % (T_LON, T_LAT))
    check(r and not r["hid"] and r["to"] == "Target: Pump station 7" and r["tx"] == "Waiting for the location…",
          f"a job with a place shows the directions card, its name, and waiting before a fix ({r})")
    check(r and r["inCap"] == "capCard", f"the directions card sits right after the job card ({r and r['inCap']})")
    r = jj("navJob({id:'j2',title:'No place'});navDraw();return $('navCard').classList.contains('hide')")
    check(r is True, "a job without a place hides the card")
    r = jj("navJob({id:'j3',title:'Bad',loc:[400,95]});navDraw();return $('navCard').classList.contains('hide')")
    check(r is True, "a job with an impossible place hides the card")

    # ---- 3. no compass, not moving ----------------------------------------------------------------------------------
    ME = (30.0400, 31.2300)
    exp_b = py_brg(ME, (T_LAT, T_LON))
    r = jj("navJob({id:'j1',title:'Pump station 7',loc:[%r,%r]});fix={lat:%r,lon:%r,acc:6,speed:0,heading:null,t:Date.now()};"
           "compass=null;navDraw();return {tx:$('navText').textContent,arr:$('navArrow').parentNode.classList.contains('hide')}"
           % (T_LON, T_LAT, ME[0], ME[1]))
    check(r and r["arr"] is True and r["tx"].endswith(" · %d°" % round(exp_b)) and "Pump station 7" in r["tx"],
          f"no compass and standing still: the arrow hides and the bearing is text ({r}, want {round(exp_b)}°)")
    r = jj("setGuide({v:7,items:[{k:'pt',c:[%r,%r],n:'Valve'}]});fix={lat:%r,lon:%r,acc:6,speed:0,heading:null,t:Date.now()};"
           "compass=null;$('guideCard').classList.remove('hide');drawGuide();"
           "return {tx:$('gtext').textContent,arr:$('garrow').parentNode.classList.contains('hide')}"
           % (T_LON, T_LAT, ME[0], ME[1]))
    check(r and r["arr"] is True and re.search(r" · \d+°$", r["tx"] or ""),
          f"the guide card no longer assumes north without a compass ({r})")

    # ---- 4. heading sources -----------------------------------------------------------------------------------------
    r = jj("compass=90;navScreenAngle=()=>0;navDraw();return {t:$('navArrow').style.transform,"
           "hid:$('navArrow').parentNode.classList.contains('hide'),tx:$('navText').textContent}")
    check(r and not r["hid"] and r["t"] == "rotate(%ddeg)" % round(exp_b - 90) and "°" not in r["tx"],
          f"with a compass the arrow turns by bearing - heading ({r}, want {round(exp_b - 90)})")
    r = jj("compass=90;navScreenAngle=()=>90;navDraw();return $('navArrow').style.transform")
    check(r == "rotate(%ddeg)" % round(exp_b - 180), f"a turned screen (90°) is corrected ({r})")
    r = jj("compass=null;navScreenAngle=()=>0;fix=Object.assign({},fix,{speed:1.6,heading:45});navDraw();"
           "return {t:$('navArrow').style.transform,hid:$('navArrow').parentNode.classList.contains('hide')}")
    check(r and not r["hid"] and r["t"] == "rotate(%ddeg)" % round(exp_b - 45),
          f"while walking the GPS course turns the arrow ({r})")
    r = jj("compass=null;fix=Object.assign({},fix,{speed:0.3,heading:45});navDraw();"
           "return $('navArrow').parentNode.classList.contains('hide')")
    check(r is True, "the GPS course is ignored when standing still")

    # ---- 5. arrival -----------------------------------------------------------------------------------------------
    r = jj("window.__vib=[];window.__toasts=[];NAV.arrived={};fix={lat:%r,lon:%r,acc:4,speed:0,heading:null,t:Date.now()};"
           "navDraw();navDraw();return {arr:!$('navArr').classList.contains('hide'),txt:$('navArr').textContent,"
           "vib:window.__vib.length,toasts:window.__toasts.filter(s=>s==='You have arrived').length}"
           % (T_LAT + 0.00005, T_LON))  # about 5.5 m away
    check(r and r["arr"] and r["txt"] == "You have arrived" and r["vib"] == 1 and r["toasts"] == 1,
          f"within 10 m: arrival message, one vibration, one toast ({r})")
    r = jj("window.__vib=[];fix={lat:%r,lon:%r,acc:25,speed:0,heading:null,t:Date.now()};navDraw();"
           "return {arr:!$('navArr').classList.contains('hide'),vib:window.__vib.length}" % (T_LAT + 0.0002, T_LON))
    check(r and r["arr"] and r["vib"] == 0, f"poor accuracy widens the arrival circle without a second buzz ({r})")
    r = jj("window.__vib=[];fix={lat:%r,lon:%r,acc:4,speed:0,heading:null,t:Date.now()};navDraw();"
           "fix={lat:%r,lon:%r,acc:4,speed:0,heading:null,t:Date.now()};navDraw();"
           "return {arr:!$('navArr').classList.contains('hide'),vib:window.__vib.length}"
           % (T_LAT + 0.001, T_LON, T_LAT, T_LON))
    check(r and r["arr"] and r["vib"] == 1, f"after walking away and back, arrival buzzes again ({r})")
    r = jj("window.__vib=[];NAV.arrived={};fix={lat:%r,lon:%r,acc:80,speed:0,heading:null,t:Date.now()};navDraw();"
           "return {arr:!$('navArr').classList.contains('hide'),vib:window.__vib.length}" % (T_LAT + 0.00005, T_LON))
    check(r and not r["arr"] and r["vib"] == 0, f"a fix worse than 50 m never announces arrival ({r})")
    r = jj("window.__vib=[];NAV.arrived={};fix={lat:%r,lon:%r,acc:200,speed:0,heading:null,t:Date.now()};navDraw();"
           "return {arr:!$('navArr').classList.contains('hide'),vib:window.__vib.length}" % (T_LAT + 0.0004, T_LON))
    check(r and not r["arr"] and r["vib"] == 0, f"a 45 m distance is never 'arrived', whatever the accuracy ({r})")
    r = jj("window.__vib=[];NAV.arrived={};fix={lat:%r,lon:%r,acc:4,speed:0,heading:null,t:Date.now()};navDraw();"
           "fix={lat:%r,lon:%r,acc:4,speed:0,heading:null,t:Date.now()};navDraw();"
           "fix={lat:%r,lon:%r,acc:4,speed:0,heading:null,t:Date.now()};navDraw();return window.__vib.length"
           % (T_LAT + 0.00005, T_LON, T_LAT + 0.0002, T_LON, T_LAT, T_LON))
    check(r == 1, f"stepping 22 m out and back does not buzz again ({r})")

    # ---- 6. pin ---------------------------------------------------------------------------------------------------
    r = jj("fix={lat:%r,lon:%r,acc:6,speed:0,heading:null,t:Date.now()};navDraw();const b0=$('navPin').textContent;"
           "$('navPin').click();const k=JSON.parse(localStorage.getItem(navPinKey())||'null');"
           "navJob(null);navDraw();return {b0:b0,b1:$('navPin').textContent,k:k,hid:$('navCard').classList.contains('hide'),"
           "to:$('navTo').textContent}" % ME)
    check(r and r["b0"] == "Guide me here" and r["b1"] == "Stop guiding" and r["k"] and abs(r["k"]["lat"] - T_LAT) < 1e-9
          and not r["hid"] and r["to"] == "Target: Pump station 7",
          f"'Guide me here' pins the target, keeps it, and it stays without a job ({r})")
    r = jj("$('navPin').click();setGuide({v:8,items:[]});navDraw();return {hid:$('navCard').classList.contains('hide'),"
           "k:localStorage.getItem(navPinKey())}")
    check(r and r["hid"] and not r["k"], f"'Stop guiding' clears the pin ({r})")
    r = jj("navJob({id:'jA',title:'A',loc:[%r,%r]});NAV.pin=null;navSave();$('navPin').click();const p1=!!NAV.pin;"
           "navJob({id:'jA',title:'A',loc:[%r,%r]});const p2=!!NAV.pin;navJob({id:'jB',title:'B',loc:[%r,%r]});"
           "return {p1:p1,p2:p2,p3:!!NAV.pin,k:localStorage.getItem(navPinKey())}" % (T_LON, T_LAT, T_LON, T_LAT, T_LON + 0.01, T_LAT))
    check(r and r["p1"] and r["p2"] and not r["p3"] and not r["k"],
          f"a pin stays while its job is open and is dropped when another job opens ({r})")
    r = jj("navJob({id:'jC',title:'Tank $& $1',loc:[%r,%r]});fix={lat:%r,lon:%r,acc:6,speed:0,heading:null,t:Date.now()};"
           "navDraw();return {to:$('navTo').textContent,tx:$('navText').textContent}" % (T_LON, T_LAT, T_LAT + 0.01, T_LON))
    check(r and r["to"] == "Target: Tank $& $1" and "Tank $& $1" in r["tx"], f"names with $ patterns show as typed ({r})")
    js("navJob(null);NAV.pin=null;navSave();")

    # ---- 7. maps links --------------------------------------------------------------------------------------------
    r = jj("navJob({id:'j1',title:'Pump station 7',loc:[%r,%r]});navDraw();const before=$('navLinks').classList.contains('hide')"
           "&&$('navLinks').children.length===0;$('navOpen').click();const box=$('navLinks');"
           "return {before:before,shown:!box.classList.contains('hide'),note:box.querySelector('.navnote')&&box.querySelector('.navnote').textContent,"
           "links:[...box.querySelectorAll('a')].map(a=>({h:a.getAttribute('href'),rel:a.rel,tg:a.target,t:a.textContent}))}"
           % (T_LON, T_LAT))
    ll = "%.6f,%.6f" % (T_LAT, T_LON)
    gl = [x for x in (r or {}).get("links", []) if x["h"].startswith("https://www.google.com/maps/dir/")]
    check(r and r["before"] and r["shown"], f"no link exists until the button is tapped ({r and r['before']})")
    check(gl and gl[0]["h"] == "https://www.google.com/maps/dir/?api=1&destination=" + ll and gl[0]["tg"] == "_blank",
          f"the Google Maps link carries the destination coordinates ({gl})")
    r2 = jj("navJob({id:'j2',title:'Other',loc:[%r,%r]});navDraw();const box=$('navLinks');"
           "return {shown:!box.classList.contains('hide'),g:[...box.querySelectorAll('a')].map(a=>a.getAttribute('href')).filter(h=>h.indexOf('google')>0)}"
           % (T_LON + 0.01, T_LAT))
    ll2 = "%.6f,%.6f" % (T_LAT, T_LON + 0.01)
    check(r2 and (not r2["shown"] or (r2["g"] and r2["g"][0].endswith(ll2))), f"open links follow a new target ({r2})")
    js("navJob({id:'j1',title:'Pump station 7',loc:[%r,%r]});navDraw();" % (T_LON, T_LAT))
    check(r and all(x["rel"] == "noopener noreferrer" for x in r["links"]) and all("Pump" not in x["h"] for x in r["links"]),
          "every link is rel=noopener noreferrer and carries no name, only coordinates")
    check(r and r["note"] == en["navNote"], f"the first time, the privacy note is shown ({r and r['note']})")
    r = jj("const a=$('navLinks').querySelector('a');a.addEventListener('click',e=>e.preventDefault());a.click();"
           "return localStorage.getItem('biruni-nav-note')")
    check(r == "1", "tapping a link remembers that the note was seen")
    r = jj("$('navLinks').classList.add('hide');$('navOpen').click();return !!$('navLinks').querySelector('.navnote')")
    check(r is False, "the note is shown only once")
    r = jj("const ua=navigator.userAgent;return navLinksFor({lat:%r,lon:%r}).map(x=>x[0])" % (T_LAT, T_LON))
    check(r and all(ll in h for h in r), f"navLinksFor builds only coordinate links ({r})")

    # ---- 8. office switch and guide point --------------------------------------------------------------------------
    r = jj("setGuide({v:9,items:[],opt:{nav:false}});navDraw();return {open:$('navOpen').classList.contains('hide'),"
           "links:$('navLinks').classList.contains('hide'),card:$('navCard').classList.contains('hide')}")
    check(r and r["open"] and r["links"] and not r["card"], f"guide.opt.nav=false hides the maps links but keeps directions ({r})")
    r = jj("setGuide({v:10,items:[],opt:{nav:true}});navDraw();return $('navOpen').classList.contains('hide')")
    check(r is False, "guide.opt.nav=true shows the maps button again")
    r = jj("navJob(null);setGuide({v:11,items:[{k:'pt',c:[31.2310,30.0405],n:'Near'},{k:'pt',c:[31.30,30.10],n:'Far'},"
           "{k:'line',c:[[[31.23,30.04],[31.24,30.05]]]}]});fix={lat:%r,lon:%r,acc:6,speed:0,heading:null,t:Date.now()};"
           "navDraw();return {to:$('navTo').textContent,hid:$('navCard').classList.contains('hide')}" % ME)
    check(r and not r["hid"] and r["to"] == "Target: Near", f"without a job, the nearest guide point is the target ({r})")

    # ---- 9. CSP ---------------------------------------------------------------------------------------------------
    wait(lambda: False, 1)
    check(not csp_errors, f"zero CSP violations ({csp_errors})")
    check(not js_errors, f"no uncaught script errors ({js_errors})")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
