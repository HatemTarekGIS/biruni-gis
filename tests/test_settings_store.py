"""The Settings window's store (settings_ui\\store.py) and its registry: every row kind, on the real settings.

Three processes on one profile: the first writes, the second reads back and damages the stored values, the third
looks at the damaged ones. Each run has its own empty profile and its own global settings file.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_store.py
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
PHASE = sys.argv[1] if len(sys.argv) > 1 else "write"
BASE = sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp(prefix="settings_store_")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.path.join(BASE, "profile")

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsNetworkAccessManager,  # noqa: E402
                       QgsProject, QgsSettings, QgsUnitTypes)
from qgis.PyQt.QtCore import QCoreApplication, QSettings  # noqa: E402
from qgis.PyQt.QtGui import QColor, QFontDatabase  # noqa: E402

GLOBAL = os.path.join(BASE, "global.ini")
if PHASE == "write":
    with open(GLOBAL, "w", encoding="utf-8") as f:
        f.write("[test]\nfromglobal=true\nmode=b\n[digitizing]\ndefault-snap-enabled=true\n")
QgsSettings.setGlobalSettingsPath(GLOBAL)
app = QgsApplication([], True)
QCoreApplication.setApplicationName("biruni_settings_test")   # one settings file for the three processes
app.initQgis()

from biruni import autosave, i18n  # noqa: E402
from biruni.crs import favourites  # noqa: E402
from biruni.settings_ui import model, office_file, registry, store  # noqa: E402

failures = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        failures.append(what)


def profile_file():
    return QgsSettings().fileName()


def profile():
    """Every key of the profile's own file, with its value."""
    q = QSettings(profile_file(), QSettings.Format.IniFormat)
    return {k: repr(q.value(k)) for k in q.allKeys()}


def make_rows():
    """{id: Row}: one or more of every kind, each with its real store."""
    pairs = lambda *values: tuple((v, str(v)) for v in values)  # noqa: E731
    prj = QgsProject.instance
    def row(rid, kind, st, **kw):
        kw.setdefault("scope", model.PC)
        return model.Row(rid, "p", "g", kw.pop("scope"), kind, rid, "hint", store=st, **kw)

    out = [
        row("bool.tree", model.BOOL, store.tree("digitizing", "reuse-last-values"), portable=True),
        row("bool.inverted", model.BOOL, store.tree("digitizing", "disable-enter-attribute-values-dialog",
                                                     to=lambda v: not v, back=lambda v: not v)),
        row("bool.biruni", model.BOOL, store.tree("digitizing", "default-snap-enabled", default=True)),
        row("bool.plain", model.BOOL, store.plain("test/flag", model.BOOL, False)),
        row("bool.global", model.BOOL, store.plain("test/fromglobal", model.BOOL, False)),
        row("int.tree", model.INT, store.tree("measure", "decimal-places"), low=0, high=15),
        row("float.tree", model.FLOAT, store.tree("digitizing", "default-snapping-tolerance"), low=0, high=1000),
        row("choice.enum", model.CHOICE, store.tree("crs", "unknown-crs-behavior", **store.mapping(
            {"leave": "NoAction", "ask": "PromptUserForCrs", "map": "UseProjectCrs", "fixed": "UseDefaultCrs"})),
            choices=pairs("leave", "ask", "map", "fixed")),
        row("choice.snap", model.CHOICE, store.tree("digitizing", "default-snap-type", **store.mapping(
            {"vertex": "Vertex", "segment": "Segment"})), choices=pairs("vertex", "segment")),
        row("choice.int", model.CHOICE, store.tree("digitizing", "validate-geometries"), choices=pairs(0, 1, 2)),
        row("choice.unit", model.CHOICE, store.tree("measure", "display-units", default="meters"),
            choices=lambda: pairs("meters", "feet", "km")),
        row("choice.plain", model.CHOICE, store.plain("test/mode", model.CHOICE, "a"), choices=pairs("a", "b", "c")),
        row("text.plain", model.TEXT, store.plain("test/name", model.TEXT, "")),
        row("crs.tree", model.CRS, store.tree("crs", "layer-default-crs")),
        row("crs.plain", model.CRS, store.plain("app/projections/defaultProjectCrs", model.CRS, "EPSG:4326")),
        row("list.favourites", model.CRS_LIST, store.own(favourites.load, lambda codes: QgsSettings().setValue(
            favourites.KEY, ";".join(codes)), [], key=favourites.KEY), portable=True),
        row("scales.tree", model.SCALES, store.tree("map", "default_scales")),
        row("font.tree", model.FONT, store.tree("layout", "default-font", default="")),
        row("folder.plain", model.FOLDER, store.plain("test/folder", model.FOLDER, "")),
        row("int.own", model.INT, store.own(autosave.minutes, autosave.set_minutes, autosave.DEFAULT_MINUTES,
                                            key=autosave.MINUTES_KEY), low=0, high=120),
        row("text.null", model.TEXT, store.own(QgsApplication.nullRepresentation,
                                               QgsApplication.setNullRepresentation, "(empty)", key="qgis/null-value")),
        row("int.timeout", model.INT, store.own(QgsNetworkAccessManager.timeout, QgsNetworkAccessManager.setTimeout,
                                                60000, key="network/network-timeout"), low=1000, high=600000),
        row("project.unit", model.CHOICE, store.project(
            lambda: QgsUnitTypes.encodeUnit(prj().distanceUnits()),
            lambda v: prj().setDistanceUnits(QgsUnitTypes.decodeDistanceUnit(v)[0]), "meters"),
            choices=pairs("meters", "feet", "km"), scope=model.PROJECT),
        row("project.colour", model.COLOUR, store.project(
            lambda: prj().backgroundColor().name(), lambda v: prj().setBackgroundColor(QColor(v)), "#ffffff"),
            scope=model.PROJECT),
        row("project.crs", model.CRS, store.project(
            lambda: prj().crs().authid(), lambda v: prj().setCrs(QgsCoordinateReferenceSystem(v)), None),
            scope=model.PROJECT),
    ]
    return {r.id: r for r in out}


