"""The page «الإحداثيات والقياس», id "coords" (lane B).

Project rows first (the open project), then the program's rows: how positions and numbers are shown, and what a new
project or a new layer takes. Every setting goes through its store; the values of the choices are our own words.
"""
from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsProject, QgsUnitTypes

from .. import crs_ui
from ..i18n import tr
from ..ui_kit import fmt
from . import model, notes, project_rows, store

PAGE = "coords"

# ---- units: our word, the engine's unit, the label ------------------------------------------------------------------
DISTANCE = (("m", "Meters", tr("Metres")), ("km", "Kilometers", tr("Kilometres")), ("ft", "Feet", tr("Feet")),
            ("yd", "Yards", tr("Yards")), ("mi", "Miles", tr("Miles")),
            ("nmi", "NauticalMiles", tr("Nautical miles")), ("cm", "Centimeters", tr("Centimetres")),
            ("mm", "Millimeters", tr("Millimetres")), ("in", "Inches", tr("Inches")),
            ("deg", "Degrees", tr("Degrees")), ("map", "Unknown", tr("Units of the map")))
AREA = (("m2", "SquareMeters", tr("Square metres")), ("km2", "SquareKilometers", tr("Square kilometres")),
        ("ha", "Hectares", tr("Hectares")), ("ac", "Acres", tr("Acres")), ("ft2", "SquareFeet", tr("Square feet")),
        ("yd2", "SquareYards", tr("Square yards")), ("mi2", "SquareMiles", tr("Square miles")),
        ("nmi2", "SquareNauticalMiles", tr("Square nautical miles")),
        ("cm2", "SquareCentimeters", tr("Square centimetres")), ("mm2", "SquareMillimeters", tr("Square millimetres")),
        ("in2", "SquareInches", tr("Square inches")), ("deg2", "SquareDegrees", tr("Square degrees")),
        ("map", "Unknown", tr("Units of the map")))


def _units(table, kind):
    """(choices, {word: the engine's unit})."""
    return (tuple((word, label) for word, _name, label in table),
            {word: getattr(kind, name) for word, name, _label in table})


DISTANCE_CHOICES, DISTANCE_UNITS = _units(DISTANCE, Qgis.DistanceUnit)
AREA_CHOICES, AREA_UNITS = _units(AREA, Qgis.AreaUnit)


def _word(table, unit):
    """Our word for a unit; a unit that is not offered (a US survey foot) keeps the engine's text."""
    return next((w for w, u in table.items() if u == unit), QgsUnitTypes.encodeUnit(unit))


MEASURING = (("ellipsoid", tr("On the ellipsoid")), ("flat", tr("Flat, on the map grid")))


# ---- the project ----------------------------------------------------------------------------------------------------
def _get_crs(project):
    crs = project.crs()
    if not crs.isValid():
        return ""
    # a system the user defined by its numbers may have neither: say so rather than nothing
    return crs.authid() or crs.description() or tr("A system defined by its numbers")


def _set_crs(project, value):
    crs = value if isinstance(value, QgsCoordinateReferenceSystem) else QgsCoordinateReferenceSystem(value)
    if not crs.isValid():
        raise ValueError("unknown coordinate system")
    project.setCrs(crs)


def choose_project_crs(plugin=None, parent=None):
    """Biruni's chooser, then the project takes the system, as the status bar does. A system without a code (one the
    user defined by its numbers) can only be chosen this way. -> True when the project changed."""
    try:
        reason = project_rows.lock_reason()
        if reason:
            return False
        current = QgsProject.instance().crs()
        crs = crs_ui.choose(parent, current, "project")
        if crs is None or not crs.isValid() or crs == QgsProject.instance().crs():
            return False
        project_rows.change(lambda project: project.setCrs(crs))
        return True
    except Exception as exc:  # noqa: BLE001 - a slot
        store.log("settings: project coordinate system", exc)
        return False


def _get_distance(project):
    return _word(DISTANCE_UNITS, project.distanceUnits())


def _set_distance(project, value):
    project.setDistanceUnits(DISTANCE_UNITS[value])


def _get_area(project):
    return _word(AREA_UNITS, project.areaUnits())


def _set_area(project, value):
    project.setAreaUnits(AREA_UNITS[value])


def _get_measuring(project):
    return "flat" if project.ellipsoid() in ("", Qgis.geoNone()) else "ellipsoid"


def _set_measuring(project, value):
    if value == "flat":
        project.setEllipsoid(Qgis.geoNone())
        return
    crs = project.crs()
    ellipsoid = crs.ellipsoidAcronym() if crs.isValid() else ""
    if not ellipsoid:
        raise ValueError("the project's system has no ellipsoid")
    project.setEllipsoid(ellipsoid)


def _measuring_default():
    """A project without a system has no ellipsoid to measure on: no default, so no «reset» that cannot work."""
    return project_rows.twin_value("new.measuring")() if QgsProject.instance().crs().isValid() else None


