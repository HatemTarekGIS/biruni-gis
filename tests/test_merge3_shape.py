r"""merge3/shape.py: the port of team/merge.py checked against the original on random shapes (same result, same
verdict, same clashing corners), the plain validity test against GEOS, sameness, measure, moved and graft.

Run:  engine\bin\python-qgis.bat tests\test_merge3_shape.py
"""
import math
import os
import random
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import merge3_fixtures as fx  # noqa: E402

from qgis.core import QgsGeometry  # noqa: E402

from biruni.merge3 import model, shape, wkb  # noqa: E402
from biruni.team import merge as old  # noqa: E402

failures = []
count = 0


def check(cond, msg):
    global count
    count += 1
    if not cond:
        failures.append(msg)
        if len(failures) <= 30:
            print("FAIL " + msg)


def geos_valid(data):
    g = QgsGeometry()
    g.fromWkb(data)
    return g.isGeosValid()


def canon(data):
    return None if data is None else wkb.write(wkb.read(data))


# ---- random shapes and edits --------------------------------------------------------------------------------------
def star(rng, cx, cy, n, r=10.0, grid=None):
    angles = sorted(rng.uniform(0, 2 * math.pi) for _ in range(n))
    out = []
    for a in angles:
        rad = rng.uniform(0.6, 1.0) * r
        p = (cx + rad * math.cos(a), cy + rad * math.sin(a))
        out.append((round(p[0]), round(p[1])) if grid else p)
    return out


def make(rng, kind, z, m, grid):
    extra = lambda p: p + ((rng.randrange(5) * 1.0,) if z else ()) + ((rng.randrange(5) * 1.0,) if m else ())
    ring = lambda cx, cy, r=10.0: [extra(p) for p in star(rng, cx, cy, rng.randrange(4, 9), r, grid)]
    closed = lambda r: r + r[:1]
    if kind == 1:
        return wkb.Geom(1, z, m, pts=[extra((rng.random(), rng.random()))])
    if kind == 2:
        return wkb.Geom(2, z, m, pts=ring(0, 0))
    if kind == 3:
        return wkb.Geom(3, z, m, rings=[closed(ring(0, 0))] + ([closed(ring(0, 0, 2.0))] if rng.random() < .3 else []))
    child = {4: 1, 5: 2, 6: 3}[kind]
    kids = []
    for i in range(rng.randrange(1, 4)):
        kid = make(rng, child, z, m, grid)
        dx = 40.0 * i
        kid.pts = [(p[0] + dx,) + p[1:] for p in kid.pts]
        kid.rings = [[(p[0] + dx,) + p[1:] for p in r] for r in kid.rings]
        kids.append(kid)
    return wkb.Geom(kind, z, m, kids=kids)


def edit(rng, g, grid):
    """A copy of ``g`` with a few vertices moved, added or removed (sometimes a part or ring too)."""
    g = wkb.read(wkb.write(g))
    seqs = []

    def collect(x):
        if x.type == 3:
            for i, r in enumerate(x.rings):
                seqs.append((x.rings, i, True))
        elif x.type in (1, 2):
            seqs.append((x, "pts", False))
        else:
            for k in x.kids:
                collect(k)

    collect(g)
    for _ in range(rng.choice((0, 1, 1, 1, 2, 3))):
        if not seqs:
            break
        owner, key, closed = rng.choice(seqs)
        pts = list(owner[key] if closed else owner.pts)
        if closed:
            pts = pts[:-1]
        if not pts:
            continue
        i = rng.randrange(len(pts))
        op = rng.choice(("move", "move", "move", "add", "del", "turn"))
        step = lambda v: round(v + rng.choice((-1, 1, 2))) if grid else v + rng.uniform(-1.5, 1.5)
        if op == "move":
            pts[i] = (step(pts[i][0]), step(pts[i][1])) + pts[i][2:]
        elif op == "add" and g.type not in (1, 4):
            a, b = pts[i - 1], pts[i]
            pts.insert(i, (step((a[0] + b[0]) / 2), step((a[1] + b[1]) / 2)) + a[2:])
        elif op == "del" and len(pts) > 2:
            del pts[i]
        elif op == "turn" and closed and rng.random() < .3:
            pts = pts[i:] + pts[:i]
        if closed:
            owner[key] = pts + pts[:1]
        else:
            owner.pts = pts
    if g.type in (5, 6) and rng.random() < .05 and g.kids:
        del g.kids[rng.randrange(len(g.kids))]
    return g


