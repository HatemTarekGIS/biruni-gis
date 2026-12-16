r"""The room's engine, S3 items 3, 6, 7 and 8 (no network but this PC; ntfy is a local fake that counts what it gets).

* item 3: a host that opens its room to the outside leaves its address on ntfy once at the start and once an hour,
  not every four minutes; a member looks for it with the relays first (who / here), and the host answers "who" with
  the same signed announcement as a LAN answer;
* item 6: "keep mine" on a conflict moves only the node that conflicted, with the layer's own tolerance (0.001 of a
  degree is 111 m);
* item 7: a member that came through the Drive folder never takes the room by the election of the office network
  unless the owner gave it the host right;
* item 8: a shared layer that disappears from the project is said in the status line.

Run:  engine\bin\python-qgis.bat tests\test_team_s3_node.py
"""
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry, QgsProject,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from biruni.team import code as codes, features, link, node as nodemod, rules, session, wire  # noqa: E402
from biruni.team.node import Node  # noqa: E402
from biruni.team.store import Store  # noqa: E402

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


# ---- a fake ntfy that counts -----------------------------------------------------------------------------------------
class Ntfy(BaseHTTPRequestHandler):
    posts, gets = [], []
    answer = 429

    def log_message(self, *a):
        pass

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        Ntfy.posts.append(time.time())
        self.send_response(Ntfy.answer)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):  # noqa: N802
        Ntfy.gets.append(time.time())
        self.send_response(Ntfy.answer)
        self.send_header("Content-Length", "0")
        self.end_headers()


ntfy = ThreadingHTTPServer(("127.0.0.1", 0), Ntfy)
ntfy.daemon_threads = True
threading.Thread(target=ntfy.serve_forever, daemon=True).start()
wire.NTFY = f"http://127.0.0.1:{ntfy.server_address[1]}/"


class FakeLink:
    """A stand-in for the page (no browser here): keeps what the host gave it."""
    made = []

    def __init__(self, key, hub_port, announce_only=False):
        self.key, self.hub_port, self.announce_only = key, hub_port, announce_only
        self.info_fn = None
        self.stopped = False
        FakeLink.made.append(self)

    def stop(self):
        self.stopped = True

    def members(self):
        return 0


link.HostLink = FakeLink

root = tempfile.mkdtemp()
gpkg = os.path.join(root, "geo.gpkg")
mem = QgsVectorLayer("Polygon?crs=EPSG:4326&field=owner:string", "Geo", "memory")
f = QgsFeature(mem.fields())
f.setAttributes(["A"])
f.setGeometry(QgsGeometry.fromWkt("POLYGON((30 30,30.0005 30,30.0005 30.0005,30 30.0005,30 30))"))
mem.dataProvider().addFeatures([f])
o = QgsVectorFileWriter.SaveVectorOptions()
o.driverName = "GPKG"
o.layerName = "geo"
QgsVectorFileWriter.writeAsVectorFormatV3(mem, gpkg, QgsCoordinateTransformContext(), o)
layer = QgsVectorLayer(gpkg + "|layername=geo", "Geo", "ogr")
QgsProject.instance().addMapLayer(layer)
QgsProject.instance().setCrs(layer.crs())
QgsProject.instance().write(os.path.join(root, "map.qgz"))

# ---- item 3: the host's posts ----------------------------------------------------------------------------------------
host = session.open_room([layer], "S3 node", approve=False, external=True)
host.status.connect(lambda level, text: statuses.append((level, text)))
statuses = []
check(pump(10, lambda: host.external_url == "link:"), f"the host opens its room to the outside ({host.external_url})")
pump(1.5)
check(len(Ntfy.posts) == 1 and not Ntfy.gets, f"one post at the start, no read ({len(Ntfy.posts)} posts, {len(Ntfy.gets)} reads)")
check(nodemod.PUBLISH_S >= 3600, f"... and the next one in an hour, not four minutes ({nodemod.PUBLISH_S} s)")
host._published = time.time() - 3000
host._drain()
pump(1)
check(len(Ntfy.posts) == 1, "50 minutes later there is still only one post")
host._published = time.time() - 3700
host._drain()
check(pump(5, lambda: len(Ntfy.posts) == 2), "after an hour a second one")
check(len(FakeLink.made) == 1 and not FakeLink.made[0].announce_only, "the link was started once, for a room with no tunnel")
fn = FakeLink.made[0].info_fn
info = fn() if fn else None
roster = host.store.members() or host.roster
check(bool(info) and info.get("url") == "link:" and wire.announce_ok(host.keys.tag, info, [host.member] + list(roster)),
      "the host's page answers 'who' with its own signed announcement, where the room is (link:)")
