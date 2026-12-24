"""arcpy.mp basics over the open Biruni project: ArcGISProject('CURRENT'), maps, layers, layouts.

The engine is only imported when these objects are used, so the rest of the shim stays usable without it."""
import fnmatch
import os

from ..i18n import tr
from . import ignored
from ._base import fail, missing_callable, unsupported

# Map layers whose last selection matched nothing. The map itself cannot tell that from "no selection", and a tool
# must not: an empty selection is never "all rows". Any later selection change of the layer drops the mark.
_EMPTY = {}  # layer id -> the slot watching it


def _qgis():
    import qgis.core as qc
    return qc


def _match(name, wildcard):
    return not wildcard or fnmatch.fnmatch(name.lower(), str(wildcard).lower())


def _forget(qlayer):
    slot = _EMPTY.pop(qlayer.id(), None)
    if slot is not None:
        try:
            qlayer.selectionChanged.disconnect(slot)
        except (TypeError, RuntimeError):
            pass


def forget_empty_selections():
    """A new script starts from what the map shows."""
    project = _qgis().QgsProject.instance()
    for layer_id in list(_EMPTY):
        layer = project.mapLayer(layer_id)
        if layer is not None:
            _forget(layer)
    _EMPTY.clear()


def get_selection(qlayer):
    """None = no selection, else the set of selected ids (empty when the last selection matched nothing)."""
    ids = qlayer.selectedFeatureIds()
    if ids:
        return set(ids)
    return set() if qlayer.id() in _EMPTY else None


def set_selection(qlayer, ids):
    _forget(qlayer)
    if ids:
        qlayer.selectByIds([int(i) for i in ids])
        return
    qlayer.removeSelection()
    if ids is not None:
        layer_id = qlayer.id()

        def changed(*_args):
            _EMPTY.pop(layer_id, None)
        _EMPTY[layer_id] = changed
        qlayer.selectionChanged.connect(changed)


def reload_data(qlayer):
    """Read the file again. The reload itself drops the selection, which would turn "these rows" into "all rows"."""
    selection = get_selection(qlayer)
    qlayer.dataProvider().reloadData()
    set_selection(qlayer, selection)


def set_definition_query(qlayer, value):
    """A query the layer refuses is an error: carrying on would work on rows the script meant to leave out."""
    selection = get_selection(qlayer)
    accepted = qlayer.setSubsetString(value or "")
    set_selection(qlayer, selection)  # a new query is no reason to forget which rows were chosen
    if not accepted:
        fail(358, tr("The definition query of {name} is not valid. Nothing was changed.").format(name=qlayer.name()))


class Layer:
    """A map layer of the open project."""

    def __init__(self, qlayer=None, node=None):
        self._l = qlayer
        self._node = node

    # identity
    @property
    def name(self):
        return self._node.name() if self._node is not None and self._l is None else self._l.name()

    @name.setter
    def name(self, value):
        if self._l is not None:
            self._l.setName(str(value))
        elif self._node is not None:
            self._node.setName(str(value))

    @property
    def longName(self):  # noqa: N802
        return self.name

    @property
    def dataSource(self):  # noqa: N802
        if self._l is None:
            return ""
        src = self._l.source()
        if "|layername=" in src:
            path, rest = src.split("|", 1)
            name = rest.split("layername=", 1)[1].split("|")[0]
            return os.path.join(path, name)
        return src.split("|")[0]

    @property
    def isFeatureLayer(self):  # noqa: N802
        return self._l is not None and isinstance(self._l, _qgis().QgsVectorLayer)

    @property
    def isRasterLayer(self):  # noqa: N802
        return self._l is not None and isinstance(self._l, _qgis().QgsRasterLayer)

    @property
    def isGroupLayer(self):  # noqa: N802
        return self._l is None and self._node is not None

    @property
    def isBasemapLayer(self):  # noqa: N802
        return False

    @property
    def isBroken(self):  # noqa: N802
        return self._l is not None and not self._l.isValid()

    @property
    def visible(self):
        node = self._tree_node()
        return bool(node.isVisible()) if node is not None else True

    @visible.setter
    def visible(self, value):
        node = self._tree_node()
        if node is not None:
            node.setItemVisibilityChecked(bool(value))

    @property
    def definitionQuery(self):  # noqa: N802
        return self._l.subsetString() if self.isFeatureLayer else ""

    @definitionQuery.setter
    def definitionQuery(self, value):  # noqa: N802
        if self.isFeatureLayer:
            set_definition_query(self._l, value)

    @property
    def transparency(self):
        if self._l is None:
            return 0
        return round((1 - self._l.opacity()) * 100)

    @transparency.setter
    def transparency(self, value):
        if self._l is not None:
            self._l.setOpacity(1 - float(value) / 100.0)
            self._l.triggerRepaint()

    @property
    def minThreshold(self):  # noqa: N802
        return self._l.minimumScale() if self._l is not None else 0

    @property
    def maxThreshold(self):  # noqa: N802
        return self._l.maximumScale() if self._l is not None else 0

    def supports(self, layer_property):
        p = str(layer_property).upper()
        if p in ("NAME", "VISIBLE", "LONGNAME"):
            return True
        if p in ("DATASOURCE", "TRANSPARENCY"):
            return self._l is not None
        if p in ("DEFINITIONQUERY", "SHOWLABELS", "LABELCLASSES"):
            return self.isFeatureLayer
        return False

    def listLayers(self, wildcard=None):  # noqa: N802
        if self._node is None or self._l is not None:
            return []
        return _walk_layers(self._node, wildcard)

    def getSelectionSet(self):  # noqa: N802
        return get_selection(self._l) if self.isFeatureLayer else None

    def setSelectionSet(self, oidList=None, method="NEW"):  # noqa: N802,N803
        if not self.isFeatureLayer:
            return
        from .data import combined_ids
        set_selection(self._l, combined_ids(get_selection(self._l), oidList, method))

    def _tree_node(self):
        if self._node is not None:
            return self._node
        if self._l is None:
            return None
        return _qgis().QgsProject.instance().layerTreeRoot().findLayer(self._l.id())

    def _as_feature_layer(self):
        """For tools: the data behind this map layer, seen through its filter and selection."""
        from . import data as D
        if not self.isFeatureLayer:
            return D.FeatureLayer(self.name, D.parse(self), None, True)
        return D.MapFeatureLayer(self._l, _file_ref(self._l))

    def __str__(self):
        return self.name

    def __repr__(self):
        return f"<Layer '{self.name}'>"


