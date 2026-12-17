r"""The worker's own plain copy of every photo on the phone (page_copy.py): the app's gallery copy (cap gal1), the older app
(file1), Android browsers, iPhone, the switch, failures that lose nothing, and tiles that never show a broken picture.

Run:  engine\bin\python-qgis.bat tests\test_phone_copy.py
"""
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

from biruni.field_photos import bridge, drive_page, handover, server  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app = QApplication.instance() or QApplication(sys.argv)

failures = []
SHOTS = os.environ.get("COPY_SHOTS", "")     # a folder: also write pictures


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


print("=== The worker's own copy of every photo (QWebEngine) ===", flush=True)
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
    if SHOTS:
        from qgis.PyQt.QtWebEngineWidgets import QWebEngineView
        view = QWebEngineView()
        view.resize(390, 844)
    page = QWebEnginePage(profile)
    if SHOTS:
        view.setPage(page)
        view.show()
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
    csp_errors = []

    def _on_console(lv, msg, ln, src):
        print("  js:", msg, ln, flush=True)
        if "Content Security Policy" in msg:
            csp_errors.append(msg)

    page.javaScriptConsoleMessage = _on_console

    full_link = f"https://photos.biruni-gis.com/p/#k={key}&i={pin}&l=ar&d=1&pk={hk.public}"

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
    ajs(r"""(async()=>{localStorage.clear();window.CALLS=[];window.SENDS=[];window.DOWN=[];window.TOASTS=[];
     window.ANS={photoName:{ok:true,saved:true,why:''},photoCopy:{ok:true,on:true}};
     appCall=async(op,o)=>{CALLS.push([op,o||{}]);if(op==='photoCopy'&&o&&'on' in o)ANS.photoCopy={ok:true,on:o.on};return ANS[op]||{ok:true}};
     window.SENDR={ok:true,x:7,saved:true,where:'downloads',why:''};
     appSendFile=async(b,n)=>{SENDS.push([n,b.size]);return SENDR};
     const t0=toast;toast=s=>{TOASTS.push(s);t0(s)};
     HTMLAnchorElement.prototype.click=function(){DOWN.push([this.download,this.href.slice(0,5)])};
     window.shoot=async()=>{const c=document.createElement('canvas');c.width=640;c.height=480;const g=c.getContext('2d');
      const G=g.createLinearGradient(0,0,0,480);G.addColorStop(0,'#8fc7e8');G.addColorStop(.55,'#e9dcc0');G.addColorStop(1,'#9c8560');g.fillStyle=G;g.fillRect(0,0,640,480);
      g.fillStyle='#555';g.fillRect(300,120,26,260);g.fillRect(250,150,126,14);
      const b=await new Promise(r=>c.toBlob(r,'image/jpeg',.9)),dt=new DataTransfer();dt.items.add(new File([b],'p.jpg',{type:'image/jpeg'}));
      Object.defineProperty($('file'),'files',{value:dt.files,configurable:true});
      requireName=()=>'Ali';pending={fix:{lat:24.7,lon:46.7,acc:4,t:Date.now()},at:Date.now(),compass:null,f:{}};
      await $('file').onchange();await COPY.q;const a=await all();return a.map(x=>x.id)};
     window.setApp=(ok,caps)=>{APP.ok=ok;APP.caps=caps;COPY.bad='';CALLS.length=SENDS.length=DOWN.length=TOASTS.length=0};return 1})()""")

    NAME = r"^\d{8}_\d{6}_[\w-]{1,8}\.jpg$"

    # 1. the app with gal1: it has saved the photo already; the page gives the name the office and the log use
    ajs("(async()=>{setApp(true,['file1','gal1']);await copyHello();return 1})()")
    ids = ajs("shoot()")
    calls = ajs("CALLS.filter(c=>c[0]==='photoName')")
    check(ids and len(ids) == 1 and calls and len(calls) == 1 and re.match(NAME, calls[0][1]["name"]), f"gal1: the copy is named once ({calls})")
    log = ajs("(async()=>{await DAY.q;const r=await dayTx('readonly',s=>s.getAll());return r.map(dayNameOf)})()")
    check(log and calls and log[0] + ".jpg" == calls[0][1]["name"], f"the copy has the name the photo log shows ({log})")
    check(ajs("SENDS.length+DOWN.length") == 0, "gal1: nothing else is written")
    check(js("$('copyBad').classList.contains('hide') && !$('copyBox').classList.contains('hide') && $('copySw').checked") is True,
          "the switch shows, on, with no warning")
    check("Biruni" in (js("$('copyNote').textContent") or "") and "معرض الصور" in js("$('copyNote').textContent"), "the note names the gallery album")

    # 2. the switch is kept in the app and in the page
    r = ajs("(async()=>{await copySet(false);return [COPY.on,ANS.photoCopy.on,localStorage.getItem('biruni-copy'),$('copySw').checked]})()")
    check(r == [False, False, "0", False], f"off: told to the app and kept ({r})")
    ajs("(async()=>{ANS.photoName={ok:true,saved:false,why:'off'};CALLS.length=TOASTS.length=0;await shoot();return 1})()")
    check(js("$('copyBad').classList.contains('hide')") is True and ajs("TOASTS.length") == 1, "off: no warning")
    ajs("copySet(true)")

    # 3. a copy that failed is said plainly, and the photo is still waiting for the office
    for why, word in (("space", "المساحة"), ("perm", "اسمح"), ("io", "تعذّر")):
        before = len(ajs("(async()=>(await all()).map(x=>x.id))()"))
        after = len(ajs("(async()=>{ANS.photoName={ok:true,saved:false,why:'%s'};return await shoot()})()" % why))
        txt = js("$('copyBad').classList.contains('hide')?'':$('copyBad').textContent") or ""
        check(word in txt and after == before + 1, f"{why}: shown, and the photo is kept for sending ({txt[:60]})")
    if SHOTS:
        js("document.querySelectorAll('main>section').forEach(s=>s.classList.toggle('hide',s.id!=='work'));$('bar').classList.remove('hide');$('copyBox').scrollIntoView({block:'center'})")
        wait(lambda: False, 3)
        view.grab().save(os.path.join(SHOTS, "copy_failed.png"))
    n = ajs("(async()=>{ANS.photoName=null;appCall=async(op)=>{if(op==='photoName')throw new Error('x');return {ok:true}};const a=await shoot();return a.length})()")
    check(n == after + 1 and js("COPY.bad") == "io", "a broken app bridge loses nothing")
    ajs("(async()=>{appCall=async(op,o)=>{CALLS.push([op,o||{}]);return ANS[op]||{ok:true}};ANS.photoName={ok:true,saved:true,why:''};return 1})()")

    # 4. an older app (file1): through the file transfer, its working copy removed; the day's limit is said
    ajs("(async()=>{setApp(true,['file1']);await shoot();return 1})()")
    s, c = ajs("SENDS"), ajs("CALLS.filter(c=>c[0]==='fileAbort')")
    check(len(s) == 1 and re.match(NAME, s[0][0]) and s[0][1] > 500 and c == [["fileAbort", {"x": 7}]] and js("APP.fileBusy===false") is True,
          f"older app: kept by the app, the working copy goes ({s}, {c})")
    ajs("(async()=>{SENDR={ok:true,x:8,saved:false,where:'',why:'quota'};await shoot();return 1})()")
    check("حدِّث التطبيق" in (js("$('copyBad').textContent") or ""), "older app: the limit says to update")
    ajs("(async()=>{setApp(true,[]);await shoot();return 1})()")
    check(js("$('copyBox').classList.contains('hide')") is False or ajs("SENDS.length") == 0, "an app with neither cap: nothing is tried")

    # 5. browsers
    ajs("(async()=>{setApp(false,[]);window.BIRUNI_UA='Mozilla/5.0 (Linux; Android 15) Chrome/140 Mobile';copyDraw();await shoot();return 1})()")
    d = ajs("DOWN")
    check(len(d) == 1 and re.match(NAME, d[0][0]) and d[0][1] == "blob:", f"Android browser: one download ({d})")
    ajs("(async()=>{await copySet(false);DOWN.length=0;await shoot();await copySet(true);return 1})()")
    check(ajs("DOWN.length") == 0, "Android browser, switch off: no download")
    ajs("""(async()=>{setApp(false,[]);window.SHARED=[];window.BIRUNI_UA='Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)';
      Object.defineProperty(navigator,'canShare',{value:()=>true,configurable:true});
      Object.defineProperty(navigator,'share',{value:async o=>{SHARED.push(o.files[0].name)},configurable:true});
      copyDraw();await shoot();$('list').firstElementChild.click();return 1})()""")
    sh = ajs("SHARED")
    check(ajs("DOWN.length") == 0 and len(sh) == 1 and re.match(NAME, sh[0]) and js("$('copyRow').classList.contains('hide')") is True,
          f"iPhone: a tap on the tile shares the photo, no switch ({sh})")
    ajs("(async()=>{window.BIRUNI_UA='Mozilla/5.0 (Windows NT 10.0)';DOWN.length=0;copyDraw();await shoot();return 1})()")
    check(ajs("DOWN.length") == 0 and js("$('copyBox').classList.contains('hide')") is True, "a computer: nothing is offered")

    # 6. tiles: a live photo is drawn; a sealed one (the page was opened again) or a broken one shows a sign, never a broken picture
    check(js("!!$('list').firstElementChild.querySelector('img') && !!$('last').querySelector('img')") is True, "a fresh photo is drawn")
    js("""$('list').textContent='';thumb({id:'s1',blob:new Blob([new Uint8Array(900)]),meta:{sealed:1}},'✓✓');
      thumb({id:'s2',blob:new Blob([new Uint8Array(900)],{type:'image/jpeg'}),meta:{t:1}},'↑')""")
    check(wait(lambda: js("!$('list').querySelector('img') && $('list').querySelectorAll('.nopic svg').length===2 && !$('last').querySelector('img') && !!$('last').querySelector('svg')") is True, 10),
          "sealed and unreadable photos show the sign")
    check(js("$('list').querySelector('[data-id=s1] .badge').textContent") == "✓✓", "the state stays on the tile")

    # 7. dates with the same digits as the rest of the page, and counts that read well
    t = js("fmtExportTime(new Date(2026,11,14,22,14).getTime())") or ""
    check(not re.search("[٠-٩۰-۹]", t) and "14" in t, f"dates use the page's digits ({t})")
    check(js("fmtBytes(10737418240)") == "\u206610.0\u00a0GB\u2069", "a size never breaks between the number and the unit")
    if SHOTS:
        ajs("(async()=>{setApp(true,['file1','gal1']);ANS.photoName={ok:true,saved:true,why:''};await copyHello();await shoot();keep('biruni-last-export',String(Date.now()));return 1})()")
        for dark in (0, 1):
            js("document.documentElement.style.colorScheme='%s'" % ("dark" if dark else "light"))
            js("$('copyBox').scrollIntoView({block:'center'})")
            wait(lambda: False, 2.8)
            view.grab().save(os.path.join(SHOTS, "copy_%d.png" % dark))
    check(not csp_errors, f"no policy violation ({csp_errors[:2]})")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED", flush=True)
for f in failures:
    print(" -", f)
os._exit(1 if failures else 0)
