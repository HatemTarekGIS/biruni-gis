r"""Team rooms, the faults of review 12-24 (phase 3), off screen: a host and members on this PC, over real HTTP and a
folder in a temporary place. The network is never used: the local search and the relays are replaced.

* a member that is cut off never makes itself host; a new host with a later stream wins (R2-1);
* one rejoin at a time (L14-02);
* what could not be written is not marked as applied or refused, and goes in once the file is free (L14-03);
* a room made on a map that had a room starts clean, the old record kept aside (L15-04);
* a column renamed meanwhile does not drop an edit (R2-3);
* held deletions do not stop later edits, and their count is what was done (L14-09, L14-15);
* a small request cannot grow to hundreds of MB (B3); encoded web basemaps stay on the member's map (L15-07);
* the shared folder: read while it cannot be written, a welcome kept until written, a wrong folder leaves the working
  one alone, a take-over that cannot unpack deletes nothing (R2-7, L14-07, L14-06, R2-8).

Run:  engine\bin\python-qgis.bat tests\test_team_fixes_1224.py
"""
import os
import sqlite3
import sys
import tempfile
import threading
import time
import uuid

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry, QgsProject,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from biruni.team import code as codes, features, finder, folder as rf, link, node as node_mod  # noqa: E402
from biruni.team import session, snapshot, wire  # noqa: E402
from biruni.team.node import Node  # noqa: E402
from biruni.team.store import Store  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def section(name, fn):
    print(f"\n== {name} ==", flush=True)
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - one fault must not hide the others
        import traceback

        traceback.print_exc()
        check(False, f"{name}: {type(e).__name__}: {e}")


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.02)
    return until() if until is not None else True


root = tempfile.mkdtemp()
# no network at all: the local search answers what the test says, the relays nothing
lan = []
wire.find_on_network = lambda *a, **k: list(lan)
relay_searches = []
link.find_hosts = lambda *a, **k: relay_searches.append(1) or []
wire.find_published = lambda *a, **k: []


def make_gpkg(path, n=6):
    mem = QgsVectorLayer("Point?crs=EPSG:32638&field=owner:string&field=plot:integer", "Parcels", "memory")
    feats = []
    for i in range(n):
        f = QgsFeature(mem.fields())
        f.setAttributes([f"owner {i + 1}", i + 1])
        f.setGeometry(QgsGeometry.fromWkt(f"POINT({i * 20} 0)"))
        feats.append(f)
    mem.dataProvider().addFeatures(feats)
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName = "GPKG"
    o.layerName = "parcels"
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsCoordinateTransformContext(), o)
    return path


def open_layer(path):
    return QgsVectorLayer(path + "|layername=parcels", "Parcels", "ogr")


def owner(layer, fid):
    s = features.stored_state(layer, fid)
    return None if s is None else s["a"].get("owner")


hostdir = os.path.join(root, "office")
os.makedirs(hostdir)
prj = QgsProject.instance()
hl = open_layer(make_gpkg(os.path.join(hostdir, "parcels.gpkg")))
prj.addMapLayer(hl)
prj.setCrs(hl.crs())
prj.write(os.path.join(hostdir, "office.qgz"))
host = session.open_room([hl], "Survey team", approve=False)
real_identity = session.identity


def state_with(layer, fid, **attrs):
    s = features.stored_state(layer, fid)
    return {"g": s["g"], "a": dict(s["a"], **attrs)}


def member_node(name, seed, copy=True):
    """A member that was connected and lost the host, with its own copy of the file."""
    folder = os.path.join(root, name)
    os.makedirs(folder, exist_ok=True)
    st = Store(os.path.join(folder, "room.sqlite"))
    n = Node(st, host.keys, {"id": seed * 32, "seed": seed * 64, "name": name})
    n.roster = [dict(host.member, host=True, state="in"),
                {"id": n.me_id, "name": name, "rank": 1, "state": "in", "pub": n.pub, "rights": {"L1": "edit"}}]
    st.put("roster", n.roster)
    n.role, n.state, n.was_connected = "member", "reconnecting", True
    n.member = dict(n.roster[1], token="t")
    n._lost_since = time.time() - 600
    n.epoch = host.epoch
    st.put("sid", host.store.get("sid"))
    if copy:
        lyr = open_layer(make_gpkg(os.path.join(folder, "parcels.gpkg")))
        n.attach_layers({"L1": lyr})
    return n


