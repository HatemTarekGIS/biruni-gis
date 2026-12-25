"""Offscreen regression and timing checks against the shipped engine."""
import json
import sys
from pathlib import Path
from time import perf_counter
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "app/plugins"))
from biruni.ui_kit import testing

app = testing.boot("en")
from qgis.core import QgsApplication, QgsProject, QgsSettings, QgsVectorLayer
from qgis.gui import QgsDualView
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtTest import QSignalSpy
from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtWidgets import QDialog, QDockWidget, QToolBar, QVBoxLayout, QWidget

from biruni import icons, i18n, tables_ui, select_ui
from biruni.tables_ui import aliases, nulls
from biruni.tables_ui.controls import ACTIONS
from biruni.tables_ui.look import TableLook

check, done = testing.checker()
project = QgsProject.instance()
plugin = testing.FakePlugin()
strings = json.loads((HERE / "data/strings/tables.json").read_text(encoding="utf8"))
check(len(strings) == 6 and all(set(v) == set(strings["ar"]) for v in strings.values()), "six complete languages")
testing.assert_no_closures(Path(tables_ui.__file__).parent)
s = QgsSettings()
s.remove("qgis/nullValue")
s.remove("qgis/null-value")
start = perf_counter()
undo = tables_ui.install(plugin)
print("Watcher %.2f ms" % ((perf_counter() - start) * 1000))
check(QgsApplication.nullRepresentation() == "(empty)", "unset NULL")
i18n.init("ar")
i18n._strings.update(strings["ar"])
nulls.apply()
check(QgsApplication.nullRepresentation() == "(فارغ)", "language follows our default")
QgsApplication.setNullRepresentation("missing")
nulls.apply()
check(QgsApplication.nullRepresentation() == "missing", "custom NULL survives")
QgsApplication.setNullRepresentation("NULL")
i18n.init("en")
nulls.apply()
check(QgsApplication.nullRepresentation() == "NULL", "NULL chosen by the user after our default stays")
nulls.apply()
check(QgsApplication.nullRepresentation() == "NULL", "also at the next start")
QgsApplication.setNullRepresentation("(empty)")
nulls.apply()
i18n.init("ar")
i18n._strings.update(strings["ar"])
nulls.apply()
check(QgsApplication.nullRepresentation() == "(فارغ)", "our word chosen again follows the language again")
i18n.init("en")
nulls.apply()
s.remove(nulls.KEY)
QgsApplication.setNullRepresentation("NULL")
nulls.apply()
check(QgsApplication.nullRepresentation() == "(empty)", "a profile we never touched: NULL is the engine's default")
s.setValue("qgis/nullValue", "custom")
i18n.init("ar")
nulls.apply()
check(QgsApplication.nullRepresentation() == "(empty)", "legacy profile override survives")
s.remove("qgis/nullValue")
i18n.init("en")

uri = "Point?field=photo:string&field=note:string" + "".join("&field=" + k + ":double" for k in aliases.TECHNICAL)
photos = QgsVectorLayer(uri, "field_photos", "memory")
photos.setFieldAlias(1, "Keep")
project.addMapLayer(photos)
check(photos.attributeAlias(0) == "Photo" and photos.attributeAlias(1) == "Keep", "only empty aliases")
check(all(photos.attributeTableConfig().columnHidden(i) for i in range(2, 10)), "eight technical fields hidden")
other = QgsVectorLayer(uri, "private", "memory")
project.addMapLayer(other)
check(not other.attributeAlias(0), "unrelated layers unchanged")
other.setName("field_photos")
config = other.attributeTableConfig()
config.setColumnWidth(0, 210)
other.setAttributeTableConfig(config)
aliases.apply(other)
check(other.attributeTableConfig() == config, "custom column widths survive")
track = QgsVectorLayer("Point?field=seen:string&field=name:string", "Team", "memory")
track.setCustomProperty("biruni/field-team", "example")
project.addMapLayer(track)
check(track.attributeAlias(0) == "Last seen" and track.attributeAlias(1) == "Surveyor", "team property")


