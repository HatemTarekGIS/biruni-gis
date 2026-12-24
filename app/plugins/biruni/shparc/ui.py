"""The buttons of the shapefile that remembers its arcs: write the current layer, open such a file with its
arcs back, and the offer made when a shapefile that has arcs kept beside it is added to the map."""
import os
import re

from qgis.core import Qgis, QgsExpression, QgsProject, QgsSettings, QgsVectorLayer, QgsVectorLayerJoinInfo
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox, QPushButton
from qgis.PyQt.QtXml import QDomDocument

from .. import safe_write, stored_layer
from ..i18n import is_rtl, tr
from ..ui_kit.dialogs import run_dialog
from ..version import APP_NAME
from . import io
from ..safe_text import bar_text

DIR_KEY = "biruni/shparc/dir"
MARK = "biruni/shparc-from"     # on a layer restored from a shapefile: that shapefile's path


def _bar(plugin, text, level=Qgis.MessageLevel.Success, seconds=14):
    plugin.iface.messageBar().pushMessage(APP_NAME, bar_text(text), level, seconds)


def _start_dir():
    return QgsSettings().value(DIR_KEY, "") or QgsProject.instance().homePath() or os.path.expanduser("~")


def export_report(rep, path):
    """What was written, in words."""
    if rep["error"]:
        return tr("The shapefile could not be written: {e}").format(e=rep["error"]), Qgis.MessageLevel.Critical
    if not rep["arcs"]:
        return (tr("{f} features written. The layer has no arcs, so it is an ordinary shapefile.").format(f=rep["features"]),
                Qgis.MessageLevel.Success)
    text = tr("{f} features written with {a} arcs. Any program opens the file: the areas are exact and the lengths "
              "at most {d} mm longer. The arcs are kept in {c}.").format(
        f=rep["features"], a=rep["arcs"], d=f"{rep['max_length_diff'] * 1000:.2f}", c=os.path.basename(io.sidecar(path)))
    if rep["not_rounded"]:
        text += " " + tr("{n} very long arcs are a centimetre off when their length is rounded.").format(n=rep["not_rounded"])
    return text, Qgis.MessageLevel.Success


def export_ui(plugin):
    lyr = plugin.iface.activeLayer()
    if not isinstance(lyr, QgsVectorLayer) or not lyr.isSpatial():
        _bar(plugin, tr("Open a vector layer first."), Qgis.MessageLevel.Warning, 8)
        return None
    mw = plugin.iface.mainWindow()
    start = lyr.customProperty(MARK, "") or os.path.join(_start_dir(), lyr.name() + ".shp")
    path, _f = QFileDialog.getSaveFileName(mw, tr("Shapefile with its arcs"), start, tr("Shapefile") + " (*.shp)")
    if not path:
        return None
    if not path.lower().endswith(".shp"):
        path += ".shp"
    origin = lyr.customProperty(MARK, "") or lyr.source().split("|")[0]
    over = safe_write.same_data(path, origin)     # back into its own shapefile: every row, or rows would be lost
    if over and stored_layer.has_filter(lyr):
        try:
            stored_layer.guard_rewrite(lyr)       # the unfiltered copy does not carry unsaved edits
        except stored_layer.UnsavedEdits as e:
            _bar(plugin, str(e), Qgis.MessageLevel.Warning, 0)
            return None
    only = False
    if lyr.selectedFeatureCount() and not over:
        only = QMessageBox.question(mw, tr("Shapefile with its arcs"), tr(
            "Write only the {n} selected features?").format(n=lyr.selectedFeatureCount())) == QMessageBox.StandardButton.Yes
    QgsSettings().setValue(DIR_KEY, os.path.dirname(path))
    if over:
        with stored_layer.unfiltered(lyr) as every:
            rep = io.export(every, path)
    else:
        rep = io.export(lyr, path, only_selected=only)
    chosen, path = path, rep["path"]
    text, level = export_report(rep, path)
    if rep["renamed"]:
        text = tr("{file} is open in another program, so the result was written as {name}.").format(
            file=os.path.basename(chosen), name=os.path.basename(path)) + " " + text
        level = Qgis.MessageLevel.Warning
    _bar(plugin, text, level)
    activity = getattr(plugin, "activity", None)
    if activity is not None and not rep["error"]:
        activity.log("shapefile_arcs", "export", os.path.basename(path), path, rep["features"])
    return rep


