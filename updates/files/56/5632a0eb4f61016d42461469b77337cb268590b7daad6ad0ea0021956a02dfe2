"""Open data in one step: draw (or take) an area, get the data.

* OpenStreetMap (Overpass API, ODbL): buildings, roads, places, water, land use, railways
* Sentinel-2 satellite imagery (Element 84 Earth Search STAC, Copernicus licence):
  true colour, false colour or NDVI, least-cloudy scene of a period
* Elevation: Copernicus DEM GLO-30 (30 m), optional hillshade
* Land cover: ESA WorldCover 10 m 2021 (CC BY 4.0), with area per class
* Administrative boundaries: geoBoundaries (the licence differs per country and level and is stored in the layer)

Everything downloads only the requested area. Sources are streamed with GDAL
(/vsicurl/) or fetched through QGIS' network stack (proxy settings apply).
"""
import contextlib
import datetime as dt
import json
import math
import os
import re
import shutil
import tempfile
import urllib.parse

from qgis.core import (QgsBlockingNetworkRequest, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDistanceArea,
                       QgsFeature, QgsFeatureSink, QgsField, QgsFields, QgsProcessing, QgsProcessingException,
                       QgsProcessingParameterBoolean, QgsProcessingParameterEnum, QgsProcessingParameterExtent,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFeatureSource,
                       QgsProcessingParameterNumber, QgsProcessingParameterRasterDestination,
                       QgsProcessingParameterRasterLayer, QgsProcessingParameterString, QgsProject, QgsRectangle,
                       QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QMetaType, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

from ..crs import heights
from ..i18n import tr
from .. import row_count
from ..version import APP_NAME, VERSION
from . import data_rights
from .base import BiruniAlgorithm
from .data_rights import RightsMixin

WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")
USER_AGENT = f"BiruniGIS/{VERSION} (+desktop GIS)".encode()
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter", "https://overpass-api.de/api/interpreter")
STAC = "https://earth-search.aws.element84.com/v1/search"
DEM_URL = ("https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_{ns}{lat:02d}_00_{ew}{lon:03d}_00_DEM/"
           "Copernicus_DSM_COG_10_{ns}{lat:02d}_00_{ew}{lon:03d}_00_DEM.tif")
WORLDCOVER_URL = ("https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
                  "ESA_WorldCover_10m_2021_v200_{ns}{lat:02d}{ew}{lon:03d}_Map.tif")
GEOBOUNDARIES = "https://www.geoboundaries.org/api/current/gbOpen/{iso}/ADM{level}/"
HTTP_TIMEOUT = 200               # seconds without a byte: Overpass may work for 180 s before it answers
HTTP_MAX_BYTES = 400 * 1024 * 1024

WORLDCOVER_CLASSES = [
    (10, "Tree cover", "#006400"), (20, "Shrubland", "#ffbb22"), (30, "Grassland", "#ffff4c"),
    (40, "Cropland", "#f096ff"), (50, "Built-up", "#fa0000"), (60, "Bare / sparse vegetation", "#b4b4b4"),
    (70, "Snow and ice", "#f0f0f0"), (80, "Permanent water bodies", "#0064c8"), (90, "Herbaceous wetland", "#0096a0"),
    (95, "Mangroves", "#00cf75"), (100, "Moss and lichen", "#fae6a0")]
TITLES = [c[1] for c in WORLDCOVER_CLASSES]


# ---- helpers ----------------------------------------------------------------
def http(url, feedback=None, post=None, content_type="application/json", timeout=HTTP_TIMEOUT,
         max_bytes=HTTP_MAX_BYTES):
    if urllib.parse.urlparse(url).scheme.lower() != "https":
        raise QgsProcessingException(tr("Only https:// downloads are allowed."))
    req = QNetworkRequest(QUrl(url))
    req.setRawHeader(b"User-Agent", USER_AGENT)
    req.setTransferTimeout(int(timeout * 1000))
    br = QgsBlockingNetworkRequest()
    if post is not None:
        req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, content_type)
        err = br.post(req, post if isinstance(post, bytes) else post.encode("utf-8"), True, feedback)
    else:
        err = br.get(req, True, feedback)
    if err != QgsBlockingNetworkRequest.ErrorCode.NoError:
        raise QgsProcessingException(tr("Download failed: {e}").format(e=br.errorMessage()))
    body = bytes(br.reply().content())
    if max_bytes and len(body) > max_bytes:
        raise QgsProcessingException(tr("Download exceeded the size limit ({m} MB).").format(
            m=max_bytes // (1024 * 1024)))
    return body


def bbox_wgs84(alg, parameters, context, name="EXTENT"):
    crs = alg.parameterAsExtentCrs(parameters, name, context)
    rect = alg.parameterAsExtent(parameters, name, context, crs)
    if rect.isEmpty():
        raise QgsProcessingException(tr("Choose an area first (draw it or use the map extent)."))
    t = QgsCoordinateTransform(crs if crs.isValid() else context.project().crs(), WGS84, context.project()
                               or QgsProject.instance())
    r = t.transformBoundingBox(rect)
    return QgsRectangle(max(-180, r.xMinimum()), max(-85, r.yMinimum()), min(180, r.xMaximum()),
                        min(85, r.yMaximum()))


def area_km2(r):
    lat = math.radians((r.yMinimum() + r.yMaximum()) / 2)
    return abs(r.width() * 111.32 * math.cos(lat) * r.height() * 110.57)


def utm_for(r):
    lon, lat = r.center().x(), r.center().y()
    zone = int((lon + 180) // 6) + 1
    return QgsCoordinateReferenceSystem(f"EPSG:{(32600 if lat >= 0 else 32700) + zone}")


@contextlib.contextmanager
def plain_gdal():
    """GDAL calls inside the block answer None / an error code instead of raising, whatever the rest of the
    application switched on (several tools call gdal.UseExceptions() for the whole process). A missing elevation
    tile or an unreadable file is then a normal "skip it" answer. The previous state is restored afterwards."""
    from osgeo import gdal, ogr, osr

    with contextlib.ExitStack() as stack:
        for mod in (gdal, ogr, osr):
            mgr = getattr(mod, "ExceptionMgr", None)
            if mgr is not None:
                stack.enter_context(mgr(useExceptions=False))
        yield


def gdal_progress(feedback, start=0, span=100):
    def cb(complete, _msg, _data):
        if feedback is not None:
            feedback.setProgress(start + complete * span)
            return 0 if feedback.isCanceled() else 1
        return 1
    return cb


def _tags(text):
    """OSM 'other_tags' hstore string -> dict."""
    return dict(re.findall(r'"((?:[^"\\]|\\.)*)"=>"((?:[^"\\]|\\.)*)"', text or ""))


# ---- OpenStreetMap -------------------------------------------------------------
OSM_SETS = [
    ("buildings", "Buildings", "multipolygons",
     '(way["building"]({b});relation["building"]({b}););',
     [("building", "building"), ("levels", "building:levels"), ("height", "height"), ("amenity", "amenity"),
      ("shop", "shop"), ("street", "addr:street"), ("house_no", "addr:housenumber")]),
    ("roads", "Roads and streets", "lines", 'way["highway"]({b});',
     [("highway", "highway"), ("ref", "ref"), ("oneway", "oneway"), ("maxspeed", "maxspeed"), ("lanes", "lanes"),
      ("surface", "surface"), ("bridge", "bridge"), ("tunnel", "tunnel")]),
    ("places", "Places and services (POIs)", "points",
     '(node["amenity"]({b});node["shop"]({b});node["tourism"]({b});node["office"]({b});node["healthcare"]({b});'
     'node["leisure"]({b});node["craft"]({b}););',
     [("category", None), ("type", None), ("street", "addr:street"), ("phone", "phone"),
      ("opening_hours", "opening_hours"), ("website", "website")]),
    ("water", "Water (rivers, lakes, canals)", "multipolygons",
     '(way["natural"="water"]({b});relation["natural"="water"]({b});way["waterway"="riverbank"]({b}););',
     [("water", "water"), ("natural", "natural")]),
    ("waterways", "Waterways (lines)", "lines", 'way["waterway"]({b});', [("waterway", "waterway")]),
    ("landuse", "Land use and parks", "multipolygons",
     '(way["landuse"]({b});relation["landuse"]({b});way["leisure"="park"]({b});relation["leisure"="park"]({b}););',
     [("landuse", "landuse"), ("leisure", "leisure")]),
    ("railways", "Railways", "lines", 'way["railway"]({b});', [("railway", "railway"), ("usage", "usage")]),
]
TITLES += [s[1] for s in OSM_SETS]
POI_KEYS = ("amenity", "shop", "tourism", "office", "healthcare", "leisure", "craft")


class DownloadOsm(RightsMixin, BiruniAlgorithm):
    ID = "downloadosm"
    NAME = "Download OpenStreetMap Data"
    GROUP = "Open data"
    GROUP_ID = "opendata"
    HELP = ("Downloads OpenStreetMap features of the chosen kind inside an area - buildings, roads, places and "
            "services, water, land use or railways - with their names (also in Arabic and English when mapped) "
            "and the most useful tags as fields. Data © OpenStreetMap contributors, ODbL licence. Keep areas "
            "reasonable (up to a city district for buildings).")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterExtent("EXTENT", tr("Area")))
        self.addParameter(QgsProcessingParameterEnum("DATA", tr("Data"), [tr(s[1]) for s in OSM_SETS],
                                                     defaultValue=0))
        self.addParameter(QgsProcessingParameterFeatureSink("OUTPUT", tr("OpenStreetMap layer")))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        key, title, layer_name, query, extra = OSM_SETS[self.parameterAsEnum(parameters, "DATA", context)]
        r = bbox_wgs84(self, parameters, context)
        km2 = area_km2(r)
        limit = 60 if key in ("buildings", "places") else 900
        if km2 > limit:
            raise QgsProcessingException(tr("The area is too large ({a} km²) - choose at most {m} km² for this "
                                            "data.").format(a=f"{km2:,.0f}", m=limit))
        b = f"{r.yMinimum():.6f},{r.xMinimum():.6f},{r.yMaximum():.6f},{r.xMaximum():.6f}"
        # nodes first, everything sorted by id: what the GDAL OSM reader expects
        ql = f"[out:xml][timeout:180];({query.format(b=b)});(._;>;);out body;"
        feedback.pushInfo(tr("Asking OpenStreetMap (Overpass) for {t}…").format(t=tr(title)))
        data = None
        for url in OVERPASS:  # public servers are often busy: try the next one
            if feedback.isCanceled():
                break
            try:
                answer = http(url, feedback, post="data=" + QUrl.toPercentEncoding(ql).data().decode(),
                              content_type="application/x-www-form-urlencoded")
            except QgsProcessingException as e:
                feedback.pushWarning(str(e))
                continue
            head = answer[:2000]
            if b"<osm" in head and b"runtime error" not in answer[-3000:]:
                data = answer
                break
            remark = re.search(rb"<remark>(.*?)</remark>", answer, re.S)
            feedback.pushWarning(f"{url}: " + (remark.group(1).decode("utf-8", "replace").strip() if remark
                                               else head[:200].decode("utf-8", "replace")))
        if data is None or feedback.isCanceled():
            raise QgsProcessingException(tr("OpenStreetMap did not answer. Try again in a minute."))
        work = tempfile.mkdtemp(prefix="biruni_osm_")
        tmp = os.path.join(work, "data.osm")
        with open(tmp, "wb") as f:
            f.write(data)
        from osgeo import gdal

        with gdal.config_options({"OSM_USE_CUSTOM_INDEXING": "NO"}):
            try:
                return self._read_osm(parameters, context, feedback, tmp, layer_name, key, extra)
            finally:
                shutil.rmtree(work, ignore_errors=True)

    def _read_osm(self, parameters, context, feedback, tmp, layer_name, key, extra):
        src = QgsVectorLayer(f"{tmp}|layername={layer_name}", "osm", "ogr")
        if not src.isValid():
            raise QgsProcessingException(tr("The answer could not be read."))
        fields = QgsFields()
        for n in ("osm_id", "name", "name_ar", "name_en") + tuple(e[0] for e in extra):
            fields.append(QgsField(n, QMetaType.Type.QString))
        wkb = {"multipolygons": QgsWkbTypes.Type.MultiPolygon, "lines": QgsWkbTypes.Type.LineString,
               "points": QgsWkbTypes.Type.Point}[layer_name]
        sink, dest = self.parameterAsSink(parameters, "OUTPUT", context, fields, wkb, WGS84)
        self.credit(dest, data_rights.OSM)
        src_names = src.fields().names()
        n = 0
        for f in src.getFeatures():
            tags = _tags(f["other_tags"] if "other_tags" in src_names else "")
            for k in src_names:
                if k not in ("other_tags", "osm_id", "osm_way_id") and f[k] not in (None, "") and k not in tags:
                    tags[k] = str(f[k])
            if key == "places" and not any(k in tags for k in POI_KEYS):
                continue
            if key == "water" and layer_name == "multipolygons" and not (tags.get("natural") == "water" or
                                                                        tags.get("waterway") == "riverbank"):
                continue
            if key == "landuse" and not (tags.get("landuse") or tags.get("leisure") == "park"):
                continue
            if key == "buildings" and not tags.get("building"):
                continue
            osm_id = (f["osm_id"] if "osm_id" in src_names and f["osm_id"] else
                      f["osm_way_id"] if "osm_way_id" in src_names else "")
            vals = [str(osm_id or ""), tags.get("name"), tags.get("name:ar"), tags.get("name:en")]
            for fname, tag in extra:
                if fname == "category":
                    vals.append(next((k for k in POI_KEYS if k in tags), None))
                elif fname == "type":
                    vals.append(next((tags[k] for k in POI_KEYS if k in tags), None))
                else:
                    vals.append(tags.get(tag))
            out = QgsFeature(fields)
            out.setGeometry(f.geometry())
            out.setAttributes(vals)
            sink.addFeature(out, QgsFeatureSink.Flag.FastInsert)
            n += 1
            if feedback.isCanceled():
                break
        feedback.pushInfo(tr("{n} features downloaded.").format(n=n))
        del sink, src  # close the files before their folder is removed
        return {"OUTPUT": dest, "COUNT": n}


# ---- Sentinel-2 ------------------------------------------------------------------
S2_PRODUCTS = ["True colour (RGB)", "False colour (vegetation in red)", "NDVI (vegetation index)"]
TITLES += S2_PRODUCTS


def stac_search(r, days, max_cloud, feedback, end=None):
    end = end or dt.date.today()
    start = end - dt.timedelta(days=days)
    body = {"collections": ["sentinel-2-l2a"], "bbox": [r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum()],
            "datetime": f"{start.isoformat()}T00:00:00Z/{end.isoformat()}T23:59:59Z",
            "query": {"eo:cloud_cover": {"lt": max_cloud}},
            "sortby": [{"field": "properties.eo:cloud_cover", "direction": "asc"}], "limit": 50}
    data = json.loads(http(STAC, feedback, post=json.dumps(body)).decode("utf-8"))
    return data.get("features", [])


def pick_scenes(items, r):
    """Fewest least-cloudy scenes that cover the area (greedy)."""
    from qgis.core import QgsGeometry

    need = QgsGeometry.fromRect(r)
    chosen = []
    for it in items:
        g = QgsGeometry.fromWkt(_geojson_to_wkt(it["geometry"]))
        if g.isNull() or not g.intersects(need):
            continue
        chosen.append(it)
        need = need.difference(g)
        if need.isEmpty() or need.area() < 1e-9:
            break
    return chosen


def _geojson_to_wkt(g):
    def ring(c):
        return "(" + ",".join(f"{x} {y}" for x, y, *_ in c) + ")"
    if g["type"] == "Polygon":
        return "POLYGON(" + ",".join(ring(c) for c in g["coordinates"]) + ")"
    if g["type"] == "MultiPolygon":
        return "MULTIPOLYGON(" + ",".join("(" + ",".join(ring(c) for c in p) + ")" for p in g["coordinates"]) + ")"
    return ""


def _warp(urls, out, r, crs, res, feedback, resample="bilinear", nodata=0, out_type=None, progress=(0, 100)):
    from osgeo import gdal

    t = QgsCoordinateTransform(WGS84, crs, QgsProject.instance())
    b = t.transformBoundingBox(r)
    opts = gdal.WarpOptions(format="GTiff", outputBounds=(b.xMinimum(), b.yMinimum(), b.xMaximum(), b.yMaximum()),
                            dstSRS=crs.authid(), xRes=res, yRes=res, resampleAlg=resample, srcNodata=nodata,
                            dstNodata=nodata, multithread=True, outputType=out_type or gdal.GDT_Unknown,
                            creationOptions=["COMPRESS=DEFLATE", "TILED=YES", "BIGTIFF=IF_SAFER"],
                            callback=gdal_progress(feedback, *progress))
    with plain_gdal(), gdal.config_options({"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
                                            "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.TIF,.tiff"}):
        try:
            ds = gdal.Warp(out, ["/vsicurl/" + u for u in urls], options=opts)
        except (RuntimeError, TypeError):   # a source that cannot be opened ends up here in some GDAL versions
            ds = None
        message = gdal.GetLastErrorMsg()
    if ds is None:
        if feedback is not None and feedback.isCanceled():
            raise QgsProcessingException(tr("The download was cancelled."))
        raise QgsProcessingException(tr("The imagery could not be read: {e}").format(e=message))
    ds = None


class DownloadSentinel2(RightsMixin, BiruniAlgorithm):
    ID = "downloadsentinel2"
    NAME = "Download Satellite Image (Sentinel-2)"
    GROUP = "Open data"
    GROUP_ID = "opendata"
    HELP = ("Downloads the clearest Sentinel-2 satellite image (10 m) of the chosen area from the last days - "
            "true colour, false colour or the NDVI vegetation index - cut to the area. Free Copernicus data "
            "(Earth Search by Element 84). Clouds can still appear: raise the period or lower the cloud limit.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterExtent("EXTENT", tr("Area")))
        self.addParameter(QgsProcessingParameterEnum("PRODUCT", tr("Image"), [tr(p) for p in S2_PRODUCTS],
                                                     defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber("DAYS", tr("Look back (days)"),
                                                       QgsProcessingParameterNumber.Type.Integer, 60, False, 5, 3650))
        self.addParameter(QgsProcessingParameterNumber("CLOUD", tr("Maximum cloud cover (%)"),
                                                       QgsProcessingParameterNumber.Type.Integer, 15, False, 0, 100))
        self.addParameter(QgsProcessingParameterNumber("RESOLUTION", tr("Pixel size (m)"),
                                                       QgsProcessingParameterNumber.Type.Double, 10, False, 10, 1000))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", tr("Satellite image")))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        r = bbox_wgs84(self, parameters, context)
        product = self.parameterAsEnum(parameters, "PRODUCT", context)
        res = self.parameterAsDouble(parameters, "RESOLUTION", context)
        km2 = area_km2(r)
        pixels = km2 * 1e6 / (res * res)
        if pixels > 400e6:
            res = math.ceil(math.sqrt(km2 * 1e6 / 400e6) / 10) * 10
            feedback.pushWarning(tr("Large area: the pixel size was raised to {r} m.").format(r=res))
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.credit(out, data_rights.SENTINEL2)
        items = stac_search(r, self.parameterAsInt(parameters, "DAYS", context),
                            self.parameterAsInt(parameters, "CLOUD", context), feedback)
        scenes = pick_scenes(items, r)
        if not scenes:
            raise QgsProcessingException(tr("No clear image was found. Look back more days or allow more clouds."))
        for s in scenes:
            p = s["properties"]
            feedback.pushInfo(tr("Scene {id}: {date}, clouds {c}%").format(
                id=s["id"], date=p.get("datetime", "")[:10], c=f"{p.get('eo:cloud_cover', 0):.1f}"))
        crs = utm_for(r)
        order = list(reversed(scenes))  # the best scene is drawn last (on top)
        meta = {"scenes": [s["id"] for s in scenes]}
        tmp = tempfile.mkdtemp(prefix="biruni_s2_")
        try:
            if product in (0, 1):
                bands = ("red", "green", "blue") if product == 0 else ("nir", "red", "green")
                parts = []
                for k, band in enumerate(bands):
                    part = os.path.join(tmp, f"{band}.tif")
                    _warp([s["assets"][band]["href"] for s in order], part, r, crs, res, feedback,
                          progress=(k * 30, 30))
                    parts.append(part)
                _stack_rgb(parts, out)
            else:
                # the stored numbers are not reflectance: DN * scale + offset (the offset is -0.1 since processing
                # baseline 04.00). Scenes with different calibration are warped one by one.
                groups = calibration_groups(order)
                span = 90 / len(groups)
                tiles = []
                for k, (red_cal, nir_cal, group) in enumerate(groups):
                    red, nir = os.path.join(tmp, f"red{k}.tif"), os.path.join(tmp, f"nir{k}.tif")
                    _warp([s["assets"]["red"]["href"] for s in group], red, r, crs, res, feedback,
                          progress=(k * span, span / 2))
                    _warp([s["assets"]["nir"]["href"] for s in group], nir, r, crs, res, feedback,
                          progress=(k * span + span / 2, span / 2))
                    tiles.append((red, nir, red_cal, nir_cal))
                _ndvi_groups(tiles, out)
                _ndvi_style(out)
                meta["reflectance"] = {"scale": groups[0][0][0], "offset": groups[0][0][1],
                                       "calibrations": len(groups)}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        feedback.setProgress(100)
        feedback.pushInfo(json.dumps(meta))
        return {"OUTPUT": out}


def _stack_rgb(parts, out):
    """3 single-band reflectance rasters -> an 8-bit RGB image stretched for display."""
    import numpy as np
    from osgeo import gdal

    srcs = [gdal.Open(p) for p in parts]
    first = srcs[0]
    drv = gdal.GetDriverByName("GTiff")
    dst = drv.Create(out, first.RasterXSize, first.RasterYSize, 3, gdal.GDT_Byte,
                     ["COMPRESS=DEFLATE", "TILED=YES", "PHOTOMETRIC=RGB"])
    dst.SetGeoTransform(first.GetGeoTransform())
    dst.SetProjection(first.GetProjection())
    for k, ds in enumerate(srcs):
        a = ds.GetRasterBand(1).ReadAsArray().astype("float32")
        valid = a > 0
        if valid.any():
            lo, hi = np.percentile(a[valid], (2, 98))
        else:
            lo, hi = 0, 1
        scaled = np.clip((a - lo) / max(hi - lo, 1) * 254 + 1, 1, 255)
        scaled[~valid] = 0
        band = dst.GetRasterBand(k + 1)
        band.WriteArray(scaled.astype("uint8"))
        band.SetNoDataValue(0)
    dst = None


S2_DEFAULT_CALIBRATION = (0.0001, -0.1)    # baseline 04.00 and later; older baselines have offset 0
NDVI_NODATA = -9999


def scene_calibration(item, band):
    """(scale, offset) that turn the stored numbers (DN) of a band of a Sentinel-2 L2A scene into reflectance:
    reflectance = DN * scale + offset. Taken from the scene's STAC metadata (raster:bands); when that is missing, from
    the processing baseline."""
    for rb in ((item.get("assets") or {}).get(band) or {}).get("raster:bands") or []:
        if isinstance(rb, dict) and rb.get("scale") is not None:
            try:
                return float(rb["scale"]), float(rb.get("offset") or 0.0)
            except (TypeError, ValueError):
                break
    baseline = str((item.get("properties") or {}).get("s2:processing_baseline") or "")
    try:
        return 0.0001, (-0.1 if float(baseline) >= 4.0 else 0.0)
    except ValueError:
        return S2_DEFAULT_CALIBRATION


def calibration_groups(scenes):
    """[(red calibration, nir calibration, [scenes])]: one group when all scenes share the calibration (they are then
    mosaicked in one go), otherwise one group per scene, in the same order."""
    cals = [(scene_calibration(s, "red"), scene_calibration(s, "nir")) for s in scenes]
    if len(set(cals)) <= 1:
        return [(cals[0][0], cals[0][1], list(scenes))]
    return [(c[0], c[1], [s]) for c, s in zip(cals, scenes)]


def ndvi_array(red_dn, nir_dn, red_cal=S2_DEFAULT_CALIBRATION, nir_cal=S2_DEFAULT_CALIBRATION):
    """NDVI of two arrays of stored numbers: reflectance = DN * scale + offset (never below 0), then
    (nir - red) / (nir + red). DN 0 is "no data"; so is a pixel where both reflectances are 0."""
    import numpy as np

    r = np.asarray(red_dn, dtype="float32")
    n = np.asarray(nir_dn, dtype="float32")
    refl_r = np.clip(r * np.float32(red_cal[0]) + np.float32(red_cal[1]), 0, None)
    refl_n = np.clip(n * np.float32(nir_cal[0]) + np.float32(nir_cal[1]), 0, None)
    total = refl_r + refl_n
    ok = (r > 0) & (n > 0) & (total > 0)
    v = np.full(r.shape, NDVI_NODATA, dtype="float32")
    v[ok] = (refl_n[ok] - refl_r[ok]) / total[ok]
    return v


def _ndvi_groups(tiles, out):
    """tiles = [(red file, nir file, red calibration, nir calibration)], later ones are drawn on top."""
    from osgeo import gdal

    first = gdal.Open(tiles[0][0])
    v = None
    for red, nir, red_cal, nir_cal in tiles:
        r_ds, n_ds = gdal.Open(red), gdal.Open(nir)
        part = ndvi_array(r_ds.GetRasterBand(1).ReadAsArray(), n_ds.GetRasterBand(1).ReadAsArray(), red_cal, nir_cal)
        if v is None:
            v = part
        else:
            have = part != NDVI_NODATA
            v[have] = part[have]
        r_ds = n_ds = None
    dst = gdal.GetDriverByName("GTiff").Create(out, first.RasterXSize, first.RasterYSize, 1, gdal.GDT_Float32,
                                               ["COMPRESS=DEFLATE", "TILED=YES"])
    dst.SetGeoTransform(first.GetGeoTransform())
    dst.SetProjection(first.GetProjection())
    b = dst.GetRasterBand(1)
    b.WriteArray(v)
    b.SetNoDataValue(NDVI_NODATA)
    dst = None


def _ndvi(red, nir, out, red_cal=S2_DEFAULT_CALIBRATION, nir_cal=S2_DEFAULT_CALIBRATION):
    _ndvi_groups([(red, nir, red_cal, nir_cal)], out)


def _write_default_style(path, renderer_fn):
    """Save a default style (<file>.qml) so the raster opens styled."""
    from qgis.core import QgsMapLayer, QgsRasterLayer

    lyr = QgsRasterLayer(path, "tmp")
    if lyr.isValid():
        lyr.setRenderer(renderer_fn(lyr))
        lyr.saveDefaultStyle(QgsMapLayer.StyleCategory.AllStyleCategories)


def _ndvi_style(path):
    from qgis.core import QgsColorRampShader, QgsRasterShader, QgsSingleBandPseudoColorRenderer
    from qgis.PyQt.QtGui import QColor

    def make(lyr):
        ramp = QgsColorRampShader(-0.2, 0.9)
        ramp.setColorRampType(QgsColorRampShader.Type.Interpolated)
        ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(v, QColor(c), lab) for v, c, lab in (
            (-0.2, "#2b83ba", tr("Water")), (0.05, "#d7c49e", tr("Bare soil / built-up")),
            (0.2, "#f4f070", tr("Sparse vegetation")), (0.4, "#91cf60", tr("Moderate vegetation")),
            (0.7, "#1a9641", tr("Dense vegetation")))])
        shader = QgsRasterShader()
        shader.setRasterShaderFunction(ramp)
        return QgsSingleBandPseudoColorRenderer(lyr.dataProvider(), 1, shader)

    _write_default_style(path, make)


# ---- elevation ------------------------------------------------------------------
def dem_tiles(r):
    urls = []
    for lat in range(math.floor(r.yMinimum()), math.ceil(r.yMaximum())):
        for lon in range(math.floor(r.xMinimum()), math.ceil(r.xMaximum())):
            urls.append(DEM_URL.format(ns="N" if lat >= 0 else "S", lat=abs(lat), ew="E" if lon >= 0 else "W",
                                       lon=abs(lon)))
    return urls


def _existing(urls, feedback):
    """The tiles that exist on the server; a missing tile (sea, gap in the coverage) is skipped, not an error."""
    from osgeo import gdal

    ok = []
    with plain_gdal(), gdal.config_options({"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR"}):
        for u in urls:
            if feedback.isCanceled():
                break
            try:
                ds = gdal.Open("/vsicurl/" + u)
            except RuntimeError:
                ds = None
            if ds is not None:
                ok.append(u)
            ds = None
    return ok


class DownloadDem(RightsMixin, BiruniAlgorithm):
    ID = "downloaddem"
    NAME = "Download Elevation (DEM 30 m)"
    GROUP = "Open data"
    GROUP_ID = "opendata"
    HELP = ("Downloads surface elevation for the chosen area from the Copernicus DEM GLO-30 (30 m, worldwide) in "
            "metres above the EGM2008 geoid, in the UTM zone of the area. It is a surface model: tree and building "
            "tops are included, not bare ground. Ready for slope, contours, profiles and viewsheds. Optionally "
            "also a hillshade. © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018, provided "
            "under COPERNICUS by the European Union and ESA.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterExtent("EXTENT", tr("Area")))
        self.addParameter(QgsProcessingParameterBoolean("HILLSHADE", tr("Also make a hillshade"), True))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", tr("Elevation")))
        self.addParameter(QgsProcessingParameterRasterDestination("HILLSHADE_OUTPUT", tr("Hillshade"),
                                                                  optional=True, createByDefault=True))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        from osgeo import gdal

        r = bbox_wgs84(self, parameters, context)
        if area_km2(r) > 40000:
            raise QgsProcessingException(tr("The area is too large - choose at most 40,000 km²."))
        urls = _existing(dem_tiles(r), feedback)
        if not urls:
            raise QgsProcessingException(tr("There is no elevation data here (sea or outside the coverage)."))
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.credit(out, data_rights.COPERNICUS_DEM)
        if len(urls) < len(dem_tiles(r)):
            feedback.pushWarning(tr("Some elevation tiles do not exist here (sea or outside the coverage) and were "
                                    "left empty."))
        _warp(urls, out, r, utm_for(r), 30, feedback, nodata=-32767, out_type=gdal.GDT_Float32, progress=(0, 85))
        heights.mark_raster(out, heights.EGM2008)      # a label inside the file: no value changes
        results = {"OUTPUT": out}
        if self.parameterAsBoolean(parameters, "HILLSHADE", context):
            hs = self.parameterAsOutputLayer(parameters, "HILLSHADE_OUTPUT", context)
            if hs:
                gdal.DEMProcessing(hs, out, "hillshade", options=gdal.DEMProcessingOptions(
                    multiDirectional=True, computeEdges=True, creationOptions=["COMPRESS=DEFLATE"]))
                results["HILLSHADE_OUTPUT"] = hs
        feedback.setProgress(100)
        return results


# ---- land cover -------------------------------------------------------------------
def worldcover_tiles(r):
    urls = []
    for lat in range(math.floor(r.yMinimum() / 3) * 3, math.ceil(r.yMaximum() / 3) * 3, 3):
        for lon in range(math.floor(r.xMinimum() / 3) * 3, math.ceil(r.xMaximum() / 3) * 3, 3):
            urls.append(WORLDCOVER_URL.format(ns="N" if lat >= 0 else "S", lat=abs(lat),
                                              ew="E" if lon >= 0 else "W", lon=abs(lon)))
    return urls


class DownloadLandCover(RightsMixin, BiruniAlgorithm):
    ID = "downloadlandcover"
    NAME = "Download Land Cover (10 m)"
    GROUP = "Open data"
    GROUP_ID = "opendata"
    HELP = ("Downloads the ESA WorldCover 2021 land cover map (10 m) of the chosen area - trees, shrubs, grass, "
            "crops, built-up, bare land, water, wetland… - styled with its legend, and reports the area of each "
            "class. © ESA WorldCover project 2021, CC BY 4.0.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterExtent("EXTENT", tr("Area")))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", tr("Land cover")))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        import numpy as np
        from osgeo import gdal

        r = bbox_wgs84(self, parameters, context)
        if area_km2(r) > 20000:
            raise QgsProcessingException(tr("The area is too large - choose at most 20,000 km²."))
        urls = _existing(worldcover_tiles(r), feedback)
        if not urls:
            raise QgsProcessingException(tr("There is no land cover data here."))
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        self.credit(out, data_rights.WORLDCOVER)
        _warp(urls, out, r, utm_for(r), 10, feedback, resample="near", nodata=0, out_type=gdal.GDT_Byte,
              progress=(0, 90))
        ds = gdal.Open(out)
        a = ds.GetRasterBand(1).ReadAsArray()
        ds = None
        values, counts = np.unique(a[a > 0], return_counts=True)
        names = {v: n for v, n, _c in WORLDCOVER_CLASSES}
        areas = {}
        for v, c in zip(values.tolist(), counts.tolist()):
            areas[tr(names.get(v, str(v)))] = round(c * 100 / 1e6, 4)  # 10 m pixels -> km²
            feedback.pushInfo(f"{tr(names.get(v, str(v)))}: {c * 100 / 1e6:,.3f} km²")
        _worldcover_style(out)
        return {"OUTPUT": out, "AREAS_KM2": areas}


def _worldcover_style(path):
    from qgis.core import QgsPalettedRasterRenderer
    from qgis.PyQt.QtGui import QColor

    def make(lyr):
        classes = [QgsPalettedRasterRenderer.Class(v, QColor(c), tr(n)) for v, n, c in WORLDCOVER_CLASSES]
        return QgsPalettedRasterRenderer(lyr.dataProvider(), 1, classes)

    _write_default_style(path, make)


# ---- administrative boundaries ------------------------------------------------------
class DownloadBoundaries(RightsMixin, BiruniAlgorithm):
    ID = "downloadboundaries"
    NAME = "Download Administrative Boundaries"
    GROUP = "Open data"
    GROUP_ID = "opendata"
    HELP = ("Downloads the administrative boundaries of a country from geoBoundaries: level 0 is the "
            "country, 1 the first level (governorates, provinces, regions…), 2 the next one, and so on. Leave the "
            "country code empty to use the country in the middle of the chosen area. The licence differs per "
            "country and level (for example ODbL, CC BY or public domain): it is written in the layer's metadata "
            "and in the fields boundary_source and boundary_licence.")
    LEVELS = ["0 - Country", "1 - First level (provinces / governorates)", "2 - Second level (districts)",
              "3 - Third level"]

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterString("COUNTRY", tr("Country code (ISO, e.g. EGY, SAU, FRA)"),
                                                       optional=True))
        self.addParameter(QgsProcessingParameterExtent("EXTENT", tr("Area"), optional=True))
        self.addParameter(QgsProcessingParameterEnum("LEVEL", tr("Level"), [tr(x) for x in self.LEVELS],
                                                     defaultValue=1))
        self.addParameter(QgsProcessingParameterFeatureSink("OUTPUT", tr("Boundaries"),
                                                            QgsProcessing.SourceType.TypeVectorPolygon))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        iso = (self.parameterAsString(parameters, "COUNTRY", context) or "").strip().upper()
        if not iso:
            if not parameters.get("EXTENT"):
                raise QgsProcessingException(tr("Enter a country code or choose an area."))
            from ..places import country_iso3

            c = bbox_wgs84(self, parameters, context).center()
            iso = country_iso3(c.x(), c.y()) or ""
            if not iso:
                raise QgsProcessingException(tr("No country was found in the middle of the area."))
        level = self.parameterAsEnum(parameters, "LEVEL", context)
        info = None
        for lv in range(level, -1, -1):
            try:
                info = json.loads(http(GEOBOUNDARIES.format(iso=iso, level=lv), feedback).decode("utf-8"))
                if lv != level:
                    feedback.pushWarning(tr("Level {a} is not available for {c}; level {b} was used.").format(
                        a=level, b=lv, c=iso))
                break
            except (QgsProcessingException, ValueError):
                continue
        if not info:
            raise QgsProcessingException(tr("No boundaries were found for {c}.").format(c=iso))
        url = info.get("gjDownloadURL") or info.get("simplifiedGeometryGeoJSON")
        feedback.pushInfo(f"{info.get('boundaryName', iso)} · {info.get('boundaryType', '')} · "
                          f"{info.get('boundarySource', '')} · {info.get('boundaryLicense', '')}")
        work = tempfile.mkdtemp(prefix="biruni_gb_")
        tmp = os.path.join(work, "boundaries.geojson")
        try:
            with open(tmp, "wb") as f:
                f.write(http(url, feedback))
            src = QgsVectorLayer(tmp, "gb", "ogr")
            if not src.isValid():
                raise QgsProcessingException(tr("The answer could not be read."))
            rights = data_rights.boundaries_rights(info, iso)
            fields = QgsFields(src.fields())
            for name in ("boundary_source", "boundary_licence"):
                if fields.indexOf(name) < 0:
                    fields.append(QgsField(name, QMetaType.Type.QString))
            sink, dest = self.parameterAsSink(parameters, "OUTPUT", context, fields, QgsWkbTypes.Type.MultiPolygon,
                                              src.crs())
            self.credit(dest, rights)
            extra = [info.get("boundarySource") or "", info.get("boundaryLicense") or ""]
            n = 0
            for f in src.getFeatures():
                g = f.geometry()
                g.convertToMultiType()
                out = QgsFeature(fields)
                out.setGeometry(g)
                out.setAttributes(list(f.attributes()) + extra)
                sink.addFeature(out, QgsFeatureSink.Flag.FastInsert)
                n += 1
            del sink, src
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return {"OUTPUT": dest, "COUNT": n, "COUNTRY": iso, "LICENCE": info.get("boundaryLicense") or ""}


# ---- people inside polygons -----------------------------------------------------------------------------------
def people_in_polygons(raster_path, polygon_source, feedback=None, project=None):
    """Count people inside each polygon feature from a population-count raster (people per pixel).

    Uses pixel-centre rasterisation on each polygon's local window so sums are exact
    and memory use stays small. Returns (list of per-feature result dicts, total_people).
    """
    import numpy as np
    from osgeo import gdal, ogr, osr

    project = project or QgsProject.instance()
    with plain_gdal():
        ds = gdal.Open(raster_path)
    if ds is None:
        raise QgsProcessingException(tr("The population raster could not be opened: {p}").format(p=raster_path))
    try:
        gt = ds.GetGeoTransform()
        w, h = ds.RasterXSize, ds.RasterYSize
        band = ds.GetRasterBand(1)
        nodata = band.GetNoDataValue()
        proj_wkt = ds.GetProjection()
        r_crs = QgsCoordinateReferenceSystem()
        if proj_wkt:
            r_crs.createFromWkt(proj_wkt)
        if not r_crs.isValid():
            r_crs = WGS84
        srs = osr.SpatialReference()
        if proj_wkt:
            srs.ImportFromWkt(proj_wkt)
        else:
            srs.ImportFromEPSG(4326)

        src_crs = polygon_source.sourceCrs() if hasattr(polygon_source, "sourceCrs") else polygon_source.crs()
        to_raster = QgsCoordinateTransform(src_crs, r_crs, project) if src_crs != r_crs else None
        da = QgsDistanceArea()
        da.setSourceCrs(src_crs, project.transformContext())
        da.setEllipsoid(src_crs.ellipsoidAcronym() or "EPSG:7019")

        inv_gt = gdal.InvGeoTransform(gt)
        mem_drv = ogr.GetDriverByName("MEM") or ogr.GetDriverByName("Memory")
        gdal_mem = gdal.GetDriverByName("MEM")
        results = []
        total_people = 0.0
        feats = list(polygon_source.getFeatures())
        n_feats = max(len(feats), 1)

        for idx, feat in enumerate(feats):
            if feedback is not None:
                if feedback.isCanceled():
                    raise QgsProcessingException(tr("Cancelled."))
                feedback.setProgress(int(100 * idx / n_feats))
            geom = feat.geometry()
            if geom is None or geom.isNull() or geom.isEmpty():
                results.append({"fid": feat.id(), "feature": feat, "population": 0.0, "people_est": 0,
                                "area_km2": 0.0, "density_km2": 0.0, "pixels": 0})
                continue
            area_km2_val = max(0.0, da.measureArea(geom) / 1e6)
            g_r = geom
            if to_raster is not None:
                g_r = geom.__class__(geom)
                g_r.transform(to_raster)
            bb = g_r.boundingBox()
            c0, r0 = gdal.ApplyGeoTransform(inv_gt, bb.xMinimum(), bb.yMaximum())
            c1, r1 = gdal.ApplyGeoTransform(inv_gt, bb.xMaximum(), bb.yMinimum())
            x0 = max(0, int(math.floor(min(c0, c1))))
            y0 = max(0, int(math.floor(min(r0, r1))))
            x1 = min(w, int(math.ceil(max(c0, c1))))
            y1 = min(h, int(math.ceil(max(r0, r1))))
            if x1 <= x0 or y1 <= y0:
                results.append({"fid": feat.id(), "feature": feat, "population": 0.0, "people_est": 0,
                                "area_km2": round(area_km2_val, 4), "density_km2": 0.0, "pixels": 0})
                continue

            sub_w, sub_h = x1 - x0, y1 - y0
            arr = band.ReadAsArray(x0, y0, sub_w, sub_h).astype("float64")
            # Rasterise polygon onto local sub-window mask
            sub_gt = (gt[0] + x0 * gt[1] + y0 * gt[2], gt[1], gt[2],
                      gt[3] + x0 * gt[4] + y0 * gt[5], gt[4], gt[5])
            mask_ds = gdal_mem.Create("", sub_w, sub_h, 1, gdal.GDT_Byte)
            mask_ds.SetGeoTransform(sub_gt)
            mask_ds.SetProjection(srs.ExportToWkt())
            mask_ds.GetRasterBand(1).Fill(0)
            vds = mem_drv.CreateDataSource("poly")
            vlyr = vds.CreateLayer("p", srs, ogr.wkbUnknown)
            of = ogr.Feature(vlyr.GetLayerDefn())
            of.SetGeometry(ogr.CreateGeometryFromWkb(bytes(g_r.asWkb())))
            vlyr.CreateFeature(of)
            gdal.RasterizeLayer(mask_ds, [1], vlyr, burn_values=[1])
            mask = mask_ds.GetRasterBand(1).ReadAsArray() == 1
            vds = mask_ds = None

            valid = mask & np.isfinite(arr) & (arr >= 0)
            if nodata is not None and math.isfinite(nodata):
                valid &= (arr != nodata)
            pop = float(arr[valid].sum()) if valid.any() else 0.0
            n_px = int(valid.sum())
            dens = (pop / area_km2_val) if area_km2_val > 0 else 0.0
            total_people += pop
            results.append({
                "fid": feat.id(),
                "feature": feat,
                "population": round(pop, 1),
                "people_est": int(round(pop)),
                "area_km2": round(area_km2_val, 4),
                "density_km2": round(dens, 1),
                "pixels": n_px,
            })
        return results, round(total_people, 1)
    finally:
        ds = None


class PeopleInPolygons(BiruniAlgorithm):
    ID = "peopleinpolygons"
    NAME = "People Inside Polygons (from Population Raster)"
    GROUP = "Open data"
    GROUP_ID = "opendata"
    HELP = ("Sums a population-count raster inside each polygon of a layer, "
            "adding estimated population, area (km²) and density (people/km²).")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterRasterLayer("RASTER", tr("Population raster (people per pixel)")))
        self.addParameter(QgsProcessingParameterFeatureSource(
            "POLYGONS", tr("Polygons"), [QgsProcessing.SourceType.TypeVectorPolygon]))
        self.addParameter(QgsProcessingParameterFeatureSink(
            "OUTPUT", tr("People inside polygons"), QgsProcessing.SourceType.TypeVectorPolygon))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        raster = self.parameterAsRasterLayer(parameters, "RASTER", context)
        poly_src = self.parameterAsSource(parameters, "POLYGONS", context)
        if raster is None or not raster.isValid():
            raise QgsProcessingException(tr("Choose a valid population raster."))
        if poly_src is None or row_count.is_empty(poly_src):
            raise QgsProcessingException(tr("The polygon layer has no features."))
        rows, total = people_in_polygons(raster.source(), poly_src, feedback=feedback, project=context.project())
        fields = QgsFields(poly_src.fields())
        for fname, ftype in (("population", QMetaType.Type.Double), ("people_est", QMetaType.Type.LongLong),
                             ("area_km2", QMetaType.Type.Double), ("density_km2", QMetaType.Type.Double)):
            name, n = fname, 2
            while fields.lookupField(name) >= 0:    # the layer has a field of that name: keep it, add ours beside it
                name, n = f"{fname}_{n}", n + 1
            fields.append(QgsField(name, ftype))
        sink, dest = self.parameterAsSink(parameters, "OUTPUT", context, fields, poly_src.wkbType(), poly_src.sourceCrs())
        for row in rows:
            f = QgsFeature(fields)
            f.setGeometry(row["feature"].geometry())
            f.setAttributes(list(row["feature"].attributes())
                            + [row["population"], row["people_est"], row["area_km2"], row["density_km2"]])
            sink.addFeature(f, QgsFeatureSink.Flag.FastInsert)
        feedback.pushInfo(tr("Total estimated population inside {n} polygon(s): {p:,.0f}").format(
            n=len(rows), p=total))
        return {"OUTPUT": dest, "TOTAL_PEOPLE": total, "COUNT": len(rows)}
