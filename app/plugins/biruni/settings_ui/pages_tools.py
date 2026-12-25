"""The page «أدوات التحليل», id "tools" (lane C). The Processing settings go through ProcessingConfig only: the
engine keeps them in memory and writes all of them when its own page is accepted."""
from qgis.core import QgsSettings, QgsVectorFileWriter

from ..i18n import tr
from . import model, page_common as common, store

PAGE = "tools"
PREFIX = "Processing/Configuration/"
EXT_KEY = "qgis/configuration/default-output-vector-ext"
TOOL_KEY = "biruni/tools/engine-window"
INVALID = {"none": 0, "skip": 1, "stop": 2}


def _config():
    from processing.core.ProcessingConfig import ProcessingConfig

    return ProcessingConfig


def _loaded(name):
    return lambda: name in _config().settings


def _get(name):
    value = _config().getSetting(name)
    if value is None:
        raise LookupError("Processing is not loaded")
    return value


def _truth(name):
    value = _get(name)
    return value if isinstance(value, bool) else str(value).lower() in ("true", "1")


def _bool_store(name, default):
    return store.own(lambda: _truth(name), lambda v: _config().setSettingValue(name, v), default, key=PREFIX + name)


def _invalid():
    index = int(_get("FILTER_INVALID_GEOMETRIES"))
    return {v: k for k, v in INVALID.items()}[index]


def _set_invalid(value):
    _config().setSettingValue("FILTER_INVALID_GEOMETRIES", INVALID[value])


def _extensions():
    return tuple((e, e) for e in QgsVectorFileWriter.supportedFormatExtensions())


def _extension():
    return str(_get("default-output-vector-ext"))


def _set_extension(value):
    _config().setSettingValue("default-output-vector-ext", value)


def _default_extension():
    return QgsVectorFileWriter.supportedFormatExtensions()[0]


def _engine_window():
    """True: every tool opens in the engine's window."""
    from .. import tool_window

    if getattr(tool_window, "available", None) is None:
        return QgsSettings().value(TOOL_KEY, False, type=bool)
    return not tool_window.enabled()


def _set_engine_window(on):
    from .. import tool_window

    tool_window.set_enabled(not on)


def _tool_window_there():
    from .. import tool_window

    there = getattr(tool_window, "available", None)
    return there is not None and bool(there())


_RUN = tr("Running a tool")
_OUT = tr("Results")

PAGES = (model.Page(PAGE, tr("Analysis tools"), "tool", rows=(
    model.Row("tools.invalid_geometry", PAGE, _RUN, model.PC, model.CHOICE, tr("Invalid shapes in the input"),
              tr("What a tool does when it meets a shape with a fault."), words=tr("invalid geometry; error"),
              choices=(("stop", tr("Stop")), ("skip", tr("Skip them")), ("none", tr("Do not check"))),
              store=store.own(_invalid, _set_invalid, "stop", key=PREFIX + "FILTER_INVALID_GEOMETRIES"),
              portable=True, effect=model.NEXT_USE, available=_loaded("FILTER_INVALID_GEOMETRIES")),
    model.Row("tools.warn_crs", PAGE, _RUN, model.PC, model.BOOL, tr("Warn when inputs use different systems"),
              tr("Asked before the tool runs."), words=tr("CRS; coordinate system; mismatch"),
              store=_bool_store("WARN_UNMATCHING_CRS", True), portable=True, effect=model.NEXT_USE,
              available=_loaded("WARN_UNMATCHING_CRS")),
    model.Row("tools.keep_open", PAGE, _RUN, model.PC, model.BOOL, tr("Keep the tool window open after the run"),
              tr("Ready for the next run with other inputs."), words=tr("dialog; close"),
              store=_bool_store("KEEP_DIALOG_OPEN", True), portable=True, effect=model.NEXT_USE,
              available=_loaded("KEEP_DIALOG_OPEN")),
    model.Row("tools.engine_window", PAGE, _RUN, model.PC, model.BOOL, tr("The engine's window for every tool"),
              tr("Instead of Biruni's tool window."), words=tr("tool window; classic"),
              store=store.own(_engine_window, _set_engine_window, False, key=TOOL_KEY),
              effect=model.NEXT_USE, available=_tool_window_there),
    model.Row("tools.output_format", PAGE, _OUT, model.PC, model.CHOICE, tr("Default format of a new result"),
              tr("The file type offered when a tool saves a vector layer."), words=tr("gpkg; shp; Shapefile; output"),
              choices=_extensions,
              store=store.own(_extension, _set_extension, _default_extension, key=EXT_KEY),
              portable=True, effect=model.NEXT_USE, available=_loaded("default-output-vector-ext")),
), engine=(
    (tr("Processing"), model.OPTIONS_WINDOW, "processingOptions"),
)),)
