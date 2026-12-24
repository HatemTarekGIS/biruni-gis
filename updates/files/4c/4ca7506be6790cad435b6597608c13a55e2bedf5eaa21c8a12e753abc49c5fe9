"""Contours, slope and boundary clipping for any elevation raster (DEM), and reusable hooks after a DEM download."""
import math
import os
import shutil
import tempfile

import numpy as np
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsDistanceArea,
                       QgsGeometry, QgsPointXY, QgsProcessingException, QgsProcessingParameterBoolean,
                       QgsProcessingParameterEnum,
                       QgsProcessingParameterFeatureSource, QgsProcessingParameterNumber,
                       QgsProcessingParameterRasterDestination, QgsProcessingParameterRasterLayer,
                       QgsProcessingParameterVectorDestination, QgsProject, QgsRectangle)

from .. import metres
from ..i18n import tr
from .base import BiruniAlgorithm

CONTOUR_STEPS = (0.1, 0.2, 0.25, 0.5, 1, 2, 2.5, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000)
SLOPE_UNITS = ["Degrees (°)", "Percent (%)"]
SLOPE_UNIT_KEYS = ["degree", "percent"]


def nice_contour_step(span, target=20):
    """A round contour interval giving roughly ``target`` levels across ``span``."""
    raw = max(float(span), 0.1) / max(int(target), 2)
    for s in CONTOUR_STEPS:
        if s >= raw:
            return float(s)
    return float(CONTOUR_STEPS[-1])


def _gdal_progress(feedback, lo=0.0, hi=100.0):
    """GDAL progress callback wired to a QgsProcessingFeedback / task cancel check."""
    if feedback is None:
        return None

    def cb(complete, _msg, _data):
        if feedback.isCanceled():
            return 0
        if hasattr(feedback, "setProgress"):
            feedback.setProgress(lo + (hi - lo) * max(0.0, min(1.0, float(complete))))
        return 1

    return cb


def _blocks(band, rows=1024):
    """Valid values of a band, a strip at a time: a country-wide DEM does not fit in memory whole."""
    nodata = band.GetNoDataValue()
    w, h = band.XSize, band.YSize
    for y in range(0, h, rows):
        arr = band.ReadAsArray(0, y, w, min(rows, h - y))
        valid = np.isfinite(arr)
        if nodata is not None:
            valid &= (arr != arr.dtype.type(nodata)) if arr.dtype.kind == "f" else (arr != nodata)
        yield arr[valid]


def _band_stats(band):
    """(min, max, count, sum) of the valid cells."""
    lo, hi, n, total = None, None, 0, 0.0
    for v in _blocks(band):
        if v.size:
            a, b = float(v.min()), float(v.max())
            lo = a if lo is None else min(lo, a)
            hi = b if hi is None else max(hi, b)
            n += int(v.size)
            total += float(v.sum(dtype="float64"))
    return lo, hi, n, total


def raster_minmax(dem_path):
    """(min, max, valid_count) of band 1 of a raster, ignoring NoData and non-finite values."""
    from osgeo import gdal

    with gdal.ExceptionMgr(useExceptions=True):
        ds = gdal.Open(dem_path)
        if ds is None:
            raise QgsProcessingException(tr("The elevation raster could not be read: {p}").format(p=dem_path))
        lo, hi, count, _total = _band_stats(ds.GetRasterBand(1))
        ds = None
    return lo, hi, count


FOOT_UNITS = {"ft": 0.3048, "feet": 0.3048, "foot": 0.3048, "us-ft": 1200 / 3937, "ftus": 1200 / 3937,
              "sft": 1200 / 3937, "us survey foot": 1200 / 3937}
METRE_UNITS = ("m", "metre", "metres", "meter", "meters")
SCALE_STEP = 0.002         # the ground size of a cell may change this much inside one strip
STRIP_ROWS = 1024


