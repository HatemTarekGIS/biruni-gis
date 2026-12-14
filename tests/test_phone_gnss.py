r"""The phone page's location-quality engine (page_gnss.py), in QWebEngine, with a fake BiruniNative:
- motion: still / moving / flat from synthetic devicemotion events, the guidance line, chips, the browser note;
- averaging: readings taken while the phone moves are dropped, the same reading twice counts once, native GNSS fixes
  replace the browser's while they arrive, a restart and the occupation of the receiver (full tracking only while a
  point is recorded);
- gqEstimate against an independent Python computation (r68, r95, ne, rej, drift);
- the app: hello caps, gnssInfo, live events -> chips and advice, errors, stop events, an older app and a plain browser;
- the capability check: start/cancel/result, verdict texts, the copied and shared report has no coordinates;
- the gq record passes server.clean_meta (and bad values are bounded), clean_hs gc, the new reserved columns,
  gnss_quality's field names, and no CSP violations.

Run:  engine\bin\python-qgis.bat tests\test_phone_gnss.py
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

from biruni.algorithms import gnss_quality  # noqa: E402
from biruni.field_photos import bridge, drive_page, handover, page_gnss, server  # noqa: E402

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


def py_median(a):
    s = sorted(a)
    m = len(s) // 2
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2


def py_estimate(pts, dur, raw=None):
    """The honest estimate, computed independently: r68, r95, ne, rej, drift (constants of page_gnss.GQC)."""
    n = len(pts)
    acc_med = py_median([p["acc"] for p in pts])
    neff = min(8.0, 1.0 + dur / 60.0)
    sig = 0.0
    lat0 = py_median([p["lat"] for p in pts])
    lon0 = py_median([p["lon"] for p in pts])
    k = math.cos(math.radians(lat0))
    xs = [(p["lon"] - lon0) * k * 111320 for p in pts]
    ys = [(p["lat"] - lat0) * 110540 for p in pts]
    if n >= 3:
        mx, my = py_median(xs), py_median(ys)
        sig = (1.4826 * py_median([abs(x - mx) for x in xs]) + 1.4826 * py_median([abs(y - my) for y in ys])) / 2
    r68 = max(acc_med * max(0.6, 1 / math.sqrt(neff)), 1.51 * sig)
    drift = False
    if n >= 8:
        h = n // 2

        def centre(sub):
            w = [1.0 / max(p["acc"], 0.1) ** 2 for p in sub]
            return (sum(a * p["lat"] for a, p in zip(w, sub)) / sum(w), sum(a * p["lon"] for a, p in zip(w, sub)) / sum(w))

        c1, c2 = centre(pts[:h]), centre(pts[h:])
        kk = math.cos(math.radians(c1[0]))
        d = math.hypot((c2[1] - c1[1]) * kk * 111320, (c2[0] - c1[0]) * 110540)
        drift = d > max(1.0, 1.0 * acc_med)
    return {"r68": round(r68, 2), "r95": round(2.0 * r68, 2), "ne": round(neff, 2),
            "rej": max(0, (raw if raw is not None else n) - n), "drift": drift}


print("=== Phone page: location quality (QWebEngine, fake BiruniNative) ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_phone_gnss_")

try:
    # ---- the python side, before any page --------------------------------------------------------------
    en = page_gnss.texts(lambda s: s)
    check(all("accuracy" not in v.lower() for k, v in en.items() if k not in ("gqBattery", "gqMeanA")),
          "wording: the English texts never call an estimate 'accuracy' (only the receiver mode is 'high-accuracy')")
    check("{b}" in en["gqEst"] and "{a}" in en["gqHeadEst"] and "{a}" in en["gqHeadPhone"] and "{u}" in en["gqSats"] and "{s}" in en["gqLeft"],
          "the texts keep their placeholders")
    texts = server.all_phone_texts()
    check(all(k in texts[lg] for lg in ("en", "ar", "es", "pt_BR", "fr", "tr", "fa") for k in en),
          "every language has every location-quality text")
    check(texts["ar"]["gqGood"] == "جيد: يمكنك تسجيل النقطة" and texts["ar"]["gqCardTitle"] == "فحص استقبال الهاتف"
          and texts["ar"]["gqRun"] == "ابدأ الفحص" and texts["ar"]["gqAgain"] == "أعِد الفحص" and texts["ar"]["gqMore"] == "خيارات إضافية",
          "Arabic texts are in")
    check("Biruni" in texts["fa"]["gqBrowserNote"], "Persian keeps the Latin name Biruni")
    check("/*MOD:" not in server.PAGE and "id=\"gqBox\"" in server.PAGE and "gqMeta(p)" in server.PAGE,
          "the page is composed with the module, the placeholders are all replaced, gqMeta runs for a photo")

    ok_gq = {"v": 1, "src": "app", "cls": "A", "su": 14, "sv": 31, "l5": 6, "cn": 33.5, "hd": 0.9, "ft": True,
             "r68": 2.4, "r95": 4.8, "ne": 1.5, "rej": 3, "tilt": 12, "fl": ["flat", "lowsky", "moved", "drift"]}
    base = {"id": "abcdef0123456789", "lat": 30.0, "lon": 31.0}
    kept = server.clean_meta(dict(base, gq=ok_gq)).get("gq")
    check(kept == ok_gq, f"clean_meta keeps a good gq record ({kept})")
    check("gq" not in server.clean_meta(base), "no gq, no key")
    check(server.clean_gq(dict(ok_gq, v=2)) is None and server.clean_gq(dict(ok_gq, src="x")) is None
          and server.clean_gq("x") is None and server.clean_gq(None) is None, "a wrong version, source or type is refused")
    bad = server.clean_gq(dict(ok_gq, su=9999, sv="many", l5=-1, cn=900, hd=float("nan"), r68=1e9, r95=True, ne=-2,
                               rej=1.5, tilt=400, cls="Z", ft="yes", fl=["flat", "flat", "bogus", 7, "drift"], extra=1))
    check(bad == {"v": 1, "src": "app", "fl": ["flat", "drift"]}, f"out-of-range values are dropped, flags de-duplicated ({bad})")
    check(server.clean_hs({"d": "devdevdev1", "gc": 3}).get("gc") == 3 and server.clean_hs({"d": "devdevdev1", "gc": 0}).get("gc") == 0
          and "gc" not in server.clean_hs({"d": "devdevdev1", "gc": 9}) and "gc" not in server.clean_hs({"d": "devdevdev1"}),
          "the heartbeat carries gc 0-3 only")
    check({"gnss_class", "gnss_sats", "gnss_l5", "gnss_cn0", "gnss_hdop", "acc68_m", "acc95_m", "gnss_flags"} <= server.RESERVED,
          "the new photo-layer columns cannot be taken by a question")
    found = gnss_quality.detect_fields(["fid", "accuracy_m", "acc95_m", "gnss_sats", "gnss_hdop", "pdop"])
    check(found.get("h_acc") == "acc95_m" and found.get("sats") == "gnss_sats",
          f"gnss_quality finds the phone's 95% column and satellite count first ({found})")

    key = bridge.new_key()
    sk_b64, pin = bridge.identity(key)
    hk = handover.HandoverKey(os.path.join(work, "cert1"))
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
    js_errors = []

    def _on_console(lv, msg, ln, src):
        print("  js:", msg, ln, flush=True)
        if "Content Security Policy" in msg:
            csp_errors.append(msg)
        if "Uncaught" in msg:
            js_errors.append(msg)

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
    check(wait(lambda: js("typeof gqMotion==='function' && typeof appHello==='function' && !!ROOM") is True, 10),
          "the location-quality module is in the page")

    SLEEP = "const SLEEP=ms=>new Promise(r=>setTimeout(r,ms));"

    # ---- 1. a plain browser: motion chips, guidance, the note; no card, no app calls --------------------
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     localStorage.clear();window.FT=1e9;gqNow=()=>window.FT;
     const sample=(i,o)=>{window.FT+=30;gqMotion(Object.assign({accelerationIncludingGravity:{x:0.01*Math.sin(i),y:9.8,z:0.2*Math.cos(i)},
       rotationRate:{alpha:1,beta:1,gamma:1}},o||{}))};
     fix={lat:30.05,lon:31.2,acc:30,alt:20,heading:null,speed:0,t:Date.now()};
     for(let i=0;i<70;i++)sample(i);
     await SLEEP(350);
     const hidden=()=>$('gqBox').classList.contains('hide');
     const still={fresh:gqMotionFresh(),still:gqStill(),tilt:gqTilt(),advice:gqAdvice(),box:!hidden(),
      stillChip:$('gqChipStill').className,upChip:$('gqChipUp').className,note:$('gqNote').textContent,adv:$('gqAdv').textContent,
      labels:[$('gqStillTxt').textContent,$('gqUpTxt').textContent],
      sats:$('gqSats').classList.contains('hide'),card:$('gqCard').classList.contains('hide')};
     for(let i=0;i<20;i++)sample(i,{accelerationIncludingGravity:{x:i%2?6:-6,y:9.8,z:0.2}});
     await SLEEP(350);
     const moving={still:gqStill(),moving:gqMoving(),advice:gqAdvice(),chip:$('gqChipStill').className,adv:$('gqAdv').textContent,advCls:$('gqAdv').className};
     for(let i=0;i<140;i++)sample(i,{accelerationIncludingGravity:{x:0,y:0.4,z:9.8}});
     await SLEEP(350);
     const flat={still:gqStill(),tilt:gqTilt(),advice:gqAdvice(),adv:$('gqAdv').textContent,chip:$('gqChipUp').className,advCls:$('gqAdv').className,
      ok:getComputedStyle($('gqChipUp').querySelector('svg.ok')).display,no:getComputedStyle($('gqChipUp').querySelector('svg.no')).display};
     window.FT+=10000;
     const stale={fresh:gqMotionFresh(),advice:gqAdvice()};
     return {still,moving,flat,stale,app:gqApp()}})()""")
    check(r["still"]["fresh"] and r["still"]["still"] is True and r["still"]["tilt"] <= 5 and r["still"]["advice"] == "gqWait"
          and r["still"]["box"] and "good" in r["still"]["stillChip"] and "good" in r["still"]["upChip"],
          f"a still, upright phone with a settling fix: chips green, advice 'wait' ({r['still']})")
    check(r["still"]["note"] == "Satellite details need the Biruni Field app for Android — ask your office for it."
          and r["still"]["labels"] == ["Still", "Upright"] and r["still"]["sats"] and r["still"]["card"]
          and not r["app"], "the plain browser says satellite details need the app, shows no satellite chip and no card")
    check(r["moving"]["still"] is False and r["moving"]["moving"] and r["moving"]["advice"] == "gqStill"
          and r["moving"]["adv"] == "Keep the phone still" and "fair" in r["moving"]["chip"] and "fair" in r["moving"]["advCls"], f"shaking the phone: keep it still ({r['moving']})")
    check(r["flat"]["tilt"] is not None and r["flat"]["tilt"] > 60 and r["flat"]["advice"] == "gqUpright"
          and r["flat"]["adv"] == "Hold the phone upright, top edge to the sky" and "poor" in r["flat"]["chip"]
          and "poor" in r["flat"]["advCls"] and r["flat"]["ok"] == "none" and r["flat"]["no"] != "none",
          f"lying flat: hold it upright, red chip with a different icon shape and the advice in the same colour ({r['flat']})")
    check(r["stale"] == {"fresh": False, "advice": ""}, f"no motion for a while: no guidance ({r['stale']})")

    # ---- 2. averaging: readings while moving are dropped, a repeated reading counts once ------------------
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     const sample=(i,o)=>{window.FT+=30;gqMotion(Object.assign({accelerationIncludingGravity:{x:0.01*Math.sin(i),y:9.8,z:0.2},
       rotationRate:{alpha:1,beta:1,gamma:1}},o||{}))};
     const T0=Date.now();
     const pt=(i)=>({coords:{latitude:30.05+i*1e-7,longitude:31.2,accuracy:4,speed:0},timestamp:T0+i*1000});
     avgBuf=[];GQ.moved=false;
     for(let i=0;i<70;i++)sample(i);
     avgOnFix(pt(1));avgOnFix(pt(1));avgOnFix(pt(1));       /* the same reading three times */
     const once=avgBuf.length;
     avgOnFix(pt(2));
     const still=avgBuf.length;
     for(let i=0;i<20;i++)sample(i,{accelerationIncludingGravity:{x:i%2?6:-6,y:9.8,z:0.2}});
     avgOnFix(pt(3));avgOnFix(pt(4));
     const moving=avgBuf.length,flag=GQ.moved;
     for(let i=0;i<100;i++)sample(i);
     avgOnFix(pt(5));
     const again=avgBuf.length;
     /* with no motion data at all (a desktop, an old browser) nothing is dropped */
     window.FT+=60000;avgOnFix(pt(6));avgOnFix(pt(7));
     return {once,still,moving,flag,again,noMotion:avgBuf.length}})()""")
    check(r == {"once": 1, "still": 2, "moving": 2, "flag": True, "again": 3, "noMotion": 5},
          f"repeats count once; readings while moving are dropped and flagged; no sensor, no dropping ({r})")

    # ---- 3. gqEstimate against an independent computation; average() keeps its numbers -------------------
    pts = [{"lat": 30.05 + (i % 5 - 2) * 2.0e-6 + i * 1e-7, "lon": 31.2 + ((i * 3) % 7 - 3) * 1.5e-6,
            "acc": 3.0 + (i % 4) * 0.5, "alt": 20 + i * 0.1, "t": 1_800_000_000_000 + i * 2000} for i in range(30)]
    r = ajs("""(async()=>{const pts=%s,np=pts.map(avgNormFix);const raw=gqEstimate({dur:58},np,np.length);
     const full=average(pts,null);
     const a=average(pts.slice(0,1),null),b=average(pts.slice(0,3),null);
     return {raw,full,a,b}})()""" % json.dumps(pts))
    exp = py_estimate(pts, 58.0)
    got = {k: r["raw"][k] for k in ("r68", "r95", "ne", "rej", "drift")}
    check(abs(got["r68"] - exp["r68"]) < 0.011 and abs(got["r95"] - exp["r95"]) < 0.021 and abs(got["ne"] - exp["ne"]) < 0.011
          and got["rej"] == exp["rej"] and got["drift"] == exp["drift"], f"gqEstimate matches an independent computation ({got} vs {exp})")
    check(all(k in r["full"] for k in ("r68", "r95", "ne", "rej", "drift")) and r["full"]["n"] >= 25,
          f"average() carries the estimate next to its old numbers ({r['full']})")
    check(r["a"]["n"] == 1 and r["a"]["ne"] == 1.0 and abs(r["a"]["r68"] - 3.0) < 0.01
          and abs(r["a"]["r95"] - 6.0) < 0.01, f"one reading: n_eff 1, r68 = its own accuracy, r95 twice that ({r['a']})")
    check(r["b"]["rej"] == 0 and r["b"]["drift"] is False, "three readings: nothing rejected, no drift test")
    drift_pts = [dict(p) for p in pts[:16]]
    for p in drift_pts[8:]:
        p["lat"] += 6e-5          # the position wandered about 6.6 m north in the second half
    r = ajs("(async()=>{const np=%s.map(avgNormFix);return gqEstimate({dur:30},np,np.length)})()" % json.dumps(drift_pts))
    exp = py_estimate(drift_pts, 30.0)
    check(r["drift"] is True and exp["drift"] is True, f"first-half and second-half centres that disagree flag drift ({r['drift']})")
    still_pts = [dict(p) for p in pts[:16]]
    r = ajs("(async()=>{const np=%s.map(avgNormFix);return gqEstimate({dur:30},np,np.length)})()" % json.dumps(still_pts))
    check(r["drift"] is False and py_estimate(still_pts, 30.0)["drift"] is False, "a steady set of readings has no drift")
    out = pts[:10] + [{"lat": 30.06, "lon": 31.2, "acc": 4, "t": 1_800_000_030_000}]
    r = ajs("(async()=>average(%s,null))()" % json.dumps(out))
    check(r["rej"] >= 1 and r["rej"] == 11 - r["n"], f"a rejected outlier is counted in rej ({r['n']}, {r['rej']})")

    # ---- 4. the gq record of a photo ----------------------------------------------------------------------
    r = ajs(r"""(async()=>{
     GQ.ev=null;GQ.info=null;
     const p={lat:30.05,lon:31.2,acc:6,t:Date.now()};
     const g=gqMeta(p);
     return {g}})()""")
    check(r["g"]["v"] == 1 and r["g"]["src"] == "web" and abs(r["g"]["r68"] - 6.0) < 0.01 and r["g"]["r95"] == 12 and r["g"]["ne"] == 1
          and r["g"]["rej"] == 0 and isinstance(r["g"]["fl"], list), f"a plain fix: an estimate of its own accuracy ({r['g']})")
    check(server.clean_gq(r["g"]) is not None and server.clean_meta(dict(base, gq=r["g"])).get("gq") == server.clean_gq(r["g"]),
          "the page's gq record passes the computer's check unchanged")
    r = ajs(r"""(async()=>{room={id:'r1'};indoorFix={lat:1,lon:1};const g=gqMeta({lat:30,lon:31,acc:2});room=null;indoorFix=null;return g})()""")
    check(r is None, "inside a building (the room code is the position) there is no gq record")

    # ---- 5. the app: a fake native side -----------------------------------------------------------------
    FAKE = r"""(async()=>{""" + SLEEP + r"""
     localStorage.clear();window.FT=2e9;gqNow=()=>window.FT;
     Object.assign(GQ,{app:false,share:false,act:false,actFull:false,busy:false,retryAt:0,ev:null,evAt:0,fixAt:0,info:null,err:'',moved:false,metaEst:null});
     GQ.m.n=0;GQ.probe={on:false,starting:false,t0:0,ms:0,report:null,msg:'',long:false,left:0};
     const F={log:[],caps:%s,startErr:null,info:{ok:true,sdk:35,maker:'Acme',model:'P1',soc:null,hw:null,year:2023,meas:true,nav:true,adr:'yes',sig:null,ft:true,cls:'B',probed:1},
      shared:null};window.F=F;
     F.handle=m=>{switch(m.op){
      case 'hello':return {ok:true,api:1,app:'0.3.0',shift:{on:false,paused:false,running:false},caps:F.caps};
      case 'gnssInfo':return F.info;
      case 'gnssStart':if(F.startErr)return {ok:false,err:F.startErr};return {ok:true,full:!!m.full};
      case 'gnssStop':return {ok:true};
      case 'shareText':F.shared=m;return {ok:true};
      case 'drain':return {ok:true,items:[]};
      default:return {ok:false,err:'op'}}};
     window.BiruniNative={onmessage:null,postMessage(s){const m=JSON.parse(s);F.log.push(m);
      setTimeout(()=>{const r=F.handle(m);if(r&&this.onmessage)this.onmessage({data:JSON.stringify(Object.assign({id:m.id},r))})},5)}};
     window.EV=m=>BiruniNative.onmessage({data:JSON.stringify(m)});
     SHIFT.room=null;SM_CAP=false;APP.ok=false;APP.rtRoom=null;APP.caps=[];
     started=false;
     Object.defineProperty(document,'visibilityState',{configurable:true,get:()=>'visible'});
     await appHello();await SLEEP(60);return {ok:APP.ok,caps:APP.caps,gq:GQ.app}})()"""

    r = ajs(FAKE % json.dumps(["gnss1", "share1"]))
    check(r == {"ok": True, "caps": ["gnss1", "share1"], "gq": True}, f"hello caps: the page knows the app does gnss1 and share1 ({r})")
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     const info=F.log.filter(x=>x.op==='gnssInfo').length;
     const early=F.log.filter(x=>x.op==='gnssStart').length;     /* not working yet (Start not pressed) */
     started=true;gqTick();await SLEEP(60);
     const st=F.log.filter(x=>x.op==='gnssStart').pop();
     return {info,early,st:st&&{mode:st.mode,full:st.full,ms:st.ms,v:st.v},act:GQ.act,card:$('gqCard').classList.contains('hide'),cls:GQ.info&&GQ.info.cls}})()""")
    check(r["info"] == 1 and r["early"] == 0 and r["st"] == {"mode": "live", "full": False, "ms": 600000, "v": 1} and r["act"]
          and not r["card"] and r["cls"] == "B", f"in the app: gnssInfo, a cheap live monitor once the work starts, the check card shows ({r})")

    ev = {"ev": "gnss", "t": 0, "su": 9, "sv": 14, "l5": 6, "cn": 34.2, "cn4": 36.4, "hd": 0.9, "pd": 1.6, "ft": False, "adr": 0.8,
          "slip": 0, "disc": 0, "hz": 1.0, "cons": {"G": 4, "R": 1, "E": 3, "C": 1, "J": 0, "I": 0}, "fix": None}
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     for(let i=0;i<70;i++){window.FT+=30;gqMotion({accelerationIncludingGravity:{x:0,y:9.8,z:0.2},rotationRate:{alpha:1,beta:1,gamma:1}})}
     fix={lat:30.05,lon:31.2,acc:6,alt:20,heading:null,speed:0,t:Date.now()};
     EV(%s);await SLEEP(350);
     const q=id=>({hide:$(id).classList.contains('hide'),cls:$(id).className,txt:$(id).textContent});
     return {sats:q('gqSats'),l5:q('gqL5'),cn:q('gqCn'),cnFill:$('gqCnFill').style.width,hd:q('gqHd'),adv:$('gqAdv').textContent,
      note:$('gqNote').classList.contains('hide'),box:!$('gqBox').classList.contains('hide'),key:gqAdvice(),
      sky:gqSky()&&gqSky().su}})()""" % json.dumps(ev))
    check(r["sats"]["txt"] == "9 of 14 satellites" and not r["sats"]["hide"] and r["l5"]["txt"] == "L5 · 6" and not r["l5"]["hide"]
          and r["hd"]["txt"] == "HDOP 0.9" and "good" in r["hd"]["cls"],
          f"the satellite chips show used/visible, L5, HDOP ({r['sats']}, {r['l5']}, {r['hd']})")
    check(not r["cn"]["hide"] and r["cnFill"] not in ("", "0%") and r["key"] == "gqGood" and r["adv"] == "Good: you can record the point" and r["note"],
          f"C/N0 bar, a good sky: 'Good: you can record the point', no browser note ({r['cnFill']}, {r['adv']})")

    # a weak sky and a low C/N0 turn the guidance and the chip
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     EV(Object.assign(%s,{su:3,sv:6,l5:0,cn:20,cn4:22,hd:4.1}));await SLEEP(350);
     return {key:gqAdvice(),adv:$('gqAdv').textContent,cls:$('gqAdv').className,sats:$('gqSats').className,hd:$('gqHd').className,
      l5:$('gqL5').classList.contains('hide')}})()""" % json.dumps(ev))
    check(r["key"] == "gqWeak" and r["adv"] == "Weak sky view: move away from walls and trees" and "poor" in r["cls"]
          and "poor" in r["hd"] and "poor" in r["sats"] and r["l5"], f"a weak sky: the advice, the red HDOP, no L5 chip ({r})")

    # one headline error number in the position card, labelled; the sheet does not repeat "good"
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     EV(%s);fix={lat:30.05,lon:31.2,acc:6,alt:20,heading:null,speed:0,t:Date.now()};showFix();await SLEEP(300);
     const strip=t=>t.replace(/[\u2066\u2069]/g,'');
     const phone=strip($('acc').textContent);
     avgFix={lat:30.05,lon:31.2,acc:3,n:20,sd:0.4,best:3,dur:30,r68:3.84,r95:7.68,ne:1.5,rej:0,drift:false,t:gqNow()};gqDraw();
     const est=strip($('acc').textContent),detail=strip($('gqEst').textContent),tag=$('gqEst').querySelector('.gqtag').textContent;
     avgFix=null;gqDraw();
     setGuide({v:50,items:[],opt:{nav:true,gps:{avg:'req',n:3,t:3}}});avgGate(()=>{});await SLEEP(80);
     for(let i=0;i<12;i++)avgOnFix({lat:30.05+(i&1)*1e-7,lon:31.2,acc:4,t:Date.now()-40000+i*2000},'app');await SLEEP(300);
     gqDraw();
     const sheet={ready:avgReq&&avgReq.ready,adv:$('avgAdv').classList.contains('hide'),key:gqAdvice(),done:!$('avgReady').classList.contains('hide'),
      estLine:strip($('avgEst').textContent)};
     avgReqClose();
     return {phone,est,detail,tag,sheet,cls:$('acc').className}})()""" % json.dumps(ev))
    check(r["phone"] == "Phone's estimate ± 6 m" and r["est"] == "Estimated error ± 3.8 m" and r["detail"].startswith("At 95% confidence: ± 7.7 m")
          and r["tag"] == "Rough estimate (not yet calibrated)",
          f"position card: ONE labelled headline number (the phone's own, then ours) and a small 95% detail ({r['phone']}, {r['est']}, {r['detail']})")
    check(r["sheet"]["adv"] and r["sheet"]["done"] and r["sheet"]["estLine"].startswith("Estimated error ±"),
          f"the sheet drops the duplicate 'Good' line ({r['sheet']})")

    # native fixes replace the browser's, until they stop arriving
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     GQ.m.n=0;avgBuf=[];const T0=Date.now();
     const geo=(i)=>({coords:{latitude:30.05+i*1e-7,longitude:31.2,accuracy:5,speed:0},timestamp:T0+i*1000});
     EV(Object.assign(%s,{fix:{lat:30.0500001,lon:31.2,acc:4.5,vacc:6,alt:20,spd:0,t:T0}}));await SLEEP(30);
     const nat1=avgBuf.length;
     avgOnFix(geo(1));avgOnFix(geo(2));const geoIgnored=avgBuf.length;
     EV(Object.assign(%s,{fix:{lat:30.0500002,lon:31.2,acc:4.4,vacc:6,alt:20,spd:0,t:T0+1000}}));await SLEEP(30);
     const nat2=avgBuf.length;
     EV(Object.assign(%s,{fix:{lat:30.05,lon:31.2,acc:null,t:T0+2000}}));await SLEEP(30);
     const noAcc=avgBuf.length;
     window.FT+=20000;avgOnFix(geo(3));const geoBack=avgBuf.length;
     return {nat1,geoIgnored,nat2,noAcc,geoBack,live:gqNativeLive()}})()""" % (json.dumps(ev), json.dumps(ev), json.dumps(ev)))
    check(r == {"nat1": 1, "geoIgnored": 1, "nat2": 2, "noAcc": 2, "geoBack": 3, "live": False},
          f"native GNSS fixes feed the averaging; the browser's are ignored while they arrive, and used again when they stop ({r})")

    # the occupation of the receiver: full tracking only while a point is recorded
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     EV(%s);await SLEEP(30);F.log=[];
     setGuide({v:50,items:[],opt:{nav:true,gps:{avg:'req',n:5,t:5}}});
     avgGate(()=>{});await SLEEP(80);
     const a=F.log.filter(x=>x.op==='gnssStart').map(x=>({mode:x.mode,full:x.full}));
     EV(%s);await SLEEP(30);
     const bat={hide:$('avgBat').classList.contains('hide'),txt:$('avgBat').textContent,advHide:$('avgAdv').classList.contains('hide')};
     avgReqClose();gqTick();await SLEEP(80);
     const b=F.log.filter(x=>x.op==='gnssStart').map(x=>({mode:x.mode,full:x.full}));
     return {a,b,bat}})()""" % (json.dumps(ev), json.dumps(ev)))
    check(r["a"] == [{"mode": "live", "full": True}], f"an averaging sheet asks the app for full tracking ({r['a']})")
    check(r["bat"]["hide"] is False and r["bat"]["txt"] == "High-accuracy mode uses more battery while a point is recorded",
          f"the sheet says full tracking costs battery ({r['bat']})")
    check(r["b"] == [{"mode": "live", "full": True}, {"mode": "live", "full": False}], f"when the sheet closes the monitor goes back to the cheap mode ({r['b']})")

    # errors and stops from the app
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     F.log=[];F.startErr='location';EV({ev:'gnssStop',why:'pause'});const stopped={act:GQ.act,ev:GQ.ev};
     await SLEEP(20);GQ.retryAt=0;window.FT+=100000;await gqEnsure();
     for(let i=0;i<20&&GQ.err!=='location';i++)await SLEEP(30);
     const denied={act:GQ.act,err:GQ.err,wait:GQ.retryAt-gqNow()>=3000000};
     const n1=F.log.filter(x=>x.op==='gnssStart').length;await gqEnsure();const n2=F.log.filter(x=>x.op==='gnssStart').length;
     F.startErr=null;GQ.retryAt=0;
     document.dispatchEvent(new Event('visibilitychange'));
     return {stopped,denied,backoff:n1===n2}})()""")
    check(r["stopped"] == {"act": False, "ev": None} and r["denied"]["act"] is False and r["denied"]["err"] == "location" and r["denied"]["wait"]
          and r["backoff"], f"a stop event ends the live view; a refused location is not asked again for an hour ({r})")

    # ---- 6. the capability check -------------------------------------------------------------------------
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     F.log=[];GQ.retryAt=0;
     $('gqBtnRun').click();await SLEEP(60);
     const st=F.log.filter(x=>x.op==='gnssStart').pop();
     const ui={run:$('gqBtnRun').classList.contains('hide'),cancel:!$('gqBtnCancel').classList.contains('hide'),bar:!$('gqProbeBar').classList.contains('hide'),
      live:$('gqProbeLive').textContent,hint:$('gqCardTxt').textContent};
     EV(Object.assign(%s,{left:42000,mode:'probe'}));await SLEEP(40);
     const prog=$('gqProbeLive').textContent,fill=$('gqProbeFill').style.width;
     const ensure=F.log.filter(x=>x.op==='gnssStart').length;gqTick();await SLEEP(30);
     const noLive=F.log.filter(x=>x.op==='gnssStart').length===ensure;
     $('gqBtnCancel').click();await SLEEP(40);
     const sm=F.log.filter(x=>x.op==='gnssStop').pop(),stopped=!!sm&&sm.keep===true,waiting=GQ.probe.on;
     EV({ev:'gnssProbe',report:%s});EV({ev:'gnssStop',why:'user'});await SLEEP(40);
     return {st:st&&{mode:st.mode,full:st.full,ms:st.ms},ui,prog,fill,noLive,stopped,waiting,on:GQ.probe.on,
      verdict:$('gqVerdict').textContent,run:$('gqBtnRun').textContent}})()""" % (json.dumps(ev), json.dumps({"kind": "biruni-gnss-report", "cls": "", "conf": "short"})))
    check(r["st"] == {"mode": "probe", "full": True, "ms": 60000} and r["ui"]["run"] and r["ui"]["cancel"] and r["ui"]["bar"]
          and r["ui"]["hint"] == "", f"the check starts a one-minute probe with full tracking ({r['st']}, {r['ui']})")
    check(r["prog"] == "Checking… 42 s left · 9 of 14 satellites" and r["fill"] not in ("", "0%") and r["noLive"] and r["stopped"] and r["waiting"] and not r["on"]
          and r["verdict"] == "The check stopped early. Repeat it with the screen on." and r["run"] == "Check again",
          f"progress shows the time left and the satellites; the live view does not interrupt it; Stop asks the app to keep the partial result ({r['prog']}, {r['verdict']})")

    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     F.log=[];GQ.probe.on=false;GQ.probe.starting=false;GQ.probe.stopping=false;GQ.more=false;gqCardDraw();
     const closed={box:$('gqLongBox').classList.contains('hide'),link:$('gqMore').textContent,mainBtns:[...document.querySelectorAll('#gqCard .gqbtns button')].filter(b=>b.offsetParent).map(b=>b.id),
      starts:F.log.filter(x=>x.op==='gnssStart').length};
     $('gqMore').click();
     const open={box:!$('gqLongBox').classList.contains('hide'),txt:$('gqLongTxt').textContent,go:$('gqBtnLong').textContent,exp:$('gqMore').getAttribute('aria-expanded'),
      starts:F.log.filter(x=>x.op==='gnssStart').length};
     $('gqBtnLong').click();await SLEEP(60);
     const st=F.log.filter(x=>x.op==='gnssStart').pop();
     const during={more:$('gqMoreWrap').classList.contains('hide'),stop:!$('gqBtnCancel').classList.contains('hide'),keep:$('gqKeep').textContent,keepShown:!$('gqKeep').classList.contains('hide')};
     $('gqBtnCancel').click();await SLEEP(40);
     const sm=F.log.filter(x=>x.op==='gnssStop').pop();
     EV({ev:'gnssProbe',report:{kind:'biruni-gnss-report',cls:'B',conf:'ok'}});EV({ev:'gnssStop',why:'user'});await SLEEP(40);
     const partial={cls:$('gqCls').textContent,mean:$('gqMean').textContent,keep:sm&&sm.keep};
     F.startErr='location';GQ.probe.on=false;$('gqBtnRun').click();await SLEEP(60);F.startErr=null;
     return {closed,open,ms:st&&st.ms,during,partial,msg:$('gqMsg').textContent,msgShown:!$('gqMsg').classList.contains('hide')}})()""")
    check(r["closed"]["box"] and r["closed"]["link"] == "More options" and r["closed"]["starts"] == 0
          and "gqBtnLong" not in r["closed"]["mainBtns"] and r["open"]["starts"] == 0 and r["open"]["box"] and r["open"]["exp"] == "true"
          and r["open"]["txt"] == "Thorough check (optional, 10 min) — only for a stricter reliability measurement; not needed for normal work",
          f"the thorough check is behind a quiet 'More options' link, never offered in the main buttons, never started by itself ({r['closed']}, {r['open']})")
    check(r["ms"] == 600000 and r["during"]["stop"] and r["during"]["more"] and r["during"]["keepShown"]
          and r["during"]["keep"] == "If you stop early, what was measured so far is still reported."
          and r["partial"] == {"cls": "B", "mean": "Two frequencies, no carrier phase", "keep": True},
          f"the thorough check runs 10 minutes with a Stop that keeps the partial result ({r['during']}, {r['partial']})")
    check(r["msg"] == "Could not start the check. Allow the location and switch the GPS on." and r["msgShown"],
          f"a refusal is explained ({r['msg']})")

    rep = {"v": 1, "kind": "biruni-gnss-report", "app": "0.3.0", "t": 1800000000000, "dur": 60,
           "dev": {"maker": "Acme", "model": "P1", "soc": None, "sdk": 35, "rel": "15", "hw": None, "year": 2023},
           "caps": {"meas": True, "nav": True, "adr": "yes", "ant": False, "sig": None}, "req": {"full": True, "fullSeen": True, "hz": 1.0},
           "sky": {"su": 9, "sv": 14, "cn4": 36.4, "cnMed": 34.2, "hdop": 0.9, "ok": True},
           "bands": {"L1": {"sats": 12, "cn": 35.1}, "L5": {"sats": 6, "cn": 31.0}}, "cons": {"G": {"n": 8, "l5": 4}},
           "meas": {"epochs": 60, "perEpoch": 18.0, "prOk": 1000, "adr": {"valid": 900, "usable": 880, "slip": 2, "reset": 1, "half": 0,
                                                                            "satsUsableMed": 14, "contMedS": 55.0}, "disc": 0, "agc": False, "codeTypes": ["C", "Q"]},
           "cls": "A", "why": ["dual", "adr"], "conf": "ok",
           # nothing the app sends has these; if it ever did, they would not leave the phone
           "fix": {"lat": 30.0444, "lon": 31.2357}, "latitude": 30.0444, "owner": "Hatem"}
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     F.log=[];window.COPIED=null;
     Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async t=>{window.COPIED=t}}});
     $('gqBtnRun').click();await SLEEP(60);
     EV({ev:'gnssProbe',report:%s});EV({ev:'gnssStop',why:'time'});await SLEEP(60);
     const out={verdict:$('gqVerdict').textContent,shown:!$('gqVerdict').classList.contains('hide'),cls:$('gqCls').textContent,
      box:!$('gqClsBox').classList.contains('hide'),lbl:$('gqClsLbl').textContent,mean:$('gqMean').textContent,tech:$('gqVerdict').classList.contains('tech'),
      runTxt:$('gqBtnRun').textContent,title:$('gqCardLbl').textContent,
      copy:!$('gqBtnCopy').classList.contains('hide'),share:!$('gqBtnShare').classList.contains('hide'),run:!$('gqBtnRun').classList.contains('hide'),
      gc:gqHs()};
     $('gqBtnCopy').click();await SLEEP(60);out.copied=window.COPIED;out.toast=$('toast').textContent;
     $('gqBtnShare').click();await SLEEP(60);const sh=F.shared;out.shared=sh&&{title:sh.title,text:sh.text,keys:Object.keys(sh).sort().join(',')};
     return out})()""" % json.dumps(rep))
    check(r["verdict"] == "Class A: dual frequency with carrier phase" and r["shown"] and r["cls"] == "A" and r["copy"] and r["share"]
          and r["run"] and r["gc"] == {"gc": 3} and r["box"] and r["lbl"] == "Class" and r["tech"]
          and r["mean"] == "Supports the highest accuracy after processing" and r["runTxt"] == "Check again" and r["title"] == "Receiver check", f"a class A result: verdict, class badge, copy and share, gc 3 for the heartbeat ({r['verdict']}, {r['gc']})")
    for what, txt in (("copied", r["copied"]), ("shared", (r["shared"] or {}).get("text"))):
        o = json.loads(txt) if txt else None
        check(o is not None and o["kind"] == "biruni-gnss-report" and o["cls"] == "A" and "fix" not in o and "latitude" not in o
              and "owner" not in o and not re.search(r'"(lat|lon|latitude|longitude|alt|altitude)"', txt),
              f"the {what} report is the agreed shape and has no coordinates or names")
    check(r["toast"] == "Report copied" and r["shared"]["keys"] == "id,op,text,title,v" and r["shared"]["title"] == "Receiver check"
          and len(r["shared"]["text"]) <= 20000, "copy says so; share sends only a title and the text")

    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     const out={};
     for(const [name,rp] of Object.entries({sky:{cls:'',conf:'low_sky'},short:{cls:'',conf:'short'},B:{cls:'B',conf:'ok'},C:{cls:'C',conf:'ok'},N:{cls:'N',conf:'ok'},
      lowA:{cls:'A',conf:'low_sky'}})){
      GQ.probe={on:false,starting:false,t0:0,ms:0,report:Object.assign({kind:'biruni-gnss-report'},rp),msg:'',long:false,left:0};
      gqCardDraw();out[name]=$('gqVerdict').textContent}
     F.log=[];F.startErr=null;window.COPIED=null;
     /* no clipboard: the report is shown to be copied by hand */
     Object.defineProperty(navigator,'clipboard',{configurable:true,value:undefined});
     const oldExec=document.execCommand;document.execCommand=()=>false;
     GQ.probe.report=%s;await gqCopy();out.manual={ta:!$('gqRep').classList.contains('hide'),toast:$('toast').textContent,
      has:$('gqRep').value.indexOf('biruni-gnss-report')>0};document.execCommand=oldExec;
     return out})()""" % json.dumps(rep))
    check(r["sky"] == "Not enough sky to judge: repeat in the open" and r["short"] == "The check stopped early. Repeat it with the screen on."
          and r["B"] == "Class B: dual frequency" and r["C"] == "Class C: single frequency" and r["N"] == "Class N: no raw measurements"
          and r["lowA"] == "Class A: dual frequency with carrier phase", f"verdict texts for every outcome ({r})")
    check(r["manual"] == {"ta": True, "toast": "The report was not copied. Select it and copy it by hand.", "has": True},
          f"when the phone refuses to copy, the report is shown to select ({r['manual']})")

    # an interrupted check
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     GQ.probe={on:true,starting:false,t0:gqNow(),ms:60000,report:null,msg:'',long:false,left:30000};gqCardDraw();
     EV({ev:'gnssStop',why:'pause'});await SLEEP(30);
     return {on:GQ.probe.on,msg:$('gqMsg').textContent}})()""")
    check(r == {"on": False, "msg": "The check stopped early. Repeat it with the screen on."}, f"leaving the app during the check ends it with a message ({r})")

    # the gq record in the app carries the receiver's figures and flags
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     GQ.info={cls:'A'};GQ.m.n=0;window.FT+=100;
     for(let i=0;i<140;i++){window.FT+=30;gqMotion({accelerationIncludingGravity:{x:0,y:0.4,z:9.8},rotationRate:{alpha:1,beta:1,gamma:1}})}
     EV(Object.assign(%s,{su:3,sv:6,l5:0,cn:20,cn4:22,hd:4.1,ft:true}));
     GQ.moved=true;
     gqSetEst({r68:2.4,r95:4.8,ne:1.5,rej:3,drift:true});
     const g=gqMeta({lat:30.05,lon:31.2,acc:5,t:Date.now()});
     const again=gqMeta({lat:30.05,lon:31.2,acc:5,t:Date.now()});
     return {g,again}})()""" % json.dumps(ev))
    g = r["g"]
    check(g["src"] == "app" and g["cls"] == "A" and g["su"] == 3 and g["sv"] == 6 and g["l5"] == 0 and g["cn"] == 20 and g["hd"] == 4.1 and g["ft"] is True
          and g["r68"] == 2.4 and g["r95"] == 4.8 and g["ne"] == 1.5 and g["rej"] == 3 and g["tilt"] > 60
          and g["fl"] == ["flat", "lowsky", "moved", "drift"], f"the gq record in the app ({g})")
    check(server.clean_gq(g) == g, "and the computer keeps it as it is")
    check(r["again"]["fl"] == [] or r["again"]["fl"] == ["flat", "lowsky"], f"flags and the estimate are used once ({r['again']['fl']})")

    # ---- 7. an older app (no caps) and a page with no app at all ----------------------------------------
    r = ajs(FAKE % json.dumps([]))
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     started=true;gqTick();await SLEEP(60);
     return {gq:GQ.app,card:$('gqCard').classList.contains('hide'),gnss:F.log.filter(x=>/^gnss|shareText/.test(x.op)).length}})()""")
    check(r == {"gq": False, "card": True, "gnss": 0}, f"an older app (no caps): no card and no gnss request ({r})")
    r = ajs(r"""(async()=>{""" + SLEEP + r"""
     const keep=window.BiruniNative;delete window.BiruniNative;
     const a=await appCall('gnssStart',{mode:'live'});window.BiruniNative=keep;
     return {a,gq:gqApp()}})()""")
    check(r == {"a": None, "gq": False}, "without the app, calls resolve to nothing")

    check(not csp_errors, f"no CSP violations ({csp_errors[:2]})")
    check(not js_errors, f"no uncaught script errors ({js_errors[:2]})")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