installed = QFontDatabase.families()[0]
folder = os.path.join(BASE, "a folder")
# id: (a value that is not the default, illegal values)
CASES = {
    "bool.tree": (True, ["true", 1, None]),
    "bool.inverted": (False, ["no", 0]),
    "bool.biruni": (False, ["false"]),
    "bool.plain": (True, ["1", 1.0]),
    "bool.global": (False, [2]),
    "int.tree": (5, [True, 3.0, "4", -1, 16]),
    "float.tree": (20.5, [True, "12", float("nan"), float("inf"), -1.0, 1001]),
    "choice.enum": ("ask", ["Nope", "PromptUserForCrs", 1]),
    "choice.snap": ("segment", ["Segment", "both"]),
    "choice.int": (2, ["2", True, 3]),
    "choice.unit": ("feet", ["parsec"]),
    "choice.plain": ("c", ["d", None]),
    "text.plain": ("مكتب الوادي", ["x" * 81, "a\nb", "a\u202eb", "a\x00", 5]),
    "crs.tree": ("EPSG:32636", ["EPSG:999999", "32636", "EPSG:32636; x", "", 4326, "C:\\a"]),
    "crs.plain": ("EPSG:22992", ["nope:1"]),
    "list.favourites": (["EPSG:22992", "EPSG:32636"], ["EPSG:22992", ["EPSG:999999"], [1], ["EPSG:1;2"],
                                                       ["EPSG:%d" % (32601 + i % 60) for i in range(201)] + ["x"]]),
    "scales.tree": (["1:500", "1:250"], [[], ["500"], ["1:0"], ["1:%d" % i for i in range(1, 32)], "1:500", [500]]),
    "font.tree": (installed, ["No Such Font 123", 7, "a\u202e"]),
    "folder.plain": (folder, [os.path.join(BASE, "missing"), 3]),
    "int.own": (10, [-1, 121, True, "10"]),
    "text.null": ("—", ["x" * 81, "a\tb"]),
    "int.timeout": (30000, [500, 700000, 30000.0]),
    "project.unit": ("feet", ["parsec"]),
    "project.colour": ("#336699", ["red", "#12345", 5]),
    "project.crs": ("EPSG:32636", ["EPSG:999999"]),
}
# the value read after reset in a fresh process, and whether the profile then holds nothing of its own
RESET = {
    "bool.tree": (False, False), "bool.inverted": (True, False), "bool.biruni": (True, True),
    "bool.plain": (False, False), "bool.global": (True, False), "int.tree": (3, False), "float.tree": (12.0, False),
    "choice.enum": ("leave", False), "choice.snap": ("vertex", False), "choice.int": (1, False),
    "choice.unit": ("meters", False), "choice.plain": ("b", False), "text.plain": ("", False),
    "crs.tree": ("EPSG:4326", False), "crs.plain": ("EPSG:4326", False), "list.favourites": ([], True),
    "font.tree": ("", False), "folder.plain": ("", False), "int.own": (5, True), "text.null": ("(empty)", True),
    "int.timeout": (60000, True),
}


