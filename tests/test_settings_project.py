"""The Settings window's project rows, on a real project with real layers: changed at once, saved in the file and read
back in a fresh process; a read-only project is never changed; the notes and their actions.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_project.py
"""
import json
import os
import stat

import settings_b_lib as lib

app, PHASE, BASE = lib.start("settings_project")
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsProject, QgsSnappingConfig, QgsVectorFileWriter,  # noqa
                       QgsVectorLayer)

from biruni.settings_ui import model, notes, project_rows, registry  # noqa: E402

check = lib.check
QGZ = os.path.join(BASE, "Alpha.qgs")
STATE = os.path.join(BASE, "state.json")
PICK = {"project.crs": "EPSG:22992", "project.distance_unit": "ft", "project.area_unit": "ac",
        "project.measuring": "flat", "project.snap": True, "project.snap_type": "vertex_segment",
        "project.snap_tolerance": 0.25, "project.snap_unit": "map", "project.topological": True}


def rows():
    return [r for r in registry.rows() if r.scope == model.PROJECT and r.page in ("coords", "editing")]


def row(row_id):
    return registry.row(row_id).store


def layer_file():
    path = os.path.join(BASE, "parcels.gpkg")
    memory = QgsVectorLayer("Polygon?crs=EPSG:22992&field=name:string", "parcels", "memory")
    options = QgsVectorFileWriter.SaveVectorOptions()
    QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    return path


def bytes_of(path):
    with open(path, "rb") as f:
        return f.read(), os.path.getmtime(path)


if PHASE == "write":
    project = QgsProject.instance()
    project.clear()
    project.addMapLayer(QgsVectorLayer(layer_file(), "parcels", "ogr"))
    check(project.write(QGZ), "a real project with a real layer is saved")
    check({r.id for r in rows()} == set(PICK), "every project row of the two pages is tried")

    before, file_before = lib.profile(), bytes_of(QGZ)
    project.setDirty(False)
    for r in rows():
        r.store.read(), r.store.default(), r.store.changed()
    for page in notes.PROJECT_PAGES:
        notes.for_page(page, project)
    project_rows.lock_reason(), project_rows.title()
    check(not project.isDirty() and lib.profile() == before and bytes_of(QGZ) == file_before,
          "reading every row and note writes nothing")

    # a project without a system: no measuring default, and no reset of the system
    check(row("project.measuring").default() is None and not row("project.measuring").changed(),
          "no system: the measuring row shows no difference")
    check(row("project.crs").default() is None and not row("project.crs").reset(), "the system is never reset")

    for row_id, value in PICK.items():
        project.setDirty(False)
        store = row(row_id)
        wrote = store.write(value)
        got = store.read()
        # the system first: on an empty value the measuring row is already flat
        check(got.ok and got.value == value and (wrote or row_id == "project.measuring"),
              f"{row_id}: {value!r} at once ({got.value!r})")
        check(not wrote or project.isDirty(), f"{row_id}: the project is marked changed")
    check(project.crs().authid() == "EPSG:22992" and project.distanceUnits() == Qgis.DistanceUnit.Feet
          and project.areaUnits() == Qgis.AreaUnit.Acres and project.ellipsoid() == "NONE"
          and project.topologicalEditing(), "the project holds the values")
    config = project.snappingConfig()
    check(config.enabled() and config.typeFlag() == Qgis.SnappingType.Vertex | Qgis.SnappingType.Segment
          and config.tolerance() == 0.25 and config.units() == Qgis.MapToolUnit.Project, "and the snapping")

    check(row("project.measuring").write("ellipsoid") and project.ellipsoid() == "EPSG:7020",
          "on the ellipsoid means the ellipsoid of the project's system (Helmert 1906)")
    row("project.measuring").write("flat")
    check(row("project.distance_unit").changed() and row("project.distance_unit").default() == "m",
          "differs from what new projects take")

    for row_id, value in (("project.crs", "EPSG:999999"), ("project.distance_unit", "cubit"),
                          ("project.area_unit", True), ("project.measuring", "NONE"), ("project.snap", 1),
                          ("project.snap_tolerance", -2.0), ("project.snap_type", "none"),
                          ("project.snap_unit", "layer")):
        project.setDirty(False)
        check(not row(row_id).write(value) and not project.isDirty(), f"{row_id}: {value!r} refused")

    project_rows.change(lambda p: (project_rows.set_background_colour(p, "#101820"),
                                   project_rows.set_selection_colour(p, "#80ff0000"),
                                   project_rows.set_file_paths(p, "full")))
    check(project_rows.background_colour(project) == "#101820"
          and project_rows.selection_colour(project) == "#80ff0000"
          and project_rows.file_paths(project) == "full", "colours and paths through the helpers")
    check(project_rows.new_background_colour() == "#ffffff" and project_rows.new_selection_colour() == "#ffff00",
          "what a new project takes")

    check(project.write(QGZ), "saved")
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(PICK, f)
    lib.next_phase(__file__, "read", BASE)

