"""Shared by the tests of the result page, the recent runs and the undo: the engine's own tool window, built
offscreen, with ``before_run`` and ``after_run`` around it the way the dressed window calls them. The runs are real
runs of real tools; only the host is a stand-in."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
from biruni.ui_kit import testing  # noqa: E402

app = testing.boot(os.environ.get("BIRUNI_TEST_LANG", "en"))
from qgis import utils  # noqa: E402
from qgis.core import QgsApplication, QgsProject  # noqa: E402

sys.path.insert(0, os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)

from qgis.PyQt.QtWidgets import QMessageBox  # noqa: E402

boxes = []
QMessageBox.warning = staticmethod(lambda _p, _t, text, *a, **k: boxes.append(text))
QMessageBox.question = staticmethod(lambda _p, _t, text, *a, **k: QMessageBox.StandardButton.Yes)

from processing.gui import algorithm_widget  # noqa: E402
from biruni.tool_window import result  # noqa: E402

AlgorithmWidget = algorithm_widget.AlgorithmWidget
records = []
facts_log = []


class Host:
    def __init__(self, widget, in_place=False):
        self.widget = widget
        self.alg = widget.algorithm()
        self.alg_id = self.alg.id()
        self.in_place = in_place

    def parameters(self):
        return self.widget.createProcessingParameters()

    def window(self):
        return self.widget


_old_finish = AlgorithmWidget.finish


def _finish(self, successful, res, context, feedback, in_place=False):
    out = _old_finish(self, successful, res, context, feedback, in_place=in_place)
    ticket = getattr(self, "_ticket", None)
    if ticket is not None:
        records.append(result.after_run(ticket, successful, res, context, feedback))
    return out


AlgorithmWidget.finish = _finish


def window(alg_id, parameters=None, in_place=False):
    alg = QgsApplication.processingRegistry().createAlgorithmById(alg_id)
    widget = AlgorithmWidget(alg, in_place=in_place)
    if parameters:
        widget.mainWidget().setParameters(parameters)
    return widget


def run(alg_id, parameters=None, in_place=False, cancel=False, before=None, during=None):
    """Runs the tool in its window. -> the RunRecord (None when the engine refused to start)."""
    widget = window(alg_id, parameters, in_place)
    host = Host(widget, in_place)
    widget._ticket = result.before_run(host, host.parameters(), None)
    if cancel or during:
        def about(_context, w=widget):
            if cancel:
                w.feedback.cancel()
            if during:
                during(w)
        widget.algorithmAboutToRun.connect(about)
    records.clear()
    widget.runAlgorithm()
    for _ in range(600):
        if records or not widget.isRunning():
            break
        testing.pump(20)
    testing.pump(30)
    record = records[-1] if records else None
    if record is not None:
        record.host = host
    return record


class Canvas:
    def __init__(self):
        from qgis.gui import QgsMapCanvas

        self.canvas = QgsMapCanvas()


class Iface(testing._Iface):
    """The kit's stand-in, plus what the result page and the engine's in-place window ask of the program."""

    def __init__(self):
        super().__init__()
        self.active = None
        self.shown = []
        self.pushed = []

    def activeLayer(self):
        return self.active

    def showLayerProperties(self, layer):
        self.shown.append(layer.name())

    def messageBar(self):
        from qgis.gui import QgsMessageBar

        if not hasattr(self, "bar"):
            self.bar = QgsMessageBar(self.mw)
        return self.bar


def use_iface():
    iface = Iface()
    utils.iface = iface
    algorithm_widget.iface = iface
    return iface


def layer(name, n=20, kind="polygon", crs="EPSG:32636"):
    made = testing.make_layer(kind, n, crs)
    made.setName(name)
    QgsProject.instance().addMapLayer(made)
    return made


def clear():
    QgsProject.instance().removeAllMapLayers()


def texts(widget):
    """Every word the card shows, hidden parts left out."""
    from qgis.PyQt.QtWidgets import QAbstractButton, QLabel

    out = []
    for w in widget.widget().findChildren(QLabel) + widget.widget().findChildren(QAbstractButton):
        if w.isVisibleTo(widget.widget()):
            out.append(w.text())
    return "\n".join(out).replace("\u200b", "").replace("\u2066", "").replace("\u2068", "").replace("\u2069", "").replace("\u200f", "")


def button(widget, text):
    from qgis.PyQt.QtWidgets import QPushButton

    for b in widget.findChildren(QPushButton):
        if b.text().replace("\u2068", "").replace("\u2069", "") == text:
            return b
    return None
