import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app/plugins"), str(ROOT / "app/python")]
from biruni.ui_kit import testing

import json
import time
from unittest.mock import Mock, patch
from qgis.core import QgsCoordinateReferenceSystem, QgsPointXY, QgsProject, QgsRectangle, QgsSettings
from qgis.PyQt.QtCore import QObject, QTimer, Qt
from qgis.PyQt.QtTest import QTest, QSignalSpy
from qgis.gui import QgsStatusBar
from qgis.PyQt.QtWidgets import QLabel, QToolButton, QMessageBox, QLineEdit
from qgis.PyQt.QtNetwork import QNetworkInformation

lang = os.environ.get("STATUS_LANG", "ar")
app = testing.boot(lang)
from biruni import i18n
from biruni.ui_kit import fmt
from biruni.statusbar import feed, install
from biruni.statusbar.bar import STOCK
from biruni.statusbar.menus import HIDDEN

strings = json.loads((ROOT / "tests/data/strings/status.json").read_text(encoding="utf8"))
i18n._strings.update(strings.get(lang, {}))
check, done = testing.checker()
plugin = testing.FakePlugin()
plugin.runner = Mock()
mw, canvas = plugin.mw, plugin.iface.canvas
host = QgsStatusBar(mw)
plugin.iface.statusBarIface = lambda: host
mw.statusBar().addPermanentWidget(host, 1)
for name in STOCK:
    label = QLabel(name)
    label.setObjectName(name)
    host.addPermanentWidget(label)
log = QToolButton()
log.setObjectName("mMessageLogViewerButton")
host.addPermanentWidget(log)
mw.resize(1700, 420)
canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
canvas.setCenter(QgsPointXY(31, 30))
host.showMessage(i18n.tr('Ready'))
canvas.setExtent(QgsRectangle(30, 29, 32, 31))
canvas.zoomScale(5000)
mw.show()
testing.pump(30)
settings = QgsSettings()
settings.remove("biruni/statusbar")
start = time.perf_counter()
undo = install(plugin)
print("Install %.2f ms" % ((time.perf_counter() - start) * 1000))
bar = undo.__self__
testing.pump(180)
parts = bar.parts
check(all(host.findChild(QLabel, n).isHidden() for n in STOCK), "stock controls hidden")
check(parts["rotation"].isHidden() and bar.position == "…", "empty project")
shots = os.environ.get("STATUS_SHOTS")


def grab(name, widget=host):
    if shots:
        testing.grab(widget, os.path.join(shots, f"{lang}_{plugin.theme.mode()}_{name}.png"))


class Capture(QObject):
    def dismiss(self):
        dialog = app.activeModalWidget()
        if dialog:
            grab(self.name, dialog)
            dialog.reject()

    def capture(self, key):
        self.name = key
        QTimer.singleShot(200, self.dismiss)
        parts[key].click()


capture = Capture(mw)
grab("empty")
if lang == "ar":
    testing.assert_rtl(bar)
p = QgsPointXY(31.234567, 30.123456)
updates = QSignalSpy(bar.mouse_timer.timeout)
start = time.perf_counter()
for i in range(1000):
    canvas.xyCoordinates.emit(p)
elapsed = 1000 * (time.perf_counter() - start)
testing.pump(80)
print("1000 moves %.2f ms, %d updates" % (elapsed, len(updates)))
check(elapsed < 15 and 0 < len(updates) <= 21 and "30.123456" in bar.position, "coordinate budget")
for style in ("dms", "utm", "dd"):
    parts["coords"].click()
    check(settings.value(fmt.COORD_KEY) == style and bar.position == fmt.coord(p.x(), p.y()), style)
