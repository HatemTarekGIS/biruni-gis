r"""Phone page storage-safety tests (Task 01, QWebEngine).

Covers:
1. Pre-camera free-space warning (10 MB reserve over headroom) never blocks, and low-space capture is kept.
2. Forced IndexedDB put failure shows red memory-only banner + rescue share/download; retry saves and clears banners.
3. 60-item BFX1 export composes from Blobs with zero Blob.prototype.arrayBuffer bulk reads and imports via FP\bundle.py.
4. Unreadable item is skipped and reported; unsealed item is reported; last backup info updates; iOS caps chunks at 50 MB.
5. Orphans from another office link are counted, shown in banner, grouped into their own .bfx file, and import with their key.
6. Self-check re-hashes up to 25 items per pass, marks mismatches bad without deleting, and shows damaged banner.
7. Sequence counter safeSeq() increments monotonically from 1 and persists across page reloads.
8. beforeunload is armed only while items are below "at office" (st < 2) or memory-only; app badge and "(n)" title track unsent count.
9. safeHs() returns {mem, bd, orph, ct, rv, ex} as small non-negative ints accepted by server.clean_hs().

Run:  engine\bin\python-qgis.bat tests\test_phone_safety.py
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


print("=== Phone Safety Feature 1 Test (QWebEngine) ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_phone_safety_")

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

    check(load_page(), "phone page loaded in QWebEngine with strict CSP")
    check(wait(lambda: js("!!BK && !!db") is True, 10), "bridgeKey and IndexedDB initialized")

    # Reset state for deterministic runs
    ajs(r"""(async()=>{
     window.BIRUNI_NO_AUTODL=true;
     localStorage.clear();
     for(const x of await allRooms())await del(x.id);
     mem=[];
     safeSeqMem=0;safeRvMem=0;safeExMem=0;
     setQuotaStopped(false);
     return true;
    })()""")

    # ---- 1. Pre-camera reserve warning + low-space capture is kept ---------------------------------------
    low_res = ajs(r"""(async()=>{
     fix={lat:30.0444,lon:31.2357,acc:5,alt:null,heading:null,t:Date.now()};
     $('me').value='Tester';
     keep('biruni-me','Tester');
     $('shot').disabled=false;
     /* 20 MB free: above 15 MB headroom, below 25 MB (15+10 MB pre-camera reserve) */
     navigator.storage.estimate=async()=>({usage:480*1048576,quota:500*1048576});
     const preOk=await checkPreCameraSpace();
     const lowWarnVis=!$('lowSpaceWarn').classList.contains('hide');
     const notBlocked=!quotaStopped && !$('shot').disabled;

     /* Now simulate space dropping to 5 MB right as photo comes back from camera */
     navigator.storage.estimate=async()=>({usage:495*1048576,quota:500*1048576});
     const jpg=new Uint8Array([0xff,0xd8,0xff,0xe0,0,16,74,70,73,70,0,1,1,1,2,3,0xff,0xd9]);
     const dt=new DataTransfer();
     dt.items.add(new File([jpg],'low.jpg',{type:'image/jpeg'}));
     pending={fix:fix,compass:null,at:Date.now(),f:{},cap:null};
     Object.defineProperty($('file'),'files',{value:dt.files,configurable:true});
     await $('file').onchange();
     const items=await all();
     /* Restore healthy space */
     navigator.storage.estimate=async()=>({usage:50*1048576,quota:500*1048576});
     await checkStorageSpace(0);
     return {preOk,lowWarnVis,notBlocked,keptCount:items.length,hasBlob:!!(items[0]&&items[0].blob&&items[0].blob.size>0)};
    })()""")
    check(
        isinstance(low_res, dict)
        and low_res.get("preOk") is False
        and low_res.get("lowWarnVis") is True
        and low_res.get("notBlocked") is True
        and low_res.get("keptCount") == 1
        and low_res.get("hasBlob") is True,
        f"pre-camera 10 MB reserve warns without blocking and low-space capture is kept ({low_res})",
    )

    # ---- 2. Forced put failure -> red banner + rescue share/BFX1 + retry saves item ----------------------
    put_fail_res = ajs(r"""(async()=>{
     for(const x of await allRooms())await del(x.id);
     mem=[];
     const savedDb=db;
     /* Force IndexedDB put failure */
     db={transaction:()=>{throw new DOMException('Simulated failure','UnknownError')}};
     const jpg=new Uint8Array([0xff,0xd8,0xff,0xe0,0,16,74,70,73,70,0,1,9,8,7,6,0xff,0xd9]);
     const saved=await put({
      id:'mem-fail-0001',
      blob:new Blob([jpg],{type:'image/jpeg'}),
      meta:{id:'mem-fail-0001',lat:30.05,lon:31.24,acc:4,t:Date.now(),surveyor:'Tester',by:'Tester'},
      room:ROOM
     });
     safeRescue(saved);
     const memBannerVis=!$('memWarn').classList.contains('hide')&&$('memWarn').classList.contains('red');
     const memBannerTxt=$('memWarn').textContent;
     const rescueVis=!$('rescueWarn').classList.contains('hide');
     const rescueTxt=$('rescueText').textContent;
     const hsWhileMem=await safeHs();

     /* Test rescue button with navigator.share mock */
     let sharedFiles=null;
     const origShare=navigator.share,origCan=navigator.canShare;
     navigator.canShare=o=>!!(o&&o.files&&o.files.length);
     navigator.share=async o=>{sharedFiles=o.files};
     const shareOut=await safeShareRescue();
     const sharedBfx=sharedFiles&&sharedFiles[0]?b64u.enc(new Uint8Array(await sharedFiles[0].arrayBuffer())):'';
     const sharedName=sharedFiles&&sharedFiles[0]?sharedFiles[0].name:'';
     const hasDlLink=$('rescueLinks').querySelectorAll('a').length===1;
     navigator.share=origShare;navigator.canShare=origCan;
     const hsAfterRescue=await safeHs();

     /* Restore DB and run retry */
     db=savedDb;
     const retryOk=await safeRetryMem();
     const memBannerHiddenAfter=$('memWarn').classList.contains('hide');
     const rescueHiddenAfter=$('rescueWarn').classList.contains('hide');
     const inDb=await tx('readonly',s=>s.get('mem-fail-0001'));
     return {
      memBannerVis,memBannerTxt,rescueVis,rescueTxt,
      hsMem:hsWhileMem.mem,hsRv:hsAfterRescue.rv,
      sharedName,sharedBfx,hasDlLink,
      retryOk,memAfter:mem.length,memBannerHiddenAfter,rescueHiddenAfter,
      persistedInDb:!!(inDb&&inDb.id==='mem-fail-0001')
     };
    })()""")
    check(
        isinstance(put_fail_res, dict)
        and put_fail_res.get("memBannerVis") is True
        and "1 photos are held in memory only" in put_fail_res.get("memBannerTxt", "")
        and put_fail_res.get("rescueVis") is True
        and "Storage is full. This photo is not saved safely - share it now." in put_fail_res.get("rescueTxt", "")
        and put_fail_res.get("hsMem") == 1
        and put_fail_res.get("hsRv") == 1
        and put_fail_res.get("sharedName", "").endswith(".bfx")
        and put_fail_res.get("hasDlLink") is True
        and put_fail_res.get("retryOk") is True
        and put_fail_res.get("memAfter") == 0
        and put_fail_res.get("memBannerHiddenAfter") is True
        and put_fail_res.get("rescueHiddenAfter") is True
        and put_fail_res.get("persistedInDb") is True,
        f"forced put failure shows banner + rescue share and retry persists to IndexedDB ({put_fail_res})",
    )

    # Verify rescued single-item .bfx imports cleanly via Python FP\bundle.py
    rescue_b64 = put_fail_res["sharedBfx"]
    rescue_raw = base64.urlsafe_b64decode(rescue_b64 + "=" * (-len(rescue_b64) % 4))
    rescue_store = server.PhotoStore(os.path.join(work, "rescue_store"))
    rescue_imp = bundle.import_bundle(rescue_raw, rescue_store, hk)
    check(
        rescue_imp["total"] == 1 and rescue_imp["imported"] == 1 and "mem-fail-0001" in rescue_store.records,
        f"rescued single-item .bfx bundle imports cleanly via FP\\bundle.py ({rescue_imp})",
    )

    # ---- 3. 60-item export without bulk reads (spy on Blob.prototype.arrayBuffer) + Python import --------
    bulk_res = ajs(r"""(async()=>{
     for(const x of await allRooms())await del(x.id);
     mem=[];
     /* Create 1 sealed photo via put() then clone 59 more sealed items with distinct IDs/hashes */
     const baseJpg=new Uint8Array([0xff,0xd8,0xff,0xe0,0,16,74,70,73,70,0,1,1,2,3,4,0xff,0xd9]);
     for(let i=0;i<60;i++){
      const id='bulk-item-'+String(i+1).padStart(4,'0');
      const raw=baseJpg.slice();raw[raw.length-3]=i&255;
      await put({
       id:id,
       blob:new Blob([raw],{type:'image/jpeg'}),
       meta:{id:id,lat:30.04+i*0.0001,lon:31.23,acc:4,t:1763370000000+i*1000,surveyor:'Tester',by:'Tester'},
       st:0,room:ROOM
      });
     }
     /* Spy on Blob.prototype.arrayBuffer during buildBundles() */
     const origAB=Blob.prototype.arrayBuffer;
     let abCalls=0,abBytes=0;
     Blob.prototype.arrayBuffer=function(){abCalls++;abBytes+=this.size||0;return origAB.apply(this,arguments)};
     let bundles=[];
     try{
      bundles=await buildBundles();
     }finally{
      Blob.prototype.arrayBuffer=origAB;
     }
     /* Now read the single composed output blob (outside spy) to pass to Python bundle.py */
     const b0=bundles[0];
     const outBytes=new Uint8Array(await b0.blob.arrayBuffer());
     return {
      abCalls,abBytes,
      bundleCount:bundles.length,
      itemCount:b0?b0.count:0,
      name:b0?b0.name:'',
      b64:b64u.enc(outBytes)
     };
    })()""", timeout=30)
    check(
        isinstance(bulk_res, dict)
        and bulk_res.get("abCalls") == 0
        and bulk_res.get("bundleCount") == 1
        and bulk_res.get("itemCount") == 60
        and bool(re.match(r"^biruni-\d{8}\.bfx$", bulk_res.get("name", ""))),
        f"60-item buildBundles runs with 0 Blob.prototype.arrayBuffer calls and keeps today's filename ({ {k:v for k,v in (bulk_res or {}).items() if k!='b64'} })",
    )

    raw_60 = base64.urlsafe_b64decode(bulk_res["b64"] + "=" * (-len(bulk_res["b64"]) % 4))
    store_60 = server.PhotoStore(os.path.join(work, "store_60"))
    imp_60 = bundle.import_bundle(raw_60, store_60, hk)
    check(
        imp_60["total"] == 60 and imp_60["imported"] == 60 and imp_60["refused"] == [],
        f"60-item Blob-composed .bfx imports cleanly via FP\\bundle.py ({imp_60['imported']}/{imp_60['total']})",
    )

    # ---- 4. Unreadable item skipped & reported + unsealed reported + last backup + iOS 50 MB cap ---------
    skip_res = ajs(r"""(async()=>{
     for(const x of await allRooms())await del(x.id);
     mem=[];
     const jpg=new Uint8Array([0xff,0xd8,0xff,0xe0,0,16,74,70,73,70,0,1,4,5,6,7,0xff,0xd9]);
     await put({
      id:'good-exp-0001',
      blob:new Blob([jpg],{type:'image/jpeg'}),
      meta:{id:'good-exp-0001',lat:30.04,lon:31.23,acc:5,t:NOW()-2000,surveyor:'Tester',by:'Tester'},
      st:0,room:ROOM
     });
     /* Unreadable item (null blob in DB) */
     await tx('readwrite',s=>s.put({
      id:'bad-unread-0001',blob:null,
      meta:{id:'bad-unread-0001',sealed:1,t:NOW()-1000},
      st:0,room:ROOM,pk:PCKEY,h:'0'.repeat(64),at:NOW()-1000
     }));
     /* Unsealed item when PCKEY is temporarily absent */
     const savedPk=PCKEY;
     PCKEY='';
     await tx('readwrite',s=>s.put({
      id:'unsealed-0001',blob:new Blob([jpg],{type:'image/jpeg'}),
      meta:{id:'unsealed-0001',lat:30.04,lon:31.23,t:NOW()-500},
      st:0,room:ROOM,at:NOW()-500
     }));
     const bundles=await exportBundles();
     const expInfo=$('exportInfo').textContent;
     const lastExp0=$('lastExportInfo').textContent;
     const lastExpVis=!$('lastExportInfo').classList.contains('hide');
     PCKEY=savedPk;

     /* Add one newer item after export and verify counter updates */
     const laterTs=NOW()+2000;
     await put({
      id:'newer-after-0001',
      blob:new Blob([jpg],{type:'image/jpeg'}),
      meta:{id:'newer-after-0001',lat:30.04,lon:31.23,acc:5,t:laterTs,surveyor:'Tester',by:'Tester'},
      st:0,room:ROOM,at:laterTs
     });
     await updateLastExportInfo();
     const lastExp1=$('lastExportInfo').textContent;

     /* Verify iOS caps chunk size at 50 MB */
     const origUa=window.BIRUNI_UA;
     window.BIRUNI_UA='Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X)';
     const iosCap=isIos()?BFX_IOS_MAX_CHUNK:BFX_MAX_CHUNK;
     window.BIRUNI_UA=origUa;

     const hs=await safeHs();
     return {
      bundleCount:bundles.length,
      goodCount:bundles[0]?bundles[0].count:0,
      skipped:lastBuildMeta.skipped,
      unsealed:lastBuildMeta.unsealed,
      expInfo,lastExpVis,lastExp0,lastExp1,iosCap,exCount:hs.ex
     };
    })()""")
    check(
        isinstance(skip_res, dict)
        and skip_res.get("bundleCount") == 1
        and skip_res.get("goodCount") == 1
        and skip_res.get("skipped") == 1
        and skip_res.get("unsealed") == 1
        and "1 items could not be read and were left out" in skip_res.get("expInfo", "")
        and "1 items cannot be exported yet: this phone has not received the office key." in skip_res.get("expInfo", "")
        and skip_res.get("lastExpVis") is True
        and "0 newer items are not in it" in skip_res.get("lastExp0", "")
        and "1 newer items are not in it" in skip_res.get("lastExp1", "")
        and skip_res.get("iosCap") == 50 * 1024 * 1024
        and skip_res.get("exCount", 0) >= 1,
        f"unreadable & unsealed items reported, last backup tracks newer items, iOS caps at 50 MB ({skip_res})",
    )

    # ---- 5. Orphans counted, banner shown, grouped separately & both bundles import ----------------------
    orph_res = ajs(f"""(async()=>{{
     for(const x of await allRooms())await del(x.id);
     mem=[];
     const jpg=new Uint8Array([0xff,0xd8,0xff,0xe0,0,16,74,70,73,70,0,1,3,3,3,3,0xff,0xd9]);
     /* Current room item (sealed with hk.public) */
     await put({{
      id:'cur-room-0001',
      blob:new Blob([jpg],{{type:'image/jpeg'}}),
      meta:{{id:'cur-room-0001',lat:30.04,lon:31.23,acc:5,t:Date.now(),surveyor:'Tester',by:'Tester'}},
      st:0,room:ROOM
     }});
     /* Two orphan items from another room sealed with hk2.public */
     const savedPk=PCKEY;
     PCKEY={json.dumps(hk2.public)};
     for(const oid of ['orph-room-0001','orph-room-0002']){{
      const sealed=await sealRecord({{
       id:oid,
       blob:new Blob([jpg],{{type:'image/jpeg'}}),
       meta:{{id:oid,lat:29.98,lon:31.13,acc:5,t:Date.now(),surveyor:'Other',by:'Other'}},
       st:0,room:'otherroom999'
      }});
      await tx('readwrite',s=>s.put(sealed));
     }}
     PCKEY=savedPk;

     const allCur=await all();
     const allAll=await allRooms();
     await updateUnsentBanner();
     const orphVis=!$('orphanWarn').classList.contains('hide');
     const orphTxt=$('orphanWarn').textContent;
     const hs=await safeHs();
     const bundles=await buildBundles();
     const out=[];
     for(const b of bundles){{
      out.push({{
       name:b.name,count:b.count,room:b.room,orphan:b.orphan,
       b64:b64u.enc(new Uint8Array(await b.blob.arrayBuffer()))
      }});
     }}
     return {{curLen:allCur.length,allLen:allAll.length,orphVis,orphTxt,hsOrph:hs.orph,bundles:out}};
    }})()""")
    check(
        isinstance(orph_res, dict)
        and orph_res.get("curLen") == 1
        and orph_res.get("allLen") == 3
        and orph_res.get("orphVis") is True
        and "2 items from another office link are still on this phone." in orph_res.get("orphTxt", "")
        and orph_res.get("hsOrph") == 2
        and len(orph_res.get("bundles", [])) == 2
        and orph_res["bundles"][0]["orphan"] is False
        and bool(re.match(r"^biruni-\d{8}\.bfx$", orph_res["bundles"][0]["name"]))
        and orph_res["bundles"][1]["orphan"] is True
        and orph_res["bundles"][1]["count"] == 2,
        f"orphans counted, shown in banner, and exported as their own BFX1 group ({ {k:v for k,v in (orph_res or {}).items() if k!='bundles'} }, names={[b['name'] for b in (orph_res or {}).get('bundles', [])]})",
    )

    b_cur = base64.urlsafe_b64decode(orph_res["bundles"][0]["b64"] + "=" * (-len(orph_res["bundles"][0]["b64"]) % 4))
    b_orp = base64.urlsafe_b64decode(orph_res["bundles"][1]["b64"] + "=" * (-len(orph_res["bundles"][1]["b64"]) % 4))
    s_cur = server.PhotoStore(os.path.join(work, "store_cur"))
    s_orp = server.PhotoStore(os.path.join(work, "store_orp"))
    r_cur = bundle.import_bundle(b_cur, s_cur, hk)
    r_orp = bundle.import_bundle(b_orp, s_orp, hk2)
    check(
        r_cur["imported"] == 1 and r_orp["imported"] == 2,
        f"current room bundle imports with hk ({r_cur['imported']}) and orphan bundle imports with hk2 ({r_orp['imported']})",
    )

    # ---- 6. Self-check marks mismatched item bad, shows banner, never deletes ----------------------------
    sc_res = ajs(r"""(async()=>{
     for(const x of await allRooms())await del(x.id);
     mem=[];
     const jpg=new Uint8Array([0xff,0xd8,0xff,0xe0,0,16,74,70,73,70,0,1,2,2,2,2,0xff,0xd9]);
     const it=await put({
      id:'corrupt-0001',
      blob:new Blob([jpg],{type:'image/jpeg'}),
      meta:{id:'corrupt-0001',lat:30.04,lon:31.23,acc:5,t:Date.now(),surveyor:'Tester',by:'Tester'},
      st:0,room:ROOM
     });
     /* Corrupt stored blob bytes while keeping original stored hash h */
     const rec=await tx('readonly',s=>s.get('corrupt-0001'));
     rec.blob=new Blob([new Uint8Array([1,2,3,4,5,6,7,8])],{type:'application/octet-stream'});
     await tx('readwrite',s=>s.put(rec));

     const sc=await safeSelfCheck(25);
     const after=await tx('readonly',s=>s.get('corrupt-0001'));
     const dmgVis=!$('damagedWarn').classList.contains('hide')&&$('damagedWarn').classList.contains('red');
     const dmgTxt=$('damagedWarn').textContent;
     const hs=await safeHs();
     return {sc,stillExists:!!after,markedBad:!!(after&&after.bad===true),dmgVis,dmgTxt,hsBd:hs.bd};
    })()""")
    check(
        isinstance(sc_res, dict)
        and sc_res.get("stillExists") is True
        and sc_res.get("markedBad") is True
        and sc_res.get("dmgVis") is True
        and "1 items are damaged on this phone. Export a backup file now." in sc_res.get("dmgTxt", "")
        and sc_res.get("hsBd") == 1,
        f"self-check marks hash mismatch bad without deleting and shows damaged banner ({sc_res})",
    )

    # ---- 7. beforeunload armed only when needed + app badge + "(n)" title prefix -------------------------
    guard_res = ajs(r"""(async()=>{
     for(const x of await allRooms())await del(x.id);
     mem=[];
     const badges=[];
     navigator.setAppBadge=async n=>{badges.push(['set',n])};
     navigator.clearAppBadge=async()=>{badges.push(['clear',0])};

     const probeUnload=()=>{const ev=new Event('beforeunload',{cancelable:true});window.dispatchEvent(ev);return ev.defaultPrevented};

     /* Empty queue -> disarmed, no prefix, badge cleared */
     await updateCloseGuard();
     const emptyArmed=probeUnload();
     const emptyTitle=document.title;

     /* Add st=0 item -> armed, "(1) " prefix, badge set to 1 */
     const jpg=new Uint8Array([0xff,0xd8,0xff,0xe0,0,16,74,70,73,70,0,1,5,5,5,5,0xff,0xd9]);
     await put({id:'bu-0001',blob:new Blob([jpg],{type:'image/jpeg'}),meta:{id:'bu-0001',lat:30,lon:31,t:Date.now()},st:0,room:ROOM});
     await updateCloseGuard();
     const st0Armed=probeUnload();
     const st0Title=document.title;

     /* Upgrade to st=2 (reached office, 1 copy) -> disarmed, prefix removed, badge cleared */
     await setState('bu-0001',2,1);
     await updateCloseGuard();
     const st2Armed=probeUnload();
     const st2Title=document.title;

     /* Memory-only item -> armed even if st=2 */
     mem.push({id:'bu-mem-0002',blob:new Blob([jpg]),meta:{id:'bu-mem-0002',t:Date.now()},st:2,room:ROOM});
     await updateCloseGuard();
     const memArmed=probeUnload();
     mem=[];
     await updateCloseGuard();
     const afterMemArmed=probeUnload();
     return {emptyArmed,emptyTitle,st0Armed,st0Title,st2Armed,st2Title,memArmed,afterMemArmed,badges};
    })()""")
    check(
        isinstance(guard_res, dict)
        and guard_res.get("emptyArmed") is False
        and not guard_res.get("emptyTitle", "").startswith("(")
        and guard_res.get("st0Armed") is True
        and guard_res.get("st0Title", "").startswith("(1) ")
        and guard_res.get("st2Armed") is False
        and not guard_res.get("st2Title", "").startswith("(")
        and guard_res.get("memArmed") is True
        and guard_res.get("afterMemArmed") is False
        and ["set", 1] in guard_res.get("badges", [])
        and ["clear", 0] in guard_res.get("badges", []),
        f"beforeunload, setAppBadge/clearAppBadge, and (n) title prefix arm/disarm correctly ({guard_res})",
    )

    # ---- 8. safeSeq increments monotonically and persists across page reload + safeHs keys ---------------
    seq1 = ajs(r"""(async()=>{
     localStorage.removeItem('biruni-seq');
     safeSeqMem=0;
     return [safeSeq(),safeSeq(),safeSeq()];
    })()""")
    check(seq1 == [1, 2, 3], f"safeSeq() starts at 1 and increments monotonically ({seq1})")

    # Reload page and verify safeSeq continues at 4
    check(load_page(), "phone page reloaded cleanly in QWebEngine")
    check(wait(lambda: js("!!BK && !!db") is True, 10), "reloaded page re-initialized IndexedDB")

    seq2_and_hs = ajs(r"""(async()=>{
     const next=safeSeq();
     const sh=await safeHs();
     const fullHs=await buildHs();
     return {next,sh,fullHs};
    })()""")
    sh = (seq2_and_hs or {}).get("sh", {})
    cleaned_hs = server.clean_hs((seq2_and_hs or {}).get("fullHs"))
    check(
        isinstance(seq2_and_hs, dict) and seq2_and_hs.get("next") == 4,
        f"safeSeq() persists across page reloads (next={seq2_and_hs and seq2_and_hs.get('next')})",
    )
    check(
        set(sh.keys()) == {"mem", "bd", "orph", "ct", "rv", "ex"}
        and all(isinstance(sh[k], int) and not isinstance(sh[k], bool) and sh[k] >= 0 for k in sh)
        and sh.get("ct") == 4
        and isinstance(cleaned_hs, dict)
        and all(cleaned_hs.get(k) == sh[k] for k in ("mem", "bd", "orph", "ct", "rv", "ex")),
        f"safeHs() returns all 6 non-negative int keys and passes server.clean_hs() ({sh})",
    )

    check(not csp_errors, f"no CSP console errors occurred ({csp_errors})")

finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
