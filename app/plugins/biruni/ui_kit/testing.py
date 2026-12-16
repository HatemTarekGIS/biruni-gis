"""Helpers for the kit's tests and for the tests of the windows built from it. Never imported by the program.

A test is a plain script run offscreen through ``engine\\bin\\python-qgis.bat``. ``boot()`` refuses to start on any
other platform, so a test can never open a window on the owner's screen, and it gives the run its own empty
profile folder, so the owner's settings are never read or written."""
import ast
import gc
import json
import os
import random
import tempfile

from qgis.PyQt.QtCore import QDate, Qt
from qgis.PyQt.QtWidgets import QApplication, QBoxLayout, QDockWidget, QMainWindow, QWidget

_app = None


def boot(lang="en", font="Segoe UI", point=9):
    """The one QgsApplication of the run, offscreen, with an empty profile. ``lang`` is an interface language
    code ("en", "ar"); Arabic also switches the layout direction."""
    global _app
    if _app is None:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="kit_profile_")
        os.environ.setdefault("BIRUNI_NO_LIVE", "1")
        os.environ.setdefault("BIRUNI_NO_UPDATES", "1")
        from qgis.core import QgsApplication

        _app = QgsApplication([], True)
        _app.initQgis()
        from qgis.PyQt.QtGui import QGuiApplication

        if QGuiApplication.platformName() != "offscreen":
            raise RuntimeError("the kit's tests run offscreen only")
    from qgis.PyQt.QtGui import QFont

    from .. import i18n

    i18n.init(lang)
    _merge_kit_strings(i18n)
    QApplication.setLayoutDirection(Qt.LayoutDirection.RightToLeft if i18n.is_rtl() else Qt.LayoutDirection.LeftToRight)
    QApplication.setFont(QFont(font, point))
    return _app


