"""Offscreen regression checks for the provider menu and its persistent slots."""
import gc
import json
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "app" / "plugins"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
settings = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = settings.name
from qgis.core import QgsApplication, QgsFeature, QgsLayerTreeModel, QgsProject, QgsRasterLayer, QgsSettings, QgsVectorLayer

app = QgsApplication([], True)
app.initQgis()
from qgis.gui import QgsLayerTreeView
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QItemSelectionModel, Qt
from qgis.PyQt.QtGui import QAction, QFont
from qgis.PyQt.QtTest import QSignalSpy
from qgis.PyQt.QtWidgets import QMainWindow, QMenu, QWidgetAction
from biruni import i18n, theme
from biruni.layers_panel.health import Health
from biruni.layers_panel.menu import LayerMenu, catalog, controller, plate, rank

fixture = json.loads((HERE / "data/layer_menus.json").read_text(encoding="utf-8"))
shots = Path(r"D:\Claude Code - Online\biruni\_scratch\layermenu\shots")
shots.mkdir(exist_ok=True)
failures = []


def check(condition, message):
    print(("PASS " if condition else "FAIL ") + message)
    if not condition:
        failures.append(message)


class Panel:
    def __init__(self):
        self.window = QMainWindow()
        self.view = QgsLayerTreeView(self.window)
        self.view.setModel(QgsLayerTreeModel(project.layerTreeRoot(), self.view))
        self.plugin = self.iface = self.runner = self.theme = self
        self.mode = "light"
        self.calls = []
        self.active = None
        self.health = SimpleNamespace(problems={}, render_times={}, fixes=Health.fixes.__get__(self),
                                      run_fix=self.run_fix)
        self.menu = LayerMenu(self)

    def tokens(self):
        return theme.TOKENS[self.mode]

    def addCustomActionForLayerType(self, action, *args):
        self.charter = action

    def removeCustomActionForLayerType(self, action):
        assert action is self.charter
        self.charter = None

    def scale_limit(self):
        return 10000

    def setActiveLayer(self, layer):
        self.active = layer.id()

    def execute(self, command):
        self.calls.append((command.id, self.active))

    def run_fix(self, lid, key):
        self.calls.append((key, lid))

    def open_layer_charter(self):
        self.calls.append(("charter", self.active))

    def toggle_solo(self, layers):
        self.calls.append(("solo", layers[0].id()))

    def _say(self, text):
        self.calls.append(text)


def populate(menu, rows):
    for row in rows:
        owner = panel.window if row.get("shared") else menu
        if "menu" in row:
            child = QMenu(row["text"], owner)
            populate(child, row["menu"])
            action = child.menuAction()
        else:
            action = QAction(row["text"], owner)
        action.setSeparator(bool(row.get("sep")))
        action.setEnabled(not row.get("off"))
        action.setObjectName(row.get("obj", ""))
        menu.addAction(action)


def stock(case="layer_pt", extras=True):
    menu = QMenu(panel.window)
    populate(menu, fixture[case])
    if case not in ("group", "multi", "layer_xyz"):
        menu.addAction(panel.charter)
    if extras:
        menu.addAction("Third-party tool")
        menu.addAction(QAction("Window tool", panel.window))
    return menu


def prepare(menu):
    panel.view.contextMenuAboutToShow.emit(menu)
    return menu


def choose(layer):
    panel.view.clearSelection()
    panel.view.setCurrentLayer(layer)


def shot(name, case):
    menu = prepare(stock(case))
    menu.ensurePolished()
    menu.resize(menu.sizeHint())
    check(menu.grab().save(str(shots / (name + ".png"))), name + " rendered")
    return menu


class Guarded(QgsVectorLayer):
    calls = 0
    remote = True

    def providerType(self):
        return "postgres" if self.remote else "ogr"

    def featureCount(self):
        self.calls += 1
        return 200000


app.setFont(QFont("Segoe UI", 10))
project = QgsProject.instance()
project.clear()
QgsSettings().setValue(controller.SETTING, False)
group = project.layerTreeRoot().addGroup("Survey")
layers = []
for geometry in ("Point", "Point", "Point", "LineString", "LineString", "Polygon", "None"):
    layer = QgsVectorLayer(geometry + "?crs=EPSG:32636", geometry, "memory")
    project.addMapLayer(layer, False)
    group.addLayer(layer)
    layers.append(layer)
raster = QgsRasterLayer()
raster.setName("Image")
project.addMapLayer(raster)
point = layers[0]
point.setName("Field observations")
point.dataProvider().addFeatures([QgsFeature() for index in range(128)])
point.selectByIds(list(range(1, 33)))
for child in group.children()[4:]:
    child.setItemVisibilityChecked(False)