def host_entry(fid, **attrs):
    """A stream entry as a member gets it in a pull."""
    s = features.stored_state(hl, fid)
    return {"seq": 1, "uid": uuid.uuid4().hex, "epoch": 1, "author": host.me_id, "name": "office", "ts": time.time(),
            "layer": "L1", "fid": fid, "kind": "put", "state": {"g": s["g"], "a": dict(s["a"], **attrs)},
            "prev": s, "ver": 1, "sig": None, "note": None, "src": None}


class Locked:
    """Another program holds the file for writing."""

    def __init__(self, layer):
        self.path = layer.source().split("|")[0]

    def __enter__(self):
        self.con = sqlite3.connect(self.path, isolation_level=None, timeout=1)
        self.con.execute("BEGIN EXCLUSIVE")

    def __exit__(self, *a):
        self.con.execute("ROLLBACK")
        self.con.close()


# ---- L14-03 ------------------------------------------------------------------------------------------------------
def locked_member():
    m = member_node("Locked", "3")
    lyr = m.layers["L1"]
    said = []
    m.status.connect(lambda level, text: said.append(text))
    e1, e2 = host_entry(1, owner="from the office"), host_entry(2, owner="second")
    d = host_entry(3)
    d.update(kind="del", state=None)
    with Locked(lyr):
        m.apply_entries([e1, e2, d])
        check(not m.store.has(e1["uid"]) and not m.store.has(d["uid"]),
              "a change that could not be written is not recorded as applied")
        check("locked" in said, f"the user is told the file is locked ({said})")
    check(pump(30, lambda: m.store.has(e1["uid"]) and m.store.has(d["uid"])), "it is applied once the file is free")
    check(owner(lyr, 1) == "from the office" and owner(lyr, 2) == "second" and owner(lyr, 3) is None,
          f"and the file has it ({owner(lyr, 1)}, {owner(lyr, 2)}, {owner(lyr, 3)})")
    m.shutdown()


def locked_host():
    m = member_node("Writer", "4")
    session.identity = lambda: {"id": m.me_id, "seed": "4" * 64, "name": "Writer"}
    host.hub._admit(m.me_id, "Writer", m.pub, {})
    member = next(x for x in host.hub.store.members() if x["id"] == m.me_id)
    op = m._op("L1", 4, "put", features.stored_state(hl, 4), state_with(hl, 4, owner="member's work"))
    with Locked(hl):
        r = host.hub.apply_remote(dict(op), member)
    check(r.get("status") not in ("refused", "ok", "merged"),
          f"a change the host could not write is neither refused nor accepted ({r.get('status')})")
    m.store.queue(op)
    m._on_pushed({"results": [r]})
    check(m.store.outbox_op(op["uid"]) is not None, "the member keeps it to send again")
    r = host.hub.apply_remote(dict(op), member)
    check(r.get("status") == "ok" and owner(hl, 4) == "member's work", f"and it goes in once the file is free ({r})")
    session.identity = real_identity
    m.shutdown()


# ---- L14-02 ------------------------------------------------------------------------------------------------------
def one_rejoin():
    m = member_node("Rejoiner", "5")
    calls = []
    release = threading.Event()
    real_hello = wire.say_hello

    def slow_hello(*a, **k):
        calls.append(1)
        release.wait(20)
        return {"status": "refused", "why": "test"}

    wire.say_hello = slow_hello
    info = host.hub.where()
    info = wire.sign_announce(host.ident["seed"], host.keys.tag,
                              dict({k: v for k, v in info.items() if k != "sig"}, epoch=host.epoch + 1))
    info["address"] = "http://127.0.0.1:9"
    lan[:] = [info]
    m._tick.start()
    pump(12)
    check(len(calls) == 1, f"one rejoin at a time, however long it takes ({len(calls)} started in 12 s)")
    lan[:] = []
    release.set()
    pump(1)
    wire.say_hello = real_hello
    m.shutdown()


