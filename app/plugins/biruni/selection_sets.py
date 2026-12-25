"""Saved selections and selection history.

* Save the selection of a layer under a name (kept in the project with the
  layer) and bring it back later: replace, add to, remove from or keep only
  what is common with the current selection. A set can also be an expression,
  evaluated again when it is restored.
* Every layer remembers its last 20 selections: Select previous / Select next.
"""
import json
import time

from qgis.core import QgsExpressionContext, QgsExpressionContextUtils, QgsFeatureRequest, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QObject
from qgis.PyQt.QtWidgets import QInputDialog, QMessageBox

from .i18n import tr
from .version import APP_NAME
from .safe_text import bar_text

SETS_PROP = "biruni/selection_sets"
HISTORY_SIZE = 20
OPS = ("replace", "add", "remove", "intersect")

_history = {}        # layer id -> {"stack": [frozenset], "pos": int}
_connected = {}      # layer id -> connection handle (closed by handle, never by slot: the layer may be gone)
_busy = [False]      # True while this module changes a selection itself
_watcher = [None]    # the one QObject whose methods listen
_project_handles = []


# ---------------------------------------------------------------- saved sets
def sets(layer):
    try:
        items = json.loads(layer.customProperty(SETS_PROP, "[]") or "[]")
    except (TypeError, ValueError):
        items = []
    return [s for s in items if isinstance(s, dict) and s.get("name")]


def _store(layer, items):
    layer.setCustomProperty(SETS_PROP, json.dumps(items, ensure_ascii=False))
    QgsProject.instance().setDirty(True)


def save_set(layer, name, expression=None, spec=None):
    """Saves the current selection (or an expression, or the whole Select window spec) as `name`, replacing a set
    of that name. A spec is the plain dict of ``select_ui.spec.Spec``; restoring it runs the same work again."""
    name = name.strip()
    if not name:
        raise ValueError(tr("Give the selection a name."))
    entry = {"name": name, "created": time.strftime("%Y-%m-%d %H:%M")}
    if spec:
        entry["spec"] = spec
        if expression:
            entry["expression"] = expression
    elif expression:
        entry["expression"] = expression
    else:
        entry["fids"] = sorted(int(f) for f in layer.selectedFeatureIds())
    items = [s for s in sets(layer) if s["name"] != name] + [entry]
    _store(layer, items)
    return entry


def delete_set(layer, name):
    items = sets(layer)
    keep = [s for s in items if s["name"] != name]
    _store(layer, keep)
    return len(items) - len(keep)


def _spec_ids(layer, spec_dict):
    """The ids a saved Select window spec finds today (the work of the window, run here and now)."""
    from .select_ui import conditions, engine
    from .select_ui.spec import Spec
    from .ui_kit import sources

    sp = Spec.from_dict(spec_dict)
    kinds = {f.name(): sources.kind_of(f) for f in layer.fields()}
    expr = sp.expression or conditions.to_expression(sp.data, kinds.get)
    loc = ref = ref_ids = None
    if sp.location and layer.isSpatial():
        rl = QgsProject.instance().mapLayer(sp.reference)
        if not isinstance(rl, QgsVectorLayer):
            raise KeyError(sp.reference)
        loc = {"relation": sp.relation, "distance": sp.distance}
        ref = sources.snapshot(rl)
        if sp.only_selected and rl.selectedFeatureCount():
            ref_ids = list(rl.selectedFeatureIds())
    ids, _out = engine.matching_ids(sources.snapshot(layer), expr, loc, ref, ref_ids)
    return {int(i) for i in ids}


def set_ids(layer, entry):
    if entry.get("spec"):
        return _spec_ids(layer, entry["spec"])
    if entry.get("expression"):
        req = QgsFeatureRequest().setFilterExpression(entry["expression"]).setNoAttributes()
        # $area, @layer_name and the like as when the set was made; no NoGeometry flag: $area needs the shape
        req.setExpressionContext(QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer)))
        return {f.id() for f in layer.getFeatures(req)}
    return {int(f) for f in entry.get("fids", [])}


def restore_set(layer, name, op="replace"):
    """Applies a saved set to the selection; returns the number of selected features."""
    entry = next((s for s in sets(layer) if s["name"] == name), None)
    if entry is None:
        raise KeyError(name)
    ids = set_ids(layer, entry)
    current = set(layer.selectedFeatureIds())
    if op == "add":
        ids = current | ids
    elif op == "remove":
        ids = current - ids
    elif op == "intersect":
        ids = current & ids
    layer.selectByIds(list(ids))
    return len(ids)