def declared_height_unit(ds):
    """Metres per height unit that the raster itself states (band unit or vertical system), or None."""
    from osgeo import osr

    unit = (ds.GetRasterBand(1).GetUnitType() or "").strip().lower()
    if unit in METRE_UNITS:
        return 1.0
    if unit in FOOT_UNITS:
        return FOOT_UNITS[unit]
    wkt = ds.GetProjection()
    if wkt:
        srs = osr.SpatialReference()
        srs.ImportFromWkt(wkt)
        if srs.IsCompound():
            value = srs.GetTargetLinearUnits("VERT_CS")
            if value and value > 0:
                return float(value)
    return None


def ground_units(crs, x, y, context=None):
    """(metres of ground per map unit east-west, the same north-south) at (x, y) of ``crs``: what a slope divides
    by. Degrees differ between the two axes, Web Mercator says metres and is not, feet are not metres. A true-metre
    system and a raster without a system give (1, 1)."""
    if crs is None or not crs.isValid() or metres.is_true_metre(crs, QgsPointXY(x, y), context):
        return 1.0, 1.0
    tctx = context.transformContext() if context is not None else QgsProject.instance().transformContext()
    wgs = QgsCoordinateReferenceSystem("EPSG:4326")
    to_wgs = QgsCoordinateTransform(crs, wgs, tctx)
    da = QgsDistanceArea()
    da.setSourceCrs(wgs, tctx)
    da.setEllipsoid(crs.ellipsoidAcronym() or "EPSG:7030")
    unit = metres.unit_metres(crs)
    h = 100.0 / unit if unit else 0.001
    try:
        out = tuple(da.measureLine(to_wgs.transform(QgsPointXY(x - dx, y - dy)),
                                   to_wgs.transform(QgsPointXY(x + dx, y + dy))) / (2 * h)
                    for dx, dy in ((h, 0), (0, h)))
    except QgsCsException:
        out = (0, 0)
    if not all(math.isfinite(v) and v > 0 for v in out):
        raise QgsProcessingException(tr("The size of a cell on the ground could not be worked out: check the "
                                        "coordinate system of the elevation raster."))
    return out


def _raster_crs(ds):
    crs = QgsCoordinateReferenceSystem()
    wkt = ds.GetProjection()
    if wkt:
        crs.createFromWkt(wkt)
    return crs


def _strips(ds, crs):
    """[(first row, end row, xscale, yscale)] in height units per map unit. GDAL takes one scale for a whole
    raster, so a DEM over several degrees of latitude is computed a strip at a time."""
    gt, w, h = ds.GetGeoTransform(), ds.RasterXSize, ds.RasterYSize
    height = declared_height_unit(ds) or 1.0

    def at(row):
        gx, gy = ground_units(crs, gt[0] + gt[1] * w / 2 + gt[2] * row, gt[3] + gt[4] * w / 2 + gt[5] * row)
        return gx / height, gy / height

    probes = [at(0.5 + (h - 1) * k / 8) for k in range(9)]
    change = sum(abs(math.log(b[i] / a[i])) for a, b in zip(probes, probes[1:]) for i in (0, 1))
    rows = min(STRIP_ROWS, max(1, math.ceil(h / max(1, math.ceil(change / SCALE_STEP)))))
    return [(y, min(h, y + rows), *at((y + min(h, y + rows)) / 2)) for y in range(0, h, rows)]


def dem_scales(ds):
    """(xscale, yscale) of an open raster for one gdal.DEMProcessing call: its middle row."""
    crs, gt = _raster_crs(ds), ds.GetGeoTransform()
    col, row = ds.RasterXSize / 2, ds.RasterYSize / 2
    gx, gy = ground_units(crs, gt[0] + gt[1] * col + gt[2] * row, gt[3] + gt[4] * col + gt[5] * row)
    height = declared_height_unit(ds) or 1.0
    return gx / height, gy / height


