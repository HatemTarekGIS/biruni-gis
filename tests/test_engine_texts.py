"""The engine's windows: better Arabic for single texts, no Help button, no page of the QGIS project."""
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "app", "plugins"), os.path.join(ROOT, "scripts")]
from qgis.core import QgsApplication, QgsSettings  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
from qgis.PyQt.QtCore import QCoreApplication, QLocale, QTranslator, QUrl  # noqa: E402
from qgis.PyQt.QtGui import QAction, QDesktopServices  # noqa: E402
from qgis.PyQt.QtWidgets import QDialog, QDialogButtonBox, QLineEdit, QMainWindow, QPushButton  # noqa: E402

import engine_catalogue  # noqa: E402
import make_engine_texts  # noqa: E402
from biruni import engine_texts, no_engine_help  # noqa: E402

fails = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)


check("the .qm files are compiled from the .json files", not make_engine_texts.main(check=True))
marks = re.compile(r"%L?\d|%n|\{\w*\}")
for path in glob.glob(os.path.join(engine_texts.FOLDER, "*.json")):
    texts = json.load(open(path, encoding="utf-8"))
    bad = [s for rows in texts.values() for s, t in rows.items()
           if not t.strip() or sorted(marks.findall(s)) != sorted(marks.findall(t))
           or s.count("&") == 0 and t.count("&") or "ميزات" in t or "\u0627\u0644\u0627\u0644\u063a" in t]
    check(os.path.basename(path) + ": placeholders kept, nothing empty", not bad)
    print("     ", bad[:5])


class Iface:
    def __init__(self, w):
        self.w = w

    def mainWindow(self):
        return self.w


class Plugin:
    def __init__(self, w):
        self.iface = Iface(w)


engine = QTranslator(app)
kept = os.path.join(engine_catalogue.KEPT, "qgis_ar.qm")      # the engine's file before Biruni's texts went into it
if not os.path.exists(kept):
    kept = os.path.join(QgsApplication.i18nPath(), "qgis_ar.qm")
check("the engine's Arabic is loaded", engine.load(kept))
app.installTranslator(engine)
mw = QMainWindow()
old = QCoreApplication.translate("MainWindow", "Paste Features")
act = QAction(old, mw)
turn = QAction("Scale Feature", mw)
turn.setToolTip("<b>Scale Feature</b> (X)<p>Ctrl+click to set the base point.</p>")
view = QAction("العرض", mw)          # a word of the main window that another engine window uses for something else
status = QLineEdit(QCoreApplication.translate("QgisApp", "Ready"), mw)
status.setEnabled(False)
QgsApplication.setLocale(QLocale("ar"))
undo = engine_texts.install(Plugin(mw))
tr = QCoreApplication.translate
check("Cancel is written right", tr("QObject", "Cancel") == "إلغاء")
check("a text for any context", tr("SomeDialog", "Random colors") == "ألوان عشوائية")
check("a text without a replacement stays", tr("Nothing", "no such text") == "no such text")
check("what was built before gets the new text", old != act.text() == tr("MainWindow", "Paste Features"))
check("a word of another window does not reach the main window", view.text() == "العرض")
check("the status bar's message", status.text() == "جاهز")
check("also what the engine had left in English", turn.text() == tr("QgisApp", "Scale Feature(s)") != "Scale Feature(s)"
      and "Ctrl+click" not in turn.toolTip() and turn.toolTip().count("<p>") == 1 and "(X)" in turn.toolTip())
from qgis.PyQt.QtCore import QCoreApplication  # noqa: E402
many = [QCoreApplication.translate("QgisApp", "%n feature(s) selected on layer %1.", None, n) for n in (0, 1, 2, 7, 120)]
check("texts with a number, for any number", [m.split(": ")[-1] for m in many] == ["0", "1", "2", "7", "120"]
      and all(m.startswith("العناصر المحددة") for m in many))
undo()
app.removeTranslator(engine)
with open(kept, "rb") as f:
    both = engine_catalogue.merge(f.read(), json.load(open(os.path.join(engine_texts.FOLDER, "ar.json"), encoding="utf-8")))
whole = QTranslator(app)
check("the engine's file with Biruni's texts in it loads", whole.loadFromData(both))
app.installTranslator(whole)
check("ours come first in it", tr("QObject", "Cancel") == "إلغاء" and tr("SymbolLayer", "Simple Fill") == "تعبئة بسيطة")
many = [tr("QgisApp", "%n feature(s) selected on layer %1.", None, n) for n in (0, 1, 2, 7, 120)]
check("with a number too", all(m.startswith("العناصر المحددة") for m in many))
check("and the engine's own are all still there", tr("APIRequestResponseDialog", "Response") == "استجابة")
app.removeTranslator(whole)
app.installTranslator(engine)
check("undone", tr("SomeDialog", "Random colors") == "Random colors")
FLAG = "locale/overrideFlag"          # a language another test saved in this profile would win over setLocale()
saved = QgsSettings().value(FLAG)
QgsSettings().setValue(FLAG, False)
QgsApplication.setLocale(QLocale("en"))
undo = engine_texts.install(Plugin(mw))
check("English: only the program's name changes", tr("QgisApp", "Exit QGIS") == "Exit Biruni")
check("the engine's version is named as the engine's", "Biruni engine" in tr("QgisApp", "QGIS version"))
undo()
QgsApplication.setLocale(QLocale("de"))
check("a language without texts: nothing to do", engine_texts.install(Plugin(mw)) is None)
QgsSettings().setValue(FLAG, saved) if saved is not None else QgsSettings().remove(FLAG)
credits = ("Check QGIS Version", "Donate to QGIS", "QGIS Home Page", "QGIS Sustaining Members")  # never shown: removed actions
for path in glob.glob(os.path.join(engine_texts.FOLDER, "*.json")):
    left = [s for rows in json.load(open(path, encoding="utf-8")).values() for s, t in rows.items() if "QGIS" in t and s not in credits]
    check(os.path.basename(path) + ": no text names the engine's project", not left)
    print("     ", left[:5])

B = QDialogButtonBox.StandardButton
dlg = QDialog()
box = QDialogButtonBox(B.Ok | B.Help, dlg)
named = QPushButton("?", dlg)
named.setObjectName("mHelpButton")
keep = QPushButton("Helpers", dlg)
check("two Help buttons found", no_engine_help.sweep(dlg) == 2)
check("and hidden, the others stay", box.button(B.Help).isHidden() and named.isHidden() and not keep.isHidden()
      and not box.button(B.Ok).isHidden())

guard = no_engine_help.HelpGuard(mw)
doc = os.path.join(QgsApplication.pkgDataPath(), "doc", "nohelp.html")
check("pages of the engine are dropped", guard.is_engine_page(QUrl.fromLocalFile(doc))
      and guard.is_engine_page(QUrl("https://docs.qgis.org/latest/en/")))
check("other addresses and files open", not any(guard.is_engine_page(u) for u in (
    QUrl("https://biruni-gis.com/"), QUrl.fromLocalFile("D:/x/plan.pdf"))))
seen = []
guard.is_engine_page = lambda url: seen.append(url.toString()) or True
QDesktopServices.openUrl(QUrl("https://biruni-gis.com/a%20b?x=1"))
check("every address passes the guard", len(seen) == 1)
guard.remove()

print("ALL PASS" if not fails else "FAILED: " + ", ".join(fails))
app.exitQgis()
sys.exit(1 if fails else 0)
