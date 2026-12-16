r"""Two hosts at the same epoch in the shared folder (S3 item 7): the marker's name carries its maker, one rule decides
(the earlier place in the join order, then the smaller id), and the loser steps down and loses nothing.

Before, the marker was  room-0002.bpr  whoever made it: two members that took the room at the same moment wrote the
same name, the last write won, and the other went on as a host that nobody followed.

Also here: the old name is still written (computers of version 0.4.1 read only that), a marker of a member without the
host right never makes the host step down, and a folder member does not take the room by the office election
(tests/test_team_s3_node.py).

Run:  engine\bin\python-qgis.bat tests\test_team_s3_folder.py
"""
import os
import shutil
import sys
import tempfile
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
sys.path.insert(0, HERE)

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry, QgsProject,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from biruni.team import code as codes, features, folder as rf, rules, session  # noqa: E402
from biruni.team.node import Node  # noqa: E402
from biruni.team.store import Store  # noqa: E402
from drivesim import DriveSim  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def pump(seconds, until=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.02)
    return until() if until is not None else True


root = tempfile.mkdtemp()
office = os.path.join(root, "office")
os.makedirs(office)
gpkg = os.path.join(office, "parcels.gpkg")
mem = QgsVectorLayer("Polygon?crs=EPSG:32638&field=owner:string", "Parcels", "memory")
for i in range(4):
    f = QgsFeature(mem.fields())
    f.setAttributes([f"owner {i + 1}"])
    x = i * 20
    f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({x} 0,{x + 10} 0,{x + 10} 10,{x} 10,{x} 0))"))
    mem.dataProvider().addFeatures([f])
o = QgsVectorFileWriter.SaveVectorOptions()
o.driverName = "GPKG"
o.layerName = "parcels"
QgsVectorFileWriter.writeAsVectorFormatV3(mem, gpkg, QgsCoordinateTransformContext(), o)
hl = QgsVectorLayer(gpkg + "|layername=parcels", "Parcels", "ogr")
prj = QgsProject.instance()
prj.addMapLayer(hl)
prj.setCrs(hl.crs())
prj.write(os.path.join(office, "office.qgz"))

A = session.open_room([hl], "Tie", approve=False)
code = session.room_code(A)
real_identity = session.identity


def join(ident, where):
    session.identity = lambda: dict(ident)
    box = {}
    t = threading.Thread(target=lambda: box.update(session.join_steps(code, os.path.join(root, where),
                                                                      lambda *a: None)))
    t.start()
    pump(60, lambda: not t.is_alive())
    session.identity = real_identity
    snap = box["snap"]
    lyr = QgsVectorLayer(os.path.join(snap["folder"], snap["layer_files"]["L1"]) + "|layername=parcels",
                         ident["name"], "ogr")
    st = Store(os.path.join(box["folder"], ".biruni", "team", "room.sqlite"))
    st.put("layers", box["hello"]["room"]["layers"])
    st.put("since", snap["head"])
    st.put("block", box["hello"]["block"])
    st.put("sid", box["hello"]["room"].get("sid"))
    st.put("roster", box["hello"]["room"].get("members") or [])
    st.set_versions([tuple(v) for v in snap["versions"]])
    n = Node(st, codes.RoomKeys(code), dict(ident))
    n.roster = st.get("roster")
    n.attach_layers({"L1": lyr})
    n.start_member(box["address"], box["hello"]["member"])
    return n, lyr


B, bl = join({"id": "b" * 32, "seed": "1" * 64, "name": "Badr"}, "badr")
C, cl = join({"id": "c" * 32, "seed": "2" * 64, "name": "Celine"}, "celine")
pump(8, lambda: len(A.hub.roster()) == 3 and len(B.roster) == 3 and len(C.roster) == 3)
for n in (B, C):
    n.stop_network()
    n._tick.stop()
    n._pres_timer.stop()
    n.state = "reconnecting"

views = {n: os.path.join(root, "views", n) for n in ("A", "B", "C")}
for p in views.values():
    os.makedirs(p)
sim = DriveSim(views)
rf.create_room_folder(A, views["A"])
for n, v in ((A, "A"), (B, "B"), (C, "C")):
    n.store.put("folder_carrier", views[v])
sim.step()
ac, bc, cc = (rf.FolderCarrier(A, views["A"]), rf.FolderCarrier(B, views["B"]), rf.FolderCarrier(C, views["C"]))
ac.sync(force=True)
sim.step()
bc.sync()
cc.sync()

# ---- the names of the markers ---------------------------------------------------------------------------------------------
base_a = rf.room_dir(views["A"], A)
names = sorted(x for x in os.listdir(base_a) if x.endswith(".bpr"))
check(names == ["room-0001-" + A.me_id[:8] + ".bpr", "room-0001.bpr"],
      f"the marker's name carries its maker, and the old name is written too ({names})")

