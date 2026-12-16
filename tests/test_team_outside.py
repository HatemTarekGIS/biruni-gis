r"""A member joins a team room from outside the host's network, over the internet - checked on this PC alone, with a
fake ntfy that answers 429 ("too many requests": the office's daily quota is used up, as it was on 2026-12-16).

The normal path: the host opens its room to the outside; its page and the member's page meet through a Nostr relay of
our own (on this PC, in place of the public ones); the member, with the code alone and the local network search
switched off, finds the host with "who / here", joins, gets the map, and edits go both ways. Checked: ntfy is never
read and is posted to once at most, so a 429 changes nothing; and what a 0.4.1 computer would see on ntfy (the one post)
is what SPEC.md says: readable for ten minutes, then not.

The tunnel path (a Cloudflare quick tunnel, the room's "tunnel" setting; needs the internet and downloads the tunnel
program once, about 60 MB) runs only with the flag:   --tunnel   (ntfy is still the local fake).

Run:  engine\bin\python-qgis.bat tests\test_team_outside.py [--tunnel]
"""
import base64
import hashlib
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
RELAY_PORT = 10189
TUNNEL = "--tunnel" in sys.argv
os.environ["BIRUNI_BRIDGE_RELAYS"] = f"ws://127.0.0.1:{RELAY_PORT}"
os.environ["BIRUNI_BRIDGE_NTFY"] = "https://127.0.0.1:9/"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry, QgsProject,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], False)
app.initQgis()
from biruni.team import code as codes, finder, session, wire  # noqa: E402
from biruni.team.node import Node  # noqa: E402
from biruni.team.store import Store  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def pump(seconds, until):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until():
            return True
        time.sleep(0.05)
    return until()


# ---- a Nostr relay on this PC ----------------------------------------------------------------------------------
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


# ---- a fake ntfy: 429 to everything, and it counts --------------------------------------------------------------
class Ntfy(BaseHTTPRequestHandler):
    posts, gets, bodies = [], [], []

    def log_message(self, *a):
        pass

    def do_POST(self):  # noqa: N802
        Ntfy.bodies.append(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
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

host = session.open_room([hl], "Outside test", approve=False, external=False)
host.store.put("tunnel", bool(TUNNEL))
host.start_external()
code = session.room_code(host)
host.status.connect(lambda level, text: print("host:", level, text, flush=True))
ok = pump(480 if TUNNEL else 20, lambda: bool(host.external_url))
check(ok, f"the host opened its room to the outside: {host.external_url}")

# the member: no local network search, only the code
wire.find_on_network = lambda *a, **k: []
session.identity = lambda: {"id": "c" * 32, "seed": "2" * 64, "name": "Far away"}
res, err = {}, []
t0 = time.time()


def worker():
    try:
        res.update(session.join_steps(code, os.path.join(root, "far"), lambda *a: None))
    except wire.WireError as e:
        err.append(str(e))


t = threading.Thread(target=worker)
t.start()
pump(240, lambda: not t.is_alive())
took = time.time() - t0
want = "https://" if TUNNEL else "link:"
check(res.get("address", "").startswith(want),
      f"the member found the room from the code alone, with ntfy answering 429 ({took:.0f} s) {res.get('address')} {err}")
check(not Ntfy.gets, f"ntfy was never read ({len(Ntfy.gets)} reads)")
check(len(Ntfy.posts) <= 1, f"the host posted to ntfy once at most ({len(Ntfy.posts)} posts), a 429 changes nothing")
if res:
    snap = res["snap"]
    ml = QgsVectorLayer(os.path.join(snap["folder"], snap["layer_files"]["L1"]) + "|layername=parcels", "P", "ogr")
    check(ml.featureCount() == 1, "the map came to the member")
    st = Store(os.path.join(res["folder"], ".biruni", "team", "room.sqlite"))
    st.put("layers", res["hello"]["room"]["layers"])
    st.put("since", snap["head"])
    st.put("block", res["hello"]["block"])
    st.set_versions([tuple(v) for v in snap["versions"]])
    st.put("external", True)
    member = Node(st, codes.RoomKeys(code), {"id": "c" * 32, "seed": "2" * 64, "name": "Far away"})
    member.attach_layers({"L1": ml})
    member.start_member(res["address"], res["hello"]["member"])
    ml.startEditing()
    ml.changeAttributeValue(1, ml.fields().indexOf("owner"), "from far away")
    t1 = time.time()
    check(pump(60, lambda: hl.getFeature(1)["owner"] == "from far away"),
          f"an edit from outside reached the host ({time.time() - t1:.1f} s with the 1.5 s save)")
    hl.startEditing()
    hl.changeAttributeValue(1, hl.fields().indexOf("owner"), "answer from the office")
    t1 = time.time()
    check(pump(60, lambda: ml.getFeature(1)["owner"] == "answer from the office"),
          f"the office's edit reached the member outside ({time.time() - t1:.1f} s)")
    check(not Ntfy.gets, f"... and ntfy was still never read after the edits ({len(Ntfy.gets)} reads)")
    member.shutdown()

# ---- what a 0.4.1 computer would do with the one post ------------------------------------------------------------------
# it reads ntfy with wire.find_published (unchanged since 0.4.1); the fake keeps the body the host posted
if Ntfy.bodies:
    kept = base64.b64decode(Ntfy.bodies[0])
    sealer = wire.Sealer(host.keys.key)
    info = sealer.open(kept, replay=False)
    check(info.get("url") and info.get("hid") == host.me_id, "the host's one post is a signed announcement a 0.4.1 reader takes")
    late = wire.Sealer(host.keys.key)
    late.clock = lambda: time.time() + 11 * 60
    try:
        late.open(kept, replay=False)
        check(False, "an old post is not read by a 0.4.1 computer after ten minutes")
    except wire.WireError:
        check(True, "an old post is not read by a 0.4.1 computer after ten minutes (SPEC.md: new host, 0.4.1 member)")

# ---- a new member and a 0.4.1 host: ntfy after a silent minute, a 429 does not break the search ----------------------------------
clock = [1000.0]
reads = []
real_find = wire.find_published
wire.find_published = lambda *a, **k: (reads.append(clock[0]), real_find(*a, **k))[1]
fin = finder.Finder(host.keys, wire.Sealer(host.keys.key), clock=lambda: clock[0], relays=lambda: [])
for _ in range(400):
    got = fin.find(outside=True)
    clock[0] += 3
wire.find_published = real_find
check(got == [] and reads and reads[0] - 1000.0 >= finder.NTFY_AFTER_S and len(reads) <= 8,
      f"with ntfy answering 429 the search goes on quietly: {len(reads)} reads in 20 minutes, the first after {reads[0] - 1000.0:.0f} s")

if TUNNEL:
    host.stop_external()
host.stop_external()
session.close_room(host)
print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
