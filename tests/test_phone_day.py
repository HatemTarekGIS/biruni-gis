r"""Phone page: the photo log («سجل الصور»), run in QWebEngine on the real page.

Covers (numbers follow the plan):
 1. Static: the module's exports, one script and one style, the screen once, the exact img-src, no HTML-string sinks in
    the module, no style attributes, and every new text has all six translations in i18n/*.json.
 2. Capture: dayAdd writes the row with the right local day and no picture.
 3. States: mark() walks the table, never goes down, works with no thumbnail in the page, and creates nothing for an
    unknown id (a job snapshot, a carried item).
 4. The real path: put() a photo, then setState 1, 2, 3: the queue row is gone, the log row is at the top state.
 5. Back-fill: a sealed queue row gives a row without a position, an unsealed one keeps its position, carried and
    job-snapshot rows are skipped, nothing is lowered or duplicated.
 6. Tiles: none before the screen opens, afterwards only OpenStreetMap tile URLs, at most 20, zoom <= 18, each image with
    its own referrer policy; blocked tiles leave the grid and the points; tiles that load are shown; zero CSP violations.
 7. Selection: a tap on a point and a tap on a list row select each other; the name is YYYYMMDD_HHMMSS_<id8>; stacked
    photos cycle.
 8. Days: 23:59:30 and 00:00:30 fall on different days; a row with an unchecked clock moves once the correction is known.
 9. Retention and clear: an old row is pruned, the cap holds, a photo still waiting is kept, clearing empties the log and
    leaves the photo queue untouched.
10. Storage failure: with indexedDB.open('biruni-log') throwing or failing, put/mark/count/flush run with no "Uncaught".
11. Scale: 5,000 rows over 60 days; opening and switching the day stay fast.
12. Back: opening adds one history entry, history.back() closes, the address and the toast are unchanged.
13. Arabic: dir=rtl, the Arabic texts, the map box stays left-to-right.
14. The screen's meaning: the number that has not reached the office, the all-clear, the filter, the day strip.

Run (offscreen, nothing opens on the screen):
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_phone_day.py
"""
import http.server
import json
import os
import re
import shutil
import sys
import tempfile
import threading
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
    QWebEngineScript,
    QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
)
from qgis.PyQt.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

from biruni.field_photos import bridge, drive_page, handover, page_day, server  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app = QApplication.instance() or QApplication(sys.argv)

failures = []
TILE_RE = re.compile(r"^https://tile\.openstreetmap\.org/(\d+)/(\d+)/(\d+)\.png$")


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


def pause(sec):
    t0 = time.time()
    while time.time() - t0 < sec:
        app.processEvents()
        time.sleep(0.02)


def day_texts():
    """All the phone's texts."""
    return server.all_phone_texts()


