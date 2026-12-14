r"""Phone page GPS averaging tests (Task 02, QWebEngine).

Covers:
1. average(pts, opt) on fixed point sets compared against an independent Python computation (tolerance 1e-6 deg),
   including weighted lat/lon/alt, RMS spread sd, best acc, dur span, raw count, and purity (no input mutation).
2. Outliers (two-pass median/MAD), moving fixes (speed > 0.7 m/s or > 2*acc from median), and opt.acc limit are dropped.
3. Rolling 30 s buffer in avgOnFix() trims stale fixes.
4. Mode and parameter resolution order: node -> template root -> guide.opt.gps -> default ("opt", n=10, t=20, sd=null, acc=null),
   both direct and via live setGuide / capSet / capOpen / capCloseSheet.
5. off mode hides the manual button and avgMeta() returns nothing.
6. opt mode keeps manual button visible and records avg_m: "m" with avg_best, avg_dur, avg_raw, avg_ok.
7. auto mode adds zero delay (avgGate calls cb synchronously), uses trailing still cluster (>= 5 fixes over >= 5 s)
   with avg_m: "a", avg_ok: true, replaces photo position, shows toast, and returns nothing when moving / cluster too short.
8. req mode opens live panel and waits, detects phone movement and restarts, "anyway" is always enabled and yields
   avg_ok: false with partial average, and meeting thresholds enables "Take photo" tap yielding avg_ok: true.
9. All emitted metadata passes server.clean_meta(), zero CSP violations, and wording rule (spread != accuracy).

Run:  engine\bin\python-qgis.bat tests\test_gps_averaging.py
"""
import json
import math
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

from qgis.PyQt.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402
from qgis.PyQt.QtWebEngineCore import (  # noqa: E402
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
)
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

from biruni.field_photos import bridge, drive_page, handover, page_avg, server  # noqa: E402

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


def py_weighted_average(pts):
    """Independent Python computation of 1/acc^2 weighted mean, weighted altitude, RMS spread, best acc, dur."""
    weights = [1.0 / (max(p["acc"], 0.1) ** 2) for p in pts]
    w_sum = sum(weights)
    lat = sum(w * p["lat"] for w, p in zip(weights, pts)) / w_sum
    lon = sum(w * p["lon"] for w, p in zip(weights, pts)) / w_sum
    alt_pairs = [(w, p["alt"]) for w, p in zip(weights, pts) if p.get("alt") is not None]
    alt = (sum(w * z for w, z in alt_pairs) / sum(w for w, _ in alt_pairs)) if alt_pairs else None
    cos_lat = math.cos(math.radians(lat))
    sq = []
    for p in pts:
        dx = (p["lon"] - lon) * cos_lat * 111320.0
        dy = (p["lat"] - lat) * 110540.0
        sq.append(dx * dx + dy * dy)
    sd = math.sqrt(sum(sq) / len(pts))
    best = min(p["acc"] for p in pts)
    ts = [p["t"] for p in pts if p.get("t") is not None]
    dur = ((max(ts) - min(ts)) / 1000.0) if len(ts) >= 2 else 0.0
    return {"lat": lat, "lon": lon, "alt": alt, "n": len(pts), "sd": sd, "best": best, "dur": dur}


print("=== GPS Averaging Feature 2 Test (QWebEngine) ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_gps_avg_")

