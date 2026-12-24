"""A room reached from outside its network without a tunnel: a direct link between the computers (WebRTC), the
way the phones reach the computer over the Biruni bridge (field_photos/bridge.py) - nothing to download, no
account, no server of ours.

Each computer runs a hidden Chromium page (bridge_host.py) that only carries bytes: between the WebRTC channels and
one local connection (a WebSocket) to this module. The pages meet through the public relays with a meeting name
made from the room key, and the relays see only that name and sealed bytes.

  * The host's page answers every member that asks; each request a member sends comes out here and goes to the
    room's own server on this computer (hub.py) - unchanged, sealed with the room key as always.
  * A member's room client is given an address on this computer (``member_address``): its requests go over the
    link to the host and the answers come back. The room's code needs no change - an address "link:" is all.

Finding the host needs no third party either: a member's page asks "who holds this room?" over the same relays
(``find_hosts``) and the host's page answers with the host's signed announcement (the one a LAN answer carries,
wire.sign_announce), which the member checks against the room's roster as it checks any other announcement.

The page is served over https on 127.0.0.1 with this computer's own self-signed certificate (as the photo bridge
does): our own relay (relay/worker.js) takes pages of that origin only. The page's own plain socket to this module
(ws://127.0.0.1) stays plain: a page of this origin may reach a loopback address, and no certificate is needed.

The PC identity of the bridge (signed answers, the pin &i= in a phone's link; field_photos/bridge.py) is not used
here: the link key comes from the room key, which only members hold, and every request is sealed with the room key
as before - a stranger cannot answer in the host's place, and a member already reaches the room.

The side of the page: the host's page is the host side of the relays (5 Nostr + 3 MQTT and our own relay at
once); a member's page (&side=m) is a phone's: 3 Nostr + 2 MQTT, our own relay only when the direct link did not
open in 10 s, and closed again once the link has worked for a minute. Neither uses ntfy as a relay unless no relay
was up for a minute (the last step).

Python does the work, the page only carries: a page's own requests would be held to six at a time (a browser's
limit for one server), and every member keeps one open while it waits for news.

The messages on a channel: b"H" + id (4 bytes) + JSON (path or status, size), b"D" + id + a piece (60 KB at most),
b"E" + id. Between the page and this module: 1 byte (what it is) + number (4) + data. From the page: 1 data of a
channel, 2 channel opened, 3 channel closed, 4 state (JSON), 5 a "who" was heard (host: {qid}), 6 a "here" was heard
(member: {qid, info}). To the page: 1 data for a channel, 5 the host's answer ({qid, info}), 6 ask "who" ({t, qid}).

Limits (the room may be reached by anyone who holds its code): 64 connections at once, 5 offers a second, a
connection that has not opened in 20 s is closed; "who" is answered once per question and 5 a second; a peer may
have 4 unfinished messages and 96 MB of them (256 MB for all), and 32 requests at once in a bounded pool of 256 threads.
"""
import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import ssl
import struct
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ..secure import crypto

PIECE = 60000             # bytes a channel message carries (Chromium takes up to 256 KB)
PATH_RE = re.compile(r"^[a-z_]{1,24}$")
QID_RE = re.compile(r"^[A-Za-z0-9_-]{6,40}$")
WAIT_OPEN_S = 25          # a member's request waits this long for the link to open
ANSWER_S = 150            # … and this long for the host's answer
MAX_PCS = 64              # connections at once on a host's page
MAX_OFFERS_S = 5          # offers a host's page takes a second
UNCONNECTED_S = 20        # a connection that has not opened by then is closed
NTFY_LAST_S = 60          # ntfy opens in a page only when no relay was up for this long
MAX_WHO_S = 5             # "who" a host's page passes on (and answers) a second
MAX_MESSAGE = 80 * 2**20  # the biggest message a peer may announce
MAX_PENDING_MSGS = 4      # unfinished messages of one peer
MAX_PENDING_BYTES = 96 * 2**20    # ... and what they announced, together
MAX_PENDING_TOTAL = 256 * 2**20   # ... and for all peers together
MAX_INFLIGHT = 32         # requests of one peer being answered at once (more are refused with 429)
MAX_WORKERS = 256         # the pool that answers them all: threads are never more than this
SCOUT_IDLE_S = 600        # a page only used to look for a host is closed when it is not asked again
_MEMBERS = {}             # link key -> MemberLink (one per room on this computer)
_LOCK = threading.Lock()
_CERT_LOCK = threading.Lock()


