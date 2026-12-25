"""Small guards for the memory rules: look layers up when used, close connections by handle, defer by name."""
import inspect

from qgis.core import QgsProject
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt, QTimer


def layer(lid):
    """The layer with this id, or None. Never keep the result between two turns of the event loop."""
    if not lid:
        return None
    try:
        return QgsProject.instance().mapLayer(lid)
    except RuntimeError:
        return None


TETHER = "biruniTether"
_ATTRIBUTE = "_biruni_tether"
_casts = []         # [(tether, class, the cast)]: held until the engine deletes the object


def cast(obj, cls, always=False):
    """``sip.cast`` for an object that the engine made and may delete.

    A cast is a second Python object for one engine object. When it is dropped, sip forgets the object: the first one
    stays "alive" for ever, in every part of the program that holds it, and the next call on it ends the program
    (0.8.0 did, after its strip was put in the engine's coordinate dialog). So a cast is held here until the object is
    gone, and is given again when it is asked for again. The cast itself is never marked as deleted; it carries a
    small child of the object, which is, and ``alive`` asks that child."""
    if isinstance(obj, cls) and not always:         # ``always``: for the test
        return obj
    if not isinstance(obj, QObject):
        return sip.cast(obj, cls)
    _casts[:] = [entry for entry in _casts if not sip.isdeleted(entry[0])]
    tether = obj.findChild(QObject, TETHER, Qt.FindChildOption.FindDirectChildrenOnly)
    if tether is None:
        tether = QObject(obj)
        tether.setObjectName(TETHER)
    out = next((c for t, k, c in _casts if t is tether and k is cls), None)
    if out is None:
        out = sip.cast(obj, cls)
        _casts.append((tether, cls, out))
    setattr(obj, _ATTRIBUTE, tether)
    setattr(out, _ATTRIBUTE, tether)
    return out


def alive(obj):
    """True when ``obj`` is not None and its C++ side still exists. Use it, not ``sip.isdeleted``, for what the engine
    made (see ``cast``)."""
    if obj is None:
        return False
    try:
        if sip.isdeleted(obj):
            return False
    except TypeError:
        return True
    tether = getattr(obj, "__dict__", {}).get(_ATTRIBUTE)
    return tether is None or not sip.isdeleted(tether)


def given(symbol):
    """``symbol`` was just given to a renderer that is already in use (``setSymbol``, ``updateCategorySymbol``, ...):
    the renderer owns it, and the Python name may not be used any more.

    Python keeps the name of every symbol a renderer was ever given for as long as the renderer lives, also of those
    that the renderer has deleted since. A new symbol at the same address is then read as the old kind: after many
    changes of a polygon layer the symbol of a point layer came as a fill, and its size could not be changed."""
    sip.setdeleted(symbol)


def _is_bound(slot):
    return inspect.ismethod(slot) or type(slot).__name__ == "pyqtBoundSignal"


class Connections:
    """Connections that are closed by their handle. Only bound methods are accepted (a lambda, a partial or a
    nested function keeps its owner alive and cannot be found again). ``close()`` is safe when a sender is gone."""

    def __init__(self):
        self._handles = []

    def connect(self, signal, bound_slot, *flags):
        if not _is_bound(bound_slot):
            raise TypeError("connect a bound method, not a lambda, partial or nested function")
        handle = signal.connect(bound_slot, *flags)
        self._handles.append(handle)
        return handle

    def __len__(self):
        return len(self._handles)

    def close(self):
        handles, self._handles = self._handles, []
        for handle in handles:
            try:
                QObject.disconnect(handle)
            except (TypeError, RuntimeError):
                pass


class Deferred(QObject):
    """Calls ``owner.<method_name>(*plain_args)`` one turn of the event loop later (or after ``delay_ms``).
    Calls with the same method name are merged: the last arguments win, which makes it a debounce as well."""

    def __init__(self, owner):
        super().__init__(owner)
        self._owner = owner
        self._queue = {}
        self._closed = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fire)

    def call(self, method_name, *plain_args, delay_ms=0):
        if self._closed:
            return
        self._queue[method_name] = plain_args
        if not self._timer.isActive() or delay_ms:
            self._timer.start(max(0, int(delay_ms)))

    def pending(self):
        return bool(self._queue)

    def cancel(self):
        self._queue.clear()
        self._timer.stop()

    def teardown(self):
        self._closed = True
        self.cancel()

    def _fire(self):
        if self._closed or not alive(self._owner):
            return
        queue, self._queue = self._queue, {}
        for name, args in queue.items():
            if self._closed or not alive(self._owner):
                return
            getattr(self._owner, name)(*args)
