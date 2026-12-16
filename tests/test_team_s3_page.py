r"""S3: the room link's page logic (items 2, 3 and 4 of the S3 work), run in Node with a fake clock, fake sockets and
fake WebRTC - no browser, no network.

  * a member's page (side=m) uses the phone's set of relays, no ntfy, and our own relay only when the direct link
    does not open (and closes it again once the link works); the host's page keeps its larger set;
  * the host's page answers "who" (de-duplicated, 5 a second) and refuses offers beyond 5 a second and 64 open
    connections, and closes the ones that never connect after 20 s;
  * ntfy is a last step: the page opens it only when no relay was up for 60 s.

Run:  engine\bin\python-qgis.bat tests\test_team_s3_page.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from biruni.field_photos import bridge  # noqa: E402
from biruni.team import link  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


node = shutil.which("node") or r"C:\Program Files\nodejs\node.exe"
check(os.path.isfile(node), "node is available")

# a small, known pool: 6 Nostr relays, 4 MQTT brokers, our own relay, ntfy
bridge.RELAYS = bridge.LEGACY_RELAYS = tuple(f"ws://127.0.0.1:{10300 + i}" for i in range(6))
bridge.MQTT = bridge.LEGACY_MQTT = tuple(f"ws://127.0.0.1:{10400 + i}" for i in range(4))
bridge.OWN = "wss://own.test/r/"
bridge.NTFY = "http://ntfy.test/"
page_js = getattr(link, "page_js", lambda: link.PAGE_JS)
key = link.link_key(os.urandom(32))

HARNESS = r"""
const realSetTimeout=setTimeout;
let fakeNow=1000000,nextTid=1;
const timers=new Map();
globalThis.Date=class extends Date{constructor(...a){super(...(a.length?a:[fakeNow]))}static now(){return fakeNow}};
globalThis.setTimeout=(fn,ms)=>{const id=nextTid++;timers.set(id,{fn,at:fakeNow+(ms||0),iv:0});return id};
globalThis.clearTimeout=id=>timers.delete(id);
globalThis.setInterval=(fn,ms)=>{const id=nextTid++;timers.set(id,{fn,at:fakeNow+(ms||0),iv:ms||0});return id};
globalThis.clearInterval=id=>timers.delete(id);
const real=ms=>new Promise(r=>realSetTimeout(r,ms));
async function flush(){await real(40)}
async function advance(ms){
 const end=fakeNow+ms;
 while(true){let pick=null;
  for(const [id,t] of timers)if(t.at<=end&&(!pick||t.at<pick.t.at))pick={id,t};
  if(!pick)break;
  fakeNow=pick.t.at;
  if(pick.t.iv)pick.t.at=fakeNow+pick.t.iv;else timers.delete(pick.id);
  try{pick.t.fn()}catch(e){}
  await flush();}
 fakeNow=end;await flush()}
const sockets=[];
globalThis.WebSocket=class{constructor(url,proto){this.url=url;this.proto=proto;this.readyState=0;this.sent=[];sockets.push(this)}
 send(d){this.sent.push(d)} close(){this.readyState=3;if(this.onclose)this.onclose({})}};
const pcs=[];
globalThis.RTCPeerConnection=class{constructor(){this.closed=false;this.iceGatheringState='complete';this.signalingState='stable';pcs.push(this)}
 async setRemoteDescription(){} async createAnswer(){return {type:'answer',sdp:'v=0 answer'}}
 async setLocalDescription(d){this.localDescription=d||{type:'answer',sdp:'v=0 answer'}}
 close(){this.closed=true} addEventListener(){}};
const LOC=JSON.parse(process.argv[3]);
const location={hostname:'127.0.0.1',href:LOC.href,hash:LOC.hash,pathname:LOC.pathname};
"""

DRIVER = r"""
const SC=process.argv[2];
const out={};
const kinds=()=>{const k={};for(const r of SIG.relays)k[r.kind]=(k[r.kind]||0)+1;return k};
const upAll=()=>{for(const r of SIG.relays)if(r.ws&&r.ws.onopen&&(r.kind==='nostr'||r.kind==='own'))r.ws.onopen()};
const ops=n=>sockets.filter(s=>/\/ws$/.test(s.url)).flatMap(s=>s.sent).filter(d=>d[0]===n);
const events=()=>sockets.filter(s=>s.url.startsWith('ws://127.0.0.1:103')).flatMap(s=>s.sent.map(x=>JSON.parse(x)))
 .filter(m=>m[0]==='EVENT');
