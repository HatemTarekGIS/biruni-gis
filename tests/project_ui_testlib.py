"""Fixtures shared by tests/test_project_ui.py and tests/test_project_ui_shots.py: a project folder with old versions and
a layer that lost its file, a fake plugin that has what the windows ask of a plugin, and checks that read a window."""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
PLUGINS = os.path.join(HERE, "..", "app", "plugins")
sys.path.insert(0, PLUGINS)
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.ui_kit import testing  # noqa: E402

STRINGS = os.path.join(HERE, "data", "strings", "project_ui.json")
WORK = tempfile.mkdtemp(prefix="biruni_pui_")


def boot(lang, point=9):
    """Offscreen with an empty profile; this window set's strings are merged as if the coordinator had merged them."""
    testing.boot(lang, point=point)
    from biruni import i18n

    if lang != "en" and os.path.exists(STRINGS):
        with open(STRINGS, encoding="utf-8") as f:
            data = json.load(f)
        i18n._strings.update(data.get(i18n._code) or data.get(lang) or {})


class Bar:
    """A message bar that remembers what it was told."""

    def __init__(self):
        self.said = []

    def __getattr__(self, name):
        def say(*a, **k):
            self.said.append((name, a))
        return say


class Plugin(testing.FakePlugin):
    """The kit's fake plugin with what these windows ask of a plugin."""

    def __init__(self, mode="light"):
        super().__init__(mode)
        bar = Bar()
        self.bar = bar
        self.iface.messageBar = self._bar
        self.iface.activeLayer = self._none
        self.iface.setActiveLayer = self._none
        self.activity = _Activity()

    def _bar(self):
        return self.bar

    @staticmethod
    def _none(*_a):
        return None


class _Activity:
    @staticmethod
    def flush():
        return None

    @staticmethod
    def log(*_a, **_k):
        return None


def make_project(name="Alpha", base=None):
    """A project folder with a database, a layer whose file is gone (roads), a temporary layer (parcels) and seven
    versions on four days. -> (folder, project file, database)."""
    from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsVectorFileWriter, QgsVectorLayer

    from biruni import history, project as bp

    base = base or WORK
    os.makedirs(base, exist_ok=True)
    root, qgz, gpkg = bp.create_folder_structure(base, name)
    prj = QgsProject.instance()
    prj.clear()
    prj.setFileName(qgz)
    gone = os.path.join(base, "old place", "roads.shp")
    os.makedirs(os.path.dirname(gone), exist_ok=True)
    src = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer", "roads", "memory")
    f = QgsFeature(src.fields())
    f.setGeometry(QgsGeometry.fromWkt("POINT(31 30)"))
    f.setAttributes([1])
    src.dataProvider().addFeatures([f])
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "ESRI Shapefile"
    QgsVectorFileWriter.writeAsVectorFormatV3(src, gone, prj.transformContext(), opts)
    prj.addMapLayer(QgsVectorLayer(gone, "roads", "ogr"))
    prj.write(qgz)
    now = dt.datetime.now().replace(hour=15, minute=40, second=0, microsecond=0)
    for days, hours, note, manual in ((0, 0, "", False), (0, 2, "", False), (0, 5, "Before the survey data", True),
                                      (1, 0, "", False), (3, 1, "", False), (40, 0, "", False), (41, 0, "", False)):
        history.make_version(root, qgz, gpkg, note=note, manual=manual, now=now - dt.timedelta(days=days, hours=hours))
    prj.clear()
    found = os.path.join(base, "moved")
    os.makedirs(found, exist_ok=True)
    for ext in (".shp", ".shx", ".dbf", ".prj", ".cpg"):          # the file is gone from its place and sits elsewhere
        p = gone[:-4] + ext
        if os.path.exists(p):
            shutil.move(p, os.path.join(found, "roads" + ext))
    prj.read(qgz)                                                  # the roads layer comes back without its data
    prj.addMapLayer(QgsVectorLayer("Polygon?crs=EPSG:4326", "parcels", "memory"))
    return root, qgz, gpkg


def pump_until(cond, ms=8000):
    from qgis.PyQt.QtWidgets import QApplication

    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def clipped(widget):
    """Labels and buttons whose text does not fit where it is placed (a wrapped label: the height it asks for)."""
    from qgis.PyQt.QtWidgets import QLabel, QPushButton

    bad = []
    for w in widget.findChildren(QLabel):
        if not w.isVisibleTo(widget) or not w.text() or "<" in w.text():
            continue
        if w.wordWrap():
            need = w.heightForWidth(w.width())
            if w.width() > 0 and w.height() + 1 < need:
                bad.append(f"{w.objectName() or 'label'} {w.text()[:30]!r}: {w.height()} < {need}")
        elif w.objectName() not in ("", "KitTitle") and w.width() + 2 < w.fontMetrics().horizontalAdvance(w.text()):
            bad.append(f"{w.objectName()} {w.text()[:30]!r}: {w.width()} < {w.fontMetrics().horizontalAdvance(w.text())}")
    for b in widget.findChildren(QPushButton):
        if b.isVisibleTo(widget) and b.text() and b.width() + 2 < b.fontMetrics().horizontalAdvance(b.text()) + 16:
            bad.append(f"button {b.text()!r}: {b.width()}")
    return bad


def cleanup():
    from qgis.core import QgsProject

    QgsProject.instance().clear()
    shutil.rmtree(WORK, ignore_errors=True)
