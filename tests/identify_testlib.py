"""Shared set-up of the Identify tests: the kit's boot, the package's strings merged like the integrator will, a plugin
whose iface knows the active layer, the identify action, a pan action and the calls the card makes (attribute table,
feature form), and a stand-in for the engine's identify tool (a Python class with the engine's class name)."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from biruni.ui_kit import testing  # noqa: E402


def boot(lang="en"):
    os.chdir(tempfile.mkdtemp(prefix="identify_cwd_"))       # the engine writes its style database where it runs
    app = testing.boot(lang)
    from biruni import i18n

    path = os.path.join(HERE, "data", "strings", "identify.json")
    if lang != "en" and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        for key, value in (data.get(i18n._code) or data.get(i18n.lang()) or {}).items():
            i18n._strings.setdefault(key, value)
    return app


def _engine_tool_class():
    from qgis.gui import QgsMapTool

    class QgsMapToolIdentifyAction(QgsMapTool):       # same class name as the engine's tool, which Python cannot make
        pass

    return QgsMapToolIdentifyAction


def make_plugin(mode="light"):
    from qgis.PyQt.QtCore import QObject, pyqtSignal
    from qgis.PyQt.QtGui import QAction

    engine_cls = _engine_tool_class()

    class Iface(QObject):
        currentLayerChanged = pyqtSignal(object)

        def __init__(self, inner):
            super().__init__()
            self.inner = inner
            self.active = None
            self.calls = []
            self.engine_tool = engine_cls(inner.mapCanvas())
            self.identify_action = QAction("Identify", inner.mainWindow())
            self.identify_action.setCheckable(True)
            self.identify_action.triggered.connect(self._engine_identify)
            self.pan_tool = _engine_pan(inner.mapCanvas())
            self.pan_action = QAction("Pan", inner.mainWindow())
            self.pan_action.setCheckable(True)
            self.pan_action.triggered.connect(self._pan)

        def _engine_identify(self, _checked=False):
            self.inner.mapCanvas().setMapTool(self.engine_tool)

        def _pan(self, _checked=False):
            self.inner.mapCanvas().setMapTool(self.pan_tool)

        def mainWindow(self):
            return self.inner.mainWindow()

        def mapCanvas(self):
            return self.inner.mapCanvas()

        def messageBar(self):
            return self.inner.messageBar()

        def activeLayer(self):
            return self.active

        def actionIdentify(self):
            return self.identify_action

        def actionPan(self):
            return self.pan_action

        def showAttributeTable(self, layer, expression=""):
            self.calls.append(("table", layer.id(), expression))

        def openFeatureForm(self, layer, feature, update_only=False, modal=True):
            self.calls.append(("form", layer.id(), feature.id()))

    plugin = testing.FakePlugin(mode)
    plugin.iface = Iface(plugin.iface)
    return plugin


def _engine_pan(canvas):
    from qgis.gui import QgsMapTool

    class PanStandIn(QgsMapTool):
        pass

    return PanStandIn(canvas)


def photo(folder, name, w=640, h=480, rgb=(200, 90, 40)):
    """A PNG file, returns its path."""
    from qgis.PyQt.QtGui import QColor, QImage, QPainter

    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(QColor(*rgb))
    p = QPainter(image)
    p.fillRect(w // 4, h // 4, w // 2, h // 2, QColor(250, 230, 170))
    p.end()
    path = os.path.join(folder, name)
    image.save(path)
    return path


def temp_folder():
    return tempfile.mkdtemp(prefix="identify_test_")


def parcels_layer(folder=None, photos=()):
    """A polygon layer "Parcels" in EPSG:4326 with two features: a 0.001 x 0.001 degree square at (30, 30) and a second
    one beside it. Fields cover every kind the card formats. Not added to the project."""
    from qgis.core import QgsEditorWidgetSetup, QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer
    from qgis.PyQt.QtCore import QDate

    layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=id:integer&field=name:string&field=use:string"
                           "&field=built:date&field=price:double&field=link:string&field=doc:string"
                           "&field=notes:string(5000)&field=owner_id:integer&field=empty:string&field=secret:string"
                           "&field=photo:string(2000)&field=active:integer", "Parcels", "memory")
    layer.setFieldAlias(1, "Parcel name")
    layer.setEditorWidgetSetup(2, QgsEditorWidgetSetup("ValueMap", {"map": [{"Residential": "res"},
                                                                          {"Commercial": "com"}]}))
    layer.setEditorWidgetSetup(10, QgsEditorWidgetSetup("Hidden", {}))
    layer.setEditorWidgetSetup(12, QgsEditorWidgetSetup("CheckBox", {"CheckedState": "1", "UncheckedState": "0"}))
    doc = os.path.join(folder, "deed-1042.pdf") if folder else ""
    if folder:
        with open(doc, "wb") as f:
            f.write(b"%PDF-1.4\n")
    feats = []
    for i, (x0, name) in enumerate(((30.0, "Parcel 1042"), (30.002, "Parcel 1043"))):
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromPolygonXY([[QgsPointXY(x0, 30.0), QgsPointXY(x0 + 0.001, 30.0),
                                                   QgsPointXY(x0 + 0.001, 30.001), QgsPointXY(x0, 30.001),
                                                   QgsPointXY(x0, 30.0)]]))
        f.setAttributes([1042 + i, name, "res", QDate(2026, 3, 12), 1250.5, "https://example.com/p/1042", doc,
                         "x" * 1000 if i == 0 else "short note", 7, "", "hidden value",
                         ";".join(photos) if i == 0 else "", 1])
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    layer.updateExtents()
    return layer


def show_layer(plugin, layer, extent=None):
    """Adds the layer to the project and the canvas, sizes the canvas and sets its extent. -> the canvas."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsProject, QgsRectangle

    QgsProject.instance().addMapLayer(layer)
    canvas = plugin.iface.mapCanvas()
    canvas.resize(600, 400)
    canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    canvas.setLayers([layer])
    canvas.setExtent(extent or QgsRectangle(29.998, 29.9985, 30.0045, 30.0015))
    canvas.refresh()
    testing.pump(30)
    return canvas


def click_at(canvas, x, y):
    """Pixel of a map position."""
    from qgis.core import QgsPointXY

    p = canvas.mapSettings().mapToPixel().transform(QgsPointXY(x, y))
    return int(round(p.x())), int(round(p.y()))
