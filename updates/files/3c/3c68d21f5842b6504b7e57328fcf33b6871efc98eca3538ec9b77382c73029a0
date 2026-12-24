import math

from qgis.core import (Qgis, QgsDistanceArea, QgsFeature, QgsFeatureSink, QgsField, QgsFields,
                       QgsProcessingException, QgsProcessingParameterEnum, QgsProcessingParameterFeatureSink,
                       QgsProcessingParameterFeatureSource, QgsProcessingParameterNumber, QgsUnitTypes,
                       QgsWkbTypes)
from qgis.PyQt.QtCore import QMetaType

from .. import metres
from ..i18n import tr
from .base import BiruniAlgorithm

AREA_UNITS = [  # (label, unit, field suffix)
    ("Square metres", Qgis.AreaUnit.SquareMeters, "m2"),
    ("Hectares", Qgis.AreaUnit.Hectares, "ha"),
    ("Square kilometres", Qgis.AreaUnit.SquareKilometers, "km2"),
    ("Square feet", Qgis.AreaUnit.SquareFeet, "ft2"),
    ("Acres", Qgis.AreaUnit.Acres, "ac"),
]
LENGTH_UNITS = [
    ("Metres", Qgis.DistanceUnit.Meters, "m"),
    ("Kilometres", Qgis.DistanceUnit.Kilometers, "km"),
    ("Feet", Qgis.DistanceUnit.Feet, "ft"),
    ("Miles", Qgis.DistanceUnit.Miles, "mi"),
]


