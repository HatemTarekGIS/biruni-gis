"""Point clouds and drones: a terrain model from LiDAR / photogrammetry points in one step, elevation
profiles and stockpile volumes. Runs PDAL (bundled with the engine) with plain JSON pipelines."""
import json
import math
import os
import shutil
import subprocess
import tempfile

from qgis.core import (Qgis, QgsCoordinateTransform, QgsDistanceArea, QgsFeature,
                       QgsFeatureSink, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProcessingException,
                       QgsProcessingParameterBoolean, QgsProcessingParameterCrs, QgsProcessingParameterEnum,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFeatureSource,
                       QgsProcessingParameterFileDestination, QgsProcessingParameterNumber,
                       QgsProcessingParameterPointCloudDestination, QgsProcessingParameterPointCloudLayer,
                       QgsProcessingParameterRasterDestination, QgsProcessingParameterRasterLayer,
                       QgsProcessingParameterString, QgsProcessingParameterVectorDestination, QgsRectangle,
                       QgsUnitTypes, QgsWkbTypes)
from qgis.PyQt.QtCore import QMetaType

from .. import metres, row_count, tool_paths
from ..i18n import tr
from .base import BiruniAlgorithm

NODATA = -9999.0
NICE_STEPS = (0.1, 0.2, 0.25, 0.5, 1, 2, 2.5, 5, 10, 20, 25, 50, 100)
STRIP_CELLS = 3_000_000       # the two-surface volume reads this many cells at a time (about 150 MB of arrays)
FOOT, US_FOOT = 0.3048, 1200.0 / 3937.0
HEIGHT_UNITS = {"m": 1.0, "metre": 1.0, "metres": 1.0, "meter": 1.0, "meters": 1.0,
                "ft": FOOT, "foot": FOOT, "feet": FOOT, "international foot": FOOT,
                "us-ft": US_FOOT, "ftus": US_FOOT, "us foot": US_FOOT, "us survey foot": US_FOOT,
                "us survey feet": US_FOOT}


def horizontal_factor(layer):
    """Metres in one unit of the layer's map units (1 for a metre system, 0.3048... for feet)."""
    f = QgsUnitTypes.fromUnitToUnitFactor(layer.crs().mapUnits(), Qgis.DistanceUnit.Meters)
    return float(f) if f and f > 0 else 1.0


def vertical_factor(band, horizontal):
    """(metres in one height unit, whether the file says it). A file that does not say is read with the unit of its
    map (a raster in feet has heights in feet), which is what such files are."""
    name = (band.GetUnitType() or "").strip().lower()
    if name in HEIGHT_UNITS:
        return HEIGHT_UNITS[name], True
    return horizontal, False


def pdal_exe():
    """The PDAL command line of the engine (engine/bin), or one on PATH."""
    from qgis.core import QgsApplication

    exe = os.path.normpath(os.path.join(QgsApplication.prefixPath(), "..", "..", "bin", "pdal.exe"))
    if os.path.exists(exe):
        return exe
    from ..external_tools import safe_which

    found = safe_which("pdal")
    if not found:
        raise QgsProcessingException(tr("PDAL, the point cloud engine, was not found."))
    return found


def _keep_window_alive():
    """Let the progress window repaint and its Cancel button work while PDAL runs on the main thread (an
    algorithm that cannot run in a thread would otherwise leave the window frozen for minutes)."""
    from qgis.PyQt.QtCore import QCoreApplication, QThread

    app = QCoreApplication.instance()
    if app is not None and QThread.currentThread() is app.thread():
        app.processEvents()