host.stop_external()
check(FakeLink.made[0].stopped, "closing the outside door stops the link")

# a room that asks for a tunnel still answers "who" over the relays (announce only)
host.store.put("tunnel", True)
host.start_external()
check(len(FakeLink.made) == 2 and FakeLink.made[1].announce_only,
      "a room with a tunnel starts an announce-only link: the tunnel's address can be found without ntfy")
host.store.put("tunnel", False)
host.stop_external()

# ---- item 6: keep mine ---------------------------------------------------------------------------------------------------
cur = features.stored_state(layer, 1)
square = cur["g"]
items = [{"what": "geometry", "nodes": [{"theirs": [30.0005, 30.0], "mine": [30.0007, 30.0]}],
          "mine": QgsGeometry.fromWkt("POLYGON((40 40,40.1 40,40.1 40.1,40 40.1,40 40))").asWkb().data().hex()}]
host.resolve({"id": 0, "layer": "L1", "fid": 1, "items": items, "mine": {"g": None, "a": {}}}, True)
after = QgsGeometry()
after.fromWkb(bytes.fromhex(features.stored_state(layer, 1)["g"]))
pts = {(round(p.x(), 7), round(p.y(), 7)) for p in after.asPolygon()[0]}
check((30.0007, 30.0) in pts and (30.0, 30.0) in pts and (30.0005, 30.0) not in pts and len(pts) == 4,
      f"'keep mine' moves only the node that conflicted, a vertex 55 m away stays ({sorted(pts)})")

# ---- item 7: the folder member never takes the room by the office election ---------------------------------------
def member_node(name, seed):
    st = Store(os.path.join(root, f"{name}.sqlite"))
    ident = {"id": seed[0] * 32, "seed": seed, "name": name}
    n = Node(st, host.keys, ident)
    n.roster = [dict(host.member, host=True, state="in"), {"id": ident["id"], "name": name, "rank": 1, "state": "in",
                                                              "pub": n.pub}]
    st.put("roster", n.roster)
    n.role, n.state, n.was_connected = "member", "reconnecting", True
    n._lost_since = time.time() - 600
    n.epoch = 1
    return n


m = member_node("Folder", "3" * 64)
m.store.put("folder_carrier", root)
m._on_found([])
check(m.role == "member", f"a folder member does not take the room by the election ({m.role})")
m.shutdown()
real = rules.may_host
rules.may_host = lambda *a, **k: True
mg = member_node("Granted", "6" * 64)
mg.store.put("folder_carrier", root)
mg._on_found([])
check(mg.role == "host", f"... unless the owner gave it the host right ({mg.role})")
rules.may_host = real
mg.shutdown()
m2 = member_node("Office", "4" * 64)
m2._on_found([])
check(m2.role == "host", f"an office member still takes the room as before ({m2.role})")
m2.shutdown()

# ---- item 3: the member's search follows the finder -----------------------------------------------------------------
calls = {"relays": 0, "ntfy": 0}
real_find_hosts, real_published = link.find_hosts, wire.find_published
link.find_hosts = lambda *a, **k: calls.update(relays=calls["relays"] + 1) or []
wire.find_published = lambda *a, **k: calls.update(ntfy=calls["ntfy"] + 1) or []
wire.find_on_network = lambda *a, **k: []
m3 = member_node("Far", "5" * 64)
m3.store.put("external", True)
for _ in range(3):
    m3._finding = False
    m3._look_for_host()
    pump(1.2, lambda: not m3._finding)
check(calls["relays"] >= 1 and calls["ntfy"] == 0, f"a member of an outside room asks the relays, and ntfy not yet ({calls})")
m3.store.put("external", False)
calls.update(relays=0, ntfy=0)
m3._finder = None
for _ in range(3):
    m3._finding = False
    m3._look_for_host()
    pump(1.2, lambda: not m3._finding)
check(calls["relays"] == 0 and calls["ntfy"] == 0, f"a member of an office-only room asks neither ({calls})")
link.find_hosts, wire.find_published = real_find_hosts, real_published
m3.shutdown()

# ---- item 8: a layer that leaves the project --------------------------------------------------------------------------
statuses.clear()
host._layer_gone("L1")
check(any(level == "warn" and "Geo" in text for level, text in statuses),
      f"a shared layer that left the project is said in the status line ({statuses})")

print("FAILED: %d" % len(failures) if failures else "ALL PASSED", flush=True)
os._exit(1 if failures else 0)
