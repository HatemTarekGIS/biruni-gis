"""The share server: HTTPS on 127.0.0.1 only, for the hidden host page of this PC.

The hidden page (bridge_host.py, a Chromium page in its own process) meets the viewers
through the Biruni bridge (field_photos/bridge.py) and passes their requests in here: the
map as an image for a view, the features under a tap, the map's title and layers. Who may
ask at all is decided by the gate (gate.py): every question names the viewer it comes from. This
server never draws: each request becomes a Job on self.jobs and the map service (share.py)
answers it in Biruni's main thread, where QGIS draws. A random token in every address and
the 127.0.0.1-only binding keep everyone else out.
"""
import json
import math
import queue
import secrets
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit

from ..local_server import ExclusiveServer
from .gate import MAX_IN, Gate

SHARE_PORT = 10113
MAX_SIDE = 1600        # the longest side of a map image, in pixels
WAITING = {"render": 8, "identify": 4, "info": 8}  # questions of a kind waiting for the map at once; more get "busy"
MAX_VIEWERS = MAX_IN   # who watches at once
MAX_EVENTS = 200       # what the page reported and nobody read yet
WORLD = 20037508.342789244 * 2


class Job:
    """A request for Biruni's main thread; the server thread waits for finish()."""

    def __init__(self, kind, args, vid=None):
        self.kind = kind
        self.vid = vid
        self.args = args
        self.done = threading.Event()
        self.cancelled = False
        self.result = (503, b"", "application/json", {})

    def finish(self, status, body=b"", ctype="application/json", headers=None):
        self.result = (status, body, ctype, headers or {})
        self.done.set()


def _float(q, name, lo, hi):
    try:
        v = float(q.get(name, [""])[0])
    except ValueError:
        return None
    return v if math.isfinite(v) and lo <= v <= hi else None


def render_args(q):
    """The view asked for, checked: extent in EPSG:3857, size in CSS pixels, pixel ratio."""
    x0, y0 = _float(q, "x0", -WORLD, WORLD), _float(q, "y0", -WORLD, WORLD)
    x1, y1 = _float(q, "x1", -WORLD, WORLD), _float(q, "y1", -WORLD, WORLD)
    w, h, d = _float(q, "w", 8, 4000), _float(q, "h", 8, 4000), _float(q, "d", 0.25, 3)
    if None in (x0, y0, x1, y1, w, h, d) or x1 <= x0 or y1 <= y0:
        return None
    w, h = int(w), int(h)
    pw, ph = round(w * d), round(h * d)
    if pw > MAX_SIDE or ph > MAX_SIDE or pw < 8 or ph < 8:
        return None
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "w": w, "h": h, "d": d, "pw": pw, "ph": ph}


def identify_args(q):
    """A tap: the point, how far around it counts (metres), and the viewer's scale (metres per CSS pixel; a page from
    before 0.3.18 does not say it, and always asks for 12 pixels)."""
    x, y, r = _float(q, "x", -WORLD, WORLD), _float(q, "y", -WORLD, WORLD), _float(q, "r", 0, 2e6)
    if None in (x, y, r):
        return None
    s = _float(q, "s", 1e-4, 2e5) if "s" in q else max(r / 12, 1e-4)
    return None if s is None or r > 32 * s else {"x": x, "y": y, "r": r, "s": s}


