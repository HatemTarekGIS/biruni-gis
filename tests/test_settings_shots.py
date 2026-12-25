"""Pictures of the Settings window in the whole application (the real theme, language and engine windows): Arabic and
English, light and dark, at 1326 x 690 and at 1600 x 900. Also checks that the window runs from the right in Arabic.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_shots.py     (BIRUNI_SHOTS: where the pictures go)
"""
import json
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from settings_a_lib import run_app  # noqa: E402

BODY = r"""
import tempfile
from qgis.core import QgsCoordinateReferenceSystem, QgsSettingsTree, QgsVectorLayer


def body(p, iface, mw, settings_ui, registry):
    from biruni.settings_ui import office_file, office_ui
    from biruni.ui_kit import numbers
    from biruni.ui_kit.testing import assert_rtl
    from biruni import i18n
    shots = os.environ["BIRUNI_SHOTS"]
    tag = os.environ["SHOT_TAG"]
    project = QgsProject.instance()
    project.addMapLayer(QgsVectorLayer("Point?crs=EPSG:4326", "points", "memory"))
    project.setTitle("Nile Delta survey" if not i18n.is_rtl() else "مسح دلتا النيل")
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    QTest.qWait(800)                    # the engine gives a new system its ellipsoid a moment later
    project.setEllipsoid("NONE")

    def shot(widget, name):
        QTest.qWait(150)
        widget.grab().save(os.path.join(shots, f"{tag}_{name}.png"))

    def window(width, height):
        w = settings_ui.create(p)
        settings_ui._state["window"] = w
        w.show()
        w.resize(width, height)
        QTest.qWait(250)
        return w

    def scrolled(w, name, fraction=1.0):
        bar = w.scroll.verticalScrollBar()
        if bar.maximum() > 0:
            bar.setValue(int(bar.maximum() * fraction))
            shot(w, name)
            bar.setValue(0)

    for row_id, value in (("measure.decimals", 4), ("new.distance_unit", "km"), ("layer.no_crs", "map"),
                          ("files.autosave", 5), ("look.scales", ["1:500", "1:1000", "1:2500"])):
        registry.row(row_id).store.write(value)

    w = window(1326, 650)
    problems = []
    for name, page in (("01_coords", "coords"), ("02_project", "project"), ("08_office", "office"),
                       ("09_editing", "editing"), ("10_net", "net"), ("11_advanced", "advanced"), ("13_look", "look"),
                       ("14_files", "files"), ("15_tools", "tools"), ("16_speed", "speed")):
        w.show_page(page)
        QTest.qWait(150)
        content = w.scroll.widget()
        problems += [[page, *z] for z in numbers.squeezed(w)]      # a number box whose text has no room looks empty
        if content.minimumSizeHint().width() > w.scroll.viewport().width():
            problems.append([page, content.minimumSizeHint().width(), w.scroll.viewport().width()])
        if i18n.is_rtl():
            try:
                assert_rtl(w)
            except AssertionError as exc:
                problems.append([page, str(exc)])
        shot(w, name)
        if page in ("coords", "project", "editing", "advanced", "office"):
            scrolled(w, name + "_end")
        if page in ("coords", "editing"):
            scrolled(w, name + "_middle", 0.5)
    R["problems"] = problems
    for query, name in (("بروكسي" if i18n.is_rtl() else "proxy", "03_search"),
                        ("وحدات" if i18n.is_rtl() else "units", "03_search_units"), ("zzqq", "03_search_none")):
        w.search_field.setText(query)
        QTest.qWait(300)
        shot(w, name)
    w.search_field.clear()
    QTest.qWait(250)
    w.show_page("changed")
    shot(w, "04_changed")
    dialog = __import__("biruni.settings_ui.changed", fromlist=["ResetDialog"])
    reset = dialog.ResetDialog(p, dialog.rows_changed(), dialog.rows_changed("project"), w)
    reset.show()
    shot(reset, "04_reset")
    reset.done(0)
    export = office_ui.ExportDialog(w, p)
    export.show()
    shot(export, "05_export")
    export.done(0)
    folder = tempfile.mkdtemp(prefix="biruni_shots_")
    path = os.path.join(folder, "office.json")
    content = json.loads(office_file.render("Nile Survey Office").data)
    content["rows"]["measure.decimals"] = 99
    content["rows"]["new.distance_unit"] = "m"
    content["rows"]["files.autosave"] = 15
    content["rows"]["something.newer"] = 1
    with open(path, "w", encoding="utf-8") as f:
        json.dump(content, f, ensure_ascii=False)
    imp = office_ui.ImportDialog(office_file.read(path), w, p)
    imp.show()
    shot(imp, "06_import")
    imp.done(0)
    QgsSettingsTree.node("measure").childSetting("decimal-places").setVariantValue(9999)
    w.show_page("", "measure.decimals")
    shot(w, "07_not_understood")
    registry.row("measure.decimals").store.reset()
    # a change, with the line at the bottom
    w.show_page("speed")
    w.row_widget("speed.antialias").control.box.toggle()
    QTest.qWait(150)
    shot(w, "17_changed_line")
    w.row_widget("speed.antialias").control.box.toggle()
    # the theme switched while the window is open
    other = "light" if p.theme.is_dark() else "dark"
    w.show_page("coords")
    p.theme.set_mode(other)
    QTest.qWait(600)
    shot(w, "18_after_switch")
    p.theme.set_mode("dark" if other == "light" else "light")
    QTest.qWait(400)
    w.resize(1600, 852)
    w.show_page("coords")
    shot(w, "19_large_coords")
    w.show_page("project")
    shot(w, "19_large_project")
    w.reject()
    settings_ui._state["window"] = None

    seen = {}

    def look():
        m = QApplication.activeModalWidget()
        if m is None:
            QTimer.singleShot(300, look)
            return
        m.resize(1100, 640)
        QTest.qWait(400)
        shot(m, "12_engine_strip")
        seen["ok"] = True
        m.reject()

    QTimer.singleShot(1500, look)
    settings_ui.engine_options(None, "mOptionsPageCRS")
    R["engine"] = seen.get("ok")

"""


def one(tag, lang, theme, shots):
    R = run_app(BODY, lang=lang, theme=theme, env={"BIRUNI_SHOTS": shots, "SHOT_TAG": tag}, timeout=250)
    return tag, R


if __name__ == "__main__":
    shots = os.environ.get("BIRUNI_SHOTS") or tempfile.mkdtemp(prefix="biruni_settings_shots_")
    os.makedirs(shots, exist_ok=True)
    wanted = [("ar_light", "ar", "light"), ("ar_dark", "ar", "dark"), ("en_light", "en_US", "light"),
              ("en_dark", "en_US", "dark")]
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda w: one(*w, shots), wanted))
    bad = 0
    for tag, R in results:
        print(tag, json.dumps(R, ensure_ascii=True), flush=True)
        bad += bool(R.get("error") or R.get("problems") or not R.get("engine") or R.get("exit_code") != 0)
    print("pictures:", shots, len(os.listdir(shots)))
    print("ALL PASS" if not bad else f"{bad} FAILED")
    sys.exit(1 if bad else 0)
