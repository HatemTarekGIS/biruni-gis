"""CAD import and DXF export faults from the review of 2026-12-24 (L03-12, L03-25).

Run:  engine\\bin\\python-qgis.bat tests\\test_sweep_dwg.py
"""
import os
import sys
import tempfile

from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QMessageBox

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.dwg import import_dialog as idlg  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)
failures = []
TMP = tempfile.mkdtemp(prefix="biruni_sweep_dwg_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def dxf(path, n=3000):
    with open(path, "w", encoding="ascii") as f:
        f.write("0\nSECTION\n2\nENTITIES\n")
        for i in range(n):
            f.write(f"0\nLINE\n8\nROADS\n10\n{500000 + i}\n20\n2400000\n11\n{500000 + i}\n21\n2400100\n")
        f.write("0\nENDSEC\n0\nEOF\n")
    return path


# ---- L03-12: Cancel reaches the running import -------------------------------------------------------------------------
src = dxf(os.path.join(TMP, "a.dxf"))
out = os.path.join(TMP, "a.gpkg")
with open(out, "wb") as f:
    f.write(b"the file that was there")
done = []
task = idlg._ImportTask({"INPUT": src, "CRS": QgsCoordinateReferenceSystem("EPSG:32637"), "OUTPUT": out},
                        lambda *a: done.append(a))
task.cancel()                        # as the Cancel button does, before or while it runs
ok = task.run()
with open(out, "rb") as f:
    check(not ok and f.read() == b"the file that was there", "a cancelled import leaves the file that was there")

# ---- L03-25: the chosen output path ------------------------------------------------------------------------------------
dlg = idlg.CadImportDialog(None)
dlg.load_file(src, synchronous=True)
mine = os.path.join(TMP, "mine.gpkg")
dlg.out_edit.setText(mine)
dlg.load_file(src, synchronous=True)          # what a change of encoding does
check(dlg.out_edit.text() == mine, f"reading the drawing again keeps the chosen file: {dlg.out_edit.text()}")
dlg.load_file(dxf(os.path.join(TMP, "b.dxf"), 3), synchronous=True)
check(dlg.out_edit.text().endswith("b.gpkg"), "another drawing proposes its own name")

layer = QgsVectorLayer("Point?crs=EPSG:32637", "pts", "memory")
QgsProject.instance().addMapLayer(layer)
save = idlg.SaveDxfDialog(None)
target = os.path.join(TMP, "keep.dxf")
with open(target, "w") as f:
    f.write("kept")
save.out_edit.setText(target)
asked, written = [], []
idlg.ui.export_layers_dxf = lambda *a, **k: written.append(a)
QMessageBox.question = lambda *a, **k: (asked.append(a), QMessageBox.StandardButton.No)[1]
save._save()
check(asked and not written, "a typed path that exists is not overwritten without asking")
QMessageBox.question = lambda *a, **k: QMessageBox.StandardButton.Yes
save._save()
check(len(written) == 1, "... and is when the answer is yes")

print("ALL PASSED" if not failures else f"FAILED: {len(failures)}")
sys.exit(1 if failures else 0)
