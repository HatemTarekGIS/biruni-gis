r"""Proof 14: "newest save wins" with the record of what was replaced (merge3/roads/room.py: overwritten, note_lost).

1. Simulation with the real register rules (team/lww.py) on two and three computers, random clocks and random
   delivery orders: recording changes nothing (same states and registers as without it), everybody converges, and
   every value that is gone without anybody having seen it has a record on its author's computer.
2. Real Node and Store, direct peer apply (peer.take): Mona moves the north edge, Sami the south, either order:
   the loser's computer holds both shapes, "join both" gives the joined shape as a new change all converge to.
3. Real Hub (the host's user loses): fields, deletion, a deleted feature brought back.

Run:  engine\bin\python-qgis.bat tests\test_merge3_lww_record.py
"""
import copy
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
from biruni.merge3.roads import room  # noqa: E402
from biruni.secure import crypto  # noqa: E402
from biruni.team import code as codes, features, lww, peer, rules  # noqa: E402
from biruni.team.hub import Hub  # noqa: E402
from biruni.team.node import Node  # noqa: E402
from biruni.team.store import Store  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def hexwkb(wkt):
    return bytes(QgsGeometry.fromWkt(wkt).asWkb()).hex()


# ---- 1. simulation -----------------------------------------------------------------------------------------------
class Computer:
    def __init__(self, me, start, skew):
        self.me, self.skew = me, skew
        self.live, self.dead, self.regs = copy.deepcopy(start), None, {}
        self.records = []

    def stamp(self, clock):
        top = max(self.regs.values(), default=lww.ZERO)
        return list(max((clock + self.skew, 0), (top[0], top[1] + 1)))

    def apply(self, op, record):
        if record:
            before = copy.deepcopy((self.regs, self.live))
            items = room.overwritten(self.regs, self.live, op, self.me)
            assert (self.regs, self.live) == before, "overwritten is read-only"
            if items:
                self.records.append((copy.deepcopy(self.live), items))
        self.live, self.regs, self.dead, _ = lww.apply(self.regs, self.live, self.dead, op)


def simulate(seed, record):
    r = random.Random(seed)
    names = ["ali", "badr", "carim"][: r.choice((2, 3, 3))]
    value = [0]

    def fresh(reg):
        value[0] += 1
        return hexwkb(f"POINT({value[0]} 1)") if reg == "g" else value[0]

    start = {"g": fresh("g"), "a": {"f": fresh("f"), "h": fresh("h")}}
    pcs = {n: Computer(n, start, r.randint(-3, 3)) for n in names}
    queues = {n: [] for n in names}
    ops, writes = [], []                  # writes: (author, register, value)
    clock, edits = 100, r.randint(2, 8)
    while edits or any(queues.values()):
        ready = [n for n in names if queues[n]]
        if edits and (not ready or r.random() < 0.45):
            clock += r.choice((0, 1, 2))
            name = r.choice(names)
            pc = pcs[name]
            if pc.live is None:
                edits -= 1
                continue
            base = copy.deepcopy(pc.live)
            if r.random() < 0.1:
                state = None
            else:
                state = copy.deepcopy(base)
                for reg in r.sample(["g", "f", "h"], r.choice((1, 1, 2))):
                    if reg == "g":
                        state["g"] = fresh("g")
                    else:
                        state["a"][reg] = fresh(reg)
                    writes.append((name, "g" if reg == "g" else "a:" + reg, state["g"] if reg == "g"
                                   else state["a"][reg]))
            kind = "del" if state is None else "put"
            op = {"uid": f"{seed}-{len(ops)}", "layer": "L1", "fid": 1, "kind": kind, "author": name, "name": name,
                  "base": base, "state": state, "hlc": pc.stamp(clock), "set": lww.make_set(kind, base, state)}
            ops.append(op)
            pc.apply(op, False)
            for other in names:
                if other != name:
                    queues[other].append(op)
            edits -= 1
        elif ready:
            name = r.choice(ready)
            op = queues[name].pop(r.randrange(len(queues[name])))
            pcs[name].apply(op, record)
    return pcs, ops, writes