async function heard(){const o=[],seen=new Set();for(const m of events()){const x=await unseal(m[1].content);if(x&&!seen.has(x.n)){seen.add(x.n);o.push(x)}}return o}  // one message goes to every relay: counted once
function frame(op,obj){const j=new TextEncoder().encode(JSON.stringify(obj)),b=new Uint8Array(5+j.length);b[0]=op;b.set(j,5);return b.buffer}
(async()=>{
 sock.readyState=1;await sock.onopen();await flush();
 out.kinds0=kinds();out.sock=sockets[0].url;
 if(SC==='side'){
  await advance(9000);out.own9=SIG.relays.some(r=>r.kind==='own');
  await advance(2000);out.own11=SIG.relays.some(r=>r.kind==='own');
 }
 if(SC==='good'){
  peers.set(1,{ch:{readyState:'open'},q:[],busy:false});
  await advance(11000);out.own11=SIG.relays.some(r=>r.kind==='own');
 }
 if(SC==='closes'){
  await advance(11000);out.ownOpen=SIG.relays.some(r=>r.kind==='own');
  peers.set(1,{ch:{readyState:'open'},q:[],busy:false});
  await advance(30000);out.own30=SIG.relays.some(r=>r.kind==='own');
  await advance(40000);out.own70=SIG.relays.some(r=>r.kind==='own');
 }
 if(SC==='ntfy'){
  await advance(50000);out.ntfy50=SIG.relays.some(r=>r.kind==='ntfy');
  await advance(20000);out.ntfy70=SIG.relays.some(r=>r.kind==='ntfy');
 }
 if(SC==='ntfy_cancel'){
  await advance(30000);upAll();SIG.changed();await flush();
  await advance(40000);out.ntfy70=SIG.relays.some(r=>r.kind==='ntfy');
 }
 if(SC==='who'){
  upAll();SIG.changed();await flush();
  for(let i=0;i<40;i++)SIG.on({t:'who',qid:'qid'+String(i).padStart(4,'0')+'abc'},'nostr',null,null);
  await flush();
  out.asked1=ops(5).length;
  SIG.on({t:'who',qid:'qid0000abc'},'nostr',null,null);await flush();
  out.askedSame=ops(5).length;
  await advance(1200);
  for(let i=100;i<110;i++)SIG.on({t:'who',qid:'qid'+i+'abcdef'},'nostr',null,null);
  await flush();out.asked2=ops(5).length;
  // python answers the first one: a "here" goes out on the relays
  const first=JSON.parse(new TextDecoder().decode(ops(5)[0].slice(5)));
  const before=(await heard()).filter(m=>m.t==='here').length;
  await sock.onmessage({data:frame(5,{qid:first.qid,info:{hid:'h1',epoch:1}})});for(let i=0;i<60&&!events().length;i++)await flush();
  const h=(await heard()).filter(m=>m.t==='here');
  out.hereSent=h.length-before;out.hereQid=h.length?h[h.length-1].qid:null;out.hereInfo=h.length?h[h.length-1].info:null;
  // junk: a qid that is not a plain token is never asked about
  const n0=ops(5).length;await advance(1200);
  SIG.on({t:'who',qid:'<script>'},'nostr',null,null);SIG.on({t:'who'},'nostr',null,null);SIG.on({t:'who',qid:'x'},'nostr',null,null);
  await flush();out.junk=ops(5).length-n0;
 }
 if(SC==='offers'){
  const live=()=>pcs.filter(p=>!p.closed).length;
  for(let i=0;i<12;i++)SIG.on({t:'offer',sid:'s'+i,sdp:'v=0 offer'},'nostr',null,null);
  await flush();out.first=pcs.length;
  let maxLive=0;
  for(let round=0;round<20;round++){
   await advance(1100);
   for(let i=0;i<8;i++)SIG.on({t:'offer',sid:'r'+round+'-'+i,sdp:'v=0 offer'},'nostr',null,null);
   await flush();maxLive=Math.max(maxLive,live());
  }
  out.maxLive=maxLive;out.total=pcs.length;
  await advance(21000);out.afterLive=live();
 }
 if(SC==='announce_only'){
  SIG.on({t:'offer',sid:'s1',sdp:'v=0 offer'},'nostr',null,null);await flush();out.pcs=pcs.length;
 }
 console.log(JSON.stringify(out));
 process.exit(0);
})();
"""


def run(scenario, role, side=None, extra=""):
    side = side or role
    hash_ = f"#k={key}&r={role}&p=2&side={side}&nt=0&w=9999{extra}"
    loc = {"href": f"https://127.0.0.1:5555/tok/page{hash_}", "hash": hash_, "pathname": "/tok/page"}
    script = HARNESS + "\n" + bridge._core() + "\n" + page_js() + "\n" + DRIVER
    d = tempfile.mkdtemp(prefix="s3page-")
    p = os.path.join(d, "t.js")
    with open(p, "w", encoding="utf-8") as f:
        f.write(script)
    r = subprocess.run([node, p, scenario, json.dumps(loc)], capture_output=True, text=True, encoding="utf-8",
                       timeout=120)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        print("node said:", r.stdout[-400:], r.stderr[:900])
        return {}


# ---- item 2: a member's page is not a host's ---------------------------------------------------------------------
h = run("side", "h")
check(h.get("kinds0", {}).get("nostr") == 5 and h.get("kinds0", {}).get("mqtt") == 3 and h.get("kinds0", {}).get("own") == 1,
      f"the host's page keeps its set: 5 Nostr, 3 MQTT, our own relay at once ({h.get('kinds0')})")
m = run("side", "m")
k0 = m.get("kinds0", {})
check(k0.get("nostr") == 3 and k0.get("mqtt") == 2, f"a member's page takes the phone's set: 3 Nostr + 2 MQTT ({k0})")
check(not k0.get("own") and m.get("own9") is False, "a member's page does not open our own relay at the start nor before 10 s")
check(m.get("own11") is True, f"... but opens it when the direct link did not open in 10 s ({m.get('own11')})")
check(not k0.get("ntfy") and not h.get("kinds0", {}).get("ntfy"), "the room link's pages do not use ntfy as a relay")
g = run("good", "m")
check(g.get("own11") is False, f"a member whose direct link opened in time never opens our relay ({g.get('own11')})")
c = run("closes", "m")
check(c.get("ownOpen") is True and c.get("own30") is True and c.get("own70") is False,
      f"our relay is closed once the direct link has worked for 60 s ({c})")
check(m.get("sock", "").startswith("ws://127.0.0.1:9999/tok/"), f"the page talks to this computer's plain socket ({m.get('sock')})")

# ---- ntfy as the very last step ---------------------------------------------------------------------------------
n = run("ntfy", "m")
check(n.get("ntfy50") is False and n.get("ntfy70") is True,
      f"ntfy joins only after no relay was up for 60 s ({n.get('ntfy50')}, {n.get('ntfy70')})")
nc = run("ntfy_cancel", "m")
check(nc.get("ntfy70") is False, f"a relay that comes up in time cancels the ntfy step ({nc.get('ntfy70')})")

# ---- item 3 + 4: who / here, de-duplicated and limited -----------------------------------------------------------
w = run("who", "h")
check(w.get("asked1") is not None and w["asked1"] <= 5, f"40 'who' in one second: at most 5 are taken ({w.get('asked1')})")
check(w.get("askedSame") == w.get("asked1"), "the same question twice is taken once")
check(w.get("asked2") is not None and 0 < w["asked2"] - w.get("asked1", 0) <= 5, f"a second later, 5 more are taken ({w.get('asked2')})")
check(w.get("hereSent") == 1 and w.get("hereQid") and w.get("hereInfo", {}).get("hid") == "h1",
      f"the host's answer carries the question's id and the host's own signed info ({w.get('hereSent')})")
check(w.get("junk") == 0, f"a question without a plain id is never taken ({w.get('junk')})")
o = run("offers", "h")
check(o.get("first") is not None and o["first"] <= 5, f"12 offers in one second: at most 5 become connections ({o.get('first')})")
check(o.get("maxLive") is not None and o["maxLive"] <= 64, f"never more than 64 connections at once ({o.get('maxLive')})")
check(o.get("total", 0) >= 60, f"... and it does take offers up to that number ({o.get('total')})")
check(o.get("afterLive") == 0, f"connections that never opened are closed after 20 s ({o.get('afterLive')})")
ao = run("announce_only", "h", extra="&ao=1")
check(ao.get("pcs") == 0, f"an announce-only host (tunnel rooms) takes no offers ({ao.get('pcs')})")

print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