def link_key(room_key):
    """The bridge key of a room's link (a different meeting name than the room's other uses)."""
    raw = crypto.hkdf(bytes(room_key), b"biruni-team", b"link-1")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


PAGE_JS = r"""
/* Biruni room link: carries bytes between the WebRTC channels and this computer's room (team/link.py) */
const HP=new URLSearchParams(location.hash.slice(1)),ROLE=HP.get('r'),AONLY=HP.get('ao')==='1';
const MAX_PCS=__MAX_PCS__,MAX_OFFERS_S=__MAX_OFFERS_S__,UNCONNECTED_MS=__UNCONNECTED_S__*1000,NTFY_LAST_MS=__NTFY_LAST_S__*1000,MAX_WHO_S=__MAX_WHO_S__;
const sock=new WebSocket('ws://127.0.0.1:'+HP.get('w')+'/'+location.pathname.split('/')[1]+'/ws');sock.binaryType='arraybuffer';
const peers=new Map(),conns=new Set(),opened=new Set();let nextPeer=1,pc=null,sid=null,linking=false,backoff=3000,retry=null;
let offerAt=[],dropped=0;
function up(t,p,data){const h=new Uint8Array(5);h[0]=t;new DataView(h.buffer).setUint32(1,p);
 if(sock.readyState===1)sock.send(data?cat(h,data):h)}
function state(o){up(4,0,enc.encode(JSON.stringify(o)))}
function carry(ch,p,onEnd){ch.binaryType='arraybuffer';const x={ch:ch,q:[],busy:false};peers.set(p,x);
 ch.onopen=()=>{opened.add(p);up(2,p);state({peers:peers.size})};
 ch.onclose=()=>{opened.delete(p);if(peers.get(p)===x){peers.delete(p);up(3,p);state({peers:peers.size})}if(onEnd)onEnd()};
 ch.onmessage=e=>{if(typeof e.data!=='string')up(1,p,new Uint8Array(e.data))}}
async function toPeer(p,data){const x=peers.get(p);if(!x)return;x.q.push(data);if(x.busy)return;x.busy=true;
 while(x.q.length){while(x.ch.readyState==='open'&&x.ch.bufferedAmount>4194304)await sleep(15);
  if(x.ch.readyState!=='open'){x.q.length=0;break}x.ch.send(x.q.shift())}x.busy=false}
function json5(u){try{return JSON.parse(dec.decode(u.slice(5)))}catch(e){return null}}
sock.onmessage=e=>{const u=new Uint8Array(e.data);
 if(u[0]===1)toPeer(new DataView(u.buffer).getUint32(1),u.slice(5));
 else if(u[0]===5&&ROLE==='h'){const j=json5(u);   /* the host's answer to a "who" (its signed announcement) */
  if(j&&typeof j.qid==='string'&&j.info&&typeof j.info==='object')SIG.send({t:'here',qid:j.qid,info:j.info},true)}
 else if(u[0]===6&&ROLE!=='h'){const j=json5(u);   /* a member asks who holds the room */
  if(j&&j.t==='who'&&typeof j.qid==='string'&&SIG.up())SIG.send({t:'who',qid:j.qid},true)}};
/* the host: answers each member that asks (a limited number, and never a flood) */
const whoSeen=new Set();let whoAt=[];
function onWho(o){const q=o.qid;if(typeof q!=='string'||!/^[A-Za-z0-9_-]{6,40}$/.test(q)||whoSeen.has(q))return;
 whoSeen.add(q);if(whoSeen.size>256)whoSeen.delete(whoSeen.values().next().value);
 const now=Date.now();whoAt=whoAt.filter(t=>now-t<1000);if(whoAt.length>=MAX_WHO_S)return;whoAt.push(now);
 up(5,0,enc.encode(JSON.stringify({qid:q})))}
async function onOffer(o){if(o.t==='who')return onWho(o);
 if(AONLY||o.t!=='offer'||!o.sid||typeof o.sdp!=='string'||o.sdp.length>30000)return;
 const now=Date.now();offerAt=offerAt.filter(t=>now-t<1000);
 if(offerAt.length>=MAX_OFFERS_S||conns.size>=MAX_PCS){state({dropped:++dropped});return}
 offerAt.push(now);
 const me=new RTCPeerConnection({iceServers:BR.ice}),p=nextPeer++;conns.add(me);
 const end=()=>{conns.delete(me);try{me.close()}catch(e){}};
 me.ondatachannel=e=>carry(e.channel,p,end);
 me.oniceconnectionstatechange=()=>{if(me.iceConnectionState==='failed'){state({failed:1});end()}};
 setTimeout(()=>{if(!opened.has(p))end()},UNCONNECTED_MS);
 try{await me.setRemoteDescription({type:'offer',sdp:o.sdp});await me.setLocalDescription(await me.createAnswer());
  await gathered(me,3000);await SIG.send({t:'answer',sid:o.sid,sdp:me.localDescription.sdp},!!o.z)}catch(e){end()}}
/* a member: asks the host, and again whenever the link drops (another computer may hold the room by then) */
function LINKGOOD(){const x=peers.get(1);return !!(x&&x.ch&&x.ch.readyState==='open')}
function later(){clearTimeout(retry);retry=setTimeout(connect,backoff);backoff=Math.min(backoff*2,30000)}
async function connect(){
 if(HP.get('wo')==='1'||linking||peers.has(1))return;if(!SIG.up()){state({linking:1});return later()}
 linking=true;state({linking:1});const my=sid=rid(),me=pc=new RTCPeerConnection({iceServers:BR.ice});
 const drop=()=>{if(pc===me){pc=null;linking=false;try{me.close()}catch(e){}
  SIG._pcHeard=false;SIG._startedAt=Date.now();   /* our own relay waits its 10 s again before it is opened */
  later()}};
 try{carry(me.createDataChannel('room',{ordered:true}),1,drop);
  me.onconnectionstatechange=()=>{if(me.connectionState==='connected'){linking=false;backoff=3000}};
  me.oniceconnectionstatechange=()=>{if(me.iceConnectionState==='failed'){state({failed:1});drop()}};
  await me.setLocalDescription(await me.createOffer());await gathered(me,3000);if(pc!==me)return;
  await SIG.send({t:'offer',sid:my,sdp:me.localDescription.sdp,z:canZ},true);
  await sleep(20000);if(pc===me&&!peers.has(1)||pc===me&&peers.get(1).ch.readyState!=='open')drop()}catch(e){drop()}}
async function onSignal(o){
 if(o.t==='answer'&&o.sid===sid&&pc&&pc.signalingState==='have-local-offer'){
  try{await pc.setRemoteDescription({type:'answer',sdp:o.sdp})}catch(e){}}
 else if(o.t==='here'&&typeof o.qid==='string'&&o.info&&typeof o.info==='object'){   /* a host answers */
  const j=JSON.stringify({qid:o.qid,info:o.info});if(j.length<=6000)up(6,0,enc.encode(j))}}
/* ntfy is the last step: opened only when no other relay was up for a minute, closed when they are back */
let ntfyTm=null;
function ntfyWatch(){const others=SIG.relays.filter(r=>r.up&&r.kind!=='ntfy').length;
 if(others>0){clearTimeout(ntfyTm);ntfyTm=null;
  if(SIG._ntfy){try{SIG._ntfy.close()}catch(e){}SIG.relays=SIG.relays.filter(r=>r!==SIG._ntfy);SIG._ntfy=null}return}
 if(!ntfyTm&&!SIG._ntfy&&BR.ntfy)ntfyTm=setTimeout(()=>{ntfyTm=null;
  if(!SIG._ntfy&&!SIG.relays.some(r=>r.up&&r.kind!=='ntfy')){SIG._ntfy=new NtfyRelay(SIG);SIG.relays.push(SIG._ntfy)}},NTFY_LAST_MS)}
sock.onopen=async()=>{await bridgeKey(HP.get('k')||'');
 SIG.start(ROLE==='h'?onOffer:onSignal,n=>{state({relays:n});ntfyWatch();
  if(ROLE!=='h'&&n&&!linking&&!peers.has(1)){backoff=3000;connect()}});
 ntfyWatch();
 if(ROLE!=='h')connect()};
"""