def z_factor(layer):
    """Map units per height unit for a tool or renderer that takes ONE factor: a DEM in degrees would otherwise be
    read as if one degree were one metre. The two axes of degrees get their geometric mean."""
    from osgeo import gdal

    centre = layer.extent().center()
    gx, gy = ground_units(layer.crs(), centre.x(), centre.y())
    height = None
    if layer.providerType() == "gdal":
        with gdal.ExceptionMgr(useExceptions=True):
            try:
                height = declared_height_unit(gdal.Open(layer.source()))
            except RuntimeError:  # a source only the provider can open
                pass
    return (height or 1.0) / math.sqrt(gx * gy)


def _unit_notes(ds, crs):
    """What had to be assumed about the raster's units."""
    if not crs.isValid():
        return [tr("The elevation raster has no coordinate system: its cells and heights were taken as metres. "
                   "Set the coordinate system of the raster and run again if it is in degrees or feet.")]
    unit = metres.unit_metres(crs)
    if unit is not None and abs(unit - 1.0) > 1e-9 and declared_height_unit(ds) is None:
        return [tr("The elevation raster does not say whether its heights are in metres or feet, and its map units "
                   "are not metres: the heights were taken as metres.")]
    return []


def _dem_process(dem_path, out_path, mode, feedback, lo, hi, **options):
    """gdal.DEMProcessing with the true ground size of the cells. Returns the notes on assumed units, or None when
    cancelled."""
    from osgeo import gdal

    with gdal.ExceptionMgr(useExceptions=True):
        ds = gdal.Open(dem_path)
        if ds is None:
            raise QgsProcessingException(tr("The elevation raster could not be read: {p}").format(p=dem_path))
        crs = _raster_crs(ds)
        notes = _unit_notes(ds, crs)
        for note in notes:
            if hasattr(feedback, "pushWarning"):
                feedback.pushWarning(note)
        strips = _strips(ds, crs)
        w, h = ds.RasterXSize, ds.RasterYSize
        out = None
        progress = _gdal_progress(feedback, lo, hi)
        for y0, y1, xscale, yscale in strips:
            # one row more on each side, so that a seam is computed like any inner row
            top, bottom = max(0, y0 - 1), min(h, y1 + 1)
            top = max(0, min(top, bottom - 3))
            part = gdal.Translate("", ds, format="VRT", srcWin=[0, top, w, bottom - top])
            res = gdal.DEMProcessing("", part, mode, format="MEM", computeEdges=True, xscale=xscale,
                                     yscale=yscale, **options)
            if res is None:
                raise QgsProcessingException(tr("Could not compute the slope raster.") if mode == "slope"
                                             else tr("Could not compute the hillshade raster."))
            band = res.GetRasterBand(1)
            if out is None:
                out = gdal.GetDriverByName("GTiff").Create(out_path, w, h, 1, band.DataType,
                                                           options=["COMPRESS=DEFLATE", "TILED=YES"])
                out.SetGeoTransform(ds.GetGeoTransform())
                out.SetProjection(ds.GetProjection())
                if band.GetNoDataValue() is not None:
                    out.GetRasterBand(1).SetNoDataValue(band.GetNoDataValue())
            out.GetRasterBand(1).WriteArray(band.ReadAsArray(0, y0 - top, w, y1 - y0), 0, y0)
            res = part = None
            if progress is not None and not progress(y1 / h, None, None):
                out = None
                gdal.Unlink(out_path)          # half a raster would pass for a whole one
                return None
        out = ds = None
    return notes


def boundary_extent_wgs84(source, transform_context=None, selected_only=False):
    """WGS84 bounding rectangle of a boundary polygon layer or feature source."""
    if source is None:
        raise QgsProcessingException(tr("Choose a boundary polygon layer."))
    feats = (source.selectedFeatures() if (selected_only and hasattr(source, "selectedFeatures"))
             else list(source.getFeatures()))
    if not feats:
        raise QgsProcessingException(tr("The boundary layer has no features."))
    crs = source.crs() if hasattr(source, "crs") else source.sourceCrs()
    tctx = transform_context or QgsProject.instance().transformContext()
    to_wgs = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem("EPSG:4326"), tctx)
    rect = QgsRectangle()
    for f in feats:
        g = QgsGeometry(f.geometry())
        if g.isEmpty():
            continue
        g.transform(to_wgs)
        rect.combineExtentWith(g.boundingBox())
    if rect.isEmpty():
        raise QgsProcessingException(tr("The boundary layer has no valid polygon geometry."))
    return rect