# ---- the port against the original -------------------------------------------------------------------------------
tally = {"joined": 0, "points": 0, "corners": 0, "invalid": 0, "structure": 0}
SEEDS = 6000
for seed in range(SEEDS):
    rng = random.Random(seed)
    kind = rng.choice((1, 2, 3, 3, 3, 4, 5, 6, 6))
    z, m, grid = rng.random() < .25, rng.random() < .1, rng.random() < .4
    b = make(rng, kind, z, m, grid)
    o, t = edit(rng, b, grid), edit(rng, b, grid)
    bb, ob, tb = (bytes(QgsGeometry_from) for QgsGeometry_from in (wkb.write(b), wkb.write(o), wkb.write(t)))
    if rng.random() < .05:
        ob = tb
    # the room's words: mine arrives (our theirs), theirs is in the file (our ours)
    res, ok, nodes = old.merge_geometry_nodes(bb.hex(), tb.hex(), ob.hex())
    new = shape.merge(bb, ob, tb, valid=geos_valid)
    want = None if res is None else bytes.fromhex(res)
    check(canon(new.wkb) == canon(want), f"seed {seed}: result differs from team/merge.py ({new.why})")
    check(new.ok == ok, f"seed {seed}: verdict {new.ok} against {ok} ({new.why})")
    check([(c["base"], c["theirs"], c["ours"]) for c in new.corners] ==
          [(c["base"], c["mine"], c["theirs"]) for c in nodes], f"seed {seed}: corners")
    tally[new.why or "joined"] = tally.get(new.why or "joined", 0) + 1
print(f"port: {SEEDS} seeds (0..{SEEDS - 1}) {tally}")

# ---- the plain validity test against GEOS ----------------------------------------------------------------------
differ, strict, total = [], 0, 0
for seed in range(6000):
    rng = random.Random(seed)
    g = make(rng, rng.choice((3, 3, 6)), False, False, True)
    for _ in range(rng.randrange(3)):
        g = edit(rng, g, True)
    data = wkb.write(g)
    if shape._read(data) is None:
        continue
    total += 1
    mine, theirs = shape.simple_valid(data), geos_valid(data)
    if mine and not theirs:
        differ.append(seed)
    strict += theirs and not mine
print(f"validity: {total} shapes; passed although GEOS refuses: {len(differ)} {differ[:10]}; "
      f"refused although GEOS passes: {strict}")
check(not differ, "simple_valid passes a shape GEOS refuses")

# ---- sameness ----------------------------------------------------------------------------------------------------
T = model.Tol(1e-6)
ring = [(0, 0), (10, 0), (10, 10), (0, 10)]
a = fx.polygon(ring)
check(shape.same(a, fx.polygon(ring[2:] + ring[:2]), T) and shape.same(a, fx.polygon(ring[::-1]), T), "any start")
check(shape.same(a, fx.multi(a), T), "single and multi of one")
check(not shape.same(a, fx.polygon([(0, 0), (10, 0), (10, 10.001), (0, 10)]), T), "a moved point")
check(shape.same(a, fx.polygon([(0, 0), (10, 0), (10, 10 + 5e-7), (0, 10)]), T), "below the tolerance")
za = fx.polygon([p + (1,) for p in ring])
zb = fx.polygon([p + (1,) for p in ring[:-1]] + [(0, 10, 2)])
check(not shape.same(za, zb, T) and shape.same(za, zb, T, z=False), "a height alone")
check(not shape.same(za, a, T) and shape.same(za, a, T, z=False), "heights on one side only")
two = fx.multi(a, fx.square(50, 50))
check(shape.same(two, fx.multi(fx.square(50, 50), a), T), "parts in another order")
check(not shape.same(fx.line([(0, 0), (1, 1)]), fx.line([(1, 1), (0, 0)]), T), "a line's direction counts")
check(shape.same(None, None, T) and not shape.same(a, None, T), "no shape")
check(shape.measure(a) == 100 and shape.measure(fx.polygon(ring, [(1, 1), (2, 1), (2, 2), (1, 2)])) == 99, "area")
check(shape.measure(fx.line([(0, 0), (3, 4)])) == 5 and shape.measure(fx.pt(1, 2)) == 0, "length")
check(abs(shape.moved(a, fx.polygon([(0, 0), (10, 0), (13, 14), (0, 10)])) - 5) < 1e-9, "moved")

