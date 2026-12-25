"""The notes at the top of a page (lane B): a few rules about the open project, each with one action.

``for_page`` only reads. A note's action writes through the row's own store, so the same checks apply as when the user
changes the row, and it does nothing on a read-only project. After ``run`` the window reads the page again.
"""
from qgis.core import Qgis, QgsProject

from ..i18n import tr
from . import model, project_rows, store

# the pages that hold project rows; "project" is the window's own list of all of them
PROJECT_PAGES = ("coords", "editing", "look", "files", "project")


def _write(*changes):
    """``run(plugin, parent)`` that writes (row id, value) pairs, in order."""
    def run(plugin, parent):
        try:
            from . import registry

            for row_id, value in changes:
                registry.row(row_id).store.write(value)
        except Exception as exc:  # noqa: BLE001 - a slot
            store.log("settings: note action", exc)
    return run


def _measuring(project):
    crs = project.crs()
    degrees_map = crs.isValid() and crs.isGeographic()
    out = []
    if degrees_map and project.ellipsoid() in ("", Qgis.geoNone()):
        out.append(model.Note(
            "warning", tr("The map is in degrees and lengths and areas are computed flat: the results are not reliable."),
            tr("Compute on the ellipsoid"), _write(("project.measuring", "ellipsoid"))))
    if project.distanceUnits() == Qgis.DistanceUnit.Degrees:
        out.append(model.Note("warning", tr("Distances of this project are shown in degrees, not as a length."),
                              tr("Show metres"), _write(("project.distance_unit", "m"))))
    return out


def _snapping(project):
    crs = project.crs()
    config = project.snappingConfig()
    if not (crs.isValid() and crs.isGeographic() and config.enabled()):
        return []
    if config.mode() == Qgis.SnappingMode.AdvancedConfiguration or config.units() == Qgis.MapToolUnit.Pixels:
        return []
    return [model.Note(
        "warning", tr("The snapping distance is in units of the map, which are degrees here: even a small number is a "
                      "long distance on the ground."),
        tr("Use 12 pixels"), _write(("project.snap_unit", "px"), ("project.snap_tolerance", 12.0)))]


def for_page(page_id, project):
    """-> [model.Note(level, text, label, run)]; reads only."""
    project = project or QgsProject.instance()
    out = []
    try:
        if page_id not in PROJECT_PAGES:
            return out
        reason = project_rows.lock_reason(project)
        if reason:
            out.append(model.Note("info", reason))
        if page_id in ("coords", "project"):
            out += _measuring(project)
        if page_id in ("coords", "editing", "project"):
            out += _snapping(project)
        if page_id in ("editing", "project") and project.snappingConfig().mode() == \
                Qgis.SnappingMode.AdvancedConfiguration:
            out.append(model.Note("info", tr("Snapping is set layer by layer in this project: what to snap to and the "
                                             "distance are changed in the snapping panel.")))
        if reason:                                  # nothing to press on a read-only project
            for note in out:
                note.label, note.run = "", None
    except Exception as exc:  # noqa: BLE001 - a note less, never no page
        store.log("settings: notes of " + str(page_id), exc)
    return out