def page_js():
    """The page's script with the limits above in it."""
    return (PAGE_JS.replace("__MAX_PCS__", str(MAX_PCS)).replace("__MAX_OFFERS_S__", str(MAX_OFFERS_S))
            .replace("__UNCONNECTED_S__", str(UNCONNECTED_S)).replace("__NTFY_LAST_S__", str(NTFY_LAST_S))
            .replace("__MAX_WHO_S__", str(MAX_WHO_S)))


def page_html():
    from ..field_photos.bridge import _core

    return ("<!doctype html><html><head><meta charset='utf-8'><title>Biruni room link</title></head><body><script>"
            + _core() + page_js() + "</script></body></html>").encode("utf-8")


def _cert_folder():
    try:
        from qgis.core import QgsApplication

        base = QgsApplication.qgisSettingsDirPath()
    except Exception:  # noqa: BLE001 - no application (a tool)
        base = ""
    return os.path.join(base or tempfile.gettempdir(), "biruni", "team-link")


def _tls_context():
    """This computer's own self-signed certificate for 127.0.0.1 (made once), as the photo bridge uses."""
    from ..gps.browser import ensure_certificate

    with _CERT_LOCK:
        cert, key = ensure_certificate(_cert_folder(), ["127.0.0.1"])
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    return ctx