def ask_restore(parent, name, note=""):
    """"gpkg", "temporary" or None (cancel): what takes the plain layer's place."""
    box = QMessageBox(QMessageBox.Icon.Question, APP_NAME, "", QMessageBox.StandardButton.NoButton, parent)
    text = tr("Restoring the arcs puts a new layer in the place of {name}. The shapefile is not changed. Save the new "
              "layer as a GeoPackage to keep its arcs; a temporary copy is lost when the program closes.").format(
        name=name)
    box.setText(text + ("\n\n" + note if note else ""))
    box.setLayoutDirection(Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight)
    keep = box.addButton(tr("Save as GeoPackage…"), QMessageBox.ButtonRole.AcceptRole)
    temporary = box.addButton(tr("Temporary copy"), QMessageBox.ButtonRole.ActionRole)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(keep)
    run_dialog(box)
    return "gpkg" if box.clickedButton() is keep else "temporary" if box.clickedButton() is temporary else None


def _renamed(old, new):
    """{name in the plain shapefile: name in the restored layer} for the names the format had shortened."""
    return {a: b for a, b in zip(old.dataProvider().fields().names(), new.fields().names()) if a != b}


def _filter_for(replace, layer):
    """The plain layer's filter in the restored layer's field names, or None when it cannot be applied there."""
    text = replace.subsetString()
    names = _renamed(replace, layer)
    if names:
        word = re.compile(r"""('(?:[^']|'')*')|"([^"]*)"|\b(""" + "|".join(map(re.escape, names)) + r""")\b""")
        text = word.sub(lambda m: m.group(1) or QgsExpression.quotedColumnRef(
            names.get(m.group(2), m.group(2)) if m.group(2) is not None else names[m.group(3)]), text)
    expr = QgsExpression(text)
    if expr.hasParserError() or any(layer.fields().lookupField(c) < 0 for c in expr.referencedColumns()):
        return None
    return text


def _save_gpkg(plugin, layer, path):
    """``layer`` saved as a GeoPackage the user chooses -> the layer that reads it, or None."""
    out, _f = QFileDialog.getSaveFileName(plugin.iface.mainWindow(), tr("Save the layer with its arcs"),
                                          os.path.splitext(path)[0] + ".gpkg", "GeoPackage (*.gpkg)")
    if not out:
        return None
    if not out.lower().endswith(".gpkg"):
        out += ".gpkg"
    table = os.path.splitext(os.path.basename(out))[0]
    try:
        with safe_write.safe_output(out, keep_previous=True) as result:
            io.save_gpkg(layer, result.tmp, table)
    except OSError as e:
        _bar(plugin, str(e), Qgis.MessageLevel.Warning, 0)
        return None
    if result.previous:
        _bar(plugin, tr("The file that was there is kept as {name}.").format(name=os.path.basename(result.previous)),
             Qgis.MessageLevel.Info)
    saved = QgsVectorLayer(f"{result.path}|layername={table}", layer.name(), "ogr")
    return saved if saved.isValid() else None


def _take_over(replace, layer, subset):
    """``layer`` gets the style, labels, joins and filter of ``replace`` and its place in the contents list."""
    doc = QDomDocument()
    replace.exportNamedStyle(doc)
    layer.importNamedStyle(doc)
    names = _renamed(replace, layer)
    for join in layer.vectorJoins():
        layer.removeJoin(join.joinLayerId())
    for join in replace.vectorJoins():
        join = QgsVectorLayerJoinInfo(join)
        join.setTargetFieldName(names.get(join.targetFieldName(), join.targetFieldName()))
        layer.addJoin(join)
    if subset:
        layer.setSubsetString(subset)
    project = QgsProject.instance()
    root = project.layerTreeRoot()
    node = root.findLayer(replace.id())
    project.addMapLayer(layer, node is None)
    if node is not None:
        parent = node.parent()
        new = parent.insertLayer(parent.children().index(node), layer)
        new.setItemVisibilityChecked(node.itemVisibilityChecked())
        new.setExpanded(node.isExpanded())
        if root.hasCustomLayerOrder():
            root.setCustomLayerOrder([layer if x.id() == replace.id() else x for x in root.customLayerOrder()
                                      if x.id() != layer.id()])
    if replace.isEditable():
        replace.rollBack()                    # nothing was changed: unsaved edits stopped us before
    replace.dataProvider().reloadData()       # lets go of the file, so the arcs can be saved back into it
    project.removeMapLayer(replace.id())