# ---- graft -------------------------------------------------------------------------------------------------------
def rings_of(data):
    g = wkb.read(data)
    return g.rings if g.type == 3 else [r for k in g.kids for r in k.rings]


# a lossy image: rounded, no heights, ring turned and started elsewhere, single made multi
def lossy(rng, data, noz):
    g = wkb.read(data)
    out = []
    for r in rings_of(data):
        r = [(round(p[0], 6), round(p[1], 6)) + (() if noz else p[2:]) for p in r[:-1]]
        k = rng.randrange(len(r))
        r = r[k:] + r[:k]
        if rng.random() < .5:
            r = r[::-1]
        out.append(r + r[:1])
    single = wkb.Geom(3, g.z and not noz, False, rings=out)
    if rng.random() < .3:
        return wkb.write(wkb.Geom(6, single.z, False, kids=[single]))
    return wkb.write(single)


for seed in range(3000):
    rng = random.Random(seed)
    z = rng.random() < .5
    pts = [(p[0] + 500000.0, p[1] + 3300000.0) + ((rng.uniform(1, 9),) if z else ()) for p in
           star(rng, 0, 0, rng.randrange(4, 12), 30.0)]
    base = fx.polygon(pts)
    if not shape.simple_valid(base):
        continue
    noz = z and rng.random() < .5
    image = lossy(rng, base, noz)
    got = shape.graft(image, lossy(random.Random(seed + 1), image, False), base, None, model.Tol(1e-6))
    check(not got.changed and got.wkb == base, f"graft seed {seed}: untouched is not the base bit for bit")
    # one point of the copy moved
    g = wkb.read(image)
    r = (g.rings if g.type == 3 else g.kids[0].rings)[0]
    k = rng.randrange(len(r) - 1)
    was = r[k]
    now = (was[0] + rng.uniform(0.01, 0.05), was[1] - rng.uniform(0.01, 0.05)) + was[2:]
    r[k] = now
    if k == 0:
        r[-1] = now
    got = shape.graft(image, wkb.write(g), base, None, model.Tol(1e-6))
    before, after = rings_of(base)[0], rings_of(got.wkb)[0]
    changed = [i for i in range(len(before) - 1) if before[i] != after[i]] if len(before) == len(after) else None
    ok = changed is not None and len(changed) == 1 and after[changed[0]][:2] == now[:2]
    check(got.changed and ok, f"graft seed {seed}: one moved point gives {changed} (noz={noz}, k={k})")
    if ok and z:
        check(got.heights_lost == noz and after[changed[0]][2] == (0.0 if noz else before[changed[0]][2]),
              f"graft seed {seed}: height of the moved point")
    # one point added on an edge, one removed
    for what in ("add", "del"):
        g = wkb.read(image)
        r = (g.rings if g.type == 3 else g.kids[0].rings)[0][:-1]
        k = rng.randrange(len(r))
        if what == "add":
            p, q = r[k - 1], r[k]
            r.insert(k, ((p[0] + q[0]) / 2 + 0.02, (p[1] + q[1]) / 2 + 0.02) + p[2:])
        elif len(r) > 3:
            del r[k]
        else:
            continue
        (g.rings if g.type == 3 else g.kids[0].rings)[0] = r + r[:1]
        got = shape.graft(image, wkb.write(g), base, None, model.Tol(1e-6))
        a_, b_ = set(before[:-1]), set(rings_of(got.wkb)[0][:-1])
        if what == "add":
            check(a_ <= b_ and len(b_ - a_) == 1, f"graft seed {seed}: added point ({len(a_ - b_)} base points lost)")
        else:
            check(b_ <= a_ and len(a_ - b_) == 1, f"graft seed {seed}: removed point ({len(b_ - a_)} points altered)")
        # the result must still be joinable: an unrelated move by the office survives
        office = wkb.read(base)
        ring0 = office.rings[0]
        # a base point both neighbours of which the copy left alone
        lifted = rings_of(got.wkb)[0][:-1]
        n = len(ring0) - 1
        free = [i for i in range(n) if all(ring0[(i + d) % n] in lifted for d in (-2, -1, 0, 1, 2))]
        if free:
            i = rng.choice(free)
            moved = (ring0[i][0] + 0.001, ring0[i][1] + 0.001) + ring0[i][2:]
            ring0[i] = moved
            if i == 0:
                ring0[-1] = moved
            joined = shape.merge(base, wkb.write(office), got.wkb if wkb.read(got.wkb).type == 3 else
                                 wkb.write(wkb.read(got.wkb).kids[0]), valid=lambda _d: True)
            check(joined.ok and moved in rings_of(joined.wkb)[0] and
                  len(rings_of(joined.wkb)[0]) == len(lifted) + 1,
                  f"graft seed {seed}: {what} and an office move do not join ({joined.why}, start {i})")

