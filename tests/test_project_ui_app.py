"""The windows of the Project group inside the whole application, on a hidden desktop: they open next to the real
window, follow a live theme switch, do not block the program, and the program ends cleanly.

Run:  engine\\bin\\python-qgis.bat tests\\test_project_ui_app.py   (a hidden Windows desktop; nothing reaches the screen)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/dev"))
from hidden_app import run_biruni

INNER = r"""
import json, os, tempfile, traceback
import qgis.utils
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication
from qgis.core import QgsProject


def check():
    R = {}
    try:
        from biruni import file_locks, history, project as bp
        from biruni.health import open_dialog as health_open
        from biruni.project_ui import doctor, history_ui, new_project, rename
        p = qgis.utils.plugins["biruni"]
        mw = p.iface.mainWindow()
        base = tempfile.mkdtemp(prefix="biruni_pui_app_")
        root, qgz, gpkg = bp.create_folder_structure(base, "Alpha")
        prj = QgsProject.instance()
        prj.setFileName(qgz)
        prj.write(qgz)
        held = os.path.join(base, "held.csv")
        keep = open(held, "w")
        keep.write("a\n")
        keep.flush()
        win = file_locks.open_dialog(p, held)
        QTest.qWait(1500)
        R["locks_modeless"] = not win.isModal() and win.isVisible()
        R["locks_rows"] = len(win.rows())
        R["locks_again"] = file_locks.open_dialog(p, held) is win
        hd = health_open(p)
        QTest.qWait(2500)
        R["health_modeless"] = not hd.isModal() and hd.isVisible()
        R["health_rows"] = len(hd.rows)
        others = [new_project.ProjectDialog(mw, plugin=p), history_ui.HistoryDialog(history.ProjectHistory(p)),
                  doctor.ProjectDoctorDialog(p, "overview"), rename.RenameDialog(p)]
        for w in others:
            w.show()
        QTest.qWait(1500)
        before = [w.styleSheet() for w in [win, hd] + others]
        was = p.theme.mode()
        p.theme.set_mode("light" if p.theme.is_dark() else "dark")
        QTest.qWait(400)
        after = [w.styleSheet() for w in [win, hd] + others]
        R["restyled"] = [bool(a) and a != b for a, b in zip(after, before)]
        p.theme.set_mode(was)
        QTest.qWait(200)
        for w in others:
            w.release()
            w.close()
        win.close()
        hd.release()
        hd.close()
        QTest.qWait(300)
        keep.close()
        R["forgotten"] = getattr(p, "_locks_window", None) is None
    except Exception:
        R["error"] = traceback.format_exc()
    with open(os.environ["BG_OUT"] + ".tmp", "w", encoding="utf-8") as f:
        json.dump(R, f)
    os.replace(os.environ["BG_OUT"] + ".tmp", os.environ["BG_OUT"])
    QgsProject.instance().clear()
    QgsProject.instance().setDirty(False)
    QApplication.instance().quit()


def ready():
    QTimer.singleShot(3500, check)


qgis.utils.iface.initializationCompleted.connect(ready)
"""

result, shown = run_biruni(INNER, timeout=150)
print(result, flush=True)
assert not shown, f"windows reached the screen: {shown}"
assert not result.get("error"), result.get("error")
assert result["locks_modeless"] and result["locks_rows"] >= 1 and result["locks_again"], "the lock window is modeless and reused"
assert result["health_modeless"] and result["health_rows"] >= 1, "the health window is modeless and filled"
assert all(result["restyled"]), "a live theme switch restyles every window"
assert result["forgotten"], "a closed lock window is forgotten"
assert result["exit_code"] == 0, f"exit code {result['exit_code']}"
print("ALL PASS")
