"""The whole program on a hidden desktop: the options show no user profiles, advanced list or help addresses, also after
a search in the window, and no properties window shows the map server's page."""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts", "dev"))
from hidden_app import run_biruni  # noqa: E402

INNER = r'''
import json, os, traceback
from qgis.PyQt.QtCore import QModelIndex, QObject, QTimer, pyqtSlot
from qgis.PyQt.QtWidgets import QApplication, QDialog, QLineEdit, QListWidget, QTreeView, QTreeWidget
from qgis.core import QgsApplication, QgsProject, QgsVectorLayer
R = {}

def shown(tree):
    m = tree.model()
    return [m.index(r, 0).data() for r in range(m.rowCount()) if not tree.isRowHidden(r, QModelIndex())]

class P(QObject):
    def go(self):
        from qgis.utils import iface
        self.i, self.q = iface, ["mActionOptions", "mActionProjectProperties", "layer"]
        self.l = QgsVectorLayer("Point?crs=EPSG:32636", "P", "memory")
        QgsProject.instance().addMapLayer(self.l)
        self.nxt()

    @pyqtSlot()
    def nxt(self):
        if not self.q:
            with open(os.environ["BG_OUT"] + ".t", "w", encoding="utf-8") as f:
                json.dump(R, f)
            os.replace(os.environ["BG_OUT"] + ".t", os.environ["BG_OUT"])
            self.l = None
            QgsProject.instance().clear()
            QgsApplication.instance().quit()
            return
        self.k = self.q.pop(0)
        QTimer.singleShot(2500, self.look)
        if self.k == "layer":
            self.i.showLayerProperties(self.l)
        else:
            self.i.mainWindow().findChild(QObject, self.k).trigger()
        QTimer.singleShot(300, self.nxt)

    @pyqtSlot()
    def look(self):
        d = next(w for w in QApplication.topLevelWidgets() if w.isVisible() and isinstance(w, QDialog))
        try:
            tree, side = d.findChild(QTreeView, "mOptionsTreeView"), d.findChild(QListWidget, "mOptionsListWidget")
            if self.k == "mActionOptions":
                R["options"] = shown(tree)
                R["help"] = [w.isVisibleTo(d) for w in d.findChildren(QTreeWidget, "mHelpPathTreeWidget")]
                box = d.findChild(QLineEdit, "mSearchLineEdit")
                for text in ("color", ""):
                    box.setText(text)
                    for _ in range(20):
                        QApplication.processEvents()
                R["after"] = shown(tree)
            else:
                R[self.k] = [side.item(n).text() for n in range(side.count()) if not side.item(n).isHidden()]
        except Exception:
            R["trace"] = traceback.format_exc()
        d.reject()

_p = P()
QTimer.singleShot(6000, _p.go)
'''

res, seen = run_biruni(INNER, 150, env={"BIRUNI_NO_LIVE": "1"})
res, fails = res or {}, 0


def check(ok, text):
    global fails
    fails += not ok
    print("PASS" if ok else "FAIL", text)


BAD = {"User Profiles", "Advanced"}
check("trace" not in res, "no error " + res.get("trace", ""))
check(len(res.get("options", [])) > 15 and not BAD & set(res["options"]), "the options without the two pages")
check(res.get("after") == res.get("options"), "and the same after a search was typed and cleared")
check(res.get("help") == [False], "no list of help addresses")
for k in ("mActionProjectProperties", "layer"):
    check(len(res.get(k, [])) > 10 and not any("Server" in t for t in res[k]), f"{k}: no map server page")
check(not seen, "nothing reached the screen")
print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
