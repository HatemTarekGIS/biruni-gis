r"""merge3: the rule of plan section 3.1, values, the lift of a copy (3.5), the switch of section 7, and that the
engine imports nothing from Qt, GDAL or Biruni.

Run:  engine\bin\python-qgis.bat tests\test_merge3_core.py
"""
import ast
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import merge3_fixtures as fx  # noqa: E402

from biruni import merge3  # noqa: E402
from biruni.merge3 import core, model, shape, values, wkb  # noqa: E402
from biruni.merge3.model import LATER, OURS, THEIRS, Field, Stamp, State  # noqa: E402

failures = []
count = 0


def check(cond, msg):
    global count
    count += 1
    if not cond:
        print("FAIL " + msg)
        failures.append(msg)


# ---- no imports ------------------------------------------------------------------------------------------------
folder = os.path.dirname(merge3.__file__)
for name in ("model", "values", "wkb", "shape", "core", "spool", "plan"):
    tree = ast.parse(open(os.path.join(folder, name + ".py"), encoding="utf-8").read())
    for node in ast.walk(tree):
        mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
            [("." * node.level) + (node.module or "")] if isinstance(node, ast.ImportFrom) else []
        for m in mods:
            top = m.lstrip(".").split(".")[0]
            check(not m.startswith("..") and top not in ("qgis", "osgeo", "PyQt5", "PyQt6", "biruni", "shapely"),
                  f"{name}.py imports {m}")

# ---- values ------------------------------------------------------------------------------------------------------
check(values.same(None, "") and values.same("", None) and not values.same(None, 0), "empty is NULL, zero is not")
check(values.same(1, 1.0, model.REAL) and not values.same(1.0, 1.5, model.REAL), "numbers")
check(not values.same(29801011234567, 29801011234568, model.INT), "a long id differing by one is a change")
check(not values.same(29801011234567.0, 29801011234568.0, model.REAL), "also as a real")
check(not values.same(12345678.25, 12345678.26, model.REAL), "a cent on twelve million is a change")
check(values.same(0.1 + 0.2, 0.3, model.REAL) and not values.same(0.1 + 0.2, 0.3, model.REAL, 0), "rounding")
check(values.same("é", "é") and not values.same("a", "a "), "NFC, spaces kept")
check(values.same(float("nan"), float("nan"), model.REAL), "NaN")
for v, f, ok, out in (
        ("12", Field("n", "INT"), True, 12), (" ", Field("n", "INT"), True, None), ("12.5", Field("n", "INT"), False, None),
        ("12.0", Field("n", "INT"), True, 12), ("x", Field("n", "INT"), False, None), ("1_000", Field("n", "INT"), False, None),
        ("١٢", Field("n", "INT"), True, 12), (2 ** 63, Field("n", "INT"), False, None),
        ("1e999999999", Field("n", "INT"), False, None), ("9223372036854775807", Field("n", "INT"), True, 2 ** 63 - 1),
        ("1,5", Field("n", "REAL"), False, None), ("nan", Field("n", "REAL"), False, None),
        (2 ** 53 + 1, Field("n", "REAL"), False, None), ("abcd", Field("t", "TEXT", 3), False, None),
        (12.0, Field("t", "TEXT"), True, "12"), (b"x", Field("t", "TEXT"), False, None),
        ("yes", Field("b", "BOOL"), False, None), ("TRUE", Field("b", "BOOL"), True, True), (2, Field("b", "BOOL"), False, None),
        ("2026/12/01", Field("d", "DATE"), True, Stamp("date", "2026-12-01")), ("1/2/2026", Field("d", "DATE"), False, None),
        ("2026-12-01T10:00:00Z", Field("d", "DATETIME"), True, Stamp("datetime", "2026-12-01T10:00:00+00:00")),
        (Stamp("datetime", "2026-12-01T10:00:00"), Field("d", "DATE"), False, None),
        (Stamp("datetime", "2026-12-01T00:00:00"), Field("d", "DATE"), True, Stamp("date", "2026-12-01")),
        ("ff", Field("x", "BLOB"), False, None)):
    got = values.convert(v, f)
    check(got[0] == ok and (not ok or (got[1] == out and type(got[1]) is type(out))), f"convert {v!r} {f.kind}: {got}")
