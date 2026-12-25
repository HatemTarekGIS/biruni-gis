"""What a background job may know about a layer: a snapshot made on the main thread."""
from dataclasses import dataclass, field

from qgis.core import QgsProject, QgsVectorLayerFeatureSource
from qgis.PyQt.QtCore import QMetaType

from .. import row_count

_DATES = (QMetaType.Type.QDate, QMetaType.Type.QDateTime)
_INTS = (QMetaType.Type.Int, QMetaType.Type.UInt, QMetaType.Type.LongLong, QMetaType.Type.ULongLong,
         QMetaType.Type.Short, QMetaType.Type.UShort, QMetaType.Type.Char, QMetaType.Type.SChar, QMetaType.Type.UChar)


def kind_of(qfield):
    """"int", "float", "date", "bool", "text" or "other" for a QgsField."""
    t = qfield.type()
    if t == QMetaType.Type.Bool:
        return "bool"
    if t in _INTS:
        return "int"
    if qfield.isNumeric():
        return "float"
    if t in _DATES:
        return "date"
    if t == QMetaType.Type.QString:
        return "text"
    return "other"


@dataclass
class Snap:
    """Plain data plus one feature source (made for threads: it reads the data without the layer).
    Make it with ``snapshot`` on the main thread, hand it to a job, never keep it in a widget."""
    lid: str
    name: str
    source: object
    fields: list = field(default_factory=list)   # [(name, kind, alias)]
    crs_wkt: str = ""
    count: int = -1                              # -1: not known without reading, see rows()
    transform_context: object = None
    geometry_kind: str = ""                      # "point", "line", "polygon", "none"

    def field_names(self):
        return [f[0] for f in self.fields]

    def rows(self, feedback=None):
        """The number of features, read from the source the first time it is not known: for a task. -1 when the
        task was cancelled meanwhile."""
        if self.count < 0:
            n = row_count.of_source(self.source, feedback)
            if n is None:
                return -1
            self.count = n
        return self.count

    def kind(self, name):
        return next((k for n, k, _a in self.fields if n == name), "other")


def snapshot(layer):
    """A Snap of a vector layer, for a worker. Main thread only."""
    from qgis.core import Qgis

    gt = layer.geometryType()
    kind = {Qgis.GeometryType.Point: "point", Qgis.GeometryType.Line: "line",
            Qgis.GeometryType.Polygon: "polygon"}.get(gt, "none")
    n = row_count.shown(layer)
    return Snap(layer.id(), layer.name(), QgsVectorLayerFeatureSource(layer),
                [(f.name(), kind_of(f), layer.attributeDisplayName(i)) for i, f in enumerate(layer.fields())],
                layer.crs().toWkt(), -1 if n is None else n, QgsProject.instance().transformContext(), kind)
