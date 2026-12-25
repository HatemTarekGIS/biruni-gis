r"""Proof 13: the engine's room road gives exactly what the previous merge of a team room gave.

1. 20,000 random triples (every shape type, Z and M, curves, edits that meet, rules, ranks):
   team.merge._merge_feature_before and merge3.roads.room.merge_feature return the same state and conflict items,
   the WKB text included.
2. Real Hub, Store and GeoPackage: random sequences of changes from three members with stale versions, decided with
   the road "room" off and on: the same stream, file and conflicts.
3. Insertions on the closing edge of a ring whose two sides start at different points: the same as before.

Run:  engine\bin\python-qgis.bat tests\test_merge3_room_equal.py
"""
import json
import os
import random
import sys
import tempfile
import uuid

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.environ.get("QGIS_CUSTOM_CONFIG_PATH") or tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

import merge3_room_random as rnd  # noqa: E402
from biruni import merge3  # noqa: E402
from biruni.merge3.roads import room  # noqa: E402
from biruni.secure import crypto  # noqa: E402
from biruni.team import code as codes, features, merge, rules  # noqa: E402
from biruni.team.hub import Hub, sign_body  # noqa: E402
from biruni.team.store import Store  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


# ---- 1. triples ------------------------------------------------------------------------------------------------
N = int(os.environ.get("ROOM_TRIPLES", 20000))
differ, counts = [], {"conflict": 0, "nodes": 0, "joined": 0, "raised": 0}
for seed in range(N):
    args = rnd.triple(seed)
    before = rnd.outcome(merge._merge_feature_before, args)
    after = rnd.outcome(room.merge_feature, args)
    if before != after:
        differ.append(seed)
        if len(differ) <= 4:
            print(f"  seed {seed}: {args}\n    before {before}\n    after  {after}")
    if before.startswith("raised"):
        counts["raised"] += 1
        continue
    state, conflicts = json.loads(before)
    counts["conflict"] += bool(conflicts)
    counts["nodes"] += any(c.get("nodes") for c in conflicts)
    counts["joined"] += state["g"] not in (args[1].get("g"), args[2].get("g"))
print(f"  {counts}")
check(not differ, f"{N} random triples: identical states and conflict items (differ: {differ[:10]})")
check(counts["conflict"] > N // 10 and counts["nodes"] > N // 200 and counts["joined"] > N // 50,
      "the random triples reach conflicts, corner clashes and joined shapes")

# ---- 2. the real host, road off and on ---------------------------------------------------------------------------
root = tempfile.mkdtemp()


def person(name, n, rank):
    seed = f"{n:02x}" * 32
    return {"id": f"{n:x}" * 32, "name": name, "seed": seed, "pub": crypto.public_key(bytes.fromhex(seed)).hex(),
            "rank": rank, "rights": {}, "token": None, "state": "in"}


admin, mona, sami, tarek = people = [person("Admin", 1, 0), person("Mona", 2, 1), person("Sami", 3, 2),
                                     person("Tarek", 4, 3)]
FIELDS = ["owner", "area", "count"]
ROOM_RULES = [None, {"owner": "authority", "area": "max", "count": "sum"}, {"owner": "ask", "area": "min"},
              {"owner": "last"}]


def make_layer(name):
    path = os.path.join(root, name + ".gpkg")
    mem = QgsVectorLayer("Polygon?crs=EPSG:32638&field=owner:string&field=area:double&field=count:integer",
                         "Parcels", "memory")
    fs = []
    for i in range(3):
        f = QgsFeature(mem.fields())
        f.setAttributes(["x", 100.0, 5])
        x = i * 40
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({x} 0,{x + 5} 0,{x + 10} 0,{x + 10} 10,{x + 5} 10,{x} 10,{x} 0))"))
        fs.append(f)
    mem.dataProvider().addFeatures(fs)
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.layerName = "GPKG", "parcels"
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsCoordinateTransformContext(), o)
    return QgsVectorLayer(path + "|layername=parcels", "Parcels", "ogr")


def make_hub(name, constitution):
    st = Store(os.path.join(root, name + ".sqlite"))
    for p in people[1:]:
        st.save_member(dict(p))
    if constitution is not None:
        st.put(rules.CKEY, constitution)
    lyr = make_layer(name)
    return Hub(st, codes.RoomKeys(codes.new_code()), {"L1": lyr}, dict(admin, rights={"L1": "edit"})), lyr


def edit_state(r, st):
    g = QgsGeometry()
    g.fromWkb(bytes.fromhex(st["g"]))
    ring = [(v.x(), v.y()) for v in g.vertices()][:-1]
    a = dict(st["a"])
    how = r.random()
    if how < 0.75:
        for _ in range(r.choice((1, 1, 2))):
            i = r.randrange(len(ring))
            op = r.choice(("move", "move", "move", "insert", "delete", "rotate"))
            if op == "move":
                ring[i] = (ring[i][0] + r.choice((-1.0, 1.0, 2.0)), ring[i][1] + r.choice((-1.0, 0.0, 1.0)))
            elif op == "insert":
                i = r.choice((0, len(ring), i))
                p, q = ring[i - 1], ring[i % len(ring)]
                ring.insert(i, ((p[0] + q[0]) / 2 + r.choice((0.0, 0.5)), (p[1] + q[1]) / 2 + r.choice((-0.5, 0.5))))
            elif op == "delete" and len(ring) > 3:
                del ring[i]
            elif op == "rotate":
                ring = ring[i:] + ring[:i]
    if how > 0.55:
        name = r.choice(FIELDS)
        a[name] = {"owner": r.choice(("a", "b", None)), "area": r.choice((1.0, 2.5, 500.0, None)),
                   "count": r.choice((1, 2, 30, None))}[name]
    text = ", ".join(f"{x!r} {y!r}" for x, y in ring + ring[:1])
    return {"g": bytes(QgsGeometry.fromWkt(f"POLYGON(({text}))").asWkb()).hex(), "a": a}