def run_pdal(args, feedback=None):
    """Run pdal with arguments; returns stdout. Cancelling stops the process."""
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen([pdal_exe(), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            creationflags=flags)
    while True:
        try:
            out, err = proc.communicate(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            if feedback is not None and feedback.isCanceled():
                proc.kill()
                proc.communicate()
                return None
            _keep_window_alive()
    if proc.returncode != 0:
        raise QgsProcessingException(tr("PDAL failed: {e}").format(e=(err or out).strip()[-600:]))
    return out


def _pdal_cannot_write(path):
    """A name PDAL's writers fail on: "#" is its template mark, the COPC writer stops on non-ASCII, and no path
    longer than Windows' 260."""
    full = os.path.abspath(path)
    return "#" in full or len(full) >= tool_paths.LONG or (full.lower().endswith(".copc.laz") and not full.isascii())


def _plain_names(stages, work, feedback=None):
    """The stages with plain names where PDAL needs them -> (stages, [(written there, belongs here)])."""
    out, moves = [], []
    for i, stage in enumerate(stages):
        name = stage if isinstance(stage, str) else stage.get("filename")
        if name:
            writes = not isinstance(stage, str) and stage.get("type", "").startswith("writers.")
            ext = ".copc.laz" if name.lower().endswith(".copc.laz") else os.path.splitext(name)[1]
            alias = os.path.join(work, f"file{i}{ext}")
            if writes and _pdal_cannot_write(name):
                moves.append((alias, name))
            elif not writes and len(os.path.abspath(name)) >= tool_paths.LONG and os.path.isfile(name):
                tool_paths.stage_in(name, work, f"file{i}{ext}", feedback)
            else:
                alias = None
            if alias:
                stage = alias if isinstance(stage, str) else dict(stage, filename=alias)
        out.append(stage)
    return out, moves


def run_pipeline(stages, feedback=None, metadata=False):
    """Run a PDAL pipeline (list of stages); returns its metadata when asked."""
    work = tool_paths.work_dir("biruni_pdal_")
    try:
        stages, moves = _plain_names(stages, work, feedback)
        path = os.path.join(work, "pipeline.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"pipeline": stages}, f)
        args = ["pipeline", path]
        meta = os.path.join(work, "metadata.json")
        if metadata:
            args += ["--metadata", meta]
        if run_pdal(args, feedback) is None:
            return None
        for made, wanted in moves:
            tool_paths.move(made, wanted)
        if metadata:
            with open(meta, encoding="utf-8") as f:
                return json.load(f)
        return {}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def summary(path, feedback=None):
    """Point count, bounds and coordinate system (WKT, '' when none) of a point cloud file."""
    work = None
    try:
        if len(os.path.abspath(path)) >= tool_paths.LONG and os.path.isfile(path):
            work = tool_paths.work_dir("biruni_pdal_")
            path = tool_paths.stage_in(path, work, "input" + os.path.splitext(path)[1], feedback)
        out = run_pdal(["info", "--summary", path], feedback)
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
    s = json.loads(out)["summary"]
    srs = s.get("srs") or {}
    return {"count": int(s.get("num_points", 0)), "bounds": s["bounds"], "wkt": srs.get("wkt") or "",
            "geographic": bool(srs.get("isgeographic"))}


def class_counts(path, feedback=None):
    """{classification code: number of points}."""
    meta = run_pipeline([path, {"type": "filters.stats", "dimensions": "Classification",
                                "count": "Classification"}], feedback, metadata=True)
    if meta is None:
        return {}
    stages = meta.get("stages", meta.get("metadata", {}))
    stats = stages.get("filters.stats", {})
    counts = {}
    for s in stats.get("statistic", []):
        if s.get("name") == "Classification":
            for item in s.get("counts", []):
                value, n = item.split("/")
                counts[int(float(value))] = int(n)
    return counts


def nice_step(value):
    """The smallest 'round' step ≥ value."""
    for s in NICE_STEPS:
        if s >= value:
            return s
    return NICE_STEPS[-1]


def auto_resolution(count, bounds):
    """Cell size from the mean point spacing: about two points per cell side, at least 10 cm."""
    area = max((bounds["maxx"] - bounds["minx"]) * (bounds["maxy"] - bounds["miny"]), 1e-9)
    spacing = math.sqrt(area / max(count, 1))
    return nice_step(max(2 * spacing, 0.1))


def grid(bounds, res):
    """Raster origin (lower left), width and height that cover the bounds on whole multiples of the cell size."""
    ox = math.floor(bounds["minx"] / res) * res
    oy = math.floor(bounds["miny"] / res) * res
    w = max(int(math.ceil((bounds["maxx"] - ox) / res)), 1)
    h = max(int(math.ceil((bounds["maxy"] - oy) / res)), 1)
    return {"origin_x": ox, "origin_y": oy, "width": w, "height": h}


def fill_gaps(path, max_distance=10):
    """Fill small empty cells of a raster from their neighbours (in place)."""
    from osgeo import gdal

    with gdal.ExceptionMgr(useExceptions=True):
        ds = gdal.Open(path, gdal.GA_Update)
        band = ds.GetRasterBand(1)
        gdal.FillNodata(band, None, max_distance, 0)
        band.FlushCache()
        ds = None


def raster_difference(top, bottom, out, floor=None):
    """out = top - bottom on the same grid; empty where either is empty."""
    from osgeo import gdal

    with gdal.ExceptionMgr(useExceptions=True):
        a = gdal.Open(top)
        b = gdal.Open(bottom)
        za = a.GetRasterBand(1).ReadAsArray().astype("float64")
        zb = b.GetRasterBand(1).ReadAsArray().astype("float64")
        na, nb = a.GetRasterBand(1).GetNoDataValue(), b.GetRasterBand(1).GetNoDataValue()
        diff = za - zb
        if floor is not None:
            diff[diff < floor] = floor
        empty = (za == na) | (zb == nb)
        diff[empty] = NODATA
        drv = gdal.GetDriverByName("GTiff")
        ds = drv.Create(out, a.RasterXSize, a.RasterYSize, 1, gdal.GDT_Float32, ["COMPRESS=DEFLATE", "TILED=YES"])
        ds.SetGeoTransform(a.GetGeoTransform())
        ds.SetProjection(a.GetProjection())
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(NODATA)
        band.WriteArray(diff)
        ds = None


def write_cut_fill_style(path, tolerance=0.0, vmin=None, vmax=None):
    """Save a default discrete cut / unchanged / fill legend (.qml) beside a difference GeoTIFF."""
    from qgis.core import (QgsColorRampShader, QgsMapLayer, QgsRasterLayer, QgsRasterShader,
                           QgsSingleBandPseudoColorRenderer)
    from qgis.PyQt.QtGui import QColor

    lyr = QgsRasterLayer(path, "cut_fill")
    if not lyr.isValid():
        return False
    tol = max(0.0, float(tolerance))
    eps = 1e-9
    tol_lo = -tol - eps
    tol_hi = tol if tol > 0 else eps
    peak = max(abs(vmin or 0.0), abs(vmax or 0.0))
    step = nice_step(peak / 2.0) if peak > max(tol * 2.5, 0.2) else 0.0
    if step > tol * 1.5 and step > 0:
        if tol > 0:
            entries = [
                (-step, "#B42318", tr("Deep cut (< -{s:g} m)").format(s=step)),
                (tol_lo, "#EF6C57", tr("Cut / below (-{s:g} to -{t:g} m)").format(s=step, t=tol)),
                (tol_hi, "#E5E7EB", tr("Unchanged (±{t:g} m)").format(t=tol)),
                (step, "#4CAF7D", tr("Fill / above (+{t:g} to +{s:g} m)").format(t=tol, s=step)),
                (float("inf"), "#1B6E4B", tr("Deep fill (> +{s:g} m)").format(s=step)),
            ]
        else:
            entries = [
                (-step, "#B42318", tr("Deep cut (< -{s:g} m)").format(s=step)),
                (tol_lo, "#EF6C57", tr("Cut / below (-{s:g} to 0 m)").format(s=step)),
                (tol_hi, "#E5E7EB", tr("Unchanged (0 m)")),
                (step, "#4CAF7D", tr("Fill / above (0 to +{s:g} m)").format(s=step)),
                (float("inf"), "#1B6E4B", tr("Deep fill (> +{s:g} m)").format(s=step)),
            ]
    else:
        if tol > 0:
            entries = [
                (tol_lo, "#D9483B", tr("Cut / below (< -{t:g} m)").format(t=tol)),
                (tol_hi, "#E5E7EB", tr("Unchanged (±{t:g} m)").format(t=tol)),
                (float("inf"), "#1E8E64", tr("Fill / above (> +{t:g} m)").format(t=tol)),
            ]
        else:
            entries = [
                (tol_lo, "#D9483B", tr("Cut / below (< 0 m)")),
                (tol_hi, "#E5E7EB", tr("Unchanged (0 m)")),
                (float("inf"), "#1E8E64", tr("Fill / above (> 0 m)")),
            ]
    ramp = QgsColorRampShader()
    ramp.setColorRampType(QgsColorRampShader.Type.Discrete)
    ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(v, QColor(c), lab) for v, c, lab in entries])
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(ramp)
    renderer = QgsSingleBandPseudoColorRenderer(lyr.dataProvider(), 1, shader)
    lyr.setRenderer(renderer)
    lyr.saveDefaultStyle(QgsMapLayer.StyleCategory.AllStyleCategories)
    return True


def cut_fill_stats(diff_path, tolerance=0.0):
    """Compute cut, fill and unchanged volumes and areas directly from a difference raster."""
    import numpy as np
    from osgeo import gdal

    tol = max(0.0, float(tolerance))
    with gdal.ExceptionMgr(useExceptions=True):
        ds = gdal.Open(diff_path)
        if ds is None:
            raise OSError(diff_path)
        gt = ds.GetGeoTransform()
        cell = abs(gt[1] * gt[5])
        band = ds.GetRasterBand(1)
        nodata = band.GetNoDataValue()
        arr = band.ReadAsArray().astype("float64")
        ds = None
    valid = np.isfinite(arr)
    if nodata is not None:
        valid &= (arr != nodata)
    above_m = valid & (arr > tol)
    below_m = valid & (arr < -tol)
    unchanged_m = valid & (arr >= -tol) & (arr <= tol)
    above_v = float(arr[above_m].sum() * cell)
    below_v = float((-arr[below_m]).sum() * cell)
    return {
        "above_m3": above_v,
        "below_m3": below_v,
        "net_m3": above_v - below_v,
        "above_area_m2": float(above_m.sum() * cell),
        "below_area_m2": float(below_m.sum() * cell),
        "unchanged_area_m2": float(unchanged_m.sum() * cell),
        "valid_cells": int(valid.sum()),
        "cell_area": cell,
    }


def _source_path(layer):
    """File path of a point cloud layer (COPC/LAS/LAZ/EPT)."""
    path = layer.source().split("|")[0]
    if path.startswith("ept://"):
        path = path[6:]
    return path


class GroundFromPoints(BiruniAlgorithm):
    ID = "lasground"
    NAME = "Ground surface (DTM) from LiDAR / drone points"
    GROUP = "Point clouds & drones"
    GROUP_ID = "pointcloud"
    HELP = ("Makes a terrain model from a point cloud (LiDAR or drone photogrammetry: LAS, LAZ or COPC) in one "
            "step. The ground points are found automatically (buildings, trees, cars and noise are left out) - or "
            "the ground class already in the file is used. Outputs the bare-earth terrain (DTM), the surface with "
            "buildings and trees (DSM), their heights above the ground (nDSM), a hillshade, contour lines and a "
            "classified copy of the points. The cell size can be left at 0 to choose it from the point density. "
            "Works in the coordinate system of the points, which should be projected (metres); a file without one "
            "can be given its system here. Runs on PDAL.")

    def flags(self):
        # Biruni is not a point cloud program: not offered anywhere, kept only for saved models that call it
        return (super().flags() | Qgis.ProcessingAlgorithmFlag.NoThreading
                | Qgis.ProcessingAlgorithmFlag.HideFromToolbox | Qgis.ProcessingAlgorithmFlag.HideFromModeler)

    INPUT, MODE, NOISE, RESOLUTION, CRS, INTERVAL = "INPUT", "MODE", "NOISE", "RESOLUTION", "CRS", "INTERVAL"
    DTM, DSM, NDSM, HILLSHADE, CONTOURS, CLASSIFIED = "DTM", "DSM", "NDSM", "HILLSHADE", "CONTOURS", "CLASSIFIED"
    MODES = ["Find the ground points (recommended)", "Use the ground class in the file (class 2)"]

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterPointCloudLayer(self.INPUT, tr("Point cloud (LAS, LAZ, COPC)")))
        self.addParameter(QgsProcessingParameterEnum(
            self.MODE, tr("Ground points"), [tr(m) for m in self.MODES], defaultValue=0))
        self.addParameter(QgsProcessingParameterBoolean(
            self.NOISE, tr("Remove noise (isolated points above or below the ground)"), defaultValue=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.RESOLUTION, tr("Cell size (m, 0 = from the point density)"),
            Qgis.ProcessingNumberParameterType.Double, 0.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterCrs(
            self.CRS, tr("Coordinate system, if the file has none"), optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.INTERVAL, tr("Contour interval (m, 0 = automatic)"),
            Qgis.ProcessingNumberParameterType.Double, 0.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterRasterDestination(self.DTM, tr("Terrain (DTM)")))
        self.addParameter(QgsProcessingParameterRasterDestination(
            self.DSM, tr("Surface with buildings and trees (DSM)"), optional=True, createByDefault=False))
        self.addParameter(QgsProcessingParameterRasterDestination(
            self.NDSM, tr("Heights above the ground (nDSM)"), optional=True, createByDefault=False))
        self.addParameter(QgsProcessingParameterRasterDestination(
            self.HILLSHADE, tr("Hillshade"), optional=True, createByDefault=True))
        self.addParameter(QgsProcessingParameterVectorDestination(
            self.CONTOURS, tr("Contour lines"), Qgis.ProcessingSourceType.VectorLine, optional=True,
            createByDefault=True))
        self.addParameter(QgsProcessingParameterPointCloudDestination(
            self.CLASSIFIED, tr("Classified points"), optional=True, createByDefault=False))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        # the classified cloud and the surface model of every run live in this folder (gigabytes on a drone
        # cloud): it goes when the run ends, however it ends
        work = tempfile.mkdtemp(prefix="biruni_ground_")
        try:
            return self._run(parameters, context, feedback, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _run(self, parameters, context, feedback, work):
        import processing

        layer = self.parameterAsPointCloudLayer(parameters, self.INPUT, context)
        if layer is None:
            raise QgsProcessingException(self.invalidPointCloudError(parameters, self.INPUT))
        src = _source_path(layer)
        if not os.path.exists(src):
            raise QgsProcessingException(tr("The point cloud file was not found: {p}").format(p=src))
        mode = self.parameterAsEnum(parameters, self.MODE, context)
        noise = self.parameterAsBool(parameters, self.NOISE, context)
        crs = self.parameterAsCrs(parameters, self.CRS, context)

        feedback.pushInfo(tr("Reading the point cloud…"))
        info = summary(src, feedback)
        if feedback.isCanceled():
            return {}
        count, bounds = info["count"], info["bounds"]
        if count == 0:
            raise QgsProcessingException(tr("The point cloud has no points."))
        low = src.lower()
        kind = ("readers.copc" if low.endswith(".copc.laz") else "readers.ept" if low.endswith(".json")
                else "readers.las")
        reader = {"type": kind, "filename": src}
        srs = ""
        if not info["wkt"]:
            if crs.isValid():
                srs = crs.authid() or crs.toWkt()
                reader["override_srs"] = srs
            else:
                feedback.pushWarning(tr("The points have no coordinate system: choose one in the tool, or the "
                                        "outputs will have none."))
        elif info["geographic"]:
            raise QgsProcessingException(tr("The points are in degrees. Reproject them to a projected system "
                                            "(metres) first, e.g. with 'Reproject point cloud'."))
        area = max((bounds["maxx"] - bounds["minx"]) * (bounds["maxy"] - bounds["miny"]), 1e-9)
        density = count / area
        res = self.parameterAsDouble(parameters, self.RESOLUTION, context) or auto_resolution(count, bounds)
        g = grid(bounds, res)
        feedback.pushInfo(tr("{n} points, {d:.1f} points per m², cell size {r} m, {w} × {h} cells.").format(
            n=f"{count:,}", d=density, r=res, w=g["width"], h=g["height"]))
        feedback.setProgress(5)

        # ---- classify ----------------------------------------------------------------------------
        classified = self.parameterAsOutputLayer(parameters, self.CLASSIFIED, context)
        cls_path = os.path.join(work, "classified.laz")
        stages = [reader]
        keep = mode == 1
        if keep:
            counts = class_counts(src, feedback)
            if not counts.get(2):
                feedback.pushWarning(tr("The file has no ground class (2): the ground points are found instead."))
                keep = False
        if not keep:
            stages.append({"type": "filters.assign", "value": "Classification = 1"})
        if noise:
            stages += [{"type": "filters.outlier", "method": "statistical", "mean_k": 8, "multiplier": 3.0},
                       {"type": "filters.elm"}]
        if not keep:
            stages.append({"type": "filters.smrf", "ignore": "Classification[7:7]"})
        stages.append({"type": "writers.las", "filename": cls_path, "compression": "laszip", "forward": "all",
                       "minor_version": 4})
        feedback.pushInfo(tr("Finding the ground points…") if not keep else tr("Using the ground class…"))
        if run_pipeline(stages, feedback) is None:
            return {}
        feedback.setProgress(40)
        counts = class_counts(cls_path, feedback)
        ground = counts.get(2, 0)
        noise_n = counts.get(7, 0)
        ground_pct = 100.0 * ground / max(count, 1)
        feedback.pushInfo(tr("{g:.1f}% of the points are ground, {n} noise points left out.").format(
            g=ground_pct, n=f"{noise_n:,}"))
        if ground < 3:
            raise QgsProcessingException(tr("No ground points were found."))

        # ---- terrain (DTM): triangulated ground, so the ground under buildings is bridged ----------
        dtm = self.parameterAsOutputLayer(parameters, self.DTM, context)
        ground_stages = [cls_path, {"type": "filters.range", "limits": "Classification[2:2]"}]
        if ground > 3_000_000:  # thin very dense ground before triangulating: cells hold enough points anyway
            ground_stages.append({"type": "filters.sample", "radius": res / 2})
        ground_stages += [{"type": "filters.delaunay"},
                          {"type": "filters.faceraster", "resolution": res, **g},
                          {"type": "writers.raster", "filename": dtm, "data_type": "float32",
                           "gdalopts": "COMPRESS=DEFLATE,TILED=YES"}]
        feedback.pushInfo(tr("Building the terrain model…"))
        if run_pipeline(ground_stages, feedback) is None:
            return {}
        feedback.setProgress(65)
        results = {self.DTM: dtm, "POINT_COUNT": count, "DENSITY": density, "GROUND_PERCENT": ground_pct,
                   "RESOLUTION": res}

        # ---- surface (DSM) and heights (nDSM) --------------------------------------------------------
        dsm = self.parameterAsOutputLayer(parameters, self.DSM, context)
        ndsm = self.parameterAsOutputLayer(parameters, self.NDSM, context)
        if dsm or ndsm:
            dsm_path = dsm or os.path.join(work, "dsm.tif")
            if run_pipeline([cls_path, {"type": "filters.range", "limits": "Classification![7:7]"},
                             {"type": "writers.gdal", "filename": dsm_path, "resolution": res, "output_type": "max",
                              "data_type": "float32", "window_size": 3, "nodata": NODATA,
                              "gdalopts": "COMPRESS=DEFLATE,TILED=YES", **g}], feedback) is None:
                return {}
            fill_gaps(dsm_path)
            if dsm:
                results[self.DSM] = dsm
            if ndsm:
                raster_difference(dsm_path, dtm, ndsm, floor=0.0)
                results[self.NDSM] = ndsm
        feedback.setProgress(80)

        hillshade = self.parameterAsOutputLayer(parameters, self.HILLSHADE, context)
        if hillshade:
            processing.run("native:hillshade", {"INPUT": dtm, "Z_FACTOR": 1, "AZIMUTH": 315, "V_ANGLE": 45,
                                                "OUTPUT": hillshade},
                           context=context, feedback=feedback, is_child_algorithm=True)
            results[self.HILLSHADE] = hillshade

        contours = self.parameterAsOutputLayer(parameters, self.CONTOURS, context)
        if contours:
            interval = self.parameterAsDouble(parameters, self.INTERVAL, context)
            if not interval:
                interval = nice_step(max(bounds["maxz"] - bounds["minz"], 0.1) / 25)
            feedback.pushInfo(tr("Contours every {i} m.").format(i=interval))
            out = processing.run("gdal:contour", {"INPUT": dtm, "BAND": 1, "INTERVAL": interval,
                                                  "FIELD_NAME": "elev", "OUTPUT": contours},
                                 context=context, feedback=feedback, is_child_algorithm=True)
            results[self.CONTOURS] = out["OUTPUT"]
            results["CONTOUR_INTERVAL"] = interval

        if classified:
            if classified.lower().endswith(".copc.laz"):
                if run_pipeline([cls_path, {"type": "writers.copc", "filename": classified}], feedback) is None:
                    return {}
            elif classified.lower().endswith(".laz"):
                shutil.copyfile(cls_path, classified)
            else:
                if run_pipeline([cls_path, {"type": "writers.las", "filename": classified, "forward": "all",
                                            "minor_version": 4}], feedback) is None:
                    return {}
            results[self.CLASSIFIED] = classified
        feedback.setProgress(100)
        return results


class ElevationProfile(BiruniAlgorithm):
    ID = "lasprofile"
    NAME = "Elevation profile along lines"
    GROUP = "Raster & terrain"
    GROUP_ID = "raster"
    HELP = ("Samples an elevation raster (DTM, DSM or any DEM) along lines - roads, canals, cross-sections - "
            "every given distance. Outputs points with the distance from the start of the line and the elevation, "
            "an optional CSV table for Excel, and an optional profile chart saved as PNG or PDF. Use 'selected "
            "features only' for one section.")

    INPUT, LINES, STEP, OUTPUT, CSV, CHART, TITLE = "INPUT", "LINES", "STEP", "OUTPUT", "CSV", "CHART", "TITLE"

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterRasterLayer(self.INPUT, tr("Elevation (DEM / DTM / DSM)")))
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.LINES, tr("Lines"), [Qgis.ProcessingSourceType.VectorLine]))
        self.addParameter(QgsProcessingParameterNumber(
            self.STEP, tr("Every (m, 0 = one cell)"), Qgis.ProcessingNumberParameterType.Double, 0.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT, tr("Profile points"), Qgis.ProcessingSourceType.VectorPoint))
        self.addParameter(QgsProcessingParameterFileDestination(
            self.CSV, tr("Profile table (CSV for Excel)"), "CSV (*.csv)", optional=True, createByDefault=False))
        self.addParameter(QgsProcessingParameterFileDestination(
            self.CHART, tr("Profile chart (PNG or PDF)"), "PNG (*.png);;PDF (*.pdf)", optional=True,
            createByDefault=False))
        self.addParameter(QgsProcessingParameterString(
            self.TITLE, tr("Chart title (optional)"), defaultValue="", optional=True))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        dem = self.parameterAsRasterLayer(parameters, self.INPUT, context)
        if dem is None:
            raise QgsProcessingException(self.invalidRasterError(parameters, self.INPUT))
        lines = self.parameterAsSource(parameters, self.LINES, context)
        if lines is None:
            raise QgsProcessingException(self.invalidSourceError(parameters, self.LINES))
        if row_count.is_empty(lines):
            raise QgsProcessingException(tr("The lines layer has no features."))
        rcrs = dem.crs()
        # the raster's own grid where it is true to scale (feet converted); degrees and Web Mercator go to UTM
        if metres.grid_unit(rcrs, dem.extent(), context, metres.DRAWING) is not None:
            work_crs = rcrs
        else:
            work_crs = metres.work_crs(rcrs, dem.extent(), "length", context)
        to_work = QgsCoordinateTransform(lines.sourceCrs(), work_crs, context.transformContext())
        to_dem = QgsCoordinateTransform(work_crs, rcrs, context.transformContext())
        # the lines are measured in the units of the working system (feet for a DEM in feet): the step and the
        # distances written are in metres, so they are converted from and to those units
        per_metre = QgsUnitTypes.fromUnitToUnitFactor(Qgis.DistanceUnit.Meters, work_crs.mapUnits()) or 1.0
        step = self.parameterAsDouble(parameters, self.STEP, context)
        if step:
            step *= per_metre
        else:
            step = dem.rasterUnitsPerPixelX()
            if work_crs != rcrs:
                da = QgsDistanceArea()
                da.setSourceCrs(rcrs, context.transformContext())
                da.setEllipsoid("EPSG:7030")
                c = dem.extent().center()
                step = da.measureLine(QgsPointXY(c.x(), c.y()), QgsPointXY(c.x() + step, c.y())) * per_metre
        # heights are written in metres, whatever the raster holds them in
        from osgeo import gdal

        ds = gdal.Open(dem.source())
        height = vertical_factor(ds.GetRasterBand(1), horizontal_factor(dem))[0] if ds is not None else 1.0
        ds = None
        if height != 1.0:
            feedback.pushInfo(tr("Heights in feet are converted to metres."))
        fields = QgsFields()
        for name, typ in (("line_id", QMetaType.Type.LongLong), ("distance", QMetaType.Type.Double),
                          ("elevation", QMetaType.Type.Double)):
            fields.append(QgsField(name, typ))
        sink, sid = self.parameterAsSink(parameters, self.OUTPUT, context, fields, Qgis.WkbType.Point, rcrs)
        provider = dem.dataProvider()
        label_field = next((fld.name() for fld in lines.fields() if fld.type() == QMetaType.Type.QString), None)
        line_names = {}
        rows = []
        stats = {"min": None, "max": None, "length": 0.0}
        total = lines.featureCount() or 1
        for n, f in enumerate(lines.getFeatures()):
            if feedback.isCanceled():
                return {}
            geom = QgsGeometry(f.geometry())
            if geom.isEmpty():
                continue
            if label_field and f[label_field] not in (None, ""):
                line_names[f.id()] = str(f[label_field])
            geom.transform(to_work)
            parts = geom.asGeometryCollection() if geom.isMultipart() else [geom]
            offset = 0.0
            for part in parts:
                length = part.length()
                d = 0.0
                while True:
                    if len(rows) % 2000 == 0 and feedback.isCanceled():
                        return {}
                    p = part.interpolate(min(d, length)).asPoint()
                    pd = QgsPointXY(to_dem.transform(p))
                    value, ok = provider.sample(pd, 1)
                    elev = float(value) * height if ok and value == value else None
                    feat = QgsFeature(fields)
                    feat.setGeometry(QgsGeometry.fromPointXY(pd))
                    along = (offset + min(d, length)) / per_metre
                    feat.setAttributes([f.id(), round(along, 3), elev])
                    sink.addFeature(feat, QgsFeatureSink.Flag.FastInsert)
                    rows.append((f.id(), along, elev))
                    if elev is not None:
                        stats["min"] = elev if stats["min"] is None else min(stats["min"], elev)
                        stats["max"] = elev if stats["max"] is None else max(stats["max"], elev)
                    if d >= length:
                        break
                    d += step
                offset += length
            stats["length"] += offset / per_metre
            feedback.setProgress(100 * (n + 1) / total)
        if not rows:
            raise QgsProcessingException(tr("The lines layer has no valid line geometry."))
        csv = self.parameterAsFileOutput(parameters, self.CSV, context)
        chart = self.parameterAsFileOutput(parameters, self.CHART, context)
        title = (self.parameterAsString(parameters, self.TITLE, context) or "").strip()
        results = {self.OUTPUT: sid, "POINT_COUNT": len(rows), "MIN_ELEVATION": stats["min"],
                   "MAX_ELEVATION": stats["max"], "LENGTH": stats["length"]}
        if csv:
            import csv as csvmod

            with open(csv, "w", newline="", encoding="utf-8-sig") as fh:
                w = csvmod.writer(fh)
                w.writerow(["line_id", "distance_m", "elevation_m"])
                for lid, dist, elev in rows:
                    w.writerow([lid, f"{dist:.3f}", "" if elev is None else f"{elev:.3f}"])
            results[self.CSV] = csv
        if chart:
            if stats["min"] is None:
                raise QgsProcessingException(tr("No valid elevation values were found along the lines to plot."))
            from .. import profile_chart as pchart

            chart_title = title or dem.name()
            if chart.lower().endswith(".pdf"):
                pchart.save_profile_pdf(chart, rows, title=chart_title, names=line_names)
            else:
                pchart.save_profile_png(chart, rows, title=chart_title, names=line_names)
            results[self.CHART] = chart
        if stats["min"] is not None:
            feedback.pushInfo(tr("{n} points along {l:.1f} m, elevation {a:.2f} to {b:.2f} m.").format(
                n=len(rows), l=stats["length"], a=stats["min"], b=stats["max"]))
        else:
            feedback.pushWarning(tr("None of the sample points fell on valid elevation cells."))
        return results