s = lambda a, g=None: values.digest(State(g, a), ["x", "y"])
check(s({"x": None, "y": 1}) == s({"x": "", "y": 1.0}), "digest: equal values")
for other in ({"x": "1", "y": 1}, {"y": 1}, {"x": 1, "y": None}, {"x": True, "y": 1}, {"x": None, "y": "1"}):
    check(s({"x": None, "y": 1}) != s(other), f"digest differs for {other}")

# ---- the table of section 3.1 ------------------------------------------------------------------------------------
SC = fx.schema(("x", "TEXT"), ("y", "INT"), geom="none")


def st(x, y=1):
    return State(None, {"x": x, "y": y})


def m(b, o, t, **kw):
    return core.merge_feature(b, o, t, SC, **kw)


r = m(st("a"), st("b"), st("b"))
check(r.status == "both_same" and not r.questions and r.state.a["x"] == "b", "same change twice")
r = m(st("a"), st("b"), st("a"))
check(r.status == "ours" and r.state.a["x"] == "b", "ours only")
r = m(st("a"), st("a"), st("c"))
check(r.status == "theirs" and r.state.a["x"] == "c" and r.taken[0].what == "field", "theirs only")
r = m(st("a"), st("b"), st("c"))
check(r.status == "ask" and r.state.a["x"] == "b" and r.questions[0].kind == "FIELD", "all differ: asked, ours stays")
check(core.resolve(r, {}).a["x"] == "b" and core.resolve(r, {"f:x": LATER}).a["x"] == "b", "later keeps ours")
check(core.resolve(r, {"f:x": THEIRS}).a["x"] == "c", "take theirs")
r = m(st("a", 1), st("b", 1), st("a", 2))
check(r.status == "joined" and r.state.a == {"x": "b", "y": 2}, "two fields joined")
r = m(None, st("b"), st("c"))
check(r.status == "ask" and r.questions[0].kind == "NO_BASE" and r.state.a["x"] == "b", "no base")
r = m(None, None, st("c"))
check(r.status == "theirs" and r.state.a["x"] == "c" and r.taken[0].what == "add", "new")
r = m(st("a"), st("a"), None)
check(r.status == "theirs" and r.state is None and r.taken[0].what == "delete", "deleted there")
r = m(st("a"), st("b"), None)
check(r.questions[0].kind == "GONE_THERE" and r.state.a["x"] == "b", "deleted there, changed here")
check(core.resolve(r, {"feature": THEIRS}) is None and core.resolve(r, {"feature": OURS}).a["x"] == "b", "either")
r = m(st("a"), None, st("a"))
check(r.status == "ours" and r.state is None and not r.questions, "deleted here stays deleted")
r = m(st("a"), None, st("c"))
check(r.questions[0].kind == "GONE_HERE" and r.state is None, "deleted here, changed there")
check(core.resolve(r, {"feature": THEIRS}).a["x"] == "c" and core.resolve(r, {}) is None, "either")
check(m(st("a"), None, None).state is None, "gone on both sides")

# a column the office added and filled: a deletion in the copy is asked about, not done
r = core.merge_feature(st("a"), State(None, {"x": "a", "y": 1, "new": "office"}), None, SC)
check(r.questions and r.questions[0].kind == "GONE_THERE", "ours changed in an unsent column: not deleted silently")

# constraints
SC2 = fx.schema(Field("x", "TEXT", not_null=True), Field("y", "INT", allowed=(1, 2)), geom="none")
r = core.merge_feature(st("a", 1), st("a", 1), st(None, 7), SC2)
kinds = {q.field: (q.kind, q.choices) for q in r.questions}
check(kinds == {"x": ("NOT_ALLOWED", ("ours",)), "y": ("NOT_ALLOWED", ("ours", "theirs"))}, f"constraints {kinds}")
check(r.state.a == {"x": "a", "y": 1}, "nothing taken")
check(core.resolve(r, {"f:x": THEIRS, "f:y": THEIRS}).a == {"x": "a", "y": 7}, "take anyway, never a NULL")
r = core.merge_feature(None, None, st("a", 7), SC2)
check(r.state is None and r.held is not None, "a new feature with a value not allowed waits")
check(core.resolve(r, {}) is None and core.resolve(r, {"f:y": THEIRS}).a["y"] == 7, "added only when said")

