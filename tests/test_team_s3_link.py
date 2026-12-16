r"""A room reached from outside, with the real hidden pages (S3 items 1, 2 and 3): all on this PC - a Nostr relay of
our own in place of the public ones, a stand-in for Biruni's relay that refuses what the real one refuses, a fake ntfy
that counts every request.

* item 1: the page is served over https on 127.0.0.1, and the relay that takes only https pages lets it in;
* item 2: a member's page is a phone's, not a host's (its page address says so);
* item 3: a member joins with the code alone - the host is found over the relays (who / here), ntfy is never read,
  and the host posts to ntfy once; the host's answer to "who" is its signed announcement;
* the limits of the page's frames to this computer (unfinished messages, pool).

Run:  engine\bin\python-qgis.bat tests\test_team_s3_link.py
"""
import base64
import hashlib
import http.client
import json
import os
import re
import socket
import ssl
import struct
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
RELAY_PORT = 10179
OWN_PORT = 10180
os.environ["BIRUNI_BRIDGE_RELAYS"] = f"ws://127.0.0.1:{RELAY_PORT}"
os.environ["BIRUNI_BRIDGE_NTFY"] = "https://127.0.0.1:9/"
os.environ["BIRUNI_BRIDGE_OWN"] = f"ws://127.0.0.1:{OWN_PORT}/r/"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry, QgsProject,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from biruni.team import code as codes, link, session, wire  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def pump(seconds, until=lambda: False):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until():
            return True
        time.sleep(0.03)
    return until()


# ---- a Nostr relay on this PC (as in test_team_link) -----------------------------------------------------------------
class Relay:
    def __init__(self, port):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(16)
        self.subs, self.lock = {}, threading.Lock()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            c, _ = self.sock.accept()
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        f = c.makefile("rb")
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            b = f.read(1)
            if not b:
                return
            head += b
        k = [ln.split(b":", 1)[1].strip() for ln in head.split(b"\r\n") if ln.lower().startswith(b"sec-websocket-key")][0]
        acc = base64.b64encode(hashlib.sha1(k + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        c.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  b"Sec-WebSocket-Accept: " + acc + b"\r\n\r\n")
        with self.lock:
            self.subs[c] = []
        try:
            while True:
                b0, b1 = f.read(2)
                n = b1 & 127
                if n == 126:
                    n = struct.unpack(">H", f.read(2))[0]
                elif n == 127:
                    n = struct.unpack(">Q", f.read(8))[0]
                mask = f.read(4) if b1 & 128 else bytes(4)
                data = bytes(x ^ mask[i % 4] for i, x in enumerate(f.read(n)))
                if b0 & 15 == 8:
                    break
                if b0 & 15 == 1:
                    self._msg(c, json.loads(data.decode("utf-8")))
        except (OSError, ValueError):
            pass
        with self.lock:
            self.subs.pop(c, None)

    def _send(self, c, obj):
        d = json.dumps(obj).encode("utf-8")
        h = bytes([0x81]) + (bytes([len(d)]) if len(d) < 126 else bytes([126]) + struct.pack(">H", len(d))
                             if len(d) < 65536 else bytes([127]) + struct.pack(">Q", len(d)))
        try:
            c.sendall(h + d)
        except OSError:
            pass

    def _msg(self, c, msg):
        if msg[0] == "REQ":
            with self.lock:
                self.subs[c].append((msg[1], set(msg[2].get("#t", []))))
        elif msg[0] == "EVENT":
            ev = msg[1]
            self._send(c, ["OK", ev["id"], True, ""])
            topics = {t[1] for t in ev["tags"] if t[0] == "t"}
            with self.lock:
                targets = [(o, sid) for o, subs in self.subs.items() for sid, want in subs if want & topics]
            for o, sid in targets:
                self._send(o, ["EVENT", sid, ev])


# ---- a stand-in for relay/worker.js: takes a page of an https 127.0.0.1 origin only ---------------------------------------
LOCAL_ORIGIN_RE = re.compile(r"^https://127\.0\.0\.1:([1-9]\d{0,4})$")
own_seen = []     # (origin, accepted)


def own_relay(port):
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", port))
    s.listen(16)

    def serve(c):
        f = c.makefile("rb")
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            b = f.read(1)
            if not b:
                return
            head += b
        origin = ""
        key = b""
        for ln in head.split(b"\r\n"):
            if ln.lower().startswith(b"origin:"):
                origin = ln.split(b":", 1)[1].strip().decode("latin1")
            if ln.lower().startswith(b"sec-websocket-key"):
                key = ln.split(b":", 1)[1].strip()
        ok = bool(LOCAL_ORIGIN_RE.match(origin))
        own_seen.append((origin, ok))
        if not ok:
            c.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            c.close()
            return
        acc = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        c.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  b"Sec-WebSocket-Accept: " + acc + b"\r\n\r\n")
        try:
            while f.read(1):
                pass
        except OSError:
            pass

    def accept():
        while True:
            c, _ = s.accept()
            threading.Thread(target=serve, args=(c,), daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()


# ---- a fake ntfy that counts -------------------------------------------------------------------------------------------------
class Ntfy(BaseHTTPRequestHandler):
    posts, gets = [], []

    def log_message(self, *a):
        pass

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        Ntfy.posts.append(time.time())
        self.send_response(429)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):  # noqa: N802
        Ntfy.gets.append(time.time())
        self.send_response(429)
        self.send_header("Content-Length", "0")
        self.end_headers()