# ---- a WebSocket, only the little the page needs ------------------------------------------------------------------
class _Socket:
    def __init__(self, rfile, wfile):
        self.rfile, self.wfile = rfile, wfile
        self.lock = threading.Lock()
        self.closed = False

    def send(self, data):
        n = len(data)
        head = bytes([0x82]) + (bytes([n]) if n < 126 else bytes([126]) + struct.pack(">H", n) if n < 65536
                                else bytes([127]) + struct.pack(">Q", n))
        with self.lock:
            if self.closed:
                return False
            try:
                self.wfile.write(head + data)
                self.wfile.flush()
                return True
            except OSError:
                self.closed = True
                return False

    def receive(self):
        """One whole message (bytes), or None when the page went away."""
        try:
            return self._receive()
        except (OSError, ValueError, struct.error):
            return None

    def _receive(self):
        parts = []
        while True:
            head = self.rfile.read(2)
            if len(head) < 2:
                return None
            fin, op, n = head[0] & 0x80, head[0] & 0x0F, head[1] & 0x7F
            if n == 126:
                n = struct.unpack(">H", self.rfile.read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self.rfile.read(8))[0]
            mask = self.rfile.read(4) if head[1] & 0x80 else b"\0\0\0\0"
            data = self.rfile.read(n)
            if len(data) < n:
                return None
            if n and mask != b"\0\0\0\0":   # the whole block at once (a byte at a time took seconds a snapshot)
                key = (mask * (n // 4 + 1))[:n]
                data = (int.from_bytes(data, "big") ^ int.from_bytes(key, "big")).to_bytes(n, "big")
            if op == 8:
                return None
            if op == 9:   # ping
                with self.lock:
                    try:
                        self.wfile.write(bytes([0x8A, len(data)]) + bytes(data[:125]))
                    except OSError:
                        return None
                continue
            if op in (0, 1, 2):
                parts.append(bytes(data))
                if fin:
                    return b"".join(parts)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    tls = None            # a TLS context: the connections of this server are https

    def process_request_thread(self, request, client_address):
        if self.tls is not None:   # the handshake on the connection's own thread: a slow one stops nobody
            try:
                request.settimeout(10)
                request = self.tls.wrap_socket(request, server_side=True)
                request.settimeout(None)
            except (OSError, ssl.SSLError):
                self.shutdown_request(request)
                return
        super().process_request_thread(request, client_address)

    def handle_error(self, request, client_address):   # a page or a room client that went away
        import sys

        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError, ssl.SSLError)):
            super().handle_error(request, client_address)


