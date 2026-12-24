"""Opening the Settings window writes nothing: in the whole application, with a profile that holds a user's choices
of 0.8.0, and with one that holds a wrong value for every kind of row. Every page is visited, the search and «what you
changed» too, then the window is closed: the profile's keys and values, the project's file and its state are the same.
A wrong value starts the program, is flagged and is not rewritten.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_untouched.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from settings_a_lib import run_app  # noqa: E402

BODY = r"""
import hashlib, tempfile
from qgis.PyQt.QtCore import QSettings
from qgis.core import QgsVectorLayer


def profile():
    QgsSettings().sync()
    q = QSettings(QgsSettings().fileName(), QSettings.Format.IniFormat)
    return {k: repr(q.value(k)) for k in q.allKeys()}


def body(p, iface, mw, settings_ui, registry):
    project = QgsProject.instance()
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "points", "memory")
    project.addMapLayer(layer)
    path = os.path.join(tempfile.mkdtemp(prefix="biruni_untouched_"), "untouched.qgz")
    assert project.write(path)
    QTest.qWait(1500)
    project.setDirty(False)

    def state():
        c = project.snappingConfig()
        return [hashlib.sha256(open(path, "rb").read()).hexdigest(), project.isDirty(), project.crs().authid(),
                project.ellipsoid(), str(project.distanceUnits()), c.enabled(), c.tolerance(),
                project.backgroundColor().name(), str(project.filePathStorage())]

    before, project_before = profile(), state()
    visited = {}

    def look():
        try:
            window = QApplication.activeModalWidget()
            assert window is not None and window.objectName() == "BiruniSettings", window
            for page_id in window.page_ids() + ["changed"]:
                window.show_page(page_id)
                QTest.qWait(60)
                visited[page_id] = [[w.row_data.id, w.ok] for w in window.row_widgets]
            for query in ("units", "proxy", "الالتقاط", "zzz"):
                window.search_field.setText(query)
                QTest.qWait(250)
            window.search_field.clear()
            QTest.qWait(250)
            R["count"] = window.changed_button.text()
            window.reject()
        except Exception:
            R["inner"] = traceback.format_exc()
            QApplication.activeModalWidget().reject()

    QTimer.singleShot(1000, look)
    settings_ui.open(p)
    QTest.qWait(800)
    after = profile()
    R["changed_keys"] = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    R["project"] = [project_before, state()]
    R["visited"] = visited
    R["keys"] = len(before)

"""

# a user's choices of 0.8.0 ...
CHOICES = """
[app]
projections\\newProjectCrsBehavior=UsePresetCrs
projections\\defaultProjectCrs=EPSG:22992

[measure]
decimal-places=5
display-units=km

[digitizing]
default-snap-enabled=false
default-snapping-tolerance=20

[qgis]
max_threads=3
"""
# ... and a wrong value for every kind of row that reads a stored value
WRONG = """
[app]
projections\\newProjectCrsBehavior=nonsense
projections\\defaultProjectCrs=EPSG:99999999

[measure]
decimal-places=abc
display-units=parsecs

[digitizing]
default-snap-enabled=perhaps
default-snapping-tolerance=wide
reuse-last-values=7

[crs]
unknown-crs-behavior=zzz

[map]
default_scales=not-a-scale

[qgis]
max_threads=many
"""


def run(name, extra):
    R = run_app(BODY, ini_extra=extra)
    shown = {k: v for k, v in R.items() if k not in ("visited",)}
    print(name, json.dumps(shown, ensure_ascii=True, indent=1), flush=True)
    assert not R.get("error"), R.get("error")
    assert not R.get("inner"), R.get("inner")
    assert R["keys"] > 20 and len(R["visited"]) >= 11, "the pages were visited"
    assert R["changed_keys"] == [], R["changed_keys"]
    assert R["project"][0] == R["project"][1], R["project"]
    assert R["exit_code"] == 0, R["exit_code"]
    return {row: ok for rows in R["visited"].values() for row, ok in rows}


if __name__ == "__main__":
    good = run("choices", CHOICES)
    assert all(good.values()), [k for k, v in good.items() if not v]
    bad = run("wrong values", WRONG)
    flagged = sorted(k for k, v in bad.items() if not v)
    print("flagged:", flagged)
    for row in ("new.crs_rule", "new.crs", "measure.decimals", "new.distance_unit", "layer.no_crs", "look.scales",
                "new.snap_tolerance"):
        assert row in flagged, (row, flagged)
    print("ALL PASS")
