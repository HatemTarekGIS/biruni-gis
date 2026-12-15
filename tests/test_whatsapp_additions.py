"""Tests for WhatsApp Locations additions:
- project-area lat/lon swap warning and longitude-first fix (even with no map links in chat),
- UTM and ITM coordinates typed in messages,
- privacy option leaving out sender names and message text,
- empty/broken input refusal.

Run:  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_whatsapp_additions.py
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

CFG = tempfile.mkdtemp(prefix="biruni_cfg_wa_")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = CFG

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature,  # noqa: E402
                       QgsGeometry, QgsPointXY, QgsProcessingContext, QgsProcessingFeedback, QgsProject,
                       QgsVectorLayer)

app = QgsApplication([], False)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.algorithms import whatsapp_locations as wa  # noqa: E402

PROVIDER = BiruniProvider()
QgsApplication.processingRegistry().addProvider(PROVIDER)

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_test_wa_")
WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")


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
        super().pushWarning(text)


try:
    # ---- 1) Project-area swap warning with NO map links in chat -------------------------------
    prj = QgsProject.instance()
    prj.clear()
    # Add a project layer in Riyadh (~24.71N, 46.68E)
    riyadh_lyr = QgsVectorLayer("Point?crs=EPSG:4326&field=id:int", "riyadh_site", "memory")
    for i, (lo, la) in enumerate(((46.67, 24.71), (46.69, 24.72))):
        f = QgsFeature(riyadh_lyr.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(lo, la)))
        f.setAttributes([i])
        riyadh_lyr.dataProvider().addFeature(f)
    prj.addMapLayer(riyadh_lyr)

    swapped_only_chat = (
        "15/12/2026, 10:00 - Khaled: 46.6753, 24.7136 pole A\n"
        "15/12/2026, 10:05 - Mona: 46.6810, 24.7200 pole B\n"
    )
    sw_path = os.path.join(TMP, "swapped_only.txt")
    with open(sw_path, "w", encoding="utf-8") as fh:
        fh.write(swapped_only_chat)

    ctx = QgsProcessingContext()
    ctx.setProject(prj)
    fb = Feedback()
    res = processing.run("biruni:whatsapplocations", {"INPUT": sw_path, "OUTPUT": "memory:"},
                         context=ctx, feedback=fb)
    check(res["SWAP_SUSPECT_COUNT"] == 2 and any("longitude first" in w.lower() for w in fb.warnings),
          f"typed-only chat swapped for project area triggers warning offering fix ({res['SWAP_SUSPECT_COUNT']} suspects)")

    # Applying the offered LON_FIRST fix lands in Riyadh
    fb2 = Feedback()
    res_fix = processing.run("biruni:whatsapplocations", {
        "INPUT": sw_path, "LON_FIRST": True, "OUTPUT": "memory:"}, context=ctx, feedback=fb2)
    pts_fix = [f.geometry().asPoint() for f in res_fix["OUTPUT"].getFeatures()]
    check(res_fix["SWAP_SUSPECT_COUNT"] == 0 and all(46.6 < p.x() < 46.8 and 24.6 < p.y() < 24.8 for p in pts_fix),
          "LON_FIRST fix puts swapped coordinates into Riyadh")

    # ---- 2) UTM and ITM coordinates typed in messages -----------------------------------------
    # Known reference coordinates via QGIS transform
    xf_utm38 = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:32638"), WGS84, prj.transformContext())
    ref_utm38 = xf_utm38.transform(QgsPointXY(674000.0, 2733000.0))
    xf_utm36 = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:32636"), WGS84, prj.transformContext())
    ref_utm36 = xf_utm36.transform(QgsPointXY(330000.0, 3325000.0))
    xf_itm_il = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:2039"), WGS84, prj.transformContext())
    ref_itm_il = xf_itm_il.transform(QgsPointXY(219500.0, 631800.0))
    xf_itm_ie = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:2157"), WGS84, prj.transformContext())
    ref_itm_ie = xf_itm_ie.transform(QgsPointXY(715900.0, 734700.0))

    grid_chat = (
        "15/12/2026, 09:00 - Ali: UTM 38N 674000 2733000 valve box\n"
        "15/12/2026, 09:05 - Omar: 36N E:330000 N:3325000 Cairo benchmark\n"
        "15/12/2026, 09:10 - Rami: ITM 219500 631800 corner stone\n"
        "15/12/2026, 09:15 - Liam: ITM 715900 734700 Dublin station\n"
        "15/12/2026, 09:20 - Ali: ٣٨ شمال ٦٧٤٠٠٠ ٢٧٣٣٠٠٠ عمود\n"
        "15/12/2026, 09:25 - Ali: total price 125000 for 380000 items\n"
    )
    pts, info = wa.extract(grid_chat)
    check(len(pts) == 5, f"5 UTM/ITM locations parsed (plain numbers ignored), got {len(pts)}")
    check(abs(pts[0]["lat"] - ref_utm38.y()) < 1e-5 and abs(pts[0]["lon"] - ref_utm38.x()) < 1e-5
          and pts[0]["coord_kind"] == "utm" and pts[0]["context"] == "valve box",
          f"UTM 38N parsed accurately ({pts[0]['lat']:.5f}, {pts[0]['lon']:.5f}, ctx={pts[0]['context']!r})")
    check(abs(pts[1]["lat"] - ref_utm36.y()) < 1e-5 and abs(pts[1]["lon"] - ref_utm36.x()) < 1e-5
          and pts[1]["context"] == "Cairo benchmark",
          "UTM 36N with E:/N: labels parsed accurately")
    check(abs(pts[2]["lat"] - ref_itm_il.y()) < 1e-5 and abs(pts[2]["lon"] - ref_itm_il.x()) < 1e-5
          and pts[2]["coord_kind"] == "itm" and pts[2]["context"] == "corner stone",
          f"Israeli ITM (EPSG:2039) parsed accurately ({pts[2]['lat']:.5f}, {pts[2]['lon']:.5f})")
    check(abs(pts[3]["lat"] - ref_itm_ie.y()) < 1e-5 and abs(pts[3]["lon"] - ref_itm_ie.x()) < 1e-5
          and pts[3]["coord_kind"] == "itm",
          f"Irish ITM (EPSG:2157) parsed accurately ({pts[3]['lat']:.5f}, {pts[3]['lon']:.5f})")
    check(abs(pts[4]["lat"] - ref_utm38.y()) < 1e-5 and abs(pts[4]["lon"] - ref_utm38.x()) < 1e-5,
          "Arabic-digit UTM (٣٨ شمال) parsed accurately")

    # ---- 3) Privacy option: leave out sender names and message text ---------------------------
    gp = os.path.join(TMP, "grid_chat.txt")
    with open(gp, "w", encoding="utf-8") as fh:
        fh.write(grid_chat + "15/12/2026, 09:30 - SecretPerson: https://maps.app.goo.gl/xyz123\n")
    fb_priv = Feedback()
    res_priv = processing.run("biruni:whatsapplocations", {
        "INPUT": gp, "OMIT_PRIVATE": True, "OUTPUT": "memory:"}, context=ctx, feedback=fb_priv)
    fnames = res_priv["OUTPUT"].fields().names()
    check(res_priv["POINT_COUNT"] == 5 and "sender" not in fnames and "message" not in fnames and "context" not in fnames,
          f"OMIT_PRIVATE removes sender, message and context columns ({fnames})")
    check(not any("SecretPerson" in w for w in fb_priv.warnings),
          "OMIT_PRIVATE also leaves sender names out of log warnings")

    # ---- 4) Empty / non-chat input refused ----------------------------------------------------
    bad = os.path.join(TMP, "not_chat.txt")
    with open(bad, "w", encoding="utf-8") as fh:
        fh.write("hello world\nno timestamps here\n")
    try:
        processing.run("biruni:whatsapplocations", {"INPUT": bad, "OUTPUT": "memory:"})
        check(False, "non-chat file raises error")
    except Exception:  # noqa: BLE001
        check(True, "non-chat file fails honestly")

finally:
    QgsProject.instance().clear()
    app.exitQgis()
    shutil.rmtree(TMP, ignore_errors=True)
    shutil.rmtree(CFG, ignore_errors=True)

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED"))
sys.exit(1 if failures else 0)
