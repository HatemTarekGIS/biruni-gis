"""The page «الأداء», id "speed" (lane C). While light mode is on the two other rows are locked, because light mode
puts its own saved values back when it is turned off. Light mode's own keys are never touched here."""
import os

from qgis.core import QgsApplication, QgsSettings

from ..i18n import tr
from . import model, page_common as common, store

PAGE = "speed"
LIGHT_KEY = "biruni/lightmode/on"       # performance.ON_KEY
CORES_KEY = "qgis/max_threads"
LOCKED = tr("Light mode controls this while it is on.")


def _light():
    from .. import performance

    return performance.is_on()


def _set_light(on):
    from .. import performance

    if performance.is_on() != on:
        performance.toggle(common.plugin())


def _cores():
    return QgsSettings().value(CORES_KEY, -1, type=int)


def _set_cores(n):
    QgsSettings().setValue(CORES_KEY, n)
    QgsApplication.setMaxThreads(n)


def _core_choices():
    most = os.cpu_count() or 2
    numbers = list(range(2, most + 1))      # the engine never draws with fewer than two (measured)
    now = _cores()
    if now > 0 and now not in numbers:      # stored by the engine's window or by light mode
        numbers = sorted(numbers + [now])
    return ((-1, tr("All cores")),) + tuple((n, str(n)) for n in numbers)


def _free():
    return not _light()


def _smooth(on):
    for canvas in common.canvases():
        canvas.enableAntiAliasing(on)
        canvas.refresh()


_GROUP = tr("Drawing")

_rows = (
    model.Row("speed.light", PAGE, _GROUP, model.PC, model.BOOL, tr("Light mode"),
              tr("Lighter drawing for a weak computer. Your earlier drawing settings return when it is off."),
              words=tr("slow; weak computer; memory"),
              store=store.own(_light, _set_light, False, key=LIGHT_KEY),
              available=lambda: common.plugin() is not None),
    model.Row("speed.antialias", PAGE, _GROUP, model.PC, model.BOOL, tr("Smooth lines"),
              tr("Softer edges, a little slower."), words=tr("anti-aliasing; jagged"),
              store=store.tree("qgis", "enable-anti-aliasing", after=_smooth), available=_free),
    model.Row("speed.cores", PAGE, _GROUP, model.PC, model.CHOICE, tr("Processor cores used for drawing"),
              tr("Fewer cores leave the computer free for other programs."), words=tr("CPU; threads; parallel"),
              choices=_core_choices, store=store.own(_cores, _set_cores, -1, key=CORES_KEY), available=_free),
)
for _row in _rows[1:]:
    _row.locked_reason = LOCKED      # the window shows it under a row that is not available

PAGES = (model.Page(PAGE, tr("Performance"), "gauge", rows=_rows, engine=(
    (tr("Rendering"), model.OPTIONS_WINDOW, "QgsRenderingOptionsWidgetBase"),
    (tr("Vector drawing"), model.OPTIONS_WINDOW, "QgsVectorRenderingOptionsWidgetBase"),
    (tr("Raster drawing"), model.OPTIONS_WINDOW, "QgsRasterRenderingOptionsWidgetBase"),
)),)