def reg_value(state, reg):
    return None if state is None else (state["g"] if reg == "g" else state["a"].get(reg[2:]))


def unrecorded(pcs, ops, writes):
    """Writes that are not in the final state, that no later change was made on top of, and that their author has no
    record of."""
    final = next(iter(pcs.values())).live
    out = []
    for author, reg, v in writes:
        if reg_value(final, reg) == v:
            continue
        if any(o["base"] is not None and reg_value(o["base"], reg) == v for o in ops):
            continue
        kept = [reg_value(live, reg) for live, _i in pcs[author].records] \
            + [i["mine"] for _l, items in pcs[author].records for i in items]
        if v not in kept:
            out.append((author, reg, v))
    return out


RUNS = int(os.environ.get("LWW_RUNS", 6000))
diverged, changed_by_record, missing, lost_total, records_total = [], [], [], 0, 0
for seed in range(RUNS):
    pcs, ops, writes = simulate(seed, True)
    plain, _o, _w = simulate(seed, False)
    ends = [(p.live, p.regs) for p in pcs.values()]
    if any(e[0] != ends[0][0] for e in ends):
        diverged.append(seed)
        continue
    if ends != [(p.live, p.regs) for p in plain.values()]:
        changed_by_record.append(seed)
    if unrecorded(pcs, ops, writes):
        missing.append(seed)
    records_total += sum(len(p.records) for p in pcs.values())
    for p in pcs.values():
        p.records = []
    lost_total += len(unrecorded(pcs, ops, writes))
print(f"  {RUNS} runs: {lost_total} values gone unseen, {records_total} records")
check(not diverged, f"the computers converge (seeds {diverged[:8]})")
check(not changed_by_record, f"recording changes no state and no register (seeds {changed_by_record[:8]})")
check(not missing, f"every value gone unseen has a record on its author's computer (seeds {missing[:8]})")
check(lost_total > RUNS // 3, "the runs do lose values")

# ---- people and real computers ---------------------------------------------------------------------------------------
root = tempfile.mkdtemp()


def person(name, n, rank, host=False):
    seed = f"{n:02x}" * 32
    return {"id": f"{n:x}" * 32, "name": name, "seed": seed, "pub": crypto.public_key(bytes.fromhex(seed)).hex(),
            "rank": rank, "rights": {}, "token": None, "state": "in", "host": host}


boss, ali, badr = person("Boss", 1, 0, True), person("Ali", 2, 1), person("Badr", 3, 2)
ROSTER = [{k: p[k] for k in ("id", "name", "pub", "rank", "state", "host")} for p in (boss, ali, badr)]
SETTING = rules.make_peer_apply(boss["seed"], boss["id"], True)
SQUARE = "POLYGON((0 0,10 0,10 10,0 10,0 0))"


def make_layer(name):
    path = os.path.join(root, name + ".gpkg")
    mem = QgsVectorLayer("Polygon?crs=EPSG:32638&field=owner:string&field=area:double", "Parcels", "memory")
    f = QgsFeature(mem.fields())
    f.setAttributes(["x", 100.0])
    f.setGeometry(QgsGeometry.fromWkt(SQUARE))
    mem.dataProvider().addFeatures([f])
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.layerName = "GPKG", "parcels"
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsCoordinateTransformContext(), o)
    return QgsVectorLayer(path + "|layername=parcels", "Parcels", "ogr")


def make_node(who, name):
    st = Store(os.path.join(root, name + ".sqlite"))
    st.put("roster", ROSTER)
    st.put(rules.PKEY, SETTING)
    n = Node(st, codes.RoomKeys(codes.new_code()), {k: who[k] for k in ("id", "seed", "name")})
    n.roster = ROSTER
    n.role = "member"
    lyr = make_layer(name)
    n.layers = {"L1": lyr}
    n.said = []
    n.status.connect(lambda level, text, n=n: n.said.append((level, text)))
    return n, lyr