class StockpileVolume(BiruniAlgorithm):
    ID = "lasvolume"
    NAME = "Stockpile and cut / fill volume"
    GROUP = "Raster & terrain"
    GROUP_ID = "raster"
    HELP = ("Measures the cut and fill volume between an elevation raster (DEM, DSM or DTM) and a base inside each "
            "polygon - or directly between two elevation surfaces across their overlap. The base can be the lowest "
            "point on the polygon's edge, the mean of its edge, a fixed level or another surface (for example a "
            "before-works survey). Optionally sets an unchanged tolerance (± m) and writes a styled cut / fill "
            "difference map (GeoTIFF with legend) whose cell volumes match the reported volumes. The surface must "
            "be in a projected system (metres).")

    INPUT, POLYGONS, BASE, LEVEL, BASE_SURFACE, OUTPUT = "INPUT", "POLYGONS", "BASE", "LEVEL", "BASE_SURFACE", "OUTPUT"
    SIGMA_Z, REPORT, TOLERANCE, DIFF_RASTER = "SIGMA_Z", "REPORT", "TOLERANCE", "DIFF_RASTER"
    BASES = ["Lowest point of the edge", "Mean of the edge", "A fixed level", "Another surface"]

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterRasterLayer(self.INPUT, tr("Surface (DEM / DSM / DTM)")))
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.POLYGONS, tr("Areas (polygons, optional when comparing two surfaces)"),
            [Qgis.ProcessingSourceType.VectorPolygon], optional=True))
        self.addParameter(QgsProcessingParameterEnum(
            self.BASE, tr("Base"), [tr(b) for b in self.BASES], defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber(
            self.LEVEL, tr("Fixed level (m)"), Qgis.ProcessingNumberParameterType.Double, 0.0))
        self.addParameter(QgsProcessingParameterRasterLayer(
            self.BASE_SURFACE, tr("Base surface (before the works)"), optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.TOLERANCE, tr("Unchanged tolerance (m, ± value treated as unchanged)"),
            Qgis.ProcessingNumberParameterType.Double, 0.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.SIGMA_Z, tr("Vertical accuracy of the surface (m, one standard deviation)"),
            Qgis.ProcessingNumberParameterType.Double, 0.05, minValue=0.0))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT, tr("Volumes"), Qgis.ProcessingSourceType.VectorPolygon))
        self.addParameter(QgsProcessingParameterRasterDestination(
            self.DIFF_RASTER, tr("Cut / fill difference map (GeoTIFF)"), optional=True, createByDefault=False))
        self.addParameter(QgsProcessingParameterFileDestination(
            self.REPORT, tr("Volume report"), tr("Excel workbook") + " (*.xlsx);;PDF (*.pdf)", optional=True,
            createByDefault=False))

    @staticmethod
    def uncertainty_parts(area, perimeter, cell_side, sigma_z, mean_thickness):
        """(vertical, edge) one-sigma parts of the volume uncertainty (m³): the surface's vertical error over the
        whole area (fully correlated inside the area, so conservative) and the edge error of cells half in, half
        out of the polygon."""
        return sigma_z * area, perimeter * cell_side * abs(mean_thickness) / 4.0

    @staticmethod
    def uncertainty(area, perimeter, cell_side, sigma_z, mean_thickness):
        """One-sigma volume uncertainty (m³) of one area: the two parts of uncertainty_parts combined."""
        return math.hypot(*StockpileVolume.uncertainty_parts(area, perimeter, cell_side, sigma_z, mean_thickness))

    @staticmethod
    def _window(ds, rect):
        """Pixel window (xoff, yoff, w, h) of a rectangle in a north-up raster, clipped to the raster."""
        gt = ds.GetGeoTransform()
        x0 = int(math.floor((rect.xMinimum() - gt[0]) / gt[1]))
        x1 = int(math.ceil((rect.xMaximum() - gt[0]) / gt[1]))
        y0 = int(math.floor((rect.yMaximum() - gt[3]) / gt[5]))
        y1 = int(math.ceil((rect.yMinimum() - gt[3]) / gt[5]))
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, ds.RasterXSize), min(y1, ds.RasterYSize)
        return x0, y0, x1 - x0, y1 - y0

    @staticmethod
    def _mask(geom, gt, xoff, yoff, w, h, wkt):
        """Cells (by centre) inside the polygon."""
        from osgeo import gdal, ogr, osr

        drv = gdal.GetDriverByName("MEM")
        ds = drv.Create("", w, h, 1, gdal.GDT_Byte)
        ds.SetGeoTransform((gt[0] + xoff * gt[1], gt[1], 0, gt[3] + yoff * gt[5], 0, gt[5]))
        srs = osr.SpatialReference()
        if wkt:
            srs.ImportFromWkt(wkt)
        mem = (ogr.GetDriverByName("MEM") or ogr.GetDriverByName("Memory")).CreateDataSource("")
        lyr = mem.CreateLayer("p", srs if wkt else None, ogr.wkbMultiPolygon)
        feat = ogr.Feature(lyr.GetLayerDefn())
        feat.SetGeometry(ogr.CreateGeometryFromWkb(bytes(geom.asWkb())))
        lyr.CreateFeature(feat)
        gdal.RasterizeLayer(ds, [1], lyr, burn_values=[1])
        return ds.GetRasterBand(1).ReadAsArray().astype(bool)

    @staticmethod
    def _create_diff_raster(path, w, h, gt, xoff, yoff, wkt):
        """An empty Float32 difference GeoTIFF of w x h cells (written strip by strip; the caller closes it, then writes the legend)."""
        from osgeo import gdal

        drv = gdal.GetDriverByName("GTiff")
        out_ds = drv.Create(path, w, h, 1, gdal.GDT_Float32, ["COMPRESS=DEFLATE", "TILED=YES"])
        if out_ds is None:
            raise QgsProcessingException(tr("Could not write the cut / fill map: {p}").format(p=path))
        out_ds.SetGeoTransform((gt[0] + xoff * gt[1], gt[1], 0, gt[3] + yoff * gt[5], 0, gt[5]))
        if wkt:
            out_ds.SetProjection(wkt)
        out_ds.GetRasterBand(1).SetNoDataValue(NODATA)
        return out_ds

    @staticmethod
    def _write_diff_raster(path, arr, gt, xoff, yoff, wkt, tolerance):
        """Write Float32 difference GeoTIFF and its cut / unchanged / fill default legend."""
        h, w = arr.shape
        out_ds = StockpileVolume._create_diff_raster(path, w, h, gt, xoff, yoff, wkt)
        out_ds.GetRasterBand(1).WriteArray(arr.astype("float32"))
        out_ds = None
        valid = arr != NODATA
        vmin = float(arr[valid].min()) if valid.any() else 0.0
        vmax = float(arr[valid].max()) if valid.any() else 0.0
        write_cut_fill_style(path, tolerance=tolerance, vmin=vmin, vmax=vmax)

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        import numpy as np
        from osgeo import gdal

        with gdal.ExceptionMgr(useExceptions=True):
            return self._process(parameters, context, feedback, np, gdal)

    def _process(self, parameters, context, feedback, np, gdal):
        surf = self.parameterAsRasterLayer(parameters, self.INPUT, context)
        if surf is None:
            raise QgsProcessingException(self.invalidRasterError(parameters, self.INPUT))
        if surf.crs().isGeographic():
            raise QgsProcessingException(tr("The surface is in degrees: reproject it to a projected system "
                                            "(metres) first."))
        base = self.parameterAsEnum(parameters, self.BASE, context)
        level = self.parameterAsDouble(parameters, self.LEVEL, context)
        base_layer = self.parameterAsRasterLayer(parameters, self.BASE_SURFACE, context)
        if base == 3 and base_layer is None:
            raise QgsProcessingException(tr("Choose the base surface."))
        polys = self.parameterAsSource(parameters, self.POLYGONS, context)
        if polys is None and base != 3:
            raise QgsProcessingException(tr("Choose the areas (polygons) layer."))
        if polys is not None and row_count.is_empty(polys):
            raise QgsProcessingException(tr("The polygons layer has no features."))

        tol = max(0.0, float(self.parameterAsDouble(parameters, self.TOLERANCE, context)))
        diff_path = self.parameterAsOutputLayer(parameters, self.DIFF_RASTER, context)

        ds = gdal.Open(surf.source())
        if ds is None:
            raise QgsProcessingException(tr("The surface could not be read."))
        gt = ds.GetGeoTransform()
        if gt[2] or gt[4]:
            raise QgsProcessingException(tr("Rotated rasters are not supported: warp the surface first."))
        band = ds.GetRasterBand(1)
        nodata = band.GetNoDataValue()
        hf = horizontal_factor(surf)                    # metres per map unit: the areas and volumes are in metres
        vf, vf_said = vertical_factor(band, hf)         # metres per height unit
        vfb = vf
        if base_layer is not None and base == 3:
            try:
                bds = gdal.Open(base_layer.source())
                vfb = vertical_factor(bds.GetRasterBand(1), horizontal_factor(base_layer))[0]
            finally:
                bds = None
        cell = abs(gt[1] * gt[5]) * hf * hf             # m²
        # a Web Mercator cell is smaller on the ground than on the grid: take its ground size
        scale = metres.point_scale(surf.crs(), surf.extent(), context)
        if scale is not None and abs(scale - 1.0) > metres.TOLERANCE:
            cell /= scale * scale
            feedback.pushWarning(tr("{c} is not true to scale here: areas and volumes are taken at the ground size "
                                    "of the cells.").format(c=surf.crs().authid() or surf.crs().description()))
        wkt = ds.GetProjection()
        sigma_z = self.parameterAsDouble(parameters, self.SIGMA_Z, context)
        cell_side = math.sqrt(cell)
        if hf != 1.0:
            feedback.pushInfo(tr("The surface is in {u}: areas and volumes are converted to metres "
                                 "(1 {u} = {f:.7g} m).").format(u=QgsUnitTypes.toString(surf.crs().mapUnits()), f=hf))
        if vf != 1.0:
            if vf_said:
                feedback.pushInfo(tr("The heights of the surface are in {u} (as the file says): they are "
                                     "converted to metres.").format(u=band.GetUnitType()))
            else:
                feedback.pushWarning(tr("The file does not say the unit of its heights: they are taken in the unit "
                                        "of its map, {u}, and converted to metres. If they are in metres, set the "
                                        "unit of the raster band to metre first.").format(
                    u=QgsUnitTypes.toString(surf.crs().mapUnits())))

        names = [("area_m2", QMetaType.Type.Double), ("base_level", QMetaType.Type.Double),
                 ("above_m3", QMetaType.Type.Double), ("below_m3", QMetaType.Type.Double),
                 ("net_m3", QMetaType.Type.Double), ("surface_min", QMetaType.Type.Double),
                 ("surface_max", QMetaType.Type.Double), ("covered_pct", QMetaType.Type.Double),
                 ("uncert_m3", QMetaType.Type.Double), ("uncert95_m3", QMetaType.Type.Double)]

        if polys is None:
            # Two-surface cut/fill directly over their common overlap
            base_ext = base_layer.extent()
            if base_layer.crs() != surf.crs():
                to_surf = QgsCoordinateTransform(base_layer.crs(), surf.crs(), context.transformContext())
                base_ext = to_surf.transformBoundingBox(base_ext)
            overlap = surf.extent().intersect(base_ext)
            if overlap.isEmpty():
                raise QgsProcessingException(tr("The two elevation surfaces do not overlap."))
            xoff, yoff, w, h = self._window(ds, overlap)
            if w <= 0 or h <= 0:
                raise QgsProcessingException(tr("The two elevation surfaces do not overlap."))
            # strip by strip: two big surfaces never sit in memory whole (float64 copies of both, the difference...)
            strip = max(1, min(h, STRIP_CELLS // max(w, 1)))
            n_valid = n_above = n_below = n_unch = 0
            s_above = s_below = s_base = s_abs = 0.0
            zmin, zmax = math.inf, -math.inf
            dmin, dmax = math.inf, -math.inf
            out_ds = self._create_diff_raster(diff_path, w, h, gt, xoff, yoff, wkt) if diff_path else None
            try:
                for r0 in range(0, h, strip):
                    if feedback.isCanceled():
                        return {}
                    rows = min(strip, h - r0)
                    z = band.ReadAsArray(xoff, yoff + r0, w, rows).astype("float64")
                    bz = self._resample(base_layer.source(), gt, xoff, yoff + r0, w, rows, wkt)
                    valid = (z != nodata) & np.isfinite(z) if nodata is not None else np.isfinite(z)
                    valid &= np.isfinite(bz)
                    if vf != 1.0:
                        z *= vf
                    if vfb != 1.0:
                        bz *= vfb
                    if valid.any():
                        raw_diff = np.where(valid, z - bz, NODATA)
                        above_m = valid & (raw_diff > tol)
                        below_m = valid & (raw_diff < -tol)
                        unchanged_m = valid & (raw_diff >= -tol) & (raw_diff <= tol)
                        s_above += float(raw_diff[above_m].sum())
                        s_below += float((-raw_diff[below_m]).sum())
                        n_above += int(above_m.sum())
                        n_below += int(below_m.sum())
                        n_unch += int(unchanged_m.sum())
                        n_valid += int(valid.sum())
                        s_base += float(bz[valid].sum())
                        dv = raw_diff[valid]
                        s_abs += float(np.abs(dv).sum())
                        dmin, dmax = min(dmin, float(dv.min())), max(dmax, float(dv.max()))
                        zv = z[valid]
                        zmin, zmax = min(zmin, float(zv.min())), max(zmax, float(zv.max()))
                    else:
                        raw_diff = np.full(z.shape, NODATA)
                    if out_ds is not None:
                        out_ds.GetRasterBand(1).WriteArray(raw_diff.astype("float32"), 0, r0)
                    feedback.setProgress(90.0 * (r0 + rows) / h)
                    z = bz = valid = raw_diff = None
                if out_ds is not None:
                    out_ds.FlushCache()
            finally:
                out_ds = None
            if n_valid == 0:
                if diff_path and os.path.exists(diff_path):
                    os.remove(diff_path)
                raise QgsProcessingException(tr("No overlapping valid elevation cells were found between the two surfaces."))
            above = s_above * cell
            below = s_below * cell
            above_area = float(n_above * cell)
            below_area = float(n_below * cell)
            unchanged_area = float(n_unch * cell)
            area = float(n_valid * cell)
            base_value = s_base / n_valid
            thickness = s_abs / n_valid
            ov_geom = QgsGeometry.fromRect(overlap)
            sigma_v, sigma_e = self.uncertainty_parts(area, ov_geom.constGet().perimeter() * hf, cell_side,
                                                      sigma_z, thickness)
            sigma = math.hypot(sigma_v, sigma_e)
            valid_sum = n_valid
            fields = QgsFields()
            fields.append(QgsField("name", QMetaType.Type.QString))
            for n, t in names:
                fields.append(QgsField(n, t))
            sink, sid = self.parameterAsSink(parameters, self.OUTPUT, context, fields,
                                             Qgis.WkbType.MultiPolygon, surf.crs())
            out = QgsFeature(fields)
            out.setGeometry(ov_geom)
            out.setAttributes([tr("Overlap"), round(area, 3), round(base_value, 3), round(above, 3), round(below, 3),
                               round(above - below, 3), round(zmin, 3), round(zmax, 3),
                               round(100.0 * valid_sum / max(w * h, 1), 1), round(sigma, 3), round(1.96 * sigma, 3)])
            sink.addFeature(out, QgsFeatureSink.Flag.FastInsert)
            report_rows = [{
                "name": tr("Overlap"), "area": area, "base": base_value, "above": above, "below": below,
                "net": above - below, "sigma": sigma, "sigma95": 1.96 * sigma,
                "sigma_v": sigma_v, "sigma_e": sigma_e, "covered": 100.0 * valid_sum / max(w * h, 1)}]
            if diff_path:
                write_cut_fill_style(diff_path, tolerance=tol, vmin=dmin, vmax=dmax)
            feedback.pushInfo(tr("Above the base: {a:,.2f} m³ · below: {b:,.2f} m³ · net: {n:,.2f} m³.").format(
                a=above, b=below, n=above - below))
            results = {self.OUTPUT: sid, "ABOVE_M3": above, "BELOW_M3": below, "NET_M3": above - below,
                       "ABOVE_AREA_M2": above_area, "BELOW_AREA_M2": below_area,
                       "UNCHANGED_AREA_M2": unchanged_area, "TOLERANCE": tol}
            if diff_path:
                results[self.DIFF_RASTER] = diff_path
            report = self.parameterAsFileOutput(parameters, self.REPORT, context)
            if report:
                meta = {"surface": surf.name(), "base": tr(self.BASES[base]),
                        "cell": cell_side, "sigma_z": sigma_z, "crs": surf.crs().authid()}
                if report.lower().endswith(".pdf"):
                    write_volume_pdf(report, report_rows, meta)
                else:
                    write_volume_xlsx(report, report_rows, meta)
                results[self.REPORT] = report
            feedback.setProgress(100)
            return results

        to_r = QgsCoordinateTransform(polys.sourceCrs(), surf.crs(), context.transformContext())
        fields = QgsFields(polys.fields())
        report_rows = []
        label_field = next((fld.name() for fld in polys.fields() if fld.type() == QMetaType.Type.QString), None)
        for n, t in names:
            if fields.indexOf(n) >= 0:
                n = "v_" + n
            fields.append(QgsField(n, t))
        sink, sid = self.parameterAsSink(parameters, self.OUTPUT, context, fields,
                                         QgsWkbTypes.multiType(polys.wkbType()), polys.sourceCrs())

        feats = list(polys.getFeatures())
        diff_grid = None
        gx0 = gy0 = gw = gh = 0
        if diff_path:
            union_rect = QgsRectangle()
            for f in feats:
                g = QgsGeometry(f.geometry())
                if not g.isEmpty():
                    g.transform(to_r)
                    union_rect.combineExtentWith(g.boundingBox())
            if not union_rect.isEmpty():
                gx0, gy0, gw, gh = self._window(ds, union_rect)
                if gw > 0 and gh > 0:
                    diff_grid = np.full((gh, gw), NODATA, dtype="float64")

        totals = {"above": 0.0, "below": 0.0, "above_area": 0.0, "below_area": 0.0, "unchanged_area": 0.0}
        total = len(feats) or 1
        any_valid = False
        raster_rect = QgsGeometry.fromRect(surf.extent())
        raster_box = surf.extent()
        reaching_out = []
        for i, f in enumerate(feats):
            if feedback.isCanceled():
                return {}
            geom = QgsGeometry(f.geometry())
            if geom.isEmpty():
                continue
            geom.transform(to_r)
            xoff, yoff, w, h = self._window(ds, geom.boundingBox())
            vals = [None] * len(names)
            if w > 0 and h > 0:
                z = band.ReadAsArray(xoff, yoff, w, h).astype("float64")
                inside = self._mask(geom, gt, xoff, yoff, w, h, wkt)
                valid = inside & (z != nodata) & np.isfinite(z) if nodata is not None else inside & np.isfinite(z)
                if vf != 1.0:
                    z *= vf
                n_in = int(inside.sum())
                # cells the polygon has outside the raster count as missing, not as absent from the polygon
                n_all = n_in
                if not raster_box.contains(geom.boundingBox()):
                    outside = geom.difference(raster_rect)
                    if not outside.isNull() and not outside.isEmpty():
                        n_all += outside.area() / abs(gt[1] * gt[5])
                if n_all > n_in + 0.5:
                    reaching_out.append(100.0 * (n_all - n_in) / n_all)
                if base == 3:
                    bz = self._resample(base_layer.source(), gt, xoff, yoff, w, h, wkt)
                    valid &= np.isfinite(bz)
                    if vfb != 1.0:
                        bz *= vfb
                    ref = bz
                    base_value = float(np.nanmean(np.where(valid, bz, np.nan))) if valid.any() else None
                elif base == 2:
                    ref = base_value = level
                else:
                    edge = self._edge_values(geom, surf, max(abs(gt[1]), abs(gt[5])))
                    if vf != 1.0:
                        edge = [v * vf for v in edge]
                    base_value = (min(edge) if base == 0 else sum(edge) / len(edge)) if edge else None
                    ref = base_value
                if base_value is not None and valid.any():
                    any_valid = True
                    diff = np.where(valid, z - ref, 0.0)
                    above_m = valid & (diff > tol)
                    below_m = valid & (diff < -tol)
                    unchanged_m = valid & (diff >= -tol) & (diff <= tol)
                    above = float(diff[above_m].sum() * cell)
                    below = float((-diff[below_m]).sum() * cell)
                    totals["above"] += above
                    totals["below"] += below
                    totals["above_area"] += float(above_m.sum() * cell)
                    totals["below_area"] += float(below_m.sum() * cell)
                    totals["unchanged_area"] += float(unchanged_m.sum() * cell)
                    if diff_grid is not None:
                        sub = diff_grid[yoff - gy0:yoff - gy0 + h, xoff - gx0:xoff - gx0 + w]
                        sub[valid] = diff[valid]
                    zv = z[valid]
                    area = n_in * cell
                    thickness = float(np.abs(diff[valid]).mean())
                    sigma_v, sigma_e = self.uncertainty_parts(area, geom.constGet().perimeter() * hf, cell_side,
                                                              sigma_z, thickness)
                    sigma = math.hypot(sigma_v, sigma_e)
                    vals = [round(area, 3), round(base_value, 3), round(above, 3), round(below, 3),
                            round(above - below, 3), round(float(zv.min()), 3), round(float(zv.max()), 3),
                            round(100.0 * valid.sum() / max(n_all, 1), 1), round(sigma, 3), round(1.96 * sigma, 3)]
                    report_rows.append({
                        "name": str(f[label_field]) if label_field and f[label_field] not in (None, "") else
                        str(f.id()), "area": area, "base": base_value, "above": above, "below": below,
                        "net": above - below, "sigma": sigma, "sigma95": 1.96 * sigma,
                        "sigma_v": sigma_v, "sigma_e": sigma_e,
                        "covered": 100.0 * valid.sum() / max(n_all, 1)})
            out = QgsFeature(fields)
            out.setGeometry(f.geometry())
            out.setAttributes(list(f.attributes()) + vals)
            sink.addFeature(out, QgsFeatureSink.Flag.FastInsert)
            feedback.setProgress(100 * (i + 1) / total)
        if not any_valid:
            raise QgsProcessingException(tr("None of the polygons overlapped valid elevation cells."))
        if reaching_out:
            feedback.pushWarning(tr("Polygons reaching outside the surface: {n} (up to {p:.0f}% of one polygon). Only "
                                    "the part over the surface is measured; the covered % column says how much of "
                                    "each polygon was measured.").format(n=len(reaching_out), p=max(reaching_out)))
        if diff_path and diff_grid is not None:
            self._write_diff_raster(diff_path, diff_grid, gt, gx0, gy0, wkt, tol)
        feedback.pushInfo(tr("Above the base: {a:,.2f} m³ · below: {b:,.2f} m³ · net: {n:,.2f} m³.").format(
            a=totals["above"], b=totals["below"], n=totals["above"] - totals["below"]))
        results = {self.OUTPUT: sid, "ABOVE_M3": totals["above"], "BELOW_M3": totals["below"],
                   "NET_M3": totals["above"] - totals["below"],
                   "ABOVE_AREA_M2": totals["above_area"], "BELOW_AREA_M2": totals["below_area"],
                   "UNCHANGED_AREA_M2": totals["unchanged_area"], "TOLERANCE": tol}
        if diff_path and diff_grid is not None:
            results[self.DIFF_RASTER] = diff_path
        report = self.parameterAsFileOutput(parameters, self.REPORT, context)
        if report:
            meta = {"surface": surf.name(), "base": tr(self.BASES[base]) + (f" ({level:g} m)" if base == 2 else ""),
                    "cell": cell_side, "sigma_z": sigma_z, "crs": surf.crs().authid()}
            if report.lower().endswith(".pdf"):
                write_volume_pdf(report, report_rows, meta)
            else:
                write_volume_xlsx(report, report_rows, meta)
            results[self.REPORT] = report
        return results

    @staticmethod
    def _edge_values(geom, layer, step):
        """Surface values along the outer edge of the polygon, every cell."""
        provider = layer.dataProvider()
        values = []
        for part in (geom.asGeometryCollection() if geom.isMultipart() else [geom]):
            ring = QgsGeometry.fromPolylineXY(part.asPolygon()[0]) if part.asPolygon() else None
            if ring is None:
                continue
            length = ring.length()
            d = 0.0
            while d < length:
                p = ring.interpolate(d).asPoint()
                v, ok = provider.sample(QgsPointXY(p), 1)
                if ok and v == v:
                    values.append(float(v))
                d += step
        return values

    @staticmethod
    def _resample(path, gt, xoff, yoff, w, h, wkt):
        """Another raster on the window grid of the surface (bilinear), NaN where empty."""
        import numpy as np
        from osgeo import gdal

        x0 = gt[0] + xoff * gt[1]
        y0 = gt[3] + yoff * gt[5]
        x1 = x0 + w * gt[1]
        y1 = y0 + h * gt[5]
        out = gdal.Warp("", path, format="MEM", outputBounds=(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)),
                        width=w, height=h, dstSRS=wkt or None, resampleAlg="bilinear", dstNodata=NODATA)
        a = out.GetRasterBand(1).ReadAsArray().astype("float64")
        a[a == NODATA] = np.nan
        return a


# ---- volume report -------------------------------------------------------------------

def _report_headers():
    return [tr("Area name"), tr("Area (m²)"), tr("Base level (m)"), tr("Above the base / fill (m³)"),
            tr("Below the base / cut (m³)"), tr("Net (m³)"), tr("Uncertainty ±1σ (m³)"), tr("Uncertainty 95% (m³)"),
            tr("Covered (%)"), tr("Vertical part ±1σ (m³)"), tr("Edge part ±1σ (m³)")]


def _report_values(r):
    return [r["name"], round(r["area"], 2), round(r["base"], 3), round(r["above"], 2), round(r["below"], 2),
            round(r["net"], 2), round(r["sigma"], 2), round(r["sigma95"], 2), round(r["covered"], 1),
            round(r.get("sigma_v", r["sigma"]), 2), round(r.get("sigma_e", 0.0), 2)]


def total_uncertainty(rows):
    """One-sigma uncertainty (m³) of the summed volume of several areas from the same surface: the vertical errors
    are the same surface error, so they add linearly; the edge errors are independent and add in quadrature."""
    vertical = sum(r.get("sigma_v", r["sigma"]) for r in rows)
    edge = math.sqrt(sum(r.get("sigma_e", 0.0) ** 2 for r in rows))
    return math.hypot(vertical, edge)


def _report_notes(meta):
    return [(tr("Surface"), meta["surface"]), (tr("Coordinate system"), meta["crs"]),
            (tr("Base"), meta["base"]), (tr("Cell size (m)"), f"{meta['cell']:.3f}"),
            (tr("Vertical accuracy σz (m)"), f"{meta['sigma_z']:.3f}"),
            (tr("Uncertainty"), tr("σz × area (fully correlated) combined with the edge cells; 95% = 1.96σ.")),
            (tr("Uncertainty of the total"), tr("The vertical parts of all areas add up (they come from the same "
                                                  "surface); the edge parts add as independent errors."))]


def write_volume_xlsx(path, rows, meta):
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    from ..field_photos.archive_xlsx import set_safe_cell
    from ..i18n import is_rtl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = tr("Volumes")[:31]
    ws.sheet_view.rightToLeft = is_rtl()

    def add(values):  # names and the surface come from data: never a live formula
        ws.append(values)
        for cell, value in zip(ws[ws._current_row], values):
            set_safe_cell(cell, value)

    ws.append([tr("Stockpile and cut / fill volume")])
    ws["A1"].font = Font(bold=True, size=14)
    for k, v in _report_notes(meta):
        add([k, v])
    ws.append([])
    head_row = ws._current_row + 1
    ws.append(_report_headers())
    for c in ws[head_row]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2F6F5E")
        c.alignment = Alignment(wrap_text=True, vertical="center")
    first = ws.max_row + 1
    for r in rows:
        add(_report_values(r))
    last = ws.max_row
    if rows:
        ws.append([tr("Total"), f"=SUM(B{first}:B{last})", "", f"=SUM(D{first}:D{last})",
                   f"=SUM(E{first}:E{last})", f"=SUM(F{first}:F{last})",
                   f"=SQRT(SUM(J{first}:J{last})^2+SUMSQ(K{first}:K{last}))",
                   f"=1.96*SQRT(SUM(J{first}:J{last})^2+SUMSQ(K{first}:K{last}))", "",
                   f"=SUM(J{first}:J{last})", f"=SQRT(SUMSQ(K{first}:K{last}))"])
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
    for col, width in zip("ABCDEFGHIJK", (24, 12, 13, 18, 18, 14, 16, 16, 11, 16, 16)):
        ws.column_dimensions[col].width = width
    wb.save(path)


def write_volume_pdf(path, rows, meta):
    import html as h

    from qgis.PyQt.QtCore import QMarginsF, QSizeF
    from qgis.PyQt.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument

    from ..i18n import is_rtl

    direction = "rtl" if is_rtl() else "ltr"
    notes = "".join(f"<tr><td><b>{h.escape(k)}</b></td><td>{h.escape(str(v))}</td></tr>"
                    for k, v in _report_notes(meta))
    head = "".join(f"<th>{h.escape(x)}</th>" for x in _report_headers())
    body = "".join("<tr>" + "".join(f"<td>{h.escape(str(v))}</td>" for v in _report_values(r)) + "</tr>"
                   for r in rows)
    if rows:
        total = [tr("Total"), round(sum(r["area"] for r in rows), 2), "", round(sum(r["above"] for r in rows), 2),
                 round(sum(r["below"] for r in rows), 2), round(sum(r["net"] for r in rows), 2),
                 round(total_uncertainty(rows), 2), round(1.96 * total_uncertainty(rows), 2), "",
                 round(sum(r.get("sigma_v", r["sigma"]) for r in rows), 2),
                 round(math.sqrt(sum(r.get("sigma_e", 0.0) ** 2 for r in rows)), 2)]
        body += "<tr>" + "".join(f"<td><b>{h.escape(str(v))}</b></td>" for v in total) + "</tr>"
    doc = QTextDocument()
    doc.setHtml(f"""<html><body dir="{direction}" style="font-family:'Segoe UI',Tahoma,Arial">
<h2>{h.escape(tr("Stockpile and cut / fill volume"))}</h2>
<table cellpadding="3">{notes}</table><br/>
<table border="1" cellspacing="0" cellpadding="4" width="100%"><tr style="background:#2F6F5E;color:white">{head}</tr>
{body}</table></body></html>""")
    writer = QPdfWriter(path)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageOrientation(QPageLayout.Orientation.Landscape)
    writer.setPageMargins(QMarginsF(12, 12, 12, 12), QPageLayout.Unit.Millimeter)
    writer.setResolution(150)
    doc.setPageSize(QSizeF(writer.width(), writer.height()))
    (getattr(doc, "print_", None) or getattr(doc, "print"))(writer)
