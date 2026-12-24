r"""Vehicle tracking on the phone page (QWebEngine, fake BiruniNative): shiftStart carries `send` and `kind` only for a new
app with an office that said vt:1 and a verified pin; the vehicle kind comes only from the office's SIGNED policy; the
room key goes only to the app's own bridge object; sendTo when the tunnel name or recipients change; drain native:true
is respected; the card shows moving or parked, how many wait and when the office last confirmed; the consent text for a
vehicle says what is recorded; no CSP violations.

Run:  engine\bin\python-qgis.bat tests\test_phone_vehicle.py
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

from biruni.field_photos import bridge, bundle, drive_page, handover, policy, server  # noqa: E402
from biruni.field_photos.ladder import b64u, unb64u  # noqa: E402
from biruni.field_photos.recipients import canonical, sign_with  # noqa: E402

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


print("=== Phone page: vehicle tracking (QWebEngine, fake BiruniNative) ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_phone_vehicle_")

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

    def signed_policy(veh=None, mode="live", signer_key=None, room=None):
        policy.set_policy(cert, mode=mode, veh=veh)
        pl = policy.signed(cert, key)
        if signer_key is not None:   # the same text, signed by another identity
            ip, sig = sign_with(bridge.identity(signer_key)[0], pl["l"], prefix=policy.SIGN_PREFIX)
            pl = {"l": pl["l"], "ip": ip, "is": sig}
        return pl

    check(load_page(), "phone page loaded with strict CSP")
    check(wait(lambda: js("typeof appHello==='function' && typeof setVtCap==='function' && !!ROOM") is True, 10),
          "the vehicle path is in the page")

    IDLE = "while(APP.busy||APP.cb.size)await new Promise(r=>setTimeout(r,50));"
    SLEEP = "const SLEEP=ms=>new Promise(r=>setTimeout(r,ms));"

    # a fake app like NativeBridge.kt, recording every request
    ajs(r"""(async()=>{
     localStorage.clear();
     window.MODE='live';plMode=()=>window.MODE;
     window.PUSHED=[];
     Object.defineProperty(navigator,'wakeLock',{configurable:true,value:{request:async()=>{
      const l=new EventTarget();l.released=false;l.release=async()=>{};return l}}});
     const F={log:[],q:[],shift:{on:false,paused:false,running:false},sendOk:true,native:false,
      caps:['gnss1','share1','send1','veh1']};window.F=F;
     F.handle=m=>{switch(m.op){
      case 'hello':return {ok:true,api:1,app:'0.5.0',shift:F.shift,caps:F.caps};
      case 'shiftStart':
       F.shift={on:true,paused:false,running:true,rt:m.rt,sh:m.sh,since:Date.now(),lastFix:0,mode:m.mode,
        kind:m.send?m.kind:'person',native:F.sendOk&&!!m.send,st:'a',wait:0,okAt:0};
       return {ok:true,shift:F.shift,battery:true,send:m.send?F.sendOk:false};
      case 'shiftStop':F.shift={on:false,paused:false,running:false};return {ok:true};
      case 'shiftPolicy':return {ok:true};
      case 'sendTo':return {ok:F.sendToOk!==false};
      case 'drain':return {ok:true,items:F.q.filter(x=>x.i>m.after).slice(0,m.max),native:(F.native||F.nativeFlag)?true:undefined};
      case 'ack':F.acked=m.upto;F.q=F.q.filter(x=>x.i>m.upto);return {ok:true,n:1};
      case 'work':return {ok:true,notify:true,keep:true};
      default:return {ok:false,err:'op'}}};
     window.BiruniNative={onmessage:null,postMessage(s){const m=JSON.parse(s);F.log.push(m);
      setTimeout(()=>{const r=F.handle(m);if(r&&this.onmessage)this.onmessage({data:JSON.stringify(Object.assign({id:m.id},r))})},5)},
      tick(x){this.onmessage({data:JSON.stringify(Object.assign({ev:'tick',queued:F.q.length,shift:F.shift},x||{}))})}};
     await LAD.init();LAD.db=null;LAD._items=[];LAD.tick=()=>{};LAD.cap=true;
     const realPush=LAD.push.bind(LAD);LAD.push=async p=>{window.PUSHED.push(JSON.parse(JSON.stringify(p)));await realPush(p)};
     const realKeep=LAD.keep.bind(LAD);LAD.keep=async p=>{window.PUSHED.push(JSON.parse(JSON.stringify(p)));return await realKeep(p)};
     SHIFT.room=null;SM_CAP=false;VT_CAP=false;APP.ok=false;APP.rtRoom=null;
     await appHello();return true})()""")
    r = ajs("({ok:APP.ok,caps:APP.caps})")
    check(r == {"ok": True, "caps": ["gnss1", "share1", "send1", "veh1"]}, f"the page reads send1 and veh1 ({r})")

    START = r"""(async()=>{shiftStop('user');await new Promise(r=>setTimeout(r,60));F.log.length=0;
     shiftStart(false);await new Promise(r=>setTimeout(r,150));
     const m=F.log.filter(x=>x.op==='shiftStart').pop();shiftStop('user');await new Promise(r=>setTimeout(r,60));return m})()"""

    def started():
        return ajs(START)

    # ---- 1. an old office (no vt:1): nothing new is sent, however good the rest is
    ajs(f"""(async()=>{{VT_CAP=false;localStorage.removeItem('biruni-vt-'+ROOM);ID.ip={json.dumps(office_pub)};
     keep('biruni-tun-'+ROOM,'quiet-fox-123');return true}})()""")
    m = started()
    check(isinstance(m, dict) and m.get("op") == "shiftStart" and "send" not in m and "kind" not in m,
          f"an office without vt:1: no send, no kind ({sorted(m) if isinstance(m, dict) else m})")

    # ---- 2. vt:1 from the office's hello, pin verified: the app gets send; the room key only in shiftStart
    r = ajs(r"""(async()=>{hello({t:'hello',vt:1,nl:1,now:Date.now()},'signed');return {cap:VT_CAP,kept:kept('biruni-vt-'+ROOM)}})()""")
    check(r == {"cap": True, "kept": "1"}, f"a hello with vt:1 turns the capability on, sticky per link ({r})")
    m = started()
    s = (m or {}).get("send") or {}
    check(isinstance(m, dict) and m.get("kind") == "person" and set(s) == {"key", "pin", "to", "dev", "who", "sk", "tun", "own"},
          f"new app + new office + known pin: send and kind (person) ({sorted(s)})")
    check(s.get("key") == key and s.get("pin") == office_pub and s.get("to") == [hk.public] and s.get("tun") == "quiet-fox-123"
          and s.get("own") == "" and isinstance(s.get("dev"), str) and len(s.get("sk")) == 0,
          f"send holds the room key, the full office key, the recipient, the device and the tunnel ({ {k: v for k, v in s.items() if k != 'key'} })")
    log = ajs("F.log.map(x=>JSON.stringify(x))") or []
    leaks = [x[:60] for x in log if key in x and '"op":"shiftStart"' not in x]
    check(not leaks, f"the room key appears in no other message to the app ({leaks})")

    # ---- 3. each missing condition: no send, no kind
    def without(setup, why):
        ajs(f"(async()=>{{{setup};return true}})()")
        m = started()
        ok = isinstance(m, dict) and m.get("op") == "shiftStart" and "send" not in m and "kind" not in m
        check(ok, f"{why}: the shift starts, with no send and no kind")
        ajs(r"""(async()=>{VT_CAP=true;ID.ip=%s;ID.pin=%s;ID.tofu=false;F.caps=['gnss1','share1','send1','veh1'];
         APP.caps=F.caps.slice();PCKEY=%s;keep('biruni-tun-'+ROOM,'quiet-fox-123');return true})()""" %
             (json.dumps(office_pub), json.dumps(pin), json.dumps(hk.public)))
    without("ID.ip=''", "the full office key is not known yet")
    without("ID.ip='AAAA'", "a stored office key that does not hash to the pin")
    without("ID.ip=" + json.dumps(office_pub) + ";ID.pin=null", "no pin at all")
    without("ID.tofu=true", "a pin learnt from the first signer only")
    without("APP.caps=['gnss1','share1']", "an old app without send1")
    without("PCKEY=''", "no recipient to seal for")
    without("VT_CAP=false", "the office did not say vt:1")
    without("APP.caps=['veh1']", "an app with veh1 but without send1")
    m = None
    ajs("(async()=>{keep('biruni-tun-'+ROOM,'BAD name');return true})()")
    m = started()
    check((m.get("send") or {}).get("tun") == "", "a tunnel name that is not a plain host label is sent as empty")
    ajs("(async()=>{keep('biruni-tun-'+ROOM,'quiet-fox-123');return true})()")

    # ---- 4. the vehicle flag: only the office's signed policy can set it
    pl_plain = signed_policy(veh=False)
    r = ajs(f"plTake({json.dumps(pl_plain)})")
    check(r is True, f"a signed policy is taken ({r})")
    check(ajs("appVeh()") is False and (started() or {}).get("kind") == "person", "no veh flag: kind person")
    pl_veh = signed_policy(veh=True)
    forged = dict(pl_plain, l=pl_veh["l"])                               # veh added to a policy signed without it
    other = signed_policy(veh=True, signer_key=other_key)                 # veh set, signed by another identity
    bad2 = json.loads(pl_veh["l"])
    bad2["veh"] = 2
    l2 = canonical(bad2)
    ip2, sig2 = sign_with(bridge.identity(key)[0], l2, prefix=policy.SIGN_PREFIX)
    odd = {"l": l2, "ip": ip2, "is": sig2}                                # properly signed, but veh is not 1
    bare = {"l": pl_veh["l"]}                                             # unsigned
    for name, pl in (("veh added after signing", forged), ("veh signed by another identity", other),
                     ("a veh value other than 1", odd), ("an unsigned policy", bare)):
        r = ajs(f"plTake({json.dumps(pl)})")
        check(r is False and ajs("appVeh()") is False, f"{name}: refused, the vehicle flag stays off ({r})")
    ajs(r"""(async()=>{const c=JSON.parse(kept('biruni-pl-'+ROOM));return c.lst.veh===undefined})()""")
    m = started()
    check(m.get("kind") == "person", "after every forgery the kind is still person")
    r = ajs(f"plTake({json.dumps(pl_veh)})")
    check(r is True and ajs("appVeh()") is True, f"the signed policy with veh:1 is taken ({r})")
    m = started()
    check(m.get("kind") == "vehicle" and (m.get("send") or {}).get("key") == key, "signed veh:1 and an app with veh1: kind vehicle")
    ajs("(async()=>{F.caps=['gnss1','send1'];APP.caps=F.caps.slice();return true})()")
    m = started()
    check(m.get("kind") == "person" and "send" in m, "an app with send1 but without veh1: send, kind person")
    ajs("(async()=>{F.caps=['gnss1','share1','send1','veh1'];APP.caps=F.caps.slice();return true})()")

    # ---- 5. the consent text says what is recorded; consent is remembered with the flag
    r = ajs(r"""(async()=>{keep('biruni-cons-'+ROOM,JSON.stringify({seq:plGet().lst.seq,mode:'live',hh:'',a:true,t:NOW()}));
     const needs1=plNeedsConsent(plGet().lst,'live');
     plOpenConsent(false);const txt=$('consLimit').textContent;
     const plain=Object.assign({},plGet().lst);delete plain.veh;const needs0=plNeedsConsent(plain,'live');
     return {needs1,needs0,txt}})()""")
    check(isinstance(r, dict) and r["needs1"] is True and r["needs0"] is False, f"consent without the flag does not cover a vehicle ({r and {k: r[k] for k in ('needs1', 'needs0')}})")
    check(isinstance(r, dict) and all(w in r["txt"] for w in ("vehicle", "position", "speed", "direction", "battery", "screen is locked", "withdraw".capitalize())),
          f"the vehicle consent text says what is recorded ({r and r['txt'][:80]})")
    r = ajs(r"""(async()=>{try{await recordConsent(true)}catch(e){}const c=consGet();return {veh:c&&c.veh,a:c&&c.a,needs:plNeedsConsent(plGet().lst,'live')}})()""")
    check(r == {"veh": 1, "a": True, "needs": False}, f"accepting stores the vehicle flag with the consent ({r})")
    ajs("(async()=>{$('consSheet').classList.add('hide');return true})()")

    # ---- 6. a running shift: sendTo when the tunnel name or the recipients change
    r = ajs(r"""(async()=>{""" + SLEEP + IDLE + r"""shiftStop('user');await SLEEP(60);F.log.length=0;F.native=false;
     shiftStart(false);await SLEEP(200);await appDrain();await SLEEP(150);""" + IDLE + r"""const first=F.log.filter(x=>x.op==='sendTo').length;
     keep('biruni-tun-'+ROOM,'new-owl-777');await appDrain();for(let i=0;i<40&&!F.log.some(x=>x.op==='sendTo');i++)await SLEEP(100);""" + IDLE + r"""
     const a=F.log.filter(x=>x.op==='sendTo');
     await appDrain();await SLEEP(150);""" + IDLE + r"""const again=F.log.filter(x=>x.op==='sendTo').length;
     PCKEY=%s.slice(0,86)+(%s.slice(86)==='A'?'B':'A');await appDrain();""" % (json.dumps(hk.public), json.dumps(hk.public)) + IDLE + r"""
     for(let i=0;i<40&&F.log.filter(x=>x.op==='sendTo').length<2;i++)await SLEEP(100);
     const b=F.log.filter(x=>x.op==='sendTo');
     return {first,n1:a.length,tun:a[0]&&a[0].tun,pin:a[0]&&a[0].pin,to:a[0]&&a[0].to,keyIn:JSON.stringify(a).includes(KEYB),
      again,n2:b.length,to2:b[1]&&b[1].to,rt:/^[0-9a-f]{32}$/.test(a[0]&&a[0].rt)}})()""")
    check(isinstance(r, dict) and r["first"] == 0 and r["n1"] == 1 and r["tun"] == "new-owl-777" and r["pin"] == office_pub
          and r["to"] == [hk.public] and r["rt"] and not r["keyIn"], f"a new tunnel name reaches the running shift with sendTo ({r})")
    check(isinstance(r, dict) and r["again"] == 1 and r["n2"] == 2 and r["to2"] and r["to2"] != [hk.public],
          "nothing is repeated while nothing changes; new recipients are sent again")
    ajs(f"(async()=>{{PCKEY={json.dumps(hk.public)};return true}})()")

    # ---- 7. drain: native:true means nothing is relayed and nothing acked; otherwise as before
    r = ajs(r"""(async()=>{""" + SLEEP + IDLE + r"""const sh=SHIFT.sh;window.PUSHED=[];F.acked=undefined;
     F.q=[{i:1,k:0,sh:sh,b:{lat:30,lon:31,acc:5,t:2000}}];F.native=true;
     await appDrain();""" + IDLE + r"""const nat={pushed:window.PUSHED.length,acked:F.acked===undefined?null:F.acked,left:F.q.length};
     F.native=false;F.nativeFlag=true;
     await appDrain();""" + IDLE + r"""const flag={pushed:window.PUSHED.length,acked:F.acked===undefined?null:F.acked,left:F.q.length};
     F.nativeFlag=false;await appDrain();""" + IDLE + r"""
     return {nat,flag,plain:{pushed:window.PUSHED.length,acked:F.acked===undefined?null:F.acked,left:F.q.length}}})()""")
    check(isinstance(r, dict) and r["nat"] == {"pushed": 0, "acked": None, "left": 1}
          and r["flag"] == {"pushed": 0, "acked": None, "left": 1}, f"native:true: not relayed, not acked ({r})")
    check(isinstance(r, dict) and r["plain"] == {"pushed": 1, "acked": 1, "left": 0},
          "when the app is not sending natively the page relays as before")

    # ---- 8. the card: moving or parked, how many wait, when the office last confirmed
    ok_at = int(time.time() * 1000) - 5 * 60 * 1000
    r = ajs(r"""(async()=>{""" + SLEEP + r"""const out={};const vt=$('shiftVeh');
     const t=(st,wait,okAt,kind,native)=>{F.shift=Object.assign({},F.shift,{running:true,on:true,kind:kind||'vehicle',
      native:native===undefined?true:native,st:st,wait:wait,okAt:okAt});BiruniNative.tick();return SLEEP(80).then(()=>({
      txt:vt.textContent,hidden:vt.classList.contains('hide')}))};
     out.m=await t('m',3,%d);out.p=await t('p',0,0);out.s=await t('s',12,%d);
     out.junk=await t('zz',-5,'x');out.person=await t('',2,%d,'person',false);
     out.bidi=getComputedStyle(vt).unicodeBidi;out.color=getComputedStyle(vt).color;return out})()""" % (ok_at, ok_at, ok_at))
    check(isinstance(r, dict) and "Moving" in r["m"]["txt"] and "3 waiting" in r["m"]["txt"] and "confirmed at" in r["m"]["txt"]
          and not r["m"]["hidden"], f"moving: state, queue and the office's last word ({r and r['m']})")
    check(isinstance(r, dict) and "Parked" in r["p"]["txt"] and "0 waiting" in r["p"]["txt"] and "not confirmed yet" in r["p"]["txt"],
          f"parked, nothing confirmed yet ({r and r['p']})")
    check(isinstance(r, dict) and "Stopped" in r["s"]["txt"] and "12 waiting" in r["s"]["txt"], "stopped, 12 waiting")
    check(isinstance(r, dict) and r["junk"]["txt"].startswith("0 waiting") and "not confirmed yet" in r["junk"]["txt"],
          f"values from the app are checked: a bad state, a negative queue and a bad time ({r and r['junk']})")
    check(isinstance(r, dict) and r["person"]["hidden"] is True, "a person's shift without native sending shows no vehicle line")
    check(isinstance(r, dict) and r["bidi"] == "plaintext" and r["color"], f"the line is set to follow its own text direction ({r and r['bidi']})")
    r = ajs(r"""(async()=>{""" + SLEEP + r"""const vt=$('shiftVeh');F.shift={on:false,paused:false,running:false};BiruniNative.tick();
     await SLEEP(80);return {hidden:vt.classList.contains('hide'),native:SHIFT.native,kind:SHIFT.kind}})()""")
    check(isinstance(r, dict) and r["hidden"] and r["native"] is False, f"when the shift ends the line goes ({r})")

    # ---- 9. the capability is sticky per link
    r = ajs(r"""(async()=>{VT_CAP=false;SHIFT.room=null;shiftLoad();return VT_CAP})()""")
    check(r is True, "after a reload the capability is still known")
    r = ajs(r"""(async()=>{localStorage.removeItem('biruni-vt-'+ROOM);VT_CAP=true;SHIFT.room=null;shiftLoad();return VT_CAP})()""")
    check(r is False, "and it is per link")

    # ---- 10. a refusal by the app (send refused) leaves the page relaying as today
    r = ajs(r"""(async()=>{""" + SLEEP + r"""VT_CAP=true;F.sendOk=false;shiftStop('user');await SLEEP(60);
     shiftStart(false);await SLEEP(150);const out={on:SHIFT.on,sendOn:APP.sendOn,native:SHIFT.native,kind:SHIFT.kind};
     F.sendOk=true;shiftStop('user');await SLEEP(60);return out})()""")
    check(r == {"on": True, "sendOn": False, "native": False, "kind": "person"}, f"send refused by the app: the shift still starts, the page relays ({r})")
    check(not csp_errors, f"no CSP violations ({csp_errors[:2]})")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
