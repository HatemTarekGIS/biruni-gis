"""Convert heights between the WGS 84 ellipsoid and sea level (EGM96, EGM2008).

The input is never changed: the result is a new layer, with the converted heights either in a new field or in the Z
of its geometries. h (above the ellipsoid) = H (above sea level) + N (geoid height at the place)."""
import math

from qgis.core import (Qgis, QgsAbstractGeometryTransformer, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsFeature, QgsFeatureSink, QgsField, QgsFields, QgsGeometry, QgsProcessing,
                       QgsProcessingException, QgsProcessingParameterEnum, QgsProcessingParameterFeatureSink,
                       QgsProcessingParameterFeatureSource, QgsProcessingParameterField,
                       QgsProcessingParameterString, QgsProcessingUtils, QgsWkbTypes)
from qgis.PyQt.QtCore import QMetaType

from .. import proj_grids
from ..crs import heights
from ..i18n import tr
from .base import BiruniAlgorithm
from .gnss_quality import EGM2008_GRID, ensure_egm2008_geoid, to_metres

REFERENCES = (heights.ELLIPSOID, heights.EGM96, heights.EGM2008)
REFERENCE_NAMES = ["Above the WGS 84 ellipsoid (GNSS)", "Above sea level, EGM96 (comes with Biruni, about 1 m)",
                   "Above sea level, EGM2008 (downloads once, about 0.1 m)"]
OUTPUT_MODES = ["Add a field with the converted height", "Write the converted height into the Z of the new layer"]
NEW_FIELD, NEW_Z = 0, 1
WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")


class _Shift(QgsAbstractGeometryTransformer):
    """Adds to every vertex's Z what its own place asks for."""

    def __init__(self, delta):
        super().__init__()
        self.delta, self.failed = delta, False

    def transformPoint(self, x, y, z, m):  # noqa: N802
        if not math.isfinite(z):
            return True, x, y, z, m
        d = self.delta(x, y)
        if d is None:
            self.failed = True
            return True, x, y, z, m
        return True, x, y, z + d, m


