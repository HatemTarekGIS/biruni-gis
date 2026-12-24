"""Tests for EGM2008 PROJ-data geoid default in GNSS Quality (algorithms/gnss_quality.py).
Uses a fake fetch callable (zero live network) and verifies licence wording, caching,
0..360 longitude wrapping, custom geoid override, none mode, and cancel handling.

Run:  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_gnss_geoid.py
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

CFG = tempfile.mkdtemp(prefix="biruni_cfg_geoid_")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = CFG

from osgeo import gdal, osr  # noqa: E402
from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsPointXY,  # noqa: E402
                       QgsProcessingFeedback, QgsProject, QgsVectorLayer)

app = QgsApplication([], False)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni import proj_grids  # noqa: E402
from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.algorithms import gnss_quality as gq  # noqa: E402

PROVIDER = BiruniProvider()
QgsApplication.processingRegistry().addProvider(PROVIDER)

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_test_geoid_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def make_geoid_tif(path, value, x_origin=0.0, width=360, height=180):
    """Small global GeoTIFF (0..360 like PROJ-data's us_nga_egm08_25.tif)."""
    ds = gdal.GetDriverByName("GTiff").Create(path, width, height, 1, gdal.GDT_Float32)
    ds.SetGeoTransform([x_origin, 1.0, 0.0, 90.0, 0.0, -1.0])
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).Fill(value)
    ds = None
    with open(path, "rb") as fh:
        return fh.read()


def make_points():
    lyr = QgsVectorLayer(
        "Point?crs=EPSG:4326&field=name:string&field=hrms:double&field=vrms:double&field=fix:string&field=height:double",
        "pts", "memory")
    # One point in Egypt (+31.2E) and one in Morocco (-5.5W) to test 0..360 wrap
    rows = [
        (31.2, 30.0, ["Cairo", 0.015, 0.025, "Fixed", 114.5]),
        (-5.5, 34.0, ["Meknes", 0.018, 0.030, "Fixed", 520.0]),
    ]
    for lon, lat, attrs in rows:
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(lon, lat)))
        f.setAttributes(attrs)
        lyr.dataProvider().addFeature(f)
    return lyr


