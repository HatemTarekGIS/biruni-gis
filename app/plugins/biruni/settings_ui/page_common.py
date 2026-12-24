"""Small helpers of lane C's pages: the running plugin, doors, the pick of an engine page, pairs for choices."""
import os

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtGui import QAction, QColor
from qgis.PyQt.QtWidgets import QDialog

from ..i18n import tr
from . import model

_later = []


def plugin():
    """The running Biruni plugin, or None."""
    import qgis.utils

    return getattr(qgis.utils, "plugins", {}).get("biruni")


def iface():
    p = plugin()
    if p is not None and getattr(p, "iface", None) is not None:
        return p.iface
    import qgis.utils

    return getattr(qgis.utils, "iface", None)


def canvases():
    face = iface()
    if face is None:
        return []
    many = getattr(face, "mapCanvases", None)
    return list(many()) if many is not None else [face.mapCanvas()]


def door(row_id, page, group, name, hint, run, words="", **kw):
    return model.Row(row_id, page, group, model.PC, model.DOOR, name, hint, words=words, run=run, **kw)


def pairs(*items):
    """(value, label) pairs from (value, label) arguments."""
    return tuple(items)


def on_off(row_id, page, group, name, hint, store, **kw):
    kw.setdefault("scope", model.PC)
    scope = kw.pop("scope")
    return model.Row(row_id, page, group, scope, model.BOOL, name, hint, store=store, **kw)


def engine_action(name):
    """A door's ``run`` that fires an engine action."""
    def run(plug, parent):
        action = None
        runner = getattr(plug, "runner", None)
        if runner is not None:
            action = runner.qaction(name)
        if action is None and iface() is not None:
            action = iface().mainWindow().findChild(QAction, name)
        if action is not None:
            action.trigger()
    return run


def _run_later():
    while _later:
        fn = _later.pop(0)
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - a door that fails says so in the log
            from . import store

            store.log("settings: door", exc)


def leave_then(parent, fn):
    """For a window that stays open beside the map: the modal settings window would block it, so it is closed first."""
    if isinstance(parent, QDialog):
        parent.reject()
        _later.append(fn)
        QTimer.singleShot(0, _run_later)
    else:
        fn()


def project_writable():
    """False for a project that was read from a file this user cannot write."""
    from . import project_rows

    theirs = getattr(project_rows, "writable", None)
    if theirs is not None:
        return bool(theirs())
    path = QgsProject.instance().fileName()
    return not path or not os.path.isfile(path) or os.access(path, os.W_OK)


def colour_text(colour):
    colour = QColor(colour)
    form = QColor.NameFormat.HexArgb if colour.alpha() < 255 else QColor.NameFormat.HexRgb
    return colour.name(form).lower()


def this_computer():
    return tr("This computer")