class _Link:
    """The local servers of one link: the hidden page (https), its WebSocket and (a member) the room client's
    requests (plain, on this computer only)."""

    role = "h"

    def __init__(self, key):
        self.key = key
        self.token = secrets.token_urlsafe(16)
        self.sock = None
        self.state = {}
        self.peers = set()
        self._incoming = {}       # (peer, id) -> [head, pieces, bytes so far]
        self.host = None
        self.info_fn = None       # host: () -> its signed announcement (what a "who" is answered with), or None
        self._who_at = []
        link = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _mine(self):
                bits = self.path.split("?")[0].strip("/").split("/")
                if not bits or not secrets.compare_digest(bits[0], link.token) or self.client_address[0] != "127.0.0.1":
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return None
                return bits[1:]

            def do_GET(self):  # noqa: N802
                rest = self._mine()
                if rest is None:
                    return
                if rest == ["page"]:
                    body = page_html()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)
                elif rest == ["ws"] and self.headers.get("Upgrade", "").lower() == "websocket":
                    accept = base64.b64encode(hashlib.sha1((self.headers.get("Sec-WebSocket-Key", "") +
                                                            "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
                    self.send_response(101)
                    self.send_header("Upgrade", "websocket")
                    self.send_header("Connection", "Upgrade")
                    self.send_header("Sec-WebSocket-Accept", accept.decode())
                    self.end_headers()
                    self.wfile.flush()
                    self.close_connection = True
                    link._serve(_Socket(self.rfile, self.wfile))
                else:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()

            def do_POST(self):  # noqa: N802 - a member's room client
                rest = self._mine()
                if rest is None:
                    return
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n > 0 else b""
                hdr = {}
                if len(rest) == 2 and rest[0] == "r" and PATH_RE.match(rest[1]) and link.role == "m":
                    status, out, hdr = link.request(rest[1], body)
                else:
                    status, out = 404, b""
                self.send_response(status)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(out)))
                if hdr.get("date"):   # the host's clock, for a member whose message the host found stale
                    self.send_header("X-Host-Date", str(hdr["date"])[:60])
                self.end_headers()
                self.wfile.write(out)

        self.tls_server = _Server(("127.0.0.1", 0), Handler)       # the page: https
        self.tls_server.tls = _tls_context()
        self.server = _Server(("127.0.0.1", 0), Handler)           # the page's socket and the room client: plain
        self.port = self.tls_server.server_address[1]
        self.api_port = self.server.server_address[1]
        for srv in (self.tls_server, self.server):
            threading.Thread(target=srv.serve_forever, daemon=True).start()

    def start_page(self, extra=""):
        from ..field_photos.bridge import BridgeHost

        self.page_url = (f"https://127.0.0.1:{self.port}/{self.token}/page#k={self.key}&r={self.role}&p=2"
                         f"&side={self.role}&nt=0&w={self.api_port}{extra}")
        self.host = BridgeHost(self.page_url)

    def stop(self):
        if self.host is not None:
            self.host.stop()
            self.host = None
        for srv in (self.tls_server, self.server):
            try:
                srv.shutdown()
                srv.server_close()
            except OSError:
                pass
        if self.sock is not None:
            self.sock.closed = True

    def running(self):
        return self.host is not None and self.host.running()

    # ---- the page ----------------------------------------------------------------------------------------------
    def _serve(self, sock):
        self.sock = sock
        while True:
            msg = sock.receive()
            if msg is None:
                break
            if len(msg) < 5:
                continue
            kind, peer, data = msg[0], int.from_bytes(msg[1:5], "big"), msg[5:]
            if kind == 1:
                self._piece(peer, data)
            elif kind == 2:
                self.peers.add(peer)
                self._opened(peer)
            elif kind == 3:
                self.peers.discard(peer)
                self._closed(peer)
            elif kind == 4:
                try:
                    self.state.update(json.loads(data.decode("utf-8")))
                except ValueError:
                    pass
            elif kind in (5, 6) and len(data) <= 8192:
                try:
                    obj = json.loads(data.decode("utf-8"))
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    (self._who if kind == 5 else self._here)(obj)
        if self.sock is sock:
            self.sock = None
            for p in list(self.peers):
                self.peers.discard(p)
                self._closed(p)

    def send(self, peer, head, mid, body):
        """One message to a peer: its head (path or status), then the body in pieces."""
        sock = self.sock
        if sock is None:
            return False
        pre = bytes([1]) + peer.to_bytes(4, "big")
        tag = mid.to_bytes(4, "big")
        ok = sock.send(pre + b"H" + tag + json.dumps(dict(head, size=len(body))).encode("utf-8"))
        for i in range(0, len(body), PIECE):
            ok = ok and sock.send(pre + b"D" + tag + body[i:i + PIECE])
        return ok and sock.send(pre + b"E" + tag)

    def _control(self, kind, obj):
        sock = self.sock
        return sock is not None and sock.send(bytes([kind]) + b"\0\0\0\0" + json.dumps(obj).encode("utf-8"))

    def _pending(self, peer=None):
        return sum(int(v[0].get("size", 0)) for k, v in self._incoming.items() if peer is None or k[0] == peer)

    def _piece(self, peer, data):
        if len(data) < 5:
            return
        kind, mid, rest = data[:1], int.from_bytes(data[1:5], "big"), data[5:]
        k = (peer, mid)
        if kind == b"H":
            try:
                head = json.loads(rest.decode("utf-8"))
                size = int(head.get("size", 0))
            except (ValueError, TypeError, AttributeError):
                return
            if not (isinstance(head, dict) and 0 <= size <= MAX_MESSAGE) or k in self._incoming:
                return
            # what a peer may leave unfinished: a few messages, and as many bytes as it announced - for it and for all
            if (sum(1 for x in self._incoming if x[0] == peer) >= MAX_PENDING_MSGS
                    or self._pending(peer) + size > MAX_PENDING_BYTES
                    or self._pending() + size > MAX_PENDING_TOTAL):
                return
            self._incoming[k] = [head, [], 0]
        elif kind == b"D" and k in self._incoming:
            ent = self._incoming[k]
            ent[2] += len(rest)
            if ent[2] > int(ent[0].get("size", 0)):   # more than it said: dropped at once, not collected
                self._incoming.pop(k, None)
                return
            ent[1].append(rest)
        elif kind == b"E" and k in self._incoming:
            head, pieces, _n = self._incoming.pop(k)
            body = b"".join(pieces)
            if len(body) == int(head.get("size", -1)):
                self._message(peer, mid, head, body)

    def _opened(self, peer):
        pass

    def _closed(self, peer):
        for k in [k for k in self._incoming if k[0] == peer]:
            self._incoming.pop(k, None)

    def _who(self, obj):
        pass

    def _here(self, obj):
        pass

    def _message(self, peer, mid, head, body):
        raise NotImplementedError


class HostLink(_Link):
    """The host's side: each request a member sends goes to the room's server on this computer, unchanged.
    announce_only: only answers "who" (a room that is reached by a tunnel still says where it is over the relays)."""

    role = "h"

    def __init__(self, key, hub_port, announce_only=False):
        super().__init__(key)
        self.hub_port = hub_port
        self.announce_only = announce_only
        self._inflight = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=MAX_WORKERS, thread_name_prefix="biruni-link")
        self.start_page("&ao=1" if announce_only else "")

    def stop(self):
        super().stop()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _who(self, obj):
        qid = obj.get("qid")
        fn = self.info_fn
        if fn is None or not isinstance(qid, str) or not QID_RE.match(qid):
            return
        now = time.monotonic()   # the page limits it too; a second guard here
        self._who_at = [t for t in self._who_at if now - t < 1.0]
        if len(self._who_at) >= MAX_WHO_S:
            return
        self._who_at.append(now)
        try:
            info = fn()
        except Exception:  # noqa: BLE001 - a room that is closing
            info = None
        if info:
            self._control(5, {"qid": qid, "info": info})

    def _message(self, peer, mid, head, body):
        path = str(head.get("path", ""))
        if not PATH_RE.match(path) or self.announce_only:
            return
        with self._lock:
            n = self._inflight.get(peer, 0)
            if n >= MAX_INFLIGHT:
                full = True
            else:
                full = False
                self._inflight[peer] = n + 1
        if full:
            self.send(peer, {"status": 429}, mid, b"")
            return
        try:
            self._pool.submit(self._forward, peer, mid, path, body)
        except RuntimeError:   # closing
            with self._lock:
                self._inflight[peer] = max(0, self._inflight.get(peer, 1) - 1)

    def _forward(self, peer, mid, path, body):
        date = ""
        try:
            c = http.client.HTTPConnection("127.0.0.1", self.hub_port, timeout=ANSWER_S)
            c.request("POST", "/" + path, body=body, headers={"Content-Type": "application/octet-stream"})
            r = c.getresponse()
            status, out, date = r.status, r.read(), r.getheader("Date") or ""
            c.close()
        except (OSError, http.client.HTTPException):
            status, out = 503, b""
        finally:
            with self._lock:
                self._inflight[peer] = max(0, self._inflight.get(peer, 1) - 1)
        self.send(peer, {"status": status, "date": date}, mid, out)

    def members(self):
        return len(self.peers)





