"""The page «متقدم», id "advanced" (lane C): the way back to the engine's windows, and every one of their pages
under Biruni's names."""
from ..i18n import tr
from . import model, page_common as common, store

PAGE = "advanced"
ENGINE_KEY = "biruni/settings/engine-windows"


def _always_engine():
    from . import enabled

    return not enabled()


def _set_always_engine(on):
    from . import set_enabled

    set_enabled(not on)


def _previous_return():
    """True when any road of work that comes back was switched to its previous way."""
    from qgis.core import QgsSettings

    from .. import merge3

    return any(str(QgsSettings().value("biruni/merge/" + road, merge3.NEW)) == merge3.OLD for road in merge3.ROADS)


def _set_previous_return(on):
    from .. import merge3

    for road in merge3.ROADS:
        merge3.set_enabled(road, not on)


def _custom_crs(_plugin, parent):
    from . import engine_options

    engine_options(parent, "QgsCustomProjectionOptionsWidget")


def _python(plug, parent):
    common.leave_then(parent, lambda: common.engine_action("mActionShowPythonDialog")(plug, None))


_WAY = tr("The engine's windows")
_TOOLS = tr("Tools of the program")
_RETURNS = tr("Work that comes back")

_OPTIONS = (
    (tr("General"), "mOptionsPageGeneral"), (tr("System and environment"), "mOptionsPageSystem"),
    (tr("Coordinate system handling"), "mOptionsPageCRS"),
    (tr("Transformations between systems"), "mOptionsPageTransformations"),
    (tr("User-defined systems"), "QgsCustomProjectionOptionsWidget"),
    (tr("Data sources"), "mOptionsPageDataSources"), (tr("GDAL drivers"), "mOptionsPageGDAL"),
    (tr("Rendering"), "QgsRenderingOptionsWidgetBase"), (tr("Vector drawing"), "QgsVectorRenderingOptionsWidgetBase"),
    (tr("Raster drawing"), "QgsRasterRenderingOptionsWidgetBase"), (tr("Map canvas and legend"), "mOptionsPageMapCanvas"),
    (tr("Map tools"), "mOptionsPageMapTools"), (tr("Drawing and editing"), "mOptionsPageDigitizing"),
    (tr("Elevation"), "QgsElevationOptionsWidgetBase"), (tr("3D"), "Qgs3DOptionsBase"),
    (tr("Colours"), "mOptionsPageColors"), (tr("Fonts"), "QgsFontOptionsWidgetBase"),
    (tr("Layouts"), "mOptionsPageComposer"), (tr("Variables"), "mOptionsPageVariables"),
    (tr("Passwords and certificates"), "mOptionsPageAuth"), (tr("Network and proxy"), "mOptionsPageNetwork"),
    (tr("GPS"), "mGpsOptions"), (tr("GPS devices"), "QgsGpsDeviceWidgetBase"),
    (tr("Search box"), "mOptionsLocatorSettings"), (tr("Graphics acceleration"), "mOptionsPageAcceleration"),
    (tr("Processing"), "processingOptions"), (tr("Code editor"), "QgsCodeEditorSettingsBase"),
    (tr("Python console"), "consoleOptions"),
)
_PROJECT = (
    (tr("This project: general"), "mProjOptsGeneral"), (tr("This project: description"), "mMetadataPage"),
    (tr("This project: view"), "mViewSettingsPage"), (tr("This project: coordinate system"), "mProjOptsCRS"),
    (tr("This project: transformations"), "mProjTransformations"),
    (tr("This project: default styles"), "mProjOptsSymbols"), (tr("This project: colours"), "mTabColors"),
    (tr("This project: data sources"), "mTab_DataSources"), (tr("This project: relations"), "mTabRelations"),
    (tr("This project: variables"), "mTab_Variables"), (tr("This project: macros"), "mProjOptsMacros"),
    (tr("This project: time"), "mTemporalOptions"), (tr("This project: elevation"), "Elevation"),
    (tr("This project: sensors"), "Sensors"),
)

PAGES = (model.Page(PAGE, tr("Advanced"), "adjustments", rows=(
    model.Row("advanced.engine_always", PAGE, _WAY, model.PC, model.BOOL,
              tr("Always open the engine's windows"),
              tr("Options and Properties then open the engine's own windows."), words=tr("QGIS; classic; options"),
              store=store.own(_always_engine, _set_always_engine, False, key=ENGINE_KEY)),
    model.Row("advanced.return_previous", PAGE, _RETURNS, model.PC, model.BOOL,
              tr("Bringing work back: the previous way"),
              tr("Edited copies, field returns, branches and team rooms are compared as before version 0.11."),
              words=tr("merge; conflicts; bring back; QField"),
              store=store.own(_previous_return, _set_previous_return, False, key="biruni/merge/diwan")),
    common.door("advanced.shortcuts", PAGE, _TOOLS, tr("Keyboard shortcuts"), tr("Choose the keys of each command."),
                common.engine_action("mActionConfigureShortcuts"), words=tr("hotkey; keys")),
    common.door("advanced.plugins", PAGE, _TOOLS, tr("Plugins"), tr("Add or turn off extensions."),
                common.engine_action("mActionManagePlugins"), words=tr("extension; add-on")),
    common.door("advanced.python", PAGE, _TOOLS, tr("Python console"), tr("Run code by hand."), _python,
                words=tr("script; code")),
    common.door("advanced.custom_crs", PAGE, _TOOLS, tr("User-defined coordinate systems"),
                tr("Define a system that is not in the list."), _custom_crs, words=tr("custom CRS; projection")),
), engine=tuple((label, model.OPTIONS_WINDOW, page) for label, page in _OPTIONS)
    + tuple((label, model.PROJECT_WINDOW, page) for label, page in _PROJECT)),)
