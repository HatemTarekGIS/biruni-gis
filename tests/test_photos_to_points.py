"""Tests for Geotagged photos to points (algorithms/photos_to_points.py):
folder and WhatsApp ZIP export, EXIF lat/lon/alt/direction/time, missing-GPS reporting, and unsafe ZIP refusal.

Run:  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_photos_to_points.py
"""
import os
import shutil
import sys
import tempfile
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

CFG = tempfile.mkdtemp(prefix="biruni_cfg_photos_")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = CFG

from PIL import Image  # noqa: E402
from PIL.TiffImagePlugin import IFDRational  # noqa: E402
from qgis.core import QgsApplication, QgsProcessingFeedback, QgsProject  # noqa: E402

app = QgsApplication([], False)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider  # noqa: E402

PROVIDER = BiruniProvider()
QgsApplication.processingRegistry().addProvider(PROVIDER)

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_test_photos_")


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


def _to_dms(val):
    v = abs(val)
    d = int(v)
    m = int((v - d) * 60)
    s = (v - d - m / 60.0) * 3600.0
    return (IFDRational(d, 1), IFDRational(m, 1), IFDRational(int(round(s * 1000)), 1000))


def make_photo(path, lat=None, lon=None, alt=None, direction=None, dir_ref="T",
               taken="2026:05:10 14:30:15", make="TestCam", model="FieldPro"):
    img = Image.new("RGB", (32, 24), (20, 120, 110))
    exif = img.getexif()
    if make:
        exif[0x010F] = make
    if model:
        exif[0x0110] = model
    if taken:
        exif[0x0132] = taken
    if lat is not None and lon is not None:
        gps = {
            1: "N" if lat >= 0 else "S",
            2: _to_dms(lat),
            3: "E" if lon >= 0 else "W",
            4: _to_dms(lon),
        }
        if alt is not None:
            gps[5] = 1 if alt < 0 else 0
            gps[6] = IFDRational(int(round(abs(alt) * 10)), 10)
        if direction is not None:
            gps[16] = dir_ref
            gps[17] = IFDRational(int(round(direction * 10)), 10)
        exif[0x8825] = gps
    img.save(path, "JPEG", exif=exif.tobytes())