# parts for a single-part layer
SP = fx.schema(("x", "TEXT"), multi=False)
one, two = fx.square(0, 0), fx.multi(fx.square(0, 0), fx.square(50, 50))
r = core.merge_feature(State(one, {}), State(one, {}), State(two, {}), SP)
check(r.questions[0].kind == "PARTS" and r.state.g == one and r.questions[0].choices == (OURS,), "several parts")

# shapes: corners, whole, a column the room lacks
b = fx.polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
o = fx.polygon([(0, 0), (10, 0), (11, 11), (0, 12)])
t = fx.polygon([(1, 1), (10, 0), (12, 12), (0, 10)])
SG = fx.schema(("x", "TEXT"))
r = core.merge_feature(State(b, {}), State(o, {}), State(t, {}), SG)
check(r.questions[0].kind == "CORNERS" and len(r.questions[0].corners) == 1, "one corner clashes")
mine = list(wkb.read(r.state.g).rings[0])[:4]
check(mine == [(1, 1), (10, 0), (11, 11), (0, 12)], f"the other corners joined, ours at the clash: {mine}")
other = wkb.read(core.resolve(r, {"shape": THEIRS}).g).rings[0][:4]
check(list(other) == [(1, 1), (10, 0), (12, 12), (0, 12)], f"theirs at the clash, the others joined: {other}")
r = core.merge_feature({"a": 0} and State(None, {"a": "1"}), State(None, {}), State(None, {"a": "2"}))
check(not r.questions and r.state.a == {}, "without a schema a column that is gone here is skipped, as rooms do")

# undo
before, after = st("a", 1), st("c", 1)
check(core.undo(before, after, after, SC).state.a == before.a, "undo")
r = core.undo(before, after, st("d", 1), SC)
check(r.questions and r.state.a["x"] == "d", "changed since: asked")
check(core.undo(None, after, after, SC).state is None, "undo of an add")
check(core.undo(before, None, None, SC).state.a == before.a, "undo of a delete")

# ---- lift ------------------------------------------------------------------------------------------------------
F = [Field("name", "TEXT"), Field("n", "INT"), Field("secret", "TEXT")]
base = State(fx.square(100, 200, z=5.0), {"name": "a long name indeed", "n": 3, "secret": "s"})
image = State(fx.square(100, 200), {"name": "a long", "n": 3})
tol = model.Tol(1e-6)
got = core.lift(image, image.copy(), base, F, None, tol)
check(got.state.a == base.a and got.state.g == base.g and not got.problems and not got.fields, "untouched = base")
got = core.lift(image, State(image.g, {"name": "other", "n": "x", "extra": 1}), base, F, None, tol)
check(got.state.a == {"name": "other", "n": 3, "secret": "s"}, f"only what changed: {got.state.a}")
check([(p.kind, p.field, p.raw, p.choices) for p in got.problems] == [("UNREADABLE", "n", "x", ("ours",))],
      "text in a number column")
got = core.lift(image, State(image.g, {"name": "a long"}), base, F, None, tol)
check(got.lost == ["n"] and got.state.a == base.a, "a lost column changes nothing")
got = core.lift(image, State(None, dict(image.a)), base, F, None, tol)
check(got.problems[0].kind == "NO_SHAPE" and got.state.g == base.g, "no shape in the copy: keep")
moved = fx.polygon([(100, 200), (111, 200), (110, 210), (100, 210)])
got = core.lift(image, State(moved, dict(image.a)), base, F, None, tol)
check(got.problems and got.problems[0].kind == "HEIGHTS" and got.state.g == base.g, "a moved point without height")
pts = wkb.read(got.problems[0].value).rings[0]
check(pts[:4] == [(100, 200, 5), (111, 200, 0), (110, 210, 5), (100, 210, 5)], f"height 0 only if said: {pts}")
got = core.lift(None, State(fx.square(0, 0), {"name": "n", "n": "4"}), None, F, None, tol)
check(got.state.a == {"name": "n", "n": 4} and got.state.g is not None, "born in the copy")