def _merge_kit_strings(i18n):
    """The kit's own strings live in tests/data/strings/ui_kit.json until the integrator merges them into the
    language files; a test sees them as if they were merged."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), *([os.pardir] * 4), "tests", "data", "strings",
                        "ui_kit.json")
    if i18n.lang() == "en" or not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    i18n._strings.update(data.get(i18n._code) or data.get(i18n.lang()) or {})


class _Bar:
    def __getattr__(self, _name):
        return self._nothing

    @staticmethod
    def _nothing(*_a, **_k):
        return None


class _Iface:
    def __init__(self):
        from qgis.gui import QgsMapCanvas

        self.mw = QMainWindow()
        self.mw.setObjectName("KitTestWindow")
        self.canvas = QgsMapCanvas(self.mw)
        self.mw.setCentralWidget(self.canvas)

    def mainWindow(self):
        return self.mw

    def mapCanvas(self):
        return self.canvas

    def messageBar(self):
        return _Bar()


class FakePlugin:
    """What a kit widget needs of the plugin: iface, mw, theme (the real ThemeManager) and the theme hook that
    reaches every dock with a ``refresh_theme``, as BiruniPlugin._on_theme_changed does."""

    def __init__(self, mode="light"):
        from ..theme import ThemeManager

        self.iface = _Iface()
        self.mw = self.iface.mw
        self.theme = ThemeManager(self.mw)
        self.toolbox = None
        self.tracking = None
        self.start = None
        self.shell = None
        self.docks = []
        self.theme.on_change(self._on_theme_changed)
        self.set_theme(mode)

    def _on_theme_changed(self):
        for dock in self.mw.findChildren(QDockWidget):
            if hasattr(dock, "refresh_theme"):
                dock.refresh_theme()

    def set_theme(self, mode):
        self.theme.set_mode(mode)
        pump(0)

    def tokens(self):
        return self.theme.tokens()


def pump(ms=0):
    """Run the event loop for ``ms`` milliseconds (0: once)."""
    from qgis.PyQt.QtTest import QTest

    if ms > 0:
        QTest.qWait(ms)
    QApplication.processEvents()


def grab(widget, path):
    """widget.grab() written as a PNG; returns the pixmap. The widget is shown first (offscreen) so layouts run."""
    if not widget.isVisible():
        widget.show()
    pump(0)
    pm = widget.grab()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    pm.save(path)
    return pm


def checker():
    """``check(ok, what)`` printing PASS/FAIL, and ``done()`` printing ALL PASS or the number of failures and
    returning the exit code."""
    fails = []

    def check(ok, what):
        print(("PASS " if ok else "FAIL ") + what)
        if not ok:
            fails.append(what)
        return bool(ok)

    def done():
        print("ALL PASS" if not fails else f"{len(fails)} FAILED")
        return 1 if fails else 0

    return check, done


_KINDS = ("residential", "residential", "commercial", "industrial", "park", "road", "school")


def make_layer(kind, n, crs="EPSG:4326"):
    """An in-memory layer of ``n`` features ("point", "line" or "polygon") in ``crs``, deterministic, with the
    fields id, name, use (7 values), area, built (a date). Not added to the project."""
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry,
                           QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer)

    shape = {"point": "Point", "line": "LineString", "polygon": "Polygon"}[kind]
    layer = QgsVectorLayer(f"{shape}?crs={crs}&field=id:integer&field=name:string&field=use:string"
                           "&field=area:double&field=built:date", f"kit_{kind}", "memory")
    dst = QgsCoordinateReferenceSystem(crs)
    box = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), dst,
                                 QgsProject.instance()).transformBoundingBox(QgsRectangle(30.0, 29.0, 31.0, 30.0))
    rnd = random.Random(7)
    w, h = box.width(), box.height()
    step = min(w, h) / 400
    feats = []
    for i in range(n):
        x = box.xMinimum() + rnd.random() * (w - 4 * step)
        y = box.yMinimum() + rnd.random() * (h - 4 * step)
        if kind == "point":
            geom = QgsGeometry.fromPointXY(QgsPointXY(x, y))
        elif kind == "line":
            geom = QgsGeometry.fromPolylineXY([QgsPointXY(x, y), QgsPointXY(x + step * 2, y + step * rnd.random()),
                                               QgsPointXY(x + step * 3, y + step * 2)])
        else:
            a, b = step * (1 + rnd.random()), step * (1 + rnd.random())
            geom = QgsGeometry.fromPolygonXY([[QgsPointXY(x, y), QgsPointXY(x + a, y), QgsPointXY(x + a, y + b),
                                               QgsPointXY(x, y + b), QgsPointXY(x, y)]])
        f = QgsFeature(layer.fields())
        f.setGeometry(geom)
        f.setAttributes([i + 1, f"Item {i + 1}", _KINDS[i % len(_KINDS)], round(rnd.random() * 2000, 2),
                         QDate(2000 + i % 27, 1 + i % 12, 1 + i % 28)])
        feats.append(f)
        if len(feats) == 20000:
            layer.dataProvider().addFeatures(feats)
            feats = []
    if feats:
        layer.dataProvider().addFeatures(feats)
    layer.updateExtents()
    return layer


# ---- checks ----------------------------------------------------------------------------------------------------
_CONNECTING = {"connect", "singleShot", "setSlot", "addAction"}


class _Walker(ast.NodeVisitor):
    def __init__(self, path):
        self.path = path
        self.found = []
        self.nested = [set()]

    def _report(self, node, what):
        self.found.append(f"{self.path}:{node.lineno}: {what}")

    def visit_FunctionDef(self, node):
        inner = {n.name for n in ast.walk(node) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n is not node}
        self.nested.append(self.nested[-1] | inner)
        self.generic_visit(node)
        self.nested.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node):
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        if name in _CONNECTING:
            for arg in list(node.args) + [k.value for k in node.keywords]:
                for sub in ast.walk(arg):
                    if isinstance(sub, ast.Lambda):
                        self._report(sub, f"lambda in {name}()")
                    elif isinstance(sub, ast.Call):
                        f = sub.func
                        fn = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                        if fn == "partial":
                            self._report(sub, f"partial in {name}()")
                    elif isinstance(sub, ast.Name) and sub.id in self.nested[-1]:
                        self._report(sub, f"nested function '{sub.id}' in {name}()")
        self.generic_visit(node)


def closures_in(package_dir):
    """Lines (file:line: what) where a lambda, functools.partial or nested function is given to ``connect``,
    ``QTimer.singleShot`` or similar, under ``package_dir`` (a folder or one file). Empty when the path is absent."""
    found = []
    paths = []
    if os.path.isfile(package_dir):
        paths = [package_dir]
    else:
        for root, dirs, files in os.walk(package_dir):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            paths += [os.path.join(root, f) for f in files if f.endswith(".py")]
    for path in sorted(paths):
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read(), path)
        walker = _Walker(path)
        walker.visit(tree)
        found += walker.found
    return found


def assert_no_closures(package_dir):
    found = closures_in(package_dir)
    if found:
        raise AssertionError("closures connected to signals or timers:\n" + "\n".join(found))


def assert_rtl(widget):
    """The widget, every horizontal box layout and every wrapped row in it run from the right. Raises AssertionError otherwise."""
    problems = []
    if not widget.isVisible():
        widget.show()
    pump(0)
    if not widget.isRightToLeft():
        problems.append("the widget is not right to left")
    for w in [widget] + widget.findChildren(QWidget):
        lay = w.layout()
        if not isinstance(lay, QBoxLayout) or lay.direction() not in (QBoxLayout.Direction.LeftToRight,
                                                                      QBoxLayout.Direction.RightToLeft):
            continue
        xs = []
        for i in range(lay.count()):
            item = lay.itemAt(i)
            child = item.widget()
            if child is not None and child.isVisibleTo(widget) and child.width() > 0:
                xs.append(child.mapTo(widget, child.rect().center()).x())
        if len(xs) >= 2 and xs != sorted(xs, reverse=True):
            problems.append(f"{w.objectName() or type(w).__name__}: items run left to right {xs}")
    from .flow import FlowLayout

    for w in [widget] + widget.findChildren(QWidget):
        lay = w.layout()
        if not isinstance(lay, FlowLayout):
            continue
        rows = {}
        for i in range(lay.count()):
            item = lay.itemAt(i)
            if item.widget() is not None and item.widget().isVisibleTo(widget):
                rows.setdefault(item.geometry().y() // 4 * 4, []).append(item.geometry().x())
        for y, xs in rows.items():
            if len(xs) >= 2 and xs != sorted(xs, reverse=True):
                problems.append(f"{w.objectName() or type(w).__name__}: a wrapped row at y={y} runs left to right {xs}")
    if problems:
        raise AssertionError("; ".join(problems))


def gc_storm(times=3):
    """Collect garbage and deliver deferred deletes, several times."""
    from qgis.PyQt.QtCore import QEvent

    for _ in range(times):
        gc.collect()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QApplication.processEvents()
    gc.collect()