# ---- R2-1 --------------------------------------------------------------------------------------------------------
def never_elects():
    for name, seed, prepare, why in (
            ("Outside", "6", lambda n: n.store.put("external", True), "a room open to the outside"),
            ("Linked", "7", lambda n: setattr(n, "address", "link:"), "an address that is a link"),
            ("Tunnel", "8", lambda n: setattr(n, "address", "https://x.example"), "a tunnel address")):
        m = member_node(name, seed, copy=False)
        prepare(m)
        m._on_found([])
        check(m.role == "member", f"no take-over in {why} ({m.role})")
        m.shutdown()


def cut_network():
    """Two instances: the member joins over HTTP, then loses its network for a while."""
    session.identity = lambda: {"id": "9" * 32, "seed": "9" * 64, "name": "Far"}
    node_mod.ELECTION_S, node_mod.ELECTION_STEP = 2, 1
    real_reach = getattr(finder, "relay_reachable", None)
    reach = [True]
    finder.relay_reachable = lambda *a, **k: reach[0]
    info = dict(host.hub.where(), address=f"http://127.0.0.1:{host.hub.port}")
    out = {}
    t = threading.Thread(target=lambda: out.update(res=session.join_steps(
        session.room_code(host), os.path.join(root, "rooms"), lambda *a: None, address=info["address"])))
    t.start()
    pump(60, lambda: not t.is_alive())
    session.identity = real_identity
    st = Store(os.path.join(root, "far.sqlite"))
    m = Node(st, host.keys, {"id": "9" * 32, "seed": "9" * 64, "name": "Far"})
    res = out["res"]
    lyr = open_layer(os.path.join(res["snap"]["folder"], res["snap"]["layer_files"]["L1"]))
    m.roster = res["hello"]["room"]["members"]
    st.put("roster", m.roster)
    m.epoch = res["hello"]["room"]["epoch"]
    st.put("sid", res["hello"]["room"]["sid"])
    m.since = res["snap"]["head"]
    m.attach_layers({"L1": lyr})
    m.start_member(info["address"], res["hello"]["member"])
    m.was_connected = True
    check(pump(10, lambda: m.state == "connected"), "the member is connected")
    lan_found = dict(host.hub.where(), address=info["address"])
    real_lost = node_mod.LOST_S
    node_mod.LOST_S = 1
    # the cut: the member reaches neither the host, nor the local network, nor a relay
    reach[0] = False
    address, m.client.address = m.client.address, "http://127.0.0.1:9"
    m.last_ok = time.time() - 60
    m._on_lost(0)
    pump(12)
    check(m.role == "member" and m.epoch == host.epoch,
          f"cut off for longer than the take-over time, it stays a member ({m.role}, epoch {m.epoch})")
    lyr.startEditing()
    lyr.changeAttributeValue(5, lyr.fields().indexOf("owner"), "edited while cut off")
    m.commit_layer("L1")
    reach[0] = True
    m.client.address = address
    lan[:] = [lan_found]
    check(pump(40, lambda: owner(hl, 5) == "edited while cut off"),
          f"and its edit reaches the office when the network is back ({owner(hl, 5)}, {m.role}, {m.state})")
    lan[:] = []
    # an office without internet: no relay answered while the host was there either
    took = []
    m.start_host = took.append
    pump(3, lambda: m._home_online is not None)
    for home, reached, expect, what in ((True, False, 0, "an office with internet: no relay means this one is cut off"),
                                        (False, False, 1, "an office that never had internet still gets a new host")):
        took.clear()
        m._home_online, m._online, m._lost_since, m._rejoining = home, reached, time.time() - 600, False
        m._on_found([])
        check(len(took) == expect, f"{what} ({len(took)})")
    real_nets, node_mod._nets = node_mod._nets, set
    took.clear()
    m._lost_since = time.time() - 600
    m._on_found([])
    check(not took, "and no computer without any network takes the room")
    node_mod._nets = real_nets
    node_mod.LOST_S = real_lost
    node_mod.ELECTION_S, node_mod.ELECTION_STEP = 12, 8
    if real_reach:
        finder.relay_reachable = real_reach
    m.shutdown()


