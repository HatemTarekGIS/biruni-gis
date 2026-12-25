"""Small, process-local facts published by Field Photos, Team Room and "What is shared now"."""
from qgis.PyQt.QtCore import QObject, pyqtSignal


class _Feed(QObject):
    changed = pyqtSignal(str)


bus = _Feed()
current = {}


def publish(key, facts):
    fields = {"phones": ("count", "photos_today"), "team": ("members",), "shared": ("count",)}[key]
    current[key] = {k: max(0, int(facts.get(k, 0))) for k in fields}
    bus.changed.emit(key)


def clear(key):
    if current.pop(key, None) is not None:
        bus.changed.emit(key)