def _file_ref(qlayer):
    """The dataset a map layer reads, down to the table: never "the first table of the file"."""
    from . import data as D
    parts = {}
    if qlayer.providerType() == "ogr":
        parts = _qgis().QgsProviderRegistry.instance().decodeUri("ogr", qlayer.source()) or {}
    path = parts.get("path")
    if not path:
        fail(732, tr("{name} is not read from a file, so scripts cannot work on it. Nothing was changed.").format(
            name=qlayer.name()))
    name, number = parts.get("layerName"), parts.get("layerId")
    ext = os.path.splitext(path)[1].lower()
    database = ext in D.GDB_EXT + D.GPKG_EXT + D.EXCEL_EXT
    if not name and (database or (number is not None and int(number) > 0)):
        ds = D._open_raw(path, False)
        layer = ds.GetLayer(max(0, int(number or 0))) if ds is not None else None
        name = layer.GetName() if layer is not None else None
    if database and name:
        return D.parse(os.path.join(path, name))
    ref = D.parse(path)
    if name and ref.kind == "file":
        ref.name = name
    return ref


def _walk_layers(group, wildcard=None):
    qc = _qgis()
    out = []
    for child in group.children():
        if isinstance(child, qc.QgsLayerTreeLayer):
            if child.layer() is not None and _match(child.layer().name(), wildcard):
                out.append(Layer(child.layer(), None))
        elif isinstance(child, qc.QgsLayerTreeGroup):
            if _match(child.name(), wildcard):
                out.append(Layer(None, child))
            out.extend(_walk_layers(child, wildcard))
    return out


class Map:
    def __init__(self, project):
        self._p = project

    @property
    def name(self):
        return self._p.title() or "Map"

    @property
    def mapType(self):  # noqa: N802
        return "MAP"

    @property
    def spatialReference(self):  # noqa: N802
        from .geometry import SpatialReference
        return SpatialReference(self._p.crs().toWkt())

    @spatialReference.setter
    def spatialReference(self, value):  # noqa: N802
        from .geometry import as_sr
        sr = as_sr(value)
        qc = _qgis()
        self._p.setCrs(qc.QgsCoordinateReferenceSystem.fromWkt(sr._srs.ExportToWkt()))

    def listLayers(self, wildcard=None):  # noqa: N802
        return _walk_layers(self._p.layerTreeRoot(), wildcard)

    def listTables(self, wildcard=None):  # noqa: N802
        return [lyr for lyr in self.listLayers(wildcard) if lyr.isFeatureLayer and not lyr._l.isSpatial()]

    def addDataFromPath(self, data_path, web_service_type=None, custom_parameters=None):  # noqa: N802
        qc = _qgis()
        from . import data as D
        ref = D.parse(data_path)
        name = ref.base_name or os.path.basename(str(data_path))
        if ref.kind == "raster":
            lyr = qc.QgsRasterLayer(ref.container, name)
        else:
            uri = ref.container + (f"|layername={ref.name}" if ref.name else "")
            if ref.kind == "mem":
                unsupported("mp.Map.addDataFromPath for memory datasets")
            lyr = qc.QgsVectorLayer(uri, name, "ogr")
        if not lyr.isValid():
            raise ValueError(str(data_path))
        self._p.addMapLayer(lyr)
        return Layer(lyr)

    @ignored.carried("mp.Map.addLayer")
    def addLayer(self, add_layer_or_layerfile, add_position="AUTO_ARRANGE"):  # noqa: N802
        if isinstance(add_layer_or_layerfile, Layer) and add_layer_or_layerfile._l is not None:
            self._p.addMapLayer(add_layer_or_layerfile._l.clone())
            return [add_layer_or_layerfile]
        return [self.addDataFromPath(str(add_layer_or_layerfile))]

    def removeLayer(self, remove_layer):  # noqa: N802
        if remove_layer._l is not None:
            self._p.removeMapLayer(remove_layer._l.id())

    def clearSelection(self):  # noqa: N802
        for lyr in self.listLayers():
            if lyr.isFeatureLayer:
                set_selection(lyr._l, None)

    def __repr__(self):
        return f"<Map '{self.name}'>"


