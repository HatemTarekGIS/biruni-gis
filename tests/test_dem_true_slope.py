"""Slope and hillshade against planes of known slope, built with pyproj's geodesic distances (independent of QGIS):
degrees (Saudi Arabia, Egypt), a DEM over many latitudes, Web Mercator, a foot system and no system at all."""
import math
import os
import shutil
import sys
import tempfile
import types

import numpy as np
from osgeo import gdal, osr
from pyproj import CRS, Geod, Transformer
from qgis.core import QgsApplication, QgsProcessingFeedback, QgsProject, QgsRasterLayer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
app = QgsApplication([], True)
app.initQgis()

from biruni.algorithms import dem_derivatives as drv  # noqa: E402
from biruni.style_ui import raster  # noqa: E402

TMP = tempfile.mkdtemp(prefix="biruni_slope_test_")
GEOD = Geod(ellps="WGS84")
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class Feedback(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.warnings = []

    def pushWarning(self, text):  # noqa: N802
        self.warnings.append(text)


def write(name, arr, x0, y0, res, crs, unit=""):
    """North-up GTiff whose lower left corner is (x0, y0); crs is anything pyproj reads, or None."""
    h, w = arr.shape
    path = os.path.join(TMP, name + ".tif")
    ds = gdal.GetDriverByName("GTiff").Create(path, w, h, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((x0, res, 0.0, y0 + h * res, 0.0, -res))
    if crs:
        srs = osr.SpatialReference()
        srs.SetFromUserInput(crs)
        ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(arr.astype("float32"))
    if unit:
        ds.GetRasterBand(1).SetUnitType(unit)
    ds = None
    return path


def plane(name, crs, x0, y0, res, angle, direction, size=(60, 60), height_unit=1.0, unit=""):
    """A plane rising east or north at ``angle`` degrees: heights from geodesic ground distances."""
    h, w = size
    xs = x0 + (np.arange(w) + 0.5) * res
    ys = y0 + (h - np.arange(h) - 0.5) * res
    xx, yy = np.meshgrid(xs, ys)
    to_geo = Transformer.from_crs(CRS.from_user_input(crs), "EPSG:4326", always_xy=True)
    lon, lat = to_geo.transform(xx, yy)
    mid_lon, mid_lat = lon[:, w // 2], lat[h // 2, :]
    if direction == "east":
        d = GEOD.inv(np.repeat(mid_lon[:, None], w, 1), lat, lon, lat)[2] * np.sign(lon - mid_lon[:, None])
    else:
        d = GEOD.inv(lon, np.repeat(lat[-1:, :], h, 0), lon, lat)[2]
        del mid_lat
    return write(name, 500.0 + math.tan(math.radians(angle)) * d / height_unit, x0, y0, res, crs, unit)


def rows_of(path, rows=None):
    ds = gdal.Open(path)
    a = ds.ReadAsArray().astype("float64")
    ds = None
    return a[1:-1, 1:-1] if rows is None else a[rows, 1:-1]


def slope_of(path, name):
    fb = Feedback()
    info = drv.make_slope(path, os.path.join(TMP, name + "_s.tif"), feedback=fb)
    return info, fb


FEET = "+proj=tmerc +lat_0=0 +lon_0=45 +k=1 +x_0=500000 +y_0=0 +datum=WGS84 +units=ft +no_defs"
try:
    to_merc = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    to_feet = Transformer.from_crs("EPSG:4326", CRS.from_proj4(FEET), always_xy=True)
    cases = []
    for lat in (24.0, 30.0):
        for direction in ("east", "north"):
            for angle in (20.0, 45.0):
                cases.append((f"deg_{lat:g}_{direction}_{angle:g}", "EPSG:4326", 31.0, lat, 0.0003, angle, direction))
    for direction in ("east", "north"):
        cases.append((f"merc_{direction}", "EPSG:3857", *to_merc.transform(31.2, 30.0), 30.0, 20.0, direction))
        cases.append((f"utm_{direction}", "EPSG:32636", 320000.0, 3320000.0, 30.0, 20.0, direction))
        cases.append((f"feet_{direction}", FEET, *to_feet.transform(46.7, 24.7), 100.0, 20.0, direction))
    for name, crs, x0, y0, res, angle, direction in cases:
        info, fb = slope_of(plane(name, crs, x0, y0, res, angle, direction), name)
        a = rows_of(info["path"])
        check(abs(a.min() - angle) < 0.15 and abs(a.max() - angle) < 0.15,
              f"{name}: slope {a.min():.2f}..{a.max():.2f} (true {angle:g})")
        check(bool(fb.warnings) == name.startswith("feet"), f"{name}: unit warning {len(fb.warnings)}")

    # heights the raster declares in feet, on a foot system: no assumption to report
    p = plane("feet_ft", FEET, *to_feet.transform(46.7, 24.7), 100.0, 20.0, "north", height_unit=0.3048, unit="ft")
    info, fb = slope_of(p, "feet_ft")
    check(abs(info["mean"] - 20.0) < 0.15 and not fb.warnings, f"heights in feet: {info['mean']:.2f}")

    # no system: cells taken as metres, and said
    xx = np.tile(np.arange(40) * 10.0, (40, 1))
    info, fb = slope_of(write("nocrs", xx * math.tan(math.radians(20)), 0, 0, 10.0, None), "nocrs")
    check(abs(info["mean"] - 20.0) < 0.05 and len(fb.warnings) == 1 and info["notes"] == fb.warnings,
          f"no system: {info['mean']:.2f}, warned")

    # 16 degrees of latitude in one DEM: every row has its own east-west cell size
    p = plane("tall", "EPSG:4326", 39.9, 16.0, 0.01, 20.0, "east", size=(1600, 20))
    info, _fb = slope_of(p, "tall")
    for row in (1, 400, 800, 1200, 1598):
        a = rows_of(info["path"], [row])
        check(abs(a.mean() - 20.0) < 0.1, f"16 to 32 N, row {row}: {a.mean():.3f}")
    # every cell but GDAL's four extrapolated corners, so also the rows where two strips meet
    a = gdal.Open(info["path"]).ReadAsArray()[1:-1, :]
    check(np.abs(a - 20.0).max() < 0.15, f"no seam: {a.min():.3f}..{a.max():.3f}")

    # the hillshade of one north-facing plane is the same in degrees and in metres
    shades = {}
    for name, crs, x0, y0, res in (("hs_deg", "EPSG:4326", 31.2, 30.0, 0.0003),
                                   ("hs_utm", "EPSG:32636", 326000.0, 3320000.0, 30.0)):
        for direction in ("east", "north"):
            src = plane(name + direction, crs, x0, y0, res, 30.0, direction)
            out = drv.make_hillshade(src, os.path.join(TMP, name + direction + "_h.tif"))
            shades[(name, direction)] = rows_of(out).mean()
    for direction in ("east", "north"):
        a, b = shades[("hs_deg", direction)], shades[("hs_utm", direction)]
        check(abs(a - b) <= 3, f"hillshade {direction}: degrees {a:.1f}, metres {b:.1f}")

    # the hillshade card: ground units per height unit, not 1, on a DEM in degrees, Web Mercator or feet
    for name, expected in (("deg_30_north_20", 1 / math.sqrt(96486 * 110852)), ("merc_north", 1 / 0.866),
                           ("feet_north", 1 / 0.3048), ("utm_north", 1.0)):
        layer = QgsRasterLayer(os.path.join(TMP, name + ".tif"), name, "gdal")
        raster.apply(layer, "shade")
        z = layer.renderer().zFactor()
        check(abs(z / expected - 1) < 0.01, f"card {name}: z factor {z:.3g} (expected {expected:.3g})")
    # the same rule in the other places that shade or slope a DEM (they had one constant for degrees, 1 for the rest)
    from biruni.algorithms.terrain_style import style_terrain
    from biruni.arcpy_compat import sa

    for name in ("deg_30_east_20", "deg_24_north_20", "merc_north", "feet_east", "utm_east"):
        path = os.path.join(TMP, name + ".tif")
        a = np.ma.compressed(sa.Slope(path)._read())
        check(abs(a.mean() - 20.0) < 0.15, f"arcpy Slope {name}: {a.mean():.2f} (true 20)")
    a = np.ma.compressed(sa.Slope(os.path.join(TMP, "deg_30_north_20.tif"), z_factor=1 / 110852)._read())
    check(abs(a.mean() - 20.0) < 0.15, f"arcpy Slope with the script's own degree factor: {a.mean():.2f}")
    layer = QgsRasterLayer(os.path.join(TMP, "merc_north.tif"), "merc", "gdal")
    shade = style_terrain(layer)
    check(abs(shade.renderer().zFactor() * 0.866 - 1) < 0.01, "terrain colours: Web Mercator is not metres")

    # team computing offers the factor of the chosen DEM, and the box can hold it
    from biruni.team_compute import ui as team_ui

    deg = QgsRasterLayer(os.path.join(TMP, "deg_30_north_20.tif"), "deg", "gdal")
    QgsProject.instance().addMapLayer(deg)
    dlg = next(c for c in vars(team_ui).values() if isinstance(c, type) and hasattr(c, "_source_changed"))
    box = dlg(types.SimpleNamespace(iface=types.SimpleNamespace(mainWindow=lambda: None), team=None))
    box.task.setCurrentIndex(box.task.findData("slope"))
    box.source.setCurrentIndex(box.source.findData(deg.id()))
    box._source_changed()
    z = box.widgets["Z_FACTOR"].value()
    check(abs(z * math.sqrt(96486 * 110852) - 1) < 0.01, f"team computing: Z factor {z:.3g} for degrees")
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
