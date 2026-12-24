r"""The transformation truth panel, with stand-ins for the parts built beside it, and without them.

Run:  engine\bin\python-qgis.bat tests\test_crs_truth_ui.py
"""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app/plugins"), str(ROOT / "app/python"), str(ROOT / "tests")]
from biruni.ui_kit import testing  # noqa: E402

app = testing.boot("en")

from qgis.core import QgsCoordinateReferenceSystem as CRS, QgsPointXY, QgsProject  # noqa: E402
from qgis.PyQt.QtWidgets import QLabel, QPushButton  # noqa: E402

import crs_fakes  # noqa: E402
from biruni import proj_grids  # noqa: E402
from biruni.crs_ui import truth  # noqa: E402

check, done = testing.checker()
plugin = testing.FakePlugin()
project = QgsProject.instance()
project.setCrs(CRS("EPSG:32638"))
riyadh = [(670000, 2730000), (672500, 2733000)]
layer = crs_fakes.point_layer("EPSG:20438", riyadh, "boundary")
project.addMapLayer(layer)


def texts(panel, key):
    return " | ".join(label.text() for label in panel.sections[key].findChildren(QLabel))


def buttons(panel, key, text):
    return [b for b in panel.sections[key].findChildren(QPushButton) if b.text() == text]


# the engine alone: the operation in use and its 18 m, nothing else, no error
with crs_fakes.no_builders():
    p = truth.TruthPanel(plugin, layer)
    check(set(p.sections) == {"use"} and not p.build_errors, f"alone: only the operation in use ({sorted(p.sections)})")
    said = texts(p, "use")
    check("Ain el Abd to WGS 84" in said and "18" in said and "Chosen by the engine" in said,
          f"the engine's operation at 18 m: {said}")

with crs_fakes.builders() as fakes:
    p = truth.TruthPanel(plugin, layer)
    check(set(p.sections) >= {"use", "others", "control", "height", "history", "grids"}, "every section")
    said = texts(p, "use")
    check("EPSG:1111" in said and "18" in said and "inside this area" in said, "in use: EPSG:1111 at 18 m, inside")
    said = texts(p, "others")
    check("about" in said and "2.0 m" in said.replace("⁦", "").replace("⁩", "") and "composed by Biruni" in said,
          "the chain says it is composed and gives both figures")
    check("11.4" in said and "north-west" in said, "distance and direction from the one in use")
    check(p.arrows is not None and len(p.arrows.shifts) == 3, "an arrow for each other operation valid here")
    check(len(buttons(p, "others", "Use this transformation")) == 1,
          "only operations that can run are offered (the chain)")
    folded = [b for b in p.sections["others"].findChildren(QPushButton) if "other areas" in b.text()]
    check(len(folded) == 1 and "(1)" in folded[0].text(), "Bahrain's operation is folded away")
    said = texts(p, "grids")
    check("ARAMCO_AAA-KSAGRF_6.tac" in said and "not public" in said, "a grid that is not public is said to be so")
    check(len(buttons(p, "grids", "Download")) == 1 and len(buttons(p, "grids", "Add a file from this computer…")) == 1,
          "only the open grid can be downloaded or added")
    check("Surveyor" in texts(p, "history"), "the history of decisions")
    check("as given" in texts(p, "height") and "-12.34" in texts(p, "height"), "heights")

    asked = []
    with patch.object(truth, "confirm", lambda parent, text: asked.append(text) or False):
        buttons(p, "others", "Use this transformation")[0].click()
    check(not fakes.pinned and "3" in asked[0] and "11.4" in asked[0] and "No file is rewritten" in asked[0],
          "the user is told what moves before anything does, and can say no")
    with patch.object(truth, "confirm", lambda parent, text: True):
        buttons(p, "others", "Use this transformation")[0].click()
    check(fakes.pinned == ["chain:9362+9383"], "the choice is pinned")
    check(p.message is not None and "3 layers" in p.message.text() and "11.4" in p.message.text(), "and said")
    p.message.action_button().click()
    check(fakes.undone == ["token"] and "previous" in p.message.text(), "undo gives it back")

    p.cp_x.setText("670000")
    p.cp_y.setText("٢٧٣٠٠٠٠")
    p.cp_known.setText("24.7136, 46.6750")
    p.add_point()
    check(len(fakes.points) == 1 and fakes.points[0].source == (670000.0, 2730000.0)
          and abs(fakes.points[0].known[0] - 46.675) < 1e-9 and abs(fakes.points[0].known[1] - 24.7136) < 1e-9,
          "a control point is kept: the layer's numbers, and longitude and latitude")
    said = texts(p, "control")
    check("0.01 m" in said.replace("⁦", "").replace("⁩", "") and "11.4" in said, f"misses in metres")
    with patch.object(truth, "confirm", lambda parent, text: True):
        buttons(p, "control", "Use this transformation")[0].click()
    check(fakes.pinned[-1] == "chain:9362+9383", "the best row can be used")
    p.cp_x.setText("abc")
    p.add_point()
    check(len(fakes.points) == 1 and p.cp_error.isVisibleTo(p), "wrong numbers are refused with a sentence")
    remove = buttons(p, "control", "Remove")
    remove[0].click()
    check(not fakes.points, "a point is removed")

    with patch.object(truth.operations, "pin", side_effect=RuntimeError("no")), \
            patch.object(truth, "confirm", lambda parent, text: True):
        buttons(p, "others", "Use this transformation")[0].click()
    check(p.message is not None and "could not be done" in p.message.text(), "a failure is said, not raised")
    p.close()