elif PHASE == "read":
    project = QgsProject.instance()
    check(project.read(QGZ), "read in a fresh process")
    with open(STATE, encoding="utf-8") as f:
        picks = json.load(f)
    for row_id, value in picks.items():
        got = row(row_id).read()
        check(got.ok and got.value == value, f"{row_id}: {value!r} came with the file ({got.value!r})")
    check(project_rows.background_colour(project) == "#101820" and project_rows.file_paths(project) == "full",
          "colours and paths came with the file")

    # reset takes what a new project takes
    for row_id, default in (("project.distance_unit", "m"), ("project.area_unit", "m2"),
                            ("project.measuring", "ellipsoid"), ("project.snap_type", "vertex"),
                            ("project.snap_unit", "px"), ("project.snap_tolerance", 12.0)):
        check(row(row_id).reset() and row(row_id).read().value == default, f"{row_id}: reset to {default!r}")
    check(row("project.topological").default() is None and not row("project.topological").reset()
          and project.topologicalEditing(), "shared borders have no default and are not reset")

    # a system defined by its numbers, without a code
    custom = QgsCoordinateReferenceSystem.fromProj(
        "+proj=tmerc +lat_0=30 +lon_0=31 +k=1 +x_0=615000 +y_0=810000 +a=6378200 +b=6356818 +units=m +no_defs")
    project.setCrs(custom)
    got = row("project.crs").read()
    check(got.ok and bool(got.value), f"a system without a code is read, not flagged: {got.value[:60]!r}")
    row("project.measuring").write("flat")
    check(row("project.measuring").write("ellipsoid") and project.ellipsoid().startswith("PARAMETER:6378200"),
          f"measured on its own ellipsoid: {project.ellipsoid()}")

    # snapping set layer by layer: what to snap to and the distance belong to the panel
    config = project.snappingConfig()
    config.setMode(Qgis.SnappingMode.AdvancedConfiguration)
    project.setSnappingConfig(config)
    for row_id, value in (("project.snap_type", "segment"), ("project.snap_tolerance", 3.0),
                          ("project.snap_unit", "map")):
        check(not row(row_id).write(value), f"{row_id}: refused while snapping is set per layer")
    check(row("project.snap").write(False) and row("project.snap").write(True), "on and off still work")
    check(any("layer by layer" in n.text for n in notes.for_page("editing", project)), "and the page says why")
    config.setMode(Qgis.SnappingMode.AllLayers)
    project.setSnappingConfig(config)

    # the notes
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    row("project.measuring").write("flat")
    row("project.distance_unit").write("deg")
    row("project.snap_unit").write("map")
    row("project.snap_tolerance").write(12.0)
    found = notes.for_page("coords", project)
    check(len(found) == 3 and all(n.level == "warning" and n.label and n.run for n in found),
          f"three rules on a map in degrees: {[n.text for n in found]}")
    check(len(notes.for_page("editing", project)) == 1, "the snapping rule is on the drawing page too")
    check(notes.for_page("net", project) == [], "other pages have none")
    for note in found:
        note.run(None, None)
    check(notes.for_page("coords", project) == [], "each action settles its rule")
    check(row("project.measuring").read().value == "ellipsoid" and row("project.distance_unit").read().value == "m"
          and row("project.snap_unit").read().value == "px", "through the rows")

    # read-only: nothing changes, on the screen or in the file
    row("project.measuring").write("flat")
    check(project.write(QGZ), "saved in degrees with flat measuring")
    os.chmod(QGZ, stat.S_IREAD)
    try:
        frozen = bytes_of(QGZ)
        project.setDirty(False)
        check(bool(project_rows.lock_reason()), "a read-only project file is seen")
        for row_id, value in (("project.crs", "EPSG:32636"), ("project.distance_unit", "km"),
                              ("project.measuring", "ellipsoid"), ("project.snap", False),
                              ("project.topological", False)):
            current = row(row_id).read().value
            check(not row(row_id).write(value) and row(row_id).read().value == current, f"{row_id}: locked")
        check(not row("project.measuring").reset() and row("project.measuring").read().value == "flat",
              "reset does not change it either")
        found = notes.for_page("coords", project)
        check(found and found[0].level == "info" and not any(n.label or n.run for n in found),
              "the page says it is read-only and offers nothing to press")
        check(not project.isDirty() and bytes_of(QGZ) == frozen, "the file is untouched")
    finally:
        os.chmod(QGZ, stat.S_IWRITE)
    check(project_rows.lock_reason() == "", "writable again")

lib.finish()
