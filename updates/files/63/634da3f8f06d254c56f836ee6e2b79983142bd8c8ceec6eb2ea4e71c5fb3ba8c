"""Where did it come from? A layer made by a tool (any tool run from its dialog - Biruni's or the engine's) remembers
the tool and the date in the project; the tooltip of its row says so (see rows.py).

How: a tool's dialog writes its results into the processing history just before its output layers are added to the
map. The results (layer ids of temporary outputs, paths of saved ones) are kept for two minutes; a layer added in that
time whose id or file matches gets the custom property ``biruni/origin``."""
import json
import os
import time

from qgis.core import QgsApplication, QgsProject
from qgis.PyQt.QtCore import QDateTime, QObject

from ..i18n import tr

KEY = "biruni/origin"
_KEEP_SECONDS = 120


def _norm(path):
    return os.path.normcase(os.path.normpath(path)) if path else ""


def _strings(value, out):
    if isinstance(value, str):
        out.add(value)
        out.add(_norm(value.split("|")[0]))
    elif isinstance(value, (list, tuple, set)):
        for v in value:
            _strings(v, out)
    elif isinstance(value, dict):
        for v in value.values():
            _strings(v, out)
    return out


def origin_of(layer):
    """{"tool": name, "at": ISO date} or None."""
    raw = layer.customProperty(KEY, "") if layer is not None else ""
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("tool") else None


def origin_text(data):
    when = QDateTime.fromString(data.get("at", ""), "yyyy-MM-ddTHH:mm:ss")
    date = when.toString("yyyy-MM-dd HH:mm") if when.isValid() else data.get("at", "")
    return f"<b>{tr('Made with a tool')}</b><br>" + tr("«{tool}», {date}").format(tool=data["tool"], date=date)


class Origin(QObject):
    def __init__(self, view):
        super().__init__(view)
        self.recent = []  # (monotonic time, tool name, {result strings})
        self.conns = [(QgsProject.instance().layersAdded, self.layers_added)]
        try:
            from qgis.gui import QgsGui

            self.conns.append((QgsGui.historyProviderRegistry().entryUpdated, self.history_updated))
        except Exception:  # noqa: BLE001 - no history: only already-marked layers keep their origin
            pass
        for sig, slot in self.conns:
            sig.connect(slot)

    def history_updated(self, *args):
        data = next((a for a in args if isinstance(a, dict)), None)
        if not data or "results" not in data or not data.get("algorithm_id"):
            return
        alg = QgsApplication.processingRegistry().algorithmById(data["algorithm_id"])
        name = alg.displayName() if alg is not None else data["algorithm_id"]
        values = _strings(data.get("results"), set())
        values.discard("")
        now = time.monotonic()
        self.recent = [r for r in self.recent if now - r[0] < _KEEP_SECONDS] + [(now, name, values)]

    def layers_added(self, layers):
        now = time.monotonic()
        recent = [r for r in self.recent if now - r[0] < _KEEP_SECONDS]
        for layer in layers:
            if not origin_of(layer) and recent:
                path = _norm(layer.source().split("|")[0])
                for _t, name, values in reversed(recent):
                    if layer.id() in values or (path and path in values):
                        stamp = QDateTime.currentDateTime().toString("yyyy-MM-ddTHH:mm:ss")
                        layer.setCustomProperty(KEY, json.dumps({"tool": name, "at": stamp}, ensure_ascii=False))
                        break

    def teardown(self):
        for sig, slot in self.conns:
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
