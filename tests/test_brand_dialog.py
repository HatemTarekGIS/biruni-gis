r"""Company identity dialog (field_photos/brand_dialog.py) offscreen tests.

Run:  engine\bin\python-qgis.bat tests\test_brand_dialog.py
"""
import json
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["BIRUNI_NO_PREVIEW"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication  # noqa: E402

SETTINGS_DIR = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = SETTINGS_DIR
app = QgsApplication([], True)
app.initQgis()

from qgis.PyQt.QtGui import QColor, QImage  # noqa: E402
from biruni.field_photos import brand  # noqa: E402
from biruni.field_photos import brand_dialog as bd  # noqa: E402
from biruni.field_photos import phone_preview as pp  # noqa: E402
from biruni.seal import core as seal_core  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp(prefix="biruni_brand_dlg_")


class FakeServer:
    def __init__(self):
        self.refreshes = 0

    def refresh_brand(self):
        self.refreshes += 1


class FakeDock:
    def __init__(self, cert_dir):
        self._dir = cert_dir
        self.server = FakeServer()
        self.link_refreshes = 0

    def _cert_folder(self):
        return self._dir

    def _refresh_drive_link(self):
        self.link_refreshes += 1

    def form(self):
        return []


def make_png(path, color="#12A594", w=128, h=128):
    img = QImage(w, h, QImage.Format.Format_RGBA8888)
    img.fill(QColor(color))
    img.save(path, "PNG")
    return path


def test_build_and_save():
    folder = os.path.join(work, "brand_save")
    os.makedirs(folder, exist_ok=True)
    seal_core.set_office("")
    dock = FakeDock(folder)

    dlg = bd.BrandDialog(dock=dock, folder=folder)
    check(dlg.preview is not None and dlg.name_edit.maxLength() == brand.MAX_NAME
          and dlg.welcome_edit.maxLength() == brand.MAX_WELCOME,
          "BrandDialog builds offscreen with preview panel and max lengths (40 / 120)")
    check(pp._shared is None or not pp._shared.alive(),
          "BrandDialog construction does not spawn the preview host")

    # Colour that needs readability adjustment triggers the adjusted notice
    dlg.accent_edit.setText("#FFFF00")
    check(not dlg.adjusted_lbl.isHidden() and bool(dlg.adjusted_lbl.text()),
          "accent colour needing readability adjustment shows adjusted notice")

    # Fill valid fields + logo and save
    logo_in = make_png(os.path.join(work, "logo.png"))
    check(dlg.set_logo_file(logo_in), "set_logo_file accepts valid PNG")
    dlg.name_edit.setText("Al-Noor Surveying")
    dlg.welcome_edit.setText("Welcome to the field portal")
    dlg.accent_edit.setText("#1A6B5C")
    check(dlg.error_lbl.isHidden(), "valid draft clears error label")
    check(dlg.preview.state["brand"]["n"] == "Al-Noor Surveying" and bool(dlg.preview.state["logo"]),
          "live preview state reflects draft brand and logo")

    ok = dlg.save()
    bpath = os.path.join(folder, brand.FILE)
    check(ok and os.path.isfile(bpath), "save writes brand.json in temp folder")
    saved = json.loads(open(bpath, encoding="utf-8").read())
    check(saved["n"] == "Al-Noor Surveying" and saved["w"] == "Welcome to the field portal"
          and saved["ac"] == "1A6B5C" and saved["lg"] is not None and saved["seq"] >= 1,
          "saved brand.json has expected name, welcome, accent, logo meta, and seq")
    check(os.path.isfile(brand.logo_path(folder)) and os.path.isfile(brand.logo_src_path(folder)),
          "save writes phone and source logo PNG files")
    check(seal_core.office() == "Al-Noor Surveying",
          "save sets seal.core.office() when it was empty")
    check(dock.server.refreshes == 1 and dock.link_refreshes == 1,
          "save calls dock.server.refresh_brand() and dock._refresh_drive_link()")

    # Existing seal office name must NOT be overwritten on a later brand save
    seal_core.set_office("Existing Office Name")
    dlg2 = bd.BrandDialog(dock=dock, folder=folder)
    check(dlg2.name_edit.text() == "Al-Noor Surveying" and dlg2.accent_edit.text() == "#1A6B5C",
          "BrandDialog reloads saved brand values")
    dlg2.name_edit.setText("Other Name")
    check(dlg2.save() and seal_core.office() == "Existing Office Name",
          "save keeps existing seal.core.office() when already set")


def test_validation_errors():
    folder = os.path.join(work, "brand_err")
    os.makedirs(folder, exist_ok=True)
    dlg = bd.BrandDialog(folder=folder)

    # Reserved name ("Biruni")
    dlg.name_edit.setText("Biruni Survey Co")
    check(not dlg.error_lbl.isHidden() and "Biruni" in dlg.error_lbl.text(),
          "reserved name shows plain error message")
    check(not dlg.save() and not os.path.isfile(os.path.join(folder, brand.FILE)),
          "save refuses reserved name and does not write brand.json")

    # URL not allowed
    dlg.name_edit.setText("https://example.com")
    check(not dlg.error_lbl.isHidden() and not dlg.save(),
          "URL in name shows error and blocks save")

    # Invalid accent hex
    dlg.name_edit.setText("Valid Office")
    dlg.accent_edit.setText("ZZZZZZ")
    check(not dlg.error_lbl.isHidden() and not dlg.save(),
          "invalid hex accent shows error and blocks save")

    # Unsupported logo format (SVG)
    dlg.accent_edit.setText("#12A594")
    svg_path = os.path.join(work, "bad.svg")
    with open(svg_path, "w", encoding="utf-8") as f:
        f.write("<svg xmlns='http://www.w3.org/2000/svg'></svg>")
    check(not dlg.set_logo_file(svg_path) and not dlg.error_lbl.isHidden(),
          "SVG logo is rejected with a plain translated error")

    # Verify screen switch (Welcome <-> Work)
    dlg.screen_combo.setCurrentIndex(dlg.screen_combo.findData("work"))
    check(dlg.preview.state["screen"] is None and dlg.preview.state["mode"] == "form",
          "Work screen option switches preview to working screen")
    dlg.screen_combo.setCurrentIndex(dlg.screen_combo.findData("intro"))
    check(dlg.preview.state["screen"] == "intro",
          "Welcome screen option switches preview back to welcome screen")


def test_remove_identity():
    folder = os.path.join(work, "brand_remove")
    os.makedirs(folder, exist_ok=True)
    logo_in = make_png(os.path.join(work, "logo2.png"))
    brand.set_brand(name="Delta Geo", welcome="Hi", accent="#0B5CAD", logo_path_or_none=logo_in, folder=folder)
    dock = FakeDock(folder)

    dlg = bd.BrandDialog(dock=dock, folder=folder)
    check(dlg.remove_btn.isEnabled() and dlg.remove_logo_btn.isEnabled(),
          "Remove identity and Remove logo are enabled when brand + logo exist")

    doc = dlg.remove_identity()
    check(doc["n"] == "" and doc["w"] == "" and doc["ac"] == "" and doc["lg"] is None and doc["seq"] >= 2,
          "remove_identity clears brand fields and bumps seq")
    check(not os.path.exists(brand.logo_path(folder)) and not os.path.exists(brand.logo_src_path(folder)),
          "remove_identity deletes logo PNG files")
    check(dlg.name_edit.text() == "" and dlg.welcome_edit.text() == "" and dlg.accent_edit.text() == "",
          "remove_identity clears dialog inputs")
    check(dlg.preview.state["brand"] is None and dlg.preview.state["logo"] == "",
          "remove_identity resets live preview to default look")
    check(dock.server.refreshes == 1 and dock.link_refreshes == 1,
          "remove_identity notifies dock server and link refresh")


test_build_and_save()
test_validation_errors()
test_remove_identity()

shutil.rmtree(work, ignore_errors=True)
shutil.rmtree(SETTINGS_DIR, ignore_errors=True)
print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
app.exitQgis()
sys.exit(1 if failures else 0)
