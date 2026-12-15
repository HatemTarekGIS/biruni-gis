"""Map menu latency, ownership, selection and coordinate formats."""
from time import perf_counter
from types import SimpleNamespace

from menu_fixture import QMenu, app, appearance, host, plugin, project, shots, window
from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsPointXY, QgsVectorLayer
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import QPoint, QEvent
from qgis.PyQt.QtGui import QAction
from biruni import coords
from biruni.menus.canvas import CanvasMenu
from biruni.menus.testing import rows

def language(lang, mode):
    appearance(lang, mode)


def picture(menu, name):
    menu.ensurePolished()
    menu.resize(menu.sizeHint())
    assert menu.height() <= 768
    assert menu.grab().save(str(shots / (name + ".png")))


class Click:
    def pos(self):
        return QPoint(15, 60)

    def mapPoint(self):
        return QgsPointXY(31.2357, 30.0444)


def build(hook):
    menu = QMenu(window)
    stock = menu.addMenu("Copy Coordinate")
    stock.addAction("EPSG:4326")
    first = QAction("Survey", window)
    menu.addAction(first)
    start = perf_counter()
    hook.context(menu, Click())
    second = menu.addAction("GPS")
    menu.aboutToShow.emit()
    elapsed = (perf_counter() - start) * 1000
    assert not hook.failures and stock.menuAction() in menu.actions()
    assert menu.actions()[-1].menu().actions() == [first, second]
    assert first.text() == "Survey"
    first.deleteLater()
    return menu, elapsed


def main():
    canvas = QgsMapCanvas(window)
    canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    layers = [QgsVectorLayer("Point?crs=EPSG:4326", "Parcels", "memory") for _ in range(200)]
    layer = layers[0]
    project.addMapLayers(layers)
    layer.dataProvider().addFeatures([QgsFeature() for _ in range(32)])
    layer.selectAll()
    plugin.iface = SimpleNamespace(mapCanvas=window.centralWidget, activeLayer=canvas.currentLayer)
    window.setCentralWidget(canvas)
    canvas.setCurrentLayer(layer)
    canvas.zoomScale(25000)
    hook = CanvasMenu(plugin)
    samples = []
    for _ in range(50):
        menu, elapsed = build(hook)
        samples.append(elapsed)
        menu.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    print(f"200 layers, cold {samples[0]:.2f} ms, warm max {max(samples[1:]):.2f} ms", flush=True)
    assert max(samples) < 15
    menu, _ = build(hook)
    assert "Parcels" in menu.accessibleName() and "32" in menu.accessibleName()
    actions = {a.menu_row.key: a for a in rows(menu)}
    for label, value in coords.formats(31.2357, 30.0444):
        actions[label].trigger()
        app.processEvents()
        assert app.clipboard().text() == value
    actions["identify"].trigger()
    assert not plugin.runner.calls
    app.processEvents()
    assert plugin.runner.calls == ["identify"]
    for lang, mode in (("ar", "light"), ("ar", "dark"), ("fr", "light")):
        language(lang, mode)
        menu, _ = build(hook)
        picture(menu, f"canvas_{lang}_{mode}")
        picture(next(a.menu() for a in rows(menu) if a.menu_row.key == "copy_as"), f"formats_{lang}_{mode}")
    layer.removeSelection()
    menu, _ = build(hook)
    assert not next(a for a in rows(menu) if a.menu_row.key == "zoom_selection").isEnabled()
    menu.show()
    project.removeMapLayer(layer.id())
    assert not menu.isVisible()
    hook.teardown()
    host.teardown()
    project.clear()
    print("ALL PASS", flush=True)


if __name__ == "__main__":
    main()