def later_stream_wins():
    seed = "a" * 64
    other = {"id": "a" * 32, "name": "Second", "rank": 1, "state": "in"}
    from biruni.secure import crypto

    other["pub"] = crypto.public_key(bytes.fromhex(seed)).hex()
    host.hub.store.save_member(dict(other, rights={}, token=None, joined=time.time(), seen=None))
    mine = host.hub.where()
    body = {k: v for k, v in mine.items() if k != "sig"}
    body.update(hid=other["id"], rank=1, on=0, epoch=host.epoch + 1, sid="other")
    info = dict(wire.sign_announce(seed, host.keys.tag, body), address="http://127.0.0.1:9")
    host.hub.presence["someone"] = {"ts": time.time()}
    called = []
    real = host.rejoin
    host.rejoin = called.append
    host._on_found([info])
    check(bool(called), "a host with fewer members but a later stream is joined (the epoch decides first)")
    old = {k: v for k, v in body.items() if k not in ("v", "sig")}
    called.clear()
    host._on_found([dict(wire.sign_announce(seed, host.keys.tag, old), address="http://127.0.0.1:9")])
    check(not called, "with a host of an older version the old order holds on both sides (no stand-off)")
    host.rejoin = real
    host.hub.presence.clear()
    host.hub.store.con.execute("DELETE FROM members WHERE id=?", (other["id"],))


def outside_host_asks_relays():
    del relay_searches[:]
    host.store.put("external", True)
    host._finding, host._finder = False, None
    host._checked = 0
    pump(4, lambda: bool(relay_searches))
    check(bool(relay_searches), "a host of a room open to the outside looks for another host over the relays too")
    host.store.put("external", False)
    host._finder = None


# ---- R2-3 --------------------------------------------------------------------------------------------------------
def renamed_column():
    m = member_node("Renamer", "b")
    host.hub._admit(m.me_id, "Renamer", m.pub, {})
    member = next(x for x in host.hub.store.members() if x["id"] == m.me_id)
    base = features.stored_state(hl, 6)
    op = m._op("L1", 6, "put", base, {"g": base["g"], "a": dict(base["a"], owner="Ahmed")})
    pr = hl.dataProvider()
    hl.startEditing()
    hl.renameAttribute(hl.fields().indexOf("owner"), "owner_name")
    host.commit_layer("L1")
    pump(1)
    r = host.hub.apply_remote(dict(op), member)
    got = features.stored_state(hl, 6)["a"].get("owner_name")
    check(got == "Ahmed", f"the edit made under the old column name arrives ({got}, {r.get('status')})")
    hl.startEditing()
    hl.deleteAttribute(hl.fields().indexOf("owner_name"))
    host.commit_layer("L1")
    pump(1)
    base = features.stored_state(hl, 6)
    op = m._op("L1", 6, "put", {"g": base["g"], "a": dict(base["a"], owner_name="Ahmed")},
               {"g": base["g"], "a": dict(base["a"], owner_name="Sara")})
    r = host.hub.apply_remote(dict(op), member)
    check(bool(r.get("conflicts")) and r["conflicts"][0].get("mine") == "Sara",
          f"an edit of a column that was deleted is given back to its author as a conflict ({r})")
    hl.startEditing()
    from qgis.core import QgsField
    from qgis.PyQt.QtCore import QMetaType

    hl.addAttribute(QgsField("owner", QMetaType.Type.QString))
    host.commit_layer("L1")
    pump(1)
    assert pr is not None
    m.shutdown()


