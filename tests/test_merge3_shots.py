"""Pictures of the merge window (plan section 10), beside a map at 1366 x 768. Writes nothing unless
``BIRUNI_SHOTS`` names a folder.

Run:  engine\\bin\\python-qgis.bat tests\\test_merge3_shots.py [en|ar]   (without a language: both, one after the
other in two processes)"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "app", "plugins")]
OUT = os.environ.get("BIRUNI_SHOTS", "")
if not OUT:
    print("BIRUNI_SHOTS is not set: no pictures\nALL PASS")
    sys.exit(0)
if len(sys.argv) < 2:
    codes = [subprocess.call([sys.executable, os.path.abspath(__file__), lang]) for lang in ("en", "ar")]
    print("ALL PASS" if not any(codes) else "FAILED")
    sys.exit(max(codes))
LANG = sys.argv[1]

import merge3_window_fixtures as fx  # noqa: E402

fx.boot(LANG)

from qgis.core import (QgsFeature, QgsFillSymbol, QgsGeometry, QgsProject, QgsRectangle,  # noqa: E402
                       QgsVectorLayer)
from qgis.PyQt.QtCore import QPoint, Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor, QPainter, QPen, QPixmap  # noqa: E402
from qgis.PyQt.QtWidgets import (QDockWidget, QLabel, QPushButton, QTabWidget, QVBoxLayout, QWidget)  # noqa: E402

from biruni import theme  # noqa: E402
from biruni.merge3 import Refused, model, ui  # noqa: E402
from biruni.merge3.plan import Row  # noqa: E402
from biruni.merge3.ui import cards, record  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402
from biruni.ui_kit.dock import KitDock  # noqa: E402

AR = LANG == "ar"
os.makedirs(OUT, exist_ok=True)
PLUGIN = testing.FakePlugin("light")
MW = PLUGIN.mw
MW.resize(1366, 768)
CANVAS = PLUGIN.iface.canvas
LAYER = QgsVectorLayer("Polygon?crs=EPSG:32637", "parcels", "memory")
for _i in range(20):
    _f = QgsFeature(LAYER.fields())
    _g = QgsGeometry()
    _g.fromWkb(fx.parcels(20)[_i].g)
    _f.setGeometry(_g)
    LAYER.dataProvider().addFeature(_f)
LAYER.updateExtents()
QgsProject.instance().addMapLayer(LAYER)
CANVAS.setDestinationCrs(LAYER.crs())
CANVAS.setLayers([LAYER])


def paint_layer():
    dark = PLUGIN.theme.is_dark()
    symbol = QgsFillSymbol.createSimple({"color": "60,70,80,120" if dark else "244,237,221,255",
                                         "outline_color": "#6F7983" if dark else "#A9B2BA", "outline_width": "0.3"})
    LAYER.renderer().setSymbol(symbol)
    CANVAS.setCanvasColor(QColor(theme.TOKENS["dark" if dark else "light"]["base"]))


def overview():
    CANVAS.setExtent(QgsRectangle(fx.X0 - 70, fx.Y0 - 25, fx.X0 + 160, fx.Y0 + 140))


def settle_map():
    CANVAS.refresh()
    testing.pump(300)
    CANVAS.waitWhileRendering()
    testing.pump(100)


def beside(top):
    return (8 if AR else MW.width() - top.width() - 8), max(8, (MW.height() - top.height()) // 2)


def shot(name, win=None):
    """The map window with ``win`` beside it, on the side the reading ends."""
    settle_map()
    base = MW.grab()
    if win is not None:
        top = win.grab()
        canvas = QPixmap(base)
        p = QPainter(canvas)
        x, y = beside(top)
        mode = "dark" if PLUGIN.theme.is_dark() else "light"
        p.drawPixmap(x, y, top)
        p.setPen(QPen(QColor(theme.TOKENS[mode]["control_border"]), 1))
        p.drawRect(x - 1, y - 1, top.width() + 1, top.height() + 1)
        p.end()
        base = canvas
    base.save(os.path.join(OUT, f"{name}_{LANG}_{MODE}.png"))
    if win is not None:
        win.grab().save(os.path.join(OUT, "parts", f"{name}_{LANG}_{MODE}.png"))


class Writer:
    def __call__(self, plans, feedback):
        return Applied()


class Applied:
    backup = "D:/GIS/Amaala/parcels.before-return-20261225-1040.gpkg"


def place(win):
    """Where the window stands in the picture, so that the map is zoomed to the part it leaves free."""
    x, y = beside(win)
    win.move(MW.mapToGlobal(QPoint(0, 0)) + QPoint(x, y))
    testing.pump(60)


def window(plan_, facts=None, layers=None, title=None):
    t = fx.text(LANG)
    title = title or ("إعادة نسخة معدّلة" if AR else "Bring back an edited copy")
    plans = layers or [(t["layers"][0], None, plan_)]
    base = {"made": "2026-12-20", "to": t["who"], "sent": 1204, "names": t["names"]}
    base.update(facts or {})
    win = ui.open_window(PLUGIN, title, plans, Writer(), base)
    testing.pump(20)
    win.resize(520, 728)
    place(win)
    return win


def pictures():
    t = fx.text(LANG)
    CANVAS.setLayers([LAYER])
    overview()

    win = window(fx.summary(LANG))
    shot("01_summary", win)
    win.show_tile("theirs")
    testing.pump(20)
    shot("01b_list", win)
    win.back()
    win.apply_button.click()
    testing.pump(40)
    shot("08b_after_apply", win)
    win.close()

    win = window(fx.fields(LANG))
    first = win.questions.cards()[0]
    first.check.setChecked(True)
    testing.pump(20)
    shot("02_field", win)
    win.close()

    win = window(fx.shape_clash(LANG))
    card = win.questions.cards()[0]
    card.picked.emit(card)
    win.questions.select(card)
    testing.pump(40)
    shot("03_shape", win)
    win.close()

    overview()
    win = window(fx.shape_group(LANG))
    win.questions.select(win.questions.cards()[0])
    testing.pump(40)
    shot("04_move", win)
    win.close()

    overview()
    win = window(fx.gone(LANG))
    delete = next(b for b in win.questions.boxes if isinstance(b, cards.DeleteBox))
    delete.open()
    testing.pump(30)
    shot("05_gone", win)
    win.close()

    win = window(fx.two_sided(LANG), {"made": "2026-09-02"})
    shot("06_old_copy", win)
    bar = win.main_scroll.verticalScrollBar()
    for box in win.questions.boxes:
        box.open()
    testing.pump(60)
    bar.setValue(bar.maximum() // 2)
    testing.pump(30)
    shot("06b_old_copy_more", win)
    win.close()

    win = ui.show_refused(PLUGIN, "إعادة نسخة معدّلة" if AR else "Bring back an edited copy", Refused(
        "This file is not the copy that was sent: it is {found}, the copy was {expected}. Nothing was changed.",
        found="VRT", expected="GeoPackage"))
    win.resize(520, 360)
    testing.pump(40)
    shot("07_refused", win)
    win.close()

    p = fx.fields(LANG)
    rows = p.rows(p.groups()[0].like, 0, 2)

    class Run:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    class Backend:
        def runs(self, _t):
            return [Run(run_id="r2", when="2026-12-25T10:40", to=t["who"], source="parcels_khaled.gpkg",
                        by="Hatem" if not AR else "حاتم", counts={"theirs": 312, "add": 20, "later": 2}),
                    Run(run_id="r1", when="2026-12-20T09:05", to=t["owners"][3], source="parcels_sami.gpkg",
                        by="Hatem" if not AR else "حاتم", counts={"theirs": 41, "missing": 3}, undone=True)]

        def questions(self, _t, run_id=None):
            return rows

        def decide(self, *_a):
            pass

        def undo_plan(self, *_a):
            return None

    win = record.open_record(PLUGIN, "t", Writer(), Backend(), {"name": "parcels.gpkg", "names": t["names"]})
    win.resize(520, 728)
    testing.pump(60)
    shot("08_record", win)
    win.close()
    p.close()

    win = window(fx.divided(LANG))
    card = win.questions.cards()[0]
    win.questions.select(card)
    testing.pump(40)
    shot("09_divided", win)
    win.close()

    win = window(fx.new_column(LANG))
    shot("13_new_column", win)
    win.close()

    layers = [(name, None, p_) for name, p_ in zip(t["layers"], (fx.fields(LANG), fx.summary(LANG), fx.gone(LANG),
                                                                 fx.shape_group(LANG, 3)))]
    win = window(None, {"made": "2026-12-24", "sent": 3120}, layers,
                 "استرجاع من الميدان" if AR else "Bring back from the field")
    shot("11_qfield", win)
    win.close()


def team_room():
    """A stand-in for the Team Room tab: the list in a docked panel (the panel itself is wired later)."""
    t = fx.text(LANG)
    dock = KitDock(PLUGIN, "StandInTeam", "غرفة الفريق" if AR else "Team Room", "users",
                   "تعارضات تنتظر: 3" if AR else "Waiting: 3")
    tabs = QTabWidget()
    tabs.setStyleSheet("QTabWidget::pane { border: none; }")
    listing = cards.QuestionList()
    other = t["owners"][3].split()[0]
    g = fx.parcels(8)[5].g
    rows = [Row("1|f:owner", 1, t["feature"].format(n=104), model.FIELD, "owner", t["owners"][0], t["owners"][1],
                t["owners"][2], "", "", "overwritten", other, choices=(model.OURS, model.THEIRS)),
            Row("2|shape", 2, t["feature"].format(n=107), model.SHAPE, "", g, g, g, "", "", "overwritten", other,
                choices=(model.OURS, model.THEIRS, model.JOIN)),
            Row("3|f:floors", 3, t["feature"].format(n=112), model.FIELD, "floors", 2, 3, 4, "", "", "room", other,
                choices=(model.OURS, model.THEIRS))]
    listing.set_rows(rows, t["names"])
    for box in listing.boxes:
        box.open()
    page = QWidget()
    lay = QVBoxLayout(page)
    lay.setContentsMargins(0, 8, 0, 0)
    lay.addWidget(listing)
    lay.addStretch(1)
    tabs.addTab(page, "التعارضات" if AR else "Conflicts")
    tabs.addTab(QWidget(), "الأعضاء" if AR else "Members")
    dock.body.addWidget(tabs)
    dock.setMinimumWidth(420)
    MW.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea if AR else Qt.DockWidgetArea.RightDockWidgetArea, dock)
    MW.resizeDocks([dock], [420], Qt.Orientation.Horizontal)
    dock.refresh_theme()
    testing.pump(100)
    overview()
    shot("10_team_room")
    dock.grab().save(os.path.join(OUT, "parts", f"10_team_room_{LANG}_{MODE}.png"))
    MW.removeDockWidget(dock)
    dock.setParent(None)
    dock.deleteLater()
    testing.pump(20)


def copies_out():
    """A stand-in for the Diwan panel with the line "Copies that are out"."""
    t = fx.text(LANG)
    dock = KitDock(PLUGIN, "StandInDiwan", "الديوان" if AR else "Diwan", "database", "parcels.gpkg")
    for text in (("إرسال نسخة", "إعادة نسخة معدّلة") if AR else ("Send a copy", "Bring back an edited copy")):
        b = QPushButton(text)
        b.setObjectName("Secondary")
        dock.body.addWidget(b)
    out = record.OutCopies()

    class Info:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    out.set_copies([Info(id="a" * 32, made="2026-12-20", to=t["who"], copy="parcels_khaled.gpkg", count=1204,
                         size=68 * 1024 * 1024),
                    Info(id="b" * 32, made="2025-10-02", to=t["owners"][3], copy="parcels_sami.shp", count=318,
                         size=19 * 1024 * 1024, old=True)])
    out.head.setChecked(True)
    out._fill()
    dock.body.addWidget(out)
    dock.body.addStretch(1)
    MW.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea if AR else Qt.DockWidgetArea.RightDockWidgetArea, dock)
    MW.resizeDocks([dock], [360], Qt.Orientation.Horizontal)
    dock.refresh_theme()
    testing.pump(100)
    overview()
    shot("12_copies_out")
    dock.grab().save(os.path.join(OUT, "parts", f"12_copies_out_{LANG}_{MODE}.png"))
    MW.removeDockWidget(dock)
    dock.setParent(None)
    dock.deleteLater()
    testing.pump(20)


os.makedirs(os.path.join(OUT, "parts"), exist_ok=True)
MW.show()
testing.pump(100)
for MODE in ("light", "dark"):
    PLUGIN.set_theme(MODE)
    paint_layer()
    pictures()
    team_room()
    copies_out()
print(f"ALL PASS ({LANG})")
