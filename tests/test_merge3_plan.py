r"""merge3/plan.py with the memory Source: counts, groups, rows, answers (ties, "moved more than"), deletions,
divisions, new columns, lift problems, two-sided and recognised-by-look features, cancel and disk files.

Run:  engine\bin\python-qgis.bat tests\test_merge3_plan.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import merge3_fixtures as fx  # noqa: E402

from biruni import merge3  # noqa: E402
from biruni.merge3 import core, model, plan, spool  # noqa: E402
from biruni.merge3.model import LATER, OURS, THEIRS, Field, Stamp, State  # noqa: E402

failures = []
count = 0
folder = tempfile.mkdtemp(prefix="merge3_plan_")


def check(cond, msg):
    global count
    count += 1
    if not cond:
        print("FAIL " + msg)
        failures.append(msg)


SC = fx.schema(("name", "TEXT"), ("n", "INT"), ("day", "DATE"), ("doc", "BLOB"), ("secret", "TEXT"))
DAY = Stamp("date", "2026-12-01")


def feature(i, name="a", n=1):
    return State(fx.square(100.0 * i, 0), {"name": name, "n": n, "day": DAY, "doc": b"\x01", "secret": "s"})


def sent(state):     # the copy does not carry the personal column
    return State(state.g, {k: v for k, v in state.a.items() if k != "secret"})


def build(base, ours, copy, **kw):
    image = kw.pop("image", {k: sent(s) for k, s in base.items()})
    source = fx.MemorySource(kw.pop("schema", SC), base, ours, copy, image=image, **kw)
    return source, plan.build(source, folder)


def shifted(state, dx, **a):
    out = sent(state)
    out.g = fx.square(100.0 * int(state.a.get("_i", 0)), 0) if dx is None else dx
    out.a.update(a)
    return out


base = {f"u{i}": feature(i) for i in range(12)}
ours = {k: s.copy() for k, s in base.items()}
copy = {k: sent(s) for k, s in base.items()}
ours["u0"].a["name"] = "office"                    # changed here only
copy["u1"].a["name"] = "field"                     # in the copy only
ours["u2"].a["name"] = "x"                         # the same change twice
copy["u2"].a["name"] = "x"
ours["u3"].a["n"] = 2                              # two fields: joined
copy["u3"].a["name"] = "y"
ours["u4"].a["name"] = "h"                         # a real clash
copy["u4"].a["name"] = "c"
ours["u5"].a["name"] = "h"                         # another like it
copy["u5"].a["name"] = "c"
del copy["u6"]                                     # deleted in the copy
del copy["u7"]                                     # deleted in the copy, changed here
ours["u7"].a["n"] = 9
rows = list(copy.items()) + [(None, State(fx.square(2000, 0), {"name": "new", "n": "5"}))]
source, p = build(base, ours, rows)
check(p.counts == {"theirs": 1, "ours": 1, "both_same": 1, "joined": 1, "ask": 3, "add": 1, "missing": 1,
                   "same": 4}, f"counts {p.counts}")
groups = {g.kind: g for g in p.groups()}
check(groups["FIELD"].count == 2 and groups["FIELD"].field == "name" and groups["FIELD"].choice == "", "a group")
check(groups["NOT_IN_COPY"].count == 1 and groups["NOT_IN_COPY"].choice == THEIRS, "deletion ticked")
check(groups["GONE_THERE"].count == 1 and p.open() == 3, "changed here and deleted there asks")
r = p.rows(groups["FIELD"].like)
check([x.ours for x in r] == ["h", "h"] and [x.theirs for x in r] == ["c", "c"] and r[0].base == "a"
      and r[0].label == "u4" and r[0].choices == (OURS, THEIRS), f"rows {r}")
check(len(p.rows(groups["FIELD"].like, 1, 1)) == 1, "paging")
for tile, key in (("#theirs", "u1"), ("#joined", "u3"), ("#both_same", "u2"), ("#ours", "u0")):
    got = p.rows(tile)
    check(len(got) == 1 and got[0].key == key and got[0].qid == "", f"tile {tile}: {[x.key for x in got]}")
check(len(p.rows("#add")) == 1 and p.shapes("u0")[1] == ours["u0"].g and p.shapes("u1")[0] == base["u1"].g, "shapes")

patch = p.patch()
sets = {k: (a, c) for k, _f, _b, a, c in patch.sets}
check(sorted(sets) == ["u1", "u3"], f"sets {sorted(sets)}")
check(sets["u3"][1] == ["name"] and sets["u3"][0].a["n"] == 2, "only the changed column is written")
check(sets["u1"][0].a["secret"] == "s" and sets["u1"][0].a["day"] == DAY and sets["u1"][0].a["doc"] == b"\x01",
      "values come back from the plan's file as they were")
check([k for k, _f, _b in patch.dels] == ["u6"] and len(patch.adds) == 1 and patch.adds[0][1].a["n"] == 5, "add/del")
check("secret" not in patch.adds[0][1].a and len(patch.later) == 3, "later")
check(p.answer(THEIRS, like=groups["FIELD"].like) == 2 and p.open() == 1, "like this")
check(p.answer(LATER, like=groups["FIELD"].like) == 2 and p.open() == 3, "taken back")
check(p.answer("join", like=groups["FIELD"].like) == 0, "a choice not offered")
check(p.answer(THEIRS, like="nothing") == 0 and p.answer(THEIRS) == 0, "nothing picked")
p.answer(THEIRS, qids=[r[0].qid])
p.answer(THEIRS, like=groups["GONE_THERE"].like)
p.answer(OURS, like=groups["NOT_IN_COPY"].like)
patch = p.patch()
check(sorted(k for k, *_ in patch.sets) == ["u1", "u3", "u4"] and [k for k, _f, _b in patch.dels] == ["u7"],
      "answers")
path = p._store.path
p.close()
check(not os.path.exists(path), "close removes the file")

# the copy looks like a part: nothing deleted by default
base3 = {f"u{i}": feature(i) for i in range(4)}
_s, p = build(base3, {k: s.copy() for k, s in base3.items()}, [("u0", sent(base3["u0"]))])
check(p.counts["missing"] == 3 and p.open() == 0 and p.groups()[0].choice == OURS and not p.patch().dels, "partial")
p.answer(THEIRS, like=p.groups()[0].like)
check(len(p.patch().dels) == 3, "ticked")
p.close()

# a division: tied; taken together or not at all
whole = State(fx.polygon([(0, 0), (20, 0), (20, 10), (0, 10)]), feature(0).a)
halves = [State(fx.polygon([(0, 0), (12, 0), (12, 10), (0, 10)]), sent(whole).a),
          State(fx.polygon([(12, 0), (20, 0), (20, 10), (12, 10)]), sent(whole).a)]
_s, p = build({"w": whole}, {"w": whole.copy()}, [("w", h) for h in halves])
patch = p.patch()
check(len(patch.sets) == 1 and len(patch.adds) == 1 and patch.sets[0][3].g == halves[0].g, "divided, unasked")
p.close()
mine = whole.copy()
mine.a["name"] = "office"
theirs = [State(h.g, dict(h.a, name="field")) for h in halves]
_s, p = build({"w": whole}, {"w": mine}, [("w", h) for h in theirs])
patch = p.patch()
check(p.open() == 1 and not patch.sets and not patch.adds, "a tie waits for its question")
p.answer(OURS, like=p.groups()[0].like)
check(not p.patch().adds, "and is refused with it")
p.answer(THEIRS, like=p.groups()[0].like)
patch = p.patch()
check(len(patch.sets) == 1 and len(patch.adds) == 1 and patch.sets[0][3].a["name"] == "field", "taken together")
p.close()

# "take the shapes that moved more than": the small ones are left
base4 = {f"u{i}": feature(i) for i in range(4)}
ours4, rows4 = {}, []
for i, (k, s) in enumerate(base4.items()):
    step = (0.02, 0.05, 0.5, 2.0)[i]
    mine, there = s.copy(), sent(s)
    x = 100.0 * i
    mine.g = fx.polygon([(x - 1, 0), (x + 10, 0), (x + 10, 10), (x, 10)])
    there.g = fx.polygon([(x - step, 0), (x + 10, 0), (x + 10, 10), (x, 10)])
    ours4[k] = mine
    rows4.append((k, there))
_s, p = build(base4, ours4, rows4)
g = p.groups()[0]
check(g.kind == "CORNERS" and g.count == 4 and abs(g.moved_max - 2.0) < 1e-9 and abs(g.moved_median - .275) < 1e-9,
      f"moves {g}")
check(p.answer(THEIRS, like=g.like, min_move=0.1) == 2 and p.open() == 2, "moved more than")
check(sorted(k for k, *_ in p.patch().sets) == ["u2", "u3"], "only those")
check(p.answer(THEIRS, like=g.like, min_move=1) == 1 and p.open() == 3, "the threshold raised leaves the rest open")
p.close()

# a new column: asked once, left out unless said
extra = Field("remark", "TEXT")
base5 = {f"u{i}": feature(i) for i in range(3)}
rows5 = [(k, sent(s)) for k, s in base5.items()]
rows5[0][1].a["remark"] = "r0"
rows5[1][1].a["remark"] = "r1"
rows5.append((None, State(fx.square(900, 0), {"name": "n", "remark": "r2"})))
_s, p = build(base5, {k: s.copy() for k, s in base5.items()}, rows5, new_columns=[extra])
g = p.groups()[0]
check(g.kind == "NEW_COLUMN" and p.rows(g.like)[0].theirs == 3, "one question per column, with the count")
patch = p.patch()
check(not patch.columns and not patch.sets and patch.adds[0][1].a == {"name": "n"}, "left out")
p.answer(THEIRS, like=g.like)
patch = p.patch()
check(patch.columns == [extra] and len(patch.sets) == 2 and patch.sets[0][4] == ["remark"]
      and patch.adds[0][1].a["remark"] == "r2", "added")
p.close()

# what the lift cannot do becomes a question
base6 = {f"u{i}": State(fx.square(100.0 * i, 0, z=3.0), feature(i).a) for i in range(3)}
image6 = {k: State(fx.square(100.0 * i, 0), sent(s).a) for i, (k, s) in enumerate(base6.items())}
rows6 = {k: s.copy() for k, s in image6.items()}
rows6["u0"].a["n"] = "twelve"
rows6["u1"].g = None
rows6["u2"].g = fx.polygon([(200, 0), (211, 0), (210, 10), (200, 10)])
born = State(fx.square(900, 0), {"name": "born", "n": "x"})
_s, p = build(base6, {k: s.copy() for k, s in base6.items()}, list(rows6.items()) + [(None, born)], image=image6,
              schema=fx.schema(*SC.fields, z=True))
kinds = sorted(g.kind for g in p.groups())
check(kinds == ["HEIGHTS", "HEIGHTS", "NO_SHAPE", "UNREADABLE", "UNREADABLE"], f"kinds {kinds}")
check(p.open() == 5 and not p.patch().sets and not p.patch().adds, f"nothing without a decision ({p.open()})")
for g in p.groups():
    p.answer(THEIRS, like=g.like)
patch = p.patch()
got = {k: a for k, _f, _b, a, _c in patch.sets}
check(sorted(got) == ["u1", "u2"] and got["u1"].g is None, "no shape and heights can be taken")
check(len(patch.adds) == 1 and patch.adds[0][1].g is not None and "n" not in patch.adds[0][1].a,
      "the new feature is added without what cannot be read, with its shape")
p.close()

# a new feature whose shape cannot be converted is not added
def broken(_xy):
    raise RuntimeError("no grid")


_s, p = build({}, {}, [(None, born)], image={}, to_main=broken)
p.answer(THEIRS, like=p.groups()[0].like)
check(not p.patch().adds or p.patch().adds[0][1].g is not None, "never added without its shape unsaid")
p.close()

# recognised without the id: never by itself
_s, p = build(base3, {k: s.copy() for k, s in base3.items()},
              [("u0", State(base3["u0"].g, dict(sent(base3["u0"]).a, name="z")))] +
              [(k, sent(base3[k])) for k in ("u1", "u2", "u3")], info={"u0": {"found_by": "shape"}})
check(p.groups()[0].kind == "FOUND_BY_LOOK" and not p.patch().sets, "asked")
p.answer(THEIRS, like=p.groups()[0].like)
check(p.patch().sets[0][3].a["name"] == "z", "taken")
p.close()

# two-sided: no base, nothing chosen for the user, nothing deleted
there = sent(base3["u0"])
there.a["name"] = "other"
_s, p = build(base3, {k: s.copy() for k, s in base3.items()}, [("u0", there), ("u1", sent(base3["u1"]))],
              mode="two-sided", partial=False)
patch = p.patch()
check([g.kind for g in p.groups() if g.kind != "NOT_IN_COPY"] == ["NO_BASE"] and not patch.sets and not patch.dels,
      f"two sides {[g.kind for g in p.groups()]} {patch.dels}")
p.close()


# deleted here, and the copy's only change cannot be read: it is still said
gone = {"u0": feature(0)}
row = sent(feature(0))
row.a["n"] = "twelve"
_s, p = build(gone, {}, [("u0", row)])
check(p.open() == 1 and p.groups()[0].kind == "UNREADABLE" and not p.patch().adds, f"unreadable on a deleted one {p.counts}")
p.close()
row.a["name"] = "z"
_s, p = build(gone, {}, [("u0", row)])
for g in p.groups():
    p.answer(THEIRS, like=g.like)
    p.answer(OURS, like=g.like) if g.kind == "UNREADABLE" else None
patch = p.patch()
check([(a.a["name"], a.a["n"]) for _k, a in patch.adds] == [("z", 1)], f"taken back without the bad value {patch.adds}")
p.close()


# a source that hands back no row for a feature it listed as changed: never deleted without the tick
class Vanishing(fx.MemorySource):
    def states(self, keys):
        return {k: (b, o, None, i) for k, (b, o, _t, i) in super().states(keys).items()}


p = plan.build(Vanishing(SC, gone, {"u0": feature(0)}, [("u0", row)], image={"u0": sent(feature(0))}), folder)
check(p.counts["missing"] == 1 and p.groups() and p.groups()[0].kind == "NOT_IN_COPY", f"listed, not silent {p.counts}")
p.close()


class Stop:
    def __init__(self, after):
        self.left = after

    def isCanceled(self):
        self.left -= 1
        return self.left < 0

    def setProgress(self, _v):
        pass


big = {f"u{i:04d}": feature(i) for i in range(1200)}
changed = [(k, State(s.g, dict(sent(s).a, name="c"))) for k, s in big.items()]
source = fx.MemorySource(SC, big, {k: s.copy() for k, s in big.items()}, changed,
                         image={k: sent(s) for k, s in big.items()})
try:
    plan.build(source, folder, Stop(2))
    check(False, "cancel")
except merge3.Cancelled:
    check(not os.listdir(folder), "cancel leaves no file")


class Forgetful(fx.MemorySource):
    def states(self, keys):
        return dict(list(super().states(keys).items())[1:])


try:
    plan.build(Forgetful(SC, base3, base3, [("u0", there)]), folder)
    check(False, "a source that drops a key")
except RuntimeError:
    check(not os.listdir(folder), "a source that drops a key is an error, not a lost change")
v = [None, True, 2 ** 70, 1.5, "é\ud800", b"\x00", DAY, (1.0, 2.0), {"b": 1}, [State(b"x", {"s": 1})]]
check(spool.loads(spool.dumps(v)) == v, "the plan's file keeps every value")
check(not os.listdir(folder), f"files left {os.listdir(folder)}")

print(f"{count} checks, {len(failures)} failures")
print("FAILED" if failures else "ALL PASSED")
sys.exit(1 if failures else 0)