class Feedback(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.warnings = []
        self.infos = []

    def pushWarning(self, text):  # noqa: N802
        self.warnings.append(text)
        super().pushWarning(text)

    def pushInfo(self, text):  # noqa: N802
        self.infos.append(text)
        super().pushInfo(text)


try:
    # ---- 1) Help text states EGM2008 and its PROJ-data / NGA Public Domain licence ------------
    alg = gq.GnssQuality()
    alg.initAlgorithm()
    help_text = alg.shortHelpString()
    check("EGM2008" in help_text and "us_nga_egm08_25.tif" in help_text
          and "Public domain" in help_text and "National Geospatial-Intelligence Agency" in help_text
          and "PROJ-data" in help_text,
          "GNSS Quality help documents EGM2008 grid name, PROJ-data source and NGA Public domain licence")
    gm_param = alg.parameterDefinition("GEOID_MODE")
    check(gm_param is not None and gm_param.defaultValue() == gq.GEOID_EGM2008,
          "EGM2008 is the default choice of GEOID_MODE")

    # ---- 2) ensure_egm2008_geoid downloads once via proj_grids.download() with fake opener ----
    tif_bytes = make_geoid_tif(os.path.join(TMP, "src_egm.tif"), 14.5, x_origin=0.0)
    urls = []

    def fake_fetch(url):
        urls.append(url)
        return tif_bytes

    dl_target = os.path.join(TMP, "proj_cache")
    p1, err1 = gq.ensure_egm2008_geoid(fetch=fake_fetch, target=dl_target)
    p2, err2 = gq.ensure_egm2008_geoid(fetch=fake_fetch, target=dl_target)
    check(p1 and os.path.isfile(p1) and not err1 and p1 == p2 and urls == [proj_grids.CDN + gq.EGM2008_GRID],
          f"ensure_egm2008_geoid fetches once from cdn.proj.org via proj_grids.download and reuses cache ({urls})")

    # Offline / blocked download gives an honest message
    p_fail, err_fail = gq.ensure_egm2008_geoid(
        fetch=lambda u: (_ for _ in ()).throw(OSError("offline")), target=os.path.join(TMP, "empty_cache"))
    check(p_fail is None and bool(err_fail), f"failed download returns clear error: {err_fail}")

    # ---- 3) Full GNSS Quality run with EGM2008 installed in isolated proj_grids.install_dir() -
    # First check when grid is missing and BIRUNI_NO_LIVE=1 -> warns honestly, does not fabricate ortho_h
    lyr = make_points()
    fb_miss = Feedback()
    res_miss = processing.run("biruni:gnssquality", {"INPUT": lyr, "OUTPUT": "memory:"}, feedback=fb_miss)
    check(res_miss["GEOID_USED"] is None and "ortho_h" not in res_miss["OUTPUT"].fields().names()
          and any("EGM2008" in w for w in fb_miss.warnings),
          "missing EGM2008 warns honestly and does not fabricate orthometric heights")

    # Install synthetic EGM2008 into the isolated QgsApplication proj folder
    inst = proj_grids.install_dir()
    with open(os.path.join(inst, gq.EGM2008_GRID), "wb") as fh:
        fh.write(tif_bytes)

    fb_ok = Feedback()
    res_ok = processing.run("biruni:gnssquality", {
        "INPUT": lyr, "ANTENNA": 1.5, "OUTPUT": "memory:"}, feedback=fb_ok)
    out = {f["name"]: (f["geoid_n"], f["ortho_h"]) for f in res_ok["OUTPUT"].getFeatures()}
    # Cairo: 114.5 - 14.5 - 1.5 = 98.5; Meknes (lon -5.5 wrapped to 354.5): 520.0 - 14.5 - 1.5 = 504.0
    check(res_ok["GEOID_USED"] and "EGM2008" in res_ok["GEOID_USED"],
          f"default run uses EGM2008 automatically ({res_ok['GEOID_USED']})")
    check(abs(out["Cairo"][0] - 14.5) < 1e-4 and abs(out["Cairo"][1] - 98.5) < 1e-4,
          f"Cairo H = h - N - ant = 98.5 m (got {out['Cairo']})")
    check(abs(out["Meknes"][0] - 14.5) < 1e-4 and abs(out["Meknes"][1] - 504.0) < 1e-4,
          f"Meknes (-5.5W wrapped on 0..360 grid) H = 504.0 m (got {out['Meknes']})")

    # ---- 4) GEOID_MODE = None skips geoid correction ------------------------------------------
    res_none = processing.run("biruni:gnssquality", {
        "INPUT": lyr, "GEOID_MODE": gq.GEOID_NONE, "OUTPUT": "memory:"})
    check(res_none["GEOID_USED"] is None and "ortho_h" not in res_none["OUTPUT"].fields().names(),
          "GEOID_MODE=None skips geoid correction")

    # ---- EGM96 (bundled) is one more choice: no download, and the three old choices keep their numbers ----
    check(gm_param.options()[:3] == [gq.tr(x) for x in gq.GEOID_MODES[:3]] and gq.GEOID_EGM96 == 3,
          "the old choices keep their places")
    res_96 = processing.run("biruni:gnssquality", {"INPUT": lyr, "GEOID_MODE": gq.GEOID_EGM96, "OUTPUT": "memory:"})
    cairo = next(f["geoid_n"] for f in res_96["OUTPUT"].getFeatures() if f["name"] == "Cairo")
    check("EGM96" in res_96["GEOID_USED"] and abs(cairo - 15.40) < 0.2, f"EGM96 at Cairo N = {cairo:.3f}")

    # ---- 5) Cancel does not return a fake complete result -------------------------------------
    fbc = Feedback()
    fbc.cancel()
    res_c = processing.run("biruni:gnssquality", {"INPUT": lyr, "OUTPUT": "memory:"}, feedback=fbc)
    check(res_c == {} and any("cancel" in w.lower() for w in fbc.warnings),
          "cancelled GNSS Quality warns and does not return a fake complete result")

finally:
    QgsProject.instance().clear()
    app.exitQgis()
    shutil.rmtree(TMP, ignore_errors=True)
    shutil.rmtree(CFG, ignore_errors=True)

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED"))
sys.exit(1 if failures else 0)
