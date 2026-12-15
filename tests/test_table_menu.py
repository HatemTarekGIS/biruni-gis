"""Probe native context menus on a separate Windows desktop."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/dev"))
from hidden_app import run_biruni

INNER = r'''
import json, os, traceback
import qgis.utils
from qgis.PyQt.QtCore import Qt, QTimer, QObject, QEvent
from qgis.PyQt.QtGui import QContextMenuEvent
from qgis.PyQt.QtWidgets import QApplication, QMenu, QDockWidget
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsProject, QgsVectorLayer, QgsFeature
from qgis.gui import QgsAttributeTableView
res = {}

class Probe(QObject):
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.ContextMenu:
            res["intercept"] = True
            return True
        return False

def describe(menu, *args):
    res["signal"] = [str(a) for a in args]
    if hasattr(args[0], "model"):
        idx = args[0]
        res["model"] = [str(type(idx.model())),idx.model().metaObject().className(),idx.row(),idx.column(),str(idx.data())]
    res["rows"] = [(a.text(),a.objectName(),a.icon().isNull()) for a in menu.actions()]
    menu.addAction("probe")

def close_popup():
    menu = QApplication.activePopupWidget()
    if isinstance(menu, QMenu):
        res["live"] = [a.text() for a in menu.actions()]
        res["metadata"] = [str(a.data()) for a in menu.actions()]
        menu.close()
        for a in menu.actions():
            if isinstance(a.data(), (tuple,list)) and a.data()[0] == "table":
                res.setdefault("trigger", []).append([hasattr(a,"menu_row"), a.isEnabled()])
                a.trigger()
                res["pending"] = str(qgis.utils.plugins["biruni"].menu_host.pending)

def context(w, pos):
    QTimer.singleShot(250, close_popup)
    QApplication.sendEvent(w, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, w.mapToGlobal(pos)))
    QTest.qWait(350)

def log(message, tag, level):
    if tag in ("Biruni", "Biruni GIS", "Python error"):
        res.setdefault("logs", []).append(message[:300])

def work():
    try:
        from qgis.core import QgsApplication
        QgsApplication.messageLog().messageReceived.connect(log)
        iface = qgis.utils.iface
        mw = iface.mainWindow()
        probe = Probe()
        mw.installEventFilter(probe)
        dock = next(d for d in mw.findChildren(QDockWidget) if d.isVisible() and d.parent() is mw)
        context(dock, dock.rect().topLeft() + __import__("qgis.PyQt.QtCore",fromlist=["QPoint"]).QPoint(40,8))
        mw.removeEventFilter(probe)
        layer = QgsVectorLayer("Point?crs=EPSG:4326&field=name:string", "Parcels", "memory")
        f = QgsFeature(layer.fields())
        f.setAttributes(["O'Brien"])
        layer.dataProvider().addFeatures([f])
        QgsProject.instance().addMapLayer(layer)
        canvas = iface.mapCanvas()
        canvas.contextMenuAboutToShow.connect(describe)
        QTimer.singleShot(250, close_popup)
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.RightButton, pos=canvas.viewport().rect().center())
        QTest.qWait(400)
        res["canvas"] = res.pop("live", [])
        canvas.contextMenuAboutToShow.disconnect(describe)
        win = iface.showAttributeTable(layer)
        QTest.qWait(700)
        res["views"] = [w.metaObject().className() for w in QApplication.allWidgets() if "AttributeTable" in w.metaObject().className()]
        from qgis.PyQt import sip
        table = sip.cast(next(w for w in QApplication.allWidgets() if w.metaObject().className()=="QgsAttributeTableView"),QgsAttributeTableView)
        res["attached"] = table.property("biruniCellMenu")
        res.pop("live",None)
        res["type"] = table.willShowContextMenu.signal
        table.willShowContextMenu.connect(describe)
        context(table.viewport(), table.visualRect(table.model().index(0,0)).center())
        res["subject"] = str(qgis.utils.plugins["biruni"].menu_host.owners["table"].subject)
        res["count"] = layer.selectedFeatureCount()
        res["copied"] = QApplication.clipboard().text() == "O'Brien"
    except Exception:
        res["error"] = traceback.format_exc()
    out = os.environ["BG_OUT"]
    with open(out+".tmp","w") as file:
        json.dump(res,file)
    os.replace(out+".tmp",out)
    os._exit(0)

def start():
    QTimer.singleShot(3500, work)
qgis.utils.iface.initializationCompleted.connect(start)
'''
if __name__ == "__main__":
    result, shown = run_biruni(INNER, timeout=55)
    print(result, shown)
    assert not shown and "error" not in result
    assert result["intercept"] and "probe" in result["live"]