panel = Panel()
hook = panel.menu
provider = panel.view.menuProvider()
choose(point)
check(catalog.normalize("&Filter…") == catalog.normalize("Filter..."), "accelerator and ellipsis matching")
check(rank.next_keys({"save", "review", "selection", "export"}, modified=True, selected=True)
      == ["save", "review", "selection"], "unsaved edits before selection")
check(rank.next_keys({"repair", "permanent"}, memory=True, broken=True) == ["repair", "permanent"],
      "broken source before memory")
with patch.object(controller, "compact_screen", return_value=False), \
        patch.object(controller, "screen_height", return_value=2000):
    for case in fixture:
        choose({"layer_ln": layers[3], "layer_pg": layers[5], "layer_tbl": layers[6],
                "layer_xyz": raster}.get(case, point))
        if case == "group":
            panel.view.setCurrentIndex(panel.view.node2index(group))
        if case == "multi":
            for child in group.children()[:5]:
                panel.view.selectionModel().select(panel.view.node2index(child), QItemSelectionModel.SelectionFlag.Select)
        menu = stock(case)
        original = menu.actions()
        shared = [(action, action.text()) for action in original if action.parent() is panel.window
                  or (action.menu() and action.menu().parent() is panel.window)]
        check(all(catalog.classify(action) for action in original[:-2]
                  if not action.isSeparator() and action is not panel.charter), case + " sources recognised")
        observed = QSignalSpy(original[-2].triggered)
        prepare(menu)
        result = menu.actions()
        original[-2].trigger()
        check(len(observed) == 1 and all(result.count(action) == 1 for action in original)
              and len(result) == len(set(result))
              and all(action.text() == text for action, text in shared)
              and result.index(original[-2]) < result.index(original[-1]) and hook.failures == 0,
              case + " identity, shared text and add-on order")
        summary = menu.accessibleName().replace("\u2066", "").replace("\u2069", "")
        if case == "group":
            check("Survey: 4 of 7 shown" in summary, summary)
            sip.delete(shot("group", case))
        if case == "multi":
            check("5 layers: 3 points, 2 lines" in summary, summary)
        sip.delete(menu)
    choose(point)
    point.setName("Survey " + "very long " * 24 + "2026")
    menu = prepare(stock())
    menu.resize(menu.sizeHint())
    menu.grab()
    title = menu.actions()[0].defaultWidget().findChild(plate.ElidedLabel)
    check("…" in title.text() and title.text().endswith("2026") and menu.width() <= 380,
          "long name elided in the middle")
    sip.delete(menu)
    point.setName("صور ميدانية")
    panel.health.problems[point.id()] = ["edits"]
    i18n.init("ar")
    menu = shot("light_ar", "point_selected")
    check(menu.isRightToLeft() and hook.actions["save"] in menu.actions(), "Arabic and keyboard fix")
    check(i18n.tr("Export selected…") in [item.text() for item in menu.actions()], "selection export ranked")
    sip.delete(menu)
    panel.health.problems.clear()
    panel.mode = "dark"
    hook.refresh_theme()
    choose(layers[5])
    layers[5].setName("قطع الأراضي")
    menu = shot("dark_ar", "layer_pg")
    check(theme.TOKENS["dark"]["menu"] in menu.styleSheet(), "dark menu tokens")
    sip.delete(menu)
    panel.mode = "light"
    hook.refresh_theme()
    choose(point)
    point.setName("Relevés de terrain")
    i18n.init("fr")
    menu = shot("light_fr", "point_selected")
    check(all(menu.fontMetrics().horizontalAdvance(action.text()) + 80 <= 380 for action in menu.actions()
              if not isinstance(action, QWidgetAction)) and menu.width() <= 380, f"French width {menu.width()}")
    sip.delete(menu)
    i18n.init("en_US")
    point.setCustomProperty("biruni/charter", "{}")
    point.startEditing()
    point.addFeature(QgsFeature())
    panel.health.problems[point.id()] = ["edits"]
    menu = shot("editing", "point_editing")
    check(panel.charter.text().endswith("·  attached") and menu.actions().count(panel.charter) == 1,
          "charter property and single action")
    sip.delete(menu)
    point.rollBack()
    panel.health.problems.clear()

choose(point)
with patch.object(controller, "compact_screen", return_value=True):
    menu = prepare(stock())
    check(menu.actions()[0].defaultWidget().height() == 40 and {"Add-ons", "Layer"} <=
          {action.text() for action in menu.actions() if action.menu()}, "compact header and submenus")
    check({"Remove layer…", "Properties…"} <= {action.text() for action in menu.actions()},
          "Remove and Properties stay in sight")
    sip.delete(menu)