# heights a program adds to a copy that was sent without them are not dropped silently
flat_image = fx.polygon(ring)
base3 = fx.polygon([p + (4,) for p in ring])
got = shape.graft(flat_image, fx.polygon([p + (0,) for p in ring]), base3, None, T)
check(not got.changed and not got.extra, "zeros added by a program")
got = shape.graft(flat_image, fx.polygon([p + (9,) for p in ring]), base3, None, T)
check(not got.changed and got.extra, "heights given to a copy that had none are reported")
got = shape.graft(flat_image, fx.polygon([p + (9,) for p in ring]), flat_image, None, T)
check(not got.changed and got.extra, "heights for a flat layer are reported")
# a format that rounds coordinates (degrees, 6 decimals): the points the copy left alone stay the base's own
deg = [(31.2000004123, 30.0500004456), (31.2009004789, 30.0500004111), (31.2009004222, 30.0509004333),
       (31.2000004444, 30.0509004555)]
rounded = [(round(x, 6), round(y, 6)) for x, y in deg]
moved_ = [rounded[0], (rounded[1][0] + 1e-4, rounded[1][1]), rounded[2], rounded[3]]
got = shape.graft(fx.polygon(rounded), fx.polygon(moved_), fx.polygon(deg), None, model.Tol(1e-9))
kept = set(wkb.read(got.wkb).rings[0]) & set(wkb.read(fx.polygon(deg)).rings[0])
check(len(kept) == 3, f"rounded image: {len(kept)} of 3 untouched points are the base's")

# arcs
arc = wkb.write(wkb.Geom(10, False, False, kids=[wkb.Geom(8, pts=[(0, 0), (5, 5), (10, 0), (5, -5), (0, 0)])]))
lin = fx.polygon([(0, 0), (1.5, 3.5), (5, 5), (8.5, 3.5), (10, 0), (5, -5)])
got = shape.graft(lin, lin, arc, None, T)
check(not got.changed and got.wkb == arc, "untouched copy of arcs keeps the arcs")
got = shape.graft(lin, fx.polygon([(0, 0), (1.5, 3.5), (5, 6), (8.5, 3.5), (10, 0), (5, -5)]), arc, None, T)
check(got.changed and got.arcs_lost, "a moved point of an arc shape is said")

print(f"{count} checks, {len(failures)} failures")
print("FAILED" if failures else "ALL PASSED")
sys.exit(1 if failures else 0)