class ShareServer:
    """Events for the GUI go to self.events: ("host", dict) from the hidden page
    (relays, viewer, full, p2pfail, bye). Map requests go to self.jobs."""

    def __init__(self, cert_folder, port=SHARE_PORT, gate=None, seconds=None):
        from ..gps.browser import ensure_certificate

        self._cond = threading.Condition()
        self.token = secrets.token_urlsafe(12)
        self.events = queue.Queue(MAX_EVENTS)
        self.gate = gate or Gate()
        self.gate.changed = self.wake
        self.set_lifetime(seconds)
        self.jobs = queue.Queue()
        self.version = 0
        self.stopping = False
        self.why = "stopped"
        self._waiting = {}
        self._lock = threading.Lock()
        self.cert, self.key = ensure_certificate(cert_folder, ["127.0.0.1"])
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_a):
                pass

            def _route(self):
                parts = urlsplit(self.path)
                bits = parts.path.strip("/").split("/")
                if (self.client_address[0] != "127.0.0.1" or not bits
                        or not secrets.compare_digest(bits[0], server.token)):
                    return None, parts
                return "/".join(bits[1:]), parts

            def _send(self, code, body=b"", ctype="application/json", headers=None):
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    for k, v in (headers or {}).items():
                        self.send_header(k, v)
                    self.end_headers()
                    if body:
                        self.wfile.write(body)
                except OSError:  # the host page went away (sharing stopped) - nobody to answer
                    self.close_connection = True

            def do_GET(self):  # noqa: N802
                route, parts = self._route()
                q = parse_qs(parts.query)
                if route is None:
                    self._send(404)
                elif route == "host":
                    self._send(200, host_page(), "text/html; charset=utf-8")
                elif route == "info":
                    self._send(*server.ask("info", {}, 10, q.get("v", [""])[0]))
                elif route == "identify":
                    a = identify_args(q)
                    self._send(*server.ask("identify", a, 10, q.get("v", [""])[0])) if a else self._send(400)
                elif route == "render":
                    a = render_args(q)
                    self._send(*server.ask("render", a, 60, q.get("v", [""])[0])) if a else self._send(400)
                else:
                    self._send(404)

            def do_POST(self):  # noqa: N802
                route, _parts = self._route()
                try:
                    n = max(0, min(int(self.headers.get("Content-Length") or 0), 8192))
                    ev = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    ev = None
                if not isinstance(ev, dict):
                    self._send(400)
                    return
                out = server.told(route, ev)
                self._send(404) if out is None else self._send(200, json.dumps(out).encode())

        try:
            self.httpd = ExclusiveServer(("127.0.0.1", port), Handler)
        except OSError:   # another program has the port: any free one will do, only this PC's hidden page uses it
            self.httpd = ExclusiveServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.httpd.daemon_threads = True
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.cert, self.key)
        self.httpd.socket = ctx.wrap_socket(self.httpd.socket, server_side=True)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def url(self):
        return f"https://127.0.0.1:{self.port}/{self.token}/"

    # ---- what the host page says -------------------------------------------------------
    def told(self, route, ev):
        """The answer to a message of the host page, None for an unknown one."""
        vid = str(ev.get("vid") or "")[:40]
        if route == "event":
            if isinstance(ev.get("type"), str):
                if ev["type"] == "started":
                    self.gate.reset_links()
                self.report(ev)
            return {"ok": True}
        if route == "changes":
            live = ev.get("live")
            return self.wait_change(ev.get("v"), ev.get("g"), live if isinstance(live, list) else [])
        if route == "left":
            self.gate.left(vid)
            return {"ok": True}
        if route == "name":
            self.gate.set_name(vid, ev.get("name"))
            return {"ok": True}
        if route == "code":
            return self.gate.try_code(vid, ev.get("c") or "")
        if route == "join" and vid:
            if self.over():
                return {"s": "no", "why": "expired"}
            r = self.gate.join(vid, ev.get("did"), ev.get("ua"), ev.get("name"), ev.get("pass"),
                               2 if ev.get("pv") == 2 else 0)
            if r["s"] == "in":
                self.report({"type": "viewer"})
            return r
        return None

    def report(self, ev):
        try:
            self.events.put_nowait(("host", ev))
        except queue.Full:
            pass

    # ---- how long the link works ---------------------------------------------------------
    def set_lifetime(self, seconds):
        """None: until sharing stops. Two clocks: one that cannot be set back, one that goes on while the PC sleeps."""
        self.ends = (time.monotonic() + seconds, time.time() + seconds) if seconds else None
        self.wake()

    def over(self):
        return self.ends is not None and (time.monotonic() >= self.ends[0] or time.time() >= self.ends[1])

    # ---- requests for the main thread ------------------------------------------------
    def ask(self, kind, args, timeout, vid=""):
        """(status, body, type, headers) of a Job answered by the map service; nothing for a viewer that was not let
        in, or after the link's time."""
        st = 403 if self.over() else self.gate.take(vid, kind)
        if st != 200:
            return st, b"", "application/json", {}
        with self._lock:
            if self.stopping or self._waiting.get(kind, 0) >= WAITING[kind]:
                return 503, b'{"busy":true}', "application/json", {}
            self._waiting[kind] = self._waiting.get(kind, 0) + 1
        try:
            job = Job(kind, args, vid)
            self.jobs.put(job)
            if not job.done.wait(timeout):
                job.cancelled = True
                return 504, b"", "application/json", {}
            return job.result
        finally:
            with self._lock:
                self._waiting[kind] -= 1

    # ---- "the map changed" and "sharing stops", for the host page's long poll ----------
    def bump(self):
        with self._cond:
            self.version += 1
            self._cond.notify_all()

    def wake(self):
        with self._cond:
            self._cond.notify_all()

    def wait_change(self, seen, gate_seen=None, live=(), timeout=20):
        self.gate.sync(set(map(str, live[:100])), self.gate.clock() - 5)   # one that joins right now is kept
        ends = self.ends
        if ends is not None:
            timeout = max(0.05, min(timeout, ends[0] - time.monotonic(), ends[1] - time.time()))
        with self._cond:
            self._cond.wait_for(lambda: self.stopping or self.version != seen or self.gate.version != gate_seen
                                or self.ends is not ends, timeout)
        self.gate.snapshot()   # requests that waited too long end here too
        if self.over() and not self.stopping:
            self.announce_stop("expired")
        return {"v": self.version, "g": self.gate.version, "stop": self.stopping, "why": self.why,
                "set": self.gate.states()}

    def announce_stop(self, why="stopped"):
        with self._cond:
            if not self.stopping:
                self.why = why
            self.stopping = True
            self._cond.notify_all()

    def stop(self):
        self.announce_stop()
        while not self.jobs.empty():  # nobody draws any more
            try:
                self.jobs.get_nowait().finish(503)
            except queue.Empty:
                break
        self.httpd.shutdown()
        self.httpd.server_close()