def write_phase():
    os.makedirs(folder, exist_ok=True)
    rows = make_rows()
    check(set(rows) == set(CASES), "every row has a case")
    kinds = {r.kind for r in rows.values()} | {model.DOOR}
    check(kinds == set(model.KINDS), f"every kind is tried ({sorted(set(model.KINDS) - kinds)})")
    check(all(r.is_available() for r in rows.values()), "every setting of the rows exists in this engine")

    before = profile()
    mtime = os.path.getmtime(profile_file()) if os.path.exists(profile_file()) else None
    for r in rows.values():
        v = r.store.read()
        r.store.default(), r.store.changed(), r.is_available(), r.choice_list()
        check(v.ok and not (v.own and r.scope == model.PC), f"{r.id}: empty profile reads well, nothing of its own {v}")
    QgsSettings().sync()
    after = profile()
    check(after == before and (os.path.getmtime(profile_file()) if os.path.exists(profile_file()) else None) == mtime,
          f"reading wrote nothing ({set(after) ^ set(before)})")

    check(rows["bool.global"].store.read().value is True and rows["bool.global"].store.default() is True,
          "a global file's line is the default of a plain row")
    check(rows["choice.plain"].store.default() == "b", "a global line wins over the default given in code")
    check(rows["bool.biruni"].store.read().value is False and rows["bool.biruni"].store.default() is True,
          "snapping: what the engine does is read, Biruni's default is kept (the global line does not count)")
    check(rows["bool.tree"].store.write(False) is False and rows["int.tree"].store.write(3) is False
          and profile() == after, "writing the value in force writes nothing")

    rows["bool.biruni"].store.write(True)    # what Biruni stores at first start (engine_defaults)
    for rid, (good, bad) in CASES.items():
        r = rows[rid]
        for value in bad:
            ok, _v, message = store.validate(r, value)
            was, shown = profile(), r.store.read().value
            wrote = r.store.write(value)
            check(not ok and message and not wrote and profile() == was and r.store.read().value == shown,
                  f"{rid}: {str(value)[:40]!r} is refused and nothing is written")
        ok, checked, _m = store.validate(r, good)
        check(ok and checked == good, f"{rid}: {good!r} is valid ({checked!r})")
        check(r.store.write(good) is True and r.store.read().value == good, f"{rid}: written and read back")
        if r.scope == model.PC:
            check(r.store.read().own and r.store.changed(), f"{rid}: it is the user's own and counts as changed")
        check(r.store.write(good) is False, f"{rid}: the same value again is not a write")
    check(rows["bool.biruni"].store.write(True) is True and "digitizing/default-snap-enabled" in profile()
          and not rows["bool.biruni"].store.changed(),
          "Biruni's default (snapping on) is stored, not removed, and is not a change")
    rows["bool.biruni"].store.write(False)
    check(rows["bool.biruni"].store.read().value is False and "digitizing/default-snap-enabled" in profile(),
          "snapping off, the engine's own default, is stored too: Biruni's start would turn a missing value on")
    check(rows["int.tree"].store.write(3) is True and "measure/decimal-places" not in profile(),
          "writing the default removes the user's value")
    rows["int.tree"].store.write(5)
    check(rows["bool.global"].store.write(True) is True and "test/fromglobal" not in profile(),
          "writing the global file's value removes the user's value")
    rows["bool.global"].store.write(False)
    check(QgsApplication.nullRepresentation() == "—", "the empty-value word is changed in memory too")

    calls = []
    r = model.Row("after.row", "p", "g", model.PC, model.BOOL, "n", "h",
                  store=store.plain("test/after", model.BOOL, False, after=calls.append))
    r.store.write(True), r.store.write(True), r.store.write("x"), r.store.reset()
    check(calls == [True, False], f"after() follows each real write and reset ({calls})")

    def boom(_v):
        raise RuntimeError("boom")

    r = model.Row("broken.set", "p", "g", model.PC, model.BOOL, "n", "h", store=store.own(lambda: False, boom, False))
    check(r.store.write(True) is False, "a setter that fails gives False, no error")
    r = model.Row("broken.get", "p", "g", model.PC, model.BOOL, "n", "h",
                  store=store.own(lambda: boom(None), boom, True))
    v = r.store.read()
    check(v == store.Value(False, True, None, False), f"a getter that fails is flagged, with the default ({v})")
    r = model.Row("gone.row", "p", "g", model.PC, model.BOOL, "n", "h", store=store.tree("no-such", "entry"))
    r2 = model.Row("gone.two", "p", "g", model.PC, model.BOOL, "n", "h", store=store.tree("measure", "no-such"))
    for x in (r, r2):
        check(not x.is_available() and x.store.read().ok is False and x.store.write(True) is False
              and x.store.reset() is False and x.store.changed() is False,
              f"{x.id}: a missing entry makes the row unavailable, never an error")

    # the office file's value is the default while it is in force
    real = office_file.office_value
    office_file.office_value = lambda row_id: {"bool.tree": True, "list.favourites": ["EPSG:32637"]}.get(row_id)
    try:
        s = rows["bool.tree"].store
        check(s.default() is True and s.read().value is True and not s.changed(),
              "office: its value is the default, and a row equal to it is not a change")
        check(s.write(False) is True and s.changed(), "office: the engine's default is then a change")
        check(s.reset() is True and s.read().value is True and s.read().own, "office: reset returns to its value")
        office_file.office_value = lambda row_id: "rubbish"
        check(s.default() is False, "office: a value that is not valid is ignored")
    finally:
        office_file.office_value = real

    QgsSettings().sync()
    with open(os.path.join(BASE, "written.json"), "w", encoding="utf-8") as f:
        json.dump({rid: rows[rid].store.read().value for rid in CASES if rows[rid].scope == model.PC}, f)


