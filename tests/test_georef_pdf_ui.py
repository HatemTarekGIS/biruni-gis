"""Tests for interactive Georeference PDF click panel (reusing Place Image click tool), affine & projective
transforms, residual table, and GeoTIFF export.

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_georef_pdf_ui.py
"""
import os
import shutil
import sys
import tempfile

from osgeo import gdal
from PIL import Image, ImageDraw
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsRectangle
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtWidgets import QWidget

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

app = QgsApplication([], True)
app.initQgis()

from biruni import georef_pdf_ui as gpui, quick_align as qa  # noqa: E402
from biruni.algorithms import georef_pdf as gp  # noqa: E402

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_georef_ui_test_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class _Bar:
    def __init__(self):
        self.msgs = []

    def pushSuccess(self, title, text):  # noqa: N802
        self.msgs.append(text)

    def pushMessage(self, title, text, *a, **k):  # noqa: N802
        self.msgs.append(text)


class _Iface:
    def __init__(self):
        self.w = QWidget()
        self.bar = _Bar()
        self.canvas = QgsMapCanvas()
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:32637"))
        self.canvas.setExtent(QgsRectangle(500000, 2699800, 500400, 2700100))

    def mainWindow(self):  # noqa: N802
        return self.w

    def messageBar(self):  # noqa: N802
        return self.bar

    def mapCanvas(self):  # noqa: N802
        return self.canvas


class _Plugin:
    def __init__(self):
        self.iface = _Iface()


def make_test_pdf(path):
    img1 = Image.new("RGB", (400, 300), "white")
    draw = ImageDraw.Draw(img1)
    draw.rectangle([20, 20, 380, 280], outline=(30, 80, 120), width=4)
    img2 = Image.new("RGB", (400, 300), (245, 248, 250))
    img1.save(path, "PDF", resolution=72, save_all=True, append_images=[img2])
    return path


try:
    pdf_path = make_test_pdf(os.path.join(TMP, "plan.pdf"))

    # ---- 1. Affine fit with known outlier residual detection -----------------------------------------
    # True affine: X = 500000 + 0.5*px + 0.05*py,  Y = 2700000 - 0.02*px - 0.5*py
    def true_aff(px, py):
        return 500000.0 + 0.5 * px + 0.05 * py, 2700000.0 - 0.02 * px - 0.5 * py

    aff_pairs = [
        ((0, 0), true_aff(0, 0)),
        ((400, 0), true_aff(400, 0)),
        ((400, 300), true_aff(400, 300)),
        ((0, 300), true_aff(0, 300)),
    ]
    fit_a = gp.fit_control_points(aff_pairs, kind="affine", width=400, height=300)
    check(fit_a["kind"] == "affine" and fit_a["rms"] < 1e-6 and len(fit_a["rows"]) == 4,
          f"exact affine fit RMS={fit_a['rms']:.2e}")

    # Add a 5th point with a 10 m error -> detected as outlier (> 5 pixels = 2.5 m)
    mx5, my5 = true_aff(200, 150)
    noisy_pairs = aff_pairs + [((200, 150), (mx5 + 10.0, my5))]
    fit_noisy = gp.fit_control_points(noisy_pairs, kind="affine", width=400, height=300)
    check(fit_noisy["rms"] > 1.0 and fit_noisy["rows"][4]["outlier"],
          f"outlier point flagged in residual table (pt5 err={fit_noisy['rows'][4]['residual']:.2f} m)")

    # ---- 2. Projective fit & GeoTIFF write -----------------------------------------------------------
    # Mild perspective warp on 4 corners
    proj_pairs = [
        ((0, 0), (500000.0, 2700000.0)),
        ((400, 0), (500210.0, 2700010.0)),
        ((400, 300), (500190.0, 2699840.0)),
        ((0, 300), (500010.0, 2699850.0)),
    ]
    fit_p = gp.fit_control_points(proj_pairs, kind="projective", width=400, height=300)
    check(fit_p["kind"] == "projective" and fit_p["rms"] < 1e-6,
          f"projective fit exact on 4 points (RMS={fit_p['rms']:.2e})")

    # Collinear points refused honestly
    try:
        gp.fit_control_points([((0, 0), (0, 0)), ((100, 0), (50, 0)), ((200, 0), (100, 0))], kind="affine")
        check(False, "collinear points must fail")
    except ValueError as e:
        check("collinear" in str(e).lower(), f"collinear control points -> honest error ({e})")

    # Write projective GeoTIFF via georef_file
    out_proj = os.path.join(TMP, "plan_proj.tif")
    crs = QgsCoordinateReferenceSystem("EPSG:32637")
    gp.georef_file(pdf_path, 1, 72, proj_pairs, "projective", crs, out_proj)
    with gdal.ExceptionMgr(useExceptions=True):
        ds = gdal.Open(out_proj)
        gt = ds.GetGeoTransform()
        check(ds is not None and abs(gt[0] - 500000.0) < 5.0 and "32637" in ds.GetProjection(),
              f"projective PDF GeoTIFF valid at expected coordinates ({gt[:4]})")
        ds = None

    # ---- 3. Interactive GeorefPdfPanel reusing QuickAligner & AlignTool ------------------------------
    plug = _Plugin()
    aligner = gpui.start(plug, path=pdf_path, page=1, dpi=72)
    panel = aligner.panel
    check(aligner is not None and isinstance(panel, gpui.GeorefPdfPanel) and aligner.tool.two_point,
          "GeorefPdfPanel starts in point-picking mode reusing QuickAligner")

    # Initially 0 points -> Save button disabled
    check(not panel.save_btn.isEnabled() and panel.table.rowCount() == 0,
          "Save disabled until enough control points are picked")

    # Feed 4 clicked pairs (simulate picking corners)
    aligner.tool.pairs = list(proj_pairs)
    aligner.fit_pairs(aligner.tool.pairs)
    aligner.show_pairs(aligner.tool.pairs, None)
    check(panel.table.rowCount() == 4 and panel.save_btn.isEnabled(),
          f"residual table populated with 4 points and Save enabled (status: {panel.status_label.text()})")

    # Switch to Projective in combo -> RMS drops near 0
    panel.transform_combo.setCurrentIndex(3)
    check(panel._fit is not None and panel._fit["kind"] == "projective" and panel._fit["rms"] < 1e-5,
          f"switching combo to Projective recomputes residuals (RMS={panel._fit['rms']:.2e})")

    # Remove 1 point -> 3 points left -> Projective requires 4, so Save disables honestly
    aligner.tool.remove_pair(3)
    check(panel.table.rowCount() == 3 and not panel.save_btn.isEnabled() and "4" in panel.status_label.text(),
          f"removing 4th point disables projective save honestly ({panel.status_label.text()})")

    # Switch to Affine (needs 3) -> Save re-enables immediately
    panel.transform_combo.setCurrentIndex(2)
    check(panel.save_btn.isEnabled() and panel._fit["kind"] == "affine",
          "switching back to Affine with 3 points re-enables Save")

    # Closing cleans up temp folders
    tmp_dir, page_dir = aligner.tmp, aligner._page_dir
    aligner.close()
    check((not tmp_dir or not os.path.exists(tmp_dir)) and (not page_dir or not os.path.exists(page_dir)),
          "closing GeorefPdfPanel removes temporary preview folders")

finally:
    shutil.rmtree(TMP, ignore_errors=True)
    app.exitQgis()

print("ALL PASS" if not failures else f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