def clip_dem_to_boundary(dem_path, boundary_source, out_path, transform_context=None, feedback=None,
                         selected_only=False):
    """Clip a DEM GeoTIFF to the polygons of ``boundary_source`` (reprojected to the DEM CRS).

    Returns ``out_path``; raises QgsProcessingException if the boundary is empty or does not intersect the DEM.
    """
    from osgeo import gdal, ogr, osr

    if boundary_source is None:
        raise QgsProcessingException(tr("Choose a boundary polygon layer."))
    feats = (boundary_source.selectedFeatures() if (selected_only and hasattr(boundary_source, "selectedFeatures"))
             else list(boundary_source.getFeatures()))
    if not feats:
        raise QgsProcessingException(tr("The boundary layer has no features."))

    work = tempfile.mkdtemp(prefix="biruni_clip_")
    try:
        with gdal.ExceptionMgr(useExceptions=True):
            ds = gdal.Open(dem_path)
            if ds is None:
                raise QgsProcessingException(tr("The elevation raster could not be read: {p}").format(p=dem_path))
            gt = ds.GetGeoTransform()
            wkt = ds.GetProjection()
            band = ds.GetRasterBand(1)
            nodata = band.GetNoDataValue()
            if nodata is None:
                nodata = -9999.0
            rx0 = min(gt[0], gt[0] + gt[1] * ds.RasterXSize)
            rx1 = max(gt[0], gt[0] + gt[1] * ds.RasterXSize)
            ry0 = min(gt[3], gt[3] + gt[5] * ds.RasterYSize)
            ry1 = max(gt[3], gt[3] + gt[5] * ds.RasterYSize)
            dem_rect = QgsRectangle(rx0, ry0, rx1, ry1)
            ds = None

            dem_crs = QgsCoordinateReferenceSystem()
            if wkt:
                dem_crs.createFromWkt(wkt)
            src_crs = boundary_source.crs() if hasattr(boundary_source, "crs") else boundary_source.sourceCrs()
            tctx = transform_context or QgsProject.instance().transformContext()
            xform = QgsCoordinateTransform(src_crs, dem_crs, tctx) if (dem_crs.isValid() and src_crs.isValid()) else None

            cut_path = os.path.join(work, "cutline.gpkg")
            srs = osr.SpatialReference()
            if wkt:
                srs.ImportFromWkt(wkt)
            cds = ogr.GetDriverByName("GPKG").CreateDataSource(cut_path)
            clyr = cds.CreateLayer("boundary", srs if wkt else None, ogr.wkbMultiPolygon)
            union_rect = QgsRectangle()
            kept = 0
            for f in feats:
                g = QgsGeometry(f.geometry())
                if g.isEmpty():
                    continue
                if xform is not None:
                    g.transform(xform)
                union_rect.combineExtentWith(g.boundingBox())
                of = ogr.Feature(clyr.GetLayerDefn())
                of.SetGeometry(ogr.CreateGeometryFromWkb(bytes(g.asWkb())))
                clyr.CreateFeature(of)
                kept += 1
            cds = None
            if kept == 0:
                raise QgsProcessingException(tr("The boundary layer has no valid polygon geometry."))
            if not union_rect.intersects(dem_rect):
                raise QgsProcessingException(tr("The boundary polygon does not overlap the elevation raster."))

            opts = gdal.WarpOptions(
                format="GTiff",
                cutlineDSName=cut_path,
                cutlineLayer="boundary",
                cropToCutline=True,
                dstNodata=nodata,
                creationOptions=["COMPRESS=DEFLATE", "TILED=YES"],
                callback=_gdal_progress(feedback, 0.0, 35.0),
            )
            res = gdal.Warp(out_path, dem_path, options=opts)
            if feedback is not None and feedback.isCanceled():
                res = None
                return None
            if res is None:
                raise QgsProcessingException(tr("Could not clip the elevation raster to the boundary."))
            res = None
    finally:
        shutil.rmtree(work, ignore_errors=True)

    _lo, _hi, count = raster_minmax(out_path)
    if count == 0:
        raise QgsProcessingException(tr("No valid elevation cells were found inside the boundary polygon."))
    return out_path