def fid_of(lyr):
    return next(lyr.getFeatures()).id()


def state_of(lyr):
    return features.stored_state(lyr, fid_of(lyr))


def edit(node, lyr, wkt=None, **attrs):
    """This computer's user changes the feature; -> the change it sends."""
    cur = state_of(lyr)
    new = {"g": hexwkb(wkt) if wkt else cur["g"], "a": dict(cur["a"], **attrs)}
    node.submit("L1", fid_of(lyr), new)
    return None if node.role == "host" else node.store.outbox(100)[-1]


def take(node, who, *ops):
    return peer.take(node, {"maker": who["id"], "ops": [dict(o) for o in ops]})


def ring(lyr):
    g = QgsGeometry()
    g.fromWkb(bytes.fromhex(state_of(lyr)["g"]))
    return {(v.x(), v.y()) for v in g.vertices()}


# ---- 2. two members, north and south --------------------------------------------------------------------------------
NORTH = "POLYGON((0 0,10 0,10 13,0 13,0 0))"
SOUTH = "POLYGON((0 -4,10 -4,10 10,0 10,0 -4))"
for run, first in enumerate(("ali", "badr")):
    a, al = make_node(ali, f"a{run}")
    b, bl = make_node(badr, f"b{run}")
    wait = {"ali": lambda: edit(a, al, NORTH), "badr": lambda: edit(b, bl, SOUTH)}
    second = "badr" if first == "ali" else "ali"
    ops = {first: wait[first]()}
    ops[second] = wait[second]()
    take(a, badr, ops["badr"])
    take(b, ali, ops["ali"])
    check(state_of(al) == state_of(bl), f"{first} saves first: both computers hold the same feature")
    loser, loser_layer, winner = (a, al, b) if first == "ali" else (b, bl, a)
    cs = loser.store.open_conflicts()
    check(len(cs) == 1 and not winner.store.open_conflicts(), "the record is on the loser's computer only")
    item = cs[0]["items"][0] if cs else {}
    mine = hexwkb(NORTH if first == "ali" else SOUTH)
    theirs = hexwkb(SOUTH if first == "ali" else NORTH)
    check(item.get("what") == "geometry" and features.same_geometry(item.get("mine"), mine)
          and features.same_geometry(item.get("theirs"), theirs)
          and features.same_geometry(item.get("base"), hexwkb(SQUARE)) and cs[0]["mode"] == "lww",
          "it holds my shape, the winning shape and the start of the winner")
    check(("conflict", badr["name"] if first == "ali" else ali["name"]) in loser.said, "its user is told")
    take(loser, badr if first == "ali" else ali, ops[second])
    check(len(loser.store.open_conflicts()) == 1, "the same change twice makes one record")
    if not cs:
        continue
    check(loser.resolve(cs[0], True, join=True) is True and not loser.store.open_conflicts(), "join both")
    both = {(0, -4), (10, -4), (10, 13), (0, 13)}
    check(ring(loser_layer) == both, f"... both edges are there ({sorted(ring(loser_layer))})")
    sent = loser.store.outbox(100)[-1]
    take(winner, ali if loser is a else badr, sent)
    check(state_of(al) == state_of(bl) and not winner.store.open_conflicts(),
          "... as an ordinary change everybody converges to, with no record on the other computer")

# fields: mine put back, and the switch off
a, al = make_node(ali, "af")
b, bl = make_node(badr, "bf")
oa = edit(a, al, owner="Ali's", area=120.0)
ob = edit(b, bl, owner="Badr's")
take(a, badr, ob)
take(b, ali, oa)
cs = a.store.open_conflicts()
check(len(cs) == 1 and [(i["what"], i["field"], i["mine"], i["theirs"]) for i in cs[0]["items"]]
      == [("field", "owner", "Ali's", "Badr's")], "a replaced value is recorded; the one nobody touched is not")