# ---- L14-09, L14-15 ----------------------------------------------------------------------------------------------
def held_deletions():
    m = member_node("Deleter", "c", copy=False)
    for i in range(150):
        m.store.queue({"uid": f"held{i}", "layer": "L1", "fid": 1000 + i, "kind": "del"})
    m.store.queue({"uid": "later-edit", "layer": "L1", "fid": 1, "kind": "put"})
    sent = []

    class Client:
        address = "x"

        def call(self, path, obj=None, **k):
            if path == "push":
                sent.extend(o["uid"] for o in obj["ops"])
                m._stop.set()
            return {"results": []}

    m.client = Client()
    m._sent_ok = {f"held{i}" for i in range(150)}
    m._stop = threading.Event()
    t = threading.Thread(target=m._pusher, daemon=True)
    t.start()
    t.join(6)
    m._stop.set()
    check("later-edit" in sent, f"150 waiting deletions do not stop the edit made after them ({sent[:3]})")
    m.shutdown()

    host.hub._admit("d" * 32, "Del", "00" * 32, {})
    member = next(x for x in host.hub.store.members() if x["id"] == "d" * 32)
    member["pub"] = None
    from biruni.secure import crypto

    member["pub"] = crypto.public_key(bytes.fromhex("d" * 64)).hex()
    host.hub.store.save_member(member)
    dm = Node(Store(os.path.join(root, "dm.sqlite")), host.keys, {"id": "d" * 32, "seed": "d" * 64, "name": "Del"})
    base = features.stored_state(hl, 2)
    op = dm._op("L1", 2, "del", base, None)
    op["base_ver"] = host.hub.store.version("L1", 2)
    host.hub.held[member["id"]] = [(op, member)]
    hl.startEditing()
    hl.changeAttributeValue(2, hl.fields().indexOf("plot"), 99)
    done = host.hub.release(member["id"], True)
    deleted = features.stored_state(hl, 2) is None
    check(done == (1 if deleted else 0), f"the count of carried out deletions is what was done ({done}, {deleted})")
    host.commit_layer("L1")
    pump(8, lambda: features.stored_state(hl, 2) is None)
    kept = host.hub.refused_for.get(member["id"]) or []
    check(features.stored_state(hl, 2) is None or op["uid"] in kept,
          "a deletion that met the host's own edit is carried out later, or the member is told")
    if hl.isEditable():
        hl.commitChanges(True)


# ---- B3 ----------------------------------------------------------------------------------------------------------
def small_bomb():
    client = wire.Client(wire.Sealer(host.keys.key), f"http://127.0.0.1:{host.hub.port}")
    out = {}

    def run(path, size):
        try:
            client.call(path, {"x": "a" * size}, timeout=30)
            out[path] = "opened"
        except wire.WireError as e:
            out[path] = e.status

    for path, size in (("hello", 40 << 20), ("push", 200 << 20)):
        t = threading.Thread(target=run, args=(path, size))
        t.start()
        pump(60, lambda: not t.is_alive())
        check(out.get(path) != "opened" and out.get(path) != 401,
              f"a {size >> 20} MB message packed small is not opened on '{path}' ({out.get(path)})")
    t = threading.Thread(target=run, args=("push", 30 << 20))
    t.start()
    pump(60, lambda: not t.is_alive())
    check(out.get("push") == 401, f"a large honest push is still read ({out.get('push')})")


# ---- L15-07 ------------------------------------------------------------------------------------------------------
def basemaps():
    xyz = "type=xyz&url=https%3A%2F%2Ftile.openstreetmap.org%2F%7Bz%7D%2F%7Bx%7D%2F%7By%7D.png&zmax=19"
    check(snapshot._remote_ok("wms", xyz), "an XYZ basemap with an encoded address is kept")
    for bad in ("type=xyz&url=file%3A%2F%2F%2FC%3A%2Fsecret", "type=xyz&url=%5C%5Cserver%5Cshare",
                "url=https%3A%2F%2Fx&y=%2Fvsicurl%2F", "type=xyz&url=ftp%3A%2F%2Fx"):
        check(not snapshot._remote_ok("wms", bad), f"still refused: {bad}")


