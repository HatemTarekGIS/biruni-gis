r"""T-junction edits respect the member's area and the locks (S3 item 10), and the change log's CSV cells are guarded
against formulas (a cell that starts with = + - @ is read by a spreadsheet as a formula).

A corner of parcel 1 that lies on the edge of a big neighbour (no vertex there) used to move that neighbour - a
parcel locked by someone else, or outside the member's area of work - because only the neighbours that SHARE the
vertex were checked.

Run:  engine\bin\python-qgis.bat tests\test_team_s3_tjunction.py
"""
import os
import sys
import tempfile
import uuid

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from biruni.secure import crypto  # noqa: E402
from biruni.team import area, changelog, code as codes, features  # noqa: E402
from biruni.team.hub import Hub, sign_body  # noqa: E402
from biruni.team.store import Store  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def person(name, n, rank):
    seed = f"{n:02x}" * 32
    return {"id": f"{n:x}" * 32, "name": name, "seed": seed, "pub": crypto.public_key(bytes.fromhex(seed)).hex(),
            "rank": rank, "rights": {}, "token": None, "state": "in"}


admin, mona, tarek = person("Admin", 1, 0), person("Mona", 2, 1), person("Tarek", 3, 2)
root = tempfile.mkdtemp()


def make(name):
    path = os.path.join(root, name + ".gpkg")
    mem = QgsVectorLayer("Polygon?crs=EPSG:32638&field=owner:string", "Parcels", "memory")
    for wkt in ("POLYGON((0 0,10 0,10 10,0 10,0 0))",             # parcel 1: Mona's
                "POLYGON((10 -5,20 -5,20 15,10 15,10 -5))"):      # parcel 2: a big neighbour, no vertex at (10, 0) or (10, 10)
        f = QgsFeature(mem.fields())
        f.setAttributes(["x"])
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        mem.dataProvider().addFeatures([f])
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.layerName = "GPKG", "parcels"
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsCoordinateTransformContext(), o)
    lyr = QgsVectorLayer(path + "|layername=parcels", "Parcels", "ogr")
    st = Store(os.path.join(root, name + ".sqlite"))
    for p in (admin, mona, tarek):
        if p["id"] != admin["id"]:
            st.save_member(dict(p))
    hub = Hub(st, codes.RoomKeys(codes.new_code()), {"L1": lyr}, dict(admin, rights={"L1": "edit"}))
    return hub, lyr, st


def move_corner(hub, lyr):
    fids = sorted(f.id() for f in lyr.getFeatures())
    base = features.stored_state(lyr, fids[0])
    g = bytes(QgsGeometry.fromWkt("POLYGON((0 0,10 0,11 11,0 10,0 0))").asWkb()).hex()
    state = {"g": g, "a": dict(base["a"])}
    op = {"uid": uuid.uuid4().hex, "layer": "L1", "fid": fids[0], "kind": "put", "base_ver": 0, "base": base,
          "state": state, "author": mona["id"], "name": "Mona", "ts": 1.0}
    op["sig"] = crypto.sign(bytes.fromhex(mona["seed"]), sign_body(op)).hex()
    r = hub.apply_remote(op, hub._member(mona["id"]))
    return r, fids


def wkb_pts(lyr, fid):
    g = QgsGeometry()
    g.fromWkb(bytes.fromhex(features.stored_state(lyr, fid)["g"]))
    return {(round(v.x(), 2), round(v.y(), 2)) for v in g.vertices()}


# the control: nothing in the way - the neighbour's edge follows the corner (as before)
hub, lyr, st = make("free")
r, fids = move_corner(hub, lyr)
check((11.0, 11.0) in wkb_pts(lyr, fids[1]), "nothing in the way: the neighbour's edge follows the corner")

# a neighbour locked by someone else
hub, lyr, st = make("locked")
fids = sorted(f.id() for f in lyr.getFeatures())
st.put("locks", {f"L1:{fids[1]}": tarek["id"]})
before = wkb_pts(lyr, fids[1])
r, _ = move_corner(hub, lyr)
check(wkb_pts(lyr, fids[1]) == before, "a neighbour locked by someone else is not changed by a corner that lies on its edge")
check(any("locked" in f for f in r.get("flags", [])), f"... and the corner is pinned and said so ({r.get('flags')})")

# a neighbour outside the member's area of work
hub, lyr, st = make("area")
fids = sorted(f.id() for f in lyr.getFeatures())
mine = area.make([QgsGeometry.fromWkt("POLYGON((-1 -1,12 -1,12 12,-1 12,-1 -1))")], lyr.crs())
st.save_member(dict(mona, rights={"L1": "edit", area.KEY: mine}))
hub._areas._cache.clear()
before = wkb_pts(lyr, fids[1])
r, _ = move_corner(hub, lyr)
check(wkb_pts(lyr, fids[1]) == before, "a neighbour outside the member's area is not changed by a corner on its edge")
check(any("pinned" in f for f in r.get("flags", [])), f"... and the corner is pinned and said so ({r.get('flags')})")

# ---- the change log's CSV --------------------------------------------------------------------------------------------------
check(changelog.cell("=HYPERLINK(\"http://x\")") == "'=HYPERLINK(\"http://x\")" and changelog.cell("+1+1") == "'+1+1"
      and changelog.cell("-2") == "'-2" and changelog.cell("@SUM(A1)") == "'@SUM(A1)",
      "a cell that starts with = + - or @ is made text (a quote in front)")
check(changelog.cell("\t=1") == "'\t=1" and changelog.cell("\r=1") == "'\r=1", "... also after a tab or a return")
check(changelog.cell("Parcel 7") == "Parcel 7" and changelog.cell(12) == 12 and changelog.cell(None) == "" and changelog.cell("") == "",
      "a normal cell is not touched")
check(changelog.cell("حي النخيل") == "حي النخيل", "an Arabic cell is not touched")
import csv  # noqa: E402
import io  # noqa: E402

buf = io.StringIO()
w = csv.writer(buf)
w.writerow([changelog.cell(x) for x in ("=cmd|' /C calc'!A0", "ok")])
check(buf.getvalue().startswith("'=cmd"), "the written row carries the guarded cell")

import types  # noqa: E402


class FakeStore:
    def since(self, seq, n):
        rows = [{"seq": 1, "ts": 1700000000.0, "name": "=HYPERLINK(\"http://evil\")", "layer": "L1", "fid": 4, "kind": "put",
                 "note": "@SUM(1)", "sig": "ab"},
                {"seq": 2, "ts": 1700000060.0, "name": "Mona", "layer": "L1", "fid": 5, "kind": "del", "note": None, "sig": None}]
        return [r for r in rows if r["seq"] > seq]


out = os.path.join(root, "log.csv")
n_rows = changelog.write_log(types.SimpleNamespace(store=FakeStore(), layers={}), out)
with open(out, encoding="utf-8-sig", newline="") as f:
    got = list(csv.reader(f))
check(n_rows == 2 and got[1][2].startswith("'=HYPERLINK") and got[1][6] == "'@SUM(1)" and got[2][2] == "Mona" and got[0][0] == "seq",
      f"the written log has its formulas made text and the rest as it was ({got[1][2:7]})")

print("FAILED: %d" % len(failures) if failures else "ALL PASSED", flush=True)
sys.exit(1 if failures else 0)
