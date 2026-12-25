r"""The dashboard designer in the whole application, on a hidden desktop: opened through the same entry the ribbon command uses
(dock.builder_ui), proposals appear, one is chosen, a card is changed, the dashboard is saved in the project, and the
program ends cleanly (exit code 0).

Run:  engine\bin\python-qgis.bat tests\test_dash_designer_app.py   (a hidden Windows desktop; nothing reaches the screen)
Set BIRUNI_DASH_SHOTS to a folder to keep pictures of the real window.
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts/dev"))
from hidden_app import run_biruni

SHOTS = os.environ.get("BIRUNI_DASH_SHOTS", "")
INNER = r"""
import json, os, sys, time, traceback
sys.path.insert(0, __TESTS__)
import qgis.utils
from qgis.PyQt.QtCore import QTimer, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication
from qgis.core import QgsProject

SHOTS = __SHOTS__
R = {"steps": []}


def wait(cond, ms=8000):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        QTest.qWait(40)
        if cond():
            return True
    return False


def finish():
    with open(os.environ["BG_OUT"] + ".tmp", "w", encoding="utf-8") as f:
        json.dump(R, f)
    os.replace(os.environ["BG_OUT"] + ".tmp", os.environ["BG_OUT"])
    QgsProject.instance().clear()
    QgsProject.instance().setDirty(False)
    QApplication.instance().quit()


def drive():
    try:
        dlg = next(w for w in QApplication.topLevelWidgets() if type(w).__name__ == "DesignerDialog")
        R["opened"] = dlg.isVisible()
        R["modal"] = dlg.isModal()
        R["proposals"] = wait(lambda: bool(dlg.proposals))
        QTest.qWait(1500)
        R["cards"] = len(dlg._cards)
        R["privacy"] = dlg.privacy.isVisibleTo(dlg)
        if SHOTS:
            dlg.grab().save(os.path.join(SHOTS, "app_step1.png"))
        first = next(iter(dlg._cards.values()))
        QTest.mouseClick(first, Qt.MouseButton.LeftButton)
        R["data"] = wait(lambda: dlg.state is not None and not dlg._pending and len(dlg._data) == len(dlg.state.widgets()))
        QTest.qWait(500)
        R["step"] = dlg.stack.currentIndex()
        R["widgets"] = len(dlg.state.widgets())
        from biruni.ui_kit import numbers
        R["squeezed"] = []
        for wd in dlg.state.widgets():          # a number box whose text has no room looks empty
            dlg.canvas.select(wd["id"])
            QTest.qWait(60)
            R["squeezed"] += numbers.squeezed(dlg.inspector)
        if SHOTS:
            dlg.grab().save(os.path.join(SHOTS, "app_step2.png"))
        kpi = next(w for w in dlg.state.widgets() if w["type"] == "kpi")
        dlg.canvas.select(kpi["id"])
        dlg.inspector.ctl["title"].setText("Changed in the app")
        dlg.inspector.ctl["title"].editingFinished.emit()
        QTest.qWait(300)
        R["title_changed"] = dlg.state.find(kpi["id"])["title"] == "Changed in the app"
        p = qgis.utils.plugins["biruni"]
        p.theme.set_mode("dark")
        QTest.qWait(300)
        R["dark_sheet"] = "#1B1F24" in dlg.styleSheet() or "#20252B" in dlg.styleSheet()
        if SHOTS:
            dlg.grab().save(os.path.join(SHOTS, "app_step2_dark.png"))
        p.theme.set_mode("light")
        QTest.qWait(200)
        dlg._goto(2)
        QTest.qWait(400)
        R["saved_id"] = dlg.last_id
        from biruni.dashboard import model
        got = model.get(QgsProject.instance(), dlg.last_id)
        R["saved"] = got is not None
        R["saved_valid"] = got is not None and model.validate(got) == []
        R["saved_title"] = [w["title"] for w in (got or {}).get("widgets", []) if w["id"] == kpi["id"]]
        R["private"] = (got or {}).get("private")
        R["step3"] = dlg.stack.currentIndex()
        if SHOTS:
            dlg.grab().save(os.path.join(SHOTS, "app_step3.png"))
        dlg.accept()
    except Exception:
        R["error"] = traceback.format_exc()
        try:
            for w in QApplication.topLevelWidgets():
                if type(w).__name__ == "DesignerDialog":
                    w.reject()
        except Exception:
            pass


def check():
    try:
        import dash_testlib as T
        lyr = T.make("polygon", 800, "Parcels")
        QgsProject.instance().addMapLayer(lyr)
        p = qgis.utils.plugins["biruni"]
        p.iface.setActiveLayer(lyr)
        QTest.qWait(300)
        from biruni.dashboard import dock
        QTimer.singleShot(600, drive)
        dlg = dock.builder_ui(p)            # the ribbon command's entry; returns when the designer closes
        R["returned"] = True
        R["dashboards"] = len(__import__("biruni.dashboard.model", fromlist=["x"]).load_all(QgsProject.instance()))
    except Exception:
        R["error"] = (R.get("error") or "") + traceback.format_exc()
    finish()


def ready():
    QTimer.singleShot(3500, check)


qgis.utils.iface.initializationCompleted.connect(ready)
""".replace("__SHOTS__", repr(SHOTS)).replace("__TESTS__", repr(str(HERE)))

result, shown = run_biruni(INNER, timeout=240)
print(result, flush=True)
assert not shown, f"windows reached the screen: {shown}"
assert not result.get("error"), result.get("error")
assert result["opened"] and result["modal"], "the designer opens from the ribbon command's entry"
assert result["proposals"] and result["cards"] >= 3, f"proposals: {result['cards']}"
assert result["privacy"], "the personal-fields banner is shown"
assert result["data"] and result["step"] == 1 and result["widgets"] >= 5, "choosing a proposal opens the design with numbers"
assert result["squeezed"] == [], f"number boxes that look empty: {result['squeezed']}"
assert result["title_changed"], "a card was changed from the panel"
assert result["saved"] and result["saved_valid"], "the dashboard is saved in the project and valid"
assert result["saved_title"] == ["Changed in the app"], result["saved_title"]
assert result["private"] and all({"owner", "phone"} <= set(v) for v in result["private"].values()), result["private"]
assert result["step3"] == 2, "step 3 opened"
assert result["returned"] and result["dashboards"] == 1, "the entry returned and one dashboard exists"
assert result["exit_code"] == 0, f"exit code {result['exit_code']}"
print("ALL PASS")
