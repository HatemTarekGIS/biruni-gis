"""What the ribbon and the menus run about coordinate systems."""
from qgis.core import QgsProject, QgsVectorLayer

from ..i18n import tr
from . import facts
from ..safe_text import bar_text


def _layers(plugin):
    """The layers the command is for: the selected ones, or the active one; says so when there is none."""
    iface = plugin.iface
    layers = [layer for layer in iface.layerTreeView().selectedLayers() if layer is not None and layer.isSpatial()]
    if not layers and iface.activeLayer() is not None and iface.activeLayer().isSpatial():
        layers = [iface.activeLayer()]
    if not layers:
        iface.messageBar().pushWarning(tr("Coordinate system"), tr("Select a layer first."))
    return layers


def map_system(plugin):
    from . import choose

    project = QgsProject.instance()
    crs = choose(plugin.mw, project.crs(), "project")
    if crs is not None and crs.isValid():
        project.setCrs(crs)


def define_layer(plugin):
    """Says which system the layer's numbers are in. No number changes."""
    from . import choose

    layers = _layers(plugin)
    if not layers:
        return
    ids = [layer.id() for layer in layers]
    crs = choose(plugin.mw, layers[0].crs(), "define", layer=layers[0])
    if crs is None or not crs.isValid():
        return
    for lid in ids:
        layer = QgsProject.instance().mapLayer(lid)
        if layer is not None and layer.crs() != crs:
            layer.setCrs(crs)
            layer.triggerRepaint()


def convert_layer(plugin):
    """Writes the layer in another system into a new file."""
    from . import choose, engine_only

    layers = _layers(plugin)
    if not layers:
        return
    layer = layers[0]
    # the engine's list only answers with a system: it cannot write the new file, so the tool does it
    if engine_only() or not isinstance(layer, QgsVectorLayer):
        plugin.runner.open_algorithm("native:reprojectlayer" if isinstance(layer, QgsVectorLayer)
                                     else "gdal:warpreproject")
        return
    choose(plugin.mw, layer.crs(), "convert", layer=layer)


def transformation_truth(plugin):
    from . import truth

    layers = _layers(plugin)
    if layers:
        try:
            truth.open(plugin, layer=layers[0])
        except Exception as exc:  # noqa: BLE001 - said to the user, never a crash window
            facts.log("transformation truth", exc)
            plugin.iface.messageBar().pushWarning(tr("Transformation truth"), bar_text(str(exc)))