def build(layer, dock):
    win = QDockWidget(plugin.mw) if dock else QDialog()
    win.setWindowTitle("stock")
    table = QWidget(win)
    if dock:
        win.setWidget(table)
    else:
        QVBoxLayout(win).addWidget(table)
    table.setObjectName("QgsAttributeTableDialog/" + layer.id())
    layout = QVBoxLayout(table)
    bar = QToolBar(table)
    bar.setObjectName("mToolbar")
    bar.setIconSize(QSize(16, 16))
    layout.addWidget(bar)
    for name in ACTIONS:
        act = QAction(icons.icon("home", "#121212"), name, table)
        act.setObjectName("mAction" + name)
        bar.addAction(act)
    dual = QgsDualView(table)
    dual.setObjectName("mMainView")
    dual.init(layer, plugin.iface.mapCanvas())
    layout.addWidget(dual)
    return win, table, bar, dual


for n in (1, 100000, 0):
    layer = testing.make_layer("point", n)
    project.addMapLayer(layer)
    win, table, bar, dual = build(layer, n == 100000)
    act = table.findChild(QAction, "mActionExpressionSelect")
    old = act.icon().cacheKey()
    original = {a.objectName(): a.icon().cacheKey() for a in bar.actions()}
    view = dual.tableView()
    header = view.horizontalHeader()
    style = header.styleSheet()
    if n == 100000:
        standins = Mock()
        standins.installed.return_value = [True, True]
        plugin._select_ui = {"standins": standins}
    start = perf_counter()
    app.focusChanged.emit(None, bar)
    print("Dress %d rows %.2f ms" % (n, (perf_counter() - start) * 1000))
    app.focusChanged.emit(bar, view)
    testing.gc_storm(2)
    check(len(table.findChildren(TableLook)) == 1 and bar.iconSize().width() == 20, "dressed once")
    check(view.alternatingRowColors() and header.styleSheet() != style, "grid and headers")
    check(act.icon().cacheKey() != old and act.isVisible() == (n != 100000), "icons and conditional selection")
    check(all(a.icon().cacheKey() != original.get(a.objectName()) and not a.icon().pixmap(20, 20).isNull()
              for a in bar.actions()), "all named actions render")
    if n == 100000:
        with patch.object(select_ui, "open") as launch:
            table.findChild(QAction, "BiruniTableSelect").trigger()
            launch.assert_called_once_with(plugin, "data", layer.id())
        with patch.object(select_ui, "open", return_value=None):
            fired = QSignalSpy(act.triggered)
            table.findChild(QAction, "BiruniTableSelect").trigger()
            check(act.isVisible() and len(fired) == 1, "unavailable Select falls back to stock")
        plugin._select_ui = {}
    check(f"{n:,} features" in win.windowTitle(), "feature count")
    if n:
        layer.selectByIds([1])
        check("1 selected" in win.windowTitle(), "selection title")
    else:
        check(win.windowTitle().endswith("0 features"), "empty title")
    light = act.icon().cacheKey()
    plugin.set_theme("dark")
    check(act.icon().cacheKey() != light and "#1B1F24" in header.styleSheet(), "live theme")
    undo()
    check(win.windowTitle() == "stock" and act.icon().cacheKey() == old and act.isVisible()
          and header.styleSheet() == style and bar.iconSize().width() == 16, "restore")
    win.deleteLater()
    testing.pump()
    project.removeMapLayer(layer.id())
    plugin.set_theme("light")
    undo = tables_ui.install(plugin)
win, table, bar, dual = build(track, False)
app.focusChanged.emit(None, bar)
win.deleteLater()
testing.gc_storm()
check(not undo.__self__.looks, "closed table releases its controller")
with patch.object(TableLook, "refresh", side_effect=ValueError("test")), patch("biruni.tables_ui.watch.LOG") as log:
    for i in range(4):
        win, table, bar, dual = build(track, False)
        app.focusChanged.emit(None, bar)
        check(bar.iconSize() == QSize(16, 16) and win.windowTitle() == "stock", "failed styling rolls back")
        win.deleteLater()
        testing.gc_storm()
    check(log.warning.call_count == 3, "three failures disable the watcher")
undo()
project.clear()
raise SystemExit(done())
