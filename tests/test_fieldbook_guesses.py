"""Field-book import never guesses in silence: first point of a headerless CSV, a numbered CSV that is not an SDR
file, a new station without a backsight, headerless E,N,Z, unreadable heights, metres in a degree system, a failed
or cancelled save, and points without a height.

Run:  engine\\bin\\python-qgis.bat tests\\test_fieldbook_guesses.py
"""
import os
import shutil
import sys
import tempfile
import time

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsProcessingContext, QgsProcessingException,
                       QgsProcessingFeedback, QgsProcessingProvider, QgsProject, QgsVectorFileWriter, QgsVectorLayer)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402
from qgis.PyQt.QtWidgets import QMessageBox  # noqa: E402

Processing.initialize()
from biruni.algorithms.survey_fieldbook import ImportSurveyFieldbook  # noqa: E402
from biruni.survey import fieldbook as fb  # noqa: E402
from biruni.survey import fieldbook_dialog as fbd  # noqa: E402

said = []
QMessageBox.warning = staticmethod(lambda _p, _t, text, *a: said.append(text))


class Provider(QgsProcessingProvider):
    def id(self):
        return "t"

    def name(self):
        return "t"

    def loadAlgorithms(self):  # noqa: N802
        self.addAlgorithm(ImportSurveyFieldbook())