relay = Relay(RELAY_PORT)
own_relay(OWN_PORT)
ntfy = ThreadingHTTPServer(("127.0.0.1", 0), Ntfy)
ntfy.daemon_threads = True
threading.Thread(target=ntfy.serve_forever, daemon=True).start()
wire.NTFY = f"http://127.0.0.1:{ntfy.server_address[1]}/"

root = tempfile.mkdtemp()
gpkg = os.path.join(root, "parcels.gpkg")
mem = QgsVectorLayer("Polygon?crs=EPSG:32638&field=owner:string", "Parcels", "memory")
f = QgsFeature(mem.fields())
f.setAttributes(["A"])
f.setGeometry(QgsGeometry.fromWkt("POLYGON((0 0,10 0,10 10,0 10,0 0))"))
mem.dataProvider().addFeatures([f])
o = QgsVectorFileWriter.SaveVectorOptions()
o.driverName = "GPKG"
o.layerName = "parcels"
QgsVectorFileWriter.writeAsVectorFormatV3(mem, gpkg, QgsCoordinateTransformContext(), o)
hl = QgsVectorLayer(gpkg + "|layername=parcels", "Parcels", "ogr")
QgsProject.instance().addMapLayer(hl)
QgsProject.instance().write(os.path.join(root, "map.qgz"))

host = session.open_room([hl], "S3 link", approve=False, external=True)
code = session.room_code(host)
check(pump(15, lambda: host.external_url == "link:" and host.link is not None), "the host opens its room to the outside")
hl_ = host.link

# ---- item 1: https ---------------------------------------------------------------------------------------------------------
check(hl_.page_url.startswith("https://127.0.0.1:"), f"the host's page is an https page ({hl_.page_url.split('#')[0].split('/')[0]})")
ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE
c = http.client.HTTPSConnection("127.0.0.1", hl_.port, timeout=10, context=ctx)
c.request("GET", f"/{hl_.token}/page")
r = c.getresponse()
body = r.read()
check(r.status == 200 and b"HP.get('w')" in body and b"class NostrRelay" in body, "the page is served over TLS with this computer's own certificate")
c.close()
c = http.client.HTTPSConnection("127.0.0.1", hl_.port, timeout=10, context=ctx)
c.request("GET", "/wrong-token/page")
check(c.getresponse().status == 404, "... only to whoever knows its address (a wrong token gets 404)")
c.close()
check(pump(40, lambda: any(ok for _o, ok in own_seen)),
      f"the relay that takes https pages only lets the host's page in ({own_seen[:2]})")
check(not any(not ok for _o, ok in own_seen), "... and refused nothing")

# ---- item 3: a member joins by the code alone, found over the relays ---------------------------------------------------------
wire.find_on_network = lambda *a, **k: []
member_ident = {"id": "d" * 32, "seed": "5" * 64, "name": "Far member"}
session.identity = lambda: dict(member_ident)
Ntfy.posts_before, Ntfy.gets_before = len(Ntfy.posts), len(Ntfy.gets)
box, steps = {}, []
t0 = time.time()
t = threading.Thread(target=lambda: box.update(session.join_steps(code, os.path.join(root, "away"),
                                                                    lambda s, a, b: steps.append(s))))