def _write_contour_style(path, field_name="elev"):
    """Save a default style (.qml) highlighting index contours with elevation labels."""
    from qgis.core import (QgsMapLayer, QgsPalLayerSettings, QgsRuleBasedRenderer, QgsSymbol,
                           QgsTextBufferSettings, QgsTextFormat, QgsVectorLayer, QgsVectorLayerSimpleLabeling)
    from qgis.PyQt.QtGui import QColor, QFont

    lyr = QgsVectorLayer(path, "contours", "ogr")
    if not lyr.isValid():
        return False
    root = QgsRuleBasedRenderer.Rule(None)
    idx_sym = QgsSymbol.defaultSymbol(lyr.geometryType())
    idx_sym.setColor(QColor("#7A4E2D"))
    idx_sym.setWidth(0.55)
    r_idx = QgsRuleBasedRenderer.Rule(idx_sym, filterExp='"is_index" = 1', label=tr("Index contour"))
    root.appendChild(r_idx)

    reg_sym = QgsSymbol.defaultSymbol(lyr.geometryType())
    reg_sym.setColor(QColor("#A97C50"))
    reg_sym.setWidth(0.25)
    r_reg = QgsRuleBasedRenderer.Rule(reg_sym, filterExp='"is_index" = 0', label=tr("Contour"))
    root.appendChild(r_reg)
    lyr.setRenderer(QgsRuleBasedRenderer(root))

    pal = QgsPalLayerSettings()
    pal.fieldName = field_name
    pal.placement = Qgis.LabelPlacement.Curved
    fmt = QgsTextFormat()
    fmt.setFont(QFont("Tahoma", 8))
    fmt.setColor(QColor("#5A381E"))
    buf = QgsTextBufferSettings()
    buf.setEnabled(True)
    buf.setSize(0.8)
    buf.setColor(QColor("#FFFFFF"))
    fmt.setBuffer(buf)
    pal.setFormat(fmt)
    lyr.setLabeling(QgsVectorLayerSimpleLabeling(pal))
    lyr.setLabelsEnabled(True)
    lyr.saveDefaultStyle(QgsMapLayer.StyleCategory.AllStyleCategories)
    return True