def sequence(seed, hub, lyr):
    """Changes by three members, each made on a state that may be several changes old; -> what the room holds."""
    r = random.Random(seed)
    fids = sorted(f.id() for f in lyr.getFeatures())
    seen = {(p["id"], fid): (features.stored_state(lyr, fid), 0) for p in people[1:] for fid in fids}
    results = []
    for n in range(14):
        who, fid = r.choice(people[1:]), r.choice(fids)
        if r.random() < 0.35:
            seen[who["id"], fid] = (features.stored_state(lyr, fid), hub.store.version("L1", fid))
        base, ver = seen[who["id"], fid]
        if base is None:
            continue
        kind = "del" if r.random() < 0.04 else "put"
        state = None if kind == "del" else edit_state(r, base)
        op = {"uid": f"{seed}-{n}", "layer": "L1", "fid": fid, "kind": kind, "base_ver": ver, "base": base,
              "state": state, "author": who["id"], "name": who["name"], "ts": 1.0 + n}
        op["sig"] = crypto.sign(bytes.fromhex(who["seed"]), sign_body(op)).hex()
        res = hub.apply_remote(op, hub._member(who["id"]))
        results.append([res.get("status"), res.get("conflicts"), res.get("why")])
        if state is not None:
            seen[who["id"], fid] = (state, ver + 1)
    stream = [[e["uid"], e["kind"], e["state"], e["note"]] for e in hub.store.since(0, 1000)]
    return json.dumps([results, stream, [features.stored_state(lyr, f) for f in fids]], sort_keys=True)


SEQ = int(os.environ.get("ROOM_SEQUENCES", 60))
differ, merged_total, conflicts_total = [], 0, 0
for seed in range(SEQ):
    c = ROOM_RULES[seed % len(ROOM_RULES)]
    signed = None if c is None else rules.make_constitution(admin["seed"], admin["id"], {"L1": c}, 1)
    got = []
    for way in ("old", "new"):
        merge3.set_enabled("room", way == "new")
        hub, lyr = make_hub(f"{way}{seed}", signed)
        got.append(sequence(seed, hub, lyr))
        hub.store.close()
    if got[0] != got[1]:
        differ.append(seed)
    merged_total += got[0].count('"merged"')
    conflicts_total += sum(1 for x in json.loads(got[0])[0] if x[1])
merge3.set_enabled("room", True)
check(not differ, f"{SEQ} sequences on a real host: same results, stream and file both ways (differ: {differ[:8]})")
check(merged_total > SEQ and conflicts_total > SEQ, f"... with joins ({merged_total}) and conflicts ({conflicts_total})")
check(not merge3._errors, f"the new way never fell back to the previous one ({merge3._errors})")

# ---- 3. the closing edge -------------------------------------------------------------------------------------------
hx = rnd.hexwkb
base = {"g": hx("POLYGON((0 0,10 0,10 10,0 10,0 0))"), "a": {}}
cases = {"one inserts after the last point, the other starts at its own new point, both on the closing edge":
         ("POLYGON((0 0,10 0,10 10,0 10,-1 7,0 0))", "POLYGON((-1 3,0 0,10 0,10 10,0 10,-1 3))"),
         "the same two points the other way round":
         ("POLYGON((0 0,10 0,10 10,0 10,-1 3,0 0))", "POLYGON((-1 7,0 0,10 0,10 10,0 10,-1 7))")}
for label, (mine, theirs) in cases.items():
    args = (base, {"g": hx(mine), "a": {}}, {"g": hx(theirs), "a": {}})
    before, after = rnd.outcome(merge._merge_feature_before, args), rnd.outcome(room.merge_feature, args)
    state, conflicts = json.loads(after)
    g = QgsGeometry()
    g.fromWkb(bytes.fromhex(state["g"]))
    print(f"  {label}: {g.asWkt()} conflicts={len(conflicts)} valid={g.isGeosValid()}")
    check(before == after, label + ": as before")
    check(conflicts or g.isGeosValid(), label + ": never an invalid shape without a conflict")

# ---- the switch and the fallback -----------------------------------------------------------------------------------
args = rnd.triple(5)
want = rnd.outcome(merge._merge_feature_before, args)
real = room.merge_feature


def boom(*_a):
    raise RuntimeError("injected")


room.merge_feature = boom
check(rnd.outcome(merge.merge_feature, args) == want and merge3._errors.get("room") == 1,
      "an error in the engine gives the previous way")
merge.merge_feature(*args)
merge.merge_feature(*args)
check(not merge3.enabled("room"), "three errors switch the room road off for the session")
room.merge_feature = real
merge3.set_enabled("room", True)
check(merge3.enabled("room") and rnd.outcome(merge.merge_feature, args) == want, "switched on again")

print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