# ---- the shared folder --------------------------------------------------------------------------------------------
def folder_faults():
    drive = os.path.join(root, "drive")
    os.makedirs(drive)
    host.stop_network()
    host.start_host(host.epoch)
    c = rf.use_folder(host, drive)
    c.stop()
    c.sync(force=True)

    wrong = os.path.join(root, "wrong")
    os.makedirs(wrong)
    m = member_node("Folder", "e", copy=False)
    m.store.put("folder_carrier", drive)
    working = rf.use_folder(m, drive)
    working.stop()
    working.start(3600)
    try:
        rf.use_folder(m, wrong)
        check(False, "a folder without the room is refused")
    except rf.FolderError:
        check(True, "a folder without the room is refused")
    check(rf.current() is working and working.timer is not None,
          "and the folder that was working goes on being read")

    # the member can read the folder and not write to it
    real_writes = rf._perform_writes

    def refuse(*a, **k):
        raise PermissionError("read only")

    working.stop()
    rf._CARRIER[0] = None
    rf._perform_writes = refuse
    m.store.queue(m._op("L1", 1, "put", None, {"g": None, "a": {}}))
    mc = rf.FolderCarrier(m, drive)
    # the worker's round: what waits to be written goes with the scan
    mc._pending = mc._build_writes(force=True)
    mc.sync(force=True)
    check(mc.status["devices"] > 0,
          f"a folder that cannot be written is still read ({mc.status['state']}, {mc.status['devices']})")
    check(mc.status["error"] != "" and mc.status["state"] != "ok", f"and the fault is said ({mc.status['state']})")
    check(m.store.outbox_op is not None and len(m.store.outbox(10)) == 1, "nothing is marked as sent")
    rf._perform_writes = real_writes

    # a welcome survives a write that failed
    hc = rf.FolderCarrier(host, drive)
    from biruni.secure import crypto

    xpub = crypto.box_public(crypto.hkdf(b"x" * 32, b"t", b"t")).hex()
    hc._pending_welcomes = [("f" * 32, xpub, "refused", "join", None)]
    hc._keep_welcomes()   # as every place that queues one does
    rf._perform_writes = refuse
    hc.sync(force=True)
    hc.sync(force=True)
    rf._perform_writes = real_writes
    hc2 = rf.FolderCarrier(host, drive)   # ... and a restart of the program
    hc2.sync(force=True)
    mine = os.listdir(hc2.my_dir())
    check(any(n.startswith("welcome-" + "f" * 16) for n in mine), f"the welcome is written later ({mine})")

    # a take-over whose package cannot be unpacked deletes nothing
    m.store.append({"uid": "kept-op", "layer": "L1", "fid": 1, "kind": "put", "ver": 1, "state": {}, "epoch": 1,
                    "author": m.me_id, "name": "x", "ts": 1.0, "prev": None, "sig": None, "note": None})
    real_extract = rf.extract_base

    def broken(*a, **k):
        raise OSError("disk full")

    rf.extract_base = broken
    try:
        mc._apply_takeover({"marker": {"maker": host.me_id, "at": 0}, "welcome": {"base": {}}, "parts": None})
    except OSError:
        pass
    rf.extract_base = real_extract
    check(m.store.has("kept-op"), "a take-over that cannot unpack the new copy deletes no record")
    m.shutdown()


# ---- L15-04 ------------------------------------------------------------------------------------------------------
def room_again():
    host.store.put("closed", False)
    host.store.put("since", 77)
    host.store.put("role", "member")
    host.store.queue({"uid": "old-unsent", "layer": "L1", "fid": 1, "kind": "put"})
    session.close_room(host, forget=True)
    again = session.open_room([hl], "New room", approve=False)
    st = again.store
    check(not st.get("closed") and not st.get("since") and not st.outbox(10) and st.get("role") == "host",
          f"a new room on the same map starts clean ({st.get('closed')}, {st.get('since')})")
    folder = os.path.dirname(st.path)
    old = [n for n in os.listdir(folder) if n.startswith("room-") and n.endswith(".sqlite")]
    check(bool(old), "the old record is kept aside")
    if old:
        con = sqlite3.connect(os.path.join(folder, old[0]))
        check(con.execute("SELECT COUNT(*) FROM outbox WHERE uid='old-unsent'").fetchone()[0] == 1,
              "with its unsent change in it")
        con.close()
    session.close_room(again)


section("locked member file (L14-03)", locked_member)
section("locked host file (L14-03)", locked_host)
section("one rejoin (L14-02)", one_rejoin)
section("no election (R2-1)", never_elects)
section("cut network, two instances (R2-1)", cut_network)
section("later stream wins (R2-1)", later_stream_wins)
section("outside host asks relays (R2-1)", outside_host_asks_relays)
section("renamed column (R2-3)", renamed_column)
section("held deletions (L14-09, L14-15)", held_deletions)
section("small bomb (B3)", small_bomb)
section("basemaps (L15-07)", basemaps)
section("shared folder (R2-7, R2-8, L14-06, L14-07)", folder_faults)
section("room again (L15-04)", room_again)

print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