class GeometryAttributes(BiruniAlgorithm):
    ID = "geometryattributes"
    NAME = "Add area, length and coordinates"
    GROUP = "Measurement"
    GROUP_ID = "measurement"
    HELP = ("Adds measurement fields to every feature in the units you choose: area and perimeter for "
            "polygons, length for lines, X/Y for points (centroid for polygons). 'True size on the Earth' "
            "measures on the ellipsoid and is correct in any coordinate system; 'Flat (layer CRS)' measures "
            "on the map plane of a projected CRS. In a projected system the two differ slightly (up to about "
            "0.1% in a UTM zone): the ellipsoid gives the true size on the ground, the flat one the size read on "
            "the plan or grid; choose Flat to match the grid.")

    INPUT, METHOD, AREA_UNIT, LENGTH_UNIT, DECIMALS, OUTPUT = (
        "INPUT", "METHOD", "AREA_UNIT", "LENGTH_UNIT", "DECIMALS", "OUTPUT")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.INPUT, tr("Input layer"), [Qgis.ProcessingSourceType.VectorAnyGeometry]))
        self.addParameter(QgsProcessingParameterEnum(
            self.METHOD, tr("Measure"), [tr("True size on the Earth (ellipsoidal)"), tr("Flat (layer CRS)")],
            defaultValue=0))
        self.addParameter(QgsProcessingParameterEnum(
            self.AREA_UNIT, tr("Area unit"), [tr(u[0]) for u in AREA_UNITS], defaultValue=0))
        self.addParameter(QgsProcessingParameterEnum(
            self.LENGTH_UNIT, tr("Length unit"), [tr(u[0]) for u in LENGTH_UNITS], defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber(
            self.DECIMALS, tr("Decimal places"), Qgis.ProcessingNumberParameterType.Integer, 3, minValue=0,
            maxValue=12))
        self.addParameter(QgsProcessingParameterFeatureSink(self.OUTPUT, tr("Measured")))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        source = self.parameterAsSource(parameters, self.INPUT, context)
        if source is None:
            raise QgsProcessingException(self.invalidSourceError(parameters, self.INPUT))
        ellipsoidal = self.parameterAsEnum(parameters, self.METHOD, context) == 0
        a_label, a_unit, a_sfx = AREA_UNITS[self.parameterAsEnum(parameters, self.AREA_UNIT, context)]
        l_label, l_unit, l_sfx = LENGTH_UNITS[self.parameterAsEnum(parameters, self.LENGTH_UNIT, context)]
        dec = self.parameterAsInt(parameters, self.DECIMALS, context)

        crs = source.sourceCrs()
        if not crs.isValid():
            if ellipsoidal:
                raise QgsProcessingException(tr(
                    "The layer has no coordinate system, so its true size on the Earth cannot be measured. Set the "
                    "layer's coordinate system first, or choose 'Flat (layer CRS)' to measure in its own units."))
            feedback.pushWarning(tr("The layer has no coordinate system: the flat measurements are taken in its own "
                                    "units as metres."))
        elif not ellipsoidal and crs.isGeographic():
            raise QgsProcessingException(tr("The layer uses geographic coordinates (degrees): flat measurements "
                                            "are not meaningful. Use 'True size on the Earth' instead."))
        # «flat» is read off the grid; a grid that is not true to scale here (Web Mercator) gives no size at all
        stretched = not ellipsoidal and crs.isValid() and metres.unit_metres(crs) is not None and \
            metres.grid_unit(crs, source.sourceExtent(), context, metres.DRAWING) is None
        if stretched:
            ellipsoidal = True
            feedback.pushWarning(tr("{c} is not true to scale where this layer is, so sizes read flat from it would be "
                                    "wrong: they are measured on the ellipsoid instead.")
                                 .format(c=crs.authid() or crs.description()))
        da = QgsDistanceArea()
        da.setSourceCrs(crs, context.transformContext())
        if ellipsoidal:
            ell = context.ellipsoid()
            if not ell or ell.upper() == "NONE":  # no project ellipsoid -> the layer's own
                ell = crs.ellipsoidAcronym() or "EPSG:7030"
            da.setEllipsoid(ell)
            if not crs.isGeographic() and not stretched:
                feedback.pushInfo(tr("Measured on the ellipsoid ({e}): true sizes on the ground. They differ slightly "
                                     "from the flat sizes of the map grid (up to about 0.1%); choose 'Flat (layer "
                                     "CRS)' to get the grid sizes.").format(e=ell))
        else:
            da.setEllipsoid("NONE")
            feedback.pushInfo(tr("Measured flat on the map grid, in the units of the layer's coordinate system."))

        gtype = QgsWkbTypes.geometryType(source.wkbType())
        new = []
        if gtype == Qgis.GeometryType.Polygon:
            new = [f"area_{a_sfx}", f"perim_{l_sfx}", "x_centroid", "y_centroid"]
        elif gtype == Qgis.GeometryType.Line:
            new = [f"length_{l_sfx}", "x_start", "y_start", "x_end", "y_end"]
        elif gtype == Qgis.GeometryType.Point:
            new = ["x", "y"]
        fields = QgsFields()
        kept = []
        for f in source.fields():
            if f.name() not in new:
                fields.append(f)
                kept.append(f.name())
        for name in new:
            fields.append(QgsField(name, QMetaType.Type.Double))

        sink, dest = self.parameterAsSink(parameters, self.OUTPUT, context, fields, source.wkbType(), crs)
        total = source.featureCount() or 1
        # without a coordinate system the engine converts nothing (a factor of 1): the numbers are metres
        area_per_m2 = 1.0 if crs.isValid() else \
            QgsUnitTypes.fromUnitToUnitFactor(Qgis.AreaUnit.SquareMeters, a_unit)
        length_per_m = 1.0 if crs.isValid() else \
            QgsUnitTypes.fromUnitToUnitFactor(Qgis.DistanceUnit.Meters, l_unit)

        def area_of(g):
            if crs.isValid():
                return da.convertAreaMeasurement(da.measureArea(g), a_unit)
            return metres.area_m2(g, crs) * area_per_m2

        def length_of(g, perimeter=False):
            if crs.isValid():
                return da.convertLengthMeasurement(da.measurePerimeter(g) if perimeter else da.measureLength(g),
                                                   l_unit)
            return metres.length_m(g, crs) * length_per_m

        unmeasured = invalid = 0
        for i, f in enumerate(source.getFeatures()):
            if feedback.isCanceled():
                break
            g = f.geometry()
            vals = [None] * len(new)
            if not g.isNull() and not g.isEmpty():
                if gtype == Qgis.GeometryType.Polygon and not g.isGeosValid():
                    invalid += 1
                if gtype == Qgis.GeometryType.Polygon:
                    c = g.centroid().asPoint()
                    vals = [round(area_of(g), dec), round(length_of(g, True), dec),
                            round(c.x(), 8), round(c.y(), 8)]
                elif gtype == Qgis.GeometryType.Line:
                    verts = list(g.vertices())
                    vals = [round(length_of(g), dec),
                            verts[0].x(), verts[0].y(), verts[-1].x(), verts[-1].y()]
                elif gtype == Qgis.GeometryType.Point:
                    p = g.asPoint() if not g.isMultipart() else g.centroid().asPoint()
                    vals = [p.x(), p.y()]
            if any(isinstance(v, float) and not math.isfinite(v) for v in vals):
                unmeasured += 1                     # a number that is no number is written as empty, not as NaN
                vals = [None if isinstance(v, float) and not math.isfinite(v) else v for v in vals]
            out = QgsFeature(fields)
            out.setGeometry(g)
            out.setAttributes([f[name] for name in kept] + vals)
            sink.addFeature(out, QgsFeatureSink.Flag.FastInsert)
            feedback.setProgress(100 * i / total)
        if unmeasured:
            feedback.pushWarning(tr("{n} features could not be measured: their measurement fields are empty.")
                                 .format(n=unmeasured))
        if invalid:
            feedback.pushWarning(tr("{n} polygons have an invalid geometry (for example crossing itself): their "
                                    "area and perimeter may not be right. Run 'Fix geometries' first.")
                                 .format(n=invalid))
        return {self.OUTPUT: dest}