# ---- the engine's stored forms --------------------------------------------------------------------------------------
def _unit_tree(name, units, default):
    """A new-project unit: the engine stores its own short text ("meters", "m2", "ha")."""
    table = {word: QgsUnitTypes.encodeUnit(unit) for word, unit in units.items()}
    return store.tree("measure", name, default=default, **store.mapping(table))


def _coord_format_changed(value):
    """The status bar keeps the format it was built with: give it the new one now."""
    from qgis.PyQt.QtWidgets import QWidget
    from qgis.utils import iface

    if iface is None:
        return
    strip = iface.mainWindow().findChild(QWidget, "BiruniStatus")
    if strip is not None and hasattr(strip, "style") and not callable(strip.style):
        strip.style = value
        strip.tick()


def _truth(plugin, parent):
    """R1's panel: for the active layer, else for the middle of the map."""
    try:
        from ..crs_ui import truth

        layer = plugin.iface.activeLayer()
        if layer is None or not layer.isSpatial():
            layer = next((l for l in QgsProject.instance().mapLayers().values() if l.isSpatial()), None)
        point = None if layer is not None else plugin.iface.mapCanvas().center()
        truth.open(plugin, layer=layer, point=point, parent=parent)
    except Exception as exc:  # noqa: BLE001 - a slot
        store.log("settings: transformation truth", exc)


def _why(plugin, parent):
    try:
        from ..trends_ui import CrsDoctorDialog
        from ..ui_kit.dialogs import run_dialog

        dialog = CrsDoctorDialog(plugin)
        if parent is not None:                    # above the settings window, not behind it
            dialog.setParent(parent, dialog.windowFlags())
        run_dialog(dialog)
    except Exception as exc:  # noqa: BLE001 - a slot
        store.log("settings: why the layers do not line up", exc)


# ---- the rows -------------------------------------------------------------------------------------------------------
def _row(row_id, group, scope, kind, name, hint, **kw):
    return model.Row(row_id, PAGE, group, scope, kind, name, hint, **kw)


_project = tr("Measuring in this project")
_shown = tr("Positions and numbers")
_new = tr("New projects and layers")
_more = tr("Transformations and help")

_new_rows = (
    _row("new.crs_rule", _new, model.PC, model.CHOICE, tr("System of a new project"),
         tr("What a new project takes before you choose a system yourself."),
         words=tr("projection; CRS; datum; new project"),
         choices=(("first_layer", tr("The system of the first data layer")),
                  ("fixed", tr("The office's system, set below"))),
         store=store.plain("app/projections/newProjectCrsBehavior", model.CHOICE, "first_layer",
                           **store.mapping({"first_layer": "UseCrsOfFirstLayerAdded", "fixed": "UsePresetCrs"})),
         effect=model.NEXT_PROJECT, portable=True),
    _row("new.crs", _new, model.PC, model.CRS, tr("The office's system"),
         tr("A new project starts in it. With «the first data layer», it is replaced when the first layer arrives."),
         words=tr("projection; CRS; datum; new project; UTM; Red Belt"),
         store=store.plain("app/projections/defaultProjectCrs", model.CRS, "EPSG:4326"),
         effect=model.NEXT_PROJECT, portable=True),
    _row("layer.no_crs", _new, model.PC, model.CHOICE, tr("A layer that arrives without a coordinate system"),
         tr("Asking is the safest: a silent guess can put the data in the wrong place."),
         words=tr("unknown CRS; missing prj; projection"),
         choices=(("ask", tr("Ask me")), ("leave", tr("Leave it without a system")),
                  ("map", tr("Take the project's system")), ("fixed", tr("Take the system set below"))),
         store=store.tree("crs", "unknown-crs-behavior", **store.mapping(
             {"ask": "PromptUserForCrs", "leave": "NoAction", "map": "UseProjectCrs", "fixed": "UseDefaultCrs"})),
         effect=model.NEXT_LAYER, portable=True),
    _row("layer.default_crs", _new, model.PC, model.CRS, tr("System for layers without one"),
         tr("Used only when the row above says «Take the system set below»."),
         words=tr("unknown CRS; missing prj; projection"),
         store=store.tree("crs", "layer-default-crs"), effect=model.NEXT_LAYER, portable=True),
    _row("new.distance_unit", _new, model.PC, model.CHOICE, tr("Distance unit of new projects"),
         tr("Every project you create from now on starts with it. Existing projects keep their own."),
         words=tr("unit; metre; feet; kilometre"), choices=DISTANCE_CHOICES,
         store=_unit_tree("display-units", DISTANCE_UNITS, "m"), effect=model.NEXT_PROJECT, portable=True),
    _row("new.area_unit", _new, model.PC, model.CHOICE, tr("Area unit of new projects"),
         tr("Every project you create from now on starts with it. Existing projects keep their own."),
         words=tr("unit; hectare; acre; square metre"), choices=AREA_CHOICES,
         store=_unit_tree("area-units", AREA_UNITS, "m2"), effect=model.NEXT_PROJECT, portable=True),
    _row("new.measuring", _new, model.PC, model.CHOICE, tr("Lengths and areas in new projects"),
         tr("On the ellipsoid of the project's system, or flat as drawn on the map grid."),
         words=tr("ellipsoid; planimetric; grid distance; area"), choices=MEASURING,
         store=store.tree("measure", "planimetric", **store.mapping({"ellipsoid": False, "flat": True})),
         effect=model.NEXT_PROJECT, portable=True),
)