parts["copy"].click()
check(app.clipboard().text() == "30.123456, 31.234567", "copy without bidi marks")
parts["goto"].click()
app.clipboard().setText("geo:29,32")
QTest.keyClick(bar.editor, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
check(bar.editor.isHidden() and abs(canvas.center().x() - 32) < .001, "navigate locally")
canvas.setRotation(12)
check(not parts["rotation"].isHidden(), "rotation visible")
parts["rotation"].click()
check(parts["rotation"].isHidden(), "rotation reset")
feed.publish("team", {"members": 4})
check(not parts["team"].isHidden(), "team feed appears")
parts["team"].click()
check(plugin.runner.execute.call_args.args[0].id == "team_room", "team command")
menu = bar.choices()
choice = next(a for a in menu.actions() if a.data() == "team")
choice.trigger()
check(parts["team"].isHidden() and "team" in settings.value(HIDDEN), "persistent choice")
choice.trigger()
feed.clear("team")
check(parts["team"].isHidden(), "team cleared")
project = QgsProject.instance()
view = project.viewSettings()
view.setMapScales([500, 2500])
view.setUseProjectScales(True)
scales = bar.popup("scale")
check([a.data() for a in scales.actions() if a.data()] == view.mapScales(), "project scale choices")
lock = next(a for a in scales.actions() if a.isCheckable())
lock.trigger()
check(canvas.scaleLocked(), "lock scale")
lock.trigger()
field = scales.findChild(QLineEdit)
field.setText("1:5,000")
field.returnPressed.emit()
check(abs(canvas.scale() - 5000) < 100, "typed scale")
view.setUseProjectScales(False)
layer = testing.make_layer("line", 2100)
project.addMapLayer(layer)
layer.selectByIds([1, 2])
layer.startEditing()
layer.changeAttributeValue(1, 1, "new")
testing.pump(230)
check(bar.count == 2 and bool(bar.total), "inline geodesic length")
check(bar.dirty == 1 and not parts["snap"].isHidden(), "editing and unsaved changes")
parts["snap"].click()
feed.publish("phones", {"count": 3, "photos_today": 41})
feed.publish("team", {"members": 4})
canvas.setRotation(12)
bar.network(QNetworkInformation.Reachability.Disconnected)
check(parts["offline"].needed(), "offline with active feed")
for mode in (["light", "dark"] if lang == "ar" else ["light"]):
    plugin.set_theme(mode)
    check(bar.message_line().palette().text().color().name().lower() == bar.colors["text"].lower(),
          "message follows " + mode)
    if shots:
        layer.removeSelection()
        layer.rollBack()
        feed.clear("team")
        feed.clear("phones")
        canvas.setRotation(0)
        bar.xy, bar.position = None, "…"
        bar.refresh("coords", "copy")
        testing.pump(200)
        grab("empty")
        layer.startEditing()
        layer.changeAttributeValue(1, 1, "new")
        layer.selectByIds([1, 2])
        feed.publish("phones", {"count": 3, "photos_today": 41})
        feed.publish("team", {"members": 4})
        canvas.setRotation(12)
        bar.moved(p)
        testing.pump(200)
        capture.capture("edits")
        capture.capture("crs")
        mw.resize(1400, 420)
        testing.pump(30)
        for style in ("dms", "utm", "dd"):
            parts["coords"].click()
            grab(style)
        canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
        canvas.setCenter(QgsPointXY(3450904, 3503549))
        bar.check_crs()
        check(bar.severity == "warning", "Mercator warning")
        grab("warning")
        canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        canvas.setCenter(QgsPointXY(31, 30))
        bar.check_crs()
        bar.moved(p)
        bar.tick()
    for width in (2560, 1400, 900):
        mw.resize(width, 420)
        testing.pump(45)
        grab(str(width))
        check(mw.width() == width and bar.width() <= host.width() and all(
            w.height() >= w.fontMetrics().height() and bar.rect().contains(w.geometry())
            for w in parts.values() if w.isVisible()), f"{mode} fits {width}")
    check("phones" in bar.overflow, "narrow bar keeps feeds in More")
    if shots:
        for key in ("more", "scale", "choices"):
            popup = bar.choices() if key == "choices" else bar.popup(key)
            grab(key, popup)
            popup.hide()
            testing.pump()
        bar.begin_address()
        grab("address")
        bar.editor.setText("https://maps.app.goo.gl/abc")
        bar.travel()
        check(not bar.editor.isHidden(), "short link keeps input open")
        for tip in app.topLevelWidgets():
            if tip.isVisible() and tip.windowType() == Qt.WindowType.ToolTip:
                grab("short-link", tip)
        bar.end_address()
        bar.total = "…"
        bar.refresh("selection")
        mw.resize(1700, 420)
        grab("loading")
        bar.recount()
with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
    parts["edits"].click()
    check(layer.isModified(), "declining save preserves edits")
with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
    parts["edits"].click()
testing.pump(60)
check(bar.dirty == 0 and bar.editable, "commit clears warning in edit mode")
layer.selectAll()
testing.pump(550)
check(bar.count == 2100 and bar.total not in ("", "…"), "background length")
layer.rollBack()
poly = testing.make_layer("polygon", 3)
project.addMapLayer(poly)
poly.selectAll()
layer.removeSelection()
testing.pump(210)
check(bar.count == 3 and bool(bar.total), "polygon area")
project.removeMapLayer(poly.id())
testing.gc_storm()
project.clear()
testing.pump(620)
check(not bar.count and not bar.watches and not any(t.isActive() for t in bar.timers), "idle after clearing project")
choice.trigger()
undo()
check(all(not host.findChild(QLabel, n).isHidden() for n in STOCK), "stock controls restored")
testing.pump()
undo = install(plugin)
check(undo.__self__.parts["team"].isHidden(), "choice survives reinstall")
bar = undo.__self__
with patch.object(bar.parts["phones"], "refresh", side_effect=ValueError("test")):
    feed.publish("phones", {"count": 1})
check(bar.parts["phones"].isHidden() and bar.parts["scale"].isVisible(), "one segment can fail independently")
undo()
with patch("biruni.statusbar.bar.Strip.setup_navigation", side_effect=RuntimeError("test")):
    try:
        install(plugin)
    except RuntimeError:
        check(all(not host.findChild(QLabel, n).isHidden() for n in STOCK), "rollback after installation failure")
feed.clear("team")
feed.clear("phones")
mw.close()
testing.pump()
raise SystemExit(done())
