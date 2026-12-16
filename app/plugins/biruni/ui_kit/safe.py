"""Small guards for the memory rules: look layers up when used, close connections by handle, defer by name."""
import inspect

from qgis.core import QgsProject
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QTimer


def layer(lid):
    """The layer with this id, or None. Never keep the result between two turns of the event loop."""
    if not lid:
        return None
    try:
        return QgsProject.instance().mapLayer(lid)
    except RuntimeError:
        return None


def alive(obj):
    """True when ``obj`` is not None and its C++ side still exists."""
    if obj is None:
        return False
    try:
        return not sip.isdeleted(obj)
    except TypeError:
        return True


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
