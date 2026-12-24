r"""The phone page inside Biruni's Android app (B3), against a fake BiruniNative: detection, start handed to the
app (refused without notifications), relay in order with src "app" and ack only after the push, markers held back
for an older office, no double relay, a killed service shown as interrupted, mode and consent changes, an end in
the app followed by the page, and no CSP violations.

Run:  engine\bin\python-qgis.bat tests\test_phone_native.py
"""
import base64
import hashlib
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


print("=== Phone page inside the Biruni app (QWebEngine, fake BiruniNative) ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_phone_native_")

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
    check(wait(lambda: js("typeof appHello==='function' && !!ROOM") is True, 10), "the app path is in the page")

    IDLE = "while(APP.busy||APP.cb.size)await new Promise(r=>setTimeout(r,50));"

    # a fake app: answers like NativeBridge.kt and records every request
    ajs(r"""(async()=>{
     localStorage.clear();
     window.MODE='live';plMode=()=>window.MODE;
     window.PUSHED=[];window.LOCKS=0;
     Object.defineProperty(navigator,'wakeLock',{configurable:true,value:{request:async()=>{window.LOCKS++;
      const l=new EventTarget();l.released=false;l.release=async()=>{};return l}}});
     const F={log:[],q:[],shift:{on:false,paused:false,running:false},startErr:null,notify:true,
      caps:['gnss1','share1','future9']};window.F=F;
     F.handle=m=>{switch(m.op){
      case 'hello':return {ok:true,api:1,app:'0.1.0',shift:F.shift,caps:F.caps};
      case 'shiftStart':if(F.startErr)return {ok:false,err:F.startErr};
       F.shift={on:true,paused:false,running:true,rt:m.rt,sh:m.sh,since:Date.now(),lastFix:0,mode:m.mode};
       return {ok:true,shift:F.shift,battery:false};
      case 'shiftStop':F.shift={on:false,paused:false,running:false};return {ok:true};
      case 'shiftPolicy':return {ok:true};
      case 'drain':return {ok:true,items:F.q.filter(x=>x.i>m.after).slice(0,m.max)};
      case 'ack':F.acked=m.upto;F.ackAfterPush=window.PUSHED.length;F.q=F.q.filter(x=>x.i>m.upto);return {ok:true,n:1};
      case 'driveLink':return F.linkErr?{ok:false,err:F.linkErr}:{ok:true};
      case 'drivePick':return {ok:true};
      case 'work':F.work=m;return {ok:true,notify:F.notify,keep:true};
      default:return {ok:false,err:'op'}}};
     window.BiruniNative={onmessage:null,postMessage(s){const m=JSON.parse(s);F.log.push(m);
      setTimeout(()=>{const r=F.handle(m);if(r&&this.onmessage)this.onmessage({data:JSON.stringify(Object.assign({id:m.id},r))})},5)},
      tick(x){this.onmessage({data:JSON.stringify(Object.assign({ev:'tick',queued:F.q.length,shift:F.shift},x||{}))})}};
     await LAD.init();LAD.db=null;LAD._items=[];LAD.tick=()=>{};LAD.cap=true;
     const realPush=LAD.push.bind(LAD);LAD.push=async p=>{window.PUSHED.push(JSON.parse(JSON.stringify(p)));await realPush(p)};
     const realKeep=LAD.keep.bind(LAD);LAD.keep=async p=>{window.PUSHED.push(JSON.parse(JSON.stringify(p)));return await realKeep(p)};
     SHIFT.room=null;SM_CAP=false;APP.ok=false;APP.rtRoom=null;
     await appHello();return true})()""")

    r = ajs(r"""(async()=>({ok:APP.ok,inapp:document.body.classList.contains('inapp'),
     persist:getComputedStyle($('persistWarn')).display,hello:F.log[0]&&F.log[0].op,v:F.log[0]&&F.log[0].v}))()""")
    check(r == {"ok": True, "inapp": True, "persist": "none", "hello": "hello", "v": 1},
          f"the page finds the app and hides browser-only banners ({r})")
    r = ajs(r"""(async()=>({api:APP.api,caps:APP.caps,gq:GQ.app,share:GQ.share}))()""")
    check(r == {"api": 1, "caps": ["gnss1", "share1", "future9"], "gq": True, "share": True},
          f"hello keeps api 1 and the page reads the app's caps (unknown ones are kept, ignored) ({r})")

    # 1. the app refuses (no notification permission): the shift does not start, the worker is told
    r = ajs(r"""(async()=>{F.startErr='notify';shiftStart(false);await new Promise(r=>setTimeout(r,80));
     const out={on:SHIFT.on,app:SHIFT.app};F.startErr=null;return out})()""")
    check(r == {"on": False, "app": False}, f"no notifications, no shift ({r})")

    # 2. start goes to the app: room hash, mode, hours, texts; no wake lock, no page-side tagging
    r = ajs(r"""(async()=>{window.LOCKS=0;shiftStart(false);await new Promise(r=>setTimeout(r,120));
     const m=F.log.filter(x=>x.op==='shiftStart').pop();
     return {app:SHIFT.app,on:SHIFT.on,rt:/^[0-9a-f]{32}$/.test(m.rt),sh:m.sh===SHIFT.sh&&m.sh.length===8,mode:m.mode,
      hours:Array.isArray(m.hours),title:!!m.texts.title,stop:!!m.texts.stop,locks:window.LOCKS,
      tagged:!!shiftTag({lat:1,lon:1}).sh,sf:shiftHs().sf,warn:$('shiftWarn').textContent.length>0}})()""")
    check(isinstance(r, dict) and r["app"] and r["on"] and r["rt"] and r["sh"] and r["mode"] == "live"
          and r["hours"] and r["title"] and r["stop"], f"start is handed to the app ({r})")
    check(isinstance(r, dict) and r["locks"] == 0 and not r["tagged"] and r["sf"] == 2 and r["warn"],
          "inside the app: no wake lock, no page tagging, sf=2, battery hint shown")

    # 3. relay: in order, identity added, src app; markers held back for an older office; ack after the push
    r = ajs(r"""(async()=>{""" + IDLE + r"""const sh=SHIFT.sh;window.PUSHED=[];
     F.q=[{i:1,k:2,sh:sh,b:{g:2,t:1000,ev:'start',why:'user'}},{i:2,k:0,sh:sh,b:{lat:30,lon:31,acc:5,t:2000}},
          {i:3,k:1,sh:sh,b:{g:1,t:99000,dur:90000,why:'nofix'}},{i:4,k:0,sh:sh,b:{lat:30.001,lon:31,acc:5,t:99000}}];
     await appDrain();""" + IDLE + r"""const old={pushed:window.PUSHED.length,acked:F.acked,left:F.q.length};
     SM_CAP=true;window.PUSHED=[];
     F.q=[{i:5,k:1,sh:sh,b:{g:1,t:200000,dur:70000,why:'gpsoff'}},{i:6,k:0,sh:sh,b:{lat:30.002,lon:31,acc:4,t:200000}}];
     await appDrain();""" + IDLE + r"""const p=window.PUSHED;
     return {old,n:p.length,first:p[0]&&p[0].g,src:p.every(x=>x.src==='app'&&x.sh===sh&&x.id===DEVID),
      acked:F.acked,ackAfterPush:F.ackAfterPush,left:F.q.length}})()""")
    check(isinstance(r, dict) and r["old"] == {"pushed": 2, "acked": 4, "left": 0},
          f"an older office gets the positions only, all acked ({r and r.get('old')})")
    check(isinstance(r, dict) and r["n"] == 2 and r["first"] == 1 and r["src"] and r["acked"] == 6
          and r["ackAfterPush"] == 2 and r["left"] == 0, f"markers and positions relayed in order, ack after push ({r})")

    # 4. a second drain of the same rows adds nothing (the app forgot them after the ack)
    r = ajs(r"""(async()=>{window.PUSHED=[];await appDrain();""" + IDLE + r"""return window.PUSHED.length})()""")
    check(r == 0, f"nothing is relayed twice ({r})")

    # 5. the phone killed the app's service: the page shows it as interrupted; resume keeps the shift id
    r = ajs(r"""(async()=>{const sh=SHIFT.sh;F.shift=Object.assign({},F.shift,{running:false});BiruniNative.tick();
     await new Promise(r=>setTimeout(r,80));const intr={on:SHIFT.on,intr:!!SHIFT.interrupted,btn:$('shiftBtn').textContent};
     shiftStart(true);await new Promise(r=>setTimeout(r,120));const m=F.log.filter(x=>x.op==='shiftStart').pop();
     return {intr,same:m.sh===sh,on:SHIFT.on}})()""")
    check(isinstance(r, dict) and r["intr"] == {"on": False, "intr": True, "btn": "Resume"} and r["same"] and r["on"],
          f"a killed service shows as interrupted and resumes the same shift ({r})")

    # 6. the mode changes: the app is told; consent withdrawn: the app stops the shift
    r = ajs(r"""(async()=>{APP.mode='live';window.MODE='5';shiftPolicyTick(NOW());await new Promise(r=>setTimeout(r,40));
     const pol=F.log.filter(x=>x.op==='shiftPolicy').pop();
     window.MODE='off';plWhy=()=>'consent';shiftPolicyTick(NOW());await new Promise(r=>setTimeout(r,40));
     const stop=F.log.filter(x=>x.op==='shiftStop').pop();window.MODE='live';
     return {pol:pol&&pol.mode,stop:stop&&stop.why,on:SHIFT.on}})()""")
    check(r == {"pol": "5", "stop": "consent", "on": False}, f"mode changes reach the app; consent withdrawal ends it ({r})")

    # 7. the app ended the shift by itself (notification button or 12 h): the page follows
    r = ajs(r"""(async()=>{shiftStart(false);await new Promise(r=>setTimeout(r,120));const was=SHIFT.on;
     F.shift={on:false,paused:false,running:false};BiruniNative.tick();await new Promise(r=>setTimeout(r,80));
     return {was,now:SHIFT.on,btn:$('shiftBtn').textContent}})()""")
    check(r == {"was": True, "now": False, "btn": "Start shift"}, f"an end in the app shows on the page ({r})")

    # 8. a page without the app is unchanged
    r = ajs(r"""(async()=>{const keep=window.BiruniNative;delete window.BiruniNative;const out=await appCall('hello');
     window.BiruniNative=keep;return out})()""")
    check(r is None, "without the app, calls resolve to nothing")

    # 9. Google Drive inside the app: the card asks the app (Google's sign-in opens in the browser), no helper frame
    ev = r"""const EV=m=>BiruniNative.onmessage({data:JSON.stringify(m)});const SLEEP=ms=>new Promise(r=>setTimeout(r,ms));"""
    r = ajs(r"""(async()=>{""" + ev + r"""
     const old=$('driveCard');if(old)old.remove();
     Object.assign(DRV,{on:false,frame:null,win:null,card:null,ready:false,tok:'',exp:0,fold:null,early:null,autoPick:false});
     driveStart();for(let i=0;i<100&&!DRV.tag;i++)await SLEEP(50);
     const c=DRV.card,pop=c.querySelector('.dpop');
     const out={app:DRV.app,frame:!!c.querySelector('iframe'),pop:!pop.classList.contains('hide'),label:pop.textContent,
      state:DRV.state,tag:!!DRV.tag};
     F.log=[];pop.click();await SLEEP(60);out.req=F.log.filter(x=>x.op==='driveLink').map(x=>Object.keys(x).sort().join(','));
     return out})()""")
    check(isinstance(r, dict) and r["app"] and not r["frame"] and r["pop"] and r["label"] == "Link Google Drive"
          and r["state"] == "unlinked" and r["tag"], f"in the app the Drive card has a link button, no helper frame ({r})")
    check(isinstance(r, dict) and r["req"] == ["id,op,v"], f"the link button asks the app for driveLink only ({r})")

    r = ajs(r"""(async()=>{""" + ev + r"""F.log=[];const exp=Date.now()+3600000;
     EV({ev:'driveToken',token:'ya29.test-token',exp:exp});await SLEEP(900);
     const p=F.log.filter(x=>x.op==='drivePick').pop()||{};
     return {ok:DRV.ok(),state:DRV.state,name:p.name===DRV.fname(),token:p.token,exp:p.exp===exp,lang:p.lang,
      label:DRV.card.querySelector('.dpop').textContent}})()""")
    check(isinstance(r, dict) and r["ok"] and r["state"] == "pick" and r["label"] == "Link Google Drive again",
          f"the app's token links Drive ({r})")
    check(isinstance(r, dict) and r["name"] and r["token"] == "ya29.test-token" and r["exp"] and r["lang"] == "en",
          f"with no office folder yet the folder choice follows at once, with the token ({r})")

    r = ajs(r"""(async()=>{""" + ev + r"""const keep=drivePicked;window.PICKED=null;drivePicked=m=>{window.PICKED=m};
     EV({ev:'driveFolder',id:'1AbC_def-123456',name:DRV.fname()});await SLEEP(30);const got=window.PICKED;
     EV({ev:'driveFolder',err:'cancel'});await SLEEP(30);const cancel=DRV.state;
     drivePicked=keep;return {got:got&&got.id==='1AbC_def-123456'&&got.name===DRV.fname(),cancel}})()""")
    check(r == {"got": True, "cancel": "pick"}, f"the chosen folder reaches the page; a cancelled choice asks again ({r})")

    r = ajs(r"""(async()=>{""" + ev + r"""const out={};
     for(const e of ['lost','expired','denied','scope','other']){EV({ev:'driveToken',err:e});await SLEEP(20);out[e]=DRV.state}
     DRV.tok='';DRV.exp=0;
     EV({ev:'driveToken',token:'bad token<',exp:Date.now()+3600000});await SLEEP(20);out.badTok=DRV.ok();
     EV({ev:'driveToken',token:'ya29.old',exp:Date.now()-1});await SLEEP(20);out.oldTok=DRV.ok();
     F.linkErr='browser';driveAppLink();await SLEEP(60);out.browser=DRV.state;
     F.linkErr='op';driveAppLink();await SLEEP(60);out.op=DRV.state;F.linkErr=null;
     return out})()""")
    check(r == {"lost": "lost", "expired": "lost", "denied": "denied", "scope": "denied", "other": "err",
                "badTok": False, "oldTok": False, "browser": "nobrowser", "op": "oldapp"},
          f"errors from the app are told plainly; bad or old tokens are refused ({r})")

    r = ajs(r"""(async()=>{""" + ev + r"""const card=DRV.card;Object.assign(DRV,{on:false});
     EV({ev:'driveToken',token:'ya29.early',exp:Date.now()+3600000});const held=!!DRV.early;
     card.remove();Object.assign(DRV,{card:null,tok:'',exp:0});driveStart();await SLEEP(100);
     return {held,ok:DRV.ok(),tok:DRV.tok}})()""")
    check(r == {"held": True, "ok": True, "tok": "ya29.early"}, f"an answer that comes before the card is kept and used ({r})")

    r = ajs(r"""(async()=>{F.log=[];driveDead();const st=DRV.state,label=DRV.card.querySelector('.dpop').textContent;
     DRV.card.querySelector('.dpop').click();await new Promise(r=>setTimeout(r,60));
     return {st,label,again:F.log.some(x=>x.op==='driveLink')}})()""")
    check(isinstance(r, dict) and r["st"] == "auth" and r["again"] and r["label"] in ("Link Google Drive again",)
          or (isinstance(r, dict) and r["st"] == "auth" and r["again"] and r["label"].startswith("Send photos")),
          f"an expired token asks the app to link again ({r})")
    # 10. background sending (cap work1): the page tells the app what the phone still has to send
    wk = r"""const SLEEP=ms=>new Promise(r=>setTimeout(r,ms));
     const wlog=()=>F.log.filter(x=>x.op==='work');
     const fresh=()=>{if(APP.wk){clearTimeout(APP.wk.timer);APP.wk=undefined}F.log=[]};
     Object.defineProperty(window,'isSecureContext',{configurable:true,value:true});
     Object.defineProperty(navigator,'geolocation',{configurable:true,value:{watchPosition(){return 1},clearWatch(){}}});
     if(!window.__realAll){window.__realAll=all;window.__realFlush=flush}
     window.ITEMS=[];all=async()=>window.ITEMS;"""
    r = ajs(r"""(async()=>{""" + wk + r"""fresh();started=false;LAD._items=[];   // the earlier relays left queued positions
     await appWork(true);await SLEEP(50);const none=wlog().length;       // this app has no work1
     APP.caps=APP.caps.concat(['work1']);fresh();
     await start();await SLEEP(100);const a=wlog()[0]||{};                // the auto-resume: no ask
     APP.wk.t=0;await start({});await SLEEP(100);const b=wlog().pop()||{};   // a tap: asks
     return {none,a:[a.on,a.n,a.s,'ask' in a,a.v,a.op],b:[b.on,b.ask]}})()""")
    check(isinstance(r, dict) and r["none"] == 0, f"without work1 the page sends no work op ({r})")
    check(isinstance(r, dict) and r["a"] == [True, 0, 0, False, 1, "work"] and r["b"] == [True, True],
          f"start() tells the app it works; only a tap (an event) asks for notifications ({r})")

    r = ajs(r"""(async()=>{""" + wk + r"""fresh();started=true;LAD._items=[{q:1}];
     window.ITEMS=[{st:0},{st:1},{st:2},{st:3},{st:9},{id:'c',cap:true,st:0},{}];   // sent, refused and capability rows do not count
     await appWork(true);await SLEEP(60);const m=wlog().pop()||{};LAD._items=[];
     return {on:m.on,n:m.n,s:m.s}})()""")
    check(r == {"on": True, "n": 5, "s": 3},
          f"queued items raise n and s; a refused item and a sent one are not counted ({r})")

    r = ajs(r"""(async()=>{""" + wk + r"""fresh();started=true;window.ITEMS=[{st:0}];
     await appWork();await SLEEP(60);const first=wlog().length;
     await appWork();await SLEEP(60);const same=wlog().length;          // unchanged and under 15 s: nothing
     window.ITEMS=[{st:0},{st:0}];APP.wk.t=Date.now()-2500;await appWork();await SLEEP(60);const changed=wlog().length;
     await appWork();await SLEEP(60);const burst=wlog().length;         // under 2 s since the last one: waits
     return {first,same,changed,burst}})()""")
    check(r == {"first": 1, "same": 1, "changed": 2, "burst": 2}, f"unchanged work is not repeated; a burst waits ({r})")

    r = ajs(r"""(async()=>{""" + wk + r"""fresh();started=true;let fl=0;flush=async()=>{fl++};
     BiruniNative.tick();await SLEEP(80);const plain=fl;
     BiruniNative.tick({work:true});await SLEEP(80);const withWork=fl;const sent=wlog().length;
     flush=window.__realFlush;return {plain,withWork,sent}})()""")
    check(isinstance(r, dict) and r["plain"] == 0 and r["withWork"] == 1 and r["sent"] >= 1,
          f"a tick with work: true flushes the page, and every tick repeats the state ({r})")

    r = ajs(r"""(async()=>{""" + wk + r"""fresh();started=true;F.notify=false;const tl=[],keepToast=toast;toast=s=>tl.push(s);
     await appWork(true);await SLEEP(60);APP.wk.t=0;await appWork(true);await SLEEP(60);
     BiruniNative.onmessage({data:JSON.stringify({ev:'work',notify:false})});await SLEEP(60);
     const once=tl.slice();
     fresh();F.notify=null;tl.length=0;started=true;await appWork(true);await SLEEP(60);const dialog=tl.length;
     F.notify=true;fresh();await appWork(true);await SLEEP(60);const ok=tl.length;
     toast=keepToast;return {once,dialog,ok,txt:T.workNeedNotify}})()""")
    check(isinstance(r, dict) and r["once"] == [r["txt"]] and r["txt"].startswith("Allow notifications so Biruni keeps")
          and r["dialog"] == 0 and r["ok"] == 0,
          f"no notifications: one hint per page load; none while the dialog shows or when allowed ({r})")

    r = ajs(r"""(async()=>{""" + wk + r"""fresh();started=true;const keep=window.BiruniNative;delete window.BiruniNative;
     let err='';try{await appWork(true,true);await count();await start({})}catch(e){err=String(e)}
     window.BiruniNative=keep;all=window.__realAll;started=false;return {err}})()""")
    check(r == {"err": ""}, f"without the app nothing throws ({r})")

    # 11. saving and sending a backup file through the app (cap file1): a fake app that checks every chunk like
    #     FileXfer.kt does (strict seq, exact size, chained SHA-256), over binary frames and over base64
    def chain_hex(chunks):
        c = bytes(32)
        for ch in chunks:
            c = hashlib.sha256(c + hashlib.sha256(ch).digest()).digest()
        return c.hex()

    check(chain_hex([b"abc", b"def"]) == "f191db04b526f1e7a178d5da326687c0b27b531fbabde4f555ca7fdd6a239964"
          and chain_hex([bytes(range(256)), b"\xff" * 5, b"z"])
          == "ef08354f50eeb55c80b6a24373530f8421e68b451867311663b649f29be2075d",
          "the hash chain gives the same sums as FileXferTest.kt")

    ajs(r"""(async()=>{
     const hex=u=>Array.from(u,v=>v.toString(16).padStart(2,'0')).join('');
     const sha=async u=>new Uint8Array(await crypto.subtle.digest('SHA-256',u));
     const FX={x:7000,open:null,finished:[],shares:[],aborts:[],log:[],chunk:64,binOk:true,failBin:false,failEnd:null,
      beginErr:null,saved:true,where:'downloads',shareErr:null,frames:0,texts:0,lens:[]};window.FX=FX;
     const dec=(typeof b64u==='object'?b64u:H64).dec;
     FX.reset=()=>{Object.assign(FX,{open:null,finished:[],shares:[],aborts:[],log:[],binOk:true,failBin:false,failEnd:null,
      beginErr:null,saved:true,where:'downloads',shareErr:null,frames:0,texts:0,lens:[]});F.log=[]};
     FX.take=async(x,seq,u,frame)=>{const o=FX.open;if(!o||o.x!==x)return {ok:false,err:'gone'};
      if(!u||o.bin!==frame||(frame&&FX.failBin))return {ok:false,err:'args'};
      if(seq!==o.next)return {ok:false,err:'seq'};
      if(u.length<1||u.length>FX.chunk||o.got+u.length>o.size)return {ok:false,err:'size'};
      const cc=new Uint8Array(64);cc.set(o.c,0);cc.set(await sha(u),32);o.c=await sha(cc);
      o.parts.push(u.slice());o.got+=u.length;o.next++;if(frame)FX.frames++;else FX.texts++;FX.lens.push(u.length);
      return {ok:true,got:o.got}};
     FX.ops={
      fileBegin:async m=>{if(FX.beginErr)return {ok:false,err:FX.beginErr};
       if(!/^[A-Za-z0-9._-]+\.(bfx|jpg)$/.test(m.name)||!(m.size>0))return {ok:false,err:'args'};
       if(FX.open)return {ok:false,err:'busy'};
       const bin=FX.binOk&&m.bin!==false;
       FX.open={x:++FX.x,name:m.name,size:m.size,bin:bin,got:0,next:0,parts:[],c:new Uint8Array(32)};
       return {ok:true,x:FX.open.x,bin:bin,chunk:FX.chunk}},
      fileChunk:async m=>FX.take(m.x,m.seq,typeof m.b==='string'?dec(m.b):null,false),
      fileEnd:async m=>{const o=FX.open;if(!o||o.x!==m.x)return {ok:false,err:'gone'};FX.open=null;
       if(o.got!==o.size)return {ok:false,err:'size'};
       if(m.sum!==hex(o.c))return {ok:false,err:'sum'};
       if(FX.failEnd)return {ok:false,err:FX.failEnd};
       const bytes=new Uint8Array(o.size);let p=0;for(const q of o.parts){bytes.set(q,p);p+=q.length}
       FX.finished.push({x:o.x,name:o.name,sum:m.sum,bytes:bytes});
       return {ok:true,saved:FX.saved,where:FX.saved?FX.where:''}},
      fileShare:async m=>{FX.shares.push(m);return FX.shareErr?{ok:false,err:FX.shareErr}:{ok:true}},
      fileAbort:async m=>{FX.aborts.push(m.x);if(FX.open&&FX.open.x===m.x)FX.open=null;return {ok:true}}};
     BiruniNative.postMessage=function(s){
      if(typeof s!=='string'){const dv=new DataView(s),x=dv.getUint32(4,false),seq=dv.getUint32(8,false);
       FX.log.push({x:x,seq:seq,magic:String.fromCharCode(...new Uint8Array(s,0,4)),len:s.byteLength});
       Promise.resolve().then(async()=>{const r=await FX.take(x,seq,new Uint8Array(s,12),true);
        this.onmessage({data:JSON.stringify(Object.assign({id:'f'+x+'-'+seq},r))})});return}
      const m=JSON.parse(s);F.log.push(m);   /* answered at once, not by a timer: a page nobody looks at throttles timers */
      const send=r=>{if(r&&this.onmessage)this.onmessage({data:JSON.stringify(Object.assign({id:m.id},r))})};
      if(FX.ops[m.op])Promise.resolve().then(async()=>send(await FX.ops[m.op](m)));
      else setTimeout(()=>send(F.handle(m)),5)};
     if(!APP.caps.includes('file1'))APP.caps=APP.caps.concat(['file1']);
     window.BIRUNI_NO_AUTODL=true;window.CLICKS=0;document.addEventListener('click',()=>{window.CLICKS++},true);
     for(const [n,k] of [['nat-photo-0001',1],['nat-photo-0002',5]]){
      const jpg=new Uint8Array([0xff,0xd8,0xff,0xe0,0,16,74,70,73,70,0,1,k,2,3,4,0xff,0xd9]);
      await put({id:n,blob:new Blob([jpg],{type:'image/jpeg'}),meta:{id:n,lat:30.04+k/1e4,lon:31.23,acc:4,t:1763370000000+k,
       surveyor:'NatSecret',by:'NatSecret',note:'NatNote',kind:'Pole'},st:0,room:ROOM})}
     return true})()""")

    EXP_JS = r"""(async()=>{const tl=[],kt=toast;toast=s=>tl.push(s);
     const before={ex:safeCounterGet(SAFE_EX_KEY,safeExMem),last:kept('biruni-last-export-'+ROOM)||''};
     let bundles;try{bundles=await exportBundles()}finally{toast=kt}
     while(APP.fileBusy)await new Promise(r=>setTimeout(r,20));
     return {n:bundles.length,fin:FX.finished.map(f=>({x:f.x,name:f.name,sum:f.sum,b:b64u.enc(f.bytes)})),
      shares:FX.shares,aborts:FX.aborts,frames:FX.frames,texts:FX.texts,maxLen:Math.max(0,...FX.lens),
      magic:FX.log.every(f=>f.magic==='BFC1'),ops:F.log.map(x=>x.op).filter(o=>/^file/.test(o)),
      begins:F.log.filter(x=>x.op==='fileBegin').map(x=>x.bin),
      chunkKeys:F.log.filter(x=>x.op==='fileChunk').map(x=>Object.keys(x).sort().join(',')).filter((v,i,a)=>a.indexOf(v)===i),
      ex:safeCounterGet(SAFE_EX_KEY,safeExMem)-before.ex,moved:(kept('biruni-last-export-'+ROOM)||'')!==before.last,
      info:$('exportInfo').textContent,toast:tl,clicks:window.CLICKS}})()"""

    def unb64(s):
        return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

    SAVED_DL = "Saved on this phone in Downloads/Biruni. Choose an app to send it."
    SAVED_APP = "Kept inside the app on this phone. Send it now to keep a copy outside the app."
    FAIL = "The app could not save the backup. Try again."

    # binary frames: the export reaches the app whole, the office imports it, and it counts as made
    ajs(r"""(async()=>{FX.reset();FX.chunk=64;return true})()""")
    r = ajs(EXP_JS)
    fin = r.get("fin") if isinstance(r, dict) else []
    raw1 = unb64(fin[0]["b"]) if fin else b""
    check(isinstance(r, dict) and r["n"] == 1 and len(fin) == 1 and fin[0]["name"].endswith(".bfx")
          and r["ops"] == ["fileBegin", "fileEnd", "fileShare"] and r["begins"] == [True],
          f"in the app the export goes begin, binary chunks, end, one share ({r and r.get('ops')})")
    check(isinstance(r, dict) and r["frames"] >= 2 and r["texts"] == 0 and r["maxLen"] <= 64 and r["magic"],
          f"the chunks are binary frames with the BFC1 header, none above the size the app gave ({r and (r['frames'], r['maxLen'])})")
    check(isinstance(r, dict) and len(r["shares"]) == 1 and r["shares"][0]["xs"] == [f["x"] for f in fin]
          and bool(r["shares"][0]["title"]), f"one fileShare names the saved file ({r and r.get('shares')})")
    check(bool(fin) and fin[0]["sum"] == chain_hex([raw1[i:i + 64] for i in range(0, len(raw1), 64)]),
          "the sum the page sent is the chain of the chunks, recomputed in Python")
    store = server.PhotoStore(os.path.join(work, "native_office"))
    try:
        res = bundle.import_bundle(raw1, store, hk)
    except Exception as e:      # noqa: BLE001
        res = {"error": str(e)}
    check(res.get("total") == 2 and res.get("imported") == 2, f"the office imports what the app received ({res})")
    check(isinstance(r, dict) and r["ex"] == 1 and r["moved"] and r["info"].startswith(SAVED_DL)
          and r["toast"] and r["toast"][-1].startswith(SAVED_DL),
          f"saved, so it counts as made and the worker is told where it is ({r and (r['ex'], r['info'])})")

    # base64 (an app whose WebView takes no ArrayBuffer): the same bytes arrive
    ajs(r"""(async()=>{FX.reset();FX.chunk=64;FX.binOk=false;return true})()""")
    r = ajs(EXP_JS)
    fin2 = r.get("fin") if isinstance(r, dict) else []
    check(isinstance(r, dict) and r["frames"] == 0 and r["texts"] >= 2 and r["begins"] == [True]
          and r["chunkKeys"] == ["b,id,op,seq,v,x"] and r["ex"] == 1,
          f"without ArrayBuffer support the chunks go as base64 messages ({r and (r['frames'], r['texts'], r['chunkKeys'])})")
    check(bool(fin2) and bool(fin) and fin2[0]["b"] == fin[0]["b"] and fin2[0]["sum"] == fin[0]["sum"],
          "binary and base64 give the same file and the same sum")

    # older phone: kept in the app's own folder, said honestly
    ajs(r"""(async()=>{FX.reset();FX.chunk=64;FX.where='app';return true})()""")
    r = ajs(EXP_JS)
    check(isinstance(r, dict) and r["info"].startswith(SAVED_APP) and r["ex"] == 1,
          f"Android 8-9: it says the file is in the app's folder ({r and r.get('info')})")

    # the share sheet could not open (nothing to send to / the app went behind): the file is kept, the export counts
    ajs(r"""(async()=>{FX.reset();FX.chunk=64;FX.shareErr='hidden';return true})()""")
    r = ajs(EXP_JS)
    check(isinstance(r, dict) and r["ex"] == 1 and r["aborts"] == [] and r["info"].startswith(SAVED_DL),
          f"a refused share sheet keeps the saved file and counts it ({r and (r['ex'], r['aborts'])})")

    # the app refuses at the end (sum), saves nothing (saved:false), or has no room: told, aborted, not counted
    ajs(r"""(async()=>{FX.reset();FX.chunk=64;FX.failEnd='sum';return true})()""")
    r = ajs(EXP_JS)
    check(isinstance(r, dict) and r["ex"] == 0 and not r["moved"] and r["info"] == FAIL and r["toast"] == [FAIL]
          and r["shares"] == [] and len(r["aborts"]) == 1 and r["ops"][-2:] == ["fileEnd", "fileAbort"],
          f"fileEnd error: fileAbort, the failure text, no share, not counted ({r})")
    ajs(r"""(async()=>{FX.reset();FX.chunk=64;FX.saved=false;return true})()""")
    r = ajs(EXP_JS)
    check(isinstance(r, dict) and r["ex"] == 0 and not r["moved"] and r["info"] == FAIL and r["shares"] == []
          and len(r["aborts"]) == 1, f"a file that was not saved is not counted and not shared ({r})")
    ajs(r"""(async()=>{FX.reset();FX.beginErr='space';return true})()""")
    r = ajs(EXP_JS)
    check(isinstance(r, dict) and r["ex"] == 0 and r["info"] == "Not enough free space on this phone to save the backup."
          and r["ops"] == ["fileBegin"], f"no room on the phone is said plainly ({r and r.get('info')})")

    # the first binary chunk fails: the page tries the same file once more in base64
    ajs(r"""(async()=>{FX.reset();FX.chunk=64;FX.failBin=true;return true})()""")
    r = ajs(EXP_JS)
    check(isinstance(r, dict) and r["begins"] == [True, False] and r["ops"][:3] == ["fileBegin", "fileAbort", "fileBegin"]
          and r["ex"] == 1 and r["texts"] >= 2 and len(r["fin"]) == 1,
          f"a failing first binary chunk retries the file once with bin:false ({r and (r['begins'], r['ops'][:4])})")

    # several files, one share sheet; a .jpg too; every file arrives whole and in order
    r = ajs(r"""(async()=>{FX.reset();FX.chunk=64;const mk=n=>Uint8Array.from({length:n},(_,i)=>(i*7+n)&255);
     const parts=[mk(1000),mk(130),mk(1)];window.PARTS=parts;
     const kb=buildBundles;buildBundles=async()=>{lastBuildMeta={skipped:0,unsealed:0};
      return parts.map((u,i)=>({name:'biruni-20261214-t-'+(i+1)+'.bfx',blob:new Blob([u]),count:1}))};
     let out;try{out=await EXP_RUN()}finally{buildBundles=kb}return out})()""".replace("EXP_RUN()", EXP_JS))
    eq = isinstance(r, dict) and len(r["fin"]) == 3 and [len(unb64(f["b"])) for f in r["fin"]] == [1000, 130, 1]
    check(eq and r["ops"] == ["fileBegin", "fileEnd"] * 3 + ["fileShare"] and len(r["shares"]) == 1
          and r["shares"][0]["xs"] == [f["x"] for f in r["fin"]] and r["ex"] == 1,
          f"three files, one fileShare with all their numbers, in order ({r and (r['ops'], r['shares'])})")
    check(eq and all(f["sum"] == chain_hex([unb64(f["b"])[i:i + 64] for i in range(0, len(unb64(f["b"])), 64)])
                     for f in r["fin"]), "every file's sum matches its chunks (a one-byte file too)")
    r = ajs(r"""(async()=>{FX.reset();FX.chunk=64;const u=Uint8Array.from({length:200},(_,i)=>i&255);
     const a=await appShareFile(new Blob([u]),'biruni-rescue-abc.jpg');
     const none=await appShareFiles([],'x',null);const big=await appShareFiles([{blob:new Blob([]),name:'a.bfx'}],'x',null);
     return {a,none,big,name:FX.finished[0]&&FX.finished[0].name,len:FX.finished[0]&&FX.finished[0].bytes.length,
      shares:FX.shares.length}})()""")
    check(r == {"a": {"ok": True, "saved": True, "where": "downloads", "shared": True, "err": ""},
                "none": {"ok": False, "err": "args"}, "big": {"ok": False, "err": "args"},
                "name": "biruni-rescue-abc.jpg", "len": 200, "shares": 1},
          f"a single .jpg goes the same way; nothing or an empty file is refused ({r})")

    # a tapped link in the app asks the app (no browser download); the app without file1 gets the update hint
    r = ajs(r"""(async()=>{FX.reset();FX.chunk=64;await exportBundles();
     FX.shares=[];FX.finished=[];window.CLICKS=0;const before=safeCounterGet(SAFE_EX_KEY,safeExMem);
     const a=$('exportLinks').firstChild;const prevented=!a.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}));
     for(let i=0;i<100&&!FX.shares.length;i++)await new Promise(r=>setTimeout(r,30));
     while(APP.fileBusy)await new Promise(r=>setTimeout(r,20));
     return {prevented,shares:FX.shares.length,fin:FX.finished.length,
      ex:safeCounterGet(SAFE_EX_KEY,safeExMem)-before}})()""")
    check(r == {"prevented": True, "shares": 1, "fin": 1, "ex": 1}, f"tapping the link in the app saves and shares ({r})")
    ajs(r"""(async()=>{FX.reset();window.OLDCAPS=APP.caps;APP.caps=APP.caps.filter(c=>c!=='file1');window.CLICKS=0;return true})()""")
    r = ajs(EXP_JS)
    check(isinstance(r, dict) and r["ops"] == [] and r["ex"] == 0 and not r["moved"] and r["clicks"] == 0
          and r["info"] == "This version of the app cannot save the backup. Update the Biruni app."
          and r["toast"] == [r["info"]],
          f"an app without file1: update hint, no click on the link, no file op, not counted ({r})")
    ajs(r"""(async()=>{APP.caps=window.OLDCAPS;FX.reset();FX.chunk=64;return true})()""")

    # a rescued photo goes the same way and the rescue counter follows the same rule
    RES_JS = r"""(async()=>{const tl=[],kt=toast;toast=s=>tl.push(s);const before=safeCounterGet(SAFE_RV_KEY,safeRvMem);
     const jpg=new Uint8Array([0xff,0xd8,0xff,0xe0,0,16,74,70,73,70,0,1,9,9,3,4,0xff,0xd9]);
     let out;try{out=await safeShareRescue({id:'nat-r1',blob:new Blob([jpg],{type:'image/jpeg'}),
      meta:{id:'nat-r1',t:1763370000999},st:0,room:ROOM})}finally{toast=kt}
     return {name:out&&out.name,shared:out&&out.shared,rv:safeCounterGet(SAFE_RV_KEY,safeRvMem)-before,toast:tl,
      fin:FX.finished.map(f=>f.name),shares:FX.shares.length,aborts:FX.aborts.length,clicks:window.CLICKS}})()"""
    ajs(r"""(async()=>{FX.reset();FX.chunk=64;return true})()""")
    r = ajs(RES_JS)
    check(isinstance(r, dict) and re.fullmatch(r"biruni-rescue-nat-r1\.(bfx|jpg)", r["name"] or "") and r["shared"]
          and r["rv"] == 1 and r["toast"] == [SAVED_DL] and r["fin"] == [r["name"]] and r["shares"] == 1 and r["clicks"] == 0,
          f"a rescued photo is saved and shared by the app and counted ({r})")
    ajs(r"""(async()=>{FX.reset();FX.chunk=64;FX.failEnd='io';return true})()""")
    r = ajs(RES_JS)
    check(isinstance(r, dict) and r["shared"] is False and r["rv"] == 0 and r["toast"] == [FAIL] and r["shares"] == 0
          and r["aborts"] == 1, f"a rescue the app could not save is not counted ({r})")

    check(not csp_errors, f"no CSP violations ({csp_errors[:2]})")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
