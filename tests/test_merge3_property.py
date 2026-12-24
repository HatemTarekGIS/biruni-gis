r"""merge3: the eight invariants of plan section 10 on 20,000 random cases (16,000 single features, 4,000 whole
plans). Every failure prints its seed; ``MERGE3_SEED=<kind>:<n>`` (core or plan) runs that one alone. The last
line but one is a digest of every result, to compare between the two engines' Python.

Run:  engine\bin\python-qgis.bat tests\test_merge3_property.py
"""
import hashlib
import itertools
import math
import os
import random
import shutil
import sys
import tempfile
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import merge3_fixtures as fx  # noqa: E402

from biruni.merge3 import core, model, plan, shape, spool, values, wkb  # noqa: E402
from biruni.merge3.model import LATER, OURS, THEIRS, Field, Stamp, State  # noqa: E402

CORE, PLAN = 16000, 4000
failures = []
outcome = hashlib.sha256()
tally = Counter()
here = ""


def check(cond, msg):
    if not cond:
        failures.append(f"{here} {msg}")
        if len(failures) <= 25:
            print(f"FAIL seed {here}: {msg}")


# ---- random data ---------------------------------------------------------------------------------------------
POOL = {"TEXT": [None, "", "a", "b", "é", "é", "12", "a longer piece of text", "المالك"],
        "INT": [None, 0, 1, 29801011234567, 29801011234568, -5],
        "REAL": [None, 0.0, 1.5, 12345678.25, 12345678.26, 29801011234567.0, 0.1 + 0.2, 0.3],
        "BOOL": [None, True, False],
        "DATE": [None, Stamp("date", "2026-12-01"), Stamp("date", "2026-12-02")],
        "BLOB": [None, b"\x00", b"\x01\x02"]}


def schema_of(rng):
    fields = [Field(f"f{i}", rng.choice(list(POOL))) for i in range(rng.randrange(1, 5))]
    geom = rng.choice(("none", "point", "line", "polygon", "polygon", "polygon", "multi", "multi"))
    z = geom != "none" and rng.random() < .3
    return fx.schema(*fields, geom={"multi": "polygon", "none": "none"}.get(geom, geom), z=z), geom, z


class Maker:
    """Shapes whose every point is different from every other ever made, so a point identifies itself."""

    def __init__(self, rng, z):
        self.rng, self.z = rng, z

    def point(self, x, y):
        p = (x + self.rng.uniform(-1e-3, 1e-3), y + self.rng.uniform(-1e-3, 1e-3))
        return p + ((self.rng.uniform(1, 100),) if self.z else ())

    def ring(self, cx, cy, r=10.0):
        n = self.rng.randrange(4, 9)
        return [self.point(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n))
                for i in range(n)]

    def make(self, kind, at=0):
        x = 100.0 * at
        if kind == "none":
            return None
        if kind == "point":
            return wkb.Geom(1, self.z, pts=[self.point(x, 0)])
        if kind == "line":
            return wkb.Geom(2, self.z, pts=self.ring(x, 0))
        if kind == "polygon":
            rings = [self.ring(x, 0)]
            if self.rng.random() < .25:
                rings.append(self.ring(x, 0, 2.0))
            return wkb.Geom(3, self.z, rings=[r + r[:1] for r in rings])
        kids = [wkb.Geom(3, self.z, rings=[r + r[:1]]) for r in
                (self.ring(x, 30.0 * i) for i in range(self.rng.randrange(1, 3)))]
        return wkb.Geom(6, self.z, kids=kids)

    def edit(self, data):
        """A few points moved (a little, so that polygons stay simple), added or removed."""
        rng = self.rng
        if data is None:
            return None
        g = wkb.read(data)
        lists = []

        def collect(x):
            if x.type == 3:
                lists.extend((x.rings, i) for i in range(len(x.rings)))
            elif x.type == 6:
                for k in x.kids:
                    collect(k)
            else:
                lists.append((x, None))

        collect(g)
        for _ in range(rng.choice((1, 1, 1, 2, 3))):
            owner, i = rng.choice(lists)
            closed = i is not None
            pts = list(owner[i][:-1] if closed else owner.pts)
            k = rng.randrange(len(pts))
            op = rng.choice(("move", "move", "add", "del"))
            if op == "move":
                pts[k] = self.point(pts[k][0] + rng.uniform(-1, 1), pts[k][1] + rng.uniform(-1, 1))
            elif op == "add" and g.type != 1:
                a, b = pts[k - 1], pts[k]
                if not closed and k == 0:
                    a = (b[0] - 1, b[1] - 1)
                pts.insert(k if k or not closed else len(pts), self.point((a[0] + b[0]) / 2 * 1.0,
                                                                          (a[1] + b[1]) / 2 + .3))
            elif op == "del" and len(pts) > (3 if closed else 2):
                del pts[k]
            if closed:
                owner[i] = pts + pts[:1]
            else:
                owner.pts = pts
        return wkb.write(g)