# ---- the hidden host page: answers viewers and passes their requests to the server ----------
HOST_JS = r"""
const HP=new URLSearchParams(location.hash.slice(1)),peers=new Map(),viewers=new Set(),
 MAXV=__MAXV__,MAXPEND=8,MAXALL=MAXV+16;
function post(path,o){return fetch(path,{method:'POST',body:JSON.stringify(o)})}
function tell(ev){return post('event',ev).catch(()=>{})}
function put(ch,o){try{if(ch.readyState==='open')ch.send(JSON.stringify(o))}catch(e){}}
/* ---- offers: at most one a second is answered (five at once), and few may be half open: whoever has the link
   cannot fill the places with links that never open, nor make this PC spam the relays ---- */
let room=5,roomAt=Date.now();
function allow(){const n=Date.now();room=Math.min(5,room+(n-roomAt)/1000);roomAt=n;if(room<1)return false;room--;return true}
async function onOffer(o){if(o.t!=='offer'||typeof o.sid!=='string'||!/^[\w-]{6,24}$/.test(o.sid)||peers.has(o.sid)||
  typeof o.sdp!=='string'||o.sdp.length>20000)return;
 let half=0;for(const p of peers.values())if(!p.open)half++;
 if(half>=MAXPEND||!allow())return;
 if([...viewers].filter(v=>v.st==='in').length>=MAXV||viewers.size>=MAXALL){tell({type:'full'});
  const g=await IDSIGN('BLSF1|'+o.sid);SIG.send({t:'full',sid:o.sid,ip:g&&g.pub,is:g&&g.sig},true);return}
 const pc=new RTCPeerConnection({iceServers:BR.ice}),peer={pc:pc,open:false};peers.set(o.sid,peer);
 const end=()=>{if(peers.get(o.sid)===peer)peers.delete(o.sid);try{pc.close()}catch(e){}};
 pc.ondatachannel=e=>{if(peer.ch)return;peer.ch=e.channel;serve(e.channel,peer,end)};
 pc.oniceconnectionstatechange=()=>{const s=pc.iceConnectionState;if(s==='failed'){tell({type:'p2pfail'});end()}
  else if(s==='closed')end()};
 setTimeout(()=>{if(!peer.open)end()},30000);   /* no "hi" by then: the place is free again */
 try{await pc.setRemoteDescription({type:'offer',sdp:o.sdp});await pc.setLocalDescription(await pc.createAnswer());
  await gathered(pc,3000);await SIG.send({t:'answer',sid:o.sid,sdp:pc.localDescription.sdp},!!o.z)}catch(e){end()}}
const cut=(x,n)=>typeof x==='string'?x.slice(0,n):'';
function serve(ch,peer,end){ch.binaryType='arraybuffer';
 const v={ch:ch,vid:rid(),st:'',sent:'',pv:0,busy:false,next:null,last:0,slot:{},n:0,at:Date.now(),bad:0,
  close:()=>setTimeout(()=>{try{ch.close()}catch(e){}end()},500)};
 ch.onclose=()=>{if(viewers.delete(v))post('left',{vid:v.vid}).catch(()=>{});end()};
 ch.onmessage=async e=>{const now=Date.now();if(now-v.at>5000){v.at=now;v.n=0}
  if(typeof e.data!=='string'||e.data.length>4096||++v.n>80){v.n=0;if(++v.bad>=3){try{ch.close()}catch(x){}end()}return}
  let m;try{m=JSON.parse(e.data)}catch(x){return}
  if(!m||typeof m!=='object')return;
  if(m.t==='hi'){if(peer.open)return;peer.open=true;v.pv=m.pv===2?2:0;viewers.add(v);
   try{apply(v,await (await post('join',{vid:v.vid,did:cut(m.did,40),ua:cut(m.ua,160),name:cut(m.name,60),
     pass:cut(m.pass,40),pv:v.pv})).json())}catch(x){try{ch.close()}catch(y){}end()}}
  else if(!peer.open)return;
  else if(m.t==='code'){if(v.trying)return;v.trying=true;
   try{apply(v,await (await post('code',{vid:v.vid,c:cut(m.c,40)})).json(),true)}catch(x){}v.trying=false}
  else if(m.t==='name')post('name',{vid:v.vid,name:cut(m.name,60)}).catch(()=>{});
  else if(v.st!=='in')return;
  else if(m.t==='info')slot(v,'info',{},m.id,'info',900);
  else if(m.t==='identify'){const q={x:m.x,y:m.y,r:m.r};if(m.s!=null)q.s=m.s;slot(v,'identify',q,m.id,'ident',450)}
  else if(m.t==='render'){v.next=m;pump(v)}}}
/* what this PC decided about a viewer. Pages from before the gate know neither "gate" nor its states: they are told
   with the messages they have ("changed" makes them ask again, "bye" makes them stop) */
function apply(v,r,always){const j=JSON.stringify(r);if(!always&&j===v.sent)return;const was=v.st;v.sent=j;v.st=r.s;
 put(v.ch,Object.assign({t:'gate'},r));
 if(r.s==='in'&&was!=='in'&&v.pv<2)put(v.ch,{t:'changed',v:0});
 if(r.s==='no'||r.s==='full'){if(v.pv<2)put(v.ch,{t:'bye'});v.close()}}
/* one question of a kind at a time, the newest only, not faster than the PC allows */
async function slot(v,path,q,id,t,gap){const s=v.slot[t]||(v.slot[t]={busy:false,next:null,last:0});s.next=[q,id];
 if(s.busy)return;s.busy=true;
 while(s.next){const w=s.last+gap-Date.now();if(w>0)await sleep(w);const [a,i]=s.next;s.next=null;s.last=Date.now();
  let data=null,st=503;
  try{const r=await fetch(path+'?'+new URLSearchParams(Object.assign({v:v.vid},a)),{cache:'no-store'});
   st=r.status;if(r.ok)data=await r.json()}catch(e){}
  put(v.ch,{t:t,id:i,status:st,data:data})}
 s.busy=false}
/* one image at a time per viewer, the newest view only, at most about seven a second */
async function pump(v){if(v.busy||!v.next)return;v.busy=true;
 try{const w=v.last+150-Date.now();if(w>0)await sleep(w);const m=v.next;v.next=null;v.last=Date.now();
  const q=new URLSearchParams({v:v.vid,x0:m.x0,y0:m.y0,x1:m.x1,y1:m.y1,w:m.w,h:m.h,d:m.d});let r=null;
  try{r=await fetch('render?'+q,{cache:'no-store'})}catch(e){}
  if(!r||!r.ok)put(v.ch,{t:'img',id:m.id,status:r?(r.status===429?503:r.status):503});
  else await sendImage(v.ch,m.id,new Uint8Array(await r.arrayBuffer()),r.headers.get('Content-Type')||'image/png',
   r.headers.get('X-Extent'))}catch(e){}
 v.busy=false;if(v.next)pump(v)}
async function sendImage(ch,id,buf,type,ext){if(ch.readyState!=='open')return;
 put(ch,{t:'img',id:id,status:200,size:buf.length,type:type,ext:ext?ext.split(',').map(Number):null});
 for(let o=0;o<buf.length;o+=16384){while(ch.bufferedAmount>1048576){if(ch.readyState!=='open')return;await sleep(20)}
  ch.send(buf.slice(o,o+16384))}
 put(ch,{t:'end',id:id})}
/* the server answers when the map changed, when somebody was let in or turned away, or when sharing stops */
async function watch(){let v=-1,g=-1;for(;;){let j=null;
 try{j=await (await post('changes',{v:v,g:g,live:[...viewers].map(x=>x.vid)})).json()}catch(e){await sleep(1000);continue}
 if(j.stop){for(const x of viewers)put(x.ch,{t:'bye',why:j.why});await sleep(300);await tell({type:'bye'});return}
 for(const x of [...viewers])if(j.set&&j.set[x.vid])apply(x,j.set[x.vid]);
 if(v>=0&&j.v!==v)for(const x of viewers)if(x.st==='in')put(x.ch,{t:'changed',v:j.v});v=j.v;g=j.g}}
(async()=>{await tell({type:'started'});await bridgeKey(HP.get('k')||'');
 SIG.start(onOffer,n=>tell({type:'relays',up:n,of:SIG.relays.length}));watch()})();
"""


def host_page():
    from ..field_photos.bridge import _core

    return ("<!doctype html><html><head><meta charset='utf-8'><title>Biruni live map</title></head><body><script>"
            + _core() + HOST_JS.replace("__MAXV__", str(MAX_VIEWERS)) + "</script></body></html>").encode("utf-8")
