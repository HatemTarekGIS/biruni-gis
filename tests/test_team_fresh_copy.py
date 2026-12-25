r"""A fresh copy of a room's files (after a change of host) and what this computer already knew:

* its own last edit, known to its log but made part of the new host's stream after the copy was taken, is written into
  the copy (it was skipped as known, and stayed missing on the computer of the one who made it);
* a map closed without saving after that opens the fresh files, not the ones from before (the changes between the two
  were missing for good); a layer the user moved elsewhere is left alone; a room from an earlier version is joined anew.

Run:  engine\bin\python-qgis.bat tests\test_team_fresh_copy.py
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from biruni.team import code as codes, features, session  # noqa: E402
from biruni.team.node import Node  # noqa: E402
from biruni.team.store import Store  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


root = tempfile.mkdtemp()


def make(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mem = QgsVectorLayer("Polygon?crs=EPSG:32638&field=owner:string", "Parcels", "memory")
    for i in range(3):
        f = QgsFeature(mem.fields())
        f.setAttributes([f"start {i + 1}"])
        x = i * 20
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({x} 0,{x + 10} 0,{x + 10} 10,{x} 10,{x} 0))"))
        mem.dataProvider().addFeatures([f])
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName = "GPKG"
    o.layerName = "parcels"
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsCoordinateTransformContext(), o)


def layer(path):
    return QgsVectorLayer(path + "|layername=parcels", "Parcels", "ogr")


def owners(lyr):
    return [f["owner"] for f in sorted(lyr.dataProvider().getFeatures(), key=lambda f: f.id())]


def shown(lyr):
    return os.path.normcase(os.path.realpath(lyr.source().split("|")[0]))


def same(lyr, path):
    return shown(lyr) == os.path.normcase(os.path.realpath(path))


def entry(uid, seq, fid, state, prev, ver, author="b" * 32):
    return {"uid": uid, "seq": seq, "epoch": 2, "author": author, "name": "n", "ts": 1.0 + (seq or 0), "layer": "L1", "fid": fid,
            "kind": "put", "state": state, "prev": prev, "ver": ver, "sig": "", "note": None}


old = os.path.join(root, "parcels.gpkg")
fresh = os.path.join(root, "data", "20270102-000000", "1_parcels.gpkg")
for p in (old, fresh):
    make(p)
st = Store(session.store_path(root))
st.put("layers", {"L1": {"table": "parcels", "layer_id": "x", "name": "Parcels"}})
st.put("role", "member")
ME = "a" * 32
node = Node(st, codes.RoomKeys(codes.new_code()), {"id": ME, "seed": "a" * 64, "name": "Hana"})
lyr = layer(old)
node.attach_layers({"L1": lyr})


def with_owner(fid, text):
    s = features.stored_state(lyr, fid)
    return dict(s, a=dict(s["a"], owner=text))


# this computer was the host: two edits are in its log and its file, the second never reached anybody
e1 = entry("u1", None, 1, with_owner(1, "both know"), features.stored_state(lyr, 1), 1, ME)
e2 = entry("u2", None, 2, with_owner(2, "only mine"), features.stored_state(lyr, 2), 1, ME)
for e in (e1, e2):
    features.write_state(lyr, e["fid"], e["state"])
    st.append(e)

# the new host's copy was made before u2 entered its stream (number 4)
copy = layer(fresh)
features.write_state(copy, 1, e1["state"])
del copy
node.rebase({"epoch": 2, "sid": "s2", "name": "R", "members": []},
            {"folder": os.path.dirname(fresh), "head": 2, "versions": [("L1", 1, 1)],
             "layer_files": {"L1": "1_parcels.gpkg"}, "extra": {}, "lww": None})
check(same(lyr, fresh) and owners(lyr) == ["both know", "start 2", "start 3"], "the layer shows the fresh copy")
third = entry("u3", 3, 3, with_owner(3, "new host"), features.stored_state(lyr, 3), 1)
own = dict(e2, seq=4)
node.apply_entries([third, own])
check(owners(lyr) == ["both know", "only mine", "new host"], f"this computer's own last edit is written into it {owners(lyr)}")
rows = st.since(0)
check([r["uid"] for r in rows] == ["u1", "u3", "u2"], "the log holds each entry once, in the stream's order")
later = entry("u5", 5, 2, with_owner(2, "newer"), with_owner(2, "only mine"), 2)
node.apply_entries([later])
node.apply_entries([own, third])
check(owners(lyr)[1] == "newer", "brought a second time, it no longer replaces what came after it")
check(st.version("L1", 2) == 2, "and the versions follow")
node.apply_entries([dict(e1, seq=1)])
check(owners(lyr)[0] == "both know" and len(st.since(0)) == 4, "an entry the copy already holds is still skipped")
node.detach_layers()

# the map is closed without saving: the project still names the file from before
again = layer(old)
session.use_current_files(st, {"L1": again}, root)
check(same(again, fresh) and owners(again)[1] == "newer", "a map closed without saving opens the fresh files")
check(st.get("sid") == "s2", "and follows the same stream")
elsewhere = os.path.join(root, "moved", "parcels.gpkg")
make(elsewhere)
moved = layer(elsewhere)
session.use_current_files(st, {"L1": moved}, root)
check(same(moved, elsewhere) and st.get("sid") == "s2", "a layer moved to another file since is left alone")

# the whole room's folder is moved to another place
other = os.path.join(tempfile.mkdtemp(), "room")
shutil.copytree(os.path.join(root, "data"), os.path.join(other, "data"))
shutil.copy(old, other)
far = layer(os.path.join(other, "parcels.gpkg"))
session.use_current_files(st, {"L1": far}, other)
check(same(far, os.path.join(other, "data", "20270102-000000", "1_parcels.gpkg")), "also after the room's folder was moved")
gone = os.path.join(other, "gone")
os.makedirs(gone)
shutil.copy(old, gone)
lost = layer(os.path.join(gone, "parcels.gpkg"))
session.use_current_files(st, {"L1": lost}, gone)
check(lost.isValid() and st.get("sid") == "copy again", "the fresh files are gone: the room is joined in full")

# a room followed by a version that kept no note of its files
st.put("current_files", None)
st.put("sid", "s2")
session.use_current_files(st, {"L1": layer(old)}, root)
check(st.get("sid") == "s2", "a copy that is not complete proves nothing")
with open(os.path.join(os.path.dirname(fresh), "versions.json"), "w") as fh:
    fh.write("{}")
session.use_current_files(st, {"L1": layer(fresh)}, root)
check(st.get("sid") == "s2", "an earlier version's room that shows its newest copy is left as it is")
session.use_current_files(st, {"L1": layer(old)}, root)
check(st.get("sid") == "copy again", "one that shows an older copy is joined in full")
st.put("sid", "s2")
st.put("role", "host")
session.use_current_files(st, {"L1": layer(old)}, root)
check(st.get("sid") == "s2", "a host is never sent to join")

print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