def value(rng, kind):
    return rng.choice(POOL[kind])


def change(rng, maker, sc, state, chance=.45):
    out = state.copy()
    for f in sc.fields:
        if rng.random() < chance:
            out.a[f.name] = value(rng, f.kind)
    if out.g is not None and rng.random() < chance:
        out.g = maker.edit(out.g)
    return out


def rings(data):
    """[point list without the closing point, is a ring] of a shape."""
    if data is None:
        return []
    return [(shape._open_ring(pts) if ring else pts, ring) for pts, ring in shape._leaves(wkb.read(data))]


def bag(data):
    return Counter(p for pts, _r in rings(data) for p in pts)


def eq(sc, name, a, b):
    return values.same(a, b, sc.field(name).kind, 0)


def in_order(result, side, closed):
    """The points both have run in the same cyclic order in the result and in the side."""
    have, want = set(side), set(result)
    a = [p for p in result if p in have]
    b = [p for p in side if p in want]
    if a == b:
        return True
    return closed and any(a == b[i:] + b[:i] for i in range(len(b)))


def shapes_kept(b, o, t, merged):
    """Invariant 1 for the shape."""
    result = merged.state.g
    q = next((q for q in merged.questions if q.id == "shape"), None)
    vb, vo, vt, vr = bag(b), bag(o), bag(t), bag(result)
    added_o, added_t = vo - vb, vt - vb
    gone_o, gone_t = vb - vo, vb - vt
    if q is None:
        if o == b or t == o:
            check(result == t, "one side only (shape): the result is not that side")
        elif t == b:
            check(result == o, "one side only (shape): the result is not ours")
        else:
            want = (vb - (gone_o | gone_t)) + (added_o | added_t)
            check(vr == want, f"points lost {want - vr} or back {vr - want}")
            tally["shapes joined"] += 1
            for side in (o, t):
                for (rp, closed), (sp, _c) in zip(rings(result), rings(side)):
                    check(in_order(rp, sp, closed), "a ring's points changed their order")
        return
    tally["shape " + q.kind] += 1
    check(not (added_o - vr), "ours' new points are not in the result of an open question")
    check(not (gone_o & vr), "a point we removed is back")
    if q.kind == model.CORNERS:
        other = bag(q.theirs)
        check(not (added_t - other), "theirs' new points are in neither result")
        check(not ((added_t - added_o) - other) and not (gone_t & other), "taking theirs loses their edits")
        check(not ((added_t + added_o) - (vr | other)), "a point of either side is nowhere")
        check(not (gone_o & other), "taking theirs brings back what we removed")
    else:
        check(q.theirs == t and q.ours == o and result == o, "the question does not hold both shapes")


