"""Comparisons for the tests and pictures of the merge window: real plans, made by the real engine through the
memory Source. Parcels of 20 m in EPSG:32637."""
import os
import tempfile

from merge3_fixtures import MemorySource, State, polygon, schema, square

from biruni.merge3 import model, plan  # noqa: E402

CRS = "EPSG:32637"
X0, Y0 = 500000.0, 2500000.0
SIDE = 20.0

_TEXT = {"en": {"feature": "Parcel {n}", "owners": ("Ahmed Saleh", "Khalid Nasser", "Mona Adel", "Sami Faris",
                                                     "Huda Karim", "Omar Zaid"),
                "uses": ("Residential", "Commercial", "Public"), "who": "Khalid", "layers": ("Parcels", "Water points",
                                                                                           "Roads", "Buildings"),
                "names": {"owner": "Owner", "land_use": "Land use", "area": "Area (m2)", "floors": "Floors"}},
         "ar": {"feature": "قطعة {n}", "owners": ("أحمد صالح", "خالد ناصر", "منى عادل", "سامي فارس", "هدى كريم",
                                                  "عمر زيد"),
                "uses": ("سكني", "تجاري", "خدمات"), "who": "خالد", "layers": ("القطع", "نقاط المياه", "الطرق",
                                                                             "المباني"),
                "names": {"owner": "المالك", "land_use": "الاستعمال", "area": "المساحة (م٢)", "floors": "الأدوار"}}}


def text(lang):
    return _TEXT["ar" if lang == "ar" else "en"]


def crs_wkt(authid=CRS):
    from qgis.core import QgsCoordinateReferenceSystem

    return QgsCoordinateReferenceSystem(authid).toWkt()


def parcel_schema(crs=None, extra=()):
    s = schema(("owner", model.TEXT), ("land_use", model.TEXT), ("area", model.REAL), ("floors", model.INT), *extra)
    s.crs = crs_wkt() if crs is None else crs
    return s


def corners(i):
    col, row = i % 4, i // 4
    x, y = X0 + col * (SIDE + 4), Y0 + row * (SIDE + 4)
    return [(x, y), (x + SIDE, y), (x + SIDE, y + SIDE), (x, y + SIDE)]


def parcels(n, lang="en"):
    t = text(lang)
    return {i: State(polygon(corners(i)), {"owner": t["owners"][i % len(t["owners"])],
                                           "land_use": t["uses"][i % len(t["uses"])], "area": SIDE * SIDE,
                                           "floors": 1 + i % 3}) for i in range(n)}


def moved(state, at, dx, dy, i):
    c = corners(i)
    c[at] = (c[at][0] + dx, c[at][1] + dy)
    return State(polygon(c), dict(state.a))


def with_values(state, **values):
    return State(state.g, dict(state.a, **values))


def info(keys, lang, **more):
    t = text(lang)
    return {k: dict({"label": t["feature"].format(n=100 + k)}, **more) for k in keys}


def build(source, folder=None):
    return plan.build(source, folder or tempfile.mkdtemp(prefix="merge_plan_"))


def make(base, ours, theirs, lang="en", sch=None, extra_info=None, **kw):
    """A plan from dicts: ``theirs`` = {key: State} of the copy (a missing key: deleted), or a list of rows."""
    rows = theirs if isinstance(theirs, list) else list(theirs.items())
    labels = info(range(max(len(base), 1) + 50), lang)
    for k, v in (extra_info or {}).items():
        labels.setdefault(k, {}).update(v)
    source = MemorySource(sch or parcel_schema(), base, ours, rows, info=labels, **kw)
    return build(source)


def _sides(n, lang):
    base = parcels(n, lang)
    return base, {k: s.copy() for k, s in base.items()}, {k: s.copy() for k, s in base.items()}


def summary(lang):
    """Nothing to decide: applied, kept, the same on both sides, joined, new."""
    t = text(lang)
    base, ours, theirs = _sides(24, lang)
    for i in range(0, 7):
        theirs[i] = with_values(theirs[i], owner=t["owners"][(i + 1) % 6])
    for i in range(7, 12):
        ours[i] = with_values(ours[i], floors=7)
    for i in (12, 13):
        ours[i] = with_values(ours[i], land_use=t["uses"][0] + " +")
        theirs[i] = with_values(theirs[i], land_use=t["uses"][0] + " +")
    for i in (14, 15, 16):
        ours[i] = with_values(ours[i], floors=9)
        theirs[i] = with_values(theirs[i], area=401.5)
    rows = list(theirs.items()) + [(None, State(square(X0 + 200 + k * 30, Y0, SIDE),
                                                  {"owner": t["owners"][k], "land_use": t["uses"][1], "area": 400.0,
                                                   "floors": 2})) for k in range(4)]
    return make(base, ours, rows, lang)