try:
    # Wording rule check on English texts
    en_avg_texts = page_avg.texts(lambda s: s)
    check(
        all("accuracy" not in v.lower() for v in en_avg_texts.values()),
        f"wording rule: English averaging texts never label spread as 'accuracy' ({en_avg_texts})",
    )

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

    check(load_page(), "phone page loaded in QWebEngine with strict CSP")
    check(wait(lambda: js("typeof window.average === 'function' && !!db") is True, 10),
          "window.average exposed and IndexedDB ready")

    # ---- 1. average() on fixed point sets vs independent Python computation ------------------------------
    # Fixed stationary cluster around Cairo (30.0444, 31.2357) with varying accuracies & altitudes
    base_t = 1765000000000
    clean_pts = [
        {"lat": 30.044400, "lon": 31.235700, "alt": 25.0, "acc": 2.0, "speed": 0.0, "t": base_t + 0},
        {"lat": 30.044404, "lon": 31.235705, "alt": 26.2, "acc": 4.0, "speed": 0.1, "t": base_t + 2000},
        {"lat": 30.044397, "lon": 31.235696, "alt": 24.8, "acc": 3.0, "speed": 0.2, "t": base_t + 4000},
        {"lat": 30.044402, "lon": 31.235703, "alt": 25.5, "acc": 2.5, "speed": 0.0, "t": base_t + 6000},
        {"lat": 30.044399, "lon": 31.235698, "alt": 25.1, "acc": 5.0, "speed": 0.3, "t": base_t + 8000},
        {"lat": 30.044401, "lon": 31.235701, "alt": 25.3, "acc": 1.8, "speed": 0.0, "t": base_t + 10000},
        {"lat": 30.044398, "lon": 31.235702, "alt": 25.4, "acc": 3.5, "speed": 0.1, "t": base_t + 12000},
        {"lat": 30.044403, "lon": 31.235699, "alt": 25.0, "acc": 2.2, "speed": 0.0, "t": base_t + 14000},
    ]
    py_exp = py_weighted_average(clean_pts)
    js_res = ajs(f"""(async()=>{{
     const pts={json.dumps(clean_pts)};
     const snap=JSON.stringify(pts);
     const r=window.average(pts,{{}});
     return {{r,pure:JSON.stringify(pts)===snap}};
    }})()""")
    r1 = js_res["r"]
    check(
        isinstance(r1, dict)
        and js_res.get("pure") is True
        and abs(r1["lat"] - py_exp["lat"]) < 1e-6
        and abs(r1["lon"] - py_exp["lon"]) < 1e-6
        and abs(r1["alt"] - py_exp["alt"]) < 1e-3
        and abs(r1["sd"] - py_exp["sd"]) < 1e-3
        and abs(r1["best"] - py_exp["best"]) < 1e-6
        and abs(r1["dur"] - py_exp["dur"]) < 1e-6
        and r1["n"] == len(clean_pts)
        and r1["raw"] == len(clean_pts),
        f"average() matches independent Python weighted mean within 1e-6 deg and is pure (js={r1}, py={py_exp})",
    )

    # the location-quality keys ride along; the numbers above are exactly what they were
    check(
        all(k in r1 for k in ("r68", "r95", "ne", "rej", "drift"))
        and r1["rej"] == 0 and r1["drift"] is False and 0 < r1["r68"] <= r1["r95"] and abs(r1["r95"] - 2 * r1["r68"]) < 0.02
        and 1.0 <= r1["ne"] <= 8.0,
        f"average() also returns the honest estimate (r68, r95, ne, rej, drift) ({ {k: r1.get(k) for k in ('r68', 'r95', 'ne', 'rej', 'drift')} })",
    )

    # Point set without altitude returns alt: null
    no_alt_pts = [{k: v for k, v in p.items() if k != "alt"} for p in clean_pts[:5]]
    py_no_alt = py_weighted_average(no_alt_pts)
    r_no_alt = ajs(f"(async()=>window.average({json.dumps(no_alt_pts)}))()")
    check(
        isinstance(r_no_alt, dict)
        and r_no_alt["alt"] is None
        and abs(r_no_alt["lat"] - py_no_alt["lat"]) < 1e-6
        and abs(r_no_alt["lon"] - py_no_alt["lon"]) < 1e-6,
        f"average() returns alt=null when altitude absent and matches Python ({r_no_alt})",
    )

    # ---- 2. Outliers, moving fixes, and opt.acc limit are dropped ----------------------------------------
    dirty_pts = list(clean_pts) + [
        # moving by speed (> 0.7 m/s) - shifted ~15 m away
        {"lat": 30.044550, "lon": 31.235700, "alt": 99.0, "acc": 2.0, "speed": 1.2, "t": base_t + 16000},
        # moving by jump (> 2 * acc from median, with speed null) - shifted ~20 m away, acc=5 -> 2*acc=10 m
        {"lat": 30.044600, "lon": 31.235700, "alt": 80.0, "acc": 5.0, "speed": None, "t": base_t + 17000},
        # above accuracy limit opt.acc=10
        {"lat": 30.044405, "lon": 31.235705, "alt": 40.0, "acc": 15.0, "speed": 0.0, "t": base_t + 18000},
        # MAD outlier (within 2*acc=16 m, at ~6 m away, speed=0) - caught by median/MAD passes
        {"lat": 30.044455, "lon": 31.235700, "alt": 60.0, "acc": 8.0, "speed": 0.0, "t": base_t + 19000},
    ]
    r_dirty = ajs(f"(async()=>window.average({json.dumps(dirty_pts)},{{acc:10}}))()")
    check(
        isinstance(r_dirty, dict)
        and r_dirty["raw"] == len(dirty_pts)
        and r_dirty["n"] == len(clean_pts)
        and abs(r_dirty["lat"] - py_exp["lat"]) < 1e-6
        and abs(r_dirty["lon"] - py_exp["lon"]) < 1e-6
        and abs(r_dirty["alt"] - py_exp["alt"]) < 1e-3,
        f"average() drops moving (>0.7 m/s & >2*acc), >opt.acc, and MAD outliers ({r_dirty})",
    )

    # All moving -> returns null
    all_moving = [{"lat": 30.0444, "lon": 31.2357, "acc": 3.0, "speed": 2.0, "t": base_t + i * 1000} for i in range(5)]
    r_mov = ajs(f"(async()=>window.average({json.dumps(all_moving)}))()")
    check(r_mov is None, f"average() returns null when all fixes are moving ({r_mov})")

    # ---- 3. Rolling 30 s buffer in avgOnFix() ------------------------------------------------------------
    buf_res = ajs("""(async()=>{
     avgBuf=[];
     const t0=1765100000000;
     for(let i=0;i<=45;i++){
      avgOnFix({coords:{latitude:30.0444,longitude:31.2357,accuracy:4,altitude:20,speed:0},timestamp:t0+i*1000});
     }
     const span=(avgBuf[avgBuf.length-1].t-avgBuf[0].t)/1000;
     return {len:avgBuf.length,span,firstT:avgBuf[0].t,lastT:avgBuf[avgBuf.length-1].t};
    })()""")
    check(
        isinstance(buf_res, dict) and buf_res["len"] == 31 and abs(buf_res["span"] - 30.0) < 1e-6,
        f"avgOnFix rolling buffer keeps only the last 30 s of fixes ({buf_res})",
    )

    # ---- 4. Mode resolution order: node -> template -> guide.opt.gps -> default "opt" --------------------
    res_order = ajs("""(async()=>{
     const d0=avgConfig(null,null,null);
     const d1=avgConfig(null,null,{avg:'auto',n:12,t:25,sd:2.5,acc:15});
     const d2=avgConfig(null,{avg:'req',n:15},{avg:'auto',n:12,t:25,sd:2.5,acc:15});
     const d3=avgConfig({avg:'off',t:10},{avg:'req',n:15},{avg:'auto',n:12,t:25,sd:2.5,acc:15});
     const d4=avgConfig({avg:'invalid',n:999,t:1},{avg:'auto',n:8},{avg:'req',t:30});

     /* Live page resolution via setGuide -> capSet -> capOpen -> capCloseSheet */
     setGuide({
      v:10,items:[],
      opt:{nav:true,gps:{avg:'auto',n:12,t:30,acc:20}},
      cap:{
       schemas:{
        's1@1':{
         biruni_capture:1,id:'s1',rev:1,title:'Plot',
         gps:{avg:'opt',n:15,t:25},
         nodes:[
          {id:'corner',label:'Corner',req:true,photos:[1,4],gps:{avg:'req',n:6,t:8,sd:2.0}},
          {id:'plain',label:'Plain',req:true,photos:[1,2]}
         ]
        }
       },
       jobs:[{id:'j1',title:'Job 1',s:'s1@1',st:'open'}]
      }
     });
     const liveJob=avgConfig();
     capOpen(':corner');
     const liveNode=avgConfig();
     capOpen(':plain');
     const livePlainNode=avgConfig();
     capCloseSheet();
     capSelectJob('');
     const liveFree=avgConfig();
     /* Clean up */
     setGuide({v:11,items:[],opt:{nav:true},cap:null});
     return {d0,d1,d2,d3,d4,liveJob,liveNode,livePlainNode,liveFree};
    })()""")
    check(
        res_order["d0"] == {"avg": "opt", "n": 10, "t": 20, "sd": None, "acc": None}
        and res_order["d1"] == {"avg": "auto", "n": 12, "t": 25, "sd": 2.5, "acc": 15}
        and res_order["d2"] == {"avg": "req", "n": 15, "t": 25, "sd": 2.5, "acc": 15}
        and res_order["d3"] == {"avg": "off", "n": 15, "t": 10, "sd": 2.5, "acc": 15}
        and res_order["d4"] == {"avg": "auto", "n": 8, "t": 30, "sd": None, "acc": None},
        f"avgConfig resolves node -> template -> guide -> default with partial overrides ({res_order})",
    )
    check(
        res_order["liveJob"] == {"avg": "opt", "n": 15, "t": 25, "sd": None, "acc": 20}
        and res_order["liveNode"] == {"avg": "req", "n": 6, "t": 8, "sd": 2.0, "acc": 20}
        and res_order["livePlainNode"] == {"avg": "opt", "n": 15, "t": 25, "sd": None, "acc": 20}
        and res_order["liveFree"] == {"avg": "auto", "n": 12, "t": 30, "sd": None, "acc": 20},
        f"live mode resolution follows CAPSHEET node -> capSchema() -> GUIDE.opt.gps ({res_order})",
    )

    # ---- 5. off mode hides manual button and avgMeta returns nothing -------------------------------------
    off_res = ajs("""(async()=>{
     setGuide({v:20,items:[],opt:{nav:true,gps:{avg:'off'}}});
     const btnHidden=$('avgBtn').classList.contains('hide');
     const rowHidden=$('avgBtn').parentNode.classList.contains('hide');
     let gateSync=false;
     avgGate(()=>{gateSync=true});
     const meta=avgMeta({lat:30.0444,lon:31.2357,acc:4,t:Date.now()});
     /* Switching back to opt shows the button again */
     setGuide({v:21,items:[],opt:{nav:true,gps:{avg:'opt',t:15}}});
     const btnShown=!$('avgBtn').classList.contains('hide');
     const btnLabel=$('avgBtn').textContent;
     return {btnHidden,rowHidden,gateSync,meta,btnShown,btnLabel};
    })()""")
    check(
        off_res["btnHidden"] is True
        and off_res["rowHidden"] is True
        and off_res["gateSync"] is True
        and off_res["meta"] is None
        and off_res["btnShown"] is True
        and off_res["btnLabel"] == "Average here (15 s)",
        f"off mode hides manual button & returns null meta; opt restores button with resolved t ({off_res})",
    )

    # ---- 6. opt mode manual averaging populates avg_m='m' + new keys -------------------------------------
    opt_res = ajs("""(async()=>{
     setGuide({v:22,items:[],opt:{nav:true,gps:{avg:'opt',t:5}}});
     avgBuf=[];avg=null;avgFix=null;
     const now=Date.now();
     fix={lat:30.0444,lon:31.2357,acc:4,alt:20,heading:90,speed:0,t:now};
     toggleAvg();
     /* Simulate 6 fixes over 6 s and move avg.t0 back 6 s so tickAvg completes immediately */
     for(let i=0;i<6;i++){
      avgOnFix({coords:{latitude:30.0444+i*0.000001,longitude:31.2357-i*0.000001,accuracy:3+i*0.5,altitude:21+i*0.1,speed:0},timestamp:now-6000+i*1200});
     }
     avg.t0=Date.now()-6000;
     tickAvg();
     const sf=shotFix();
     const am=avgMeta(sf);
     const clearedAfter=avgFix===null;
     return {sf,am,clearedAfter};
    })()""")
    am_opt = opt_res["am"]
    check(
        isinstance(am_opt, dict)
        and am_opt.get("avg_m") == "m"
        and am_opt.get("avg_ok") is True
        and am_opt.get("avg_n") == 6
        and am_opt.get("avg_raw") == 6
        and am_opt.get("avg_best") == 3.0
        and am_opt.get("avg_dur") == 6.0
        and opt_res.get("clearedAfter") is True,
        f"opt mode manual averaging populates avg_m='m' and all new keys ({opt_res})",
    )
    cleaned_opt = server.clean_meta({"id": "opt-meta-0001", "lat": opt_res["sf"]["lat"], "lon": opt_res["sf"]["lon"], **am_opt})
    check(
        cleaned_opt.get("avg_m") == "m" and cleaned_opt.get("avg_ok") is True and cleaned_opt.get("avg_best") == 3.0,
        f"opt mode metadata survives server.clean_meta ({cleaned_opt})",
    )

    # ---- 7. auto mode: synchronous gate, trailing still cluster vs moving/short --------------------------
    auto_res = ajs("""(async()=>{
     setGuide({v:30,items:[],opt:{nav:true,gps:{avg:'auto'}}});
     avgBuf=[];avg=null;avgFix=null;pending=null;
     const now=Date.now();
     /* Part A: moving fixes followed by a trailing still cluster (6 fixes over 5 s) */
     for(let i=0;i<4;i++){
      avgOnFix({coords:{latitude:30.0440+i*0.0001,longitude:31.2350,accuracy:5,altitude:10,speed:1.4},timestamp:now-12000+i*1000});
     }
     for(let i=0;i<6;i++){
      avgOnFix({coords:{latitude:30.0450+i*0.000001,longitude:31.2360+i*0.000001,accuracy:2.5+i*0.5,altitude:30.0+i*0.2,speed:0.1},timestamp:now-5000+i*1000});
     }
     fix={lat:30.045005,lon:31.236005,acc:5,alt:31,heading:null,speed:0.1,t:now};
     let calledSync=false;
     avgGate(()=>{calledSync=true});
     const metaStill=avgMeta(fix);
     const toastStill=$('toast').textContent;

     /* Part B: full capture flow in auto mode replaces photo position in IndexedDB */
     $('me').value='Tester';keep('biruni-me','Tester');
     for(const x of await allRooms())await del(x.id);
     mem=[];
     const jpg=new Uint8Array([0xff,0xd8,0xff,0xe0,0,16,74,70,73,70,0,1,1,1,2,3,0xff,0xd9]);
     const dt=new DataTransfer();
     dt.items.add(new File([jpg],'auto.jpg',{type:'image/jpeg'}));
     pending={fix:{lat:30.049999,lon:31.239999,acc:12,alt:50,t:now},compass:null,at:now,f:{},cap:null};
     const savedPk=PCKEY;PCKEY=''; /* keep unsealed to inspect meta directly */
     Object.defineProperty($('file'),'files',{value:dt.files,configurable:true});
     await $('file').onchange();
     PCKEY=savedPk;
     const items=await all();
     const savedMeta=items[0]?items[0].meta:null;
     const toastAfterCapture=$('toast').textContent;

     /* Part C: moving at shutter -> no still cluster -> avgMeta returns null */
     avgOnFix({coords:{latitude:30.0460,longitude:31.2370,accuracy:4,altitude:30,speed:1.8},timestamp:now+1000});
     let calledSyncMov=false;
     avgGate(()=>{calledSyncMov=true});
     const metaMov=avgMeta(fix);

     /* Part D: stationary cluster too short (4 fixes over 3 s) -> avgMeta returns null */
     avgBuf=[];
     for(let i=0;i<4;i++){
      avgOnFix({coords:{latitude:30.0470,longitude:31.2380,accuracy:4,altitude:25,speed:0},timestamp:now-3000+i*1000});
     }
     const metaShort=avgMeta(fix);
     return {calledSync,metaStill,toastStill,savedMeta,toastAfterCapture,calledSyncMov,metaMov,metaShort};
    })()""")
    ms = auto_res["metaStill"]
    sm = auto_res["savedMeta"]
    check(
        auto_res["calledSync"] is True
        and isinstance(ms, dict)
        and ms.get("avg_m") == "a"
        and ms.get("avg_ok") is True
        and ms.get("avg_n") == 6
        and ms.get("avg_dur") == 5.0
        and abs(ms.get("lat", 0) - 30.045001) < 1e-4
        and "Position averaged automatically (6 readings)" in auto_res.get("toastStill", ""),
        f"auto mode calls cb synchronously, averages trailing still cluster with avg_m='a' and shows toast ({ms}, toast={auto_res.get('toastStill')!r})",
    )
    check(
        isinstance(sm, dict)
        and sm.get("avg_m") == "a"
        and sm.get("avg_ok") is True
        and abs(sm.get("lat", 0) - ms["lat"]) < 1e-6
        and abs(sm.get("lon", 0) - ms["lon"]) < 1e-6
        and "Position averaged automatically (6 readings)" in auto_res.get("toastAfterCapture", ""),
        f"auto mode replaces photo position in full capture flow and preserves auto toast ({sm}, toast={auto_res.get('toastAfterCapture')!r})",
    )
    check(
        auto_res["calledSyncMov"] is True and auto_res["metaMov"] is None and auto_res["metaShort"] is None,
        f"auto mode returns nothing when moving or cluster < 5 fixes / 5 s (mov={auto_res['metaMov']}, short={auto_res['metaShort']})",
    )
    cleaned_auto = server.clean_meta({"id": "auto-meta-0001", **ms})
    check(
        cleaned_auto.get("avg_m") == "a" and cleaned_auto.get("avg_ok") is True and cleaned_auto.get("avg_n") == 6,
        f"auto mode metadata survives server.clean_meta ({cleaned_auto})",
    )

    # ---- 8. req mode: waits, movement restart, "anyway" -> avg_ok:false, ready tap -> avg_ok:true --------
    req_res = ajs("""(async()=>{
     setGuide({v:40,items:[],opt:{nav:true,gps:{avg:'req',n:5,t:5,sd:2.0}}});
     avgBuf=[];avg=null;avgFix=null;pending=null;
     const now=Date.now();
     fix={lat:30.0444,lon:31.2357,acc:4,alt:20,heading:null,speed:0,t:now};

     /* Subtest A: gate waits, movement restarts, "Anyway" works immediately and yields avg_ok:false */
     let cbCountA=0;
     avgGate(()=>{cbCountA++});
     const sheetOpenA=!$('avgSheet').classList.contains('hide');
     const titleTxt=$('avgTitle').textContent;
     const anywayEnabled=!$('avgAnywayBtn').disabled;
     const anywayTxt=$('avgAnywayBtn').textContent;
     const takeHiddenInitially=$('avgTakeBtn').classList.contains('hide');

     /* Feed 3 stationary fixes (below N=5, T=5) */
     for(let i=0;i<3;i++){
      avgOnFix({coords:{latitude:30.0444+i*0.000001,longitude:31.2357,accuracy:3+i*0.5,altitude:22,speed:0},timestamp:now+i*1000});
     }
     const liveTxt=$('avgLive').textContent;
     const waitedBeforeMove=cbCountA===0;

     /* Move phone ~20 m away (> max(3, 2*4)=8 m) -> should show moved message and restart */
     avgOnFix({coords:{latitude:30.0446,longitude:31.2357,accuracy:4,altitude:22,speed:0},timestamp:now+3000});
     const movedVis=!$('avgMoved').classList.contains('hide');
     const movedTxt=$('avgMoved').textContent;
     const ptsAfterRestart=avgReq?avgReq.pts.length:-1;

     /* Feed 2 more stationary fixes at new spot (total 3 fixes, still not ready) then click Anyway */
     avgOnFix({coords:{latitude:30.044601,longitude:31.235701,accuracy:3.5,altitude:23,speed:0},timestamp:now+4000});
     avgOnFix({coords:{latitude:30.044599,longitude:31.235699,accuracy:3.0,altitude:23,speed:0},timestamp:now+5000});
     $('avgAnywayBtn').click();
     const sheetClosedA=$('avgSheet').classList.contains('hide');
     const metaAnyway=avgMeta(fix);

     /* Subtest B: meeting thresholds (n>=5, dur>=5, sd<=2.0) shows Take photo button, tap calls cb once with avg_ok:true */
     let cbCountB=0;
     avgGate(()=>{cbCountB++});
     const baseB=now+10000;
     for(let i=0;i<6;i++){
      avgOnFix({coords:{latitude:30.0480+i*0.000001,longitude:31.2380-i*0.000001,accuracy:2.0+i*0.2,altitude:40.0+i*0.1,speed:0},timestamp:baseB+i*1000});
     }
     const waitedForTap=cbCountB===0;
     const takeVisWhenReady=!$('avgTakeBtn').classList.contains('hide');
     const takeTxt=$('avgTakeBtn').textContent;
     $('avgTakeBtn').click();
     /* Second click cannot invoke cb again */
     $('avgTakeBtn').click();
     const sheetClosedB=$('avgSheet').classList.contains('hide');
     const metaReady=avgMeta(fix);

     return {
      sheetOpenA,titleTxt,anywayEnabled,anywayTxt,takeHiddenInitially,liveTxt,waitedBeforeMove,
      movedVis,movedTxt,ptsAfterRestart,cbCountA,sheetClosedA,metaAnyway,
      waitedForTap,takeVisWhenReady,takeTxt,cbCountB,sheetClosedB,metaReady
     };
    })()""")
    check(
        req_res["sheetOpenA"] is True
        and req_res["titleTxt"] == "This item needs an averaged position: keep the phone still"
        and req_res["anywayEnabled"] is True
        and req_res["anywayTxt"] == "Take the photo now anyway"
        and req_res["takeHiddenInitially"] is True
        and "3 readings - spread ±" in req_res["liveTxt"]
        and "best ± 3.0 m" in req_res["liveTxt"]
        and req_res["waitedBeforeMove"] is True,
        f"req gate opens live panel, waits, shows live stats and always-enabled Anyway button ({req_res})",
    )
    check(
        req_res["movedVis"] is True
        and req_res["movedTxt"] == "The phone moved - averaging restarted"
        and req_res["ptsAfterRestart"] == 1,
        f"req gate detects movement beyond max(3 m, 2*acc), shows notice and restarts ({req_res})",
    )
    ma = req_res["metaAnyway"]
    check(
        req_res["cbCountA"] == 1
        and req_res["sheetClosedA"] is True
        and isinstance(ma, dict)
        and ma.get("avg_m") == "r"
        and ma.get("avg_ok") is False
        and ma.get("avg_n") == 3
        and abs(ma.get("lat", 0) - 30.0446) < 1e-4,
        f"Anyway button calls cb once and yields avg_m='r', avg_ok=false with partial average ({ma})",
    )
    mr = req_res["metaReady"]
    check(
        req_res["waitedForTap"] is True
        and req_res["takeVisWhenReady"] is True
        and req_res["takeTxt"] == "Take photo"
        and req_res["cbCountB"] == 1
        and req_res["sheetClosedB"] is True
        and isinstance(mr, dict)
        and mr.get("avg_m") == "r"
        and mr.get("avg_ok") is True
        and mr.get("avg_n") == 6
        and mr.get("avg_dur") == 5.0
        and mr.get("avg_best") == 2.0,
        f"req gate reveals Take photo tap button when thresholds met and yields avg_m='r', avg_ok=true ({mr})",
    )
    cleaned_req_bad = server.clean_meta({"id": "req-any-0001", **ma})
    cleaned_req_ok = server.clean_meta({"id": "req-ok-0001", **mr})
    check(
        cleaned_req_bad.get("avg_m") == "r" and cleaned_req_bad.get("avg_ok") is False
        and cleaned_req_ok.get("avg_m") == "r" and cleaned_req_ok.get("avg_ok") is True,
        "req mode metadata (both avg_ok=false and avg_ok=true) survives server.clean_meta",
    )

    # ---- 9. Zero CSP errors ------------------------------------------------------------------------------
    check(len(csp_errors) == 0, f"zero CSP violations ({csp_errors})")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
