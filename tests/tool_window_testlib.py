"""What the tests of Biruni's tool window share: the offscreen application with the engine's tools, a stand-in for the
program's window, the texts of a language, and layers on disk. Not a test itself."""
import json
import os
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("BIRUNI_NO_LIVE", "1")
os.environ.setdefault("BIRUNI_NO_UPDATES", "1")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from biruni.ui_kit import testing  # noqa: E402

_kit = None


def boot(lang="en", mode="light", install=True):
    """-> (plugin, check, done). The engine's tools are registered, Biruni's too, the tool window is installed."""
    global _kit
    app = testing.boot(lang)
    from qgis.core import QgsApplication
    from qgis.PyQt.QtCore import QTranslator

    import qgis.utils

    plugin = testing.FakePlugin(mode)
    iface = plugin.iface
    _complete(iface)
    qgis.utils.iface = iface
    sys.path.insert(0, os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))
    from processing.core.Processing import Processing

    Processing.initialize()
    if QgsApplication.processingRegistry().providerById("biruni") is None:
        from biruni.algorithms import BiruniProvider

        _complete.provider = BiruniProvider()
        QgsApplication.processingRegistry().addProvider(_complete.provider)
    if QgsApplication.processingRegistry().providerById("sagang") is None:      # the SAGA tools of the program
        try:
            from processing_saga_nextgen.processing.provider import SagaNextGenAlgorithmProvider

            _complete.saga = SagaNextGenAlgorithmProvider()
            QgsApplication.processingRegistry().addProvider(_complete.saga)
        except Exception as e:  # noqa: BLE001 - a tree without the plugin still tests the rest
            print("no SAGA provider:", e)
    if lang != "en":
        from biruni import engine_texts, i18n

        translator = QTranslator(app)
        if translator.load(os.path.join(QgsApplication.pkgDataPath(), "i18n", f"qgis_{lang}.qm")):
            app.installTranslator(translator)
        os.environ["QGIS_LOCALE"] = lang
        from qgis.core import QgsSettings

        QgsSettings().setValue("locale/overrideFlag", True)
        QgsSettings().setValue("locale/userLocale", lang)
        engine_texts.install(plugin)
        extra = os.environ.get("BIRUNI_STRINGS")
        if extra and os.path.exists(extra):
            with open(extra, encoding="utf-8") as f:
                i18n._strings.update(json.load(f).get(lang, {}))
    from biruni import tool_guard, tool_window

    plugin.theme.apply()
    if install:
        tool_window.install(plugin)
    tool_guard.install()
    check, done = testing.checker()
    return plugin, check, done


def _complete(iface):
    """The few calls the engine's tool window makes on the program's window."""
    from qgis.core import QgsProject
    from qgis.gui import QgsLayerTreeView, QgsMessageBar
    from qgis.core import QgsLayerTreeModel

    tree = QgsLayerTreeView(iface.mw)
    model = QgsLayerTreeModel(QgsProject.instance().layerTreeRoot(), tree)
    tree.setModel(model)
    tree.hide()
    bar = QgsMessageBar(iface.mw)
    bar.hide()
    iface.layerTreeView = lambda: tree
    iface.messageBar = lambda: bar
    iface.browserModel = lambda: None
    iface.activeLayer = lambda: _complete.active


_complete.active = None
_complete.provider = None


def set_active(layer):
    _complete.active = layer


def folder(name="tw_"):
    return tempfile.mkdtemp(prefix=name)


def make_file(kind, n, crs="EPSG:32636", name=None, driver="GPKG"):
    """A kit layer written to disk and added to the project. -> the layer"""
    from qgis.core import QgsProject, QgsVectorFileWriter, QgsVectorLayer

    source = testing.make_layer(kind, n, crs)
    name = name or f"{kind}s"
    path = os.path.join(folder(), name + (".gpkg" if driver == "GPKG" else ".shp"))
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = driver, "UTF-8"
    QgsVectorFileWriter.writeAsVectorFormatV3(source, path, QgsProject.instance().transformContext(), options)
    layer = QgsVectorLayer(path, name, "ogr")
    QgsProject.instance().addMapLayer(layer)
    return layer


def wait(condition, seconds=30):
    """Runs the event loop until ``condition()`` is true. -> whether it became true"""
    import time

    end = time.time() + seconds
    while time.time() < end:
        testing.pump(20)
        if condition():
            return True
    return False


def finish(code):
    """Ends a test without the engine's slow and fragile teardown."""
    sys.stdout.flush()
    os._exit(code)