try:
    # ---- Folder with geotagged, non-geotagged (including subfolder) and corrupt photo ---------
    folder = os.path.join(TMP, "site_photos")
    sub = os.path.join(folder, "sub")
    os.makedirs(sub, exist_ok=True)
    p1 = os.path.join(folder, "cairo.jpg")
    p2 = os.path.join(sub, "dead_sea.jpg")
    p3 = os.path.join(folder, "no_gps.jpg")
    p4 = os.path.join(folder, "broken.jpg")
    make_photo(p1, lat=30.0444, lon=31.2357, alt=45.5, direction=135.5, dir_ref="T",
               taken="2026:05:10 14:30:15", make="Samsung", model="S24")
    make_photo(p2, lat=-33.8688, lon=-151.2093, alt=-12.3, direction=270.0, dir_ref="M",
               taken="2026:05:11 09:15:00")
    make_photo(p3)  # no GPS
    with open(p4, "wb") as fh:
        fh.write(b"not a valid jpeg")

    fb = Feedback()
    res = processing.run("biruni:photostopoints", {
        "FOLDER": folder, "RECURSIVE": True, "OUTPUT": "memory:", "MISSING": "memory:"}, feedback=fb)
    feats = {f["filename"]: f for f in res["OUTPUT"].getFeatures()}
    check(res["PHOTO_COUNT"] == 2 and res["NO_GPS_COUNT"] == 2 and res["UNREADABLE_COUNT"] == 1
          and res["TOTAL_SCANNED"] == 4,
          f"folder scan counts exact: {res['PHOTO_COUNT']} ok, {res['NO_GPS_COUNT']} missing, {res['UNREADABLE_COUNT']} broken")
    c = feats["cairo.jpg"]
    check(abs(c["lat"] - 30.0444) < 1e-4 and abs(c["lon"] - 31.2357) < 1e-4
          and abs(c["altitude_m"] - 45.5) < 0.1 and abs(c["direction_deg"] - 135.5) < 0.1
          and c["direction_ref"] == "T" and c["camera"] == "Samsung S24"
          and c["taken_at"].toString("yyyy-MM-dd HH:mm:ss") == "2026-05-10 14:30:15",
          f"EXIF lat/lon/alt/direction/time/camera extracted accurately")
    d = feats["dead_sea.jpg"]
    check(abs(d["lat"] + 33.8688) < 1e-4 and abs(d["lon"] + 151.2093) < 1e-4
          and abs(d["altitude_m"] + 12.3) < 0.1 and d["direction_ref"] == "M",
          "S/W hemisphere and below-sea-level altitude handled accurately")
    miss_names = {f["filename"] for f in res["MISSING"].getFeatures()}
    check(miss_names == {"no_gps.jpg", "broken.jpg"}
          and any("no_gps.jpg" in w for w in fb.warnings) and any("broken.jpg" in w for w in fb.warnings),
          f"missing and broken photos are listed in warnings and MISSING table: {miss_names}")

    # Non-recursive skips subfolder
    res_nr = processing.run("biruni:photostopoints", {
        "FOLDER": folder, "RECURSIVE": False, "OUTPUT": "memory:"})
    check(res_nr["PHOTO_COUNT"] == 1 and res_nr["TOTAL_SCANNED"] == 3,
          "RECURSIVE=False stays in the top folder")

    # ---- WhatsApp ZIP export (with _chat.txt + geotagged + non-geotagged photos) --------------
    wa_zip = os.path.join(TMP, "WhatsApp Chat.zip")
    with zipfile.ZipFile(wa_zip, "w") as z:
        z.writestr("_chat.txt", "10/05/2026, 14:30 - Ahmed: Site photos\n")
        z.write(p1, "DOC-20260510-WA0001.jpg")
        z.write(p3, "IMG-20260510-WA0002.jpg")
    before_tmp = {d for d in os.listdir(tempfile.gettempdir()) if d.startswith("biruni_photos_")}
    fb_z = Feedback()
    res_z = processing.run("biruni:photostopoints", {
        "ZIP_FILE": wa_zip, "OUTPUT": "memory:", "MISSING": "memory:"}, feedback=fb_z)
    after_tmp = {d for d in os.listdir(tempfile.gettempdir()) if d.startswith("biruni_photos_")}
    check(res_z["PHOTO_COUNT"] == 1 and res_z["NO_GPS_COUNT"] == 1 and after_tmp == before_tmp,
          "WhatsApp ZIP export extracts geotagged photo, reports stripped photo, and cleans temp folder")
    check("IMG-20260510-WA0002.jpg" in res_z["NO_GPS_FILES"]
          and any("IMG-20260510-WA0002.jpg" in w for w in fb_z.warnings),
          "non-geotagged photo in ZIP is explicitly listed")

    # ---- Unsafe ZIP (path traversal) refused --------------------------------------------------
    evil_zip = os.path.join(TMP, "evil.zip")
    with zipfile.ZipFile(evil_zip, "w") as z:
        z.writestr("../escape.jpg", b"abc")
    try:
        processing.run("biruni:photostopoints", {"ZIP_FILE": evil_zip, "OUTPUT": "memory:"})
        check(False, "path-traversal ZIP refused")
    except Exception as e:  # noqa: BLE001
        check("refused" in str(e).lower() or "leaves" in str(e).lower(), f"unsafe ZIP refused: {e}")

    # ---- Only non-geotagged photos -> honest failure, never green success ---------------------
    no_gps_dir = os.path.join(TMP, "only_stripped")
    os.makedirs(no_gps_dir, exist_ok=True)
    shutil.copyfile(p3, os.path.join(no_gps_dir, "wa1.jpg"))
    fb_none = Feedback()
    try:
        processing.run("biruni:photostopoints", {"FOLDER": no_gps_dir, "OUTPUT": "memory:"}, feedback=fb_none)
        check(False, "folder with 0 geotagged photos raises error")
    except Exception as e:  # noqa: BLE001
        check("whatsapp" in str(e).lower() or "gps" in str(e).lower(),
              f"0 geotagged photos gives honest error (not green success): {e}")
        check(any("wa1.jpg" in w for w in fb_none.warnings), "…and still lists the skipped photo")

    # ---- Empty folder -> honest failure -------------------------------------------------------
    empty_dir = os.path.join(TMP, "empty")
    os.makedirs(empty_dir, exist_ok=True)
    try:
        processing.run("biruni:photostopoints", {"FOLDER": empty_dir, "OUTPUT": "memory:"})
        check(False, "empty folder raises error")
    except Exception:  # noqa: BLE001
        check(True, "empty folder fails honestly")

finally:
    QgsProject.instance().clear()
    app.exitQgis()
    shutil.rmtree(TMP, ignore_errors=True)
    shutil.rmtree(CFG, ignore_errors=True)

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED"))
sys.exit(1 if failures else 0)
