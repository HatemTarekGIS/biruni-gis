"""What the check found, and what one click does about it."""
import contextlib
import os
from dataclasses import dataclass

from qgis.core import (QgsFeatureRequest, QgsProcessingFeatureSourceDefinition, QgsProcessingUtils, QgsProject,
                       QgsRasterLayer, QgsVectorLayer)

STOP, WARN, INFO, OK = "stop", "warn", "info", "ok"
SET, SIDE_RUN, CONTEXT, LAYER, OPEN = "set", "side_run", "context", "layer", "open"      # kinds of a fix
CRS_QUESTION = "crs-no-reproject"      # after this warning the engine's own question about systems says nothing new


@dataclass(frozen=True)
class Fix:
    id: str
    label: str                  # already translated
    kind: str
    data: object = None


@dataclass(frozen=True)
class Finding:
    id: str
    severity: str
    text: str                   # already translated
    param: str = ""             # the parameter it is about
    fixes: tuple = ()
    hard: bool = False          # a stop the user may not run past


@contextlib.contextmanager
def without_crs_question():
    """For the run that follows a shown ``CRS_QUESTION`` warning: the engine's yes/no box is off in memory only, and
    back as it was afterwards. Nothing is saved."""
    from processing.core.ProcessingConfig import ProcessingConfig

    setting = ProcessingConfig.settings.get(ProcessingConfig.WARN_UNMATCHING_CRS)
    if setting is None:
        yield
        return
    old = setting.value
    setting.value = False
    try:
        yield
    finally:
        setting.value = old


def _definition(value, param_value_is_layer_id, selected=None):
    """``value`` (what the form holds) with another layer or another "selected only", other choices kept."""
    if isinstance(value, QgsProcessingFeatureSourceDefinition):
        source = value.source if param_value_is_layer_id is None else param_value_is_layer_id
        return QgsProcessingFeatureSourceDefinition(
            source, value.selectedFeaturesOnly if selected is None else selected, value.featureLimit, value.flags,
            value.geometryCheck, value.filterExpression)
    source = value if param_value_is_layer_id is None else param_value_is_layer_id
    return source if not selected else QgsProcessingFeatureSourceDefinition(source, True)


def _set(data, host):
    name = data["param"]
    if "selected" in data:
        value = host.parameters().get(name)
        if value is None:
            return
        host.set_value(name, _definition(value, None, data["selected"]))
    elif "new_name" in data:
        from ..free_names import free_path

        host.set_value(name, free_path(data["new_name"]))
    elif "project_folder" in data:
        from ..free_names import free_path

        os.makedirs(data["project_folder"], exist_ok=True)
        host.set_value(name, free_path(os.path.join(data["project_folder"], data["file"])))
    else:
        host.set_value(name, data["value"])


def _side_run(data, host):
    name = data["param"]
    value = host.parameters().get(name)
    if value is None:
        return
    raster = data.get("raster", False)
    params = dict(data.get("params", {}))
    params["INPUT"] = value
    params["OUTPUT"] = QgsProcessingUtils.generateTempFilename("biruni_copy.tif" if raster else "biruni_copy.gpkg",
                                                               host.context())

    def done(ok, results):
        try:
            made = results.get("OUTPUT") if ok else None
            project = QgsProject.instance()
            layer = made if not isinstance(made, str) else project.mapLayer(made)
            if layer is None and isinstance(made, str) and os.path.exists(made):
                layer = (QgsRasterLayer(made, data["name"]) if raster else QgsVectorLayer(made, data["name"], "ogr"))
            if layer is not None and layer.isValid():
                layer.setName(data["name"])
                if project.mapLayer(layer.id()) is None:
                    project.addMapLayer(layer)
                if isinstance(value, QgsProcessingFeatureSourceDefinition):
                    # the copy already holds only the selected features that pass the input's condition
                    new = QgsProcessingFeatureSourceDefinition(layer.id(), False, value.featureLimit, value.flags,
                                                               value.geometryCheck)
                else:
                    new = layer.id()
                host.set_value(name, new)
        except Exception as e:  # noqa: BLE001 - a fix never breaks the window
            from .facts import log

            log("fix result", e)
        host.recheck()

    host.side_run(data["alg"], params, done)


def _context(data, host):
    check = QgsFeatureRequest.InvalidGeometryCheck.GeometrySkipInvalid
    host.for_next_run(lambda context: context.setInvalidGeometryCheck(check))
    host.skips_invalid = True               # the check then says so in place of the warning, until the run starts
    host.recheck()


def _layer(data, host):
    layer = QgsProject.instance().mapLayer(data["lid"])
    if layer is None:
        return
    if data["op"] == "unfilter":
        layer.setSubsetString("")
        layer.triggerRepaint()
    elif data["op"] == "commit" and layer.isEditable():
        if not layer.commitChanges(False):
            from qgis.PyQt.QtWidgets import QMessageBox

            QMessageBox.warning(host.window(), layer.name(), "\n".join(layer.commitErrors()))
    host.recheck()


def _open(data, host):
    if "define" in data:
        from .. import crs_ui

        layer = QgsProject.instance().mapLayer(data["define"])
        if layer is not None:
            crs_ui.choose(host.window(), None, "define", layer)
    elif "truth" in data:
        from ..crs_ui import truth

        src, dst = data["truth"]
        truth.open(None, src=src, dst=dst, parent=host.window())
    elif "alg" in data:
        from .. import tool_window

        tool_window.open(data["alg"])
        return
    elif "explain" in data:
        from .. import explain

        rule = next((r for r in explain.RULES if r["id"] == data["explain"]), None)
        if rule is not None and explain._instance is not None:
            explain._instance.run_action({"rule": rule, "path": data.get("path", "")})
    host.recheck()


def apply(fix, host):
    """Does what the button says, through the Host. The window checks again by itself. Never raises."""
    try:
        {SET: _set, SIDE_RUN: _side_run, CONTEXT: _context, LAYER: _layer, OPEN: _open}[fix.kind](fix.data, host)
        if fix.kind == SET:
            host.recheck()
    except Exception as e:  # noqa: BLE001
        from .facts import log

        log("fix " + fix.id, e)
