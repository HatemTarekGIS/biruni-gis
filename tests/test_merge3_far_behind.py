r"""A member 5,000 changes behind with 200 of its own: when they reach the host (its waiting changes, and changes
replayed to a new host) every one of the 200 is in the stream or comes back as a question, with the engine exactly
as with the previous merge.

Run:  engine\bin\python-qgis.bat tests\test_merge3_far_behind.py
"""
import json
import os
import random
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.environ.get("QGIS_CUSTOM_CONFIG_PATH") or tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from biruni import merge3  # noqa: E402
from biruni.secure import crypto  # noqa: E402
from biruni.team import code as codes, features  # noqa: E402
from biruni.team.hub import Hub, _Batch, sign_body  # noqa: E402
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


admin, mona, sami = person("Admin", 1, 0), person("Mona", 2, 1), person("Sami", 3, 2)
PARCELS, BEHIND, OWN = 400, 5000, 200
root = tempfile.mkdtemp()


def make(name):
    path = os.path.join(root, name + ".gpkg")
    mem = QgsVectorLayer("Polygon?crs=EPSG:32638&field=owner:string&field=count:integer", "Parcels", "memory")
    fs = []
    for i in range(PARCELS):
        f = QgsFeature(mem.fields())
        f.setAttributes(["x", 0])
        x, y = (i % 20) * 20, (i // 20) * 20
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({x} {y},{x + 5} {y},{x + 10} {y},{x + 10} {y + 10},"
                                          f"{x + 5} {y + 10},{x} {y + 10},{x} {y}))"))
        fs.append(f)
    mem.dataProvider().addFeatures(fs)
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.layerName = "GPKG", "parcels"
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsCoordinateTransformContext(), o)
    lyr = QgsVectorLayer(path + "|layername=parcels", "Parcels", "ogr")
    st = Store(os.path.join(root, name + ".sqlite"))
    for p in (mona, sami):
        st.save_member(dict(p))
    return Hub(st, codes.RoomKeys(codes.new_code()), {"L1": lyr}, dict(admin, rights={"L1": "edit"})), lyr


def moved(r, st):
    g = QgsGeometry()
    g.fromWkb(bytes.fromhex(st["g"]))
    ring = [(v.x(), v.y()) for v in g.vertices()][:-1]
    a = dict(st["a"])
    if r.random() < 0.8:
        i = r.randrange(len(ring))
        ring[i] = (ring[i][0] + r.choice((-0.25, 0.25)), ring[i][1] + r.choice((-0.25, 0.0, 0.25)))
    else:
        a["owner"] = r.choice("abcdef")
    if r.random() < 0.3:
        a["count"] = r.randint(1, 9)
    text = ", ".join(f"{x!r} {y!r}" for x, y in ring + ring[:1])
    return {"g": bytes(QgsGeometry.fromWkt(f"POLYGON(({text}))").asWkb()).hex(), "a": a}


def op_of(who, uid, fid, base, state, ver, **extra):
    op = {"uid": uid, "layer": "L1", "fid": fid, "kind": "del" if state is None else "put", "base_ver": ver,
          "base": base, "state": state, "author": who["id"], "name": who["name"], "ts": 1.0, **extra}
    op["sig"] = crypto.sign(bytes.fromhex(who["seed"]), sign_body(op)).hex()
    return op


def push(hub, member, ops):
    out = []
    for i in range(0, len(ops), 100):
        batch = _Batch(hub)
        out += [hub.decide_op(dict(o), hub._member(member["id"]), batch) for o in ops[i:i + 100]]
        batch.flush()
    for r in out:
        if isinstance(r, dict):
            r.pop("_entry", None)
    return out


def run(way):
    merge3.set_enabled("room", way == "new")
    r = random.Random(7)
    hub, lyr = make(way)
    fids = sorted(f.id() for f in lyr.getFeatures())
    start = features.stored_states(lyr, fids)
    # the member's own work, made on the room as it was 5,000 changes ago (its own later changes build on earlier ones)
    mine, state = [], dict(start)
    vers = {f: 0 for f in fids}
    for n in range(OWN):
        fid = r.choice(fids[:150])
        new = None if r.random() < 0.02 else moved(r, state[fid]) if state[fid] else None
        if new is None and state[fid] is None:
            fid = next(f for f in fids if state[f])
            new = moved(r, state[fid])
        mine.append(op_of(mona, f"mine-{n}", fid, state[fid], new, vers[fid], **({"replay": True} if n < 100 else {})))
        state[fid], vers[fid] = new, vers[fid] + 1
    # meanwhile the room goes on
    cur, ver = dict(start), {f: 0 for f in fids}
    ops = []
    for n in range(BEHIND):
        fid = r.choice(fids)
        new = None if r.random() < 0.001 else moved(r, cur[fid]) if cur[fid] else None
        if cur[fid] is None:
            continue
        ops.append(op_of(sami, f"room-{n}", fid, cur[fid], new, ver[fid]))
        cur[fid], ver[fid] = new, ver[fid] + 1
    push(hub, sami, ops)
    results = push(hub, mona, mine)
    missing = [o["uid"] for o, res in zip(mine, results)
               if not (hub.store.has(o["uid"]) or res.get("conflicts") or res.get("gone"))]
    asked = sum(1 for res in results if res.get("conflicts"))
    stream = [[e["uid"], e["kind"], e["state"]] for e in hub.store.since(0, 100000) if e["author"] == mona["id"]]
    record = json.dumps([[res.get("status"), res.get("why"), res.get("conflicts")] for res in results] + stream,
                        sort_keys=True)
    head = hub.store.head()
    hub.store.close()
    return missing, asked, len(stream), head, record


old, new = run("old"), run("new")
merge3.set_enabled("room", True)
print(f"  stream {new[3]} changes; of the {OWN}: {new[2]} in the stream, {new[1]} asked")
check(new[3] > BEHIND - 100, "the room is about 5,000 changes ahead")
check(not new[0], f"each of the {OWN} changes is in the stream or in the questions (missing: {new[0][:8]})")
check(new[1] > 0 and new[2] > 0, "there are joined changes and questions")
check(old == new, "the same as with the previous merge")
check(not merge3._errors, "no fallback")

print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