def core_case(n):
    rng = random.Random(f"core:{n}")
    sc, geom, z = schema_of(rng)
    maker = Maker(rng, z)
    g = maker.make(geom)
    b = State(None if g is None else wkb.write(g), {f.name: value(rng, f.kind) for f in sc.fields})
    o, t = change(rng, maker, sc, b), change(rng, maker, sc, b)
    if rng.random() < .1:
        t = o.copy()
    m = core.merge_feature(b, o, t, sc)
    tally["status " + m.status] += 1
    outcome.update(spool.dumps([spool.merged_out(m)]).encode())

    # 1 nothing lost
    asked = {q.field: q for q in m.questions if q.field}
    for f in sc.fields:
        k = f.name
        r = m.state.a[k]
        if not eq(sc, k, o.a[k], b.a[k]):
            check(eq(sc, k, r, o.a[k]), f"ours replaced without a decision: {k}")
        if not eq(sc, k, t.a[k], b.a[k]):
            check(eq(sc, k, r, t.a[k]) or (k in asked and eq(sc, k, asked[k].theirs, t.a[k])),
                  f"theirs lost without a question: {k} {b.a[k]!r} {o.a[k]!r} {t.a[k]!r} -> {r!r}")
        check(eq(sc, k, r, o.a[k]) or eq(sc, k, r, t.a[k]), f"a value from nowhere: {k}")
    if geom != "none":
        shapes_kept(b.g, o.g, t.g, m)

    # 2 identical sides
    same = core.merge_feature(b, o, o.copy(), sc)
    check(not same.questions and same.state.a == o.a and same.state.g == o.g, "identical sides")
    same = core.merge_feature(b, b.copy(), b.copy(), sc)
    check(same.status == "same" and not same.taken and not same.questions, "nothing changed")
    # 3 one side only
    one = core.merge_feature(b, b.copy(), t, sc)
    check(not one.questions and all(eq(sc, k, one.state.a[k], t.a[k]) for k in t.a) and one.state.g == t.g,
          "theirs only")
    one = core.merge_feature(b, o, b.copy(), sc)
    check(not one.questions and one.state.a == o.a and one.state.g == o.g, "ours only")
    # 4 the sides swapped
    s = core.merge_feature(b, t, o, sc)
    check(sorted((q.id, q.kind) for q in m.questions) == sorted((q.id, q.kind) for q in s.questions),
          f"swapped: other questions {[(q.id, q.kind) for q in m.questions]} "
          f"{[(q.id, q.kind) for q in s.questions]}")
    if not m.questions and not s.questions:
        check(all(eq(sc, k, m.state.a[k], s.state.a[k]) for k in m.state.a), "swapped: other values")
        check(shape.same(m.state.g, s.state.g, model.Tol(0.0, 0.0), z=z), "swapped: another shape")
    else:
        other = {q.id: q for q in s.questions}
        for q in m.questions:
            if q.id in other and q.field:
                check(eq(sc, q.field, q.ours, other[q.id].theirs) and eq(sc, q.field, q.theirs, other[q.id].ours),
                      "swapped: the question is not mirrored")
            elif q.id in other and q.kind == model.CORNERS:
                check(bag(q.ours) == bag(other[q.id].theirs) and bag(q.theirs) == bag(other[q.id].ours),
                      "swapped: corners not mirrored")
    # 8 every combination of answers
    ids = [q.id for q in m.questions]
    combos = itertools.islice(itertools.product((OURS, THEIRS, LATER), repeat=len(ids)), 30)
    for combo in combos:
        state = core.resolve(m, dict(zip(ids, combo)))
        for k, v in state.a.items():
            check(eq(sc, k, v, o.a[k]) or eq(sc, k, v, t.a[k]), "a decision made a value of neither side")
        check(not (bag(state.g) - (bag(o.g) | bag(t.g))), "a decision made a point of neither side")
    # undo
    back = core.undo(o, m.state, m.state, sc)
    check(not back.questions and back.state.g == o.g and all(eq(sc, k, back.state.a[k], o.a[k]) for k in o.a),
          "undo does not restore")

    lift_case(rng, sc, geom, z, maker, b)