t.start()
pump(100, lambda: not t.is_alive())
took = time.time() - t0
check(bool(box) and box.get("address") == "link:", f"a member joined with the code alone, found over the relays in {took:.0f} s ({steps[:3]})")
check(not Ntfy.gets, f"ntfy was never read ({len(Ntfy.gets)} reads)")
check(len(Ntfy.posts) <= 1, f"the host left its address on ntfy at most once ({len(Ntfy.posts)} posts)")
m = link._MEMBERS.get(link.link_key(host.keys.key))
check(m is not None and "side=m" in m.page_url and "nt=0" in m.page_url,
      "the member's page is a phone's side, with ntfy off")
check(m is not None and m.api_port != m.port and m.address.startswith("http://127.0.0.1:"),
      "the room client talks to this computer's plain socket, the page is on its own https port")
check(pump(10, lambda: host.link.members() >= 1), "the host sees the member on the link")
if m is not None and box:
    check(link.wait_member_open(host.keys.key, 5), "the link stayed after the join (the room goes on through it)")

# the "who" a host answers is its own signed announcement
infos = link.find_hosts(host.keys.key, 20)
check(len(infos) == 1 and infos[0]["address"] == "link:" and infos[0]["hid"] == host.me_id
      and wire.announce_ok(host.keys.tag, infos[0], [host.member] + list(host.store.members() or host.roster)),
      f"the host's answer to 'who' is its signed announcement ({[i.get('hid') for i in infos]})")

# ---- a member's link: the clock of the host comes with an answer ----------------------------------------------------------------
u = m.address.split("/", 3) if m is not None else ["", "", "127.0.0.1:1", ""]
conn = http.client.HTTPConnection("127.0.0.1", int(u[2].split(":")[1]), timeout=20)
conn.request("POST", "/" + u[3] + "/hello", body=os.urandom(50))
resp = conn.getresponse()
resp.read()
check(resp.status == 403 and resp.getheader("X-Host-Date"), f"a refusal comes back over the link with the host's clock ({resp.status}, {resp.getheader('X-Host-Date')})")
conn.close()

# ---- the page's frames to this computer are limited --------------------------------------------------------------------------------
class Sock:
    def __init__(self):
        self.out = []
        self.closed = False

    def send(self, data):
        self.out.append(data)
        return True


hl_2 = hl_
fake = Sock()
hl_2.sock = fake
got = []
hl_2._message = lambda peer, mid, head, body: got.append((peer, mid, len(body)))


def head(peer, mid, size):
    hl_2._piece(peer, b"H" + mid.to_bytes(4, "big") + json.dumps({"path": "x", "size": size}).encode())


for mid in range(10):
    head(7, mid, 100)
check(len([k for k in hl_2._incoming if k[0] == 7]) == link.MAX_PENDING_MSGS,
      f"a peer may leave {link.MAX_PENDING_MSGS} messages unfinished ({len([k for k in hl_2._incoming if k[0] == 7])})")
for k in list(hl_2._incoming):
    hl_2._incoming.pop(k)
head(8, 1, link.MAX_PENDING_BYTES // 2)
head(8, 2, link.MAX_PENDING_BYTES // 2)
head(8, 3, link.MAX_PENDING_BYTES // 2)
check(sum(1 for k in hl_2._incoming if k[0] == 8) == 2, "... and no more bytes than the limit announces")
hl_2._incoming.clear()
head(9, 1, 10)
hl_2._piece(9, b"D" + (1).to_bytes(4, "big") + b"x" * 11)
check((9, 1) not in hl_2._incoming, "a message that grows past its size is dropped at once")
head(9, 2, 4)
hl_2._piece(9, b"D" + (2).to_bytes(4, "big") + b"abcd")
hl_2._piece(9, b"E" + (2).to_bytes(4, "big"))
check(got and got[-1] == (9, 2, 4), "a message that arrives whole is taken")
head(9, 3, 4)
hl_2._piece(9, b"D" + (3).to_bytes(4, "big") + b"ab")
hl_2._piece(9, b"E" + (3).to_bytes(4, "big"))
check(len(got) == 1, "a message that ends short of its size is not")
head(9, 4, link.MAX_MESSAGE + 1)
check((9, 4) not in hl_2._incoming, "a message announced bigger than the limit is not taken")
hl_2.sock = None
check(hl_._pool._max_workers == link.MAX_WORKERS, f"the requests are answered by a bounded pool ({hl_._pool._max_workers} threads at most)")

# a member's room can be left and the link goes away with it
host.stop_external()
session.close_room(host)
link.stop_member(codes.RoomKeys(code).key)
print("FAILED: %d" % len(failures) if failures else "ALL PASSED", flush=True)
os._exit(1 if failures else 0)