def make_contours(dem_path, out_path, interval=0.0, index_every=5, field_name="elev", feedback=None):
    """Generate contour lines from a DEM GeoTIFF into ``out_path`` (.gpkg or .shp).

    Marks every ``index_every`` contour with ``is_index = 1`` and saves a default .qml legend/style.
    Returns ``{"path", "interval", "count", "min_z", "max_z"}``.
    """
    from osgeo import gdal, ogr, osr

    zmin, zmax, valid = raster_minmax(dem_path)
    if valid == 0:
        raise QgsProcessingException(tr("The elevation raster has no valid values."))
    span = zmax - zmin
    if span <= 1e-9:
        raise QgsProcessingException(tr("The elevation raster is flat ({z:.2f} m): no contours can be drawn.").format(
            z=zmin))
    step = float(interval) if interval and interval > 0 else nice_contour_step(span, target=20)
    index_every = max(int(index_every or 5), 1)
    index_step = step * index_every

    if os.path.exists(out_path):
        try:
            os.remove(out_path)
        except OSError:
            raise QgsProcessingException(tr("Cannot overwrite {p} - is it open?").format(p=out_path))

    ext = os.path.splitext(out_path)[1].lower()
    driver_name = "ESRI Shapefile" if ext == ".shp" else "GeoJSON" if ext == ".geojson" else "GPKG"

    with gdal.ExceptionMgr(useExceptions=True):
        ds = gdal.Open(dem_path)
        band = ds.GetRasterBand(1)
        nodata = band.GetNoDataValue()
        wkt = ds.GetProjection()
        srs = osr.SpatialReference()
        if wkt:
            srs.ImportFromWkt(wkt)

        ods = ogr.GetDriverByName(driver_name).CreateDataSource(out_path)
        if ods is None:
            raise QgsProcessingException(tr("Could not create the contours file: {p}").format(p=out_path))
        olyr = ods.CreateLayer("contours", srs if wkt else None, ogr.wkbLineString)
        olyr.CreateField(ogr.FieldDefn("id", ogr.OFTInteger))
        olyr.CreateField(ogr.FieldDefn(field_name, ogr.OFTReal))
        olyr.CreateField(ogr.FieldDefn("is_index", ogr.OFTInteger))

        ods.StartTransaction()      # one commit, not one per line
        use_nodata = 1 if nodata is not None else 0
        gdal.ContourGenerate(
            band, step, 0.0, [],
            use_nodata, float(nodata) if nodata is not None else 0.0,
            olyr, 0, 1,
            callback=_gdal_progress(feedback, 35.0, 70.0),
        )
        ds = None
        if feedback is not None and feedback.isCanceled():
            ods.RollbackTransaction()
            ods = None
            return None

        count = 0
        olyr.ResetReading()
        for feat in olyr:
            ev = feat.GetField(field_name)
            if ev is not None:
                rem = abs((ev / index_step) - round(ev / index_step))
                feat.SetField("is_index", 1 if rem < 1e-4 else 0)
                olyr.SetFeature(feat)
            count += 1
        ods.CommitTransaction()
        olyr = None
        ods = None

    if count == 0:
        raise QgsProcessingException(tr("No contour lines fell inside the elevation range ({a:.2f} to {b:.2f} m) at "
                                        "interval {i:g} m.").format(a=zmin, b=zmax, i=step))
    _write_contour_style(out_path, field_name=field_name)
    return {"path": out_path, "interval": step, "count": count, "min_z": zmin, "max_z": zmax}


def _write_slope_style(path, units="degree"):
    """Save a default classified slope legend (.qml) beside a slope GeoTIFF."""
    from qgis.core import (QgsColorRampShader, QgsMapLayer, QgsRasterLayer, QgsRasterShader,
                           QgsSingleBandPseudoColorRenderer)
    from qgis.PyQt.QtGui import QColor

    lyr = QgsRasterLayer(path, "slope")
    if not lyr.isValid():
        return False
    if units == "percent":
        entries = [
            (3.5, "#E8F5E9", tr("Flat (0 – 3.5%)")),
            (9.0, "#A5D6A7", tr("Gentle (3.5 – 9%)")),
            (27.0, "#FFF176", tr("Moderate (9 – 27%)")),
            (58.0, "#FFB74D", tr("Steep (27 – 58%)")),
            (float("inf"), "#D84315", tr("Very steep (> 58%)")),
        ]
    else:
        entries = [
            (2.0, "#E8F5E9", tr("Flat (0 – 2°)")),
            (5.0, "#A5D6A7", tr("Gentle (2 – 5°)")),
            (15.0, "#FFF176", tr("Moderate (5 – 15°)")),
            (30.0, "#FFB74D", tr("Steep (15 – 30°)")),
            (float("inf"), "#D84315", tr("Very steep (> 30°)")),
        ]
    ramp = QgsColorRampShader()
    ramp.setColorRampType(QgsColorRampShader.Type.Discrete)
    ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(v, QColor(c), lab) for v, c, lab in entries])
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(ramp)
    lyr.setRenderer(QgsSingleBandPseudoColorRenderer(lyr.dataProvider(), 1, shader))
    lyr.saveDefaultStyle(QgsMapLayer.StyleCategory.AllStyleCategories)
    return True