class ConvertHeights(BiruniAlgorithm):
    ID = "convertheights"
    NAME = "Convert heights"
    GROUP = "GPS & field"
    GROUP_ID = "gps"
    HELP = ("Converts heights between the WGS 84 ellipsoid (what GNSS measures) and sea level (the EGM96 or EGM2008 "
            "geoid). The heights are read from a field, or from the Z of the geometries. The result is always a new "
            "layer: the input and its numbers are not changed. Choose what the heights are measured from now; Biruni "
            "cannot tell that from the numbers. EGM96 comes with Biruni and is good to about 1 m; EGM2008 is "
            "downloaded once (about 80 MB). Neither is a national height datum: where a survey authority gives its "
            "own, use it. With a new field, a line or polygon gets one value, taken at a point inside it.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterFeatureSource(
            "INPUT", tr("Layer with heights"), [QgsProcessing.SourceType.TypeVectorAnyGeometry]))
        self.addParameter(QgsProcessingParameterField(
            "FIELD", tr("Height field (empty = use the Z of the geometries)"), parentLayerParameterName="INPUT",
            optional=True))
        self.addParameter(QgsProcessingParameterEnum(
            "FROM", tr("The heights are now measured from"), [tr(x) for x in REFERENCE_NAMES], defaultValue=0))
        self.addParameter(QgsProcessingParameterEnum(
            "TO", tr("Convert them to"), [tr(x) for x in REFERENCE_NAMES], defaultValue=1))
        self.addParameter(QgsProcessingParameterEnum(
            "OUTPUT_AS", tr("Result"), [tr(x) for x in OUTPUT_MODES], defaultValue=NEW_FIELD))
        self.addParameter(QgsProcessingParameterString(
            "FIELD_NAME", tr("Name of the new field (empty = automatic)"), optional=True))
        self.addParameter(QgsProcessingParameterFeatureSink("OUTPUT", tr("Converted heights")))

    def _grid(self, reference, feedback):
        """The grid file of a reference (None for the ellipsoid)."""
        if reference == heights.ELLIPSOID:
            return None
        if reference == heights.EGM96:
            path = heights.grid_path(heights.EGM96)
            error = tr("The EGM96 grid that comes with Biruni is missing.")
        else:
            path = proj_grids.installed_grids().get(EGM2008_GRID)
            error = ""
            if not path:
                path, error = ensure_egm2008_geoid(feedback=feedback)
        if not path:
            raise QgsProcessingException(error)
        return path

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        src = self.parameterAsSource(parameters, "INPUT", context)
        if src is None:
            raise QgsProcessingException(self.invalidSourceError(parameters, "INPUT"))
        field = self.parameterAsString(parameters, "FIELD", context)
        source_ref = REFERENCES[self.parameterAsEnum(parameters, "FROM", context)]
        target_ref = REFERENCES[self.parameterAsEnum(parameters, "TO", context)]
        mode = self.parameterAsEnum(parameters, "OUTPUT_AS", context)
        crs = src.sourceCrs()
        if not crs.isValid() or crs.type() == Qgis.CrsType.Geocentric:
            raise QgsProcessingException(tr("The layer needs a geographic or projected coordinate system."))
        if source_ref == target_ref:
            raise QgsProcessingException(tr("The two height references are the same: there is nothing to convert."))
        has_z = QgsWkbTypes.hasZ(src.wkbType())
        if field and src.fields().indexOf(field) < 0:
            raise QgsProcessingException(tr("The field {f} is not in the layer.").format(f=field))
        if not field and not has_z:
            raise QgsProcessingException(tr("The geometries have no Z: choose the height field."))
        if mode == NEW_Z and src.wkbType() == Qgis.WkbType.NoGeometry:
            raise QgsProcessingException(tr("A table has no geometry to write Z into."))
        from_grid, to_grid = self._grid(source_ref, feedback), self._grid(target_ref, feedback)

        layer = self.parameterAsVectorLayer(parameters, "INPUT", context)
        if layer is not None:
            known = heights.kind_of(layer)[0]
            if known in REFERENCES and known != source_ref and not field:
                feedback.pushWarning(tr("The layer says its heights are: {what}. You chose another reference.").format(
                    what=heights.kind_text(known)))

        to_wgs = QgsCoordinateTransform(crs.horizontalCrs() if crs.type() == Qgis.CrsType.Compound else crs, WGS84,
                                        context.transformContext())

        def delta(x, y):
            """What to add to a height at this place, or None when the grid does not reach it."""
            try:
                p = to_wgs.transform(x, y)
                n_from = heights.sample_grid(from_grid, p.y(), p.x()) if from_grid else 0.0
                n_to = heights.sample_grid(to_grid, p.y(), p.x()) if to_grid else 0.0
            except Exception:  # noqa: BLE001 - a place outside what the projection can hold
                return None
            return None if n_from is None or n_to is None else n_from - n_to

        out_crs = crs
        wkb = src.wkbType()
        name = (self.parameterAsString(parameters, "FIELD_NAME", context) or "").strip()
        if mode == NEW_FIELD:
            name = name or "h_" + target_ref
            if field and name.lower() == field.lower():
                raise QgsProcessingException(tr("The new field cannot take the name of the height field."))
            new = [QgsField(name, QMetaType.Type.Double), QgsField("geoid_step_m", QMetaType.Type.Double),
                   QgsField("height_ref", QMetaType.Type.QString)]
        else:
            new = [QgsField("height_ref", QMetaType.Type.QString)]
            if crs.type() == Qgis.CrsType.Compound:          # the old system would call the new Z by the old name
                out_crs = crs.horizontalCrs()
            elif crs.authid() == "EPSG:4979":
                out_crs = WGS84
            elif crs.type() == Qgis.CrsType.Geographic3d:
                out_crs = crs.toGeographicCrs()
            if not has_z:
                wkb = QgsWkbTypes.addZ(wkb)

        replaced = {f.name().lower() for f in new}
        keep = [i for i, f in enumerate(src.fields())
                if f.name().lower() not in replaced
                and not (f.name().lower() == "fid" and name.lower() != "fid")]
        fields = QgsFields()
        for i in keep:
            fields.append(src.fields()[i])
        for f in new:
            fields.append(f)
        sink, dest = self.parameterAsSink(parameters, "OUTPUT", context, fields, wkb, out_crs)
        if sink is None:
            raise QgsProcessingException(self.invalidSinkError(parameters, "OUTPUT"))

        total = src.featureCount() or 1
        done = empty = outside = 0
        for k, f in enumerate(src.getFeatures()):
            if feedback.isCanceled():
                feedback.pushWarning(tr("Cancelled after {n} features; the result is incomplete.").format(n=k))
                return {}
            geometry = QgsGeometry(f.geometry())
            value = to_metres(f[field], field) if field else None
            attrs = f.attributes()
            values = [attrs[i] for i in keep]
            if mode == NEW_FIELD:
                new_h = step = None
                if not geometry.isNull() and not geometry.isEmpty():
                    spot = geometry.pointOnSurface()
                    if spot.isNull():
                        spot = geometry.centroid()
                    at = spot.asPoint()
                    step = delta(at.x(), at.y())
                    if not field:
                        zs = [v.z() for v in geometry.vertices() if math.isfinite(v.z())]
                        value = sum(zs) / len(zs) if zs else None
                if value is not None and math.isfinite(value) and step is not None:
                    new_h = value + step
                    done += 1
                elif step is None and not geometry.isNull():
                    outside += 1
                else:
                    empty += 1
                values += [new_h, step, target_ref if new_h is not None else None]
            else:
                ok = False
                if not geometry.isNull() and not geometry.isEmpty():
                    if field:                                # the field's height becomes Z, at each vertex's place
                        if value is not None and math.isfinite(value):
                            if has_z:
                                geometry.get().dropZValue()
                            geometry.get().addZValue(value)
                            ok = True
                        elif has_z:
                            geometry.get().dropZValue()      # no number: better no Z than the old one
                            geometry.get().addZValue(float("nan"))
                        else:
                            geometry.get().addZValue(float("nan"))
                    else:
                        ok = any(math.isfinite(v.z()) for v in geometry.vertices())
                    if ok:
                        shift = _Shift(delta)
                        geometry.get().transform(shift)
                        if shift.failed:                     # half converted would be worse than not at all
                            geometry.get().dropZValue()
                            geometry.get().addZValue(float("nan"))
                            ok = False
                            outside += 1
                        else:
                            done += 1
                    else:
                        empty += 1
                else:
                    empty += 1
                values += [target_ref if ok else None]
            out = QgsFeature(fields)
            if not geometry.isNull():
                out.setGeometry(geometry)
            out.setAttributes(values)
            if not sink.addFeature(out, QgsFeatureSink.Flag.FastInsert):
                raise QgsProcessingException(self.writeFeatureError(sink, parameters, "OUTPUT"))
            feedback.setProgress(100 * (k + 1) / total)

        feedback.pushInfo(tr("{n} heights converted.").format(n=done))
        if empty:
            feedback.pushWarning(tr("{n} features have no height and were left empty.").format(n=empty))
        if outside:
            feedback.pushWarning(tr("{n} features lie where the geoid grid cannot be read and were left empty.")
                                 .format(n=outside))
        self._label = (dest, target_ref) if mode == NEW_Z else None
        return {"OUTPUT": dest, "CONVERTED": done}

    def postProcessAlgorithm(self, context, feedback):  # noqa: N802
        label = getattr(self, "_label", None)
        if label:
            try:
                layer = QgsProcessingUtils.mapLayerFromString(label[0], context)
                if layer is not None:
                    layer.setCustomProperty(heights.KIND_PROPERTY, label[1])
            except Exception as e:  # noqa: BLE001 - a label must never break a finished run
                feedback.pushDebugInfo(str(e))
        return {}
