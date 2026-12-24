"""The phone's position ladder and the computer's relay page (review of 2026-12-24: L06-01, F5, F7, F9, F10), in Node
with a fake clock. Nothing leaves this computer.

Run:  engine\\bin\\python-qgis.bat tests\\test_p7_phone_ladder.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from biruni.field_photos import bridge, ladder_page  # noqa: E402
from biruni.field_photos.ladder import Ladder  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


node = shutil.which("node") or next((p for p in (r"C:\Program Files\nodejs\node.exe",) if os.path.isfile(p)), None)
check(node is not None, "node is available")
work = tempfile.mkdtemp(prefix="biruni-p7lad-")


def run(name, js):
    p = os.path.join(work, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(js)
    r = subprocess.run([node, p], capture_output=True, text=True, encoding="utf-8", timeout=200)
    if r.returncode:
        check(False, f"{name} ran: {r.stderr[-600:]}")
    return {d["tag"]: d for d in (json.loads(x) for x in r.stdout.strip().splitlines() if x.startswith("{"))}


HEAD = r"""
let fakeNow=1800000000000,skew=0,nextTid=1;
const intervals=new Map();
globalThis.Date=class extends Date{constructor(...a){super(...(a.length?a:[fakeNow]))}static now(){return fakeNow}};
globalThis.setInterval=(fn,ms)=>{const id=nextTid++;intervals.set(id,{fn,ms,next:fakeNow+ms});return id};
globalThis.clearInterval=id=>intervals.delete(id);
globalThis.setTimeout=fn=>0;globalThis.clearTimeout=()=>{};
const NOW=()=>fakeNow+skew;
let up={},sent=[],drive=0,toasts=[],store={},els={};
const ROOM='room1',DEVID='device_123456',GPSMODE=true,GDRIVE=true,TUNH='',T={},ID={pin:null},BK={topic:'t'};
const DRV={until:0,go:()=>true,ok:()=>false,fails:0};
const BR={batchMs:10000,primaryTtl:90000};
const $=id=>els[id]||(els[id]={textContent:'',classList:{add(){els[id].hidden=true},remove(){els[id].hidden=false}}});
const kept=k=>store[k]||null,keep=(k,v)=>{store[k]=v},offline=()=>{},toast=m=>toasts.push(m);
let _rid=0;const rid=()=>'r'+(++_rid);
const seal=async o=>JSON.stringify(o),unseal=async s=>JSON.parse(s);
const IDOK=async()=>true,lineOpen=()=>!!up.direct;
const lineText=s=>{sent.push({t:fakeNow,kind:'direct',env:JSON.parse(JSON.parse(s).s)})};
const SIG={relays:[],kinds:()=>({mqtt:up.mqtt?1:0,nostr:up.nostr?1:0,ntfy:up.ntfy?1:0,own:up.own?1:0}),
 sendRaw:(s,kind)=>{sent.push({t:fakeNow,kind,env:JSON.parse(s)});return true}};
""" + ladder_page.LADDER_JS + r"""
async function flush(){for(let i=0;i<20;i++)await Promise.resolve()}
function reset(){sent=[];up={};toasts=[];
 LAD._items=[];LAD._pushes=0;LAD._waitSince=0;LAD._lastProbe=0;LAD._lastRelayProbe=fakeNow;LAD._lastDriveClean=0;
 LAD.seq=0;LAD.upto=0;LAD.cap=true;LAD._ticking=false;LAD._startedAt=fakeNow;LAD.teamN=0;LAD.bundled=false;LAD.lost=0;
 LAD._driveSend=async()=>{drive++};drive=0;DRV.until=0;
 for(const c of LAD.channels){c.okAt=0;c.fails=0;c.unacked=0;c.waitMs=0;c.until=0;c.lastSent=-1}}
async function answer(s,extra){if(s._a)return;s._a=1;
 await LAD.onAck(Object.assign({d:DEVID,e:LAD.epoch,upto:s.env.b[s.env.b.length-1][0]},extra||{}),s.kind);await flush()}
