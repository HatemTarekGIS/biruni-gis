"""Tests for the GNSS post-processing dialog (gnsspp/dialog.py) and RINEX rover support.

Run:  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_gnss_post_dialog.py
"""
import math
import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, HERE)

CFG = tempfile.mkdtemp(prefix="biruni_cfg_gnss_")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = CFG

from qgis.core import QgsApplication, QgsProject, QgsVectorLayer  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.gnsspp import dialog as gd  # noqa: E402
from biruni.gnsspp import products, rawlog, rinex, rtklib, solve  # noqa: E402
from biruni.project import create_folder_structure  # noqa: E402
import gnss_synth as gs  # noqa: E402

PROVIDER = BiruniProvider()
QgsApplication.processingRegistry().addProvider(PROVIDER)

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_test_gnss_dlg_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def wait_until(pred, timeout=30.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.processEvents()
        if pred():
            return True
        time.sleep(0.02)
    return bool(pred())


try:
    # ---- base coordinate validation -----------------------------------------------------------
    check(gd.parse_base_llh("", "", "") is None, "blank base coordinates -> None")
    check(gd.parse_base_llh("24.7136", "46.6753", "610.5") == (24.7136, 46.6753, 610.5),
          "valid base coordinates parsed")
    for bad in (("24.7136", "46.6753", ""), ("24.7", "", ""), ("95.0", "46.0", "0"), ("abc", "46.0", "0")):
        try:
            gd.parse_base_llh(*bad)
            check(False, f"invalid base coords {bad} raised ValueError")
        except ValueError:
            check(True, f"invalid base coords {bad} refused")

    # ---- the base height given above sea level (review 12-24, L09 D3) ---------------------------
    from osgeo import gdal

    grid = os.path.join(TMP, "geoid.tif")          # N = 2 + 0.5 * lon - lat, linear: bilinear sampling is exact
    ds = gdal.GetDriverByName("GTiff").Create(grid, 360, 180, 1, gdal.GDT_Float32)
    ds.SetGeoTransform([0.0, 1.0, 0.0, 90.0, 0.0, -1.0])
    import numpy as np

    gx, gy = np.meshgrid(np.arange(360) + 0.5, 90.0 - np.arange(180) - 0.5)
    ds.GetRasterBand(1).WriteArray((2 + 0.5 * gx - gy).astype("float32"))
    ds = None
    from biruni import proj_grids
    from biruni.algorithms.gnss_quality import EGM2008_GRID

    real_installed = proj_grids.installed_grids
    proj_grids.installed_grids = lambda: {EGM2008_GRID: grid}
    got = gd.geoid_separation(24.7136, 46.6753, offline=True)
    check(abs(got - (2 + 0.5 * 46.6753 - 24.7136)) < 1e-4, f"geoid height read from the grid ({got:.4f})")
    proj_grids.installed_grids = lambda: {}
    fallback = gd.geoid_separation(24.7136, 46.6753, offline=True)     # the bundled EGM96 grid answers, and says so
    check(fallback is not None and fallback.model == "egm96" and abs(fallback + 7.6) < 0.2,
          f"no EGM2008 offline -> EGM96, named ({fallback})")
    from biruni.crs import heights

    real_path = heights.grid_path
    heights.grid_path = lambda *a: None
    check(gd.geoid_separation(24.7136, 46.6753, offline=True) is None, "no grid at all -> None, not zero")
    heights.grid_path = real_path
    proj_grids.installed_grids = real_installed

    seen = []

    def spy_solver(**kw):
        seen.append(kw["base_llh"])
        raise solve.SolveError("no_solutions", "spy")

    base_file = os.path.join(TMP, "base.txt")
    with open(base_file, "w", encoding="utf-8") as fh:
        fh.write(gs.Sim(start=(2448, 302400.0), n=30, systems="G").raw_text())
    real_locate = rtklib.locate
    rtklib.locate = lambda download=False, progress=None: "fake.exe"
    try:
        for n_value, kind, expected in ((-12.5, 1, 598.0), (-12.5, 0, 610.5), (None, 1, None)):
            seen.clear()
            task = gd.GnssSolveTask([base_file], base_path=base_file, base_llh=(24.7, 46.6, 610.5),
                                    solver=spy_solver, sea_level=bool(kind), geoid=lambda *a, **k: n_value)
            task.run()
            if expected is None:
                check(not seen and task.error_code == "no_geoid", "no geoid grid: refused, not solved with H as h")
            else:
                check(seen and abs(seen[0][2] - expected) < 1e-9, f"height kind {kind}: the solver gets {expected}")
        dlg = gd.GnssPostDialog()
        dlg.rover_edit.setText(base_file)
        dlg.base_check.setChecked(True)
        dlg.start_solve()
        check(dlg._task is None and dlg.banner.objectName() == "RefusedBanner",
              "base ticked without a base file: asked, not solved without it")
        dlg.close()
    finally:
        rtklib.locate = real_locate

    # ---- products.py https & size limit guards ------------------------------------------------
    try:
        products._download("http://example.com/file.gz", os.path.join(TMP, "x.gz"))
        check(False, "non-https URL refused")
    except products.ProductError as e:
        check("https" in str(e).lower(), f"non-https URL refused: {e}")

    class BigFakeResp:
        length = 200 * 1024 * 1024

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self, n):
            return b"x" * n

    try:
        products._download("https://igs.bkg.bund.de/test.rnx", os.path.join(TMP, "big.rnx"),
                           opener=lambda req, timeout=10: BigFakeResp(), max_bytes=1024)
        check(False, "oversized product download refused")
    except products.ProductError as e:
        check("limit" in str(e).lower() or "larger" in str(e).lower(), f"oversized download refused: {e}")

    # ---- synthetic raw log + RINEX rover inspection -------------------------------------------
    sim = gs.Sim(start=(2448, 302400.0), n=30, systems="GREC", troposphere=True, noise_m=1.0, seed=9)
    raw_path = os.path.join(TMP, "phone_log.txt")
    with open(raw_path, "w", encoding="utf-8") as fh:
        fh.write(sim.raw_text())
    nav_path = os.path.join(TMP, "brdc.nav")
    with open(nav_path, "w", encoding="utf-8") as fh:
        fh.write(sim.nav_text())
    rnx_path = os.path.join(TMP, "rover.obs")
    rinex.convert(rawlog.parse_file(raw_path), rnx_path)
    check(solve.is_rinex_obs(rnx_path) and not solve.is_rinex_obs(raw_path),
          "is_rinex_obs distinguishes RINEX observation files from raw phone logs")
    rs = solve.rinex_summary(rnx_path)
    check(rs["n_epochs"] == 30 and rs["duration_s"] > 20 and "G" in rs["systems"],
          f"rinex_summary reads epochs/duration/systems: {rs['n_epochs']} epochs, {rs['systems']}")

    # ---- real RTKLIB end-to-end through GnssPostDialog (raw log + RINEX) ----------------------
    if rtklib.locate(download=False):
        # 1) RINEX rover through solve.improve directly (including non-ASCII path!)
        ar_dir = os.path.join(TMP, "تجربة_عربي")
        os.makedirs(ar_dir, exist_ok=True)
        ar_rnx = os.path.join(ar_dir, "رصد.obs")
        shutil.copyfile(rnx_path, ar_rnx)
        res_rnx = solve.improve(rover_obs=ar_rnx, manual_nav=nav_path, offline=True, use_products=False,
                                preset_overrides={"pos1-ionoopt": "off"})
        err_m = math.hypot((res_rnx["lat"] - sim.rx_llh[0]) * 110540,
                           (res_rnx["lon"] - sim.rx_llh[1]) * 111320 * math.cos(math.radians(sim.rx_llh[0])))
        check(res_rnx["ok"] and err_m < 2.0 and res_rnx["r95"] == 2 * res_rnx["r68"],
              f"RINEX rover in Arabic folder solved accurately (err {err_m:.2f} m, r68={res_rnx['r68']:.2f} m)")
        shutil.rmtree(os.path.dirname(res_rnx["files"]["pos"]), ignore_errors=True)

        # 2) Dialog QgsTask run with raw phone log
        dlg = gd.GnssPostDialog()
        dlg.rover_edit.setText(raw_path)
        dlg.nav_edit.setText(nav_path)
        dlg.offline_box.setChecked(True)
        before_tmp = {d for d in os.listdir(tempfile.gettempdir()) if d.startswith("biruni_gnss_")}
        dlg.start_solve()
        done = wait_until(lambda: dlg._task is None and not dlg.result_card.isHidden(), timeout=30.0)
        after_tmp = {d for d in os.listdir(tempfile.gettempdir()) if d.startswith("biruni_gnss_")}
        check(done and dlg._result is not None and dlg._result["ok"],
              "GnssPostDialog QgsTask computes position from raw phone log")
        check(after_tmp == before_tmp, "GnssSolveTask cleans up its temporary work folder")
        check(dlg.add_btn.isEnabled() and f"{dlg._result['r68']:.2f}" in dlg._fields["accuracy"].text()
              and f"{dlg._result['r95']:.2f}" in dlg._fields["accuracy"].text(),
              "result card displays exact r68/r95 from estimate() and enables Add as a point")

        # 3) Add as a point into a real project GeoPackage and check with GNSS Quality
        prj_root, qgz, gpkg = create_folder_structure(TMP, "SurveyProj")
        prj = QgsProject.instance()
        prj.clear()
        prj.read(qgz)
        dlg.point_name.setText("BM-01")
        dlg.add_as_point()
        gpkg_lyr = QgsVectorLayer(f"{gpkg}|layername={gd.TABLE_NAME}", "check", "ogr")
        check(gpkg_lyr.isValid() and gpkg_lyr.featureCount() == 1,
              "Add as a point writes into the project GeoPackage")
        feat = next(gpkg_lyr.getFeatures())
        check(feat["name"] == "BM-01" and abs(feat["h_acc_r68_m"] - dlg._result["r68"]) < 1e-3
              and abs(feat["acc95_m"] - dlg._result["r95"]) < 1e-3
              and feat["solution_status"] == "Single" and feat["epochs_used"] > 0,
              f"GeoPackage point stores all quality columns (r68={feat['h_acc_r68_m']}, r95={feat['acc95_m']})")
        gq_res = processing.run("biruni:gnssquality", {"INPUT": gpkg_lyr, "MAX_H": 20.0, "MAX_V": 0.0,
                                                       "MIN_FIX": 0, "GEOID_MODE": 2, "OUTPUT": "memory:"})
        check(gq_res["TOTAL"] == 1 and gq_res["PASSED"] == 1,
              "post-processed point layer works directly with GNSS Quality")
        dlg.close()
    else:
        print("SKIP real rnx2rtkp.exe not present in engine/tools/rtklib")

    # ---- RTKLIB download consent gate (no download without agreement) -------------------------
    real_locate = rtklib.locate
    calls = []

    def fake_locate(download=False, progress=None):
        calls.append(download)
        return "/fake/rnx2rtkp.exe" if download else None

    def fake_solver(**kw):
        return {
            "ok": True, "method": "code", "label": "Code", "path": "code", "path_reason": "test",
            "lat": 24.7136, "lon": 46.6753, "alt": 612.0, "r68": 1.8, "r95": 3.6,
            "n_eff": 4.0, "n_epochs": 30, "n_used": 28, "duration_s": 30.0,
            "sigma_h": 1.1, "sigma_u": 2.4, "quality": {5: 28},
            "dist_to_phone_m": 2.1, "agreement": {"ok": True, "checked": True, "dist_m": 2.1, "allowed_m": 18.6},
            "refused": None, "phone": {"lat": 24.7136, "lon": 46.6753, "acc": 5.0},
            "gnss_class": "C", "systems": "GREC", "warnings": [], "nav_source": "manual", "products": "",
            "stats": {}, "first_gps_s": 0.0, "last_gps_s": 30.0, "files": {}, "uncalibrated": True,
        }

    rtklib.locate = fake_locate
    try:
        # User declines download -> locate(download=True) is NEVER called
        dlg_no = gd.GnssPostDialog(confirm_download=lambda: False, solver=fake_solver)
        dlg_no.rover_edit.setText(raw_path)
        dlg_no.start_solve()
        check(calls == [False] and dlg_no._task is None, "declining RTKLIB download never calls locate(download=True)")
        dlg_no.close()

        # User agrees -> locate(download=True) IS called inside the task
        calls.clear()
        dlg_yes = gd.GnssPostDialog(confirm_download=lambda: True, solver=fake_solver)
        dlg_yes.rover_edit.setText(raw_path)
        dlg_yes.start_solve()
        done = wait_until(lambda: dlg_yes._task is None and not dlg_yes.result_card.isHidden(), timeout=10.0)
        check(done and True in calls and dlg_yes._result is not None and dlg_yes._result["ok"],
              f"agreeing to RTKLIB download calls locate(download=True) ({calls})")
        dlg_yes.close()
    finally:
        rtklib.locate = real_locate

    # ---- Refused result + empty/broken input + cancel -----------------------------------------
    refused_res = fake_solver()
    refused_res["ok"] = False
    refused_res["dist_to_phone_m"] = 620.5
    refused_res["agreement"] = {"ok": False, "checked": True, "dist_m": 620.5, "allowed_m": 18.6}
    refused_res["refused"] = solve.REFUSED
    dlg_ref = gd.GnssPostDialog()
    dlg_ref.show_result(refused_res)
    check(not dlg_ref.add_btn.isEnabled() and "620.5" in dlg_ref.banner.text()
          and dlg_ref.banner.objectName() == "RefusedBanner",
          "refused result explains disagreement in plain words and disables Add as a point")
    try:
        gd.add_result_point(refused_res)
        check(False, "add_result_point refuses unaccepted result")
    except ValueError:
        check(True, "add_result_point refuses unaccepted result")
    dlg_ref.close()

    # Empty / broken input -> error, never green success
    broken = os.path.join(TMP, "broken.txt")
    with open(broken, "w", encoding="utf-8") as fh:
        fh.write("not a gnss log at all\n")
    dlg_bad = gd.GnssPostDialog()
    dlg_bad.rover_edit.setText(broken)
    dlg_bad.start_solve()
    done = wait_until(lambda: dlg_bad._task is None and not dlg_bad.result_card.isHidden(), timeout=10.0)
    check(done and dlg_bad._result is None and not dlg_bad.add_btn.isEnabled()
          and dlg_bad.banner.objectName() == "RefusedBanner",
          f"broken input shows honest error, never green success: {dlg_bad.banner.text()}")
    dlg_bad.close()

    # Cancel stops the task cleanly
    def slow_solver(**kw):
        cb = kw.get("cancelled")
        for _ in range(100):
            if cb and cb():
                raise solve.SolveError("cancelled", "cancelled")
            time.sleep(0.05)
        return fake_solver()

    dlg_c = gd.GnssPostDialog(solver=slow_solver)
    dlg_c.rover_edit.setText(raw_path)
    dlg_c.start_solve()
    time.sleep(0.1)
    dlg_c.cancel_solve()
    done = wait_until(lambda: dlg_c._task is None and not dlg_c.result_card.isHidden(), timeout=10.0)
    check(done and dlg_c._result is None and "cancel" in dlg_c.banner.text().lower(),
          f"Cancel stops the QgsTask cleanly: {dlg_c.banner.text()}")
    dlg_c.close()

finally:
    QgsProject.instance().clear()
    app.exitQgis()
    shutil.rmtree(TMP, ignore_errors=True)
    shutil.rmtree(CFG, ignore_errors=True)

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED"))
sys.exit(1 if failures else 0)