# the owner gives both B and C the host right, then goes away
A.set_host_right(B.me_id, True)
A.set_host_right(C.me_id, True)
ac.sync(force=True)
sim.step()
bc.sync()
cc.sync()
check(B.can_make_host() and C.can_make_host(), "B and C have the host right")

st = features.stored_state(bl, 2)
st["a"]["owner"] = "B before"
B.submit("L1", 2, st)
st = features.stored_state(cl, 3)
st["a"]["owner"] = "C before"
C.submit("L1", 3, st)

# B and C take the room at the same moment: neither has seen the other's marker
check(B.make_me_host(bc) == "ok" and C.make_me_host(cc) == "ok", "B and C both take the room, at the same epoch")
check(B.epoch == 2 and C.epoch == 2, f"both are at epoch 2 ({B.epoch}, {C.epoch})")
sim.step()
base_b = rf.room_dir(views["B"], B)
names = sorted(x for x in os.listdir(base_b) if x.endswith(".bpr") and x.startswith("room-0002"))
check(len([x for x in names if len(x) > len("room-0002.bpr")]) == 2,
      f"each wrote a marker of its own, the two sit side by side ({names})")
roster = [dict(m) for m in B.hub.roster()]
won = rf.read_marker(base_b, B.keys.key, B.keys.tag, roster)
check(won is not None and won["maker"] == B.me_id, "one rule decides: the earlier in the join order (B) holds the room")
check(rf.read_marker(base_b, B.keys.key, B.keys.tag, None)["maker"] == B.me_id, "... also without a roster (the marker carries the rank)")

# the loser (C) sees it and steps down; B stays
bc.sync(force=True)
cc.sync(force=True)
check(B.role == "host" and B.hub is not None, f"the winner stays the host ({B.role})")
check(C.role == "member" and C.hub is None and C.epoch == 2, f"the loser steps down to a member ({C.role}, epoch {C.epoch})")
sim.step()
bc.sync(force=True)
sim.step()
cc.sync(force=True)
ac.sync(force=True)
sim.step()
bc.sync(force=True)
cc.sync(force=True)
ac.sync(force=True)
check(A.role == "member" and A.epoch == 2, f"the owner, back, follows the winner ({A.role}, epoch {A.epoch})")
check(all(features.stored_state(lyr, 2)["a"]["owner"] == "B before" for lyr in (hl, bl, cl)),
      "the winner's own change is in all three copies")
check(all(features.stored_state(lyr, 3)["a"]["owner"] == "C before" for lyr in (hl, bl, cl)),
      "the loser lost nothing: its change before the tie is in all three copies")
st = features.stored_state(cl, 4)
st["a"]["owner"] = "C after"
C.submit("L1", 4, st)
for _ in range(2):
    cc.sync(force=True)
    sim.step()
    bc.sync(force=True)
    sim.step()
    ac.sync(force=True)
    cc.sync(force=True)
check(all(features.stored_state(lyr, 4)["a"]["owner"] == "C after" for lyr in (hl, bl, cl)),
      "... and what the loser edits afterwards reaches everyone through the winner")

# ---- a member without the host right cannot make a host step down ---------------------------------------------------------------
base = rf.room_dir(views["B"], B)
roster = [dict(m) for m in B.hub.roster()]
lookup = lambda cid: next((m for m in roster if m.get("id") == cid), None)  # noqa: E731
refused = []
granted = rf._MemStore({rules.HKEY: B.store.get(rules.HKEY) or []})
m_ok = rf.read_marker(base, B.keys.key, B.keys.tag, roster, store=granted, lookup=lookup, current_epoch=B.epoch,
                      refused=refused, me=B.me_id, host=True)
check(m_ok is not None and m_ok["maker"] == B.me_id and not refused, "the host reads its own marker as the room's")
nobody = rf._MemStore({rules.HKEY: []})      # the owner's list gives no one the host right
m_rogue = rf.read_marker(base, B.keys.key, B.keys.tag, roster, store=nobody, lookup=lookup, current_epoch=B.epoch,
                         refused=refused, me=B.me_id, host=True)
check(m_rogue is not None and m_rogue["maker"] != C.me_id and C.me_id in refused,
      f"a same-epoch marker of a member without the right is refused, it never makes a host step down ({refused})")

for n in (A, B, C):
    n.shutdown()
prj.clear()
shutil.rmtree(root, ignore_errors=True)
print("FAILED: %d" % len(failures) if failures else "ALL PASSED", flush=True)
os._exit(1 if failures else 0)