class MemberLink(_Link):
    """A member's side: the room client's requests go over the link to whichever computer holds the room."""

    role = "m"

    def __init__(self, key, watch=False):
        """watch: only asks who holds the room, never joins (the page of a computer that is a host itself)."""
        super().__init__(key)
        self._next = 0
        self._wait = {}          # id -> [event, status, body, host's date]
        self._lock = threading.Lock()
        self._open = threading.Event()
        self._asked = {}         # question id -> when it was sent
        self._heard = {}         # question id -> [infos] the hosts answered
        self.used = False        # a room client has this link's address (the page is not only a scout)
        self.scouted = time.monotonic()
        self.watch = watch
        self.start_page("&wo=1" if watch else "")

    @property
    def address(self):
        self.used = True
        return f"http://127.0.0.1:{self.api_port}/{self.token}/r"

    def _opened(self, peer):
        if peer == 1:
            self._open.set()

    def _closed(self, peer):
        super()._closed(peer)
        if peer == 1:
            self._open.clear()
            with self._lock:   # the link dropped: what waited is answered now, so the room client tries again
                waiting, self._wait = self._wait, {}
            for w in waiting.values():
                w[1], w[2] = 502, b""
                w[0].set()

    def request(self, path, body):
        if not self._open.wait(WAIT_OPEN_S):
            return 504, b"no link to the room yet", {}
        with self._lock:
            self._next = (self._next + 1) % 2**31
            mid = self._next
            w = self._wait[mid] = [threading.Event(), 504, b"", ""]
        if not self.send(1, {"path": path}, mid, body):
            with self._lock:
                self._wait.pop(mid, None)
            return 502, b"", {}
        if not w[0].wait(ANSWER_S):
            with self._lock:
                self._wait.pop(mid, None)
            return 504, b"the room did not answer", {}
        return w[1], w[2], {"date": w[3]}

    def _message(self, peer, mid, head, body):
        with self._lock:
            w = self._wait.pop(mid, None)
        if w is not None:
            w[1], w[2], w[3] = int(head.get("status", 502)), body, str(head.get("date") or "")
            w[0].set()

    # ---- who holds this room? -----------------------------------------------------------------------------------
    def _here(self, obj):
        qid, info = obj.get("qid"), obj.get("info")
        with self._lock:
            if qid not in self._asked or not isinstance(info, dict):
                return
            got = self._heard.setdefault(qid, [])
            if len(got) < 16:
                got.append(info)

    def ask(self, qid=None):
        """Ask the room's relays who holds the room (one question; the answers come to ``heard``)."""
        qid = qid or secrets.token_urlsafe(9)
        now = time.monotonic()
        with self._lock:
            self._asked = {q: t for q, t in self._asked.items() if now - t < 60}
            self._asked[qid] = now
        self._control(6, {"t": "who", "qid": qid})
        return qid

    def heard(self, asked=None):
        """The announcements the hosts answered so far (to the questions ``asked``): [info], one per host."""
        with self._lock:
            lists = [v for q, v in self._heard.items() if asked is None or q in asked]
        by = {}
        for lst in lists:
            for info in lst:
                by[str(info.get("hid"))] = info
        return list(by.values())

    def look(self, wait, cancelled=lambda: False, gap=2.5):
        """Ask until a host answers or ``wait`` seconds pass. -> [info] (with "address")."""
        end = time.monotonic() + wait
        last = 0.0
        found = []
        asked = set()            # an answer to an earlier search says nothing about now
        while time.monotonic() < end and not cancelled():
            if self.state.get("relays", 0) > 0 and time.monotonic() - last >= gap:
                asked.add(self.ask())
                last = time.monotonic()
            found = self.heard(asked)
            if found:
                time.sleep(0.4)   # the other hosts of a split room answer a moment later
                found = self.heard(asked)
                # a host that watches hears its own page first: the others get the rest of the wait
                if not self.watch:
                    break
            time.sleep(0.1)
        out = []
        for info in found:
            info = dict(info)
            info["address"] = str(info.get("url") or "link:")
            out.append(info)
        return out


