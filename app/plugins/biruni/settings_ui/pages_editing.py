"""The page «الرسم والتحرير», id "editing" (lane B): snapping of the project and of new projects, then how features are
drawn and edits are protected. Biruni's own switches are changed through the module that owns them.
"""
from qgis.core import Qgis

from .. import autosave, column_keep, edit_crs_guard, edit_journal
from ..i18n import tr
from . import model, notes, project_rows, store

PAGE = "editing"

# our word, the engine's snapping type, its stored name (one type: the setting of new projects takes no more), label
KINDS = (("vertex", Qgis.SnappingType.Vertex, "Vertex", tr("Corners (vertices)")),
         ("segment", Qgis.SnappingType.Segment, "Segment", tr("Edges")),
         ("endpoint", Qgis.SnappingType.LineEndpoint, "LineEndpoint", tr("Line ends")),
         ("midpoint", Qgis.SnappingType.MiddleOfSegment, "MiddleOfSegment", tr("Middle of edges")),
         ("centroid", Qgis.SnappingType.Centroid, "Centroid", tr("Centres of shapes")),
         ("area", Qgis.SnappingType.Area, "Area", tr("Inside areas")))
KIND_CHOICES = tuple((word, label) for word, _flag, _name, label in KINDS)
# a project may join corners and edges; other joins are shown by their words and left as they are
BOTH = "vertex_segment"
PROJECT_KIND_CHOICES = KIND_CHOICES[:2] + ((BOTH, tr("Corners and edges")),) + KIND_CHOICES[2:]
UNIT_CHOICES = (("px", tr("Pixels on the screen")), ("map", tr("Units of the map")))


def _per_layer(config):
    return config.mode() == Qgis.SnappingMode.AdvancedConfiguration


# ---- the project ----------------------------------------------------------------------------------------------------
def _set_config(project, change, shared=False):
    """``change(config)`` on the project's snapping. ``shared``: a value the per-layer snapping does not use."""
    config = project.snappingConfig()
    if shared and _per_layer(config):
        raise project_rows.Locked("snapping is set per layer")
    change(config)
    project.setSnappingConfig(config)


def _get_snap(project):
    return project.snappingConfig().enabled()


def _set_snap(project, value):
    _set_config(project, lambda c: c.setEnabled(value))


def _get_kind(project):
    flags = project.snappingConfig().typeFlag()
    words = [word for word, flag, _name, _label in KINDS if flags & flag]
    if words == ["vertex", "segment"]:
        return BOTH
    return "+".join(words) or "none"


def _set_kind(project, value):
    if value == BOTH:
        flags = Qgis.SnappingType.Vertex | Qgis.SnappingType.Segment
    else:
        flags = next(flag for word, flag, _name, _label in KINDS if word == value)
    _set_config(project, lambda c: c.setTypeFlag(Qgis.SnappingTypes(flags)), shared=True)


def _get_tolerance(project):
    return float(project.snappingConfig().tolerance())


def _set_tolerance(project, value):
    _set_config(project, lambda c: c.setTolerance(value), shared=True)


def _get_unit(project):
    return "px" if project.snappingConfig().units() == Qgis.MapToolUnit.Pixels else "map"


def _set_unit(project, value):
    unit = Qgis.MapToolUnit.Pixels if value == "px" else Qgis.MapToolUnit.Project
    _set_config(project, lambda c: c.setUnits(unit), shared=True)


def _get_shared(project):
    return project.topologicalEditing()


def _set_shared(project, value):
    project.setTopologicalEditing(value)


# ---- Biruni's own, and the engine's program settings -----------------------------------------------------------------
def _journal_on(on):
    """The running journal remembers its switch: tell it, so that the change holds now and not at the next start."""
    from qgis.utils import plugins

    journal = getattr(getattr(plugins.get("biruni"), "autosave", None), "journal", None)
    if journal is None:
        edit_journal.set_enabled(on)
    else:
        journal.set_on(on)