class Layout:
    def __init__(self, qlayout):
        self._l = qlayout

    @property
    def name(self):
        return self._l.name()

    def _export(self, path, kind, resolution=None):
        qc = _qgis()
        exporter = qc.QgsLayoutExporter(self._l)
        if kind == "pdf":
            s = qc.QgsLayoutExporter.PdfExportSettings()
            if resolution:
                s.dpi = float(resolution)
            res = exporter.exportToPdf(str(path), s)
        else:
            s = qc.QgsLayoutExporter.ImageExportSettings()
            if resolution:
                s.dpi = float(resolution)
            res = exporter.exportToImage(str(path), s)
        if res != qc.QgsLayoutExporter.Success:
            from ._base import fail
            fail(210, f"Cannot export the layout to {path}")
        return str(path)

    def exportToPDF(self, out_pdf, resolution=96, *a, **k):  # noqa: N802
        return self._export(out_pdf, "pdf", resolution)

    def exportToPNG(self, out_png, resolution=96, *a, **k):  # noqa: N802
        return self._export(out_png, "image", resolution)

    def exportToJPEG(self, out_jpg, resolution=96, *a, **k):  # noqa: N802
        return self._export(out_jpg, "image", resolution)

    def exportToTIFF(self, out_tif, resolution=96, *a, **k):  # noqa: N802
        return self._export(out_tif, "image", resolution)

    def listElements(self, element_type=None, wildcard=None):  # noqa: N802
        unsupported("mp.Layout.listElements")


class ArcGISProject:
    """'CURRENT' is the open Biruni project; a .qgz/.qgs path opens that project. .aprx files cannot be read."""

    def __init__(self, aprx_file_path="CURRENT"):
        qc = _qgis()
        p = str(aprx_file_path)
        if p.upper() == "CURRENT":
            self._p = qc.QgsProject.instance()
        elif p.lower().endswith((".qgz", ".qgs")):
            self._p = qc.QgsProject()
            if not self._p.read(p):
                raise OSError(p)
        else:
            unsupported("mp.ArcGISProject for .aprx files", "Open the project in Biruni and use 'CURRENT'.")

    @property
    def filePath(self):  # noqa: N802
        return self._p.fileName()

    @property
    def homeFolder(self):  # noqa: N802
        return self._p.homePath()

    @property
    def defaultGeodatabase(self):  # noqa: N802
        from ._base import env
        return env.scratchGDB

    @property
    def activeMap(self):  # noqa: N802
        return Map(self._p)

    def listMaps(self, wildcard=None):  # noqa: N802
        m = Map(self._p)
        return [m] if _match(m.name, wildcard) else []

    def listLayouts(self, wildcard=None):  # noqa: N802
        return [Layout(lo) for lo in self._p.layoutManager().layouts() if _match(lo.name(), wildcard)]

    def listReports(self, wildcard=None):  # noqa: N802
        return []

    def save(self):
        if not self._p.fileName():
            from ._base import fail
            fail(210, "The project has not been saved yet; use saveACopy")
        self._p.write()

    def saveACopy(self, file_name):  # noqa: N802
        if not str(file_name).lower().endswith((".qgz", ".qgs")):
            file_name = os.path.splitext(str(file_name))[0] + ".qgz"
        self._p.write(str(file_name))

    def importDocument(self, *a, **k):  # noqa: N802
        unsupported("mp.ArcGISProject.importDocument")

    def updateConnectionProperties(self, *a, **k):  # noqa: N802
        unsupported("mp.ArcGISProject.updateConnectionProperties")


def LayerFile(*a, **k):  # noqa: N802
    unsupported("mp.LayerFile")


def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)
    return missing_callable(f"mp.{name}")
