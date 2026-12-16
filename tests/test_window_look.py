"""The look of the engine's windows: the side lists, the code editors, the help text, the bands, the feature picker."""
import sys
from types import SimpleNamespace

sys.path.insert(0, "app/plugins")
from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsSettings, QgsVectorLayer
from qgis.gui import QgsCodeEditorExpression, QgsExpressionBuilderWidget, QgsFeaturePickerWidget, QgsGui
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QPalette
from qgis.PyQt.QtWidgets import QComboBox, QDialog, QMainWindow, QTextBrowser, QTreeView, QVBoxLayout

app = QgsApplication([], True)
app.initQgis()
from biruni import theme, window_look

bad = []


def check(name, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + name, extra)
    if not ok:
        bad.append(name)


old = QgsSettings().value(window_look.SCHEME, "")
QgsSettings().remove(window_look.SCHEME)
mw = QMainWindow()
mw.setStyleSheet("QLabel { color: red; }")
manager = theme.ThemeManager(mw)
manager.set_mode("light")
manager.set_mode("dark")
check("the engine's own rules stay first, ours are there once",
      mw.styleSheet().startswith("QLabel { color: red; }") and mw.styleSheet().count(theme.MARK) == 2)
check("and they are the dark ones", theme.TOKENS["dark"]["panel"] in mw.styleSheet()
      and theme.TOKENS["light"]["panel"] not in mw.styleSheet())

undo = window_look.install(SimpleNamespace(iface=SimpleNamespace(mainWindow=lambda: mw), theme=manager))
look = undo.__self__
check("both schemes are registered", {"biruni_light", "biruni_dark"} <= set(QgsGui.codeEditorColorSchemeRegistry().schemes()))
editor = QgsCodeEditorExpression()
check("a code editor is dark", editor.lexer().paper(0).name() == theme.TOKENS["dark"]["base"].lower(), editor.lexer().paper(0).name())

box = QDialog()
lay = QVBoxLayout(box)
text = QTextBrowser()
text.setObjectName("textShortHelp")
text.setHtml("<h2 style='color:#555555'>Title</h2><p style='color:#666666'>Help</p>")
layer = QgsVectorLayer("Point?field=n:string", "x", "memory")
for name in ("a", "b"):
    f = QgsFeature(layer.fields())
    f.setAttributes([name])
    f.setGeometry(QgsGeometry.fromWkt("POINT(0 0)"))
    layer.dataProvider().addFeatures([f])
picker, builder = QgsFeaturePickerWidget(), QgsExpressionBuilderWidget(None)
picker.setLayer(layer)
for w in (text, picker, builder):
    lay.addWidget(w)
box.show()
app.processEvents()
look.dress(box)
html = text.toHtml()
check("the help text is readable", "#555555" not in html and "#666666" not in html and html.count(theme.TOKENS["dark"]["text"].lower()) >= 2)
model = builder.findChild(QTreeView, "mExpressionTreeView").model()
bands = {model.index(r, 0).data(Qt.ItemDataRole.BackgroundRole).color().name() for r in range(model.rowCount())
         if model.index(r, 0).data(Qt.ItemDataRole.BackgroundRole) is not None}
check("the bands of the function list are ours", bands == {theme.TOKENS["dark"]["hover"].lower()}, bands)
combo = picker.findChild(QComboBox)
pal = combo.lineEdit().palette()
pal.setColor(QPalette.ColorRole.Text, Qt.GlobalColor.black)
combo.lineEdit().setPalette(pal)
box.windowHandle().setProperty("biruniLook", True)
look.dress(box)
ink = lambda: combo.lineEdit().palette().color(QPalette.ColorRole.Text).name()
check("the picked feature is written in our colour", ink() == theme.TOKENS["dark"]["text"].lower())
combo.lineEdit().setText("b")
combo.lineEdit().setPalette(pal)
app.processEvents()
check("and so is the next one", ink() == theme.TOKENS["dark"]["text"].lower(), ink())

manager.set_mode("light")
look.dress(box)
check("the help text follows a theme switch", theme.TOKENS["light"]["text"].lower() in text.toHtml()
      and theme.TOKENS["dark"]["text"].lower() not in text.toHtml())
check("the scheme follows it too", QgsSettings().value(window_look.SCHEME) == "biruni_light")
QgsSettings().setValue(window_look.SCHEME, "solarized")
manager.set_mode("dark")
check("a scheme the user chose stays", QgsSettings().value(window_look.SCHEME) == "solarized")
QgsSettings().setValue(window_look.SCHEME, "biruni_dark")
undo()
check("removing it leaves the engine's scheme", QgsSettings().value(window_look.SCHEME) == "default"
      and "biruni_dark" not in QgsGui.codeEditorColorSchemeRegistry().schemes())
QgsSettings().setValue(window_look.SCHEME, old) if old else QgsSettings().remove(window_look.SCHEME)
print("ALL PASS" if not bad else f"{len(bad)} FAILED: {bad}")
sys.stdout.flush()
import os
os._exit(bool(bad))