def _advanced_snapping(plugin, parent):
    """The engine's panel stays beside the map, so the modal settings window closes first."""
    from qgis.PyQt.QtCore import QTimer
    from qgis.PyQt.QtGui import QAction

    from . import store as stores

    try:
        action = plugin.iface.mainWindow().findChild(QAction, "mActionSnappingOptions")
        if action is None:
            return
        if parent is not None:
            parent.close()
        QTimer.singleShot(0, action.trigger)
    except Exception as exc:  # noqa: BLE001 - a slot
        stores.log("settings: snapping panel", exc)


def _row(row_id, group, scope, kind, name, hint, **kw):
    return model.Row(row_id, PAGE, group, scope, kind, name, hint, **kw)


_snap = tr("Snapping in this project")
_snap_new = tr("Snapping in new projects")
_drawing = tr("Drawing and attributes")
_safety = tr("Protecting your edits")
_snap_words = tr("snap; magnet; corner; tolerance")

_project_rows = (
    _row("project.snap", _snap, model.PROJECT, model.BOOL, tr("Snapping"),
         tr("The pointer jumps to existing corners and edges while you draw and measure."), words=_snap_words,
         store=project_rows.store(_get_snap, _set_snap, project_rows.twin_value("new.snap")), twin="new.snap"),
    _row("project.snap_type", _snap, model.PROJECT, model.CHOICE, tr("Snaps to"),
         tr("Which parts of the drawn features attract the pointer."), words=_snap_words,
         choices=PROJECT_KIND_CHOICES,
         store=project_rows.store(_get_kind, _set_kind, project_rows.twin_value("new.snap_type")), twin="new.snap_type"),
    _row("project.snap_tolerance", _snap, model.PROJECT, model.FLOAT, tr("Snapping distance"),
         tr("How close the pointer must come. Its unit is the next row."), words=_snap_words, low=0, high=1e9,
         store=project_rows.store(_get_tolerance, _set_tolerance, project_rows.twin_value("new.snap_tolerance")),
         twin="new.snap_tolerance"),
    _row("project.snap_unit", _snap, model.PROJECT, model.CHOICE, tr("Unit of the snapping distance"),
         tr("Pixels look the same at every scale. Units of the map are those of its system: metres or degrees."),
         words=_snap_words, choices=UNIT_CHOICES,
         store=project_rows.store(_get_unit, _set_unit, project_rows.twin_value("new.snap_unit")), twin="new.snap_unit"),
    _row("project.topological", _snap, model.PROJECT, model.BOOL, tr("Keep shared borders identical"),
         tr("Moving a shared corner moves it in every neighbouring shape, so parcels do not part or overlap."),
         words=tr("topology; adjacent parcels; shared boundary"),
         store=project_rows.store(_get_shared, _set_shared)),
    _row("edit.snapping", _snap, model.PC, model.DOOR, tr("Snapping layer by layer"),
         tr("Closes this window and opens the engine's snapping panel beside the map."),
         words=tr("advanced snapping; per layer; intersection"), run=_advanced_snapping),
)

_new_rows = (
    _row("new.snap", _snap_new, model.PC, model.BOOL, tr("Snapping in new projects"),
         tr("Every project you create from now on starts with snapping on or off."), words=_snap_words,
         store=store.tree("digitizing", "default-snap-enabled", default=True), effect=model.NEXT_PROJECT,
         portable=True),
    _row("new.snap_type", _snap_new, model.PC, model.CHOICE, tr("New projects snap to"),
         tr("One kind only; in a project you can also choose corners and edges together."), words=_snap_words,
         choices=KIND_CHOICES,
         store=store.tree("digitizing", "default-snap-type",
                          **store.mapping({word: name for word, _flag, name, _label in KINDS})),
         effect=model.NEXT_PROJECT, portable=True),
    _row("new.snap_tolerance", _snap_new, model.PC, model.FLOAT, tr("Snapping distance of new projects"),
         tr("How close the pointer must come. Its unit is the next row."), words=_snap_words, low=0, high=1e9,
         store=store.tree("digitizing", "default-snapping-tolerance", default=12.0), effect=model.NEXT_PROJECT,
         portable=True),
    _row("new.snap_unit", _snap_new, model.PC, model.CHOICE, tr("Unit of that distance"),
         tr("Pixels look the same at every scale. Units of the map are those of its system: metres or degrees."),
         words=_snap_words, choices=UNIT_CHOICES,
         # the engine's window stores "Project" or "Pixels"; a "Layer" set by a script also means map units
         store=store.tree("digitizing", "default-snapping-tolerance-unit",
                          to={"px": "Pixels", "map": "Project"}.__getitem__,
                          back={"Pixels": "px", "Project": "map", "Layer": "map"}.__getitem__, default="px"),
         effect=model.NEXT_PROJECT, portable=True),
)