check(state_of(al) == state_of(bl) and state_of(al)["a"]["area"] == 120.0, "converged, Ali's area kept")
a.resolve(cs[0], True)
take(b, ali, a.store.outbox(100)[-1])
check(state_of(al) == state_of(bl) and state_of(bl)["a"]["owner"] == "Ali's" and not a.store.open_conflicts(),
      "'keep mine' puts it back as a new change")
check(a._join_both({"layer": "L1", "fid": fid_of(al), "items": [{"what": "field", "field": "owner", "mine": "q"}],
                    "id": 0}) is False, "nothing to join: nothing done")

merge3.set_enabled("room_record", False)
a, al = make_node(ali, "ax")
b, bl = make_node(badr, "bx")
oa = edit(a, al, owner="Ali's")
ob = edit(b, bl, owner="Badr's")
take(a, badr, ob)
take(b, ali, oa)
check(not a.store.open_conflicts() and state_of(al) == state_of(bl), "switched off: no record, the same result")
merge3.set_enabled("room_record", True)

# ---- 3. the host's user loses ------------------------------------------------------------------------------------
boss_node, hl = make_node(boss, "boss")
boss_node.role = "host"
for p in (ali, badr):
    boss_node.store.save_member(dict(p))
boss_node.hub = Hub(boss_node.store, boss_node.keys, boss_node.layers, dict(boss, rights={"L1": "edit"}), 1, boss_node)
boss_node.hub.wall = lambda: peer.wall(boss_node)


def from_member(node, op):
    return boss_node.hub.apply_remote(dict(op), boss_node.hub._member(node.me_id))


def member(who, name):
    n, lyr = make_node(who, name)
    return n, lyr


m, ml = member(ali, "m1")
stale = edit(m, ml, owner="Ali's")          # made before the boss's change reaches Ali, saved after it
edit(boss_node, hl, owner="Boss's")
m2, ml2 = member(badr, "m2")
late = edit(m2, ml2, owner="Badr's")        # newer than the boss's, and made without seeing it
from_member(m, stale)
check(state_of(hl)["a"]["owner"] == "Boss's" and not boss_node.store.open_conflicts(),
      "an older change loses and nothing of the host is lost")
from_member(m2, late)
cs = boss_node.store.open_conflicts()
check(state_of(hl)["a"]["owner"] == "Badr's" and len(cs) == 1 and cs[0]["items"][0]["mine"] == "Boss's",
      "a newer one replaces the host's value: recorded on the host")
check(("conflict", badr["name"]) in boss_node.said, "... and said")
boss_node.store.resolve_conflict(cs[0]["id"])

# the host edits, a member who saw nothing deletes
m, ml = member(ali, "m3")
edit(boss_node, hl, owner="Boss again")
m.submit("L1", fid_of(ml), None)
gone = m.store.outbox(100)[-1]
fid = fid_of(hl)
r = from_member(m, gone)
cs = boss_node.store.open_conflicts()
check(r.get("status") == "ok" and features.stored_state(hl, fid) is None and cs
      and cs[0]["items"][0]["what"] == "deleted" and cs[0]["mine"]["a"]["owner"] == "Boss again",
      "a delete that had not seen the host's edit is recorded with the whole lost feature")
if cs:
    boss_node.resolve(cs[0], True)
    check((features.stored_state(hl, fid) or {}).get("a", {}).get("owner") == "Boss again", "... and it comes back")

# the host deletes, a member's edit made without knowing brings the feature back
m, ml = member(badr, "m4")
boss_node.submit("L1", fid, None)
back = edit(m, ml, owner="still here")
from_member(m, back)
cs = boss_node.store.open_conflicts()
check(features.stored_state(hl, fid) is not None and cs and cs[0]["items"][0]["what"] == "delete",
      "a deletion undone by an edit that had not seen it is recorded")
if cs:
    boss_node.resolve(cs[0], True)
    check(features.stored_state(hl, fid) is None, "... and 'keep mine' deletes it again")

print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