_project_rows = (
    _row("project.crs", _project, model.PROJECT, model.CRS, tr("This project's coordinate system"),
         tr("The system the map is drawn and measured in. The layers keep their own coordinates."),
         words=tr("projection; CRS; datum; UTM; Red Belt"),
         store=project_rows.store(_get_crs, _set_crs), run=choose_project_crs),
    _row("project.distance_unit", _project, model.PROJECT, model.CHOICE, tr("Distance unit"),
         tr("Shown when you measure in this project. An open measure window takes it when the tool is chosen again."),
         words=tr("unit; metre; feet; kilometre"), choices=DISTANCE_CHOICES,
         store=project_rows.store(_get_distance, _set_distance, project_rows.twin_value("new.distance_unit")),
         twin="new.distance_unit"),
    _row("project.area_unit", _project, model.PROJECT, model.CHOICE, tr("Area unit"),
         tr("Used by the measure window and the feature card. Feddan and dunam are not units of the measure window."),
         words=tr("unit; hectare; acre; square metre"), choices=AREA_CHOICES,
         store=project_rows.store(_get_area, _set_area, project_rows.twin_value("new.area_unit")), twin="new.area_unit"),
    _row("project.measuring", _project, model.PROJECT, model.CHOICE, tr("Lengths and areas are computed"),
         tr("On the ellipsoid of the project's system, or flat as drawn on the map grid."),
         words=tr("ellipsoid; planimetric; grid distance; area"), choices=MEASURING,
         store=project_rows.store(_get_measuring, _set_measuring, _measuring_default),
         twin="new.measuring"),
)

_pc_rows = (
    _row("coords.format", _shown, model.PC, model.CHOICE, tr("Form of the positions shown"),
         tr("How Biruni's status bar and panels write a position: always on WGS 84, not on the grid of the project."),
         words=tr("degrees; minutes; seconds; UTM; easting; northing"),
         choices=(("dd", tr("Decimal degrees")), ("dms", tr("Degrees, minutes, seconds")),
                  ("utm", tr("UTM: easting and northing in metres"))),
         store=store.plain(fmt.COORD_KEY, model.CHOICE, "dd", after=_coord_format_changed), portable=True),
    _row("measure.decimals", _shown, model.PC, model.INT, tr("Decimal places in measurements"),
         tr("Digits after the point in the measure window, from the next measurement."),
         words=tr("precision; rounding; digits"), low=0, high=15,
         store=store.tree("measure", "decimal-places"), effect=model.NEXT_USE, portable=True),
    _row("coords.engine_list", _shown, model.PC, model.BOOL, tr("The engine's list for choosing a system"),
         tr("Every place that asks for a coordinate system opens the engine's list instead of Biruni's window."),
         words=tr("projection; chooser; CRS"),
         store=store.own(crs_ui.engine_only, crs_ui.set_engine_only, False, key=crs_ui.ENGINE_KEY)),
)

_doors = (
    _row("coords.truth", _more, model.PC, model.DOOR, tr("Transformation truth"),
         tr("Which operation converts between two systems, how accurate it is, and what the others would give."),
         words=tr("datum transformation; Egypt 1907; WGS 84; accuracy; shift"), run=_truth),
    _row("coords.why", _more, model.PC, model.DOOR, tr("Why don't my layers line up?"),
         tr("Checks the layers' coordinate systems and offers the fix."),
         words=tr("misaligned; shifted; offset; wrong place"), run=_why),
)

PAGES = (model.Page(
    PAGE, tr("Coordinates and measuring"), "world", _project_rows + _pc_rows + _new_rows + _doors,
    notes=lambda project: notes.for_page(PAGE, project),
    engine=((tr("Handling of coordinate systems"), model.OPTIONS_WINDOW, "mOptionsPageCRS"),
            (tr("Coordinate transformations for new projects"), model.OPTIONS_WINDOW, "mOptionsPageTransformations"),
            (tr("User-defined coordinate systems"), model.OPTIONS_WINDOW, "QgsCustomProjectionOptionsWidget"),
            (tr("This project's coordinate system"), model.PROJECT_WINDOW, "mProjOptsCRS"),
            (tr("This project's transformations"), model.PROJECT_WINDOW, "mProjTransformations"))),)
