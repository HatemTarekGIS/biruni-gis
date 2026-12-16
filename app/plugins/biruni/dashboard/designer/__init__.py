"""The dashboard designer: choose layers, pick a proposal, adjust it on a canvas, publish. Loaded when first used."""
from qgis.core import QgsProject


def open_designer(plugin, dash_id=None, parent=None, saved=None):
    """Open the designer for a dashboard of the project (a new one when ``dash_id`` is None) and wait for it to close.
    ``saved(dash_id)`` (a bound method) is called each time the dashboard is saved. The full editor opens afterwards when the user
    asked for it ("Advanced editor"). Returns the dialog."""
    from .. import model
    from .dialog import DesignerDialog

    d = model.get(QgsProject.instance(), dash_id) if dash_id else None
    parent = parent or plugin.iface.mainWindow()
    dlg = DesignerDialog(plugin, d, parent)
    if saved is not None:
        dlg.saved.connect(saved)
    dlg.exec()
    last = dlg.last_id
    advanced = dlg.advanced
    dlg.deleteLater()
    if advanced and last:
        from ...i18n import lang
        from ..builder import BuilderDialog

        full = BuilderDialog(model.get(QgsProject.instance(), last), parent, lang=lang() or "en")
        if saved is not None:
            full.saved.connect(saved)
        full.exec()
        full.deleteLater()
    return dlg