# ---- 6 and 7: the lift ------------------------------------------------------------------------------------------
def spoil(rng, sc, b, z):
    """An image a format could give back: text cut, reals rounded, columns left out, rings turned and started
    elsewhere, heights dropped, single made multi."""
    sent = [f for f in sc.fields if rng.random() < .85]
    noz = z and rng.random() < .4
    image = State(None, {})
    for f in sent:
        v = b.a[f.name]
        if isinstance(v, str) and rng.random() < .5:
            v = v[:5]
        elif f.kind == "REAL" and v is not None and rng.random() < .5:
            v = round(v, 1)
        image.a[f.name] = v
    if b.g is not None:
        g = wkb.read(b.g)

        def turn(x):
            strip = lambda pts: [(round(p[0], 7), round(p[1], 7)) + (() if noz else p[2:]) for p in pts]
            if x.type == 3:
                out = []
                for r in x.rings:
                    r = strip(r[:-1])
                    k = rng.randrange(len(r))
                    r = r[k:] + r[:k]
                    if rng.random() < .5:
                        r = r[::-1]
                    out.append(r + r[:1])
                return wkb.Geom(3, x.z and not noz, rings=out)
            if x.type == 6:
                kids = [turn(k) for k in x.kids]
                return wkb.Geom(6, x.z and not noz, kids=kids)
            return wkb.Geom(x.type, x.z and not noz, pts=strip(x.pts))

        g = turn(g)
        if g.type == 3 and rng.random() < .3:
            g = wkb.Geom(6, g.z, kids=[g])
        image.g = wkb.write(g)
    return sent, image, noz


def lift_case(rng, sc, geom, z, maker, b):
    sent, image, noz = spoil(rng, sc, b, z)
    tol = model.Tol(1e-6)
    got = core.lift(image, image.copy(), b, sent, None, tol)
    check(got.state.a == b.a and got.state.g == b.g and not got.problems and not got.fields,
          f"6: an untouched copy is not the base ({[p.kind for p in got.problems]}, {geom}, noz={noz})")
    if sent and rng.random() < .7:
        f = rng.choice(sent)
        new = value(rng, f.kind)
        theirs = image.copy()
        theirs.a[f.name] = new
        got = core.lift(image, theirs, b, sent, None, tol)
        others = {k: v for k, v in got.state.a.items() if k != f.name}
        check(others == {k: v for k, v in b.a.items() if k != f.name} and got.state.g == b.g,
              "6: an edit of one column changed another")
        if values.same(new, image.a[f.name], f.kind, tol.rel):
            check(got.state.a[f.name] == b.a[f.name], "6: no edit, yet a change")
        else:
            check(eq(sc, f.name, got.state.a[f.name], new), f"6: the edit is lost {f.kind} {new!r}")
    if image.g is not None:
        g = wkb.read(image.g)
        leaves = [pts for pts, _ring in shape._leaves(g)]
        li = rng.randrange(len(leaves))
        pts = leaves[li]
        k = rng.randrange(len(pts))
        ring = geom in ("polygon", "multi")
        was = pts[k]
        now = (was[0] + .05, was[1] + .05) + was[2:]
        for i, p in enumerate(pts):
            if p == was and (i == k or ring):
                pts[i] = now
        got = core.lift(image, State(wkb.write(g), dict(image.a)), b, sent, None, tol)
        alt = next((p.value for p in got.problems if p.kind == "HEIGHTS"), None)
        out = alt if noz else got.state.g
        check(got.state.a == b.a, "6: a moved point changed a column")
        check(out is not None and (noz or not got.problems), f"6: one point moved: {[p.kind for p in got.problems]}")
        if out is not None:
            lost, new = bag(b.g) - bag(out), bag(out) - bag(b.g)
            check(sum(lost.values()) == 1 and sum(new.values()) == 1 and next(iter(new))[:2] == now[:2],
                  f"6: one point moved gives {sum(lost.values())} lost, {sum(new.values())} new")
            if z and not noz:
                check(next(iter(new))[2] == was[2], "6: the moved point's height")
        # 7 tolerance
        for step, changed in ((4e-7, False), (3e-6, True)):
            g = wkb.read(image.g)
            pts = [p for p, _r in shape._leaves(g)][0]
            was = pts[0]
            for i, p in enumerate(pts):
                if p == was:
                    pts[i] = (was[0] + step, was[1]) + was[2:]
            r = shape.graft(image.g, wkb.write(g), b.g, None, tol)
            check(r.changed == changed and (changed or r.wkb == b.g), f"7: a move of {step} -> {r.changed}")