def _member(room_key, scout=False, watch=False):
    """This computer's link to the room (made when there is none or its page ended)."""
    key = link_key(room_key)
    now = time.monotonic()
    with _LOCK:
        for k, m in list(_MEMBERS.items()):   # a page that only looked for a host long ago is not kept
            if not m.used and now - m.scouted > SCOUT_IDLE_S:
                _MEMBERS.pop(k, None)
                m.stop()
        m = _MEMBERS.get(key)
        if m is None or not m.running() or (m.watch and not watch):
            if m is not None:
                m.stop()
            m = _MEMBERS[key] = MemberLink(key, watch=watch)
        if scout:
            m.scouted = now
        return m


def member_address(room_key):
    """The address a member's room client uses for a host reached over the link ("link:")."""
    return _member(room_key).address


def find_hosts(room_key, wait=8.0, cancelled=lambda: False, watch=False):
    """The hosts of the room that answer over the signalling relays: [info], each with "address". The page that
    asks is this computer's own link to the room, which is the one a joined member goes on using."""
    return _member(room_key, scout=True, watch=watch).look(wait, cancelled)


def stop_member(room_key):
    with _LOCK:
        m = _MEMBERS.pop(link_key(room_key), None)
    if m is not None:
        m.stop()


def wait_member_open(room_key, seconds):
    """Test helper and the join window: True once this computer's link to the room is open."""
    m = _MEMBERS.get(link_key(room_key))
    return m is not None and m._open.wait(seconds)
