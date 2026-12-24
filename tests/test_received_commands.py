r"""Commands that arrive in a layer are held until the user allows them (review G5-02, G5-06).

Run:  engine\bin\python-qgis.bat tests\test_received_commands.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-commands-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (Qgis, QgsAction, QgsApplication, QgsAttributeEditorContainer,  # noqa: E402
                       QgsAttributeEditorQmlElement, QgsCoordinateTransformContext, QgsLayerDefinition, QgsProject,
                       QgsVectorFileWriter, QgsVectorLayer)
from qgis.gui import QgsMessageBar  # noqa: E402
from qgis.PyQt.QtCore import QEventLoop, QTimer  # noqa: E402
from qgis.PyQt.QtWidgets import QDialog, QMainWindow, QPlainTextEdit, QPushButton  # noqa: E402
from qgis.PyQt.QtXml import QDomDocument  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni import received_commands as rc  # noqa: E402
from biruni.team import snapshot  # noqa: E402

failures = []
Type = Qgis.AttributeActionType


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def pump(ms=60):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class Iface:
    def __init__(self):
        self.window = QMainWindow()
        self.bar = QgsMessageBar(self.window)

    def mainWindow(self):  # noqa: N802
        return self.window

    def messageBar(self):  # noqa: N802
        return self.bar


def points(name="parcels"):
    return QgsVectorLayer("Point?crs=EPSG:4326&field=a:string", name, "memory")


def action(kind, name, command):
    return QgsAction(kind, name, command, "", False, name, {"Feature", "Canvas"}, "")


HOSTILE = [(Type.Generic, "Open photo", 'cmd /c "[% @project_folder %]/x.cmd"'),
           (Type.OpenUrl, "Open file", "[% @project_folder %]/open.vbs"),
           (Type.GenericPython, "py", "import os"), (Type.Windows, "win", "calc.exe"),
           (Type.OpenUrl, "share", "file://server/share/a.exe")]
SAFE = (Type.OpenUrl, "site", 'https://example.org/?id=[% "a" %]')
QML = 'import QtQuick 2.0\nItem { Component.onCompleted: Qt.openUrlExternally("x.vbs") }'


def hostile(name="parcels"):
    lyr = points(name)
    for spec in HOSTILE + [SAFE]:
        lyr.actions().addAction(action(*spec))
    lyr.actions().setDefaultAction("Canvas", lyr.actions().actions()[0].id())
    form = lyr.editFormConfig()
    form.setLayout(Qgis.AttributeFormLayout.DragAndDrop)
    form.clearTabs()
    root = form.invisibleRootContainer()
    tab = QgsAttributeEditorContainer("tab", root)
    widget = QgsAttributeEditorQmlElement("photo", tab)
    widget.setQmlCode(QML)
    tab.addChildElement(widget)
    root.addChildElement(tab)
    lyr.setEditFormConfig(form)
    return lyr


def names(lyr):
    return sorted(a.name() for a in lyr.actions().actions())


def qml_of(lyr):
    form = lyr.editFormConfig()           # the elements belong to it: it must live while they are read
    return [e.qmlCode() for _p, e in rc._qml_elements(form.invisibleRootContainer())]


def only():
    return next(iter(project.mapLayers().values()))


def settle():
    pump()
    return only()


work = tempfile.mkdtemp(prefix="job #3 ملف ").replace("\\", "/")
project = QgsProject.instance()
project.addMapLayer(hostile())
project.write(work + "/job.qgs")
QgsLayerDefinition.exportLayerDefinition(work + "/a.qlr", project.layerTreeRoot().children())
only().saveNamedStyle(work + "/a.qml")
project.clear()

plain = points("source")
options = QgsVectorFileWriter.SaveVectorOptions()
options.layerName = "t"
QgsVectorFileWriter.writeAsVectorFormatV3(plain, work + "/styled.gpkg", QgsCoordinateTransformContext(), options)
styled = QgsVectorLayer(work + "/styled.gpkg|layername=t", "t", "ogr")
styled.actions().addAction(action(Type.Generic, "Open photo", "calc.exe"))
styled.saveStyleToDatabaseV2("t", "", True, "")
del styled

iface = Iface()
gate = rc.Gate(iface, project)
gate.install()

# an ordinary project: nothing is asked
ordinary = points("roads")
ordinary.actions().addAction(action(*SAFE))
ordinary.setMapTipTemplate('<b>[% "a" %]</b>')
project.addMapLayer(ordinary)
project.write(work + "/plain.qgs")
project.clear()
project.read(work + "/plain.qgs")
pump()
check(names(only()) == ["site"] and not rc.held(only()) and gate.bar is None, "an ordinary project asks nothing")
project.clear()

# a received project
project.read(work + "/job.qgs")
lyr = settle()
check(names(lyr) == ["site"], f"only the web action is left after opening ({names(lyr)})")
check(qml_of(lyr) == [""], "the QML widget's code is out")
check(len(rc.held(lyr)) == len(HOSTILE) + 1, "everything else is held")
check(gate.bar is not None and str(len(HOSTILE) + 1) in gate.bar.text(), "one bar says how many")
check(len(iface.bar.items()) == 1, "and there is only one")
dialog = rc.HeldDialog(gate.holding(), iface.window)
shown = dialog.findChild(QPlainTextEdit).toPlainText()
check(all(c in shown for _k, _n, c in HOSTILE) and QML in shown, "the dialog shows the exact text of each")
check(dialog.keep.isDefault() and not dialog.allow.isDefault() and not dialog.allow.autoDefault(),
      '"Keep blocked" is the default')
dialog.reject()
project.write(work + "/saved.qgs")
project.clear()
project.read(work + "/saved.qgs")
lyr = settle()
check(names(lyr) == ["site"] and len(rc.held(lyr)) == len(HOSTILE) + 1, "saving without allowing loses nothing")
project.clear()

for label, add in (("a .qlr", lambda: QgsLayerDefinition.loadLayerDefinition(work + "/a.qlr", project,
                                                                             project.layerTreeRoot())),
                   ("a style kept in a GeoPackage", lambda: project.addMapLayer(
                       QgsVectorLayer(work + "/styled.gpkg|layername=t", "t", "ogr")))):
    add()
    lyr = settle()
    check(all(a.type() == Type.OpenUrl and a.name() == "site" for a in lyr.actions().actions()) and rc.held(lyr),
          f"{label}: held")
    project.clear()

doc = QDomDocument()
with open(work + "/a.qml", "rb") as f:
    doc.setContent(f.read())
for label, apply in (("a .qml loaded on a layer", lambda x: x.loadNamedStyle(work + "/a.qml")),
                     ("a style imported (paste, database)", lambda x: x.importNamedStyle(doc))):
    project.addMapLayer(points())
    apply(only())
    lyr = settle()
    check(names(lyr) == ["site"] and not any(qml_of(lyr)) and len(rc.held(lyr)) == len(HOSTILE) + 1, f"{label}: held")
    project.clear()

# allow: everything comes back, and is remembered
project.read(work + "/saved.qgs")
lyr = settle()
rc.HeldDialog.exec = lambda self: self.allow.click()     # the user presses "Allow"
gate.show_dialog()
pump()
check(names(lyr) == sorted([n for _k, n, _c in HOSTILE + [SAFE]]) and qml_of(lyr) == [QML] and not rc.held(lyr),
      "Allow gives everything back")
check(lyr.actions().defaultAction("Canvas").name() == "Open photo", "the default action too")
check(gate.bar is None, "and the bar goes")
project.clear()
project.read(work + "/job.qgs")
lyr = settle()
check(len(lyr.actions().actions()) == len(HOSTILE) + 1 and qml_of(lyr) == [QML] and gate.bar is None,
      "the allowed project opens as it is next time")
project.clear()

# the same file name with a changed command asks again
changed = points()
changed.actions().addAction(action(Type.Generic, "Open photo", "calc.exe /other"))
gate.uninstall()
project.addMapLayer(changed)
project.write(work + "/job.qgs")
project.clear()
gate.install()
project.read(work + "/job.qgs")
lyr = settle()
check(not lyr.actions().actions() and len(rc.held(lyr)) == 1, "a changed command asks again")
project.clear()


# the user's own action: typed in the engine's action editor and accepted. Stand-ins with the engine's class names.
class QgsAttributeActionPropertiesDialog(QDialog):
    def __init__(self, text=""):
        super().__init__()
        self.edit = QPlainTextEdit(text, self)
        QPushButton("OK", self)


class QgsVectorLayerProperties(QgsAttributeActionPropertiesDialog):      # abstract, notes, map tip
    pass


def use(dialog, typed=None):
    dialog.show()
    if typed is not None:
        dialog.edit.setPlainText(typed)
    dialog.accept()
    pump()


# text the sender put in a field a dialog shows is not the user's: pressing OK allows nothing
sent = "calc.exe /received"
project.addMapLayer(points())
use(QgsVectorLayerProperties(sent))                  # the abstract holds the command, OK
use(QgsVectorLayerProperties(), typed=sent)          # even typed there: not an editor of commands
use(QgsAttributeActionPropertiesDialog(sent))        # an editor accepted without a change
only().actions().addAction(action(Type.Generic, "x", sent))
only().styleChanged.emit()
lyr = settle()
check(not lyr.actions().actions() and len(rc.held(lyr)) == 1, "text a dialog only showed allows nothing")
# "Allow" allows what was shown, not what arrived while the dialog was open
dialog = rc.HeldDialog(gate.holding(), iface.window)
lyr.actions().addAction(action(Type.Generic, "late", "calc.exe /late\u202e"))
rc.gate(lyr)
dialog.allow.click()
pump()
check(names(lyr) == ["x"] and len(rc.held(lyr)) == 1, "a command that arrived after the reading stays held")
text = rc.HeldDialog(gate.holding(), iface.window).text.toPlainText()
check("<U+202E>" in text and "\u202e" not in text, "a character that reorders text is written out")
project.clear()

use(QgsAttributeActionPropertiesDialog(), typed="notepad.exe mine.txt")
project.addMapLayer(points())
only().actions().addAction(action(Type.Generic, "mine", "notepad.exe mine.txt"))
only().styleChanged.emit()
lyr = settle()
check(names(lyr) == ["mine"] and not rc.held(lyr), "an action the user typed stays")
project.write(work + "/mine.qgs")
rc._typed.clear()                                   # a new session
project.clear()
project.read(work + "/mine.qgs")
lyr = settle()
check(names(lyr) == ["mine"], "and their saved project keeps it")
copy = lyr.clone()
project.addMapLayer(copy)
pump()
check(names(copy) == ["mine"], "a duplicated layer too")
project.clear()

# a command that takes its target from the data is allowed for this folder only
url = '[% "a" %]'
project.addMapLayer(points())
use(QgsAttributeActionPropertiesDialog(), typed=url)
only().actions().addAction(action(Type.OpenUrl, "open", url))
only().styleChanged.emit()
settle()
project.write(work + "/url.qgs")
os.makedirs(work + "/elsewhere")
project.write(work + "/elsewhere/url.qgs")          # "Save As"
pump()
check(names(only()) == ["open"], '"Save As" keeps the user\'s own')
project.clear()                                     # another project: what was typed is forgotten
check(not rc._typed, "what was typed belongs to its project")
project.read(work + "/elsewhere/url.qgs")
check(names(settle()) == ["open"], "and the copy opens as saved")
project.clear()
received = points()
received.actions().addAction(action(Type.OpenUrl, "open", url))
os.makedirs(work + "/from a stranger")
gate.uninstall()
project.addMapLayer(received)
project.write(work + "/from a stranger/job.qgs")
project.clear()
gate.install()
project.read(work + "/from a stranger/job.qgs")
lyr = settle()
check(not lyr.actions().actions() and len(rc.held(lyr)) == 1,
      "the same field command in another sender's project asks again")
project.clear()

# a team room's map still loses everything
lyr = hostile()
rc.gate(lyr)
snapshot.sanitize(lyr)
check(not lyr.actions().actions() and not rc.held(lyr) and not any(qml_of(lyr)),
      "a room's layer keeps no action, held one or QML")

gate.uninstall()
print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.stdout.flush()
os._exit(1 if failures else 0)