# ---------------------------------------------------------------- history
def _record(layer):
    if _busy[0]:
        return
    h = _history.setdefault(layer.id(), {"stack": [frozenset()], "pos": 0})
    now = frozenset(layer.selectedFeatureIds())
    if h["stack"][h["pos"]] == now:
        return
    del h["stack"][h["pos"] + 1:]
    h["stack"].append(now)
    if len(h["stack"]) > HISTORY_SIZE:
        del h["stack"][0]
    h["pos"] = len(h["stack"]) - 1


def _apply(layer, ids):
    _busy[0] = True
    try:
        layer.selectByIds(list(ids))
    finally:
        _busy[0] = False


def can_go(layer, step):
    h = _history.get(layer.id()) if layer else None
    return bool(h) and 0 <= h["pos"] + step < len(h["stack"])


def go(layer, step):
    """step -1 = previous selection, +1 = next. Returns False when there is none."""
    if not can_go(layer, step):
        return False
    h = _history[layer.id()]
    h["pos"] += step
    _apply(layer, h["stack"][h["pos"]])
    return True


def note(layer):
    """Remember the layer's selection as it is now (a window that selects calls this, whether or not the layer
    is on the map)."""
    if isinstance(layer, QgsVectorLayer):
        _history.setdefault(layer.id(), {"stack": [frozenset()], "pos": 0})
        _record(layer)


class _Watcher(QObject):
    """The one listener: a method per signal, so no layer is held by a closure."""

    def on_selection(self, *_args):
        layer = self.sender()
        if isinstance(layer, QgsVectorLayer):
            _record(layer)

    def on_added(self, layers):
        for lyr in layers:
            watch(lyr)

    def on_removed(self, ids):
        for lid in ids:
            _history.pop(lid, None)
            _connected.pop(lid, None)


def watch(layer):
    w = _watcher[0]
    if w is None or not isinstance(layer, QgsVectorLayer) or layer.id() in _connected:
        return
    _connected[layer.id()] = layer.selectionChanged.connect(w.on_selection)
    _history.setdefault(layer.id(), {"stack": [frozenset(layer.selectedFeatureIds())], "pos": 0})


def install(iface=None):
    proj = QgsProject.instance()
    _watcher[0] = w = _Watcher()
    for lyr in proj.mapLayers().values():
        watch(lyr)
    _project_handles.append(proj.layersAdded.connect(w.on_added))
    _project_handles.append(proj.layersWillBeRemoved.connect(w.on_removed))


def uninstall():
    for handle in _project_handles + list(_connected.values()):
        try:
            QObject.disconnect(handle)
        except (TypeError, RuntimeError):
            pass
    _project_handles.clear()
    _connected.clear()
    _history.clear()
    w, _watcher[0] = _watcher[0], None
    if w is not None:
        w.deleteLater()


# ---------------------------------------------------------------- commands
def _active(plugin):
    layer = plugin.iface.activeLayer()
    if not isinstance(layer, QgsVectorLayer):
        plugin.iface.messageBar().pushInfo(APP_NAME, tr("Select a vector layer in the Layers panel first."))
        return None
    return layer


def select_previous(plugin):
    layer = _active(plugin)
    if layer is not None and not go(layer, -1):
        plugin.iface.messageBar().pushInfo(APP_NAME, tr("There is no earlier selection on this layer."))


def select_next(plugin):
    layer = _active(plugin)
    if layer is not None and not go(layer, 1):
        plugin.iface.messageBar().pushInfo(APP_NAME, tr("There is no later selection on this layer."))


def save_selection(plugin):
    layer = _active(plugin)
    if layer is None:
        return
    if not layer.selectedFeatureCount():
        plugin.iface.messageBar().pushInfo(APP_NAME, tr("Select some features first."))
        return
    name, ok = QInputDialog.getText(plugin.iface.mainWindow(), tr("Save the selection"),
                                    tr("Name of this selection ({n} features):").format(n=layer.selectedFeatureCount()))
    if not ok or not name.strip():
        return
    if any(s["name"] == name.strip() for s in sets(layer)):
        if QMessageBox.question(plugin.iface.mainWindow(), APP_NAME,
                                tr("A selection called {s} exists. Replace it?").format(s=name.strip())) \
                != QMessageBox.StandardButton.Yes:
            return
    save_set(layer, name)
    plugin.iface.messageBar().pushSuccess(APP_NAME, bar_text(tr("Selection saved: {s}").format(s=name.strip())))


def fill_menu(plugin, menu):
    from .menus.built import fill_plain
    fill_plain(plugin, menu, "saved_selections")


def _restore(plugin, layer, name, op):
    n = restore_set(layer, name, op)
    plugin.iface.messageBar().pushInfo(APP_NAME, tr("{n} features selected.").format(n=n))