print("=== Photo log (QWebEngine) ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_day_")
httpd = None
try:
    # ---- 1. static ---------------------------------------------------------------------------------------------------
    check(all(isinstance(getattr(page_day, n), str) for n in ("JS", "CSS", "HTML")) and callable(page_day.texts)
          and isinstance(page_day.texts(lambda s: s), dict), "page_day exports JS, CSS, HTML and texts(tr)")
    check(page_day.DAY_RETENTION_DAYS == 30 and page_day.DAY_MAX_ROWS == 10000,
          "retention is 30 days and 10,000 rows (constants)")
    sinks = re.findall(r"\.innerHTML|\.outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|setAttribute\('style'",
                       page_day.JS)
    check(not sinks, f"the module builds its screen with createElement and textContent only ({sinks})")
    check('style="' not in page_day.HTML and "style='" not in page_day.HTML,
          "the module's markup has no style attribute (the page policy forbids them)")
    en = page_day.texts(lambda s: s)
    check(en["dayBtn"] == "Photo log" and en["dayTitle"] == "Photos taken during the day", "the English texts are the sources")
    tables = {}
    for lang in ("ar", "es", "fa", "fr", "pt_BR", "tr"):
        with open(os.path.join(ROOT, "app", "plugins", "biruni", "i18n", lang + ".json"), encoding="utf-8") as f:
            tables[lang] = json.load(f)
    pend = os.path.join(ROOT, "scripts", "i18n_pending")   # texts not merged yet wait here (one file per piece of work)
    for name in sorted(os.listdir(pend)) if os.path.isdir(pend) else ():
        if name.startswith("day") and name.endswith(".json"):
            with open(os.path.join(pend, name), encoding="utf-8") as f:
                for lang, add in json.load(f).items():
                    tables.setdefault(lang, {}).update(add)
    missing = [(lang, v) for lang in tables for v in en.values() if v not in tables[lang]]
    check(not missing, f"every new text has all six translations {missing[:3]}")
    bad_ph = [(lang, k) for lang in tables for k, v in tables[lang].items()
              if k in en.values() and sorted(re.findall(r"\{\w+\}", k)) != sorted(re.findall(r"\{\w+\}", v))]
    check(not bad_ph, f"the placeholders survive translation {bad_ph[:3]}")
    check(tables["ar"]["Photo log"] == "سجل الصور" and tables["ar"]["Photos taken during the day"] == "ما تم تصويره خلال اليوم",
          "the Arabic button and title are the ones the owner chose")

    texts = day_texts()
    key = bridge.new_key()
    sk_b64, pin = bridge.identity(key)
    hk = handover.HandoverKey(os.path.join(work, "cert"))
    bridge.RELAYS = ()
    bridge.LEGACY_RELAYS = ()
    bridge.MQTT = ()
    bridge.LEGACY_MQTT = ()
    bridge.NTFY = ""
    bridge.OWN = ""

    raw_page = bridge.phone_page(texts)
    csp_page = bridge.with_csp(raw_page, connect=(drive_page.API,), frames=(drive_page.HELPER,))
    check(len(re.findall(r"<script\b", csp_page)) == 1 and len(re.findall(r"<style\b", csp_page)) == 1,
          "the phone page still has one script and one style")
    check(csp_page.count('id="dayScreen"') == 1, "the log's screen is in the page once")
    meta = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)"', csp_page).group(1)
    img = re.search(r"(?:^|; )img-src ([^;]+)", meta).group(1)
    check(img == "'self' blob: https://tile.openstreetmap.org", f"img-src is exactly self, blob: and the tile host ({img})")
    check(meta.count("tile.openstreetmap.org") == 1, "the tile host appears in no other directive")
    page_js = csp_page.split("<script>", 1)[1].split("</script>", 1)[0]
    check(re.search(r"await\s+dayAdd|await\s+dayNote|await\s+dayLabel", page_js) is None,
          "the core never awaits the log's seams")
    check(re.search(r"function mark\(id,s,why\)\{if\(typeof dayNote==='function'\)dayNote\(id,s,why\);const e=", page_js) is not None,
          "dayNote is the first statement of mark() (before the thumbnail lookup that returns early)")
    check("const saved=await put(it);\n if(typeof dayAdd==='function')dayAdd(it.meta,ROOM);" in page_js,
          "dayAdd runs right after the photo is kept, not awaited")
    check(re.search(r"function label\(\)\{.*?if\(typeof dayLabel==='function'\)dayLabel\(\)", page_js, re.S) is not None,
          "dayLabel runs in label() (every language switch)")

    # ---- the harness -------------------------------------------------------------------------------------------------
    class _Interceptor(QWebEngineUrlRequestInterceptor):
        def __init__(self):
            super().__init__()
            self.tiles = []
            self.refs = []
            self.other = []
            self.redirect_to = None

        def interceptRequest(self, info):
            url = info.requestUrl()
            host = url.host().lower()
            if host == "tile.openstreetmap.org":
                self.tiles.append(url.toString())
                try:
                    hd = {bytes(k).decode().lower(): bytes(v).decode() for k, v in info.httpHeaders().items()}
                except Exception:
                    hd = {}
                self.refs.append(hd.get("referer"))
                if self.redirect_to:
                    info.redirect(QUrl(self.redirect_to + url.path()))
                else:
                    info.block(True)
            elif host and host not in ("127.0.0.1", "localhost"):
                self.other.append(url.toString())
                info.block(True)

    # The seeds are dated 17 December 2026: the page's clock is set to that afternoon, so the test passes on any date.
    CLOCK = ("(()=>{const R=Date,off=new R(2026,11,17,16,0,0).getTime()-R.now();"
             "class D extends R{constructor(...a){if(a.length)super(...a);else super(R.now()+off)}static now(){return R.now()+off}}"
             "window.Date=D})()")

    class Env:
        def __init__(self, lang="en", html=None, scripts=()):
            scripts = (CLOCK,) + tuple(scripts)
            self.profile = QWebEngineProfile()
            self.icp = _Interceptor()
            self.profile.setUrlRequestInterceptor(self.icp)
            self.page = QWebEnginePage(self.profile)
            # a real (offscreen) view of a phone's size, so the page has a layout; nothing appears on the owner's screen
            self.view = QWebEngineView()
            self.view.setPage(self.page)
            self.view.resize(390, 844)
            self.view.show()
            self.page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
            for i, src in enumerate(scripts):
                sc = QWebEngineScript()
                sc.setName(f"inj{i}")
                sc.setSourceCode(src)
                sc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
                sc.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
                self.page.scripts().insert(sc)
            self.csp, self.js_err, self.console = [], [], []

            def on_console(lv, msg, ln, src):
                self.console.append(msg)
                if "Content Security Policy" in msg or "Refused to" in msg:
                    self.csp.append(msg)
                if "Uncaught" in msg:
                    self.js_err.append(f"{msg} @{ln}")

            self.page.javaScriptConsoleMessage = on_console
            self.link = f"https://photos.biruni-gis.com/p/#k={key}&i={pin}&l={lang}&d=1&pk={hk.public}"
            ready = []
            self.page.loadFinished.connect(ready.append)
            self.page.setHtml(html or csp_page, QUrl(self.link))
            self.ok = bool(wait(lambda: bool(ready), 20))

        def js(self, code, timeout=10):
            box = []
            self.page.runJavaScript(code, box.append)
            wait(lambda: bool(box), timeout)
            return box[0] if box else None

        def aj(self, code, timeout=20):
            """Run async code (a function body that may await and return) and give back its JSON value."""
            self.js("window.__ar=undefined;(async()=>{try{const v=await (async()=>{%s})();"
                    "window.__ar=JSON.stringify(v===undefined?null:v)}catch(e){window.__ar='ERR '+e+' '+(e&&e.stack||'')}})()" % code)
            wait(lambda: self.js("window.__ar!==undefined") is True, timeout)
            v = self.js("window.__ar")
            if isinstance(v, str) and v.startswith("ERR "):
                print("   JS error:", v[:400], flush=True)
                return {"__error": v}
            return json.loads(v) if isinstance(v, str) else None

        def jj(self, code):
            v = self.js("JSON.stringify((()=>{%s})())" % code)
            return json.loads(v) if isinstance(v, str) else None

    env = Env()
    check(env.ok, "the phone page loaded in QWebEngine under its strict policy")
    check(wait(lambda: env.js("typeof dayAdd==='function'&&typeof dayNote==='function'&&typeof db!=='undefined'&&!!db") is True, 15),
          "the log's functions exist and the photo database is open")
    check(env.js("!!document.getElementById('dayBtn')&&!!document.getElementById('dayBtn2')") is True,
          "the entry button is on the work page and on the start page")
    r = env.jj("const a=document.getElementById('dayBtn2'),g=document.getElementById('go');return {after:a.previousElementSibling===g,"
               "w:document.getElementById('dayBtn').previousElementSibling.className}")
    check(r and r["after"] and r["w"] == "stats", f"the buttons sit under the start button and after the counters ({r})")
    check(len(env.icp.tiles) == 0, f"no tile is requested before the screen opens ({len(env.icp.tiles)})")

    env.js("window.__vib=[];window.__toasts=[];const _t=toast;toast=s=>{window.__toasts.push(s);try{_t(s)}catch(e){}};")

    # make a deterministic clock: the phone knows the true time
    env.js("SKEW=0;SKEW_OK=true;")
    CLEAR = "await dayTx('readwrite',s=>s.clear());"

    # ---- 2. capture ---------------------------------------------------------------------------------------------------
    r = env.aj(CLEAR + """
      const t=new Date(2026,11,17,14,32,7).getTime();
      dayAdd({id:'cap-aaaa1111-bbbb',t:t,lat:24.7136,lon:46.6753,acc:3.24,kind:'Pole',note:'a note',blob:'not stored',tu:0},'');
      await DAY.q;const row=await dayTx('readonly',s=>s.get('cap-aaaa1111-bbbb'));
      const ks=Object.keys(row||{});
      const local=new Date(t),want=local.getFullYear()+'-'+String(local.getMonth()+1).padStart(2,'0')+'-'+String(local.getDate()).padStart(2,'0');
      return {row:row,want:want,ks:ks,name:dayNameOf(row)}""")
    row = r and r.get("row")
    check(bool(row) and row["d"] == "2026-12-17" == r["want"] and row["st"] == 0 and row["lat"] == 24.7136 and row["acc"] == 3.2,
          f"dayAdd writes the row with the local day, the position and the rounded accuracy ({row})")
    check(bool(row) and not any(k in row for k in ("blob", "prev", "meta", "sealed")),
          f"the row holds no picture and no sealed bytes ({r and r['ks']})")
    check(r and r["name"] == "20261217_143207_cap-aaaa", f"the name follows the office's file name ({r and r['name']})")
    r = env.aj("""dayAdd({id:'cap-aaaa1111-bbbb',t:1,lat:1,lon:1},'');await DAY.q;
      const row=await dayTx('readonly',s=>s.get('cap-aaaa1111-bbbb'));return {t:row.t,n:await dayTx('readonly',s=>s.count())}""")
    check(r and r["n"] == 1 and r["t"] != 1, "a second dayAdd for the same photo changes nothing")

    # ---- 3. states ------------------------------------------------------------------------------------------------------
    r = env.aj("""const seq=[],g=async()=>{await DAY.q;const x=await dayTx('readonly',s=>s.get('cap-aaaa1111-bbbb'));return [x.st,x.pv,x.why||'',x.a2?1:0]};
      const thumb=!!document.querySelector('[data-id="cap-aaaa1111-bbbb"]');
      for(const [s,why] of [['…'],['◐'],['…'],['↑'],['◐'],['✗','HTTP 413'],['↑'],['✓'],['✗','late'],['…'],['✓✓'],['✓']]){mark('cap-aaaa1111-bbbb',s,why);seq.push([s,await g()])}
      mark('cap-aaaa1111-bbbb','☁️');await DAY.q;
      const n0=await dayTx('readonly',s=>s.count());
      mark('js1-abc123','✓');mark('carried-77','↑');mark('cap-nope','✗','x');await DAY.q;
      const n1=await dayTx('readonly',s=>s.count());
      return {seq:seq,thumb:thumb,n0:n0,n1:n1}""")
    exp = [["…", [0, 0, "", 0]], ["◐", [0, 1, "", 0]], ["…", [0, 1, "", 0]], ["↑", [1, 0, "", 0]], ["◐", [1, 0, "", 0]],
           ["✗", [9, 0, "HTTP 413", 0]], ["↑", [9, 0, "HTTP 413", 0]], ["✓", [2, 0, "HTTP 413", 1]], ["✗", [2, 0, "HTTP 413", 1]],
           ["…", [2, 0, "HTTP 413", 1]], ["✓✓", [3, 0, "HTTP 413", 1]], ["✓", [3, 0, "HTTP 413", 1]]]
    check(r and r["seq"] == exp, f"mark() walks the state table and never goes down ({r and r['seq']})")
    check(r and r["thumb"] is False, "the state is applied although the photo has no thumbnail in the page")
    check(r and r["n0"] == r["n1"], f"an unknown id (a job snapshot, a carried item) creates no row ({r and (r['n0'], r['n1'])})")

    # ---- 4. the real path ----------------------------------------------------------------------------------------------
    r = env.aj(CLEAR + """
      const it={id:'real-1111-aaaa',blob:new Blob([new Uint8Array(2000)],{type:'image/jpeg'}),
       meta:{id:'real-1111-aaaa',lat:24.71,lon:46.67,acc:4,t:Date.now(),kind:'',note:''},room:ROOM};
      await put(it);dayAdd(it.meta,ROOM);await DAY.q;
      const held0=(await dayHeld()).has('real-1111-aaaa');
      const a=await dayTx('readonly',s=>s.get('real-1111-aaaa'));
      await setState('real-1111-aaaa',1,1);await DAY.q;const b=await dayTx('readonly',s=>s.get('real-1111-aaaa'));
      await setState('real-1111-aaaa',2,1);await DAY.q;const c=await dayTx('readonly',s=>s.get('real-1111-aaaa'));
      const heldMid=(await dayHeld()).has('real-1111-aaaa');
      await setState('real-1111-aaaa',3,2);await DAY.q;const d=await dayTx('readonly',s=>s.get('real-1111-aaaa'));
      return {held0:held0,heldEnd:(await dayHeld()).has('real-1111-aaaa'),heldMid:heldMid,gone:(await getItem('real-1111-aaaa'))===null,
       st:[a.st,b.st,c.st,d.st],a2:!!d.a2}""")
    check(r and r["st"] == [0, 1, 2, 3] and r["a2"], f"put then setState 1, 2, 3 walks the log row to the top ({r})")
    check(r and r["held0"] and r["heldMid"] and not r["heldEnd"] and r["gone"],
          "'still on this phone' is a live join: held while the queue has it, not after the last delivery")

    # ---- 5. back-fill -------------------------------------------------------------------------------------------------
    r = env.aj(CLEAR + """
      const T0=Date.now();
      const put2=x=>tx('readwrite',s=>s.put(x));
      await put2({id:'bf-sealed-1',blob:new Blob([new Uint8Array(10)]),meta:{id:'bf-sealed-1',sealed:1,t:T0-5000},room:ROOM,st:2,c:1,at:T0-1000,pk:'x'});
      await put2({id:'bf-plain-2',blob:new Blob([new Uint8Array(10)]),meta:{id:'bf-plain-2',lat:24.7,lon:46.7,acc:5,t:T0-4000,kind:'Pole'},room:ROOM,st:0,c:0,at:T0-4000});
      await put2({id:'bf-prev-3',blob:new Blob([new Uint8Array(10)]),meta:{id:'bf-prev-3',lat:24.8,lon:46.8,t:T0-3000},room:ROOM,st:0,c:0,prevSent:true,at:T0-3000});
      await put2({id:'bf-carried-4',blob:new Blob([new Uint8Array(10)]),meta:{id:'bf-carried-4',lat:1,lon:1,t:T0},room:ROOM,st:0,carried:true});
      await put2({id:'js9-snap',blob:new Blob([new Uint8Array(10)]),meta:{id:'js9-snap',sealed:1,t:T0,cs:{j:'a'}},room:ROOM,st:0,cap:1});
      await dayTx('readwrite',s=>s.put({id:'bf-plain-2x',d:'2026-01-01',t:1,st:3,lat:null,lon:null}));
      await dayBackfill();await DAY.q;
      const g=async id=>await dayTx('readonly',s=>s.get(id));
      const out={sealed:await g('bf-sealed-1'),plain:await g('bf-plain-2'),prev:await g('bf-prev-3'),carried:await g('bf-carried-4'),snap:await g('js9-snap')};
      const n1=await dayTx('readonly',s=>s.count());await dayBackfill();await DAY.q;out.same=n1===await dayTx('readonly',s=>s.count());
      await dayTx('readwrite',s=>s.put(Object.assign({},out.plain,{st:3})));await dayBackfill();await DAY.q;out.kept=(await g('bf-plain-2')).st;
      return out""")
    s_, p_, v_ = (r or {}).get("sealed"), (r or {}).get("plain"), (r or {}).get("prev")
    check(bool(s_) and s_["bf"] == 1 and s_["lat"] is None and s_["st"] == 2 and s_["a2"], f"a sealed queue row is back-filled with id, time and state only ({s_})")
    check(bool(p_) and p_["lat"] == 24.7 and p_["acc"] == 5 and p_["k"] == "Pole" and p_["st"] == 0, f"an unsealed queue row keeps its position ({p_})")
    check(bool(v_) and v_["pv"] == 1 and v_["st"] == 0, "a row whose preview arrived is kept as 'preview at the office'")
    check(r and r["carried"] is None and r["snap"] is None, "carried items and job snapshots are never logged")
    check(r and r["same"] and r["kept"] == 3, "back-fill is idempotent and never lowers a state already in the log")

    env.aj("""for(const id of ['bf-sealed-1','bf-plain-2','bf-prev-3','bf-carried-4','js9-snap'])await tx('readwrite',s=>s.delete(id));return 1""")
    pause(1.8)      # the log's own boot (back-fill, pruning) has run by now; nothing of it is left to disturb the seeds
    env.aj(CLEAR)

    # ---- 7 (setup). rows for the screen: a district in Riyadh ------------------------------------------------------------
    SEED = """
      const base=new Date(2026,11,17,8,0,0).getTime(),rows=[],ST=[3,3,2,0,0,1,9,0,3,2,0,0,3,2,0,3,0,0,2,9,0,3,3,0,2];
      for(let i=0;i<25;i++){const st=ST[i];rows.push({id:'dist-'+String(i).padStart(2,'0')+'-xxxxxxxxxxxx',room:ROOM,t:base+i*17*60000+i*1311,tu:0,dt:null,
       d:dayKey(base+i*17*60000+i*1311),lat:24.7136+Math.sin(i*1.7)*0.0042+(i%5)*0.0003,lon:46.6753+Math.cos(i*2.3)*0.0051+(i%4)*0.0004,acc:2+i%7,
       k:['Pole','Valve','Manhole','Sign'][i%4],nt:'',j:'',st:st,pv:(st===0&&i%3===0)?1:0,why:st===9?'Not in this job':'',at:base+i*17*60000+9000,a2:st>=2&&st<9?1:0,bf:0})}
      await dayTx('readwrite',s=>{rows.forEach(r=>s.put(r))});return rows.length"""
    env.aj(CLEAR)
    check(env.aj(SEED) == 25, "25 fake photos of mixed states around one district were stored")

    # ---- 6. tiles -------------------------------------------------------------------------------------------------------------
    check(len(env.icp.tiles) == 0, "still no tile requested with 25 photos stored but the screen closed")
    env.aj("await dayOpen();return 1")
    pause(1.4)
    urls = list(env.icp.tiles)
    ms = [TILE_RE.match(u) for u in urls]
    check(0 < len(urls) <= 20 and all(ms), f"after opening, only OpenStreetMap tile URLs are asked for, at most 20 ({len(urls)})")
    check(all(int(m.group(1)) <= 18 for m in ms if m), "no tile is deeper than zoom 18")
    r = env.jj("const t=[...DAY.tl.values()];return {n:t.length,pol:[...new Set(t.map(x=>x.el.getAttribute('referrerpolicy')))],alt:[...new Set(t.map(x=>x.el.alt))]}")
    check(r and r["pol"] in ([], ["strict-origin"]), f"each tile image carries its own referrer policy ({r})")
    r = env.jj("return {off:DAY.off,msg:document.getElementById('dyMsg').textContent,pts:DAY.pts.length,"
               "att:document.querySelector('#dyAt a').href,rel:document.querySelector('#dyAt a').rel,tg:document.querySelector('#dyAt a').target,"
               "vis:document.getElementById('dyAt').offsetParent!==null}")
    check(r and r["off"] is True and r["msg"] and r["pts"] == 25, f"with the tiles blocked the grid and all 25 points are still shown ({r})")
    check(r and r["att"] == "https://www.openstreetmap.org/copyright" and "noopener" in r["rel"] and r["tg"] == "_blank" and r["vis"],
          "the attribution link to OpenStreetMap is visible, opens outside and cannot reach the page")
    check(not env.csp, f"zero CSP violations on the real page ({env.csp[:2]})")
    n_blocked = len(env.icp.tiles)
    pause(1.0)
    check(len(env.icp.tiles) == n_blocked, "after the tiles fail there is no retry loop")
    # the switch
    env.js("document.getElementById('dySw').click()")
    check(env.js("DAY.tiles===false&&localStorage.getItem('biruni-day-tiles')==='0'&&DAY.tl.size===0") is True,
          "the switch turns the background off (kept) and removes the tiles")
    env.js("document.getElementById('dySw').click()")
    check(env.js("DAY.tiles===true&&localStorage.getItem('biruni-day-tiles')==='1'") is True, "and on again")

    # tiles that load: redirected to a local server (the page's policy for this run also lists it), nothing reaches the real server
    class _H(http.server.BaseHTTPRequestHandler):
        png = None
        referers = []

        def do_GET(self):
            _H.referers.append(self.headers.get("Referer"))
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(_H.png)

        def log_message(self, *a):
            pass

    from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice  # noqa: E402
    from qgis.PyQt.QtGui import QColor, QImage  # noqa: E402
    im = QImage(256, 256, QImage.Format.Format_RGB32)
    im.fill(QColor("#E8E3D8"))
    ba = QByteArray()
    bf = QBuffer(ba)
    bf.open(QIODevice.OpenModeFlag.WriteOnly)
    im.save(bf, "PNG")
    _H.png = bytes(ba)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    local = f"http://127.0.0.1:{httpd.server_address[1]}"
    page2 = csp_page.replace("img-src 'self' blob: https://tile.openstreetmap.org", f"img-src 'self' blob: https://tile.openstreetmap.org {local}")
    env2 = Env(html=page2)
    env2.icp.redirect_to = local
    wait(lambda: env2.js("typeof dayOpen==='function'&&!!db") is True, 15)
    env2.js("SKEW=0;SKEW_OK=true;")
    env2.aj(CLEAR)
    env2.aj(SEED)
    env2.aj("await dayOpen();return 1")
    pause(2.0)
    r = env2.jj("const t=[...DAY.tl.values()];return {n:t.length,ld:t.filter(x=>x.el.classList.contains('ld')).length,ok:DAY.okT,off:DAY.off,"
                "pol:[...new Set(t.map(x=>x.el.getAttribute('referrerpolicy')))],z:Math.round(DAY.m.z)}")
    check(r and r["n"] >= 4 and r["ld"] == r["n"] and not r["off"] and r["pol"] == ["strict-origin"],
          f"tiles that load are shown, none fails, each with strict-origin ({r})")
    check(len(env2.icp.refs) > 0 and set(env2.icp.refs) == {"https://photos.biruni-gis.com/"},
          f"each tile request carries only the site's address as its Referer, as OpenStreetMap asks ({set(env2.icp.refs)})")
    check(0 < len(env2.icp.tiles) <= 20 and all(TILE_RE.match(u) for u in env2.icp.tiles) and not env2.csp,
          f"the run asked only for tile URLs of the one view ({len(env2.icp.tiles)}) with no CSP violation ({env2.csp[:1]})")
    # a pan then a zoom: requests only after the gesture ends
    before = len(env2.icp.tiles)
    env2.js("""(()=>{const b=document.getElementById('dyMap'),r=b.getBoundingClientRect();
      const ev=(t,x,y,id)=>b.dispatchEvent(new PointerEvent(t,{pointerId:id||1,clientX:r.left+x,clientY:r.top+y,bubbles:true,isPrimary:true,pointerType:'touch'}));
      ev('pointerdown',100,100);for(let i=1;i<=12;i++)ev('pointermove',100-i*25,100);window.__pan={before:DAY.tl.size};ev('pointerup',-200,100)})()""")
    pause(0.05)
    during = len(env2.icp.tiles)
    pause(1.2)
    check(during == before, "while the finger is still moving no new tile is requested")
    check(len(env2.icp.tiles) > before, "after the gesture ends the newly visible tiles are requested")
    check(len(env2.icp.tiles) - before <= 20, "and still only the viewport's worth")
    env2.view.deleteLater()

    # ---- 7. selection ------------------------------------------------------------------------------------------------------
    env.js("SKEW=0;SKEW_OK=true;")
    env.aj("DAY.tiles=false;await dayOpen();return 1")      # no tile traffic for the next checks
    env.aj("DAY.filter='all';DAY.fit=true;await dayLoad(DAY.day,false);return 1")
    pause(0.3)
    r = env.aj("""const p=DAY.pts[3];const b=document.getElementById('dyMap'),rc=b.getBoundingClientRect();
      const ev=(t,x,y)=>b.dispatchEvent(new PointerEvent(t,{pointerId:5,clientX:rc.left+x,clientY:rc.top+y,bubbles:true,isPrimary:true,pointerType:'touch'}));
      ev('pointerdown',p.x,p.y);ev('pointerup',p.x,p.y);await new Promise(r=>setTimeout(r,60));
      const r=p.r,t=dayShown(r),d=new Date(t),f=n=>String(n).padStart(2,'0');
      const want=''+d.getFullYear()+f(d.getMonth()+1)+f(d.getDate())+'_'+f(d.getHours())+f(d.getMinutes())+f(d.getSeconds())+'_'+r.id.slice(0,8);
      return {sel:DAY.sel,id:r.id,info:document.getElementById('dyInfo').textContent,want:want,
       row:(document.querySelector('#dyList .dyrow.sel')||{dataset:{}}).dataset.id,
       time:dayTime(t),pts:DAY.pts.length}""")
    check(r and r["sel"] == r["id"] and r["row"] == r["id"], f"a tap on a point selects it and marks its list row ({r and (r['sel'], r['row'])})")
    check(r and r["want"] in r["info"] and r["time"] in r["info"], f"the callout shows the name {r and r['want']} and the time {r and r['time']}")
    r = env.aj("""const rows=document.querySelectorAll('#dyList .dyrow');const row=rows[rows.length-1];const id=row.dataset.id;row.click();await new Promise(r=>setTimeout(r,60));
      const sp=DAY.pts.find(p=>p.r.id===id);return {sel:DAY.sel,id:id,onmap:!!sp,info:document.getElementById('dyInfo').textContent.indexOf(id.slice(0,8))>=0}""")
    check(r and r["sel"] == r["id"] and r["info"], f"a tap on a list row selects the same photo ({r})")
    # stacked photos
    r = env.aj("""await dayTx('readwrite',s=>{for(const k of [1,2,3]){s.put({id:'stack-'+k+'-zzzzzzzz',room:ROOM,t:new Date(2026,11,17,9,10,k*10).getTime(),tu:0,dt:null,d:'2026-12-17',lat:24.7000,lon:46.7000,acc:3,k:'',nt:'',j:'',st:0,pv:0,why:'',at:1,a2:0,bf:0})}});
      await dayLoad(DAY.day,true);DAY.sel='';dayCenter(24.7,46.7,17);dayDraw();
      const pts=DAY.pts.filter(p=>p.r.id.indexOf('stack-')===0),p=pts[0];
      const seq=[];for(let i=0;i<4;i++){dayTapAt(p.x,p.y);seq.push([DAY.sel.slice(0,7),document.getElementById('dyInfo').textContent.indexOf('2 of 3')>=0||document.getElementById('dyInfo').textContent.indexOf('1 of 3')>=0||document.getElementById('dyInfo').textContent.indexOf('3 of 3')>=0])}
      return {n:pts.length,seq:seq}""")
    check(r and r["n"] == 3 and [x[0] for x in r["seq"]] == ["stack-1", "stack-2", "stack-3", "stack-1"] and all(x[1] for x in r["seq"]),
          f"photos at one point cycle in time order, with 'Photo i of n at this point' ({r})")
    env.aj("await dayTx('readwrite',s=>{for(const k of [1,2,3])s.delete('stack-'+k+'-zzzzzzzz')});await dayLoad(DAY.day,true);return 1")

    # ---- 14. the screen's meaning ---------------------------------------------------------------------------------------------
    r = env.jj("const h=document.getElementById('dyHero');return {cls:h.className,big:document.getElementById('dyBig').textContent,lab:document.getElementById('dyLab').textContent,"
               "col:getComputedStyle(document.getElementById('dyBig')).color,day:document.getElementById('dyDayName').textContent}")
    # 25 rows: st list has 0 x10? count not at office = everything not 2/3
    want_left = sum(1 for s in [3, 3, 2, 0, 0, 1, 9, 0, 3, 2, 0, 0, 3, 2, 0, 3, 0, 0, 2, 9, 0, 3, 3, 0, 2] if s not in (2, 3))
    check(r and r["big"] == str(want_left) and "warn" in r["cls"].split() or r and "bad" in r["cls"].split(),
          f"the number that has not reached the office comes first ({r and r['big']} of 25, want {want_left}) in the warning style ({r and r['cls']})")
    check(r and r["lab"] == "Photos not at the office yet" and "Thursday" in r["day"] and "2026" in r["day"], f"the label and the day's name ({r})")
    r = env.jj("return [...document.querySelectorAll('#dyFilt button')].map(b=>[b.querySelector('b').textContent,b.querySelector('span').textContent])")
    check(r == [[str(25), "All"], [str(want_left), "Not at the office"], [str(25 - want_left), "Reached the office"]], f"the filter shows its counts ({r})")
    env.js("document.querySelectorAll('#dyFilt button')[1].click()")
    pause(0.2)
    r = env.jj("const ids=[...document.querySelectorAll('#dyList .dyrow')].map(x=>x.dataset.id);return {n:ids.length,bad:ids.filter(i=>{const x=DAY.rows.find(r=>r.id===i);return x.st===2||x.st===3}).length,"
               "pts:DAY.pts.every(p=>p.r.st!==2&&p.r.st!==3)}")
    check(r and r["n"] == want_left and r["bad"] == 0 and r["pts"], f"the 'not at the office' filter lists and maps only those (refused ones included) ({r})")
    env.js("document.querySelectorAll('#dyFilt button')[2].click()")
    pause(0.2)
    r = env.jj("return {n:document.querySelectorAll('#dyList .dyrow').length,pts:DAY.pts.every(p=>p.r.st===2||p.r.st===3)}")
    check(r and r["n"] == 25 - want_left and r["pts"], "the 'reached the office' filter lists and maps only those")
    env.js("document.querySelectorAll('#dyFilt button')[0].click()")
    r = env.jj("const t=document.getElementById('dyStats').textContent;return {t:t}")
    check(r and all(s in r["t"] for s in ("Photos taken", "Reached the office", "Not sent yet", "Refused by the office", "Not in this job", "First photo", "Last photo", "By kind")),
          f"the statistics list the totals, the refusals with their reason, first and last, kinds")
    r = env.jj("return [...document.querySelectorAll('#dyStrip .dyd')].map(b=>[b.querySelector('.n').textContent,b.querySelector('.c').textContent,b.querySelector('.m').className,b.querySelector('.m').textContent,b.classList.contains('sel')])")
    check(r and len(r) == 14 and r[0][4] and r[0][1] == "25" and "bad" in r[0][2] and r[0][3] == str(want_left),
          f"the day strip shows the day's count and its amber number of photos not at the office ({r and r[0]})")
    check(r and all(x[1] == "—" for x in r[1:]), "the other days are marked as empty")
    # all reached -> the all-clear
    env.aj("await dayTx('readwrite',s=>{for(const r of DAY.rows){r.st=3;s.put(r)}});await dayLoad(DAY.day,true);return 1")
    r = env.jj("const h=document.getElementById('dyHero');return {cls:h.className,svg:!!document.querySelector('#dyBig svg'),lab:document.getElementById('dyLab').textContent,"
               "m:document.querySelector('#dyStrip .dyd .m').className,hs:document.getElementById('dyHs').textContent}")
    check(r and "ok" in r["cls"].split() and r["svg"] and r["lab"] == "Everything reached the office" and "ok" in r["m"].split() and "25 of 25" in r["hs"],
          f"when everything reached the office the hero turns to the all-clear and the day gets a tick ({r})")
    # an empty day
    env.aj("await dayPick('2026-12-10');return 1")
    pause(0.3)
    r = env.jj("return {cls:document.getElementById('dyHero').className,lab:document.getElementById('dyLab').textContent,list:document.getElementById('dyList').textContent}")
    check(r and "none" in r["cls"] and "No photos were recorded" in r["lab"], f"a day with no photos says so ({r})")
    env.aj("await dayPick('2026-12-17');return 1")

    # ---- 8. days and the clock ---------------------------------------------------------------------------------------------
    r = env.aj(CLEAR + """
      const a=new Date(2026,11,16,23,59,30).getTime(),b=new Date(2026,11,17,0,0,30).getTime();
      dayAdd({id:'day-a-111111',t:a,lat:1,lon:1},'');dayAdd({id:'day-b-222222',t:b,lat:1,lon:1},'');await DAY.q;
      const x=await dayTx('readonly',s=>s.get('day-a-111111')),y=await dayTx('readonly',s=>s.get('day-b-222222'));
      return [x.d,y.d]""")
    check(r == ["2026-12-16", "2026-12-17"], f"23:59:30 and 00:00:30 fall on different days ({r})")
    r = env.aj(CLEAR + """
      SKEW_OK=false;SKEW=0;const t=new Date(2026,11,17,23,30,0).getTime();
      dayAdd({id:'clk-0001-aaaaaa',t:t,lat:1,lon:1,tu:1},'');await DAY.q;
      const a=await dayTx('readonly',s=>s.get('clk-0001-aaaaaa'));
      SKEW=3*3600000;SKEW_OK=true;mark('clk-0001-aaaaaa','↑');await DAY.q;
      const b=await dayTx('readonly',s=>s.get('clk-0001-aaaaaa'));
      SKEW=0;const n=dayNameOf(b);
      return {d0:a.d,tu:a.tu,d1:b.d,dt:b.dt,name:n}""")
    check(r and r["d0"] == "2026-12-17" and r["tu"] == 1 and r["d1"] == "2026-12-18" and r["dt"] == 3 * 3600000,
          f"a photo taken with an unchecked clock moves to the day the office will show once the correction is known ({r})")
    check(r and r["name"].startswith("20261218_023000_clk-0001"), f"and its name uses the corrected time ({r and r['name']})")
    env.js("SKEW=0;SKEW_OK=true;")

    # ---- 9. retention and clear ---------------------------------------------------------------------------------------------
    r = env.aj(CLEAR + """
      const mk=(id,off)=>{const d=new Date(NOW());d.setHours(12,0,0,0);d.setDate(d.getDate()-off);return {id:id,room:ROOM,t:d.getTime(),tu:0,dt:null,d:dayKey(d.getTime()),lat:1,lon:1,acc:1,k:'',nt:'',j:'',st:3,pv:0,why:'',at:1,a2:1,bf:0}};
      await tx('readwrite',s=>s.put({id:'old-held-1',blob:new Blob([new Uint8Array(5)]),meta:{id:'old-held-1',lat:1,lon:1,t:Date.now()-40*864e5},room:ROOM,st:0,c:0}));
      await dayTx('readwrite',s=>{[mk('keep-29',29),mk('keep-30',30),mk('old-31',31),mk('old-45',45),mk('old-held-1',45)].forEach(r=>s.put(r))});
      await dayPrune();
      const left=(await dayTx('readonly',s=>s.getAllKeys())||[]).sort();
      const MAXOLD=DAY_MAX;DAY_MAX=50;
      await dayTx('readwrite',s=>{for(let i=0;i<80;i++){const r=mk('cap-'+String(i).padStart(3,'0'),i%5);r.t=Date.now()-(100-i)*1000;s.put(r)}});
      await dayPrune();const n=await dayTx('readonly',s=>s.count());
      const oldest=(await dayTx('readonly',s=>s.getAllKeys())||[]).filter(k=>k.indexOf('cap-')===0).sort();DAY_MAX=MAXOLD;
      return {left:left,n:n,first:oldest[0],last:oldest[oldest.length-1],heldKept:(await dayTx('readonly',s=>s.get('old-held-1')))!==null}""")
    check(r and r["left"] == ["keep-29", "keep-30", "old-held-1"], f"entries older than 30 days are pruned, a photo still waiting is kept ({r and r['left']})")
    check(r and r["n"] <= 50 and r["heldKept"] and r["last"] == "cap-079", f"the row cap holds, dropping the oldest ({r and (r['n'], r['first'], r['last'])})")
    r = env.aj("""const q0=(await dayHeld()).size;await dayTx('readwrite',s=>s.clear());await DAY.q;
      const n=await dayTx('readonly',s=>s.count());const q1=(await dayHeld()).size;return {n:n,same:q0===q1,q0:q0}""")
    check(r and r["n"] == 0 and r["same"] and r["q0"] >= 1, "clearing the log empties it and leaves the photo queue untouched")
    env.aj(SEED)
    env.aj("await dayLoad(DAY.day,false);return 1")
    env.js("document.getElementById('dyClr').click()")
    check(env.js("!document.getElementById('dyClearSheet').classList.contains('hide')") is True, "the clear button asks first")
    env.js("document.getElementById('dyClearNo').click()")
    check(env.aj("return await dayTx('readonly',s=>s.count())") == 25, "keeping the log changes nothing")
    env.js("document.getElementById('dyClr').click();document.getElementById('dyClearYes').click()")
    pause(0.6)
    check(env.aj("return await dayTx('readonly',s=>s.count())") == 0, "confirming clears the whole log")
    check(env.js("window.__toasts[window.__toasts.length-1]") == "The log was cleared.", "and says so")

    # ---- 11. scale ----------------------------------------------------------------------------------------------------------
    r = env.aj(CLEAR + """
      const base=new Date(NOW());base.setHours(12,0,0,0);const rows=[];
      for(let i=0;i<5000;i++){const d=new Date(base.getTime());d.setDate(d.getDate()-(i%60));const t=d.getTime()+i*1000;
       rows.push({id:'sc-'+i+'-xxxxxxxx',room:ROOM,t:t,tu:0,dt:null,d:dayKey(t),lat:24.7+(i%100)*0.0002,lon:46.7+(i%37)*0.0002,acc:3,k:'Pole',nt:'',j:'',st:i%4===0?0:3,pv:0,why:'',at:t,a2:1,bf:0})}
      await dayTx('readwrite',s=>{rows.forEach(r=>s.put(r))});
      dayHide();const t0=performance.now();await dayOpen();const open=performance.now()-t0;
      const k=DAY.keys[3],t1=performance.now();await dayLoad(k,false);const sw=performance.now()-t1;
      return {open:Math.round(open),sw:Math.round(sw),n:DAY.rows.length}""", timeout=60)
    check(r and r["n"] > 50 and r["open"] < 900 and r["sw"] < 900, f"5,000 rows over 60 days: open and day switch stay quick ({r})")
    env.aj("dayHide();" + CLEAR + "return 1")

    # ---- 12. back -----------------------------------------------------------------------------------------------------------
    h0 = env.js("location.hash")
    r = env.aj("""const h0=location.hash,len0=history.length;window.__toasts.length=0;DAY.tiles=false;await dayOpen();
      const open1=DAY.open,pushed=DAY.pushed,len1=history.length,shown=!document.getElementById('dayScreen').classList.contains('hide');
      history.back();await new Promise(r=>setTimeout(r,500));
      return {open1:open1,pushed:pushed,added:len1-len0,shown:shown,closed:DAY.open===false&&document.getElementById('dayScreen').classList.contains('hide'),
       hash:location.hash===h0,toasts:window.__toasts.length,body:document.body.style.overflow}""")
    check(r and r["open1"] and r["pushed"] and r["added"] == 1 and r["shown"], f"opening adds exactly one history entry ({r})")
    check(r and r["closed"] and r["hash"] and r["toasts"] == 0 and r["body"] == "", f"Back closes the log, leaves the address alone and shows no link message ({r})")
    r = env.aj("""await dayOpen();document.getElementById('dyClose').click();await new Promise(r=>setTimeout(r,700));return {closed:!DAY.open,shown:!document.getElementById('dayScreen').classList.contains('hide')}""")
    check(r and r["closed"] and not r["shown"], "the close button closes it the same way")
    r = env.aj("""await dayOpen();document.getElementById('dyClr').click();history.back();await new Promise(r=>setTimeout(r,500));
      return {closed:!DAY.open,sheet:document.getElementById('dyClearSheet').classList.contains('hide')}""")
    check(r and r["closed"] and r["sheet"], "Back with the confirmation open closes both")

    # ---- the entry button badge --------------------------------------------------------------------------------------------------
    env.aj(CLEAR + SEED)
    env.aj("await dayEntry();return 1")
    r = env.jj("const b=document.querySelector('#dayBtn .dybn');return {t:b.textContent,hid:b.classList.contains('hide'),lab:document.querySelector('#dayBtn .dybl').textContent,al:b.getAttribute('aria-label')}")
    check(r and r["t"] == str(want_left) and not r["hid"] and r["lab"] == "Photo log" and str(want_left) in r["al"],
          f"the entry button carries the number not at the office ({r})")
    env.aj("await dayTx('readwrite',s=>s.clear());await dayEntry();return 1")
    check(env.js("document.querySelector('#dayBtn .dybn').classList.contains('hide')") is True, "and shows none when everything reached the office")
    env.aj(CLEAR)

    # ---- 13. Arabic ---------------------------------------------------------------------------------------------------------------
    envA = Env(lang="ar")
    wait(lambda: envA.js("typeof dayOpen==='function'&&!!db") is True, 15)
    envA.js("SKEW=0;SKEW_OK=true;")
    envA.aj(CLEAR)
    envA.aj(SEED)
    envA.aj("DAY.tiles=false;await dayOpen();return 1")
    r = envA.jj("const m=document.getElementById('dyMap');return {dir:document.documentElement.dir,map:getComputedStyle(m).direction,title:document.getElementById('dyTitle').textContent,"
                "btn:document.querySelector('#dayBtn .dybl').textContent,lab:document.getElementById('dyLab').textContent,filt:[...document.querySelectorAll('#dyFilt span')].map(x=>x.textContent),"
                "day:document.getElementById('dyDayName').textContent,att:document.getElementById('dyAt').textContent,"
                "first:document.querySelector('#dyStrip .dyd .w').textContent,time:document.querySelector('#dyList .dyrow .t').textContent,"
                "digits:/[\\u0660-\\u0669\\u06F0-\\u06F9]/.test(document.getElementById('dayScreen').textContent)}")
    check(r and r["dir"] == "rtl" and r["map"] == "ltr", f"the page is right-to-left and the map box stays left-to-right ({r and (r['dir'], r['map'])})")
    check(r and r["title"] == "ما تم تصويره خلال اليوم" and r["btn"] == "سجل الصور", f"the Arabic title and button ({r and (r['title'], r['btn'])})")
    check(r and r["lab"] == "الصور التي لم تصل إلى المكتب بعد" and r["filt"][0] == "الكل" and r["filt"][1] == "لم تصل إلى المكتب",
          f"the hero and the filter speak Arabic ({r and (r['lab'], r['filt'])})")
    check(r and not r["digits"] and re.match(r"^\d\d:\d\d:\d\d$", r["time"]) and r["first"] == "اليوم",
          f"digits stay Latin, times are 24-hour, and the first chip says today ({r and (r['digits'], r['time'], r['first'])})")
    check(r and "©" in r["att"] and "OpenStreetMap" in r["att"], "the attribution stays in Latin, as OpenStreetMap asks")
    check(not envA.js_err, f"no script error in the Arabic page ({envA.js_err[:2]})")
    envA.view.deleteLater()

    # ---- 10. storage failure ---------------------------------------------------------------------------------------------------------
    for label, stub in (
        ("open throws", "const _o=indexedDB.open.bind(indexedDB);indexedDB.open=function(n,v){if(n==='biruni-log')throw new Error('blocked');return _o(n,v)};"),
        ("open fails", "const _o=indexedDB.open.bind(indexedDB);indexedDB.open=function(n,v){if(n!=='biruni-log')return _o(n,v);"
                       "const r={};setTimeout(()=>{if(r.onerror)r.onerror({})},5);return r};"),
    ):
        envF = Env(scripts=(stub,))
        wait(lambda: envF.js("typeof dayAdd==='function'&&typeof db!=='undefined'&&!!db") is True, 15)
        envF.js("SKEW=0;SKEW_OK=true;")
        r = envF.aj("""const it={id:'fail-1111-aaaa',blob:new Blob([new Uint8Array(500)],{type:'image/jpeg'}),meta:{id:'fail-1111-aaaa',lat:1,lon:1,acc:3,t:Date.now()},room:ROOM};
          await put(it);dayAdd(it.meta,ROOM);mark('fail-1111-aaaa','✓');dayLabel();await count();await flush();
          await dayOpen();await new Promise(r=>setTimeout(r,300));
          const still=(await getItem('fail-1111-aaaa'))!==null;
          await setState('fail-1111-aaaa',2,1);
          return {still:still,err:document.getElementById('dyErr').textContent,hidden:document.getElementById('dyErr').classList.contains('hide'),open:DAY.open,
           hero:document.getElementById('dyLab').textContent}""")
        check(r and r["still"] and not envF.js_err, f"{label}: the photo is kept and sent as usual, no 'Uncaught' ({r}, {envF.js_err[:2]})")
        check(r and r["open"] and r["hidden"] is False and "could not be opened" in r["err"], f"{label}: the screen says the log is unavailable ({r and r['err']})")
        envF.view.deleteLater()

    # a failing write must not break the core either
    r = env.aj("""const keep=dayTx;dayTx=()=>{throw new Error('boom')};
      dayAdd({id:'boom-1111-aaaa',t:1,lat:1,lon:1},'');mark('boom-1111-aaaa','✓');dayLabel();await DAY.q;dayTx=keep;return 'fine'""")
    check(r == "fine" and not env.js_err, f"even a failing write is swallowed ({env.js_err[:2]})")

    check(not env.js_err, f"no script error on the main page ({env.js_err[:3]})")
    check(not env.csp, f"no policy violation on the main page ({env.csp[:2]})")
    env.view.deleteLater()
finally:
    if httpd:
        httpd.shutdown()
    shutil.rmtree(work, ignore_errors=True)

print()
if failures:
    print(f"{len(failures)} FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("ALL PASSED")