provider = Provider()
QgsApplication.processingRegistry().addProvider(provider)
failures = []
TMP = tempfile.mkdtemp(prefix="biruni_fb_guess_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def section(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - one broken part must not hide the others
        check(False, f"{fn.__name__}: {type(e).__name__}: {e}")


def write(name, text):
    path = os.path.join(TMP, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def first_point():
    for code in ("C", "N", "E", "P", "H"):
        r = fb.parse_text(f"1,500000,2500000,10,{code}\n2,500001,2500001,11,{code}\n", filename="a.csv")
        check(len(r.points) == 2 and r.points[0].point_id == "1", f"code {code}: the first point is kept")
    text = "1,500000,2500000,10,C\n2,500001,2500001,11,C\n"
    r = fb.parse_csv(text, has_header=True)                              # the default of the Processing tool
    check(len(r.points) == 2 and any("first row" in w.lower() for w in r.warnings),
          "a numeric first row is a point even when a header was promised, and it says so")
    r = fb.parse_text("pt,e,n,z,code\n" + text, filename="a.csv")
    check(len(r.points) == 2, "a real header row is still a header")
    r = fb.parse_text("رقم النقطة,الإحداثي الشرقي,الإحداثي الشمالي,المنسوب\n7,500000,2500000,10\n", filename="a.csv")
    check(len(r.points) == 1 and r.points[0].easting == 500000 and r.points[0].northing == 2500000
          and r.points[0].elevation == 10 and not r.warnings, "Arabic header names are recognised")


def numbered_is_not_sdr():
    text = "".join(f"{1000 + i},{500000 + i},{2500000 + i},10,TREE\n" for i in range(1, 6))
    for name in ("a.csv", "a.txt"):
        r = fb.parse_text(text, filename=name)
        check(r.format_name == "CSV / TXT" and len(r.points) == 5, f"{name} numbered 1001… is read as CSV")
    check(fb.detect_format("00NMSDR33 V04\n02TPx\n08KIPT100\n", "book.txt") == "sdr33", "an SDR file named .txt")


def new_station():
    gts = "\n".join(["OC,A,2000,1000,100,1.5", "NEZ,BS,2100,1000,100", "BS,BS", "SS,P1,1.5,90.0000,90.0000,50",
                     "OC,C,3000,3000,100,1.5", "SS,P2,1.5,90.0000,90.0000,50"])
    r = fb.parse_text(gts, filename="a.gt7")
    ids = [p.point_id for p in r.points]
    check("P1" in ids and "P2" not in ids and any(s.line_no == 6 and "backsight" in s.reason for s in r.skipped),
          f"GTS-7: a new station does not keep the old orientation ({ids})")

    def sdr(*cols):
        return "".join(f"{c:<16}" for c in cols)

    text = "\n".join(["00NMSDR33 V04-04.02", "02TP" + sdr("A", "2000", "1000", "50", "1.5", "STN"),
                      "07TP" + sdr("A", "BS", "0", "0"), "09F1" + sdr("A", "P1", "20", "90", "90", "x"),
                      "02TP" + sdr("C", "3000", "3000", "50", "1.5", "STN"),
                      "09F1" + sdr("C", "P2", "20", "90", "90", "x")])
    r = fb.parse_text(text, filename="a.sdr")
    ids = [p.point_id for p in r.points]
    check("P1" in ids and "P2" not in ids and any(s.line_no == 6 for s in r.skipped),
          f"SDR33: a new station does not keep the old orientation ({ids})")


def headerless_three():
    r = fb.parse_text("500000.12,2500000.5,10.2\n500010.0,2500020.0,10.4\n", filename="a.csv")
    p = r.points[0]
    check((p.easting, p.northing, p.elevation) == (500000.12, 2500000.5, 10.2) and r.warnings,
          f"E,N,Z without names ({p.easting}, {p.northing}, {p.elevation}) and the guess is said")
    r = fb.parse_text("1,500000,2500000\n2,500010,2500020\n", filename="a.csv")
    check(r.points[0].point_id == "1" and r.points[0].northing == 2500000 and r.warnings, "point,E,N without names")
    r = fb.parse_text("1,2500000,500000,12\n2,2500020,500010,12\n", filename="a.csv")
    check(r.points[0].easting == 500000 and r.points[0].northing == 2500000 and r.points[0].elevation == 12
          and any("northing, easting" in w for w in r.warnings), "point,N,E,Z (UTM) is recognised and said")


def unreadable_station():
    for line in ("OC,A,2000,1000,abc,1.5", "OC,A,2000,abc,100,1.5"):
        try:
            r = fb.parse_text(line + "\nNEZ,P,2001,1001,5\n", filename="a.gt7")
        except TypeError:
            check(False, f"{line}: no TypeError")
            continue
        check(any(s.line_no == 1 for s in r.skipped) and any(p.point_id == "P" for p in r.points),
              f"{line}: reported by line, the rest is read")
    r = fb.parse_text("OC,A,2000,1000,abc,1.5\nBK,B,0.0000,0.0000\nSS,P,1.5,90.0000,90.0000,50\n"
                      "NEZ,Q,1,2,zz\n", filename="a.gt7")
    by = {p.point_id: p for p in r.points}
    check(by["P"].elevation is None and by["Q"].elevation is None and any(s.line_no == 4 for s in r.skipped),
          "shots from a station of unknown height have no height, not one from 0")


def run_alg(path, crs):
    ctx = QgsProcessingContext()
    ctx.setProject(QgsProject.instance())

    class Log(QgsProcessingFeedback):
        lines = []

        def pushWarning(self, m):  # noqa: N802
            self.lines.append(m)

    log = Log()
    res = processing.run("t:importfieldbook", {"INPUT": path, "CRS": crs, "OUTPUT": "memory:"}, context=ctx,
                         feedback=log)
    out = res["OUTPUT"]
    return (ctx.getMapLayer(out) if isinstance(out, str) else out), log.lines


def degrees_and_heights():
    metres = write("m.csv", "pt,e,n,z\n1,500000,2500000,10\n2,500010,2500020,11\n")
    try:
        run_alg(metres, "EPSG:4326")
        check(False, "metres into a degree system are refused (tool)")
    except QgsProcessingException as e:
        check("degrees" in str(e), "metres into a degree system are refused (tool)")
    holes = write("z.csv", "pt,e,n,z\n1,500000,2500000,10\n2,500010,2500020,\n")
    layer, log = run_alg(holes, "EPSG:32637")
    zs = [f.geometry().constGet().is3D() for f in layer.getFeatures()]
    check(zs == [False, False] and any("no height" in m for m in log),
          f"a point without a height is not put at Z = 0 ({zs})")
    check([f["elevation"] for f in layer.getFeatures()][0] == 10, "the heights stay in the field")


def wait(dlg):
    end = time.time() + 30
    while dlg._task is not None and time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def dialog(path, crs, out):
    dlg = fbd.FieldbookDialog(path=path)
    dlg.crs_widget.setCrs(QgsCoordinateReferenceSystem(crs))
    dlg.out_edit.setText(out)
    return dlg


def tables(path):
    from osgeo import ogr

    if not os.path.exists(path):
        return []
    ds = ogr.Open(path)
    return sorted(ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount()))


def the_dialog():
    path = write("h.csv", "1,500000,2500000,10,C\n2,500001,2500001,11,C\n")
    dlg = dialog(path, "EPSG:4326", os.path.join(TMP, "a.gpkg"))
    check(len(dlg._result.points) == 2 and not dlg.chk_header.isChecked(), "the dialog keeps the first point too")
    said.clear()
    dlg._start_import()
    wait(dlg)
    check(said and "degrees" in said[0] and not os.path.exists(os.path.join(TMP, "a.gpkg")),
          "metres into a degree system are refused (dialog)")

    good = os.path.join(TMP, "b.gpkg")
    dlg = dialog(path, "EPSG:32637", good)
    dlg._start_import()
    wait(dlg)
    check(tables(good) == ["h"] and QgsVectorLayer(good + "|layername=h", "h", "ogr").featureCount() == 2,
          "a normal import writes its points")

    # every write fails: an error, and no half layer is left (in a new file, and beside another layer)
    real = QgsVectorFileWriter.__dict__.get("addFeature")
    QgsVectorFileWriter.addFeature = lambda self, f, *a: False
    try:
        for out, left in ((os.path.join(TMP, "c.gpkg"), []), (good, ["h"])):
            said.clear()
            dlg = dialog(path, "EPSG:32637", out)
            dlg._start_import()
            wait(dlg)
            check(said and "could not be written" in said[0] and tables(out) == left and dlg.saved_path is None,
                  f"a failed write is an error, not a success ({tables(out)})")
    finally:
        if real is None:
            del QgsVectorFileWriter.addFeature
        else:
            QgsVectorFileWriter.addFeature = real

    task = fbd._ExportFieldbookTask(dlg._result.points * 1000, QgsCoordinateReferenceSystem("EPSG:32637").toWkt(),
                                    good, "cancelled", lambda *a: None)
    seen = []
    task.isCanceled = lambda: (seen.append(1), len(seen) > 1)[1]           # Cancel pressed after the first batch
    check(task.run() is False and tables(good) == ["h"], f"Cancel leaves no partial layer ({tables(good)})")


for part in (first_point, numbered_is_not_sdr, new_station, headerless_three, unreadable_station,
             degrees_and_heights, the_dialog):
    section(part)
shutil.rmtree(TMP, ignore_errors=True)
print("ALL PASS" if not failures else f"{len(failures)} failure(s)")
sys.stdout.flush()
os._exit(1 if failures else 0)
