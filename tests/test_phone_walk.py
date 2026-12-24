r"""Walk traverse on the phone page (QWebEngine, fake BiruniNative): `walk:1` goes to the app only when all three gates hold
(the office's wk:1, the office's SIGNED policy walk:1 at the effective mode "1" and not as a vehicle, an app with walk1);
a walk shift has its own consent; the forecast line and the saving-mode button come from the shift JSON `fc`; the state
letters q / w / h / r are words; walk items travel only to an office that said wk:1; Safari and an old app are untouched;
the trial recorder card (cap wrec1) starts, stops, shares and deletes through the bridge op walkRec; no CSP violations.

Run:  engine\bin\python-qgis.bat tests\test_phone_walk.py [picture folder]
"""
import json
import os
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

from cryptography.hazmat.primitives import serialization  # noqa: E402
from qgis.PyQt.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402
from qgis.PyQt.QtWebEngineCore import (  # noqa: E402
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
)
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402
from qgis.PyQt.QtWebEngineWidgets import QWebEngineView  # noqa: E402

from biruni.field_photos import bridge, drive_page, handover, policy, server  # noqa: E402
from biruni.field_photos.ladder import b64u, unb64u  # noqa: E402
from biruni.field_photos.recipients import canonical, sign_with  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app = QApplication.instance() or QApplication(sys.argv)

PIC_DIR = sys.argv[1] if len(sys.argv) > 1 else ""
failures = []
T0 = time.time()


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg + (f"  [{time.time() - T0:.0f}s]" if os.environ.get("WALK_TIMES") else ""), flush=True)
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


print("=== Phone page: walk traverse, forecast, recorder (QWebEngine, fake BiruniNative) ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_phone_walk_")