for height in (1040, 860, 768):    # Full HD, a laptop at 125 %, a small laptop: no scrolling
    with patch.object(controller, "screen_height", return_value=height):
        menu = prepare(stock())
        menu.ensurePolished()
        everything = list(menu.actions())
        for action in everything:
            if action.menu():
                everything += action.menu().actions()
        check(menu.sizeHint().height() <= height and hook.actions["solo"] in menu.actions()
              and any(action.text() == "Third-party tool" for action in everything),
              f"fits a screen of {height}: {menu.sizeHint().height()}")
        if height == 860:
            menu.resize(menu.sizeHint())
            menu.grab().save(str(shots / "laptop.png"))
        sip.delete(menu)
header = prepare(stock())
ring = next(w for w in header.actions()[0].defaultWidget().findChildren(plate.QLabel) if w.width() == 34)
picture = ring.grab().toImage()
teal = sum(picture.pixelColor(x, y).green() > picture.pixelColor(x, y).red() + 40
           for x in range(picture.width()) for y in range(picture.height()))
check(teal > 20, f"the layer glyph keeps its colour ({teal} pixels)")
sip.delete(header)
for remote in (True, False):
    guarded = Guarded("Point" if remote else "missing", "Guard", "memory" if remote else "ogr")
    guarded.remote = remote
    plate.summary([guarded], None, 0)
    check(not guarded.calls, "no count for " + ("remote" if remote else "invalid"))

guarded = Guarded("Point", "Local", "memory")
guarded.remote = False
plate.summary([guarded], None, 0)
check(guarded.calls == 1, "one local count")
menu = stock()
original = menu.actions()
with patch.object(controller, "shift_pressed", return_value=True):
    prepare(menu)
check(menu.actions() == original and not menu.styleSheet(), "Shift leaves stock menu untouched")
sip.delete(menu)
controller.CATALOG["layer_menu_style"].run(panel)
menu = stock()
original = menu.actions()
prepare(menu)
check(menu.actions() == original + [hook.actions["style"]] and menu.actions()[-1].text() == "Biruni menu",
      "classic adds only the return row")
hook.actions["style"].trigger()
sip.delete(menu)
app.processEvents()
check(not controller.classic(), "return to Plate")

panel.health.problems[point.id()] = ["edits", "broken", "slow", "empty", "crs"]
correct = True
for turn in range(50):
    menu = prepare(stock())
    before = len(panel.calls)
    for action in hook.actions.values():
        for cycle in range(3):
            gc.collect()
        action.trigger()
    correct &= len(panel.calls) == before
    sip.delete(menu)
    app.processEvents()
    correct &= controller.classic()
    controller.toggle_style()
    correct &= panel.calls[before:] == [(key, point.id()) for key in hook.actions if key != "style"]
check(correct, "50 menus: three collections before every action, dispatch after destruction")
panel.health.problems.clear()
large = QgsVectorLayer("Point", "Large", "memory")
large.dataProvider().addFeatures([QgsFeature()] * 200000)
project.addMapLayer(large)
choose(large)
times = []
for turn in range(12):
    menu = stock()
    start = perf_counter()
    prepare(menu)
    times.append((perf_counter() - start) * 1000)
    sip.delete(menu)
check(large.featureCount() == 200000 and max(times) < 15, f"200,000 features: max {max(times):.2f} ms")
menu = prepare(stock())
menu.show()
hook.actions["solo"].trigger()
project.removeMapLayer(large.id())
check(not menu.isVisible() and not sip.isdeleted(menu), "removal closes without deleting")
app.processEvents()
check(panel.calls[-1] == "Layer no longer available.", "missing target reported")
sip.delete(menu)
choose(point)
with patch.object(plate, "heading", side_effect=ValueError("forced")):
    for turn in range(3):
        menu = stock()
        original = [(action, action.text(), action.icon().cacheKey()) for action in menu.actions()]
        prepare(menu)
        check(original == [(action, action.text(), action.icon().cacheKey()) for action in menu.actions()]
              and not menu.styleSheet(), "rollback " + str(turn + 1))
        sip.delete(menu)
menu = prepare(stock())
check(hook.failures == 3 and not menu.accessibleName(), "three failures disable the hook")
sip.delete(menu)
hook.teardown()
check(panel.view.menuProvider() is provider and panel.charter is None and not panel.view.findChildren(LayerMenu)
      and not panel.view.receivers(panel.view.contextMenuAboutToShow), "teardown restores view")
project.clear()
sip.delete(panel.window)
print("FAILURES: " + str(len(failures)) if failures else "ALL PASS")
sys.exit(int(bool(failures)))