def add(plugin, path, replace=None):
    """Add the shapefile at ``path`` with its arcs back; ``replace``: the plain layer it takes the place of."""
    if replace is not None:
        try:
            stored_layer.guard_rewrite(replace)
        except stored_layer.UnsavedEdits as e:
            _bar(plugin, str(e), Qgis.MessageLevel.Warning, 0)
            return None
    layer, rep = io.restore(path, replace.name() if replace is not None else None)
    if layer is None:
        _bar(plugin, tr("The shapefile could not be opened."), Qgis.MessageLevel.Warning, 8)
        return None
    temporary = True
    if replace is not None:
        subset = _filter_for(replace, layer) if replace.subsetString() else ""
        note = "" if subset is not None else tr("Its filter cannot be applied to the new layer, which will show "
                                                "every feature: {f}").format(f=replace.subsetString())
        choice = ask_restore(plugin.iface.mainWindow(), replace.name(), note)
        if choice is None:
            return None
        if choice == "gpkg":
            layer, temporary = _save_gpkg(plugin, layer, path), False
            if layer is None:
                return None
    if replace is None:
        QgsProject.instance().addMapLayer(layer)
    else:
        _take_over(replace, layer, subset)
    layer.setCustomProperty(MARK, path)     # after the style, which brings the old layer's properties with it
    if not rep["restored"] and not rep["changed"]:
        text = tr("This shapefile has no arcs kept beside it; it is added as it is.")
    else:
        text = tr("{r} features got their arcs back.").format(r=rep["restored"])
        if rep["changed"]:
            text += " " + tr("{c} were changed by another program since: they are as that program left them.").format(
                c=rep["changed"])
    if temporary:
        text += " " + tr("This is a temporary layer: save it as a GeoPackage to keep it.")
    _bar(plugin, text)
    return layer


def open_ui(plugin):
    path, _f = QFileDialog.getOpenFileName(plugin.iface.mainWindow(), tr("Open a shapefile with its arcs"), _start_dir(),
                                           tr("Shapefile") + " (*.shp)")
    if not path:
        return None
    QgsSettings().setValue(DIR_KEY, os.path.dirname(path))
    return add(plugin, path)


def install(plugin):
    """A shapefile added to the map that has arcs kept beside it: offer to bring them back."""
    project = QgsProject.instance()

    def offer(lyr):
        try:
            if project.mapLayer(lyr.id()) is None:
                return
            path = lyr.source().split("|")[0]
        except RuntimeError:
            return
        bar = plugin.iface.messageBar()
        item = bar.createMessage(APP_NAME, bar_text(tr("{name} remembers its arcs.").format(name=lyr.name())))
        btn = QPushButton(tr("Restore the arcs"))

        def go(_=False):
            bar.popWidget(item)
            add(plugin, path, replace=project.mapLayer(lyr.id()))
        btn.clicked.connect(go)
        item.layout().addWidget(btn)
        bar.pushWidget(item, Qgis.MessageLevel.Info, 20)

    def on_added(layers):
        for lyr in layers:
            if isinstance(lyr, QgsVectorLayer) and lyr.providerType() == "ogr" and io.remembers(lyr.source().split("|")[0]):
                QTimer.singleShot(0, lambda lyr=lyr: offer(lyr))

    project.layersAdded.connect(on_added)

    def undo():
        try:
            project.layersAdded.disconnect(on_added)
        except (TypeError, RuntimeError):
            pass
    return undo