def read_phase():
    rows = make_rows()
    with open(os.path.join(BASE, "written.json"), encoding="utf-8") as f:
        written = json.load(f)
    for rid, value in written.items():
        v = rows[rid].store.read()
        check(v.ok and store.same(v.value, value), f"{rid}: a fresh process reads {value!r} ({v.value!r})")
    for rid, (value, own) in RESET.items():
        r = rows[rid]
        r.store.reset()
        v = r.store.read()
        check(v.ok and store.same(v.value, value) and v.own == own and not r.store.changed(),
              f"{rid}: reset gives {value!r}, {'kept' if own else 'removed'} ({v})")
        check(r.store.reset() is False, f"{rid}: a second reset does nothing")
    s = rows["scales.tree"].store
    check(s.reset() is True and not s.read().own and len(s.read().value) == 11, "scales: reset to the engine's list")

    # a profile with a wrong value for every row
    q = QSettings(profile_file(), QSettings.Format.IniFormat)
    for rid, key, raw in DAMAGE:
        q.setValue(key, raw)
    q.sync()


DAMAGE = [
    ("bool.tree", "digitizing/reuse-last-values", "Bogus"),
    ("bool.inverted", "digitizing/disable-enter-attribute-values-dialog", "Bogus"),
    ("bool.biruni", "digitizing/default-snap-enabled", "7"),
    ("bool.plain", "test/flag", "maybe"),
    ("int.tree", "measure/decimal-places", "99"),
    ("float.tree", "digitizing/default-snapping-tolerance", "Bogus"),
    ("choice.enum", "crs/unknown-crs-behavior", "Bogus"),
    ("choice.snap", "digitizing/default-snap-type", "VertexAndSegment"),
    ("choice.int", "digitizing/validate-geometries", "77"),
    ("choice.plain", "test/mode", "z"),
    ("text.plain", "test/name", "y" * 200),
    ("crs.tree", "crs/layer-default-crs", "EPSG:999999"),
    ("crs.plain", "app/projections/defaultProjectCrs", "rubbish"),
    ("list.favourites", "biruni/crs/favourites", "rubbish;EPSG:4326"),
    ("scales.tree", "map/default_scales", "Bogus"),
    ("int.own", "biruni/autosave/minutes", "Bogus"),
]


def damaged_phase():
    rows = make_rows()
    DAMAGE[-1] = ("int.own", autosave.MINUTES_KEY, "Bogus")
    before = profile()
    for rid, key, _raw in DAMAGE:
        r = rows[rid]
        v = r.store.read()
        check(not v.ok and v.own and store.same(v.value, r.store.default()) and (rid == "int.own" or v.raw is not None)
              and r.store.changed(), f"{rid}: a value that is not understood is flagged, the default shown ({v})")
    QgsSettings().sync()
    check(profile() == before, "looking at damaged values rewrote nothing")
    for rid, key, _raw in DAMAGE:
        r = rows[rid]
        r.store.reset()
        check(r.store.read().ok and not r.store.changed(), f"{rid}: reset repairs it ({r.store.read()})")

    lists_part(rows)
    registry_part()


