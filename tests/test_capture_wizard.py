r"""The new-job wizard: step gating, required job questions, defaults and the default title, the place on the embedded
map (area, point, none), due date and team written to job.json, the team list, and the payload pre-check that blocks a
job which would not fit the phones' 60 KB.

Run:  engine\bin\python-qgis.bat tests\test_capture_wizard.py
"""
import json
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["BIRUNI_NO_PREVIEW"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication, QgsRectangle  # noqa: E402

SETTINGS = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = SETTINGS
app = QgsApplication([], True)
app.initQgis()

from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow  # noqa: E402

from biruni import i18n  # noqa: E402
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_jobs as cj  # noqa: E402
from biruni.field_photos import capture_library as lib  # noqa: E402
from biruni.field_photos import capture_wizard as cw  # noqa: E402

i18n.init("en_US")
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class Iface:
    def __init__(self):
        self.mw = QMainWindow()
        self.canvas = QgsMapCanvas(self.mw)
        self.mw.setCentralWidget(self.canvas)
        self.canvas.setExtent(QgsRectangle(46.60, 24.60, 46.80, 24.80))

    def mainWindow(self):
        return self.mw

    def mapCanvas(self):
        return self.canvas


TPL = {"biruni_capture": 1, "id": "wiz_tpl", "rev": 1, "title": "Wizard template",
       "job": [{"name": "contract", "label": "Contract", "type": "text", "req": True, "title": True},
               {"name": "variant", "label": "Kind", "type": "choice", "choices": ["A", "B"], "req": False, "def": "B"},
               {"name": "count", "label": "Count", "type": "integer", "req": False, "min": 0, "max": 5},
               {"name": "extra", "label": "Extra", "type": "text", "req": True,
                "if": {"mode": "all", "c": [{"q": "variant", "op": "eq", "v": "A"}]}}],
       "nodes": [{"id": "front", "label": "Front", "req": True, "photos": [1, 2]}]}
lib.save_office_schema(TPL, SETTINGS)

work = tempfile.mkdtemp(prefix="wizard_")
folder = os.path.join(work, "photos")
store = cj.JobStore(folder)
iface = Iface()


def make(template_id=None, st=None, ifc=iface):
    w = cw.NewJobWizard(st or store, ifc, [], None, template_id=template_id, settings_dir=SETTINGS)
    w.show()
    app.processEvents()
    return w


# ---- step gating ---------------------------------------------------------------------------------------------------
w = make()
check(w.windowTitle() == "New job" and w.step() == 0, "the wizard opens on step 1")
check(w.stepper.count() == 3 and w.stack.count() == 3, "three steps")
check(not w.can_next() and not w.next_btn.isEnabled() and "template" in w.reason(),
      f"step 1: Next is blocked until a template is chosen ({w.reason()})")
check(w.gallery.mode == "pick" and "wiz_tpl" in w.gallery.card_ids(), "step 1 shows the template gallery in pick mode, office templates included")
w.next_step()
check(w.step() == 0, "next_step does nothing while blocked")
w.gallery.select("wiz_tpl")
w._poll_selection()
check(w.can_next() and w.next_btn.isEnabled() and w.reason() == "", "choosing a template enables Next")
w._poll_selection()
check("Wizard template" in w.info_title.text() and "questions" in w.info_lines.text(), "the side pane describes the template")
check(not w.back_btn.isEnabled(), "Back is off on step 1")
w.next_step()
check(w.step() == 1 and w.stepper.current() == 1 and w.form is not None, "Next goes to step 2 and builds the job form")
check(w.back_btn.isEnabled(), "Back is on from step 2")
w.back_step()
check(w.step() == 0, "Back returns to step 1")
w.gallery._activate("wiz_tpl")
check(w.step() == 1, "activating a card (double click / Enter) chooses it and goes on")

# ---- required job questions, defaults, default title -----------------------------------------------------------------
check(not w.can_next() and "Contract" in w.reason(), f"step 2: a required job question blocks Next ({w.reason()})")
check(w.form.values().get("variant") == "B", "a question default pre-fills the form")
check(w.form.is_shown("extra") is False, "a show-if question stays hidden until its condition holds")
w.form.set_value("variant", "A")
check(w.form.is_shown("extra") and "Extra" in w.reason() or "Contract" in w.reason(), "the condition shows the question and it becomes required")
w.form.set_value("variant", "B")
w.form.set_value("contract", "C-77")
check(w.can_next(), "all required questions answered: Next is open")
check(w.title_edit.placeholderText() == "C-77", f"the title field shows the default title (the title question): {w.title_edit.placeholderText()}")
w.form.set_value("count", "abc")
check(not w.can_next() and "Count" in w.reason(), f"a number question with text blocks Next ({w.reason()})")
w.form.set_value("count", "٣")
check(w.can_next() and w.form.values()["count"] == 3, "Arabic digits are read as numbers")
spec = w.spec()
check(spec["title"] == "" and spec["data"] == {"contract": "C-77", "variant": "B", "count": 3},
      f"spec: an empty title stays empty so the job takes its title from the question ({spec['data']})")
check(spec["tpl"] == {"id": "wiz_tpl", "rev": 1, "title": "Wizard template", "builtin": False}, f"spec: the template reference ({spec['tpl']})")
w.title_edit.setText("My own title")
check(w.spec()["title"] == "My own title", "a typed title wins")
w.title_edit.setText("")

# ---- place -----------------------------------------------------------------------------------------------------------
pm = w.place
check(pm.mode() == "area" and pm.result() == (None, None), "no place chosen yet")
check(pm.use_current_view(), "«Use the current map view» takes the main map's extent")
loc, area = pm.result()
check(area and area[0] <= 46.6 and area[2] >= 46.8 and area[1] <= 24.6 + 1e-6 and area[3] >= 24.8 - 1e-6, f"area from the canvas extent: {area}")
check(abs(loc[0] - (area[0] + area[2]) / 2) < 1e-6, "the job's place is the centre of the area")
pm._rect_tool.extentChanged.emit(QgsRectangle(46.65, 24.65, 46.70, 24.70))
check(pm.result()[1] == [46.65, 24.65, 46.7, 24.7], f"a rectangle drawn on the embedded map sets the area: {pm.result()[1]}")
from qgis.core import QgsPointXY  # noqa: E402

pm.set_mode("point")
pm._point_tool.canvasClicked.emit(QgsPointXY(46.66, 24.66), Qt.MouseButton.LeftButton)
check(pm.mode() == "point" and pm.result() == ([46.66, 24.66], None), f"a click sets a point and no area: {pm.result()}")
pm.set_mode("none")
check(pm.result() == (None, None) and not pm.canvas.isEnabled(), "«No place» gives no place")
pm.set_mode("area")
pm.set_area([46.61, 24.61, 46.62, 24.62])
check(pm.result()[1] == [46.61, 24.61, 46.62, 24.62] and pm.radios["area"].isChecked(), "set_area works from code and picks the area radio")
check(not pm.set_area([500, 0, 600, 1]) and not pm.set_point(500, 0), "a place outside the world is refused")
pm.clear()
check(pm.result() == (None, None), "«Clear the place» empties it")
nomap = make("wiz_tpl", ifc=None)
check(nomap.place.view_btn.isEnabled() is False and nomap.place.use_current_view() is False, "without a main map the current-view button is off")
nomap.close()

# ---- due date, note, team ----------------------------------------------------------------------------------------------
pm.set_area([46.64, 24.64, 46.66, 24.66])
check(w.due() is None and not w.due_edit.isEnabled(), "no due date unless asked")
w.due_box.setChecked(True)
w.due_edit.setDate(w.due_edit.date().addDays(3))
due = w.due()
check(due and w.due_edit.isEnabled(), f"the due date field turns on: {due}")
w.note_edit.setPlainText("x" * 400)
check(len(w.note_edit.toPlainText()) == 300, "the office note is limited to 300 characters")
w.note_edit.setPlainText("Start at the main road.")
w.next_step()
check(w.step() == 2 and w.next_btn.text() == "Create job", "step 3 offers «Create job»")
tp = w.team_picker
check(tp.any_radio.isChecked() and tp.team() == [] and w.can_next(), "step 3: any field member is the default")
tp.chosen_radio.setChecked(True)
check(not w.can_next() and "member" in w.reason(), f"chosen members with nobody ticked blocks creation ({w.reason()})")
tp.name_edit.setText("Ahmad")
tp.add_btn.click()
tp.name_edit.setText("sara")
tp.add_btn.click()
tp.name_edit.setText("AHMAD")
tp.add_btn.click()
check(tp.names() == ["Ahmad", "sara"], f"typed members are added once, case-insensitively: {tp.names()}")
check(w.can_next(), "a chosen member opens creation")
w._refresh_summary()
check("Ahmad" in w.summary_lbl.text() and "Start at the main road." in w.summary_lbl.text() and "46.6" in w.summary_lbl.text(),
      "the summary shows the template, place, team and note")
check(w.size_meter.value() > 0 and "of 60 KB" in w.size_lbl.text(), f"the summary shows the send size ({w.size_lbl.text()})")

# ---- what lands in job.json ------------------------------------------------------------------------------------------
spec = w.spec()
job = store.create(**spec)
disk = json.load(open(os.path.join(folder, "jobs", job["id"], "job.json"), encoding="utf-8"))
check(disk["due"] == due and disk["note"] == "Start at the main road." and disk["area"] == [46.64, 24.64, 46.66, 24.66],
      "job.json has the due date, the note and the area")
check(disk["loc"] == [46.65, 24.65] and disk["to"] == "Ahmad" and [m["n"] for m in disk["team"]] == ["Ahmad", "sara"],
      f"job.json has the centre as its place and the team (to = first name): {disk['loc']} / {disk['to']}")
check(disk["title"] == "C-77" and disk["data"]["contract"] == "C-77" and disk["tpl"]["id"] == "wiz_tpl",
      "job.json takes its title from the title question and keeps the template reference")
check(disk["schema"] == cap.clean_schema(TPL), "the job keeps a frozen copy of the template")
reloaded = cj.JobStore(folder)
check(reloaded.get(job["id"])["team"] == disk["team"], "a reloaded store reads the job back")
w.accept()
check(w.result() == 1, "Create job accepts the dialog")

# ---- point places and «any member» ------------------------------------------------------------------------------------
w2 = make("wiz_tpl")
check(w2.step() == 1, "a preselected template skips step 1")
w2.form.set_value("contract", "C-78")
w2.place.set_point(46.7, 24.7)
w2.next_step()
s2 = w2.spec()
check(s2["loc"] == [46.7, 24.7] and s2["area"] is None and s2["team"] == [] and s2["to"] == "" and s2["due"] is None,
      f"a point job has a place and no area; any member leaves the team empty ({s2['loc']}, {s2['area']})")
j2 = store.create(**s2)
check(j2["loc"] == [46.7, 24.7] and "area" not in j2 and "team" not in j2 and "due" not in j2, "optional keys are absent from job.json when unused")
w2.close()
w3 = make("wiz_tpl")
w3.form.set_value("contract", "C-79")
w3.place.set_mode("none")
check(w3.spec()["loc"] is None and w3.spec()["area"] is None, "no place: loc and area are None")
w3.close()

# ---- the team list ------------------------------------------------------------------------------------------------------
from biruni.field_photos import server as fs  # noqa: E402

pstore = fs.PhotoStore(os.path.join(work, "team_photos"))
pstore.issue_surveyor_key("Layla")
pstore.issue_surveyor_key("Omar")
now = time.time()
with open(os.path.join(work, "team_photos", "team_seen.json"), "w", encoding="utf-8") as f:
    json.dump({"v": 1, "rows": [{"dev": "dev_l", "name": "Layla", "heard": now - 10},
                                {"dev": "dev_z", "name": "Zaid", "heard": now - 7200}]}, f)
mem = {m["name"]: m for m in cw.team_members(os.path.join(work, "team_photos"), now)}
check(set(mem) == {"Layla", "Omar", "Zaid"}, f"members come from the personal keys and the presence file: {sorted(mem)}")
check(mem["Layla"]["connected"] and mem["Layla"]["state"] == "connected now", f"a member heard seconds ago is connected now ({mem['Layla']['state']})")
check("2 hours ago" in mem["Zaid"]["state"] and not mem["Zaid"]["connected"], f"an older presence reads «last seen …» ({mem['Zaid']['state']})")
check(mem["Omar"]["state"] == "never connected", f"a key without presence reads «never connected» ({mem['Omar']['state']})")
check(list(m["name"] for m in cw.team_members(os.path.join(work, "team_photos"), now))[0] == "Layla", "connected members come first")
check(cw.team_members(os.path.join(work, "no_such_folder")) == [], "an unknown folder gives no members")
tp2 = cw.TeamPicker(os.path.join(work, "team_photos"))
tp2.chosen_radio.setChecked(True)
tp2.list.item(0).setCheckState(Qt.CheckState.Checked)
check(len(tp2.team()) == 1 and tp2.team()[0]["n"] == "Layla" and tp2.team()[0]["id"], f"a ticked member gives {{id, n}}: {tp2.team()}")
tp2.set_any(True)
check(tp2.team() == [] and not tp2.list.isEnabled(), "«Any field member» clears the team and greys the list")
tp3 = cw.TeamPicker(os.path.join(work, "team_photos"), selected=[{"id": "x", "n": "Layla"}, {"id": "", "n": "Guest"}])
check(tp3.chosen_radio.isChecked() and sorted(tp3.names()) == ["Guest", "Layla"], "a job's own team is pre-ticked, unknown names kept")

# ---- over-limit payload is blocked before creation -----------------------------------------------------------------------
big = cj.JobStore(os.path.join(work, "big"))
pad = "n" * 60
used = 0
n_made = 0
while used < cap.MAX_CAP - 400 and n_made < 400:
    big.create(TPL, data={"contract": f"{pad}{n_made}", "variant": "A", "extra": pad}, title=f"{pad}{pad[:20]} {n_made}")
    n_made += 1
    used = cw.payload_size(big.list_jobs(status="open"))
used = cw.payload_size(big.list_jobs(status="open"))
check(used is not None and cap.MAX_CAP - 800 < used <= cap.MAX_CAP, f"the store is just under the limit ({used} of {cap.MAX_CAP})")
wb = make("wiz_tpl", st=big)
wb.form.set_value("contract", pad)
wb.form.set_value("variant", "A")
wb.form.set_value("extra", pad)
wb.title_edit.setText(pad + pad[:20])
wb.next_step()
size = wb.payload_size()
if size is not None and size <= cap.MAX_CAP:
    big.create(TPL, data={"contract": pad, "variant": "A", "extra": pad}, title=pad + pad[:20])
    big.create(TPL, data={"contract": pad, "variant": "A", "extra": pad}, title=pad + pad[:20])
    size = wb.payload_size()
check(size is not None and size > cap.MAX_CAP, f"the payload with the new job is over the limit ({size})")
wb.go(2)
check(wb.step() == 2 and not wb.can_next() and not wb.next_btn.isEnabled(), "step 3: Create job is disabled")
check("KB" in wb.reason() and "Close finished jobs" in wb.reason() and wb.reason_lbl.text() == wb.reason(),
      f"…with a plain reason on screen: {wb.reason()}")
before = len(big.list_jobs())
wb.next_step()
check(wb.result() != 1 and len(big.list_jobs()) == before, "a blocked wizard creates nothing")
check(wb.size_meter.value() > cap.MAX_CAP and wb.size_meter.kind() == "err", "the size meter turns red over the limit")
wb.close()
small = make("wiz_tpl")
small.form.set_value("contract", "ok")
small.go(2)
check(small.can_next() and small.size_meter.kind() == "accent", "with room left the same wizard can create")
small.close()

# ---- a corrupt template draft -----------------------------------------------------------------------------------------
w4 = make("wiz_tpl")
w4.form.set_value("contract", "C-80")
w4.go(2)
w4.schema = None
check(w4.payload_size() is None, "no template: no payload size")
w4.close()

# ---- Arabic / RTL ----------------------------------------------------------------------------------------------------------
i18n.init("ar")
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

QApplication.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
wr = make("wiz_tpl")
check(wr.stepper.layoutDirection() == Qt.LayoutDirection.RightToLeft and not wr.next_btn.icon().isNull()
      and not wr.back_btn.icon().isNull(), "RTL: the wizard mirrors and its Back / Next arrows have icons")
wr.close()
QApplication.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
i18n.init("en_US")

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
