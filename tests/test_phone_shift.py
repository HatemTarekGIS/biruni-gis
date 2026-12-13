r"""Shift mode on the phone page (QWebEngine): markers only for an office that understands them, the screen lock,
no-fix / hidden / killed gaps (none for the camera), out-of-hours pause, the 12 h cap, refusal without sharing,
the dim cover, the queue keeping a shift's points, and no CSP violations.

Run:  engine\bin\python-qgis.bat tests\test_phone_shift.py
"""
import base64
import json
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

from biruni.field_photos import bridge, bundle, drive_page, handover, server  # noqa: E402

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


print("=== Phone shift mode (QWebEngine) ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_phone_shift_")

try:
    key = bridge.new_key()
    sk_b64, pin = bridge.identity(key)
    hk = handover.HandoverKey(os.path.join(work, "cert1"))
    hk2 = handover.HandoverKey(os.path.join(work, "cert2"))

    bridge.RELAYS = ()
    bridge.LEGACY_RELAYS = ()
    bridge.MQTT = ()
    bridge.LEGACY_MQTT = ()
    bridge.NTFY = ""
    bridge.OWN = ""

    raw_page = bridge.phone_page(server.all_phone_texts())
    csp_page = bridge.with_csp(raw_page, connect=(drive_page.API,), frames=(drive_page.HELPER,))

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
    csp_errors = []

    def _on_console(lv, msg, ln, src):
        print("  js:", msg, ln, flush=True)
        if "Content Security Policy" in msg:
            csp_errors.append(msg)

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

    def ajs(expr, timeout=20):
        page.runJavaScript(
            "window.__r=undefined;(async()=>{try{window.__r=JSON.stringify(await (%s))}"
            "catch(e){window.__r=JSON.stringify('error '+(e&&e.stack||e))}})()" % expr
        )
        wait(lambda: js("window.__r!==undefined") is True, timeout)
        v = js("window.__r")
        return json.loads(v) if isinstance(v, str) else None

    check(load_page(), "phone page loaded with strict CSP")
    check(wait(lambda: js("typeof shiftStart==='function' && !!ROOM") is True, 10), "shift mode is in the page")

    # Test doubles: the policy mode, the clock, the send path, the screen lock and visibility.
    ajs(r"""(async()=>{
     localStorage.clear();
     window.MODE='live';plMode=()=>window.MODE;
     window.ADV=0;const realNow=NOW;NOW=()=>realNow()+window.ADV;
     window.REALSEND=sendPos;window.SENT=[];sendPos=async(p,force)=>{window.SENT.push(JSON.parse(JSON.stringify(p)))};
     window.LOCKS=0;window.LOCKMODE='ok';window.LASTLOCK=null;
     const mk=()=>{const l=new EventTarget();l.released=false;
      l.release=async()=>{if(l.released)return;l.released=true;l.dispatchEvent(new Event('release'))};return l};
     Object.defineProperty(navigator,'wakeLock',{configurable:true,value:{request:async()=>{
      window.LOCKS++;if(window.LOCKMODE==='refuse'){const e=new Error('no');e.name='NotAllowedError';throw e}
      window.LASTLOCK=mk();return window.LASTLOCK}}});
     window.VIS='visible';
     Object.defineProperty(document,'visibilityState',{configurable:true,get:()=>window.VIS});
     window.setVis=v=>{window.VIS=v;document.dispatchEvent(new Event('visibilitychange'))};
     SHIFT.room=null;SM_CAP=false;
     return true})()""")

    # 1. without sm:1 from the office no marker is sent (an older office would not understand it)
    r = ajs(r"""(async()=>{window.SENT=[];const ok=shiftStart(false);await new Promise(r=>setTimeout(r,50));
     const n=window.SENT.filter(p=>p.g).length;shiftStop('user');return {ok,n}})()""")
    check(r == {"ok": True, "n": 0}, f"without sm:1 no markers are sent ({r})")

    # 2. start: a start event, the lock taken, the card says the shift is on, positions tagged
    r = ajs(r"""(async()=>{setSmCap(true);window.SENT=[];window.LOCKS=0;
     const ok=shiftStart(false);await new Promise(r=>setTimeout(r,50));
     const ev=window.SENT.filter(p=>p.g===2);
     const p=shiftTag({id:DEVID,lat:30,lon:31,t:NOW()});
     return {ok,ev:ev.map(e=>e.ev+'/'+e.why),sh:SHIFT.sh,locks:window.LOCKS,
      btn:$('shiftBtn').textContent,tag:p.sh===SHIFT.sh&&p.src==='web',hs:shiftHs().sf,
      stored:!!kept('biruni-sm-'+ROOM)}})()""")
    check(isinstance(r, dict) and r["ok"] and r["ev"] == ["start/user"] and len(r["sh"]) == 8,
          f"start sends a start event with a fresh shift id ({r})")
    check(isinstance(r, dict) and r["locks"] >= 1 and r["tag"] and r["hs"] == 1 and r["stored"],
          "the screen lock is taken, positions carry the shift id, status says sf=1, sm is remembered")

    # 3. the lock is released (the system took it): it is asked again
    r = ajs(r"""(async()=>{const before=window.LOCKS;await window.LASTLOCK.release();
     await new Promise(r=>setTimeout(r,900));return window.LOCKS-before})()""")
    check(r == 1, f"a released screen lock is asked again ({r})")

    # 4. the phone refuses the lock: a warning
    r = ajs(r"""(async()=>{window.LOCKMODE='refuse';SHIFT.lock=null;await shiftWake();
     const w=$('shiftWarn');const out={vis:!w.classList.contains('hide'),txt:w.textContent};
     window.LOCKMODE='ok';await shiftWake();out.cleared=w.classList.contains('hide');return out})()""")
    check(isinstance(r, dict) and r["vis"] and "refused" in r["txt"] and r["cleared"],
          f"a refused lock shows a warning, cleared once it works again ({r})")

    # 5. no fix for over 60 s: a 'nofix' gap
    r = ajs(r"""(async()=>{window.SENT=[];SHIFT.lastFix=NOW();window.ADV+=75000;shiftOnFix();
     await new Promise(r=>setTimeout(r,30));
     return window.SENT.filter(p=>p.g===1).map(p=>p.why+':'+Math.round(p.dur/1000))})()""")
    check(r == ["nofix:75"], f"75 s without a fix becomes a nofix gap ({r})")

    # 6. hidden 40 s: a 'hidden' gap; hidden 5 s: none; the camera for 90 s: none
    r = ajs(r"""(async()=>{window.SENT=[];pending=null;
     setVis('hidden');window.ADV+=40000;setVis('visible');
     setVis('hidden');window.ADV+=5000;setVis('visible');
     pending={fix:null,at:NOW()};setVis('hidden');window.ADV+=90000;setVis('visible');pending=null;
     await new Promise(r=>setTimeout(r,30));
     return window.SENT.filter(p=>p.g===1).map(p=>p.why+':'+Math.round(p.dur/1000))})()""")
    check(r == ["hidden:40"], f"only the 40 s hide is a gap, not a short one nor the camera ({r})")

    # 7. outside work hours: paused (no tags), then resumed by itself
    r = ajs(r"""(async()=>{window.SENT=[];window.MODE='off';shiftPolicyTick(NOW());
     const paused=SHIFT.paused,tagged=!!shiftTag({lat:1,lon:1}).sh;
     window.MODE='live';shiftPolicyTick(NOW());await new Promise(r=>setTimeout(r,30));
     return {paused,tagged,after:SHIFT.paused,ev:window.SENT.filter(p=>p.g===2).map(e=>e.ev)}})()""")
    check(r == {"paused": True, "tagged": False, "after": False, "ev": ["pause", "resume"]},
          f"outside hours the shift pauses and resumes by itself ({r})")

    # 8. a reload while the shift is on: it shows as interrupted; resume sends a 'killed' gap
    r = ajs(r"""(async()=>{shiftSave();const st=JSON.parse(kept('biruni-shift-'+ROOM));
     Object.assign(SHIFT,{on:false,room:null,interrupted:false});SHIFT.lock=null;
     shiftLoad();const intr=SHIFT.interrupted;shiftDraw();const btn=$('shiftBtn').textContent;
     window.SENT=[];window.ADV+=300000;shiftStart(true);await new Promise(r=>setTimeout(r,30));
     return {saved:st.on===1,intr,btn,sameId:SHIFT.sh===st.sh,
      sent:window.SENT.filter(p=>p.g).map(p=>p.g===1?p.why:p.ev)}})()""")
    check(isinstance(r, dict) and r["saved"] and r["intr"] and r["btn"] == "Resume" and r["sameId"]
          and r["sent"] == ["killed", "resume"], f"after a reload the shift resumes with a 'killed' gap ({r})")

    # 9. the shift ends by itself after 12 h
    r = ajs(r"""(async()=>{window.SENT=[];SHIFT.since=NOW()-12*3600000-1;shiftPolicyTick(NOW());
     await new Promise(r=>setTimeout(r,30));
     return {on:SHIFT.on,ev:window.SENT.filter(p=>p.g===2).map(e=>e.ev+'/'+e.why),saved:kept('biruni-shift-'+ROOM)||''}})()""")
    check(r == {"on": False, "ev": ["end/cap"], "saved": ""}, f"12 h cap ends the shift ({r})")

    # 10. the mode is off (no consent, no sharing): a shift cannot start
    r = ajs(r"""(async()=>{window.MODE='off';window.SENT=[];const ok=shiftStart(false);
     const out={ok,on:SHIFT.on,sent:window.SENT.length,hidden:$('shiftCard').classList.contains('hide')};
     window.MODE='live';return out})()""")
    check(r == {"ok": False, "on": False, "sent": 0, "hidden": True}, f"no shift without location sharing ({r})")

    # 11. the dim cover: shown on demand, a tap shows the page
    r = ajs(r"""(async()=>{shiftStart(false);$('shiftDimBtn').click();const d=$('shiftDim');
     const shown=!d.classList.contains('hide'),txt=$('shiftDimTxt').textContent;d.click();
     const out={shown,txt:txt.indexOf('tap')>=0,gone:d.classList.contains('hide')};shiftStop('user');
     out.off=d.classList.contains('hide');return out})()""")
    check(r == {"shown": True, "txt": True, "gone": True, "off": True}, f"the dim cover works ({r})")

    # 12. the queue: a shift keeps every point and its markers, even once paused (live mode drops older ones)
    r = ajs(r"""(async()=>{await LAD.init();LAD._items=[];LAD.db=null;
     const realCap=LAD.cap;LAD.tick=()=>{};
     shiftStart(false);
     for(let i=0;i<30;i++)await LAD.push({id:DEVID,lat:30+i*1e-4,lon:31,t:NOW()+i,sh:SHIFT.sh,src:'web'});
     SHIFT.paused=true;await LAD.push({id:DEVID,g:2,ev:'pause',why:'hours',sh:SHIFT.sh,t:NOW()});
     const during=LAD._items.length;
     shiftStop('user');await LAD.push({id:DEVID,lat:1,lon:1,t:NOW()});
     return {during,after:LAD._items.length}})()""")
    check(r == {"during": 31, "after": 32}, f"shift points and markers stay queued until sent ({r})")

    # 13. the real send path: a marker passes dead reckoning untouched and does not become its last fix
    r = ajs(r"""(async()=>{const cap=[],realPush=LAD.push,realCapOn=LAD.cap;LAD.push=async pt=>{cap.push(pt)};LAD.cap=true;
     shiftStart(false);DR.reset();const t=NOW();
     await window.REALSEND({id:DEVID,lat:30,lon:31,t:t},true);
     await window.REALSEND({id:DEVID,g:1,dur:5000,why:'nofix',sh:SHIFT.sh,t:t+10},true);
     const p=DR.predict(t+20);LAD.push=realPush;LAD.cap=realCapOn;shiftStop('user');
     return {n:cap.filter(x=>x.g===1).length,finite:Number.isFinite(p.lat)}})()""")
    check(r == {"n": 1, "finite": True}, f"markers go out and dead reckoning keeps the real fix ({r})")
    check(not csp_errors, f"no CSP violations ({csp_errors[:2]})")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
