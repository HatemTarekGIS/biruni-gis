r"""Capture templates and their editor, brand, archive search and presence: the small faults of the review.

Run:  engine\bin\python-qgis.bat tests\test_capture_sweep.py
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["BIRUNI_NO_PREVIEW"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer  # noqa: E402

work = tempfile.mkdtemp(prefix="biruni_capsweep_")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.path.join(work, "qgis")
app = QgsApplication([], True)
app.initQgis()

from qgis.PyQt.QtGui import QImage, QImageReader  # noqa: E402

from biruni import i18n  # noqa: E402
from biruni.field_photos import archive_search, brand, brand_dialog, presence  # noqa: E402
from biruni.field_photos import capture_editdoc as ed  # noqa: E402
from biruni.field_photos import capture_editor as ce  # noqa: E402
from biruni.field_photos import capture_gallery as gal  # noqa: E402
from biruni.field_photos import capture_library as lib  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def schema():
    return {"biruni_capture": 1, "id": "sweep", "rev": 1, "title": "Sweep",
            "job": [{"name": "site", "label": "Site", "type": "choice", "choices": ["1", "2"]},
                    {"name": "why_site", "label": "Why this site", "type": "text",
                     "if": {"mode": "all", "c": [{"q": "site", "op": "eq", "v": "1"}]}}],
            "nodes": [{"id": "pole", "label": "Pole", "photos": [1, 2], "req": True,
                       "q": [{"name": "ptype", "label": "Kind", "type": "choice", "choices": ["Option 1", "Option 2"],
                              "def": "Option 1", "req": True},
                             {"name": "why", "label": "Why", "type": "text", "req": True,
                              "if": {"mode": "all", "c": [{"q": "ptype", "op": "eq", "v": "Option 1"}]}},
                             {"name": "code", "label": "Code", "type": "text"}],
                       "nodes": [{"id": "arm", "label": "Arm",
                                  "if": {"mode": "all", "c": [{"q": "ptype", "op": "in", "v": ["Option 1", "Option 2"]}]}}]}]}


# ---- a renamed choice (L04-07) ----
i18n.init("en_US")
doc = ed.EditorDoc(schema())
doc.set_question("pole", "ptype", "choices", ["Wood", "Option 2"])
q = {x["name"]: x for x in doc.node("pole")["q"]}
check(q["why"]["if"]["c"][0]["v"] == "Wood" and q["ptype"]["def"] == "Wood"
      and doc.node("arm")["if"]["c"][0]["v"] == ["Wood", "Option 2"],
      f"conditions and the default follow a renamed choice ({q['why']['if']['c'][0]['v']}, {q['ptype']['def']})")
doc.set_question("", "site", "choices", ["North", "2"])
check(doc.job_questions[1]["if"]["c"][0]["v"] == "North", "also in the job's own questions")
doc.undo()
check(doc.job_questions[1]["if"]["c"][0]["v"] == "1", "one undo takes the rename back whole")
doc.set_question("pole", "ptype", "choices", ["Option 2", "Wood"])
check({x["name"]: x for x in doc.node("pole")["q"]}["why"]["if"]["c"][0]["v"] == "Wood", "moving a choice changes no condition")
doc.set_question("pole", "ptype", "choices", ["Option 2", "Steel", "Iron"])
codes = [p["code"] for p in lib.lint(doc.to_raw())]
check("cond_value" in codes, f"a condition that waits for a value that is no choice is warned about ({codes})")
check("cond_value" not in [p["code"] for p in lib.lint(schema())], "and a good template is not")

# ---- digits stay text (L04-10) ----
box = ce.CondBox()
check(box._scalar("007", {"type": "text"}) == "007" and box._scalar("2", {"type": "choice"}) == "2"
      and box._scalar("7", {"type": "integer"}) == 7 and box._scalar("7.5", {"type": "number"}) == 7.5,
      "digits of a text or choice question are not turned into numbers")

# ---- the simulator says why in Arabic (L04-06) ----
i18n.init("ar_EG")
e = ce.TemplateEditor(schema(), None, tempfile.mkdtemp(dir=work), None)
e.show()
e.select(ed.node_ref("pole"))
e.tabs.setCurrentIndex(1)
e.sim.set_answer("ptype", "Option 2")
res = e.sim.evaluate()
shown = [e.sim.lines.item(i).text() for i in range(e.sim.lines.count())]
check(len(res["problems"]) == 1 and res["problems"][0] in shown, f"the missing photos are listed ({res['problems']}, {shown})")
i18n.init("en_US")

# ---- closing asks once (L04-09) ----
e = ce.TemplateEditor(schema(), None, tempfile.mkdtemp(dir=work), None)
e.show()
e.doc.set_node("pole", "label", "Mast")
asked = []
e._ask_unsaved = lambda: asked.append(1) or "cancel"
e.close()
check(e.isVisible() and len(asked) == 1, f"keep editing: asked once, the editor stays ({len(asked)})")
asked.clear()
e._ask_unsaved = lambda: asked.append(1) or "discard"
e.close()
check(not e.isVisible() and len(asked) == 1, f"discard asks once ({len(asked)})")

# ---- restoring a version over unsaved changes (L04-08) ----
sd = tempfile.mkdtemp(dir=work)
e = ce.TemplateEditor(schema(), None, sd, None)
e.is_new = True
e.doc.set_question("pole", "code", "label", "A")
check(e.save(close=False), "saved once")
e.doc.set_question("pole", "code", "label", "B")
check(e.save(close=False), "saved twice")
e.doc.set_question("pole", "code", "label", "not saved")
dlg = gal.HistoryDialog(e.doc.id, sd, e)
asked = []
dlg.may_restore = lambda: asked.append(1) or False
dlg.list.setCurrentRow(1)
top = dlg.revs[0]["rev"]
dlg._restore()
check(asked == [1] and lib.history(e.doc.id, sd)[0]["rev"] == top, "no: nothing is restored")
seen = []
real_exec, gal.HistoryDialog.exec = gal.HistoryDialog.exec, lambda self: seen.append(self) or 0
e._ask_drop_edits = lambda: False
e.show_history()
gal.HistoryDialog.exec = real_exec
check(seen and getattr(seen[0], "may_restore", None) and seen[0].may_restore() is False, "the editor asks about its unsaved changes")
e.doc.mark_saved()

# ---- remove identity asks (L04-11) ----
bdir = tempfile.mkdtemp(dir=work)
brand.set_brand("Acme", "", "12A594", None, folder=bdir)
b = brand_dialog.BrandDialog(folder=bdir)
b._ask_remove = lambda: False
b.remove_btn.click()
check(brand.load(folder=bdir).get("n") == "Acme", "no: the identity stays")
b._ask_remove = lambda: True
b.remove_btn.click()
check(not brand.load(folder=bdir).get("n"), "yes: it is removed")

# ---- a logo leaves the program's image limit as it was (L04-12) ----
img = QImage(64, 64, QImage.Format.Format_RGB32)
img.fill(0xff0a756a)
png = os.path.join(work, "logo.png")
img.save(png, "PNG")
QImageReader.setAllocationLimit(512)
brand.set_brand("Acme", "", "", png, folder=bdir)
check(QImageReader.allocationLimit() == 512, f"the limit is put back ({QImageReader.allocationLimit()})")


# ---- zoom to a job takes the photos layer only (L04-13) ----
class Store:
    folder = tempfile.mkdtemp(dir=work)

    def get(self, _jid):
        return None


other = QgsVectorLayer("Point?crs=EPSG:32638&field=job_id:string", "somebody else's", "memory")
f = QgsFeature(other.fields())
f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(500000, 2700000)))
f["job_id"] = "job-1"
other.dataProvider().addFeature(f)
QgsProject.instance().addMapLayer(other)
rec = [{"cap": {"j": "job-1"}, "lat": 24.7, "lon": 46.7}]
rect = archive_search.zoom_map_to_job("job-1", store=Store(), records=rec)
check(rect is not None and abs(rect.center().x() - 46.7) < 1 and not other.selectedFeatureCount(),
      f"another layer with a job_id field is not used ({rect and rect.center().toString()})")
rect = archive_search.zoom_map_to_job("job-1", layer=other)
# 500000 E, 2 700 000 N in UTM 38N is 45 E (the central meridian), about 24.41 N
check(rect is not None and abs(rect.center().x() - 45.0) < 0.001 and abs(rect.center().y() - 24.41) < 0.02,
      f"a given layer in metres is read in degrees ({rect and rect.center().toString()})")

# ---- a photos drive that went away (L07-4) ----
gone = os.path.join(work, "gone")
open(gone, "w").close()      # a file where the folder should be: nothing can be made below it
p = presence.Presence(os.path.join(gone, "photos"))
try:
    p.note_pos({"id": "dev_000000001", "name": "x", "lat": 24.7, "lon": 46.7, "acc": 5, "t": 1798000000000})
    p.save()
    check(True, "a position is noted even when the folder cannot be made")
except OSError as err:
    check(False, f"the presence save raised ({err})")

QgsProject.instance().removeAllMapLayers()
shutil.rmtree(work, ignore_errors=True)
print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