def fields(lang, n=3):
    """The same column changed on both sides of ``n`` parcels."""
    t = text(lang)
    base, ours, theirs = _sides(12, lang)
    for i in range(n):
        ours[i] = with_values(ours[i], owner=t["owners"][(i + 1) % 6])
        theirs[i] = with_values(theirs[i], owner=t["owners"][(i + 2) % 6])
    theirs[8] = with_values(theirs[8], floors=5)
    who = {i: {"who": t["who"], "when": "2026-12-24T14:20"} for i in range(n)}
    return make(base, ours, theirs, lang, extra_info=who)


def shape_clash(lang):
    """One corner moved two ways, and another corner of each side that joins."""
    base, ours, theirs = _sides(8, lang)
    ours[5] = moved(moved(ours[5], 2, 6.0, 5.0, 5), 2, 6.0, 5.0, 5)
    c = corners(5)
    a, b = list(c), list(c)
    a[2] = (c[2][0] + 7, c[2][1] + 2)          # here
    a[0] = (c[0][0] - 3, c[0][1] - 3)
    b[2] = (c[2][0] + 1, c[2][1] + 8)          # the copy
    b[1] = (c[1][0] + 4, c[1][1] - 2)
    ours[5] = State(polygon(a), dict(base[5].a))
    theirs[5] = State(polygon(b), dict(base[5].a))
    return make(base, ours, theirs, lang)


def shape_group(lang, n=14):
    """The same corner moved on both sides of ``n`` parcels: some by millimetres, some by metres."""
    base, ours, theirs = _sides(20, lang)
    for i in range(n):
        step = 0.004 if i % 3 else 1.2 + i * 0.1
        ours[i] = moved(base[i], 2, 0.5, 0.5, i)
        theirs[i] = moved(base[i], 2, 0.5 + step, 0.5, i)
    return make(base, ours, theirs, lang)


def gone(lang):
    """Deleted in the copy and changed here, and two that are only deleted."""
    t = text(lang)
    base, ours, theirs = _sides(16, lang)
    ours[2] = with_values(ours[2], owner=t["owners"][4], floors=6)
    for k in (2, 9, 10):
        del theirs[k]
    theirs[4] = with_values(theirs[4], floors=8)
    return make(base, ours, theirs, lang, extra_info={2: {"who": t["who"], "when": "2026-12-23"}})


def two_sided(lang):
    """A copy made by an older version: nothing says which side changed a value."""
    t = text(lang)
    base, ours, theirs = _sides(14, lang)
    for i in range(0, 5):
        theirs[i] = with_values(theirs[i], owner=t["owners"][(i + 1) % 6])
    for i in range(5, 8):
        theirs[i] = with_values(theirs[i], land_use="")
    for i in range(8, 10):
        theirs[i] = moved(theirs[i], 2, 2.0, 1.0, i)
    who = {i: {"who": t["who"], "when": "2026-12-22"} for i in range(0, 2)}
    return make(base, ours, theirs, lang, mode="two-sided", extra_info=who)


def divided(lang):
    """A parcel divided in two in the copy, changed here as well: one tied decision."""
    base, ours, theirs = _sides(6, lang)
    c = corners(1)
    mid = (c[0][0] + c[1][0]) / 2
    left = polygon([c[0], (mid + 3, c[0][1]), (mid + 3, c[3][1]), c[3]])
    right = polygon([(mid + 3, c[0][1]), c[1], c[2], (mid + 3, c[2][1])])
    ours[1] = moved(base[1], 2, 2.0, 3.0, 1)
    rows = [(k, v) for k, v in theirs.items() if k != 1]
    rows += [(1, State(left, dict(base[1].a, area=260.0))), (1, State(right, dict(base[1].a, area=140.0)))]
    return make(base, ours, rows, lang, extra_info={1: {"note": "parts:2"}})


def new_column(lang):
    base, ours, theirs = _sides(8, lang)
    value = "ملاحظة" if lang == "ar" else "checked"
    rows = [(k, with_values(v, checked=value) if k < 5 else v) for k, v in theirs.items()]
    return make(base, ours, rows, lang, new_columns=[model.Field("checked", model.TEXT)])


def big(n, lang="en", folder=None):
    """``n`` questions: one column changed both ways on every parcel."""
    base = parcels(n, lang)
    ours = {k: with_values(v, owner=f"here {k}") for k, v in base.items()}
    theirs = {k: with_values(v, owner=f"copy {k}") for k, v in base.items()}
    return make(base, ours, theirs, lang)


def strings_file():
    """The lane's strings.json (scratch), for the Arabic runs until they are merged into the language files."""
    here = os.environ.get("MERGE3_STRINGS")
    if here:
        return here
    path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "r4", "A", "strings.json"))
    return path if os.path.exists(path) else ""


def boot(lang="en"):
    """``ui_kit.testing.boot`` with this lane's strings."""
    import json

    from biruni import i18n
    from biruni.ui_kit import testing

    app = testing.boot(lang)
    path = strings_file()
    if lang == "ar" and path:
        with open(path, encoding="utf-8") as f:
            i18n._strings.update(json.load(f)["ar"])
    return app
