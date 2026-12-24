"""The page «شكل الخريطة والطباعة», id "look" (lane C)."""
from qgis.core import QgsApplication, QgsProject, QgsSettings
from qgis.PyQt.QtCore import QLocale, QSettings
from qgis.PyQt.QtGui import QColor

from .. import i18n
from ..i18n import tr
from . import model, page_common as common, store

PAGE = "look"
LABELS_KEY = "biruni/arabic-labels/auto"    # script_labels.AUTO_KEY
THEME_KEY = "biruni/theme"                  # theme.SETTING
LANGUAGE_KEY = "locale/userLocale"
NULL_KEY = "qgis/null-value"


def _theme():
    p = common.plugin()
    if p is not None and getattr(p, "theme", None) is not None:
        return p.theme.mode()
    return str(QgsSettings().value(THEME_KEY, "system") or "system")


def _set_theme(mode):
    common.plugin().theme.set_mode(mode)


def _set_language(code):
    common.plugin().change_language(code)


def _default_language():
    """The installer's choice, else the language of Windows."""
    path = QgsSettings.globalSettingsPath()
    shipped = QSettings(path, QSettings.Format.IniFormat).value(LANGUAGE_KEY, "") if path else ""
    return i18n.language_info(str(shipped or "") or QLocale.system().name()).code


def _labels():
    return QgsSettings().value(LABELS_KEY, True, type=bool)


def _set_labels(on):
    from .. import script_labels

    script_labels.set_auto(on)


def _default_selection():
    s = QgsSettings()
    part = lambda name, d: s.value(f"qgis/default_selection_color_{name}", d, type=int)  # noqa: E731
    return common.colour_text(QColor(part("red", 255), part("green", 255), part("blue", 0), part("alpha", 255)))


def _background():
    return common.colour_text(QgsProject.instance().backgroundColor())


def _set_background(value):
    colour = QColor(value)
    QgsProject.instance().setBackgroundColor(colour)
    for canvas in common.canvases():
        canvas.setCanvasColor(colour)
        canvas.refresh()


def _selection():
    return common.colour_text(QgsProject.instance().selectionColor())


def _set_selection(value):
    colour = QColor(value)
    QgsProject.instance().setSelectionColor(colour)
    for canvas in common.canvases():
        canvas.setSelectionColor(colour)
        canvas.refresh()


def _has_theme():
    return getattr(common.plugin(), "theme", None) is not None


_SCREEN = tr("On the screen")
_LABELS = tr("Labels and tables")
_PRINT = tr("Scales and printing")
_PROJECT = tr("This project's map")
_DOORS = tr("Symbols")

PAGES = (model.Page(PAGE, tr("Map look and printing"), "palette", rows=(
    model.Row("look.theme", PAGE, _SCREEN, model.PC, model.CHOICE, tr("Appearance"),
              tr("Light, dark, or as Windows is set."), words=tr("theme; dark mode; light"),
              choices=(("system", tr("Follow Windows")), ("light", tr("Light")), ("dark", tr("Dark"))),
              store=store.own(_theme, _set_theme, "system", key=THEME_KEY), available=_has_theme),
    model.Row("look.language", PAGE, _SCREEN, model.PC, model.CHOICE, tr("Language"),
              tr("The language of the menus and windows."), words=tr("Arabic; English; translation"),
              choices=tuple((lng.code, lng.name) for lng in i18n.LANGUAGE_INFO),
              store=store.own(i18n.current_code, _set_language, _default_language, key=LANGUAGE_KEY),
              effect=model.RESTART, available=lambda: common.plugin() is not None),
    model.Row("look.null_word", PAGE, _LABELS, model.PC, model.TEXT, tr("Word for an empty value in tables"),
              tr("Shown where a field has no value."), words=tr("NULL; empty; attribute table"),
              store=store.own(QgsApplication.nullRepresentation, QgsApplication.setNullRepresentation,
                              lambda: tr("(empty)"), key=NULL_KEY), portable=True),
    model.Row("look.arabic_labels", PAGE, _LABELS, model.PC, model.BOOL, tr("Correct Arabic labels automatically"),
              tr("Joins and orders Arabic and Persian letters on the map."), words=tr("labels; Persian; letters"),
              store=store.own(_labels, _set_labels, True, key=LABELS_KEY), portable=True),
    model.Row("look.scales", PAGE, _PRINT, model.PC, model.SCALES, tr("The office's map scales"),
              tr("The list offered in the scale box."), words=tr("scale; 1:500; zoom"),
              store=store.tree("map", "default_scales"), portable=True),
    model.Row("look.layout_font", PAGE, _PRINT, model.PC, model.FONT, tr("Default font of page layouts"),
              tr("For the texts of a new layout item. Empty: the engine's choice."), words=tr("layout; print; font"),
              store=store.tree("layout", "default-font", default=""), portable=True, effect=model.NEXT_USE),
    model.Row("look.open_pdf", PAGE, _PRINT, model.PC, model.BOOL, tr("Open the PDF after exporting it"),
              tr("The exported file opens in your PDF reader."), words=tr("layout; export; PDF"),
              store=store.tree("layout", "open-after-exporting-pdf"), portable=True, effect=model.NEXT_USE),
    model.Row("look.background", PAGE, _PROJECT, model.PROJECT, model.COLOUR, tr("Map background colour"),
              tr("The colour behind the layers of this project."), words=tr("canvas; colour"),
              store=store.project(_background, _set_background, "#ffffff"), available=common.project_writable),
    model.Row("look.selection", PAGE, _PROJECT, model.PROJECT, model.COLOUR, tr("Selection colour"),
              tr("The colour of selected features in this project."), words=tr("highlight; colour"),
              store=store.project(_selection, _set_selection, _default_selection),
              available=common.project_writable),
    common.door("look.styles", PAGE, _DOORS, tr("Style manager"),
                tr("The office's symbols, colour ramps and text styles."),
                common.engine_action("mActionStyleManager"), words=tr("symbol; colour ramp; style")),
), engine=(
    (tr("Map canvas and legend"), model.OPTIONS_WINDOW, "mOptionsPageMapCanvas"),
    (tr("Layouts"), model.OPTIONS_WINDOW, "mOptionsPageComposer"),
    (tr("Fonts"), model.OPTIONS_WINDOW, "QgsFontOptionsWidgetBase"),
    (tr("Colours"), model.OPTIONS_WINDOW, "mOptionsPageColors"),
    (tr("This project: view"), model.PROJECT_WINDOW, "mViewSettingsPage"),
    (tr("This project: default styles"), model.PROJECT_WINDOW, "mProjOptsSymbols"),
)),)