def lists_part(rows):
    """A stored list that could not be added today is still read, and its other items can still be changed."""
    s = rows["list.favourites"].store
    QgsSettings().setValue(favourites.KEY, "EPSG:999999;EPSG:4326")
    check(s.read().ok and s.read().value == ["EPSG:999999", "EPSG:4326"], "favourites: an unknown code is not flagged")
    check(s.write(["EPSG:999999"]) is True and s.read().value == ["EPSG:999999"], "favourites: another can be removed")
    s = rows["scales.tree"].store
    long = ["1:%d" % (100 + i) for i in range(40)]
    QgsSettings().setValue("map/default_scales", long)
    check(s.read().ok and len(s.read().value) == 40, "scales: a long list from the engine's window is read")
    check(s.write(long[1:]) is True and s.write(long + ["1:5"]) is False, "scales: it can shrink, not grow")


def registry_part():
    registry.reload()
    check(registry.pages() is not None and registry.check() == [], f"the real pages check clean ({registry.check()})")
    real = registry.MODULES
    registry.MODULES = real + ("pages_no_such",)
    try:
        registry.reload()
        registry.pages()
        check(any("pages_no_such" in p for p in registry.check()),
              "a page module that fails to load is left out and named")
    finally:
        registry.MODULES = real
        registry.reload()

    def page(*page_rows, **kw):
        registry._state["pages"] = [model.Page("p", "Page", "icon", page_rows, **kw)]
        registry._state["failed"] = []
        return registry.check()

    def row(rid="a.b", kind=model.BOOL, st=None, scope=model.PC, **kw):
        if st is None and kind != model.DOOR:
            st = store.plain(f"test/{rid}", kind, None)
        return model.Row(rid, "p", "g", scope, kind, "name", "hint", store=st, **kw)

    check(page(row(portable=True)) == [], f"a good portable row passes ({registry.check()})")
    check(registry.row("a.b") is not None and registry.rows()[0].id == "a.b" and registry.row("x") is None,
          "row() and rows()")
    for word in ("key", "token", "secret", "password", "authcfg", "identity", "seed", "credential", "proxy", "trust",
                 "allowed", "dir", "folder", "path", "recent", "last"):
        found = page(row(st=store.plain(f"biruni/x/my-{word.upper()}", model.BOOL, False), portable=True))
        check(any("office file" in p for p in found), f"a portable row on a key with '{word}' is refused")
    for key in registry.SAFE_KEYS:
        path, name = key.split("/")
        check(page(row(st=store.tree(path, name), portable=True)) == [], f"{key} may travel")
    cases = {
        "a portable folder": [row(kind=model.FOLDER, portable=True)],
        "a portable door": [row(kind=model.DOOR, run=print, portable=True)],
        "a portable project row": [row(st=store.project(bool, bool, False), scope=model.PROJECT, portable=True)],
        "a portable own row without key": [row(st=store.own(bool, bool, False), portable=True)],
        "a door without run": [row(kind=model.DOOR)],
        "no store": [model.Row("a.b", "p", "g", model.PC, model.BOOL, "n", "h")],
        "a choice without choices": [row(kind=model.CHOICE)],
        "the same id twice": [row(), row(st=store.plain("test/other", model.BOOL, False))],
        "two rows on one key": [row("a.b", st=store.plain("test/k", model.BOOL, False)),
                                row("a.c", st=store.plain("test/k", model.BOOL, False))],
        "a project row without a project store": [row(scope=model.PROJECT)],
        "a wrong twin": [row(st=store.project(bool, bool, False), scope=model.PROJECT, twin="no.such")],
        "low above high": [row(kind=model.INT, low=5, high=1)],
        "a default that is not a value of the row": [row(st=store.plain("test/d", model.BOOL, "yes"))],
        "an unknown kind": [row(kind="slider", st=store.plain("test/u", "slider", None))],
    }
    for what, page_rows in cases.items():
        check(page(*page_rows) != [], f"check() finds {what}")
    check(page(engine=(("x", "nowhere", "p"),)) != [], "check() finds a bad engine door")
    check(model.texts("Save") == ["Save", "حفظ"], f"texts(): the English text and its Arabic ({model.texts('Save')})")
    i18n.init("ar")
    check(model.texts(i18n.tr("Save")) == ["حفظ", "Save"], "texts(): from the Arabic back to the English")
    i18n.init("en_US")
    registry.reload()


print(f"# {PHASE}: engine {Qgis.version()}")
{"write": write_phase, "read": read_phase, "damaged": damaged_phase}[PHASE]()
code = 1 if failures else 0
if PHASE == "write":
    for phase in ("read", "damaged"):
        sys.stdout.flush()
        code = subprocess.run([sys.executable, os.path.abspath(__file__), phase, BASE]).returncode or code
    print("ALL PASS" if not code else "FAILED")
elif failures:
    print(f"{len(failures)} FAILED in phase {PHASE}")
sys.stdout.flush()
os._exit(code) if PHASE != "write" else sys.exit(code)
