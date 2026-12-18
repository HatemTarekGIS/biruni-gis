r"""Phone page: the always-visible unsent strip and saving today's work to a file (page_export.py, page_safe.py), QWebEngine.

Covers:
1. The module's shape, its texts in the six languages (merged strings first, then scripts/i18n_pending/export.json),
   no HTML sinks, logical CSS properties and the page's own colours only.
2. The strip: nothing waiting, five fresh items, a 7-hour item (amber), a 25-hour item (red), the 60-day clamp, refused
   items counted, items at the office not counted; it lives in the header, and reads right to left in Arabic.
3. The office's xm:1 capability is remembered per link; without it the files are exactly what they always were.
4. A 60-item export with the manifest makes zero bulk reads, and the office reads the set back from the part.
5. Several parts: every part holds a manifest whose rows equal the index of the whole set; a withheld part is named; an
   item the phone could not read is listed as such.
6. Saving through the app's file1 bridge (a fake BiruniNative): one part keeps today's path; several parts are staged
   (begin, end, abort of the working copy, next part); quota, space, an error and a copy kept only inside the app stop
   with the right message; nothing is marked and nothing is deleted when it stops; an app without file1 is told to update.
7. A browser: one button per part, the export counts as made only after every part was tapped; a share that is
   cancelled marks nothing.
8. A second save holds only the items the first one did not.

Run:  engine\bin\python-qgis.bat tests\test_phone_export.py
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

from biruni.field_photos import bridge, bundle, drive_page, export_manifest as xm, handover, page_export, server  # noqa: E402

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


def unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


OFFICE_TEXTS = (
    "Export set from {dev}: {p} of {n} file(s) imported; {k} of {m} items are now at the office.",
    "Still missing: part(s) {list}.",
    "{x} item(s) could not be read on the phone and are not in the file.",
    "The set list could not be verified.",
)
LANGS = ("ar", "es", "fa", "fr", "pt_BR", "tr")
SHOTS = os.environ.get("XP_SHOTS", "")     # a folder: also write pictures of the strip and the sheet in Arabic

print("=== Phone export strip and set manifest (QWebEngine) ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_phone_export_")

try:
    # ---- 1. static ----------------------------------------------------------------------------------------------
    check(all(isinstance(getattr(page_export, n), str) for n in ("JS", "CSS", "HTML")) and callable(page_export.texts)
          and isinstance(page_export.texts(lambda s: s), dict), "page_export exports JS, CSS, HTML and texts(tr)")
    check(all(f in page_export.JS for f in ("function xpStrip(", "function setXmCap(", "function xmCap(", "function xpAge(",
                                            "function xpManifest(", "async function xpRun(", "async function xpSaveStaged(",
                                            "function xpBrowserList(", "function xpLast(", "async function xpMarkSaved(")),
          "the functions the plan names are in the module")
    sinks = re.findall(r"\.innerHTML|\.outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|setAttribute\('style'",
                       page_export.JS)
    check(not sinks, f"the module builds its screen with createElement and textContent only ({sinks})")
    check('style="' not in page_export.HTML and "style='" not in page_export.HTML, "the module's markup has no style attribute")
    phys = re.findall(r"margin-left|margin-right|padding-left|padding-right|(?<![-\w])left:|(?<![-\w])right:|text-align:\s*(?:left|right)",
                      page_export.CSS)
    check(not phys, f"the module's CSS uses logical properties only ({phys})")
    colours = re.findall(r"(?<![\w-])#[0-9a-fA-F]{3,8}\s*[;}]|rgba?\(|hsla?\(", page_export.CSS)
    check(not colours, f"the module's CSS uses the page's colour variables only ({colours})")
    check(not re.search(r"[\u2190-\u2BFF\U0001F000-\U0001FFFF]", page_export.JS + page_export.CSS + page_export.HTML
                        + "".join(page_export.texts(lambda s: s).values())), "no emoji or pictograph in the module")

    en = page_export.texts(lambda s: s)
    check(en["xpSave"] == "Save today's work to a file" and en["xpNone"] == "Nothing is waiting on this phone"
          and en["xpUnsent"] == "Unsent: {n} · oldest {age}", "the English texts are the plan's sources")
    tables = {}
    for lang in LANGS:
        with open(os.path.join(ROOT, "app", "plugins", "biruni", "i18n", lang + ".json"), encoding="utf-8") as f:
            tables[lang] = json.load(f)
    pend_file = os.path.join(ROOT, "scripts", "i18n_pending", "export.json")
    pending = {}
    if os.path.isfile(pend_file):
        with open(pend_file, encoding="utf-8") as f:
            pending = json.load(f)
    # the merged string files first, then the pending file: the test passes before and after the coordinator merges
    def word(lang, key):
        return tables[lang].get(key) or (pending.get(lang) or {}).get(key)

    wanted = list(en.values()) + list(OFFICE_TEXTS)
    missing = [(lang, k[:40]) for lang in LANGS for k in wanted if not word(lang, k)]
    check(not missing, f"every text has all six translations {missing[:3]}")
    bad_ph = [(lang, k[:40]) for lang in LANGS for k in wanted
              if word(lang, k) and sorted(re.findall(r"\{\w+\}", k)) != sorted(re.findall(r"\{\w+\}", word(lang, k)))]
    check(not bad_ph, f"the placeholders survive translation {bad_ph[:3]}")
    stray = [(lang, k[:40]) for lang in pending for k in pending[lang] if k not in wanted]
    check((not pending or set(pending) == set(LANGS)) and not stray, f"export.json, while it waits, has the six languages and only this package's texts ({stray[:3]})")
    coll = re.compile(r"(?<![\u0621-\u064A])(مش|اللي|ده|دي|عشان|علشان|بتاع|كمان|دلوقتي|إيه|ليه|فولدر|التليفون)(?![\u0621-\u064A])")
    ar_bad = [k[:40] for k in wanted if coll.search(word("ar", k) or "")]
    check(not ar_bad, f"the Arabic texts are formal Modern Standard Arabic, no colloquial word ({ar_bad[:3]})")
    emo = [(lang, k[:30]) for lang in LANGS for k in wanted
           if re.search(r"[\u2190-\u2BFF\U0001F000-\U0001FFFF]", word(lang, k) or "")]
    check(not emo, f"no emoji in any translation {emo[:3]}")
    latin_ar = [k[:40] for k in wanted if re.search(r"[A-Za-z]{3,}", re.sub(r"\{\w+\}|Biruni|Downloads", "", word("ar", k) or ""))]
    check(not latin_ar, f"the Arabic texts carry no Latin words but Biruni and the folder name ({latin_ar[:3]})")
    ar_ph = [k for k in wanted if "Biruni" in k and "Biruni" not in (word("ar", k) or "")]
    check(not ar_ph, "the word Biruni stays in Latin letters in Arabic")

    # ---- 2. the page ----------------------------------------------------------------------------------------------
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
    view = None
    if SHOTS:
        from qgis.PyQt.QtWebEngineWidgets import QWebEngineView
        view = QWebEngineView()
        view.resize(390, 844)
        view.setPage(page)
        view.show()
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

    def ajs(expr, timeout=40):
        page.runJavaScript(
            "window.__r=undefined;(async()=>{try{window.__r=JSON.stringify(await (%s))}"
            "catch(e){window.__r=JSON.stringify('error '+(e&&e.stack||e))}})()" % expr
        )
        wait(lambda: js("window.__r!==undefined") is True, timeout)
        v = js("window.__r")
        return json.loads(v) if isinstance(v, str) else None

    check(load_page(), "phone page loaded in QWebEngine with strict CSP")
    check(wait(lambda: js("!!BK && !!db && typeof xpStrip==='function'") is True, 10), "IndexedDB is open and the export module is in the page")

    ajs(r"""(async()=>{
     window.BIRUNI_NO_AUTODL=true;localStorage.clear();
     window.addEventListener('unhandledrejection',e=>console.log('UNHANDLED '+(e.reason&&e.reason.stack||e.reason)));
     for(const x of await allRooms())await del(x.id);mem=[];XM_CAP=false;
     window.CLEAN=s=>String(s).replace(/[\u2066-\u2069]/g,'');
     /* n sealed photos; o.t first photo's time, o.st state, o.pad bytes of picture beyond the header, o.prefix id start */
     window.seed=async(n,o)=>{o=o||{};
      for(let i=0;i<n;i++){const id=(o.prefix||'xp-item-')+String(i+1).padStart(4,'0');
       const raw=new Uint8Array(18+(o.pad||0));raw.set([0xff,0xd8,0xff,0xe0,0,16,74,70,73,70,0,1,i&255,(i>>8)&255,3,4]);
       for(let j=18;j<raw.length-2;j++)raw[j]=(i*31+j*7)&255;raw[raw.length-2]=0xff;raw[raw.length-1]=0xd9;
       await put({id:id,blob:new Blob([raw],{type:'image/jpeg'}),meta:{id:id,lat:30.04+i*1e-4,lon:31.23,acc:4,t:(o.t||NOW()-2000)+i,
        surveyor:'Tester',by:'Tester'},st:o.st||0,room:ROOM})}return n};
     window.wipe=async()=>{for(const x of await allRooms())await del(x.id);mem=[]};
     window.strip=async()=>{await xpStrip();return {text:CLEAN($('xpText').textContent),cls:$('xpStrip').className,
      btn:!$('xpBtn').classList.contains('hide'),btnText:$('xpBtn').textContent,vis:getComputedStyle($('xpStrip')).display}};
     return true})()""")

    r = ajs("""(async()=>({inHeader:$('xpStrip').parentNode===document.querySelector('header.top'),
      third:getComputedStyle($('xpStrip')).order,sheetHidden:$('xpSheet').classList.contains('hide')}))()""")
    check(r == {"inHeader": True, "third": "9", "sheetHidden": True}, f"the strip is a row of the sticky header ({r})")

    # ---- the strip ---------------------------------------------------------------------------------------------
    r = ajs("(async()=>{await wipe();return strip()})()")
    check(r and r["text"] == "Nothing is waiting on this phone" and not r["btn"] and "amber" not in r["cls"] and "red" not in r["cls"]
          and r["vis"] == "flex", f"no items: the strip says nothing is waiting, no button, no colour ({r})")
    r = ajs("(async()=>{await wipe();await seed(5);return strip()})()")
    check(r and r["text"] == "Unsent: 5 · oldest 0 min" and r["btn"] and r["btnText"] == "Save today's work to a file"
          and "amber" not in r["cls"] and "red" not in r["cls"], f"five fresh items: count, age and the button ({r})")
    r = ajs("(async()=>{await wipe();await seed(1,{t:NOW()-7*3600000});await seed(2,{prefix:'xp-new-',t:NOW()-60000});return strip()})()")
    check(r and r["text"] == "Unsent: 3 · oldest 7 h 0 min" and "amber" in r["cls"] and "red" not in r["cls"],
          f"a 7-hour-old item turns the strip amber ({r})")
    r = ajs("(async()=>{await wipe();await seed(1,{t:NOW()-25*3600000});return strip()})()")
    check(r and r["text"] == "Unsent: 1 · oldest 1 d 1 h" and "red" in r["cls"] and "amber" not in r["cls"],
          f"a 25-hour-old item turns it red ({r})")
    r = ajs("(async()=>{await wipe();await seed(1,{t:NOW()-100*86400000});return strip()})()")
    check(r and r["text"] == "Unsent: 1 · oldest 60 d 0 h" and "red" in r["cls"], f"an age over 60 days is clamped to 60 days ({r})")
    r = ajs("(async()=>{await wipe();await seed(1,{t:NOW()+3*86400000});return strip()})()")
    check(r and r["text"] == "Unsent: 1 · oldest 0 min", f"a time in the future is no age at all ({r})")
    r = ajs("(async()=>{await wipe();await seed(2);await seed(1,{prefix:'xp-refu-',st:9});await seed(1,{prefix:'xp-offi-',st:2});"
            "await seed(1,{prefix:'xp-done-',st:2});return strip()})()")
    check(r and r["text"] == "Unsent: 3 · oldest 0 min",
          f"refused items count, items already at the office do not ({r})")
    r = ajs("""(async()=>{await wipe();
      const jpg=new Uint8Array([0xff,0xd8,0xff,0xe0,0,16,74,70,73,70,0,1,4,5,6,7,0xff,0xd9]);
      const saved=db;db={transaction:()=>{throw new DOMException('x','UnknownError')}};
      await put({id:'xp-memory-0001',blob:new Blob([jpg],{type:'image/jpeg'}),meta:{id:'xp-memory-0001',lat:30,lon:31,acc:4,t:NOW()-1000,
       surveyor:'T',by:'T'},st:0,room:ROOM});
      const o=await strip();db=saved;mem=[];return o})()""")
    check(r and r["text"] == "Unsent: 1 · oldest 0 min", f"an item held in memory only is counted ({r})")
    r = ajs("(async()=>{await wipe();await seed(3);await count();return {n:CLEAN($('xpText').textContent),sheet:getComputedStyle($('xpSheet')).display}})()")
    check(r == {"n": "Unsent: 3 · oldest 0 min", "sheet": "none"}, f"count() refreshes the strip by itself, the sheet stays shut ({r})")

    # before the coordinator merges the strings the page has no Arabic for them: hand it the pending ones, as the merge will
    ar_inject = json.dumps({k: word("ar", v) for k, v in en.items()}, ensure_ascii=False)
    r = ajs("""(async()=>{await wipe();await seed(2,{t:NOW()-30*3600000});ALL.ar=Object.assign(ALL.ar||{},""" + ar_inject
            + """);setLang('ar');await xpStrip();
      const o={dir:document.documentElement.dir,rtl:getComputedStyle($('xpStrip')).direction,text:$('xpText').textContent,
       btn:$('xpBtn').textContent,flex:getComputedStyle($('xpStrip')).display,cls:$('xpStrip').className};
      setLang('en');await xpStrip();return o})()""")
    check(r and r["dir"] == "rtl" and r["rtl"] == "rtl" and re.search(r"[\u0600-\u06FF]", r["text"]) and "red" in r["cls"]
          and r["btn"] == word("ar", "Save today's work to a file") and r["flex"] == "flex",
          f"in Arabic the strip reads right to left, in Arabic, with the isolated numbers ({r})")
    check(r and "\u2066" in r["text"] and "\u2069" in r["text"], "the numbers and the age are isolated so they keep their direction")
    if SHOTS and view is not None:      # pictures for a person to look at; the checks after this block start from a wipe
        ajs("""(async()=>{await wipe();await seed(4,{t:NOW()-30*3600000});setLang('ar');await xpStrip();
          document.querySelectorAll('main>section').forEach(s=>s.classList.toggle('hide',s.id!=='work'));return true})()""")
        for dark in (0, 1):
            js("document.documentElement.style.colorScheme='%s'" % ("dark" if dark else "light"))
            wait(lambda: False, 1.2)
            view.grab().save(os.path.join(SHOTS, "xp_strip_%d.png" % dark))
        ajs("(async()=>{await xpOpen();return true})()")
        wait(lambda: False, 1.2)
        view.grab().save(os.path.join(SHOTS, "xp_sheet_1.png"))
        ajs("(async()=>{$('xpSheet').classList.add('hide');setLang('en');await wipe();await xpStrip();return true})()")

    # ---- 3. the capability ------------------------------------------------------------------------------------
    r = ajs("(async()=>{localStorage.clear();XM_CAP=false;const a=xmCap();setXmCap(true);XM_CAP=false;const b=xmCap();"
            "const k=kept('biruni-xm-'+ROOM);localStorage.clear();XM_CAP=false;return {a,b,k,c:xmCap()}})()")
    check(r == {"a": False, "b": True, "k": "1", "c": False}, f"xm:1 is remembered for the link and starts off ({r})")

    # ---- 4. 60 items with the manifest, zero bulk reads -----------------------------------------------------------
    r = ajs(r"""(async()=>{await wipe();await seed(60);
     const origAB=Blob.prototype.arrayBuffer;let abCalls=0;
     Blob.prototype.arrayBuffer=function(){abCalls++;return origAB.apply(this,arguments)};
     let bundles=[];try{bundles=await buildBundles(undefined,{manifest:true})}finally{Blob.prototype.arrayBuffer=origAB}
     const out=[];for(const b of bundles)out.push(b64u.enc(new Uint8Array(await b.blob.arrayBuffer())));
     return {abCalls,n:bundles.length,counts:bundles.map(b=>b.count),names:bundles.map(b=>b.name),b:out,
      set:bundles.set,manId:bundles.manId,idx:bundles.map(b=>b.index.items.length),after:(await all()).length}})()""", timeout=60)
    check(r and r["abCalls"] == 0 and r["n"] == 1 and r["counts"] == [60] and r["idx"] == [61]
          and re.match(r"^biruni-\d{8}\.bfx$", r["names"][0]) and r["after"] == 60,
          f"60 items with the manifest: zero Blob.arrayBuffer calls, one file named as today, nothing deleted ({ {k: v for k, v in (r or {}).items() if k != 'b'} })")
    raw1 = unb64(r["b"][0])
    idx, parsed = bundle.parse(raw1)
    man_entries = [e for e, _b in parsed if e["id"].startswith("xm-")]
    check(len(man_entries) == 1 and man_entries[0]["id"] == "xm-" + r["set"] and parsed[0][0]["id"] == "xm-" + r["set"]
          and set(idx) == {"v", "items"} and all(set(e) == {"id", "size", "sha", "st"} for e, _b in parsed),
          "the part's index holds the manifest first, with the same keys as any item")
    store = server.PhotoStore(os.path.join(work, "store1"))
    imp = bundle.import_bundle(raw1, store, hk)
    s = (imp["sets"] or [{}])[0]
    check(imp["total"] == 60 and imp["imported"] == 60 and imp["refused"] == [] and s.get("parts") == 1 and s.get("seen") == [1]
          and s.get("missing") == [] and s.get("items") == 60 and s.get("here") == 60 and s.get("left") == 0
          and s.get("set") == r["set"], f"the office imports 60 photos and reads a complete one-part set ({s})")
    man_meta, man_payload = hk.open(parsed[0][1])
    man = xm.clean(man_payload)
    rows = {row[0]: (row[1], row[2], row[3]) for row in man["items"]}
    index_rows = {e["id"]: (e["sha"], e["size"], 1) for e, _b in parsed if not e["id"].startswith("xm-")}
    check(man_meta.get("xm") == 1 and man_meta.get("id") == "xm-" + r["set"] and man["part"] == [1, 1] and rows == index_rows
          and man["dev"] and man_meta.get("device_id") == man["dev"],
          "the manifest's rows are exactly the index's ids, hashes and sizes; its meta says xm:1 and names the device")

    # ---- 5. several parts, a withheld one, an item the phone cannot read ------------------------------------------
    r = ajs(r"""(async()=>{await wipe();await seed(24,{pad:2500});
     await tx('readwrite',s=>s.put({id:'bad-unread-0001',blob:null,meta:{id:'bad-unread-0001',sealed:1,t:NOW()-1000},st:0,room:ROOM,
      pk:PCKEY,h:'0'.repeat(64),at:NOW()-1000}));
     const bundles=await buildBundles(20000,{manifest:true});
     const out=[];for(const b of bundles)out.push(b64u.enc(new Uint8Array(await b.blob.arrayBuffer())));
     return {n:bundles.length,counts:bundles.map(b=>b.count),names:bundles.map(b=>b.name),b:out,set:bundles.set,
      skipped:lastBuildMeta.skipped,left:bundles.left,sizes:bundles.map(b=>b.blob.size),parts:bundles.map(b=>b.part)}})()""", timeout=90)
    check(r and 2 <= r["n"] <= 64 and sum(r["counts"]) == 24 and r["skipped"] == 1 and r["left"] == [["bad-unread-0001", "read"]]
          and r["parts"] == list(range(1, r["n"] + 1)) and all(re.match(rf"^biruni-\d{{8}}-{i + 1}\.bfx$", n) for i, n in enumerate(r["names"])),
          f"24 items make {r and r['n']} numbered parts; the unreadable one is listed ({ {k: v for k, v in (r or {}).items() if k != 'b'} })")
    raws = [unb64(x) for x in r["b"]]
    n_parts = len(raws)
    all_rows, ok_each, ok_part = None, True, True
    seen_index = {}
    for i, raw in enumerate(raws):
        _idx, parsed = bundle.parse(raw)
        mm, pp = hk.open(parsed[0][1])
        man = xm.clean(pp)
        if man is None or man["part"] != [i + 1, n_parts] or parsed[0][0]["id"] != "xm-" + r["set"]:
            ok_each = False
            continue
        if all_rows is None:
            all_rows = man["items"]
        elif man["items"] != all_rows or man["left"] != [["bad-unread-0001", "read"]]:
            ok_each = False
        mine = {row[0]: row[1] for row in man["items"] if row[3] == i + 1}
        theirs = {e["id"]: e["sha"] for e, _b in parsed[1:]}
        if mine != theirs or any(len(parsed[0][1]) > 0.5 * 20000 for _ in [0]):
            ok_part = False
        for e, _b in parsed[1:]:
            seen_index[e["id"]] = (e["sha"], e["size"], i + 1)
    check(ok_each and all_rows is not None and {row[0]: (row[1], row[2], row[3]) for row in all_rows} == seen_index
          and len(seen_index) == 24,
          f"every one of the {n_parts} parts holds a manifest with the whole set's rows, equal to the parts' indexes")
    check(ok_part, "each part's own rows are exactly the items in that part")
    check(all(s <= 20000 + 4096 for s in r["sizes"]), f"no part grows past its limit by more than the envelope ({max(r['sizes'])})")

    withheld = min(2, n_parts)
    store = server.PhotoStore(os.path.join(work, "store2"))
    last = None
    for i, raw in enumerate(raws):
        if i + 1 == withheld:
            continue
        last = bundle.import_bundle(raw, store, hk)
    s = (last["sets"] or [{}])[0]
    in_withheld = sum(1 for v in seen_index.values() if v[2] == withheld)
    check(s.get("missing") == [withheld] and s.get("parts") == n_parts and s.get("items") == 24 and s.get("here") == 24 - in_withheld
          and s.get("left") == 1, f"the office names the part it did not receive ({s})")
    done = bundle.import_bundle(raws[withheld - 1], store, hk)
    s = (done["sets"] or [{}])[0]
    check(s.get("missing") == [] and s.get("here") == 24 and s.get("seen") == list(range(1, n_parts + 1)),
          f"the withheld part completes the set ({s})")

    # ---- 6. no xm: files as they always were ---------------------------------------------------------------------
    r = ajs(r"""(async()=>{await wipe();await seed(8,{pad:500});
     const a=await buildBundles(),b=await buildBundles(undefined,{manifest:false}),c=await buildBundles(undefined,{});
     const enc=async x=>Promise.all(x.map(async y=>b64u.enc(new Uint8Array(await y.blob.arrayBuffer()))));
     return {a:await enc(a),b:await enc(b),c:await enc(c),hasSet:a.set!==undefined,names:a.map(x=>x.name),counts:a.map(x=>x.count),
      keys:Object.keys(a[0]).sort(),meta:Object.assign({},lastBuildMeta)}})()""")
    check(r and r["a"] == r["b"] == r["c"] and not r["hasSet"] and r["counts"] == [8] and re.match(r"^biruni-\d{8}\.bfx$", r["names"][0])
          and r["keys"] == ["blob", "count", "index", "name", "orphan", "pk", "room"],
          f"without the manifest option the files are byte for byte what they were, with the keys they had ({r and r['keys']})")
    idx, parsed = bundle.parse(unb64(r["a"][0]))
    check(len(parsed) == 8 and not any(e["id"].startswith("xm-") for e, _b in parsed), "no manifest item in a file made without xm")

    r = ajs(r"""(async()=>{await wipe();await seed(4);XM_CAP=false;localStorage.clear();window.__kept=[];
     const kb=buildBundles;buildBundles=async(m,e)=>{window.__opt=e;return kb(m,e)};
     await xpRun(null);buildBundles=kb;
     return {opt:window.__opt&&window.__opt.manifest,n:XP.bundles.length,list:$('xpParts').children.length,
      idx:XP.bundles[0].index.items.map(x=>x.id)}})()""")
    check(r and r["opt"] is False and r["n"] == 1 and r["list"] == 1 and not any(i.startswith("xm-") for i in r["idx"]),
          f"an office that never said xm:1 gets no manifest from the save button ({r})")
    r = ajs("""(async()=>{setXmCap(true);const kb=buildBundles;buildBundles=async(m,e)=>{window.__opt=e;return kb(m,e)};
     await xpRun(null);buildBundles=kb;return {opt:window.__opt.manifest,idx:XP.bundles[0].index.items.map(x=>x.id)}})()""")
    check(r and r["opt"] is True and r["idx"][0].startswith("xm-") and len(r["idx"]) == 5,
          f"after the office said xm:1 the save button asks for the manifest ({r})")
    ajs("(async()=>{XM_CAP=false;localStorage.clear();return true})()")

    # ---- 7. a browser: one button per part, made only when all were tapped --------------------------------------
    BIG = r"""(async()=>{await wipe();localStorage.clear();XM_CAP=false;await seed(24,{pad:2500});
      window.__kb=window.__kb||buildBundles;buildBundles=(m,e)=>window.__kb(20000,e);
      await xpRun(null);buildBundles=window.__kb;
      return {n:XP.bundles.length,btns:[...$('xpParts').children].map(b=>b.textContent),info:CLEAN($('xpInfo').textContent),
       made:kept('biruni-last-export-'+ROOM),xp:kept('biruni-xp-'+ROOM),items:(await all()).length}})()"""
    r = ajs(BIG, timeout=90)
    n = r["n"] if r else 0
    check(r and n >= 2 and r["btns"] == [f"Save part {i} of {n}" for i in range(1, n + 1)] and r["made"] is None and r["xp"] is None
          and r["info"] == f"Tap each part to save it. The export is complete only when all {n} parts are saved." and r["items"] == 24,
          f"a browser gets one button per part and nothing is marked yet ({r})")
    r = ajs("""(async()=>{const bs=[...$('xpParts').children];const out=[];
      for(let i=0;i<bs.length-1;i++){bs[i].click();await new Promise(x=>setTimeout(x,30));out.push(kept('biruni-last-export-'+ROOM))}
      const mid={marks:out,labels:bs.map(b=>b.textContent),dis:bs.map(b=>b.disabled),size:XP.tapped.size};
      bs[0].click();await new Promise(x=>setTimeout(x,30));const again=XP.tapped.size;
      const before=kept('biruni-last-export-'+ROOM);
      bs[bs.length-1].click();for(let i=0;i<75&&!kept('biruni-xp-'+ROOM);i++)await new Promise(x=>setTimeout(x,40));await new Promise(x=>setTimeout(x,100));
      return {mid,again,before,made:!!kept('biruni-last-export-'+ROOM),xp:JSON.parse(kept('biruni-xp-'+ROOM)||'null'),
       info:CLEAN($('xpInfo').textContent),items:(await all()).length,last:bs[bs.length-1].textContent}})()""")
    check(r and all(m is None for m in r["mid"]["marks"]) and r["mid"]["labels"][:-1] == ["Saving started"] * (n - 1)
          and r["mid"]["labels"][-1] != "Saving started" and all(r["mid"]["dis"][:-1]) and r["mid"]["size"] == n - 1
          and r["again"] == n - 1 and r["before"] is None,
          f"nothing is marked while a part is still untapped; a part tapped twice counts once ({r and r['mid']})")
    check(r and r["made"] is True and r["last"] == "Saving started" and r["xp"] and len(r["xp"]["ids"]) == 24 and r["items"] == 24
          and r["info"] == f"Saving started for all {n} file(s). Nothing was deleted from this phone.",
          f"the export counts as made only when the last part is tapped, and nothing is deleted ({r})")

    # a single part through the share sheet: cancelled marks nothing, accepted marks it
    r = ajs(r"""(async()=>{await wipe();localStorage.clear();await seed(4);
      navigator.canShare=()=>true;navigator.share=async()=>{const e=new Error('x');e.name='AbortError';throw e};
      await xpRun(null);
      const a={made:kept('biruni-last-export-'+ROOM),btns:$('xpParts').children.length,label:$('xpParts').children[0]&&$('xpParts').children[0].textContent};
      let shared=null;navigator.share=async o=>{shared=o.files.map(f=>f.name)};
      await xpRun(null);
      return {a,made:!!kept('biruni-last-export-'+ROOM),shared,info:CLEAN($('xpInfo').textContent),items:(await all()).length}})()""")
    check(r and r["a"]["made"] is None and r["a"]["btns"] == 1 and r["a"]["label"] == "Save today's work to a file"
          and r["made"] is True and r["shared"] and re.match(r"^biruni-\d{8}\.bfx$", r["shared"][0]) and r["items"] == 4
          and r["info"] == "Exported 4 sealed items (1 file(s)). Nothing was deleted from this phone.",
          f"a cancelled share marks nothing and leaves the button; an accepted one marks the export ({r})")
    ajs("(async()=>{delete navigator.share;delete navigator.canShare;return true})()")

    # ---- 8. a second save holds only what is new ---------------------------------------------------------------
    r = ajs(r"""(async()=>{await wipe();localStorage.clear();await seed(5);
      navigator.canShare=()=>true;navigator.share=async()=>{};
      await xpRun(null);const first=JSON.parse(kept('biruni-xp-'+ROOM));
      await seed(2,{prefix:'xp-late-'});await xpOpen();
      const q={body:CLEAN($('xpBody').textContent),go:$('xpGo').textContent,goHidden:$('xpGo').classList.contains('hide'),
       all:$('xpAll').textContent,allHidden:$('xpAll').classList.contains('hide'),sheet:!$('xpSheet').classList.contains('hide')};
      let got=null;navigator.share=async o=>{got=o.files};
      const kb=buildBundles;let seenIds=[];buildBundles=async(m,e)=>{const o=await kb(m,e);seenIds=o.flatMap(b=>b.index.items.map(x=>x.id));return o};
      $('xpGo').click();for(let i=0;i<100&&!got;i++)await new Promise(x=>setTimeout(x,40));
      await new Promise(x=>setTimeout(x,200));
      const second=JSON.parse(kept('biruni-xp-'+ROOM));
      await xpOpen();
      const q2={body:CLEAN($('xpBody').textContent),goHidden:$('xpGo').classList.contains('hide'),allHidden:$('xpAll').classList.contains('hide')};
      seenIds=[];got=null;$('xpAll').click();for(let i=0;i<100&&!got;i++)await new Promise(x=>setTimeout(x,40));
      await new Promise(x=>setTimeout(x,200));buildBundles=kb;
      return {first:first.ids.length,q,seen2:seenIds.length,second:second.ids.length,q2,all:seenIds.length}})()""", timeout=90)
    check(r and r["first"] == 5 and r["q"]["body"].startswith("5 items are already in the file saved at ")
          and "Save only the 2 new items? This needs about" in r["q"]["body"] and r["q"]["go"] == "Save only new items"
          and r["q"]["all"] == "Save everything again" and not r["q"]["allHidden"] and r["q"]["sheet"],
          f"the second save asks: 5 are already in the file, save only the 2 new ones ({r and r['q']})")
    check(r and r["second"] == 7 and r["q2"]["body"].startswith("All 7 items are already in the file saved at ")
          and r["q2"]["goHidden"] and not r["q2"]["allHidden"], f"after it, all 7 are known and only 'everything again' is offered ({r and r['q2']})")
    check(r and r["all"] == 7, f"saving everything again holds all 7 ({r and r['all']})")
    r = ajs(r"""(async()=>{await wipe();localStorage.clear();await xpOpen();
      const a={body:$('xpBody').textContent,go:$('xpGo').classList.contains('hide')};
      await seed(3);await xpOpen();
      return {a,b:CLEAN($('xpBody').textContent),go:$('xpGo').textContent,all:$('xpAll').classList.contains('hide')}})()""")
    check(r and r["a"] == {"body": "Nothing to save: no unsent items on this phone.", "go": True}
          and r["b"].startswith("Includes every item still on this phone (3), also from earlier days. This needs about ")
          and r["go"] == "Save today's work to a file" and r["all"] is True,
          f"an empty phone says nothing to save; a first save says what it includes and the space it needs ({r})")

    # ---- 9. inside the app (file1), a fake BiruniNative -------------------------------------------------------
    r = ajs(r"""(async()=>{
     const FX={x:9000,open:null,finished:[],shares:[],aborts:[],seq:[],begins:0,plan:null};window.FX=FX;
     FX.reset=()=>{Object.assign(FX,{open:null,finished:[],shares:[],aborts:[],seq:[],begins:0,plan:null})};
     const dec=(typeof b64u==='object'?b64u:H64).dec;
     FX.ops={
      fileBegin:m=>{const i=FX.begins++,p=FX.plan?FX.plan(i):{};if(p.begin)return {ok:false,err:p.begin};
       if(FX.open)return {ok:false,err:'busy'};
       if(!/^[A-Za-z0-9._-]+\.bfx$/.test(m.name)||!(m.size>0))return {ok:false,err:'args'};
       FX.open={x:++FX.x,name:m.name,size:m.size,got:0,parts:[],i:i};FX.seq.push('begin:'+FX.open.x);
       return {ok:true,x:FX.open.x,bin:false,chunk:65536}},
      fileChunk:m=>{const o=FX.open;if(!o||o.x!==m.x)return {ok:false,err:'gone'};const u=dec(m.b);o.parts.push(u);o.got+=u.length;
       return {ok:true,got:o.got}},
      fileEnd:m=>{const o=FX.open;if(!o||o.x!==m.x)return {ok:false,err:'gone'};FX.open=null;if(o.got!==o.size)return {ok:false,err:'size'};
       const p=FX.plan?FX.plan(o.i):{},e=p.end||{};if(e.err)return {ok:false,err:e.err};
       const bytes=new Uint8Array(o.size);let q=0;for(const a of o.parts){bytes.set(a,q);q+=a.length}
       FX.finished.push({x:o.x,name:o.name,bytes:bytes});FX.seq.push('end:'+o.x);
       const saved=e.saved!==false;return {ok:true,saved:saved,where:saved?(e.where||'downloads'):'',why:saved?'':(e.why||'')}},
      fileShare:m=>{FX.shares.push(m);FX.seq.push('share:'+m.xs.join(','));return {ok:true}},
      fileAbort:m=>{FX.aborts.push(m.x);FX.seq.push('abort:'+m.x);if(FX.open&&FX.open.x===m.x)FX.open=null;return {ok:true}}};
     window.BiruniNative={onmessage:null,postMessage(s){const m=JSON.parse(s);
      const send=x=>{if(x&&this.onmessage)this.onmessage({data:JSON.stringify(Object.assign({id:m.id},x))})};
      if(FX.ops[m.op])Promise.resolve().then(()=>send(FX.ops[m.op](m)));
      else if(m.op==='hello')setTimeout(()=>send({ok:true,api:1,app:'0.1.0',shift:{on:false,paused:false,running:false},caps:['file1']}),0);
      else setTimeout(()=>send({ok:true}),0)}};
     await appHello();
     /* the same save, but with parts of about 20,000 bytes, so a day is several files */
     window.__kb=window.__kb||buildBundles;window.SMALL=()=>{buildBundles=(m,e)=>window.__kb(20000,e)};window.BIGP=()=>{buildBundles=window.__kb};
     window.run=async(setup)=>{await wipe();localStorage.clear();XM_CAP=false;await seed(24,{pad:2500});FX.reset();if(setup)setup();
      await xpRun(null);BIGP();while(APP.fileBusy)await new Promise(x=>setTimeout(x,20));
      return {seq:FX.seq,fin:FX.finished.map(f=>f.name),shares:FX.shares.map(s=>s.xs),aborts:FX.aborts.slice(),
       made:kept('biruni-last-export-'+ROOM),xp:!!kept('biruni-xp-'+ROOM),items:(await all()).length,info:CLEAN($('xpInfo').textContent),
       parts:XP.bundles?XP.bundles.length:0}};
     return {ok:APP.ok,caps:APP.caps,way:xpWay()}})()""")
    check(r == {"ok": True, "caps": ["file1"], "way": "app"}, f"the fake app is found with the file1 capability ({r})")

    # several parts: staged
    r = ajs("(async()=>{setXmCap(true);SMALL();return run()})()", timeout=120)
    n = r["parts"] if r else 0
    xs = [int(x.split(":")[1]) for x in (r["seq"] if r else []) if x.startswith("begin:")]
    want_seq = []
    for x in xs:
        want_seq += [f"begin:{x}", f"end:{x}", f"abort:{x}"]
    check(r and n >= 2 and r["seq"] == want_seq and r["aborts"] == xs and r["shares"] == [] and len(r["fin"]) == n
          and r["fin"] == [f"biruni-{r['fin'][0][7:15]}-{i}.bfx" for i in range(1, n + 1)],
          f"several parts are staged: begin, end, abort the working copy, then the next part ({n} parts; {r and r['seq'][:6]})")
    check(r and r["made"] and r["xp"] and r["items"] == 24 and r["info"] == f"Saved {n} file(s) in Downloads/Biruni. Nothing was deleted from this phone.",
          f"the export is marked made after the last part and nothing is deleted ({r and r['info']})")

    # a quota reply on part 3 stops with its message, shares that part, marks nothing
    r = ajs("(async()=>{SMALL();return run(()=>{FX.plan=i=>i===2?{end:{saved:false,why:'quota'}}:{}})})()", timeout=120)
    xs = [int(x.split(":")[1]) for x in (r["seq"] if r else []) if x.startswith("begin:")]
    check(r and r["info"] == "The phone's daily saving limit is reached. Part 3 can be shared now but was not kept in Downloads."
          and r["aborts"] == xs[:2] and r["shares"] == [[xs[2]]] and len(xs) == 3 and r["made"] is None and not r["xp"] and r["items"] == 24,
          f"a quota reply stops at that part, offers its share sheet, marks nothing, deletes nothing ({r and r['info']})")
    # a part kept only inside the app is the same stop
    r = ajs("(async()=>{SMALL();return run(()=>{FX.plan=i=>i===1?{end:{where:'app'}}:{}})})()", timeout=120)
    xs = [int(x.split(":")[1]) for x in (r["seq"] if r else []) if x.startswith("begin:")]
    check(r and r["info"] == "The phone's daily saving limit is reached. Part 2 can be shared now but was not kept in Downloads."
          and r["aborts"] == xs[:1] and r["shares"] == [[xs[1]]] and r["made"] is None,
          f"a part kept only inside the app stops the same way ({r and r['info']})")
    # no room for part 3
    r = ajs("(async()=>{SMALL();return run(()=>{FX.plan=i=>i===2?{begin:'space'}:{}})})()", timeout=120)
    check(r and re.fullmatch(r"Not enough free space for part 3 \(\d+(\.\d)? ?(MB|GB)\). Parts 1 to 2 were saved\.", r["info"].replace("\u00a0", " "))
          and len(r["aborts"]) == 2 and r["shares"] == [] and r["made"] is None and r["items"] == 24,
          f"no room for part 3: the message names the part and says parts 1 to 2 were saved ({r and r['info']})")
    r = ajs("(async()=>{SMALL();return run(()=>{FX.plan=i=>({begin:'space'})})})()", timeout=120)
    check(r and r["info"] == "Not enough free space on this phone to save the backup." and r["aborts"] == [] and r["made"] is None,
          f"no room for the first part: the plain no-space message ({r and r['info']})")
    # an error in the middle
    r = ajs("(async()=>{SMALL();return run(()=>{FX.plan=i=>i===1?{end:{err:'io'}}:{}})})()", timeout=120)
    check(r and re.fullmatch(r"Saving stopped at part 2 of \d+\. 1 part\(s\) were saved\. Nothing was deleted from this phone\.", r["info"])
          and len(r["aborts"]) >= 1 and r["made"] is None and r["items"] == 24,
          f"an error stops cleanly and says how many parts were saved ({r and r['info']})")
    # not saved for another reason: the working copy is dropped and it stops
    r = ajs("(async()=>{SMALL();return run(()=>{FX.plan=i=>i===1?{end:{saved:false,why:''}}:{}})})()", timeout=120)
    check(r and r["info"].startswith("Saving stopped at part 2 of ") and r["shares"] == [] and len(r["aborts"]) == 2 and r["made"] is None,
          f"a part not kept for no known reason stops without a share sheet ({r and r['info']})")

    # one part: today's path (kept copy, one share sheet), no abort
    r = ajs("(async()=>{BIGP();return run()})()", timeout=90)
    check(r and r["parts"] == 1 and len(r["fin"]) == 1 and len(r["shares"]) == 1 and r["aborts"] == [] and r["made"]
          and r["info"] == "Saved 1 file(s) in Downloads/Biruni. Nothing was deleted from this phone.",
          f"one part keeps today's path: kept copy and one share sheet ({r and r['info']})")
    r = ajs("(async()=>{BIGP();return run(()=>{FX.plan=i=>({end:{saved:false,why:'quota'}})})})()", timeout=90)
    check(r and r["info"].startswith("The limit for copies saved on this phone is reached") and len(r["shares"]) == 1 and r["made"] is None,
          f"one part, quota: the existing message, the share sheet still opens, nothing marked ({r and r['info'][:60]})")
    # the manifest travels through the app too: the file the app got is a good part
    r = ajs("(async()=>{SMALL();await run(()=>setXmCap(true));BIGP();return {fin:FX.finished.map(f=>b64u.enc(f.bytes))}})()", timeout=120)
    parts = [unb64(x) for x in (r or {}).get("fin", [])]
    store = server.PhotoStore(os.path.join(work, "store3"))
    last = None
    for raw in parts:
        last = bundle.import_bundle(raw, store, hk)
    s = ((last or {}).get("sets") or [{}])[0]
    check(len(parts) >= 2 and s.get("missing") == [] and s.get("here") == 24 and s.get("items") == 24 and s.get("seen") == list(range(1, len(parts) + 1)),
          f"the parts the app received import as one complete set ({s})")

    # an app without file1 is told to update and nothing is built
    r = ajs(r"""(async()=>{await wipe();localStorage.clear();await seed(3);FX.reset();const c=APP.caps;APP.caps=c.filter(x=>x!=='file1');
      const way=xpWay();await xpOpen();const o={way,body:$('xpBody').textContent,go:$('xpGo').classList.contains('hide')};
      $('xpGo').classList.remove('hide');await xpRun(null);o.info=$('xpInfo').textContent;o.begins=FX.begins;o.made=kept('biruni-last-export-'+ROOM);
      APP.caps=c;return o})()""")
    check(r == {"way": "old", "body": "Update the Biruni app to save files on this phone.", "go": True,
                "info": "Update the Biruni app to save files on this phone.", "begins": 0, "made": None},
          f"an app without file1 is told to update, nothing is sent ({r})")

    check(not csp_errors, f"no CSP violations ({csp_errors[:2]})")
finally:
    shutil.rmtree(work, ignore_errors=True)

print()
if failures:
    print(f"{len(failures)} FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("ALL PASS")