try:
    key = bridge.new_key()
    sk_b64, pin = bridge.identity(key)
    office_pub = b64u(serialization.load_der_private_key(unb64u(sk_b64), None).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
    other_key = bridge.new_key()
    hk = handover.HandoverKey(os.path.join(work, "cert1"))
    cert = os.path.join(work, "cert-pol")

    bridge.RELAYS = ()
    bridge.LEGACY_RELAYS = ()
    bridge.MQTT = ()
    bridge.LEGACY_MQTT = ()
    bridge.NTFY = ""
    bridge.OWN = ""

    texts = server.all_phone_texts()
    raw_page = bridge.phone_page(texts)
    csp_page = bridge.with_csp(raw_page, connect=(drive_page.API,), frames=(drive_page.HELPER,))

    class _OfflineInterceptor(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            host = info.requestUrl().host().lower()
            if host and host not in ("127.0.0.1", "localhost"):
                info.block(True)

    profile = QWebEngineProfile()
    interceptor = _OfflineInterceptor()
    profile.setUrlRequestInterceptor(interceptor)
    view = QWebEngineView()
    page = QWebEnginePage(profile, view)
    view.setPage(page)
    view.resize(420, 900)
    if QApplication.platformName() == "offscreen":   # never a window on a real screen; offscreen the page then counts as visible
        view.show()
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
    csp_errors = []

    def _on_console(lv, msg, ln, src):
        print("  js:", msg, ln, flush=True)
        if "Content Security Policy" in msg:
            csp_errors.append(msg)

    page.javaScriptConsoleMessage = _on_console

    full_link = f"https://photos.biruni-gis.com/p/#k={key}&i={pin}&l=en&d=1&pk={hk.public}"

    def load_page(link=full_link):
        ready = []
        page.loadFinished.connect(ready.append)
        page.setHtml(csp_page, QUrl(link))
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

    def signed_policy(walk=None, veh=None, mode="1", signer_key=None):
        policy.set_policy(cert, mode=mode, veh=veh, walk=walk)
        pl = policy.signed(cert, key)
        if signer_key is not None:
            ip, sig = sign_with(bridge.identity(signer_key)[0], pl["l"], prefix=policy.SIGN_PREFIX)
            pl = {"l": pl["l"], "ip": ip, "is": sig}
        return pl

    check(load_page(), "phone page loaded with strict CSP")
    check(wait(lambda: js("typeof appHello==='function' && typeof setWkCap==='function' && !!ROOM") is True, 10),
          "the walk path is in the page")

    IDLE = "while(APP.busy||APP.cb.size)await new Promise(r=>setTimeout(r,50));"
    SLEEP = "const SLEEP=ms=>new Promise(r=>setTimeout(r,ms));"
    ALLCAPS = ['gnss1', 'share1', 'send1', 'veh1', 'walk1', 'wrec1', 'fc1']

    # a fake app like NativeBridge.kt, recording every request
    ajs(r"""(async()=>{
     localStorage.clear();
     window.MODE='1';plMode=()=>window.MODE;
     window.PUSHED=[];
     Object.defineProperty(navigator,'wakeLock',{configurable:true,value:{request:async()=>{
      const l=new EventTarget();l.released=false;l.release=async()=>{};return l}}});
     const F={log:[],q:[],shift:{on:false,paused:false,running:false},sendOk:true,native:false,walkOk:true,walkWhy:'',
      caps:%s,
      rec:{on:false,el:0,fixes:0,steps:0,bytes:0,wake:true,why:'',have:false,size:0,sensors:[]},recErr:'',shareOk:true};window.F=F;
     F.handle=m=>{switch(m.op){
      case 'hello':return {ok:true,api:1,app:'0.6.0',shift:F.shift,caps:F.caps};
      case 'shiftStart':
       F.shift={on:true,paused:false,running:true,rt:m.rt,sh:m.sh,since:Date.now(),lastFix:0,mode:m.mode,
        kind:m.send?m.kind:'person',native:F.sendOk&&!!m.send,st:'q',wait:0,okAt:0,walk:!!(m.walk&&F.walkOk),fc:null};
       const r={ok:true,shift:F.shift,battery:true,send:m.send?F.sendOk:false};
       if(m.walk!==undefined)r.walk=!!(F.walkOk);if(m.walk&&!F.walkOk&&F.walkWhy)r.walkWhy=F.walkWhy;return r;
      case 'shiftStop':F.shift={on:false,paused:false,running:false};return {ok:true};
      case 'shiftPolicy':return {ok:true};
      case 'sendTo':return {ok:true};
      case 'drain':return {ok:true,items:F.q.filter(x=>x.i>m.after).slice(0,m.max),native:F.native?true:undefined};
      case 'ack':F.acked=m.upto;F.q=F.q.filter(x=>x.i>m.upto);return {ok:true,n:1};
      case 'work':return {ok:true,notify:true,keep:true};
      case 'shiftSaver':
       if(F.saverErr)return {ok:false,err:F.saverErr};
       F.shift=Object.assign({},F.shift,{fc:Object.assign({},F.shift.fc||{},{sav:!!m.on})});return {ok:true,saver:!!m.on,shift:F.shift};
      case 'walkFix':return F.fixNull?null:(F.fixErr?{ok:false,err:F.fixErr}:{ok:true,est:F.est});
      case 'walkRec':
       if(m.cmd==='state')return Object.assign({ok:true},F.rec);
       if(m.cmd==='start'){if(F.recErr)return {ok:false,err:F.recErr};
        F.rec=Object.assign({},F.rec,{on:true,el:5000,fixes:3,steps:11,bytes:2048,wake:m.wake!==false,why:'',have:false,size:0});return Object.assign({ok:true},F.rec)}
       if(m.cmd==='stop'){F.rec=Object.assign({},F.rec,{on:false,why:F.stopWhy||'user',have:true,size:123456,bytes:123456});return Object.assign({ok:true},F.rec)}
       if(m.cmd==='share'){return F.shareOk?{ok:true}:{ok:false,err:'none'}}
       if(m.cmd==='delete'){if(F.rec.on)return {ok:false,err:'busy'};F.rec=Object.assign({},F.rec,{have:false,size:0,bytes:0});return Object.assign({ok:true},F.rec)}
       return {ok:false,err:'args'};
      default:return {ok:false,err:'op'}}};
     window.BiruniNative={onmessage:null,postMessage(s){const m=JSON.parse(s);F.log.push(m);
      setTimeout(()=>{const r=F.handle(m);if(r&&this.onmessage)this.onmessage({data:JSON.stringify(Object.assign({id:m.id},r))})},5)},
      tick(x){this.onmessage({data:JSON.stringify(Object.assign({ev:'tick',queued:F.q.length,shift:F.shift},x||{}))})}};
     await LAD.init();LAD.db=null;LAD._items=[];LAD.tick=()=>{};LAD.cap=true;
     const realPush=LAD.push.bind(LAD);LAD.push=async p=>{window.PUSHED.push(JSON.parse(JSON.stringify(p)));await realPush(p)};
     const realKeep=LAD.keep.bind(LAD);LAD.keep=async p=>{window.PUSHED.push(JSON.parse(JSON.stringify(p)));return await realKeep(p)};
     SHIFT.room=null;SM_CAP=false;VT_CAP=false;WK_CAP=false;APP.ok=false;APP.rtRoom=null;
     await appHello();return true})()""" % json.dumps(ALLCAPS))
    r = ajs("({ok:APP.ok,caps:APP.caps,walk:appWalkCap(),fc:appFcCap()})")
    check(r == {"ok": True, "caps": ALLCAPS, "walk": True, "fc": True}, f"the page reads walk1, wrec1 and fc1 ({r})")

    START = r"""(async()=>{shiftStop('user');await new Promise(r=>setTimeout(r,60));F.log.length=0;
     shiftStart(false);await new Promise(r=>setTimeout(r,200));
     const m=F.log.filter(x=>x.op==='shiftStart').pop();const w=SHIFT.walk;
     const warn=$('shiftWarn').textContent;
     shiftStop('user');await new Promise(r=>setTimeout(r,60));return {m,w,warn}})()"""

    def started():
        return ajs(START)

    ajs(f"""(async()=>{{ID.ip={json.dumps(office_pub)};keep('biruni-tun-'+ROOM,'quiet-fox-123');return true}})()""")
    pl_walk = signed_policy(walk=True)
    r = ajs(f"plTake({json.dumps(pl_walk)})")
    check(r is True, f"a signed policy with walk:1 is taken ({r})")
    check(ajs("plGet().lst.walk") == 1, "the page keeps walk:1 of the signed policy")

    # ---- 1. an old office (no wk:1): no walk key, even with everything else in place
    r = started()
    check(isinstance(r, dict) and r["m"].get("op") == "shiftStart" and "walk" not in r["m"] and r["w"] is False,
          f"an office without wk:1: shiftStart carries no walk ({sorted(r['m']) if isinstance(r, dict) else r})")

    # ---- 2. wk:1 from the office's hello: sticky per link
    r = ajs(r"""(async()=>{hello({t:'hello',wk:1,vt:1,nl:1,now:Date.now()},'signed');return {cap:WK_CAP,kept:kept('biruni-wk-'+ROOM)}})()""")
    check(r == {"cap": True, "kept": "1"}, f"a hello with wk:1 turns the capability on, sticky per link ({r})")
    r = ajs(r"""(async()=>{WK_CAP=false;SHIFT.room=null;shiftLoad();const a=WK_CAP;
     localStorage.removeItem('biruni-wk-'+ROOM);WK_CAP=true;SHIFT.room=null;shiftLoad();const b=WK_CAP;
     hello({t:'hello',wk:1,now:Date.now()},'signed');return {a,b,again:WK_CAP}})()""")
    check(r == {"a": True, "b": False, "again": True}, f"it survives a reload and is per link ({r})")
    r = ajs(r"""(async()=>{WK_CAP=false;const j=null;setWkCap(false);const off=WK_CAP;setWkCap(true);return {off,on:WK_CAP}})()""")
    check(r == {"off": False, "on": True}, "setWkCap(false) turns nothing on")

    # ---- 3. all three gates: walk:1 goes to the app, with a plain walk shift
    r = started()
    check(isinstance(r, dict) and r["m"].get("walk") == 1 and r["m"].get("mode") == "1" and r["w"] is True,
          f"office wk:1 + signed walk:1 + mode 1 + app walk1: shiftStart carries walk:1 ({r and r['m'].get('walk')})")
    check(isinstance(r, dict) and r["m"].get("kind") == "person", "a walk shift is a person's shift")

    # ---- 4. every missing gate: no walk key, the shift starts as it does today
    def without(setup, why, none_ok=False):
        ajs(f"(async()=>{{{setup};return true}})()")
        r = started()
        m = r.get("m") if isinstance(r, dict) else None
        ok = isinstance(r, dict) and r["w"] is False and (m is None if none_ok else (m.get("op") == "shiftStart" and "walk" not in m))
        check(ok, f"{why}: the shift starts without walk" if not none_ok else f"{why}: the app is not asked to start")
        ajs(r"""(async()=>{WK_CAP=true;window.MODE='1';F.caps=%s;APP.caps=F.caps.slice();return true})()""" % json.dumps(ALLCAPS))

    without("WK_CAP=false", "the office did not say wk:1")
    without("F.caps=['gnss1','share1','send1','veh1','wrec1','fc1'];APP.caps=F.caps.slice()", "an app without walk1")
    without("window.MODE='live'", "mode live (not 1)")
    without("window.MODE='5'", "mode 5")
    without("window.MODE='off'", "mode off", True)
    without("APP.ok=false;APP.caps=[]", "no app at all (the page's own path)", True)
    ajs("(async()=>{APP.ok=true;APP.caps=F.caps.slice();return true})()")
    pl_plain = signed_policy(walk=False)
    ajs(f"plTake({json.dumps(pl_plain)})")
    r = started()
    check(isinstance(r, dict) and "walk" not in r["m"], "a signed policy without walk: no walk")
    pl_veh = signed_policy(veh=True)
    ajs(f"plTake({json.dumps(pl_veh)})")
    r = started()
    check(isinstance(r, dict) and "walk" not in r["m"] and r["m"].get("kind") == "vehicle", "a vehicle policy: no walk, a vehicle")
    pl_walk = signed_policy(walk=True)
    ajs(f"plTake({json.dumps(pl_walk)})")

    # ---- 5. the flag cannot be forged
    pl_base = signed_policy(walk=False)
    pl_good = signed_policy(walk=True)
    forged = dict(pl_base, l=pl_good["l"])
    other = signed_policy(walk=True, signer_key=other_key)
    bad2 = json.loads(pl_good["l"])
    bad2["walk"] = 2
    l2 = canonical(bad2)
    ip2, sig2 = sign_with(bridge.identity(key)[0], l2, prefix=policy.SIGN_PREFIX)
    odd = {"l": l2, "ip": ip2, "is": sig2}
    ajs(f"plTake({json.dumps(pl_base)})")
    for name, pl in (("walk added after signing", forged), ("walk signed by another identity", other),
                     ("a walk value other than 1", odd), ("an unsigned policy", {"l": pl_good["l"]})):
        r = ajs(f"plTake({json.dumps(pl)})")
        check(r is False and ajs("appWalk()") is False, f"{name}: refused, the walk gate stays closed ({r})")
    r = started()
    check(isinstance(r, dict) and "walk" not in r["m"], "after every forgery there is no walk")
    r = ajs(f"plTake({json.dumps(pl_good)})")
    check(r is True and ajs("appWalk()") is True, f"the signed policy with walk:1 is taken ({r})")

    # ---- 6. the answers of the app: the phone could not do it, and why
    for why, word in (("perm", "physical activity"), ("sensor", "record steps"), ("", "")):
        ajs(f"(async()=>{{F.walkOk=false;F.walkWhy={json.dumps(why)};return true}})()")
        r = started()
        txt = r["warn"] if isinstance(r, dict) else ""
        check(isinstance(r, dict) and r["w"] is False and (word in txt if word else txt == ""),
              f"the app cannot walk ({why or 'no reason'}): an ordinary shift, the person is told ({txt[:60]})")
    ajs("(async()=>{F.walkOk=true;F.walkWhy='';return true})()")
    r = ajs(r"""(async()=>{""" + SLEEP + r"""shiftStop('user');await SLEEP(60);shiftStart(false);await SLEEP(200);
     const out={walk:SHIFT.walk,txt:$('shiftVeh').textContent,hidden:$('shiftVeh').classList.contains('hide')};return out})()""")
    check(isinstance(r, dict) and r["walk"] is True and not r["hidden"] and "Finding the position" in r["txt"],
          f"a walk shift shows the line from the first moment ({r})")

    # ---- 7. state letters q / w / h / r as words
    r = ajs(r"""(async()=>{""" + SLEEP + r"""const out={};
     for(const s of ['q','w','h','r','m','zz']){F.shift=Object.assign({},F.shift,{st:s,wait:2,okAt:0});BiruniNative.tick();await SLEEP(80);
      out[s]=$('shiftVeh').textContent}return out})()""")
    check(isinstance(r, dict) and "Finding the position" in r["q"] and r["w"].startswith("Walking") and r["h"].startswith("Here (standing")
          and r["r"].startswith("Riding") and "2 waiting" in r["w"], f"q, w, h and r are words ({r})")
    check(isinstance(r, dict) and r["zz"].startswith("2 waiting"), "an unknown state letter shows no state word")
    check(isinstance(r, dict) and not any(c.isdigit() and "%" in r[k] for k in r for c in r[k]), "no percentage anywhere in the walk line")
    # the count of closing fixes the steps do not explain (wn): shown only when it is a whole number of 1 to 999
    r = ajs(r"""(async()=>{""" + SLEEP + r"""const out={};
     for(const w of [0,3,999,1000,-1,2.5,'4',null,true]){F.shift=Object.assign({},F.shift,{st:'w',wait:0,okAt:0,wn:w});BiruniNative.tick();await SLEEP(80);
      out[String(w)]={wn:SHIFT.wn,txt:$('shiftVeh').textContent}}
     F.shift=Object.assign({},F.shift,{wn:0});BiruniNative.tick();await SLEEP(60);return out})()""")
    warn_txt = "farther from the previous one than the counted steps explain"
    check(isinstance(r, dict) and r["0"]["wn"] == 0 and warn_txt not in r["0"]["txt"] and r["3"]["wn"] == 3 and warn_txt in r["3"]["txt"]
          and "(3)" in r["3"]["txt"] and r["999"]["wn"] == 999 and warn_txt in r["999"]["txt"],
          f"a walk line says how many fixes the steps do not explain, only when there are some ({r and {x: r[x]['wn'] for x in r}})")
    check(isinstance(r, dict) and all(r[x]["wn"] == 0 and warn_txt not in r[x]["txt"] for x in ("1000", "-1", "2.5", "4", "null", "true")),
          "a count that is too big, negative, fractional, text, null or a boolean is taken as none")

    # ---- 8. the forecast line and the saving-mode button
    def tick_fc(fc, caps_ok=True, kind="person"):
        return ajs(r"""(async()=>{""" + SLEEP + r"""F.shift=Object.assign({},F.shift,{kind:%s,fc:%s});BiruniNative.tick();await SLEEP(100);
         const f=$('shiftFc'),b=$('shiftSavBtn');return {fc:f.textContent,fcHidden:f.classList.contains('hide'),warn:f.classList.contains('warn'),
         btn:b.textContent,btnHidden:b.classList.contains('hide')}})()""" % (json.dumps(kind), json.dumps(fc)))

    tnow = int(time.time() * 1000)
    r = tick_fc({"end": tnow + 3 * 3600000, "sh": tnow + 5 * 3600000, "say": True, "sav": False})
    check(isinstance(r, dict) and "battery may run out around" in r["fc"] and not r["fcHidden"] and r["warn"]
          and r["btn"] == "Saving mode" and not r["btnHidden"], f"won't last: the line, the amber note and the button ({r})")
    r = tick_fc({"end": tnow + 9 * 3600000, "sh": tnow + 5 * 3600000, "say": False, "sav": False})
    check(isinstance(r, dict) and "should last until the shift ends" in r["fc"] and r["btnHidden"] and not r["warn"],
          f"will last: the reassuring line, no button ({r})")
    r = tick_fc({"end": 0, "sh": 0, "say": False, "sav": False})
    check(isinstance(r, dict) and r["fcHidden"] and r["btnHidden"], f"nothing known: no line, no button ({r})")
    r = tick_fc({"end": tnow + 3 * 3600000, "sh": tnow + 5 * 3600000, "say": True, "sav": True})
    check(isinstance(r, dict) and "Saving mode is on" in r["fc"] and r["btn"] == "Normal mode" and not r["btnHidden"],
          f"saving mode on: the line says so, the button goes back ({r})")
    r = tick_fc({"end": "soon", "sh": -4, "say": "yes", "sav": 1})
    check(isinstance(r, dict) and r["fcHidden"] and r["btnHidden"], f"values from the app are checked ({r})")
    r = tick_fc({"end": tnow + 3 * 3600000, "sh": tnow + 5 * 3600000, "say": True, "sav": False}, kind="vehicle")
    check(isinstance(r, dict) and not r["fcHidden"] and r["btnHidden"], f"a vehicle gets the forecast but no saving button ({r})")
    ajs("(async()=>{F.shift=Object.assign({},F.shift,{kind:'person'});return true})()")
    r = tick_fc({"end": tnow + 3 * 3600000, "sh": tnow + 5 * 3600000, "say": True, "sav": False})
    r = ajs(r"""(async()=>{""" + SLEEP + r"""F.log.length=0;$('shiftSavBtn').click();await SLEEP(250);
     const c=F.log.filter(x=>x.op==='shiftSaver');return {n:c.length,on:c[0]&&c[0].on,btn:$('shiftSavBtn').textContent,
      fc:$('shiftFc').textContent,sav:SHIFT.fc&&SHIFT.fc.sav}})()""")
    check(isinstance(r, dict) and r["n"] == 1 and r["on"] is True and r["btn"] == "Normal mode" and r["sav"] is True
          and "Saving mode is on" in r["fc"], f"the button asks the app and the card follows the answer ({r})")
    r = ajs(r"""(async()=>{""" + SLEEP + r"""F.log.length=0;$('shiftSavBtn').click();await SLEEP(250);
     const c=F.log.filter(x=>x.op==='shiftSaver');return {on:c[0]&&c[0].on,sav:SHIFT.fc&&SHIFT.fc.sav}})()""")
    check(r == {"on": False, "sav": False}, f"a second tap goes back to the normal mode ({r})")
    r = ajs(r"""(async()=>{""" + SLEEP + r"""F.saverErr='vehicle';const before=SHIFT.fc.sav;$('shiftSavBtn').click();await SLEEP(250);
     const t=document.getElementById('toast');F.saverErr='';return {same:SHIFT.fc.sav===before,toast:t?t.textContent:''}})()""")
    check(isinstance(r, dict) and r["same"] is True, f"an error from the app leaves the mode as it was ({r})")
    ajs("(async()=>{F.shift=Object.assign({},F.shift,{fc:null});BiruniNative.tick();return true})()")

    # ---- 9. the consent: a walk records more, so it asks on its own, inside the app only
    ajs("(async()=>{$('consSheet').classList.add('hide');return true})()")
    r = ajs(r"""(async()=>{const lst=plGet().lst;
     keep('biruni-cons-'+ROOM,JSON.stringify({seq:lst.seq,mode:'1',hh:plHoursKey(lst.hours),a:true,t:NOW()}));
     const needsApp=plNeedsConsent(lst,'1');
     const caps=APP.caps.slice();APP.caps=['gnss1','send1'];const needsNoWalkApp=plNeedsConsent(lst,'1');
     const wasOk=APP.ok;APP.ok=false;const needsNoApp=plNeedsConsent(lst,'1');APP.ok=wasOk;APP.caps=caps;
     const plain=Object.assign({},lst);delete plain.walk;const needsPlain=plNeedsConsent(plain,'1');
     plOpenConsent(false);const txt=$('consLimit').textContent;
     return {needsApp,needsNoWalkApp,needsNoApp,needsPlain,txt}})()""")
    check(isinstance(r, dict) and r["needsApp"] is True and r["needsNoWalkApp"] is False and r["needsNoApp"] is False and r["needsPlain"] is False,
          f"a walk needs its own consent, only in an app that can walk ({r and {k: r[k] for k in r if k != 'txt'}})")
    check(isinstance(r, dict) and all(w in r["txt"] for w in ("steps", "turning", "screen is locked", "office", "Withdrawing")),
          f"the walk consent text says what is recorded ({r and r['txt'][:80]})")
    r = ajs(r"""(async()=>{const rp=put;window.PUTS=[];put=async o=>{window.PUTS.push(o);return rp(o)};
     try{await recordConsent(true)}catch(e){}put=rp;const c=consGet();return {walk:c&&c.walk,a:c&&c.a,needs:plNeedsConsent(plGet().lst,'1')}})()""")
    check(r == {"walk": 1, "a": True, "needs": False}, f"accepting stores the walk flag with the consent ({r})")
    r = ajs(r"""(async()=>{const c=window.PUTS.pop();
     const t=await c.blob.slice(0,4).text();const body=JSON.parse((await c.blob.text()).slice(4));return {t,walk:body.walk,mode:body.mode}})()""")
    check(r == {"t": "BCN1", "walk": 1, "mode": "1"}, f"the consent record carries walk:1 ({r})")
    ajs("(async()=>{$('consSheet').classList.add('hide');return true})()")

    # ---- 10. walk items travel only to an office that said wk:1
    def drain_items():
        return ajs(r"""(async()=>{""" + SLEEP + IDLE + r"""window.PUSHED=[];F.acked=undefined;
         const sh=SHIFT.sh||'abcdef12';
         F.q=[{i:1,k:0,sh:sh,b:{lat:30,lon:31,acc:5,t:2000}},
              {i:2,k:4,sh:sh,b:{g:4,t:3000,d:2000,i:1,c:0,e:0,n:3,h:90,s:'AQID',z:[0.7,0],f:0}},
              {i:3,k:5,sh:sh,b:{g:5,t:4000,sc:12,bat:80,chg:false}}];
         await appDrain();""" + IDLE + r"""return {kinds:window.PUSHED.map(p=>p.g||0),acked:F.acked,left:F.q.length}})()""")
    ajs("(async()=>{SM_CAP=true;WK_CAP=false;return true})()")
    r = drain_items()
    check(r == {"kinds": [0], "acked": 3, "left": 0}, f"without wk:1 the positions go and the walk items are dropped, all acked ({r})")
    ajs("(async()=>{WK_CAP=true;return true})()")
    r = drain_items()
    check(r == {"kinds": [0, 4, 5], "acked": 3, "left": 0}, f"with wk:1 the walk items are relayed in order ({r})")


    # ---- 10b. a photo under a poor sky: the step-placed position (walkShot) ----
    EST = {"lat": 24.70012, "lon": 46.70011, "r": 4.5, "sh": "AbCd1234", "i": 2, "n": 21, "age": 95.4}
    def shot(meta, p, est=EST, wk=True, caps=None, extra=""):
        return ajs(r"""(async()=>{window.MODE='1';WK_CAP=%s;APP.ok=true;APP.caps=%s;F.log.length=0;F.est=%s;F.fixErr='';F.fixNull=false;%s
         const meta=%s,p=%s;const used=await walkShot(meta,p);
         return {used,meta:JSON.parse(JSON.stringify(meta)),calls:F.log.filter(x=>x.op==='walkFix').length}})()""" % (
            "true" if wk else "false", json.dumps(caps if caps is not None else ALLCAPS), json.dumps(est), extra, json.dumps(meta), json.dumps(p)))

    POOR = {"lat": 24.7, "lon": 46.7, "acc": 120.0, "t": 1}
    r = shot({"lat": 24.7, "lon": 46.7, "acc": 120.0, "fix_age": 80, "kind": "x"}, POOR)
    m = r["meta"] if isinstance(r, dict) else {}
    check(isinstance(r, dict) and r["used"] is True and r["calls"] == 1 and m["lat"] == EST["lat"] and m["lon"] == EST["lon"]
          and m["acc"] == 4.5 and m["fix_age"] == 95 and m["ws"] == {"v": 1, "sh": "AbCd1234", "i": 2, "n": 21, "r": 4.5, "age": 95.4,
                                                                   "raw": [24.7, 46.7, 120.0]}, f"a poor fix is replaced by the estimate, with ws ({m})")
    r = shot({"lat": 24.7, "lon": 46.7, "acc": 20.0, "fix_age": 10, "kind": "x"}, {"lat": 24.7, "lon": 46.7, "acc": 20.0, "t": 1})
    check(isinstance(r, dict) and r["used"] is False and r["calls"] == 0 and r["meta"] == {"lat": 24.7, "lon": 46.7, "acc": 20.0, "fix_age": 10, "kind": "x"},
          f"a good fix (30 s, 50 m) is left exactly as it is and the app is not asked ({r})")
    for why, meta_, p_ in (("too old", {"lat": 24.7, "lon": 46.7, "acc": 20.0, "fix_age": 31}, {"acc": 20.0}),
                           ("too coarse", {"lat": 24.7, "lon": 46.7, "acc": 50.5, "fix_age": 5}, {"acc": 50.5})):
        r = shot(meta_, p_)
        check(isinstance(r, dict) and r["used"] is True and r["calls"] == 1, f"a fix that is {why} counts as poor")
    r = shot({"lat": 24.7, "lon": 46.7, "acc": 50, "fix_age": 30, "kind": "x"}, {"acc": 50})
    check(isinstance(r, dict) and r["used"] is False, "the limits themselves (30 s, 50 m) are still good")
    for why, kw in (("an office without wk:1", {"wk": False}), ("an app without walk1", {"caps": ["gnss1", "send1"]}),
                    ("an indoor fix", {"extra": "indoorFix={lat:1,lon:1};room={id:'r1'};"})):
        r = shot({"lat": 24.7, "lon": 46.7, "acc": 120.0, "fix_age": 80}, POOR, **kw)
        check(isinstance(r, dict) and r["used"] is False and r["calls"] == 0 and r["meta"] == {"lat": 24.7, "lon": 46.7, "acc": 120.0, "fix_age": 80},
              f"{why}: the photo keeps the page's own fix")
        ajs("(async()=>{indoorFix=null;room=null;return true})()")
    r = shot({"lat": 24.7, "lon": 46.7, "acc": 120.0, "fix_age": 80, "unit": "U1", "level": 2}, POOR)
    check(isinstance(r, dict) and r["used"] is False, "a photo with a room code (indoor) is never step-placed")
    r = shot({"lat": 24.7, "lon": 46.7, "acc": 120.0, "fix_age": 80}, POOR, est=dict(EST, r=None, i=None, age=None))
    m = r["meta"] if isinstance(r, dict) else {}
    check(isinstance(r, dict) and r["used"] is True and "acc" not in m and m["ws"]["r"] is None and m["ws"]["i"] is None and "age" not in m["ws"]
          and m["fix_age"] == 80, f"no radius from the app: no accuracy is invented ({m})")
    for why, est in (("a latitude out of range", dict(EST, lat=95)), ("a text longitude", dict(EST, lon="46.7")), ("a bad shift id", dict(EST, sh="../x")),
                     ("a negative step count", dict(EST, n=-3)), ("too many steps", dict(EST, n=40000)), ("a fractional segment", dict(EST, i=1.5)),
                     ("a negative radius", dict(EST, r=-1)), ("no estimate", None)):
        r = shot({"lat": 24.7, "lon": 46.7, "acc": 120.0, "fix_age": 80}, POOR, est=est)
        check(isinstance(r, dict) and r["used"] is False and r["meta"] == {"lat": 24.7, "lon": 46.7, "acc": 120.0, "fix_age": 80},
              f"an answer of the app with {why} is ignored")
    # k (the fixes behind the estimate, 0 to 6) and el (its 95 percent ellipse): kept in a known shape, a bad one is left out and the rest stays
    r = shot({"lat": 24.7, "lon": 46.7, "acc": 120.0, "fix_age": 80}, POOR, est=dict(EST, k=4, el=[12.34, 4.06, 77.7]))
    w_ = r["meta"]["ws"] if isinstance(r, dict) and "ws" in r["meta"] else {}
    check(w_.get("k") == 4 and w_.get("el") == [12.3, 4.1, 77.7] and w_.get("r") == 4.5, f"the app's k and ellipse go with the photo ({w_})")
    for kk in (0, 6):
        r = shot({"lat": 24.7, "lon": 46.7, "acc": 120.0, "fix_age": 80}, POOR, est=dict(EST, k=kk))
        check(isinstance(r, dict) and r["meta"]["ws"].get("k") == kk, f"k = {kk} is kept")
    for why, extra_ in (("k = 7", dict(k=7)), ("k = -1", dict(k=-1)), ("k = 2.5", dict(k=2.5)), ("a text k", dict(k="3")), ("a null k", dict(k=None))):
        r = shot({"lat": 24.7, "lon": 46.7, "acc": 120.0, "fix_age": 80}, POOR, est=dict(EST, **extra_))
        check(isinstance(r, dict) and r["used"] is True and "k" not in r["meta"]["ws"] and r["meta"]["ws"]["r"] == 4.5,
              f"{why}: dropped, the photo is still step-placed")
    for why, el in (("a short one", [1, 2]), ("minor above major", [4, 5, 10]), ("a bearing of 180", [4, 2, 180]), ("a negative axis", [-1, -2, 10]),
                    ("a text axis", ["4", 2, 10]), ("a huge axis", [100001, 5, 10]), ("not a list", "abc"), ("a null", None)):
        r = shot({"lat": 24.7, "lon": 46.7, "acc": 120.0, "fix_age": 80}, POOR, est=dict(EST, k=4, el=el))
        check(isinstance(r, dict) and r["used"] is True and "el" not in r["meta"]["ws"] and r["meta"]["ws"].get("k") == 4,
              f"an ellipse that is {why} is dropped, k and the estimate stay")
    r = shot({"lat": 24.7, "lon": 46.7, "acc": 120.0, "fix_age": 80}, POOR, est=dict(EST, r=None, k=2, el=[5, 3, 20]))
    check(isinstance(r, dict) and r["used"] is True and "el" not in r["meta"]["ws"] and r["meta"]["ws"]["k"] == 2,
          "an ellipse with no radius is not sent (it belongs to the radius)")
    r = ajs(r"""(async()=>{const a=dayRow({id:'y1',lat:1,lon:2,t:Date.now(),ws:{v:1,sh:'AbCd1234',i:2,n:5,r:4.0,k:3}},ROOM);
     const b=dayRow({id:'y2',lat:1,lon:2,t:Date.now(),ws:{v:1,sh:'AbCd1234',i:2,n:5,r:4.0,k:9}},ROOM);
     const c=dayRow({id:'y3',lat:1,lon:2,t:Date.now(),ws:{v:1,sh:'AbCd1234',i:2,n:5,r:4.0}},ROOM);return {a:a.sk,b:b.sk,c:c.sk}})()""")
    check(r == {"a": 3, "b": None, "c": None}, f"the photo log keeps k for its Excel wording, a bad one is left out ({r})")
    r = ajs(r"""(async()=>{window.MODE='1';WK_CAP=true;APP.ok=true;APP.caps=F.caps.slice();F.fixNull=true;const meta={lat:1,lon:2,acc:99,fix_age:99};
     const t0=Date.now();const used=await walkShot(meta,{acc:99});F.fixNull=false;return {used,ms:Date.now()-t0,lat:meta.lat}})()""", timeout=30)
    check(isinstance(r, dict) and r["used"] is False and r["ms"] < 5000 and r["lat"] == 1, f"an app that does not answer holds the photo for {r and r['ms']} ms at most")
    r = ajs(r"""(async()=>{F.fixErr='hidden';const meta={lat:1,lon:2,acc:99,fix_age:99};const used=await walkShot(meta,{acc:99});F.fixErr='';return {used,lat:meta.lat}})()""")
    check(r == {"used": False, "lat": 1}, "an app that answers with an error leaves the photo as it was")
    check("await walkShot(meta,p)" in raw_page and raw_page.index("await walkShot(meta,p)") > raw_page.index("meta.gq=gq"),
          "the shutter calls walkShot once the record is built, and only if the function exists")
    r = ajs(r"""(async()=>{const m={id:'x1',lat:1,lon:2,acc:3,t:Date.now(),ws:{v:1,sh:'AbCd1234',i:2,n:5,r:4.55}};const a=dayRow(m,ROOM);
     const b=dayRow({id:'x2',lat:1,lon:2,t:Date.now(),ws:{v:1,sh:'AbCd1234',i:2,n:5,r:null}},ROOM);
     const c=dayRow({id:'x3',lat:1,lon:2,t:Date.now(),ws:'bad'},ROOM);return {a:[a.ps,a.er],b:[b.ps,b.er],c:[c.ps,c.er]}})()""")
    check(r == {"a": [1, 4.6], "b": [1, None], "c": [None, None]}, f"the photo log remembers which photos were placed by steps ({r})")

    # ---- 11. the trial recorder card (cap wrec1)
    ajs("(async()=>{shiftStop('user');await new Promise(r=>setTimeout(r,60));window.MODE='live';return true})()")
    r = ajs(r"""(async()=>{""" + SLEEP + r"""const out={};
     out.hidden0=$('wrBox').classList.contains('hide');GQ.more=false;gqCardDraw();out.closed=$('wrBox').classList.contains('hide');
     GQ.more=true;gqCardDraw();await SLEEP(150);out.open=!$('wrBox').classList.contains('hide');
     out.title=$('wrTitle').textContent;out.txt=$('wrTxt').textContent;out.wake=$('wrWake').checked;out.wakeTxt=$('wrWakeTxt').textContent;
     out.start=$('wrStart').textContent;out.stopHidden=$('wrStop').classList.contains('hide');
     out.shareHidden=$('wrShare').classList.contains('hide');out.delHidden=$('wrDel').classList.contains('hide');
     out.states=F.log.filter(x=>x.op==='walkRec'&&x.cmd==='state').length;return out})()""")
    check(isinstance(r, dict) and r["closed"] and r["open"] and r["title"] == "Walking trial recording" and r["wake"] is True
          and r["start"] == "Start recording" and r["stopHidden"] and r["shareHidden"] and r["delHidden"] and r["states"] >= 1,
          f"behind More options the recorder card shows, asks the app for its state ({r})")
    check(isinstance(r, dict) and "Nothing is sent" in r["txt"] and "Complete recording" in r["wakeTxt"], "the card says nothing leaves the phone")
    r = ajs(r"""(async()=>{""" + SLEEP + r"""F.log.length=0;$('wrWake').checked=false;$('wrStart').click();await SLEEP(300);
     const m=F.log.filter(x=>x.op==='walkRec'&&x.cmd==='start')[0];
     return {wake:m&&m.wake,live:$('wrLive').textContent,stop:!$('wrStop').classList.contains('hide'),start:$('wrStart').classList.contains('hide'),
      wakeDis:$('wrWake').disabled,msg:$('wrMsg').classList.contains('hide')}})()""")
    check(isinstance(r, dict) and r["wake"] is False and "11 steps" in r["live"] and "3 GPS fixes" in r["live"] and "0:05" in r["live"]
          and "2 KB" in r["live"] and r["stop"] and r["start"] and r["wakeDis"] and r["msg"],
          f"start sends the switch, then the live counts and a Stop button ({r})")
    ajs(r"""(async()=>{F.rec=Object.assign({},F.rec,{el:125000,fixes:100,steps:140,bytes:3145728});return true})()""")
    r = wait(lambda: (js("$('wrLive').textContent") or "") if "140" in (js("$('wrLive').textContent") or "") else None, 10)
    check(isinstance(r, str) and "2:05" in r and "140 steps" in r and "3.0 MB" in r, f"the line follows the app by itself while open ({r})")
    r = ajs(r"""(async()=>{""" + SLEEP + r"""F.stopWhy='time';$('wrStop').click();await SLEEP(350);
     return {msg:$('wrMsg').textContent,kept:$('wrLive').textContent,share:!$('wrShare').classList.contains('hide'),
      del:!$('wrDel').classList.contains('hide'),start:$('wrStart').textContent,wakeDis:$('wrWake').disabled}})()""")
    check(isinstance(r, dict) and "60 minutes" in r["msg"] and "121 KB" in r["kept"] and r["share"] and r["del"]
          and r["start"] == "Record again" and not r["wakeDis"], f"stop: the reason in words, the saved size, share and delete ({r})")
    r = ajs(r"""(async()=>{""" + SLEEP + r"""F.log.length=0;$('wrShare').click();await SLEEP(250);
     const ok=F.log.some(x=>x.op==='walkRec'&&x.cmd==='share');const m1=$('wrMsg').classList.contains('hide');
     F.shareOk=false;$('wrShare').click();await SLEEP(250);F.shareOk=true;
     return {ok,m1,msg:$('wrMsg').textContent,bad:$('wrMsg').classList.contains('bad')}})()""")
    check(isinstance(r, dict) and r["ok"] and r["m1"] and "nothing to share" in r["msg"] and r["bad"], f"share, and a plain message when there is nothing ({r})")
    r = ajs(r"""(async()=>{""" + SLEEP + r"""F.log.length=0;$('wrDel').click();await SLEEP(150);
     const first={n:F.log.filter(x=>x.cmd==='delete').length,txt:$('wrDel').textContent};
     $('wrDel').click();await SLEEP(300);
     return {first,n:F.log.filter(x=>x.cmd==='delete').length,have:$('wrShare').classList.contains('hide'),msg:$('wrMsg').textContent}})()""")
    check(isinstance(r, dict) and r["first"] == {"n": 0, "txt": "Press again to delete"} and r["n"] == 1 and r["have"] and "deleted" in r["msg"],
          f"delete needs a second tap ({r})")
    r = ajs(r"""(async()=>{""" + SLEEP + r"""$('wrDel').classList.remove('hide');F.rec=Object.assign({},F.rec,{have:true,size:5000});WR.st=Object.assign({ok:true},F.rec);wrDraw();
     $('wrDel').click();await SLEEP(60);const t1=$('wrDel').textContent;WR.arm=Date.now()-1;wrDraw();
     return {t1,t2:$('wrDel').textContent}})()""")
    check(isinstance(r, dict) and r["t1"] == "Press again to delete" and r["t2"] == "Delete the file", f"the armed delete times out ({r})")
    for err, word in (("location", "Allow the location"), ("notify", "notifications"), ("steps", "physical activity"),
                      ("sensors", "step sensor"), ("shift", "Stop the shift"), ("gps", "GPS"),
                      ("fgs", "background"), ("zzz", "did not start")):
        r = ajs(r"""(async()=>{""" + SLEEP + f"""F.recErr={json.dumps(err)};WR.st=null;F.rec=Object.assign({{}},F.rec,{{on:false,have:false}});
         wrDraw();$('wrStart').click();for(let i=0;i<150&&!$('wrMsg').textContent;i++)await SLEEP(100);F.recErr='';
         return {{msg:$('wrMsg').textContent,bad:$('wrMsg').classList.contains('bad'),start:!$('wrStart').classList.contains('hide')}}}})()""")
        check(isinstance(r, dict) and word in r["msg"] and r["bad"] and r["start"], f"start refused ({err}): a plain reason ({r})")

    check(ajs("wrErr('busy')") == "A recording is already running.", "the busy answer has its own words")
    if PIC_DIR:
        os.makedirs(PIC_DIR, exist_ok=True)

        def snap(name, setup, target_id):
            ajs(setup)
            wait(lambda: False, 0.4)
            r = js(f"(()=>{{const e=document.getElementById({json.dumps(target_id)});e.scrollIntoView({{block:'center'}});"
                   f"const b=e.getBoundingClientRect();return [b.top,b.height]}})()")
            wait(lambda: False, 0.3)
            view.grab().save(os.path.join(PIC_DIR, name), "PNG")
            return r

        card_setup = r"""(async()=>{""" + SLEEP + r"""window.MODE='1';APP.ok=true;APP.caps=F.caps.slice();
         F.shift={on:true,paused:false,running:true,rt:await appRt(),sh:'abcd1234',since:Date.now()-3600000,lastFix:Date.now(),mode:'1',kind:'person',
          native:true,st:'w',wait:2,okAt:Date.now()-60000,walk:true,fc:{end:Date.now()+3*3600000,sh:Date.now()+5*3600000,say:true,sav:false}};
         BiruniNative.tick();await SLEEP(200);return true})()"""
        rec_setup = r"""(async()=>{""" + SLEEP + r"""F.shift={on:false,paused:false,running:false};BiruniNative.tick();await SLEEP(100);
         F.rec=Object.assign({},F.rec,{on:true,el:125000,fixes:100,steps:140,bytes:3145728,wake:true,have:false});
         GQ.more=true;WR.msg='';gqCardDraw();WR.st=Object.assign({ok:true},F.rec);wrDraw();return true})()"""
        frag = os.environ.get("WALK_STRINGS") or os.path.join(os.path.dirname(ROOT), "..", "walk", "strings_C.json")
        ar = {}
        if os.path.exists(frag):
            with open(frag, encoding="utf-8") as fh:
                ar = json.load(fh).get("ar", {})
        langs = [("en", {})] + ([("ar", ar)] if ar else [])
        dark_js = r"""(()=>{const root=document.documentElement.style,dark=%s;
         for(const k of ['--bg','--card','--text','--dim','--line','--soft','--accent','--ink','--good','--fair','--poor'])root.removeProperty(k);
         const put=q=>{for(const n of q.style)if(n.startsWith('--'))root.setProperty(n,q.style.getPropertyValue(n))};
         for(const ss of document.styleSheets){for(const r of ss.cssRules){
          if(!dark&&r.selectorText===':root')put(r);
          if(dark&&r.conditionText&&r.conditionText.indexOf('prefers-color-scheme')>=0&&r.conditionText.indexOf('dark')>=0)
           for(const q of r.cssRules){if(q.selectorText===':root')put(q)}}}
         document.documentElement.style.colorScheme=dark?'dark':'light';
         if(!window.PICCSS){window.PICCSS=1;document.styleSheets[0].insertRule('.sheet{display:none !important}',0)}return true})()"""
        for lang, mp in langs:
            ajs("(async()=>{const m=%s;if(!window.T0)window.T0=Object.assign({},T);for(const k in window.T0){const v=window.T0[k];T[k]=m[v]||v}"
                "const h=document.documentElement;h.lang=%s;h.dir=%s;return true})()" % (
                    json.dumps(mp, ensure_ascii=False), json.dumps(lang), json.dumps("rtl" if lang == "ar" else "ltr")))
            for theme in ("light", "dark"):
                js(dark_js % ("true" if theme == "dark" else "false"))
                snap(f"phone_walk_shift_{lang}_{theme}.png", card_setup, "shiftCard")
                snap(f"phone_walk_recorder_{lang}_{theme}.png", rec_setup, "wrBox")
        print("pictures in", PIC_DIR, flush=True)

    check(not csp_errors, f"no CSP violations ({csp_errors[:2]})")

    # ---- 12. Safari: no app at all; the page's own shift is exactly as before
    r = ajs(r"""(async()=>{delete window.BiruniNative;APP.ok=false;APP.caps=[];SHIFT.room=null;return {walk:appWalk(),cap:appWalkCap(),fc:appFcCap(),
     box:(gqCardDraw(),$('gqCard').classList.contains('hide')&&!wrOpen()),sav:$('shiftSavBtn').classList.contains('hide')}})()""")
    check(r == {"walk": False, "cap": False, "fc": False, "box": True, "sav": True}, f"without an app: no walk, no forecast, no recorder ({r})")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
os._exit(1 if failures else 0)
