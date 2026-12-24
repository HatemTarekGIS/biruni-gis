r"""Every window about coordinate systems, in Arabic and English, light and dark, at a laptop's size and a large one:
right to left where it should be, nothing wider than its window, and a picture of each when BIRUNI_SHOTS names a
folder.

Run:  engine\bin\python-qgis.bat tests\test_crs_ui_shots.py
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app/plugins"), str(ROOT / "app/python"), str(ROOT / "tests")]
from biruni.ui_kit import testing  # noqa: E402

app = testing.boot("ar")

from qgis.core import QgsCoordinateReferenceSystem as CRS, QgsProject  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtWidgets import (QDialog, QFormLayout, QLineEdit, QPushButton, QScrollArea,  # noqa: E402
                                 QVBoxLayout)

import crs_fakes  # noqa: E402
from biruni import i18n  # noqa: E402
from biruni.crs import favourites  # noqa: E402
from biruni.crs_ui import field, hook, truth  # noqa: E402
from biruni.crs_ui.chooser import ChooserDialog  # noqa: E402

check, done = testing.checker()
plugin = testing.FakePlugin()
SHOTS = os.environ.get("BIRUNI_SHOTS", "")
SIZES = {"small": (1326, 690), "large": (1600, 900)}
favourites.toggle("EPSG:9358")


def show(widget, size):
    widget.setMinimumSize(0, 0)
    widget.resize(*size)
    widget.show()
    testing.pump(60)


def shot(widget, name):
    if SHOTS:
        testing.grab(widget, os.path.join(SHOTS, name + ".png"))


def narrow_enough(widget, name, size):
    """No scroll area of the window needs to scroll sideways, and the window took the size asked for."""
    for area in widget.findChildren(QScrollArea):
        if area.widget() is not None and area.isVisible():
            need = area.widget().minimumSizeHint().width()
            check(need <= area.viewport().width() + 1, f"{name}: the list fits its width ({need} in "
                                                       f"{area.viewport().width()})")
    check(widget.width() <= size[0] and widget.height() <= size[1], f"{name}: fits {size} "
                                                                  f"({widget.width()}x{widget.height()})")


cairo = [(630000, 810000), (634000, 812500), (632000, 808000)]
riyadh = [(670000, 2730000), (672500, 2733000), (668000, 2728500)]

for lang in ("ar", "en"):
    testing.boot(lang)
    crs_fakes.load_strings(i18n.lang())
    for mode in ("light", "dark"):
        plugin.set_theme(mode)
        for size_name, size in SIZES.items():
            tag = f"{lang}_{mode}_{size_name}"
            project = QgsProject.instance()
            project.removeAllMapLayers()
            project.setCrs(CRS("EPSG:32636"))
            layer = crs_fakes.point_layer("EPSG:22992", cairo, "قطع" if lang == "ar" else "parcels")
            project.addMapLayer(layer)

            d = ChooserDialog(plugin.mw, None, "define", layer=layer, iface=plugin.iface)
            show(d, size)
            d.search.setText("أرجواني" if lang == "ar" else "Purple Belt")
            d.refresh()
            d.select("EPSG:22993")
            testing.pump(30)
            shot(d, f"{tag}_1_define_outside")
            narrow_enough(d, f"{tag} define", size)
            if lang == "ar":
                try:
                    testing.assert_rtl(d)
                    check(True, f"{tag}: the chooser runs from the right")
                except AssertionError as e:
                    check(False, f"{tag}: chooser right to left: {e}")
            d.tabs["convert"].click()
            testing.pump(30)
            shot(d, f"{tag}_2_convert")
            d.close()

            d = ChooserDialog(plugin.mw, None, "pick", iface=plugin.iface)
            show(d, size)
            shot(d, f"{tag}_3_pick_nothing")
            d.search.setText("38N")
            d.refresh()
            testing.pump(30)
            shot(d, f"{tag}_4_search_38N")
            d.search.setText("Riyadh")
            d.refresh()
            testing.pump(30)
            shot(d, f"{tag}_5_search_city")
            d.search.setText("zzzz")
            d.refresh()
            testing.pump(30)
            shot(d, f"{tag}_6_search_none")
            d.close()

            project.setCrs(CRS("EPSG:32638"))
            arabia = crs_fakes.point_layer("EPSG:20438", riyadh, "الحدود" if lang == "ar" else "boundary")
            project.addMapLayer(arabia)
            with crs_fakes.builders() as fakes:
                fakes.points.append(crs_fakes.control.ControlPoint("BM-12", (670000, 2730000), (46.675, 24.7136)))
                p = truth.TruthPanel(plugin, arabia)
                show(p, (min(900, size[0]), size[1]))
                check(set(p.sections) == {"use", "others", "grids", "control", "height", "history"},
                      f"{tag}: every section of the panel is there ({sorted(p.sections)}, {p.build_errors})")
                shot(p, f"{tag}_7_truth_top")
                bar = p.scroll.verticalScrollBar()
                for n, share in enumerate((0.36, 0.7, 1.0)):
                    bar.setValue(int(bar.maximum() * share))
                    testing.pump(20)
                    shot(p, f"{tag}_8_truth_{n + 2}")
                narrow_enough(p, f"{tag} truth", size)
                p.close()
            with crs_fakes.no_builders():
                p = truth.TruthPanel(plugin, arabia)
                show(p, (min(900, size[0]), size[1]))
                check(set(p.sections) == {"use"} and not p.build_errors,
                      f"{tag}: without the other parts the panel still shows the operation in use")
                shot(p, f"{tag}_9_truth_alone")
                p.close()

            if size_name == "small":
                form = QDialog(plugin.mw)
                form.setWindowTitle("form")
                lay = QFormLayout(form)
                lay.addRow(i18n.tr("Layer name"), QLineEdit("x"))
                lay.addRow(i18n.tr("Coordinate system"), field(form, CRS("EPSG:22992")))
                lay.addRow(i18n.tr("Coordinate system"), field(form))
                show(form, (520, 140))
                shot(form, f"{tag}_10_field")
                form.close()

                from qgis.gui import QgsProjectionSelectionDialog

                engine = QgsProjectionSelectionDialog(plugin.mw)
                engine.setCrs(CRS("EPSG:22992"))
                hook.add_way_back(engine)
                show(engine, (640, 620))
                shot(engine, f"{tag}_11_engine_strip")
                engine.close()

for name, root in (("crs_ui", ROOT / "app/plugins/biruni/crs_ui"),):
    try:
        testing.assert_no_closures(str(root))
        check(True, f"{name}: no closure is connected to a signal or a timer")
    except AssertionError as e:
        check(False, str(e))

sys.exit(done())
