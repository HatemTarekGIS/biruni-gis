"""The Settings window's rows for coordinates and measuring (program side): every legal value written and read back in
a fresh process, reset, a refused value writes nothing, and a new project really takes what the rows say.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_coords.py
"""
import json
import os

import settings_b_lib as lib

app, PHASE, BASE = lib.start("settings_coords")
from qgis.core import Qgis, QgsProject, QgsSettings, QgsUnitTypes  # noqa: E402

from biruni import crs_ui  # noqa: E402
from biruni.settings_ui import model, pages_coords, registry  # noqa: E402
from biruni.ui_kit import fmt  # noqa: E402

check = lib.check
PICK = {"new.crs": "EPSG:22992", "layer.default_crs": "EPSG:32636", "measure.decimals": 5,
        "coords.engine_list": True}
STATE = os.path.join(BASE, "state.json")


def pc_rows():
    return [r for r in registry.rows()
            if r.page == "coords" and r.scope == model.PC and r.kind != model.DOOR]


if PHASE == "write":
    before = lib.profile()
    check(registry.check() == [], f"registry.check() is empty: {registry.check()}")
    for r in pc_rows():
        r.store.read(), r.store.default(), r.store.changed()
    check(lib.profile() == before, "reading every row writes nothing")
    check(all(r.is_available() for r in pc_rows()), "every row exists on this engine")
    check(not any(r.store.changed() for r in pc_rows()), "a fresh profile has nothing changed")

    # every choice of every list is accepted and read back
    for r in pc_rows():
        if r.kind != model.CHOICE:
            continue
        bad = []
        for value, _label in r.choice_list():
            r.store.write(value)
            got = r.store.read()
            if not (got.ok and got.value == value):
                bad.append((value, got))
        check(not bad, f"{r.id}: every choice is stored and read back {bad}")
        r.store.reset()
        check(r.store.read().value == r.store.default() and not r.store.changed(), f"{r.id}: reset")

    # a new project takes the units and the measuring mode, for every unit offered
    bad = []
    for row_id, table, get in (("new.distance_unit", pages_coords.DISTANCE_UNITS, "distanceUnits"),
                               ("new.area_unit", pages_coords.AREA_UNITS, "areaUnits")):
        for word, unit in table.items():
            registry.row(row_id).store.write(word)
            QgsProject.instance().clear()
            if getattr(QgsProject.instance(), get)() != unit:
                bad.append((row_id, word, getattr(QgsProject.instance(), get)()))
    check(not bad, f"a new project takes every unit offered {bad}")

    # an open project is not touched by the rows for new projects
    project = QgsProject.instance()
    registry.row("new.distance_unit").store.write("m")
    project.clear()
    registry.row("new.distance_unit").store.write("ft")
    registry.row("new.area_unit").store.write("ac")
    check(project.distanceUnits() == Qgis.DistanceUnit.Meters, "the open project keeps its units")

    values = {}
    for r in pc_rows():
        value = PICK.get(r.id)
        if value is None:
            value = [v for v, _l in r.choice_list() if v != r.store.default()][-1]
        r.store.reset()
        check(r.store.write(value), f"{r.id}: {value!r} written")
        check(r.store.changed(), f"{r.id}: counted as changed")
        check(not r.store.write(value), f"{r.id}: the same value is not written again")
        values[r.id] = value
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(values, f)

    before = lib.profile()
    for row_id, value in (("new.crs", "EPSG:999999"), ("layer.default_crs", "C:\\x"), ("measure.decimals", 16),
                          ("measure.decimals", True), ("measure.decimals", "3"), ("new.distance_unit", "feet"),
                          ("new.measuring", True), ("layer.no_crs", "UseProjectCrs"), ("coords.format", "mgrs"),
                          ("coords.engine_list", 1), ("new.crs_rule", "UsePresetCrs")):
        r = registry.row(row_id)
        check(not r.store.write(value), f"{row_id}: {value!r} refused")
    check(lib.profile() == before, "a refused value writes nothing")
    lib.next_phase(__file__, "read", BASE)

elif PHASE == "read":
    with open(STATE, encoding="utf-8") as f:
        values = json.load(f)
    for row_id, value in values.items():
        got = registry.row(row_id).store.read()
        check(got.ok and got.value == value, f"{row_id}: {value!r} in a fresh process ({got.value!r})")
    check(crs_ui.engine_only(), "the module of the engine list sees its switch")
    check(fmt.coord(31.25, 30.05) == fmt.coord(31.25, 30.05, values["coords.format"]),
          "Biruni's panels write positions in the chosen form")
    project = QgsProject.instance()
    project.clear()
    check(QgsUnitTypes.encodeUnit(project.distanceUnits())
          == QgsUnitTypes.encodeUnit(pages_coords.DISTANCE_UNITS[values["new.distance_unit"]]),
          "a new project of a fresh process takes the distance unit")
    s = QgsSettings()
    check(s.value("app/projections/newProjectCrsBehavior") == "UsePresetCrs"
          and s.value("app/projections/defaultProjectCrs") == "EPSG:22992",
          "the two keys the engine reads for the system of a new project")
    for row_id in values:
        registry.row(row_id).store.reset()
        check(not registry.row(row_id).store.changed(), f"{row_id}: reset in a fresh process")
    lib.next_phase(__file__, "damaged", BASE)

elif PHASE == "damaged":
    s = QgsSettings()
    s.setValue("measure/decimal-places", "many")
    s.setValue("measure/display-units", "cubits")
    s.setValue("crs/unknown-crs-behavior", "Guess")
    s.setValue(fmt.COORD_KEY, "polar")
    s.setValue("app/projections/defaultProjectCrs", "EPSG:0")
    before = lib.profile()
    for row_id in ("measure.decimals", "new.distance_unit", "layer.no_crs", "coords.format", "new.crs"):
        r = registry.row(row_id)
        got = r.store.read()
        check(not got.ok and got.value == r.store.default(), f"{row_id}: a damaged value is flagged {got}")
    check(lib.profile() == before, "damaged values are not rewritten")
    for row_id in ("measure.decimals", "new.distance_unit", "layer.no_crs", "coords.format", "new.crs"):
        r = registry.row(row_id)
        r.store.reset()
        check(r.store.read().ok, f"{row_id}: reset repairs it")

lib.finish()