def shift(xy):
    return [(x + 1000.0, y - 500.0) for x, y in xy]


flat = State(fx.square(100, 200), base.a)
img = State(fx.square(1100 - 2000, 700), dict(image.a))     # the copy's system: x - 1000, y + 500
img = State(fx.square(100 - 1000, 200 + 500), dict(image.a))
got = core.lift(img, img.copy(), flat, F, shift, tol)
check(got.state.g == flat.g, "another system, untouched: the base itself")
edit = fx.polygon([(-900, 700), (-889, 700), (-890, 710), (-900, 710)])
got = core.lift(img, State(edit, dict(img.a)), flat, F, shift, tol)
check(wkb.read(got.state.g).rings[0][:4] == [(100, 200), (111, 200), (110, 210), (100, 210)], "one point converted")


def broken(_xy):
    raise RuntimeError("no grid")


got = core.lift(img, State(edit, dict(img.a)), flat, F, broken, tol)
check(got.problems[0].kind == "OTHER_SYSTEM" and got.state.g == flat.g, "cannot convert: values only")

# ---- keeper ------------------------------------------------------------------------------------------------------
rows = [State(fx.square(0, 0, 3), {"x": 1}), State(fx.square(3, 0, 7), {"x": 1}), State(fx.square(10, 0, 5), {"x": 1})]
for seed in range(20):
    shuffled = rows[:]
    random.Random(seed).shuffle(shuffled)
    check(shuffled[core.keeper(shuffled, None, ["x"])] is rows[1], "the largest, whatever the order")
    check(shuffled[core.keeper(shuffled, rows[2], ["x"])] is rows[2], "the untouched one first")

# ---- the switch --------------------------------------------------------------------------------------------------
for k in ("BIRUNI_SKIP_EXTRAS",):
    os.environ.pop(k, None)
try:
    from qgis.core import QgsSettings
    from qgis.PyQt.QtCore import QCoreApplication

    QCoreApplication.setOrganizationName("biruni-test")
    QCoreApplication.setApplicationName("merge3-test")
    QgsSettings().clear()
except ImportError:
    pass


def old(a):
    return "old " + a


def boom(a):
    raise KeyError(a)


def refuse(a):
    raise merge3.Refused("not {kind}", kind=a)


def cancel(a):
    raise merge3.Cancelled()


merge3.install(None)
check(merge3.run("diwan", lambda a: "new " + a, old, "x") == "new x", "new by default")
os.environ["BIRUNI_SKIP_EXTRAS"] = "vault,merge engine"
check(merge3.run("diwan", boom, old, "x") == "old x", "environment")
os.environ["BIRUNI_SKIP_EXTRAS"] = "merge_engine"
check(not merge3.enabled("room"), "environment, the part's other spelling")
os.environ.pop("BIRUNI_SKIP_EXTRAS")
merge3.set_enabled("qfield", False)
check(not merge3.enabled("qfield") and merge3.run("qfield", boom, old, "x") == "old x", "setting")
merge3.set_enabled("qfield", True)
for bad, kind in ((refuse, merge3.Refused), (cancel, merge3.Cancelled)):
    try:
        merge3.run("diwan", bad, old, "x")
        check(False, "no fallback for " + kind.__name__)
    except kind:
        check(merge3.enabled("diwan"), "and it does not count")
for _ in range(3):
    check(merge3.run("branch", boom, old, "x") == "old x", "fallback")
check(not merge3.enabled("branch") and merge3.enabled("diwan"), "three errors switch one road off")
merge3.install(None)()
check(merge3.enabled("branch"), "for the session only")
try:
    merge3.enabled("nope")
    check(False, "unknown road")
except ValueError:
    check(True, "")

print(f"{count} checks, {len(failures)} failures")
print("FAILED" if failures else "ALL PASSED")
sys.exit(1 if failures else 0)
