r"""The phone page tells the truth about what is saved, sent and refused (QWebEngine, no network).

1. Storage: after a failed write the camera stays stopped until a real test write worked; a photo that is only in memory
   is never called saved, and a job does not count it before it is stored.
2. Positions of the Android app: acknowledged only up to the last one the phone's storage holds; no doubles after a lost
   acknowledgement; a shift's track is not pushed out by ordinary positions.
3. Refused items: nothing is deleted; they are asked for again (one, with back-off), all of them once the office takes
   one or says something changed; items refused by an older page too; permanent refusals stay.
4. One banner per problem: location, storage, link; each cleared by its own success only.
5. The office's disk is full (507): said so, the photo stays, no hammering.
6. Removing an added item that has photos asks first.

Run:  engine\bin\python-qgis.bat tests\test_phone_truth.py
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
        time.sleep(0.02)
    return pred()


work = tempfile.mkdtemp(prefix="biruni_phone_truth_")
try:
    key = bridge.new_key()
    pin = bridge.identity(key)[1]
    hk = handover.HandoverKey(os.path.join(work, "cert"))
    bridge.RELAYS = bridge.LEGACY_RELAYS = bridge.MQTT = bridge.LEGACY_MQTT = ()
    bridge.NTFY = bridge.OWN = ""
    csp_page = bridge.with_csp(bridge.phone_page(server.all_phone_texts()), connect=(drive_page.API,),
                               frames=(drive_page.HELPER,))

    class _Offline(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            host = info.requestUrl().host().lower()
            if host and host not in ("127.0.0.1", "localhost"):
                info.block(True)

    profile = QWebEngineProfile()
    interceptor = _Offline()
    profile.setUrlRequestInterceptor(interceptor)
    page = QWebEnginePage(profile)
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
    page.javaScriptConsoleMessage = lambda lv, msg, ln, src: print("  js:", msg, ln, flush=True)
    link = f"https://photos.biruni-gis.com/p/#k={key}&i={pin}&l=en&d=1&pk={hk.public}"

    def load(url=link):
        ready = []
        page.loadFinished.connect(ready.append)
        page.setHtml(csp_page, QUrl(url))
        ok = wait(lambda: bool(ready), 20)
        page.loadFinished.disconnect(ready.append)
        return ok

    def js(code):
        box = []
        page.runJavaScript(code, box.append)
        wait(lambda: bool(box), 10)
        return box[0] if box else None

    def ajs(body, timeout=40):
        """Runs the statements in an async function and returns what it returns (an error text when it throws)."""
        page.runJavaScript("window.__r=undefined;(async()=>{try{const v=await (async()=>{%s})();"
                           "window.__r=JSON.stringify(v===undefined?null:v)}"
                           "catch(e){window.__r=JSON.stringify('error '+(e&&e.stack||e))}})()" % body)
        wait(lambda: js("window.__r!==undefined") is True, timeout)
        v = js("window.__r")
        return json.loads(v) if isinstance(v, str) else None

    HELP = r"""
     window.SLEEP=ms=>new Promise(r=>setTimeout(r,ms));
     window.SEEN=()=>[...document.querySelectorAll('.banner')].filter(e=>getComputedStyle(e).display!=='none')
       .map(e=>e.textContent.trim()).filter(Boolean);
     window.TOASTS=[];{const t0=toast;toast=s=>{TOASTS.push(String(s));t0(s)}}
     window.JPG=n=>{const b=new Uint8Array(n);b.set([0xff,0xd8,0xff,0xe0,0,16,74,70,73,70]);b.set([0xff,0xd9],n-2);return b};
     window.SHOOT=async(n,cap)=>{const dt=new DataTransfer();dt.items.add(new File([JPG(n)],'a.jpg',{type:'image/jpeg'}));
       fix={lat:30,lon:31,acc:5,alt:null,heading:null,t:Date.now()};
       pending={fix:fix,compass:null,at:Date.now(),f:{},cap:cap||null};
       Object.defineProperty($('file'),'files',{value:dt.files,configurable:true});await $('file').onchange()};
     window.ITEM=(id,x)=>Object.assign({id:id,blob:new Blob([JPG(1000)],{type:'image/jpeg'}),
       meta:{id:id,lat:30,lon:31,acc:5,t:Date.now(),surveyor:'T',by:'T'},room:ROOM},x||{});
     window.CLEAR=async()=>{for(const x of await allRooms())await del(x.id);mem=[]};
     window.BYID=async id=>(await all()).find(x=>x.id===id)||null;
     fitPhoto=async b=>b;$('me').value='T';keep('biruni-me','T');keep('biruni-share','0');$('share').checked=false;
     navigator.storage.estimate=async()=>({usage:50*1048576,quota:5000*1048576});
     window.BIRUNI_NO_AUTODL=true;window.BIRUNI_PERSISTED=true;
     /* a storage that is full: 1 = small records still fit, 2 = nothing does; the positions have a count of their own */
     window.FULL=0;window.BAD=0;window.NPUT=0;
     if(!window.realPut){window.realPut=IDBObjectStore.prototype.put;
      IDBObjectStore.prototype.put=function(v,k){const no=()=>{throw new DOMException('full','QuotaExceededError')};
       if(this.name==='q'&&(FULL===2||(FULL&&v.blob&&v.blob.size>500000)))no();
       if(this.name==='p'&&v&&v.p&&BAD&&++NPUT===BAD)no();
       return k===undefined?realPut.call(this,v):realPut.call(this,v,k)}}
     window.SENT=[];window.ANSWER=()=>0;window.realSend=sendItem;
     sendItem=async it=>{SENT.push(it.id);return ANSWER(it)};alive=async()=>true;return true"""

    def fresh(url=link):
        load(url)
        wait(lambda: js("!!db") is True, 10)
        time.sleep(0.1)
        return ajs(HELP)

    check(fresh() is True, "the phone page is loaded")

    # ---- 1. storage ------------------------------------------------------------------------------------------
    r = ajs(r"""await CLEAR();FULL=1;
     TOASTS.length=0;await SHOOT(900000);await SLEEP(100);
     const a={toast:TOASTS.slice(),kept:T.kept,mem:mem.length,dis:$('shot').disabled};
     await checkStorageSpace(0);a.after=$('shot').disabled;
     onFix({coords:{latitude:30,longitude:31,accuracy:5},timestamp:Date.now()});a.fixd=$('shot').disabled;
     await safeRetryMem();a.retry=$('shot').disabled;
     $('shot').click();a.pend=!!pending;a.seen=SEEN().join(' | ');return a""")
    ok = isinstance(r, dict)
    check(ok and r["mem"] == 1 and not any(r["kept"] in t for t in r["toast"]),
          f"a photo that could not be stored is not called saved ({r and r.get('toast') if ok else r})")
    check(ok and any("NOT saved" in t for t in r["toast"]), "the page says the photo is not saved")
    check(ok and r["dis"] and r["after"] and r["fixd"] and r["retry"] and not r["pend"],
          f"the camera stays stopped whatever the free-space estimate says ({r})")
    r = ajs(r"""/* the photo itself was handed over meanwhile; the storage still cannot take another one of its size */
     const id=mem[0].id;await del(id);await safeRetryMem();const a={still:$('shot').disabled};
     FULL=0;await safeRetryMem();a.free=!$('shot').disabled;a.left=(await tx('readonly',s=>s.getAllKeys())).length;
     TOASTS.length=0;await SHOOT(900000);a.kept=TOASTS.some(t=>t.includes(T.kept));a.n=(await all()).length;a.mem=mem.length;return a""")
    ok = isinstance(r, dict)
    check(ok and r["still"], f"nothing left in memory is no proof: a test write decides ({r})")
    check(ok and r["free"] and r["left"] == 0, f"a test write that worked frees the camera and leaves nothing behind ({r})")
    check(ok and r["kept"] and r["n"] == 1 and r["mem"] == 0, f"then a photo is saved, and said so ({r})")
    r = ajs(r"""await CLEAR();FULL=2;const x=await putItem(ITEM('real-1'));const y=await put(ITEM('real-2'));
     const a={ok:x.ok,id:y.id,mem:mem.length};FULL=0;const z=await putItem(ITEM('real-3'));a.good=z.ok;
     await safeRetryMem();a.all=(await tx('readonly',s=>s.getAllKeys())).sort();a.mem2=mem.length;await CLEAR();return a""")
    check(isinstance(r, dict) and r["ok"] is False and r["id"] == "real-2" and r["mem"] == 2 and r["good"] is True
          and r["all"] == ["real-1", "real-2", "real-3"] and r["mem2"] == 0, f"put says whether it is stored ({r})")
    CAPJ = r"""window.JOB={jobs:[{id:'J1',title:'Job',s:'S1',st:'open'}],schemas:{S1:{id:'S1',nodes:[
      {id:'fl',label:'Floor',repeat:{min:0,max:9},photos:[1,3],q:[],nodes:[{id:'rm',label:'Room',photos:[0,3],q:[]}]}]}}};
      capSet(JOB);"""
    r = ajs(CAPJ + r"""const node=capSchema().nodes[0],iid=capAdd(node,''),k=iid+':fl';FULL=2;
     await SHOOT(5000,{j:'J1',k:k,pl:'Floor 1',ch:[['fl',iid,1]]});const a={before:(CAPST.ph[k]||[]).length};
     FULL=0;await safeRetryMem();a.after=(CAPST.ph[k]||[]).length;capSet(null);await CLEAR();return a""")
    check(r == {"before": 0, "after": 1}, f"a job counts a photo once it is stored ({r})")
    r = ajs(r"""FULL=2;await put(ITEM('late-1'));const on=$('shot').disabled;mem=[];return on""")
    load()
    first = js("typeof quotaStopped==='boolean'&&kept('biruni-nostore')")
    fresh()
    wait(lambda: js("quotaStopped") is False, 10)
    r2 = ajs("return {keys:await tx('readonly',s=>s.getAllKeys()),flag:kept('biruni-nostore')}")
    check(r is True and first == "quota" and r2 == {"keys": [], "flag": None},
          f"a page opened again is still stopped, tests the storage itself, and leaves nothing behind ({first} {r2})")

    # ---- 2. positions of the Android app ----------------------------------------------------------------------
    r = ajs(r"""window.F={q:[],acks:[],lose:0};APP.ok=true;appRt=async()=>'a'.repeat(32);
     appCall=async(op,m)=>{if(op==='drain')return {ok:true,items:F.q.filter(x=>x.i>m.after).slice(0,m.max)};
      if(op==='ack'){if(F.lose)return null;F.acks.push(m.upto);F.q=F.q.filter(x=>x.i>m.upto);return {ok:true}}return {ok:true}};
     window.ROWS=(a,b,sh)=>{const o=[];for(let i=a;i<=b;i++)o.push({i:i,k:0,sh:sh||'shift001',b:{lat:30+i/1e5,lon:31,acc:5,t:1e12+i*1000}});return o};
     window.PDB=()=>new Promise(r=>{const q=indexedDB.open('biruni-pos');q.onsuccess=()=>{const t=q.result.transaction('p').objectStore('p').getAll();
       t.onsuccess=()=>{r(t.result.map(x=>x.p.t-1e12).map(x=>x/1000));q.result.close()}}});
     await LAD.init();LAD.tick=()=>{};LAD.cap=false;
     F.q=ROWS(1,5);BAD=3;await appDrain();const a={acks:F.acks.slice(),left:F.q.map(x=>x.i),db:await PDB()};
     BAD=0;await appDrain();a.acks2=F.acks.slice();a.db2=await PDB();a.q=LAD._items.length;return a""")
    ok = isinstance(r, dict)
    check(ok and r["acks"] == [2] and r["left"] == [3, 4, 5] and r["db"] == [1, 2],
          f"the app is told to forget only what the storage holds ({r})")
    check(ok and r["acks2"] == [2, 5] and r["db2"] == [1, 2, 3, 4, 5] and r["q"] == 5,
          f"the rest is handed over later, in order, also before the office was heard ({r})")
    r = ajs(r"""F.acks=[];F.lose=1;F.q=ROWS(6,8);await appDrain();const n1=LAD._items.length;F.lose=0;await appDrain();
     const a={n1,n2:LAD._items.length,acks:F.acks.slice(),db:await PDB()};
     F.q=ROWS(1,2,'shift002');await appDrain();a.n3=LAD._items.length;return a""")
    check(isinstance(r, dict) and r["n1"] == 8 and r["n2"] == 8 and r["acks"] == [8] and r["db"] == list(range(1, 9))
          and r["n3"] == 10, f"a lost acknowledgement makes no doubles; an app installed again loses nothing ({r})")
    r = ajs(r"""plMode=()=>'1';shiftActive=()=>false;LAD._items=[];LAD.cap=true;
     for(let i=0;i<10;i++)LAD._items.push({q:++LAD.seq,t:Date.now(),p:{lat:1,lon:1,t:4,sh:'s1'}});const own=10;
     for(let i=0;i<2100;i++)LAD._items.push({q:++LAD.seq,t:Date.now(),p:{lat:1,lon:1,t:5}});
     await LAD.push({lat:1,lon:1,t:6});
     return {own,sh:LAD._items.filter(x=>x.p.sh).length,rest:LAD._items.filter(x=>!x.p.sh).length}""")
    check(isinstance(r, dict) and r["sh"] == r["own"] and r["rest"] == 2000,
          f"ordinary positions never push out a shift's ({r})")
    r = ajs(r"""LAD._items=[];const it=[];for(let i=1;i<=20000;i++)it.push({q:++LAD.seq,t:Date.now(),p:{lat:1,lon:1,t:5,sh:'s'}});LAD._items=it;
     const full=await LAD.keep({lat:1,lon:1,t:1,sh:'s'});LAD._items.splice(0,300);const t0=performance.now();let ok=0;
     for(let i=0;i<200;i++)if(await LAD.keep({lat:1,lon:1,t:9,sh:'s'}))ok++;
     const ms=performance.now()-t0;LAD._items=[];return {full,ok,ms}""")
    check(isinstance(r, dict) and r["full"] is False and r["ok"] == 200 and r["ms"] < 5000,
          f"a full queue is refused (the app keeps them); 200 more on top of 19,700 are quick ({r})")

    # ---- 3. refused --------------------------------------------------------------------------------------------
    fresh()
    r = ajs(r"""await CLEAR();NL=true;ANSWER=()=>({status:403,reason:'Not approved yet'});
     await put(ITEM('p-1'));await put(ITEM('js1-abc',{cap:1,csj:'J1'}));await put(ITEM('cn-x-1',{cap:1,cn:1}));
     await flush();await SLEEP(200);const st={};for(const x of await all())st[x.id]=x.st;
     status(true,'connected');
     return {st,prev:!!((await BYID('p-1'))||{}).prev,seen:SEEN().join(' | '),chip:$('chipText').textContent,online:T.online}""")
    ok = isinstance(r, dict)
    check(ok and r["st"] == {"p-1": 9, "js1-abc": 9, "cn-x-1": 9},
          f"nothing refused is deleted: photo, answers, consent ({r and r.get('st') if ok else r})")
    check(ok and r["prev"], "a refused photo keeps its small preview for the next try")
    check(ok and r["chip"] != r["online"] and "Not approved yet" in r["seen"] and "3" in r["seen"],
          f"a phone the office refuses never says Connected, and says how many and why ({r})")
    r = ajs(r"""NL=false;SENT.length=0;ANSWER=()=>({status:403,reason:'Not approved yet'});const T1=typeof refTick==='function'?refTick:async()=>0;
     for(let i=2;i<=9;i++)await put(ITEM('p-'+i,{st:9,why:'Not approved yet'}));
     await SLEEP(100);SENT.length=0;await T1('start');await flush();await SLEEP(150);const one=SENT.length;
     await T1();await flush();await SLEEP(100);const wait=SENT.length,back=typeof REF==='object'?REF.at-Date.now():0;
     if(typeof REF==='object')REF.at=0;await T1();await flush();await SLEEP(150);const two=SENT.length,back2=typeof REF==='object'?REF.at-Date.now():0;
     ANSWER=()=>200;if(typeof REF==='object')REF.at=0;await T1();await flush();await SLEEP(600);await flush();await SLEEP(200);
     return {one,wait,two,back,back2,left:(await all()).map(x=>x.id),ref:!$('refWarn')||$('refWarn').classList.contains('hide'),blk:typeof ntBlocked==='function'&&ntBlocked()}""")
    ok = isinstance(r, dict)
    check(ok and r["one"] == 1 and r["wait"] == 1 and r["two"] == 2 and r["back2"] > r["back"] > 0,
          f"one item asks for all of them, and waits longer each time ({r})")
    check(ok and r["left"] == [] and not r["blk"] and r["ref"],
          f"once the office takes it, the others follow by themselves ({r})")
    r = ajs(r"""await CLEAR();SENT.length=0;ANSWER=()=>200;
     /* what a page before this one left behind: refused, no reason kept, no preview */
     const x=await put(ITEM('old-1'));x.st=9;x.why='device blocked';x.prev=null;x.prevSent=true;await tx('readwrite',s=>s.put(x));return true""")
    load()
    wait(lambda: js("!!db") is True, 10)
    r = wait(lambda: (ajs("const x=(await all()).find(x=>x.id==='old-1');return x?{st:x.st,ps:x.prevSent}:null") or {}).get("st") == 0, 5)
    check(bool(r), "a photo refused by an older page is asked for again as soon as the page opens")
    fresh()
    r = ajs(r"""await CLEAR();SENT.length=0;ANSWER=()=>({status:413,reason:'too big'});await put(ITEM('big-1'));await flush();
     ANSWER=()=>200;const T1=typeof refTick==='function'?refTick:async()=>0;await T1('all');await flush();await SLEEP(100);
     const a={n:SENT.length,st:((await BYID('big-1'))||{}).st};
     ANSWER=()=>({status:413,reason:'',auth:false});await put(ITEM('big-2'));await flush();ANSWER=()=>200;await T1('all');await flush();await SLEEP(100);
     a.soft=!(await BYID('big-2'));return a""")
    check(r == {"n": 1, "st": 9, "soft": True},
          f"what the office can never take stays; an unsigned refusal is only a hint and is tried again ({r})")
    r = ajs(r"""await CLEAR();SENT.length=0;ANSWER=()=>200;for(const i of ['a','b','c'])await put(ITEM('w-'+i,{st:9,rk:'ask',why:'x'}));
     const f=typeof refAp==='function'?refAp:()=>{};f(7);await SLEEP(500);const n=SENT.length;
     await put(ITEM('w-d',{st:9,rk:'ask',why:'x'}));f(7);await SLEEP(200);return {n,again:SENT.length}""")
    check(r == {"n": 3, "again": 3}, f"the office says the phone was let in: all of them go at once, once ({r})")
    r = ajs(r"""await CLEAR();const o=ITEM('sg-1');acks.set('sg-1',{kind:'original',nonce:'n',h:'h',tun:true,resolve:v=>{window.GOT=v}});
     const k=IDOK;IDOK=async()=>true;const p=ID.pin,tf=ID.tofu;ID.pin=ID.pin||'x';ID.tofu=false;
     await handleAck({t:'rack',id:'sg-1',kind:'original',nonce:'n',status:400,reason:'bad',is3:'s',ip:'i',is:'s'},false);
     IDOK=k;ID.pin=p;ID.tofu=tf;return GOT""")
    check(isinstance(r, dict) and r.get("status") == 400 and r.get("sg") == 1,
          f"a verified refusal over the tunnel is known as one ({r})")

    # ---- 4. one banner per problem ----------------------------------------------------------------------------
    fresh()
    r = ajs(r"""await CLEAR();fix=null;let ok,bad;Object.defineProperty(navigator,'geolocation',{configurable:true,value:{
      watchPosition:(a,b)=>{ok=a;bad=b;return 1},clearWatch:()=>{}}});
     iosBlocked=false;await start();const say=()=>SEEN().filter(t=>/location|position/i.test(t)).join(' | ');
     const a={};bad({code:1,message:'denied'});status(true,'connected');a.no=say();
     bad({code:2,message:'x'});a.off=say();if(typeof NT==='object')NT.loc=0;bad({code:3,message:'x'});a.slow=say();
     setQuotaStopped(true);a.both=SEEN().length>1;ok({coords:{latitude:30,longitude:31,accuracy:5},timestamp:Date.now()});
     a.gone=say();a.quota=SEEN().some(t=>/storage/i.test(t));setQuotaStopped(false);
     bad({code:3,message:'x'});a.pause=say();return a""")
    ok = isinstance(r, dict)
    check(ok and "allow" in r["no"].lower(), f"the location is refused: said so, with how to allow it, also when linked ({r})")
    check(ok and r["off"] and r["slow"] and len({r["no"], r["off"], r["slow"]}) == 3,
          "refused, switched off and late have texts of their own")
    check(ok and r["both"] and r["gone"] == "" and r["quota"], "a position clears the location's banner and no other")
    check(ok and r["pause"] == "", "a short pause between two positions is no problem to report")
    fresh("https://photos.biruni-gis.com/p/?nolink=1")
    r = ajs(r"""/* the last link is remembered for the installed app: this phone never had one */
     return {key:KEYB,chip:$('chipText').textContent}""")
    if isinstance(r, dict) and r["key"]:
        ajs("localStorage.clear();return true")
        fresh("https://photos.biruni-gis.com/p/?nolink=2")
    r = ajs(r"""const want=T.nokey;status(false,'lost');const a={key:KEYB,st:$('st').textContent===want};
     status(true,'connected');a.on=$('chipText').textContent===T.online;a.vis=getComputedStyle($('st')).display!=='none';
     a.chip=$('chipText').textContent;return a""")
    check(isinstance(r, dict) and not r["key"] and r["st"] and not r["on"] and r["vis"],
          f"a page opened without its link says so, and keeps saying it ({r})")

    # ---- 5. the office has no room ----------------------------------------------------------------------------
    fresh()
    r = ajs(r"""await CLEAR();SENT.length=0;ANSWER=()=>507;for(let i=0;i<5;i++)await put(ITEM('f-'+i));await put(ITEM('js1-f',{cap:1,csj:'J1'}));
     lastSt=null;await flush();const a={n:SENT.length,cap:SENT.includes('js1-f'),st:(await all()).map(x=>x.st||0),seen:SEEN().join(' | '),lost:$('st').textContent===T.lost};
     const n0=SENT.length;await flush();a.more=SENT.slice(n0).filter(x=>x!=='js1-f').length;
     ANSWER=()=>200;if(typeof NT==='object')NT.fullUntil=0;await flush();await SLEEP(100);a.left=(await all()).length;a.seen2=SEEN().join(' | ');return a""")
    ok = isinstance(r, dict)
    check(ok and "disk is full" in r["seen"] and r["st"] == [0] * 6 and not r["lost"],
          f"the office's disk is full: the phone says that, and keeps everything ({r})")
    check(ok and r["n"] == 2 and r["cap"] and r["more"] == 0,
          "the photos wait instead of being sent over and over; answers still try")
    check(ok and r["left"] == 0 and "disk is full" not in r["seen2"],
          "when there is room they go, and the notice does too")
    r = ajs(r"""await CLEAR();const it=await put(ITEM('t-1'));TP.ok=()=>true;TP.fits=()=>true;SIG._tun={base:'https://x.invalid'};let n=0;
     const f0=fetch;window.fetch=async()=>{n++;return {status:200,headers:new Headers(),body:null,text:async()=>'x'}};
     readCapped=async()=>'x';unseal=async()=>({t:'tp',id:'t-1',e:'full',ra:300});sealBin=async()=>'x';
     const v=await sendTunnel(it);window.fetch=f0;return {v,n,seen:SEEN().join(' | '),kept:!!(await BYID('t-1'))}""")
    check(isinstance(r, dict) and r["n"] == 1 and "disk is full" in r["seen"] and r["kept"],
          f"the same over the office's direct address ({r})")

    # ---- 6. removing an item that has photos ------------------------------------------------------------------
    fresh()
    r = ajs(r"""await CLEAR();""" + CAPJ + r"""const node=capSchema().nodes[0];$('work').classList.remove('hide');
     const i1=capAdd(node,''),i2=capAdd(node,'');CAPST.ph[i1+':rm']=['ph1','ph2'];capDraw();
     const del=k=>document.querySelector('[data-k="'+k+'"] .cdel').click(),live=i=>!CAPST.inst[i].del,sh=$('capRmSheet'),
      open=()=>!!sh&&!sh.classList.contains('hide');
     del(i1+':fl');const a={asked:live(i1),open:open(),txt:sh?sh.textContent:'',focus:!!sh&&document.activeElement.id==='capRmKeep'};
     if(sh)$('capRmKeep').click();a.keep=live(i1)&&!open();del(i1+':fl');if(sh)$('capRmGo').click();a.gone=!live(i1)&&!open();
     a.ph=(CAPST.ph[i1+':rm']||[]).length;del(i2+':fl');a.plain=!live(i2)&&!open();
     const s=await capSnap();return a""")
    ok = isinstance(r, dict)
    check(ok and r["asked"] and r["open"] and "2" in r["txt"] and r["focus"],
          f"an item with photos (its own or below it) is not removed before a question; keeping it is the default ({r})")
    check(ok and r["keep"] and r["gone"] and r["ph"] == 2, "keep keeps it; remove removes it and the list of its photos stays in the record")
    check(ok and r["plain"], "an item without photos goes at once, as before")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else "FAILURES: %d" % len(failures), flush=True)
sys.stdout.flush()
os._exit(1 if failures else 0)