# adding a grid file: the right name only, never replacing
with crs_fakes.builders():
    p = truth.TruthPanel(plugin, point=QgsPointXY(670000, 2730000), src=CRS("EPSG:20438"), dst=CRS("EPSG:32638"))
    folder = tempfile.mkdtemp()
    wrong = os.path.join(folder, "other.tif")
    right = os.path.join(folder, "sa_example_grid.tif")
    for path in (wrong, right):
        with open(path, "wb") as f:
            f.write(b"grid")
    with patch.object(proj_grids, "install_dir", lambda: folder + "_proj"):
        os.makedirs(folder + "_proj", exist_ok=True)
        p.add_grid("sa_example_grid.tif", wrong)
        check("must be named" in p.message.text() and not os.listdir(folder + "_proj"), "another name is refused")
        p.add_grid("sa_example_grid.tif", right)
        check(os.listdir(folder + "_proj") == ["sa_example_grid.tif"], "the grid is copied into Biruni's proj folder")
        p.add_grid("sa_example_grid.tif", right)
        check("nothing is replaced" in p.message.text(), "an existing grid is not replaced")
    p.close()

# opened by its function, for a layer and for two systems
with crs_fakes.no_builders():
    panel = truth.open(plugin, layer)
    check(panel.isVisible() and not panel.isModal(), "truth.open shows the panel beside the map")
    panel.close()
    panel = truth.open(None, src=CRS("EPSG:4326"), dst=CRS("EPSG:4326"))
    check(panel.sections and not panel.build_errors, "the same system on both sides does not fail")
    panel.close()

# the real parts of Biruni, nothing in place of them
from biruni.crs import operations as real_ops  # noqa: E402
from biruni.crs import record as real_record  # noqa: E402

project = QgsProject.instance()
project.clear()
project.setCrs(CRS("EPSG:32638"))
plan = crs_fakes.point_layer("EPSG:20438", [(670000, 2730000), (670900, 2730800)], "Riyadh plan")
project.addMapLayer(plan)
place = real_ops.layer_place(plan)
ops = real_ops.candidates(plan.crs(), project.crs(), [place])
check(ops[0].chain and ops[0].accuracy == 3, f"the route comes first: {ops[0].key}")
p = truth.TruthPanel(plugin, layer=plan)
check(not p.build_errors and set(p.sections) >= {"use", "others", "control", "height", "history", "grids"},
      f"every section, with the real parts {p.build_errors}")
check("18" in texts(p, "use") and "No decision" in texts(p, "history"), "the engine's own operation is in use")
with patch.object(truth, "confirm", lambda parent, text: True):
    buttons(p, "others", "Use this transformation")[0].click()
use = real_ops.in_use(plan.crs(), project.crs(), project, [place])
check(use.operation.key == ops[0].key and use.source == "rule", "a click stores the route in the project")
check("Transformation chosen" in texts(p, "history") and "pin" not in texts(p, "history"),
      f"the history says it in words: {texts(p, 'history')[-160:]}")
p.close()
real_ops.undo(project, real_ops.saved_token(project, plan.crs(), project.crs()))
p = truth.TruthPanel(plugin, layer=plan)
check("Choice undone" in texts(p, "history") and real_record.history(project)[0]["what"] == "undo", "and the undo too")
x, y, _z = real_ops.transform(ops[0], plan.crs(), project.crs(), 670000, 2730000)
lon, lat = real_ops.to_lonlat(project.crs(), x, y)
p.cp_name.setText("BM-1")
p.cp_x.setText("670000")
p.cp_y.setText("2730000")
p.cp_known.setText(f"{lat:.9f}, {lon:.9f}")
p.add_point()
scores = truth.control.check(truth.control.load(project), plan.crs(), CRS("EPSG:4326"),
                             real_ops.candidates(plan.crs(), CRS("EPSG:4326"), [place]))
direct = next(s for s in scores if s.operation.key == "EPSG:1111")
check(scores[0].operation.key == ops[0].key and scores[0].rms < 0.01 and 11 < direct.rms < 12
      and "BM-1" in texts(p, "control") and f"{direct.rms:.1f}" in texts(p, "control"),
      f"a known point typed as latitude, longitude: {scores[0].rms:.4f} m by the route, {direct.rms:.1f} m by the other")
words = {truth.decision_words(w) for w in ("pin", "undo", "keep previous", "accept new", "keep current")}
check(len(words) == 5 and not words & {"pin", "undo", "keep previous", "accept new", "keep current"}, "every kind of line")
p.close()
project.clear()

sys.exit(done())