const pt=()=>({lat:24.7,lon:46.6,acc:5,t:fakeNow});
"""

# ---- L06-01: a wrong phone clock changes nothing in the ladder's timing ---------------------------------------------
L06 = HEAD + r"""
(async()=>{
 await LAD.init();await flush();
 for(const off of [0,-120000,3600000]){
  /* a line that answers: 120 positions, one a second */
  reset();skew=off;up={direct:1,nostr:1,ntfy:1};
  for(let s=0;s<120;s++){fakeNow+=1000;await LAD.push(pt());await flush();
   for(const x of sent)if(x.kind==='direct')await answer(x)}
  const n=k=>sent.filter(x=>x.kind===k).length;
  console.log(JSON.stringify({tag:'ok'+off,direct:n('direct'),nostr:n('nostr'),ntfy:n('ntfy'),drive,
   primary:(LAD.primary()||{}).id||null,ts:sent.length&&sent[0].env.ts-sent[0].t}));
  /* the line is down: when is Drive first tried */
  reset();up={};const t0=fakeNow;let first=0;
  for(let s=0;s<60&&!first;s++){fakeNow+=1000;await LAD.push(pt());await flush();if(drive)first=(fakeNow-t0)/1000}
  console.log(JSON.stringify({tag:'down'+off,first}));
 }
})();
"""
out = run("l06.js", L06)
for off, what in ((0, "right clock"), (-120000, "2 min behind"), (3600000, "1 h ahead")):
    a, b = out.get(f"ok{off}", {}), out.get(f"down{off}", {})
    check(a.get("drive") == 0 and a.get("nostr", 99) <= 3 and a.get("primary") == "direct",
          f"L06-01 {what}: an answering line stays the only one used ({a})")
    check(10 <= b.get("first", 0) <= 20, f"L06-01 {what}: Drive is first tried after 15 s ({b.get('first')})")
    check(a.get("ts") == off, f"L06-01 {what}: the envelope's time is still the corrected one ({a.get('ts')})")

# ---- F5: on our own relay a team sends by its size; the computer bundles its answers --------------------------------
F5 = HEAD + r"""
(async()=>{
 await LAD.init();await flush();
 const own=LAD.channels.find(c=>c.id==='own');
 for(const [tag,n,extra] of [['old',0,{}],['one',1,{tn:1,lk:1}],['fifty',50,{tn:50,lk:1}]]){
  reset();up={own:1};own.okAt=fakeNow;const t0=fakeNow;let waiting=[],stalled=0;
  if(n){LAD.teamN=n;LAD.bundled=true}
  for(let s=1;s<=600;s++){fakeNow=t0+s*1000;if(s%5===0){await LAD.push(pt());await flush()}else{await LAD.tick();await flush()}
   if(!n)for(const x of sent)await answer(x,extra);                    /* an old office: each at once */
   else if(s%30===0){const x=sent.filter(y=>!y._a);if(x.length){const l=x[x.length-1];x.forEach(y=>y._a=1);l._a=0;
     await answer(l,extra)}}                                             /* a new office: the newest, every 30 s */
  }
  console.log(JSON.stringify({tag,sends:sent.filter(x=>x.kind==='own').length,drive,backlog:LAD.backlog,
   teamN:LAD.teamN,bundled:LAD.bundled}));
 }
})();
"""
out = run("f5.js", F5)
check(55 <= out.get("old", {}).get("sends", 0) <= 62, f"an office that tells no team size: every 10 s as before ({out.get('old')})")
check(20 <= out.get("one", {}).get("sends", 0) <= 27 and out.get("one", {}).get("drive") == 0,
      f"one phone: every 24 s, and 30 s answers do not start the other routes ({out.get('one')})")
check(10 <= out.get("fifty", {}).get("sends", 0) <= 13 and out.get("fifty", {}).get("drive") == 0
      and out.get("fifty", {}).get("backlog", 99) <= 30, f"fifty phones: every 50 s ({out.get('fifty')})")

# the hub with its deployed limits, and the computer's side of the relay: phones at the new pace, answers bundled
recv = bridge.RECV_JS
start, stop = recv.find("const LACKS="), recv.find("setInterval(sendLacks")
check(0 < start < stop, "the computer's page bundles its answers")
hub = os.path.join(ROOT, "relay", "hub.js").replace("\\", "/")
onrelay = recv[recv.find("const LACKS="):recv.find(" if(o.t==='offer')return onOffer(o);")]
HUB = r"""
(async()=>{
const {Hub}=await import('file:///""" + hub + r"""');
const topic='biruni'+'a'.repeat(40),frame='A'.repeat(900);
for(const phones of [1,2,3,5,8,15,23,50,63]){
 const h=new Hub({roomPerHour:600,dayBudget:1600000}),gap=Math.max(24,Math.min(60,phones));
 let t=Date.UTC(2026,11,24,6),bad='';
 h.join('pc',topic,t,'1.1.1.1');
 for(let i=0;i<phones;i++)h.join('p'+i,topic,t,'2.2.'+(i>>8)+'.'+(i%256));
 for(let s=0;s<8*3600&&!bad;s++){
  for(let i=0;i<phones;i++){if((s+Math.floor(i*gap/phones))%gap)continue;
   const r=h.message('p'+i,frame,t+s*1000+i*10);if(r.close){bad='phone '+r.close+' at '+s;break}}
  if(s%30===0&&!bad){const r=h.message('pc',frame,t+s*1000+900);if(r.close)bad='pc '+r.close+' at '+s}
 }
 console.log(JSON.stringify({tag:'hub'+phones,bad}));
}
/* the computer's page itself */
const sentK=[],all=[];globalThis.setInterval=()=>0;
const rid=()=>'x'+Math.random(),NOW=()=>Date.now(),BR={};
const seal=async o=>JSON.stringify(o),unseal=async s=>JSON.parse(s);
const SIG={seen:new Set(),sendRaw:async(s,k)=>{sentK.push([k,s]);return true},sendOn:async(r,s)=>{sentK.push(['on',s]);return true},
 sendAll:async s=>{all.push(s)}};
let n=0;globalThis.fetch=async(u,o)=>({status:200,text:async()=>o.body});
""" + onrelay + r"""}
const env=d=>({t:'lpos',d,e:'e1',lo:1}),ack=(d,upto,lk)=>JSON.stringify({t:'lack',d,e:'e1',upto,lk});
for(let i=1;i<=40;i++)for(const d of ['dev_a','dev_b'])await onRelay(env(d),'own',ack(d,i,1),{});
const before=sentK.length;
await sendLacks();
const b=sentK.length?JSON.parse(sentK[sentK.length-1][1]):{};
console.log(JSON.stringify({tag:'bundle',before,frames:sentK.length,t:b.t,
 upto:(b.s||[]).map(x=>JSON.parse(x).upto),all:all.length}));
sentK.length=0;
await onRelay(env('dev_old'),'own',ack('dev_old',3),{});          /* a phone that does not read bundles */
await onRelay(env('dev_c'),'mqtt',ack('dev_c',3,1),{});           /* a relay with no such limit */
console.log(JSON.stringify({tag:'direct',frames:sentK.length}));
})();
"""
out = run("hub.mjs.js", HUB)
for phones in (1, 2, 3, 5, 8, 15, 23, 50, 63):
    r = out.get(f"hub{phones}", {})
    check(r.get("bad") == "", f"F5 {phones} phone(s) for 8 h on the own relay: nobody is closed ({r.get('bad')})")
b = out.get("bundle", {})
check(b.get("before") == 0 and b.get("frames") == 1 and b.get("t") == "lacks" and b.get("upto") == [40, 40]
      and b.get("all") == 0, f"80 answers leave as one frame with the newest of each phone ({b})")
check(out.get("direct", {}).get("frames") == 2, f"an old phone, and another relay, are answered at once ({out.get('direct')})")
check('o.t===\'lacks\'' in bridge.CORE_JS + bridge.phone_page({"en": {}}), "the phone reads a bundle")

# the computer says the team's size, and that it bundles only to a phone that asked
lad = Ladder(bridge.new_key())


def take(dev, lk):
    import time

    now = int(time.time() * 1000)
    env = {"t": "lpos", "v": 1, "d": dev, "e": "e1", "lo": 1, "bl": 1, "n": "n1", "ts": now,
           "b": [[1, {"id": dev, "lat": 24.7, "lon": 46.6, "acc": 5, "t": now}]]}
    if lk:
        env["lk"] = 1
    _pos, sealed = lad.take(lad.seal(env), "own", lambda p: p, lambda p: p)
    return lad.open(sealed)


a1, a2 = take("device_00000001", False), take("device_00000002", True)
check("tn" not in a1 and "lk" not in a1 and a2.get("tn") == 2 and a2.get("lk") == 1,
      f"a new phone's ack has tn and lk, an old one's is as before ({a1.get('tn')}, {a2.get('tn')})")

# ---- F7, F9, F10: nothing leaves the phone, or waits on it, without a word -----------------------------------------
F7 = HEAD + r"""
(async()=>{
 await LAD.init();await flush();
 reset();
 const old=fakeNow-11*86400000;
 LAD._items=[{q:1,t:old,p:{}},{q:2,t:old,p:{}},{q:3,t:old,p:{},dv:true},{q:4,t:fakeNow,p:{}}];
 await LAD._prune();LAD.drawPill();
 console.log(JSON.stringify({tag:'f7',lost:LAD.lost,left:LAD.backlog,kept:store['biruni-lad-lost-room1'],toast:toasts.join('|')}));
 LAD._items=[];LAD.drawPill();
 console.log(JSON.stringify({tag:'f7b',pill:$('waitPill').textContent,hidden:!!$('waitPill').hidden}));
 reset();LAD._items=[{q:1,t:fakeNow,p:{},dv:true}];LAD.drawPill();const a=$('waitPill').textContent;
 LAD._items.push({q:2,t:fakeNow,p:{}});LAD.drawPill();
 console.log(JSON.stringify({tag:'f9',a,b:$('waitPill').textContent}));
 LAD.db={transaction:()=>{const t={objectStore:()=>({getAllKeys:()=>{const q={result:['room1:000000001','other:000000001','other:000000002']};
   Promise.resolve().then(()=>t.oncomplete&&t.oncomplete());return q}})};return t}};
 console.log(JSON.stringify({tag:'f10',n:await LAD.others()}));
})();
"""
out = run("f7.js", F7)
f7 = out.get("f7", {})
check(f7.get("lost") == 2 and f7.get("left") == 1 and f7.get("kept") == "2" and "2 old positions" in f7.get("toast", ""),
      f"F7: positions dropped after ten days are counted and said ({f7})")
check("2 old positions" in out.get("f7b", {}).get("pill", "") and not out["f7b"]["hidden"], "F7: and stay said")
f9 = out.get("f9", {})
check("Google Drive" in f9.get("a", "") and "Google Drive" not in f9.get("b", ""),
      f"F9: positions only in Drive are said to be unconfirmed ({f9})")
check(out.get("f10", {}).get("n") == 2, f"F10: positions of another office link are counted ({out.get('f10')})")

shutil.rmtree(work, ignore_errors=True)
print(f"\n{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