_drawing_rows = (
    _row("edit.form", _drawing, model.PC, model.BOOL, tr("Ask for the data after drawing a feature"),
         tr("A form opens for the new feature's fields. Off: draw many and fill the table later."),
         words=tr("attribute form; popup; fields"),
         store=store.tree("digitizing", "disable-enter-attribute-values-dialog", to=lambda v: not v,
                          back=lambda v: not v), portable=True),
    _row("edit.reuse", _drawing, model.PC, model.BOOL, tr("Fill a new feature with the last values entered"),
         tr("The form of the next feature starts with what you typed in the one before."),
         words=tr("repeat; remember; attributes"), store=store.tree("digitizing", "reuse-last-values"),
         portable=True),
    _row("edit.validate", _drawing, model.PC, model.CHOICE, tr("Check shapes while drawing"),
         tr("Marks self-crossing and other faulty shapes while you edit them."),
         words=tr("validation; self intersection; geometry errors"),
         choices=(("off", tr("Do not check")), ("basic", tr("Basic check")), ("geos", tr("Strict check (GEOS)"))),
         store=store.tree("digitizing", "validate-geometries", **store.mapping({"off": 0, "basic": 1, "geos": 2})),
         effect=model.NEXT_USE, portable=True),
)

_safety_rows = (
    _row("edit.crs_warn", _safety, model.PC, model.BOOL,
         tr("Warn when a layer's system differs from the map's at editing"),
         tr("Snapped points may then move a little when stored; Biruni says so when you start editing."),
         words=tr("projection; datum; precision"),
         store=store.own(edit_crs_guard.enabled, edit_crs_guard.set_enabled, True, key=edit_crs_guard.SETTING),
         effect=model.NEXT_USE, portable=True),
    _row("edit.keep_column", _safety, model.PC, model.BOOL, tr("Keep the values of a deleted field"),
         tr("Before a field is deleted from a file, its values are copied for a month so you can bring them back."),
         words=tr("undo delete column; restore field"),
         store=store.own(column_keep.enabled, column_keep.set_enabled, True, key=column_keep.SETTING),
         portable=True),
    _row("edit.reminder", _safety, model.PC, model.INT, tr("Remind me to save edits every"),
         tr("A message appears while edits stay unsaved. 0 switches the reminder off."),
         words=tr("save reminder; unsaved edits"), low=0, high=100000, unit=tr("min"),
         store=store.own(autosave.reminder_minutes, autosave.set_reminder_minutes, autosave.DEFAULT_REMINDER,
                         key=autosave.REMINDER_KEY), portable=True),
    _row("edit.journal", _safety, model.PC, model.BOOL, tr("Keep a copy of unsaved edits"),
         tr("Edits not yet saved are also written to disk, so a crash or a power cut does not lose them."),
         words=tr("crash recovery; journal; power cut"),
         store=store.own(edit_journal.enabled, _journal_on, True, key=edit_journal.ENABLED_KEY)),
)

PAGES = (model.Page(
    PAGE, tr("Drawing and editing"), "edit", _project_rows + _new_rows + _drawing_rows + _safety_rows,
    notes=lambda project: notes.for_page(PAGE, project),
    engine=((tr("Drawing and snapping options"), model.OPTIONS_WINDOW, "mOptionsPageDigitizing"),)),)