# ---- whole plans: 4 (order of rows), 5 (twice changes nothing) ------------------------------------------------
def plan_case(n, folder):
    rng = random.Random(f"plan:{n}")
    sc, geom, z = schema_of(rng)
    maker = Maker(rng, z)
    base = {}
    for i in range(rng.randrange(1, 7)):
        g = maker.make(geom, i)
        base[f"u{i}"] = State(None if g is None else wkb.write(g), {f.name: value(rng, f.kind) for f in sc.fields})
    ours, copy = {}, []
    for k, s in base.items():
        roll = rng.random()
        if roll >= .1:
            ours[k] = change(rng, maker, sc, s, .25)
        roll = rng.random()
        if roll < .1:
            continue
        theirs = change(rng, maker, sc, s, .25)
        copy.append((k, theirs))
        if geom == "polygon" and rng.random() < .15:          # the feature divided: the id on two rows
            ring = wkb.read(s.g).rings
            pts, half = ring[0][:-1], len(ring[0]) // 2
            if len(ring) == 1:
                copy.pop()
                for part in (pts[:half + 1], pts[half:] + pts[:1]):
                    copy.append((k, State(wkb.write(wkb.Geom(3, z, rings=[part + part[:1]])), dict(theirs.a))))
    for i in range(rng.choice((0, 0, 1, 2))):
        g = maker.make(geom, 50 + i)
        copy.append((None, State(None if g is None else wkb.write(g), {f.name: value(rng, f.kind)
                                                                      for f in sc.fields})))
    if rng.random() < .2:
        g = maker.make(geom, 70)
        ours["office"] = State(None if g is None else wkb.write(g), {f.name: value(rng, f.kind) for f in sc.fields})

    def planned(base_, ours_, rows, image=None, partial=None):
        source = fx.MemorySource(sc, base_, ours_, rows, image=image, partial=partial)
        return source, plan.build(source, folder)

    def flat(patch):
        return spool.dumps([sorted((k if isinstance(k, str) else list(k), a.g, sorted(a.a.items(), key=str))
                                   for k, _f, _b, a, _c in patch.sets),
                            sorted((spool.dumps(k), a.g) for k, a in patch.adds),
                            sorted(spool.dumps(k) for k, _f, _b in patch.dels)])

    source, p = planned(base, ours, copy)
    outcome.update(spool.dumps(sorted(p.counts.items())).encode())
    answers = {q: rng.choice((OURS, THEIRS, LATER)) for (q,) in p._db.execute("SELECT qid FROM ask ORDER BY n")}
    nothing = p.patch()
    for k, _fid, before, after, columns in nothing.sets:          # undecided: nothing of ours is replaced
        was = base.get(k)
        for c in columns:
            check(was is None or eq(sc, c, before.a[c], was.a[c]), "open question, yet our value replaced")
    for k, _fid, before in nothing.dels:
        check(k in base and values.digest(before, [f.name for f in sc.fields]) ==
              values.digest(base[k], [f.name for f in sc.fields]), "deleted a feature we changed")
    # 1 at plan level, nothing decided: each change of the copy is applied or held by a question
    undecided = fx.apply(ours, nothing)
    asked = {spool.loads(k) for (k,) in p._db.execute(
        "SELECT key FROM item WHERE ord IN (SELECT ord FROM ask) OR (tie<>'' AND tie IN (SELECT tie FROM ask))")}
    for key, (b, o, t, _info) in source.states(sorted(source.rows, key=plan._order)).items():
        if key in asked:
            continue
        now = undecided.get(key)
        if b is None:
            check(now is not None and now.a == t.a and now.g == t.g, "1: a new feature of the copy is nowhere")
        elif o is None:
            check(t.g == b.g and all(eq(sc, k, t.a[k], b.a[k]) for k in t.a), "1: changed there, gone here, unasked")
        else:
            for f in sc.fields:
                if not eq(sc, f.name, t.a[f.name], b.a[f.name]):
                    check(eq(sc, f.name, now.a[f.name], t.a[f.name]), "1: a change of the copy is nowhere")
            if t.g != b.g:
                check(now.g == t.g or not (bag(t.g) - bag(b.g)) - bag(now.g), "1: the copy's points are nowhere")
    ties = {}
    for key, tie in source.ties.items():
        ties.setdefault(tie, []).append(key)
    tally["ties"] += len(ties)
    tied_open = {t for (t,) in p._db.execute("SELECT DISTINCT tie FROM ask WHERE tie<>''")}
    touched = {k for k, *_ in nothing.sets} | {k for k, *_ in nothing.adds} | {k for k, *_ in nothing.dels}
    for tie in tied_open:
        check(not touched.intersection(ties[tie]), "1: half of a tied decision was applied")
    for q, c in answers.items():
        p.answer(c, qids=[q])
    patch = p.patch()
    refused = {t for (t,) in p._db.execute(
        "SELECT DISTINCT tie FROM ask WHERE tie<>'' AND (choice IS NULL OR choice<>'theirs')")}
    done = {k for k, *_ in patch.sets} | {k for k, *_ in patch.adds} | {k for k, *_ in patch.dels}
    for tie in refused:
        check(not done.intersection(ties[tie]), "a tie taken although not all of it was chosen")
    tally["ties refused"] += len(refused)
    tally["ties taken"] += sum(1 for t in ties if t not in refused)
    outcome.update(flat(patch).encode())
    # 4: the copy's rows in another order
    shuffled = copy[:]
    rng.shuffle(shuffled)
    _s2, p2 = planned(base, ours, shuffled)
    for q, c in answers.items():
        p2.answer(c, qids=[q])
    check(p2.counts == p.counts, f"4: other counts after shuffling {p.counts} {p2.counts}")
    check(flat(p2.patch()) == flat(patch), "4: another result after shuffling")
    p2.close()

    # 5: apply, close the ticket, plan the same copy again
    applied = fx.apply(ours, patch)
    seen_base, seen_image = fx.seen_after(source)
    _s3, p3 = planned(seen_base, applied, copy, seen_image, partial=False)
    again = p3.patch()
    check(p3.counts["ask"] == 0 and not (again.sets or again.adds or again.dels),
          f"5: the second return changes something {p3.counts}")
    p3.close()
    # ... and the same after an undo
    restored = {k: s.copy() for k, s in applied.items()}
    for k, _fid, before, after, _c in patch.sets:
        r = core.undo(before, after, applied[k], sc)
        check(not r.questions, "5: undo asks although nothing changed since")
        restored[k] = r.state
    for k, after in patch.adds:
        check(core.undo(None, after, applied[k], sc).state is None, "5: undo of an add")
        del restored[k]
    for k, _fid, before in patch.dels:
        restored[k] = core.undo(before, None, None, sc).state
    names = [f.name for f in sc.fields]
    check({spool.dumps(k): values.digest(s, names) for k, s in restored.items()} ==
          {spool.dumps(k): values.digest(s, names) for k, s in ours.items()}, "5: undo does not restore")
    _s4, p4 = planned(base, restored, copy)
    for q, c in answers.items():
        p4.answer(c, qids=[q])
    check(flat(p4.patch()) == flat(patch), "5: a second apply after the undo differs")
    p4.close()
    p.close()
    tally["plans"] += 1
    tally["plan questions"] += len(answers)


folder = tempfile.mkdtemp(prefix="merge3_prop_")
only = os.environ.get("MERGE3_SEED")
for kind, total in (("core", CORE), ("plan", PLAN)):
    for n in range(total):
        here = f"{kind}:{n}"
        if only and only != here:
            continue
        try:
            core_case(n) if kind == "core" else plan_case(n, folder)
        except Exception as e:  # noqa: BLE001 - print the seed
            import traceback

            check(False, f"{type(e).__name__}: {e}\n{traceback.format_exc()}")
            if only or len(failures) > 25:
                raise
left = os.listdir(folder)
here = "end"
check(not left, f"plan files left behind: {len(left)}")
shutil.rmtree(folder, ignore_errors=True)
print(dict(sorted(tally.items())))
print(f"seeds core:0..{CORE - 1} plan:0..{PLAN - 1}, digest {outcome.hexdigest()[:32]}")
print(f"{len(failures)} failures")
print("FAILED" if failures else "ALL PASSED")
sys.exit(1 if failures else 0)
