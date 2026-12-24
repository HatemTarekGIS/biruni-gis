r"""Phone page, the small faults of the review (QWebEngine, 360 px): a wrong clock is corrected with the difference known
when the photo was taken, a long word never widens the page, question boxes and sheets have names, light colours can be
read in the sun and buttons can be hit, a second tab follows the first, and new work hours reach a shift in the app.

Run:  engine\bin\python-qgis.bat tests\test_phone_sweep.py
"""
import base64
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

from qgis.PyQt.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402
from qgis.PyQt.QtWebEngineCore import (  # noqa: E402
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
)
from qgis.PyQt.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

from biruni.field_photos import bridge, drive_page, handover, server  # noqa: E402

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


bridge.RELAYS = bridge.LEGACY_RELAYS = bridge.MQTT = bridge.LEGACY_MQTT = ()
bridge.NTFY = bridge.OWN = ""
work = tempfile.mkdtemp(prefix="biruni_sweep_")
key = bridge.new_key()
pin = bridge.identity(key)[1]
hk = handover.HandoverKey(os.path.join(work, "cert"))
csp_page = bridge.with_csp(bridge.phone_page(server.all_phone_texts()), connect=(drive_page.API,), frames=(drive_page.HELPER,))


class _Offline(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        if info.requestUrl().host():
            info.block(True)


profile = QWebEngineProfile()
interceptor = _Offline()
profile.setUrlRequestInterceptor(interceptor)
page = QWebEnginePage(profile)
page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
view = QWebEngineView()
view.setPage(page)
view.resize(360, 800)
view.show()
violations = []


def console(level, msg, line, source):
    print("  js:", msg, line, flush=True)
    if "Content Security" in msg:
        violations.append(msg)


page.javaScriptConsoleMessage = console


def js(code):
    box = []
    page.runJavaScript(code, box.append)
    wait(lambda: bool(box), 10)
    return box[0] if box else None


def ajs(expr, timeout=20):
    page.runJavaScript("window.__r=undefined;(async()=>{try{window.__r=JSON.stringify(await (%s))}"
                       "catch(e){window.__r=JSON.stringify('error '+(e&&e.stack||e))}})()" % expr)
    wait(lambda: js("window.__r!==undefined") is True, timeout)
    v = js("window.__r")
    return json.loads(v) if isinstance(v, str) else None


ready = []
page.loadFinished.connect(ready.append)
page.setHtml(csp_page, QUrl(f"https://photos.sweep.invalid/p/#k={key}&i={pin}&l=ar&d=1&pk={hk.public}"))
wait(lambda: bool(ready), 20)
check(wait(lambda: js("typeof sendItem==='function'&&typeof count==='function'&&!!ROOM&&!!PCKEY&&!!db") is True, 20),
      "the phone page is up")

# ---- a wrong clock: the difference known when the photo was taken goes with it (G2-03)
days3 = 3 * 86400000
r = ajs("""(async()=>{SKEW=%d;SKEW_OK=true;
 const t=Date.now(),m={id:'clock000001',t:t,lat:24.7,lon:46.7,acc:5};
 let it=await put({id:m.id,blob:new Blob(['x'],{type:'image/jpeg'}),meta:m,room:ROOM});
 SKEW=5000;            /* the phone's clock was set right before the photo could leave */
 it=await put(it);
 const b=new Uint8Array(await it.blob.arrayBuffer());let s='';for(const c of b)s+=String.fromCharCode(c);
 return {t:t,meta:it.meta,blob:btoa(s),row:dayRow({id:'clock000002',t:t,lat:1,lon:2,tu:1,dt:%d},ROOM)}})()""" % (days3, days3))
ok = isinstance(r, dict) and r["meta"].get("sealed") == 1
check(ok and r["meta"].get("dt") == days3 and r["meta"].get("tu") == 1,
      f"the sealed record carries the difference measured at capture, in clear too ({r and r.get('meta')})")
if ok:
    inner, _data = hk.open(base64.b64decode(r["blob"]))
    check(inner.get("tu") == 1 and inner.get("dt") == days3,
          f"and inside the seal, so Drive and backup files are corrected too ({inner.get('tu')}, {inner.get('dt')})")
    rec = server.clean_meta(dict(inner, id="clock000001"))
    import datetime as _dt
    got = _dt.datetime.fromisoformat(rec["taken"]).timestamp() * 1000
    check(abs(got - (r["t"] + days3)) < 2000 and rec.get("taken_raw"), "the office dates it right and keeps the phone's time")
    check(r["row"].get("dt") == days3, "the day log shows the same time as the office")
small = server.clean_meta({"id": "clock000003", "lat": 1, "lon": 2, "t": 1_700_000_000_000, "tu": 1, "dt": 600_000})
check(small.get("taken_raw") and not small.get("time_shift"),
      f"a correction of minutes keeps the phone's own time without flagging it ({small.get('taken_raw')})")
r = ajs("""(async()=>{SKEW=30000;SKEW_OK=true;
 const it=await put({id:'clock000004',blob:new Blob(['x']),meta:{id:'clock000004',t:Date.now(),lat:1,lon:2},room:ROOM});
 return it.meta.dt===undefined&&it.meta.tu===undefined})()""")
check(r is True, "a clock that is right within two minutes changes nothing")
r = ajs("""(async()=>{SKEW=600000;SKEW_OK=true;ntClock();const e=$('clockWarn');
 const a=!!e&&!e.classList.contains('hide')&&e.textContent.length>10;SKEW=60000;ntClock();
 return {a:a,b:!!e&&e.classList.contains('hide')}})()""")
check(r == {"a": True, "b": True}, f"a clock more than five minutes off is told to the surveyor ({r})")

# ---- a long word never widens the page (G2-07)
r = ajs("""(async()=>{const w='ا'.repeat(60),x='W'.repeat(60);
 ['iosGate','iosPaste','intro'].forEach(i=>$(i)&&$(i).classList.add('hide'));$('work').classList.remove('hide');
 drawFormIn($('form'),[{name:'a',label:w,type:'text'},{name:'b',label:x,type:'choice',choices:[x,'ب']}],{},()=>{},{});
 await new Promise(r=>setTimeout(r,400));
 let over=0;for(const e of $('form').querySelectorAll('.lbl,.kinds button'))if(e.getBoundingClientRect().width>360)over++;
 return {w:document.documentElement.scrollWidth,vw:innerWidth,over:over}})()""")
check(isinstance(r, dict) and r["vw"] <= 360 and r["w"] <= r["vw"] and r["over"] == 0, f"60 letters without a space wrap ({r})")

# ---- names for screen readers (G2-08)
r = ajs("""(async()=>{drawFormIn($('form'),[{name:'t',label:'Pole number',type:'text'},{name:'d',label:'Day',type:'date'},
  {name:'c',label:'State',type:'choice',choices:['A','B']},{name:'n',label:'Notes',type:'longtext'}],{},()=>{},{});
 const boxes=[...$('form').querySelectorAll('input,textarea')].map(e=>e.getAttribute('aria-label'));
 const chips=$('form').querySelector('.kinds');chips.children[1].click();await new Promise(r=>setTimeout(r,60));
 const pr=[...chips.children].map(b=>b.getAttribute('aria-pressed'));
 $('sheet').classList.add('hide');$('langBtn').focus();$('langBtn').click();await new Promise(r=>setTimeout(r,120));
 const s=$('sheet'),inside=s.contains(document.activeElement);
 const sheets=[...document.querySelectorAll('.sheet')].filter(e=>e.getAttribute('role')!=='dialog'||
   !(e.getAttribute('aria-label')||e.getAttribute('aria-labelledby'))).map(e=>e.id);
 s.classList.add('hide');await new Promise(r=>setTimeout(r,120));
 return {boxes:boxes,group:chips.getAttribute('role')+'|'+chips.getAttribute('aria-label'),pr:pr,inside:inside,sheets:sheets,
  back:document.activeElement&&document.activeElement.id,job:$('capJob').getAttribute('aria-labelledby'),
  st:$('st').getAttribute('aria-live'),toast:$('toast').getAttribute('aria-live')}})()""")
r = r if isinstance(r, dict) else {}
check(r.get("boxes") == ["Pole number", "Day", "Notes"], f"question boxes are named by their question ({r.get('boxes')})")
check(r.get("group") == "group|State" and r.get("pr") == ["false", "true"], f"choices say which one is chosen ({r.get('pr')})")
check(r.get("sheets") == [] and r.get("inside") and r.get("back") == "langBtn",
      f"sheets are named dialogs that take the focus and give it back ({r})")
check(r.get("job") == "lCap" and r.get("st") == "polite" and r.get("toast") == "polite", "the job list is named, messages are spoken")

# ---- light theme: contrast and touch targets (G2-09)
r = ajs("""(async()=>{const cs=getComputedStyle(document.documentElement),out={};
 const lum=h=>{const n=parseInt(h.slice(1),16),f=v=>{v/=255;return v<=.03928?v/12.92:Math.pow((v+.055)/1.055,2.4)};
  return .2126*f(n>>16)+.7152*f((n>>8)&255)+.0722*f(n&255)};
 const cr=(a,b)=>{const x=lum(a),y=lum(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05)};
 for(const k of ['accent','fair','good','poor'])out[k]=+cr(cs.getPropertyValue('--'+k).trim(),'#FFFFFF').toFixed(2);
 out.soft=+cr(cs.getPropertyValue('--accent').trim(),cs.getPropertyValue('--soft').trim()).toFixed(2);
 out.dark=matchMedia('(prefers-color-scheme:dark)').matches;
 const box=document.createElement('div');$('work').appendChild(box);const h={};
 for(const [c,tag] of [['cbtn','button'],['ghost cdel','button'],['ghost','button'],['pill','button']]){
  const b=document.createElement(tag);b.className=c;b.textContent='x';box.appendChild(b);h[c]=b.getBoundingClientRect().height}
 box.remove();out.h=h;return out})()""")
r = r if isinstance(r, dict) else {}
if not r.get("dark"):
    check(all(r.get(k, 0) >= 4.5 for k in ("accent", "fair", "good", "poor", "soft")), f"light colours read on white ({r})")
check(all(v >= 44 for v in (r.get("h") or {"none": 0}).values()), f"buttons are at least 44 px high ({r.get('h')})")

# ---- a second tab (G2-10): what the other one delivered is counted and ticked here too
r = ajs("""(async()=>{thumb({id:'other000001',blob:new Blob(['x']),meta:{id:'other000001'}},'…');await count();
 const before=+$('nSent').textContent,k='biruni-sent-'+ROOM;
 localStorage.setItem(k,JSON.stringify({d:sentDay(),ids:[...SENT_IDS,'other000001']}));
 window.dispatchEvent(new StorageEvent('storage',{key:k}));await new Promise(r=>setTimeout(r,200));
 return {before:before,after:+$('nSent').textContent,
  badge:document.querySelector('#list [data-id="other000001"] .badge').textContent}})()""")
check(isinstance(r, dict) and r["after"] == r["before"] + 1 and r["badge"].startswith("✓"), f"the other tab's delivery shows ({r})")

# ---- new work hours reach a shift that runs in the app (L07-2)
r = ajs("""(async()=>{const L=[];appCall=async(op,o)=>{L.push(Object.assign({op:op},o||{}));return {ok:true}};
 appSendSync=async()=>{};const day=new Date(NOW()).getUTCDay(),all=[[0,0,1440],[1,0,1440],[2,0,1440],[3,0,1440],[4,0,1440],[5,0,1440],[6,0,1440]];
 let LST={mode:'live',hours:all,tz:0},agreed=true;plGet=()=>({lst:LST});plRawMode=()=>'live';plHasConsent=()=>agreed;
 plMode=()=>agreed&&plInHours(LST.hours,LST.tz,NOW())?'live':'off';
 Object.assign(SHIFT,{on:true,app:true,sh:'sh000001',since:NOW(),paused:false});APP.mode='live';APP.polSig=undefined;
 shiftPolicyTick(NOW());L.length=0;
 shiftPolicyTick(NOW());const same=L.length;
 LST={mode:'live',hours:[[(day+3)%7,0,60]],tz:0};shiftPolicyTick(NOW());const narrowed=L.slice();L.length=0;
 LST={mode:'live',hours:[[(day+4)%7,0,60]],tz:0};agreed=false;shiftPolicyTick(NOW());await new Promise(r=>setTimeout(r,60));
 return {same:same,narrowed:narrowed,asked:L,on:SHIFT.on}})()""")
r = r if isinstance(r, dict) else {}
n = [x for x in r.get("narrowed", []) if x["op"] == "shiftPolicy"]
check(r.get("same") == 0, f"an unchanged policy is not sent again ({r.get('same')})")
check(len(n) == 1 and n[0]["mode"] == "live" and n[0]["hours"][0][2] == 60,
      f"narrower hours that leave out this moment are passed to the app ({r.get('narrowed')})")
check([x for x in r.get("asked", []) if x["op"] == "shiftStop" and x.get("why") == "consent"] and r.get("on") is False,
      f"hours that need a consent not given end the shift, inside the hours or not ({r.get('asked')})")

check(not violations, "no Content Security Policy violation")
view.close()
shutil.rmtree(work, ignore_errors=True)
print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
