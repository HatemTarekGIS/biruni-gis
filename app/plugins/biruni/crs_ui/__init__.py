"""Windows about coordinate systems. ``choose`` and ``field`` are the only way Biruni asks for a system."""
from qgis.core import QgsSettings

ENGINE_KEY = "biruni/crs/engine-list"
# the engine's filter flags (QgsCoordinateReferenceSystemProxyModel.Filter)
HORIZONTAL, VERTICAL, COMPOUND = 2, 4, 8


def engine_only():
    """The user asked for the engine's own list everywhere."""
    return QgsSettings().value(ENGINE_KEY, False, type=bool)


def set_engine_only(on):
    QgsSettings().setValue(ENGINE_KEY, bool(on))


def supported(filters):
    """Whether Biruni's window can stand for a list with these filters: horizontal systems, with or without the
    compound ones. A list of height systems stays the engine's."""
    if filters is None:
        return True
    value = int(getattr(filters, "value", filters))
    return bool(value & HORIZONTAL) and not value & ~(HORIZONTAL | COMPOUND)


def _iface():
    try:
        from qgis.utils import iface

        return iface
    except ImportError:
        return None


def engine_dialog(parent=None, current=None, filters=None, title=None):
    """The engine's own window. -> the system, or None when it was cancelled."""
    from qgis.gui import QgsProjectionSelectionDialog

    from ..ui_kit import dialogs, safe

    dialog = QgsProjectionSelectionDialog(parent)
    dialog.setProperty("biruniEngineList", True)
    try:
        if filters is not None:
            dialog.setFilters(filters)
        if title:
            dialog.setWindowTitle(title)
        if current is not None and current.isValid():
            dialog.setCrs(current)
        if engine_only() and supported(dialog.filters()):
            from . import hook

            hook.add_way_back(dialog)
        if not dialogs.run_dialog(dialog) or not safe.alive(dialog):
            return None
        crs = dialog.crs()
        return crs if crs.isValid() else None
    finally:
        if safe.alive(dialog):
            dialog.deleteLater()


def choose(parent=None, current=None, purpose="pick", layer=None, extent=None, extent_crs=None, filters=None):
    """Asks for a system. ``purpose``: "pick", "project", "define" or "convert". -> QgsCoordinateReferenceSystem, or None
    when it was cancelled.

    With a layer, "define" also sets the chosen system on it (the project only, no data file). "convert" writes the
    new file itself and then returns None, so that no caller applies the target system to the old layer."""
    if engine_only() or not supported(filters):
        crs = engine_dialog(parent, current, filters)
        if crs is not None and layer is not None and purpose in ("define", "convert"):
            layer.setCrs(crs)
            layer.triggerRepaint()
        return crs
    return own(parent, current, purpose, layer, extent, extent_crs, filters)


def own(parent=None, current=None, purpose="pick", layer=None, extent=None, extent_crs=None, filters=None):
    """Biruni's window itself, whatever the setting says (the way back from the engine's list)."""
    from ..ui_kit import dialogs
    from . import facts

    try:
        from .chooser import ChooserDialog

        dialog = ChooserDialog(parent, current, purpose, layer, extent, extent_crs, filters, _iface())
    except Exception as exc:  # noqa: BLE001 - the engine's list is always there
        facts.log("coordinate chooser", exc)
        return engine_dialog(parent, current, filters)
    dialogs.run_dialog(dialog)
    result = dialog.result_crs
    dialog.deleteLater()
    return result


def field(parent=None, current=None, **kw):
    """A small widget with a system and a button: ``crs()``, ``setCrs(crs)`` and the signal ``crsChanged(crs)``."""
    from .widget import CrsField

    return CrsField(parent, current, **kw)