def make_slope(dem_path, out_path, units="degree", feedback=None):
    """Compute a slope raster (degrees or percent) from a DEM GeoTIFF with a default legend (.qml)."""
    from osgeo import gdal

    units = "percent" if str(units).lower().startswith("p") else "degree"
    notes = _dem_process(dem_path, out_path, "slope", feedback, 70.0, 95.0, slopeFormat=units)
    if notes is None:
        return None
    with gdal.ExceptionMgr(useExceptions=True):
        ds = gdal.Open(out_path)
        lo, hi, count, total = _band_stats(ds.GetRasterBand(1))
        ds = None
    if not count:
        raise QgsProcessingException(tr("The slope raster has no valid values."))
    _write_slope_style(out_path, units=units)
    return {"path": out_path, "min": lo, "max": hi, "mean": total / count, "units": units, "notes": notes}


def make_hillshade(dem_path, out_path, feedback=None):
    """Compute a multidirectional hillshade GeoTIFF from a DEM."""
    if _dem_process(dem_path, out_path, "hillshade", feedback, 95.0, 100.0, multiDirectional=True) is None:
        return None
    return out_path


class DemContoursSlope(BiruniAlgorithm):
    """Contours, slope and optional hillshade from any DEM raster, optionally clipped to a boundary polygon."""

    ID = "demcontoursslope"
    NAME = "Contours and slope from elevation (DEM)"
    GROUP = "Raster & terrain"
    GROUP_ID = "raster"
    HELP = ("Generates contour lines (with index contours and elevation labels) and a classified slope raster "
            "(degrees or percent) from any elevation raster (DEM), including right after a DEM download. "
            "Optionally clips the area to a chosen boundary polygon layer (such as a governorate or project site) "
            "and adds a multidirectional hillshade. Works on both projected (metres) and geographic (degrees) DEMs.")

    INPUT, BOUNDARY = "INPUT", "BOUNDARY"
    MAKE_CONTOURS, INTERVAL, INDEX_EVERY = "MAKE_CONTOURS", "INTERVAL", "INDEX_EVERY"
    MAKE_SLOPE, SLOPE_UNITS, MAKE_HILLSHADE = "MAKE_SLOPE", "SLOPE_UNITS", "MAKE_HILLSHADE"
    CLIPPED_DEM, CONTOURS, SLOPE, HILLSHADE = "CLIPPED_DEM", "CONTOURS", "SLOPE", "HILLSHADE"

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterRasterLayer(self.INPUT, tr("Elevation (DEM)")))
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.BOUNDARY, tr("Boundary polygon (optional: restrict area)"),
            [Qgis.ProcessingSourceType.VectorPolygon], optional=True))
        self.addParameter(QgsProcessingParameterBoolean(
            self.MAKE_CONTOURS, tr("Generate contour lines"), defaultValue=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.INTERVAL, tr("Contour interval (m, 0 = automatic)"),
            Qgis.ProcessingNumberParameterType.Double, 0.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.INDEX_EVERY, tr("Index contour every N lines"),
            Qgis.ProcessingNumberParameterType.Integer, 5, minValue=1, maxValue=20))
        self.addParameter(QgsProcessingParameterBoolean(
            self.MAKE_SLOPE, tr("Generate slope raster"), defaultValue=True))
        self.addParameter(QgsProcessingParameterEnum(
            self.SLOPE_UNITS, tr("Slope units"), [tr(u) for u in SLOPE_UNITS], defaultValue=0))
        self.addParameter(QgsProcessingParameterBoolean(
            self.MAKE_HILLSHADE, tr("Also make a hillshade"), defaultValue=False))
        self.addParameter(QgsProcessingParameterRasterDestination(
            self.CLIPPED_DEM, tr("Clipped elevation (DEM)"), optional=True, createByDefault=False))
        self.addParameter(QgsProcessingParameterVectorDestination(
            self.CONTOURS, tr("Contour lines"), Qgis.ProcessingSourceType.VectorLine, optional=True,
            createByDefault=True))
        self.addParameter(QgsProcessingParameterRasterDestination(
            self.SLOPE, tr("Slope"), optional=True, createByDefault=True))
        self.addParameter(QgsProcessingParameterRasterDestination(
            self.HILLSHADE, tr("Hillshade"), optional=True, createByDefault=False))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        dem = self.parameterAsRasterLayer(parameters, self.INPUT, context)
        if dem is None:
            raise QgsProcessingException(self.invalidRasterError(parameters, self.INPUT))
        dem_src = dem.source()
        if not os.path.exists(dem_src):
            raise QgsProcessingException(tr("The elevation raster file was not found: {p}").format(p=dem_src))

        boundary = self.parameterAsSource(parameters, self.BOUNDARY, context)
        do_contours = self.parameterAsBool(parameters, self.MAKE_CONTOURS, context)
        do_slope = self.parameterAsBool(parameters, self.MAKE_SLOPE, context)
        do_hs = self.parameterAsBool(parameters, self.MAKE_HILLSHADE, context)
        if not (do_contours or do_slope or do_hs):
            raise QgsProcessingException(tr("Choose at least one output: contours, slope or hillshade."))

        interval = self.parameterAsDouble(parameters, self.INTERVAL, context)
        index_every = self.parameterAsInt(parameters, self.INDEX_EVERY, context)
        slope_units = SLOPE_UNIT_KEYS[self.parameterAsEnum(parameters, self.SLOPE_UNITS, context)]

        clipped_out = self.parameterAsOutputLayer(parameters, self.CLIPPED_DEM, context)
        contours_out = self.parameterAsOutputLayer(parameters, self.CONTOURS, context) if do_contours else ""
        slope_out = self.parameterAsOutputLayer(parameters, self.SLOPE, context) if do_slope else ""
        hs_out = self.parameterAsOutputLayer(parameters, self.HILLSHADE, context) if do_hs else ""

        work = tempfile.mkdtemp(prefix="biruni_dem_drv_")
        results = {}
        try:
            active_dem = dem_src
            if boundary is not None:
                feedback.pushInfo(tr("Clipping elevation to the boundary polygon…"))
                clip_target = clipped_out or os.path.join(work, "clipped_dem.tif")
                res_clip = clip_dem_to_boundary(dem_src, boundary, clip_target,
                                                transform_context=context.transformContext(), feedback=feedback)
                if res_clip is None or feedback.isCanceled():
                    return {}
                active_dem = clip_target
                if clipped_out:
                    results[self.CLIPPED_DEM] = clipped_out

            if do_contours and contours_out:
                feedback.pushInfo(tr("Generating contour lines…"))
                cinfo = make_contours(active_dem, contours_out, interval=interval, index_every=index_every,
                                      feedback=feedback)
                if cinfo is None or feedback.isCanceled():
                    return {}
                results[self.CONTOURS] = cinfo["path"]
                results["CONTOUR_INTERVAL"] = cinfo["interval"]
                results["CONTOUR_COUNT"] = cinfo["count"]
                feedback.pushInfo(tr("{n} contour lines at {i:g} m interval.").format(
                    n=cinfo["count"], i=cinfo["interval"]))

            if do_slope and slope_out:
                feedback.pushInfo(tr("Computing slope…"))
                sinfo = make_slope(active_dem, slope_out, units=slope_units, feedback=feedback)
                if sinfo is None or feedback.isCanceled():
                    return {}
                results[self.SLOPE] = sinfo["path"]
                results["SLOPE_MIN"] = sinfo["min"]
                results["SLOPE_MAX"] = sinfo["max"]
                results["SLOPE_MEAN"] = sinfo["mean"]
                u_sym = "%" if slope_units == "percent" else "°"
                feedback.pushInfo(tr("Slope: {a:.1f} to {b:.1f}{u} (mean {m:.1f}{u}).").format(
                    a=sinfo["min"], b=sinfo["max"], m=sinfo["mean"], u=u_sym))

            if do_hs and hs_out:
                feedback.pushInfo(tr("Computing hillshade…"))
                hres = make_hillshade(active_dem, hs_out, feedback=feedback)
                if hres is None or feedback.isCanceled():
                    return {}
                results[self.HILLSHADE] = hres

            feedback.setProgress(100)
            return results
        finally:
            shutil.rmtree(work, ignore_errors=True)
