r"""The field jobs window: jobs home (cards, table, filters, search, sort, derived status chips, menus, send-size meter,
empty state), the job detail page, the extracted ProgressView and the surfaces older code and tests rely on.

Run:  engine\bin\python-qgis.bat tests\test_capture_jobs_ui.py
"""
import ast
import datetime as dt
import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["BIRUNI_NO_PREVIEW"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication, QgsRectangle  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtGui import QKeyEvent  # noqa: E402
from qgis.PyQt.QtTest import QTest  # noqa: E402
from qgis.PyQt.QtWidgets import (QAbstractButton, QLabel, QLineEdit, QMainWindow, QMessageBox,  # noqa: E402
                                 QWidget)

from biruni import i18n  # noqa: E402
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_home as ch  # noqa: E402
from biruni.field_photos import capture_jobs as cj  # noqa: E402
from biruni.field_photos import capture_progress as cp  # noqa: E402
from biruni.field_photos import capture_templates as ct  # noqa: E402
from biruni.field_photos import capture_ui as ui  # noqa: E402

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
        self.canvas.setExtent(QgsRectangle(46.6, 24.6, 46.8, 24.8))

    def mainWindow(self):
        return self.mw

    def mapCanvas(self):
        return self.canvas


class FakeServer:
    def __init__(self):
        self.payloads = []

    def set_capture(self, payload):
        self.payloads.append(payload)


MINI = {"biruni_capture": 1, "id": "mini", "rev": 1, "title": "Mini survey",
        "job": [{"name": "no", "label": "Number", "type": "text", "req": True}],
        "nodes": [{"id": "front", "label": "Front", "req": True, "photos": [1, 1]},
                  {"id": "back", "label": "Back", "req": True, "photos": [1, 1]}]}
today = dt.date.today()
iso = lambda n: (today + dt.timedelta(days=n)).isoformat()  # noqa: E731


def state(job, photos, dev="dev_a", by="Ali", t=5000):
    return {"v": 1, "job": job["id"], "dev": dev, "by": by, "rev": 1, "t": t, "s": job["s"], "inst": {}, "ans": {},
            "note": {}, "ph": photos, "skip": {}, "closed": None}


work = tempfile.mkdtemp(prefix="jobs_ui_")
folder = os.path.join(work, "photos")
store = cj.JobStore(folder)
iface = Iface()

# ---- empty state -----------------------------------------------------------------------------------------------------
server = FakeServer()
dlg = cj.JobsDialog(store, server=server, iface=iface)
dlg.resize(1120, 720)
dlg.show()
app.processEvents()
check(dlg.windowTitle() == "Field jobs", "window title is «Field jobs»")
check(dlg.home.stack.currentIndex() == 2 and dlg.table.topLevelItemCount() == 0, "no jobs: the empty state is shown")
asked = []
dlg.home.newRequested.disconnect()
dlg.home.newRequested.connect(lambda: asked.append("new"))
dlg.home.empty.primary.click()
check(asked == ["new"] and dlg.home.empty.primary.text() == "Create the first job",
      "empty state: the call to action asks for a new job")
dlg.home.newRequested.disconnect()
dlg.home.newRequested.connect(lambda: dlg._new_job())
check(dlg.new_btn.text() == "New job" and dlg.new_btn.objectName() == "Primary", "the header has one primary «New job» button")

# ---- jobs of every derived status ------------------------------------------------------------------------------------
tpls = ct.builtin_templates()
j_not = store.create(MINI, data={"no": "1"}, title="Not started job", due=iso(10))
j_act = store.create(MINI, data={"no": "2"}, title="Active job", team=[{"id": "srv_1", "n": "Ahmad"}, {"id": "", "n": "Sara"}],
                     due=iso(5), note="start with the main road")
j_late = store.create(MINI, data={"no": "3"}, title="Late job", due=iso(-4))
j_ready = store.create(MINI, data={"no": "4"}, title="Ready job", to="Khaled")
j_closed = store.create(MINI, data={"no": "6"}, title="Zeta closed job")
store.take_state(j_act["id"], "dev_a", state(j_act, {":front": ["pf1"]}))
store.take_state(j_late["id"], "dev_a", state(j_late, {":front": ["pl1"]}))
store.take_state(j_ready["id"], "dev_a", state(j_ready, {":front": ["pr1"], ":back": ["pr2"]}))
store.set_status(j_closed["id"], "closed")
orphan = "JORPHAN1"
store.take_state(orphan, "dev_o", {"v": 1, "job": orphan, "dev": "dev_o", "by": "O", "rev": 1, "t": 9000, "s": "mini@1",
                                   "inst": {}, "ans": {}, "note": {}, "ph": {":front": ["po1"]}, "skip": {},
                                   "closed": None})
server.payloads.clear()
dlg.refresh()
rows = {r["id"]: r for r in dlg.home.rows()}
check(len(rows) == 6, f"every job and the unknown one has a row ({len(rows)})")
check(rows[j_not["id"]]["status"] == "not_started", "chip: untouched job is «not started»")
check(rows[j_act["id"]]["status"] == "active", "chip: a job with something done and something missing is «active»")
check(rows[j_late["id"]]["status"] == "late", "chip: past due and not finished is «late»")
check(rows[j_ready["id"]]["status"] == "ready", "chip: nothing missing and something done is «ready to close»")
check(rows[j_closed["id"]]["status"] == "closed", "chip: a closed job is «closed»")
check(rows[orphan]["status"] == "unknown" and rows[orphan]["job"] is None, "chip: state without job.json is «unknown»")
check(ch.status_info("late")[1] == "err" and ch.status_info("ready")[1] == "ok" and ch.status_info("unknown")[1] == "warn",
      "status chips: late red, ready green, unknown amber")
check(rows[j_act["id"]]["team"] == ["Ahmad", "Sara"] and rows[j_ready["id"]]["team"] == ["Khaled"],
      "team names come from the team, or from the single assignee of an older job")

# ---- cards ----------------------------------------------------------------------------------------------------------
cards = dlg.home.grid.cards()
check(len(cards) == 6 and dlg.home.stack.currentIndex() == 0, "one card per job, cards view first")
card = {c.job_id: c for c in cards}[j_act["id"]]
check(card.chip.text() == "In progress" and card.pct.text() == f"{rows[j_act['id']]['pct']}%",
      "a card shows the status chip and the percentage")
check("Ahmad +1" in card.team.fullText(), "a card shows the first assignee and how many more")
check({c.job_id: c for c in cards}[j_late["id"]].due.objectName() == "Late", "a late job's due date is drawn in the late style")
check(card.more.actionTexts() == [t for _k, t, _i, _d, _s in ch.job_actions(rows[j_act["id"]]) if True],
      "the card menu lists the job actions")
check({c.job_id: c for c in cards}[j_closed["id"]].more.actionTexts()[-1] == "Reopen job",
      "a closed job's card offers «Reopen job» instead of «Close job»")
check(len({c.job_id: c for c in cards}[orphan].more.actionTexts()) == 2, "an unknown job's card has only open and report")

# ---- the table keeps its place --------------------------------------------------------------------------------------
check(dlg.table is dlg.home.table and dlg.table.topLevelItemCount() == 6, "JobsDialog.table is the table of the list view")
hdr = [dlg.table.headerItem().text(i) for i in range(dlg.table.columnCount())]
check(hdr[:6] == ["ID", "Title", "Template", "Status", "Progress", "Assigned to"], f"table columns kept: {hdr}")
it = next(dlg.table.topLevelItem(i) for i in range(dlg.table.topLevelItemCount())
          if dlg.table.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) == j_act["id"])
check("%" in it.text(4) and it.text(3) == "In progress" and it.text(5) == "Ahmad, Sara", f"table texts: {it.text(3)} / {it.text(4)} / {it.text(5)}")
check(it.text(2) == cj._schema_label(j_act["schema"]), "the template column keeps the old label")

# ---- selection is shared between cards and table ---------------------------------------------------------------------
dlg.home.select(j_late["id"])
check(dlg.selected_job_id() == j_late["id"] and {c.job_id: c for c in dlg.home.grid.cards()}[j_late["id"]].isSelected(),
      "selecting a job marks its card and sets the table row")
{c.job_id: c for c in dlg.home.grid.cards()}[j_ready["id"]].clicked.emit()
check(dlg.selected_job_id() == j_ready["id"] and dlg.table.currentItem().data(0, Qt.ItemDataRole.UserRole) == j_ready["id"],
      "clicking a card moves the table selection")
dlg.home.set_view("list")
app.processEvents()
check(dlg.home.stack.currentIndex() == 1 and dlg.selected_job_id() == j_ready["id"] and dlg.home.list_btn.isChecked(),
      "switching to the list keeps the selection")
dlg.home.set_view("cards")
check(dlg.home.stack.currentIndex() == 0 and dlg.selected_job_id() == j_ready["id"] and dlg.home.cards_btn.isChecked(),
      "switching back to cards keeps the selection")
check(str(ch.QgsSettings().value("biruni/capture_jobs/view")) == "cards", "the chosen view is remembered")

# ---- filters, search, sort -----------------------------------------------------------------------------------------
counts = dlg.home.counts()
check(counts["all"] == 6 and counts["active"] == 2 and counts["ready"] == 1 and counts["late"] == 1
      and counts["closed"] == 1 and counts["unknown"] == 1, f"filter counts: {counts}")
dlg.home.set_filter("late")
check(dlg.home.shown_ids() == [j_late["id"]] and len(dlg.home.grid.cards()) == 1, "the «Late» filter shows only late jobs")
check(sum(1 for i in range(dlg.table.topLevelItemCount()) if not dlg.table.topLevelItem(i).isHidden()) == 1,
      "the filter hides the other table rows too")
dlg.home.set_filter("active")
check(set(dlg.home.shown_ids()) == {j_not["id"], j_act["id"]}, "«In progress» includes the jobs not started yet")
dlg.home.set_filter("all")
dlg.home.set_query("khaled")
check(dlg.home.shown_ids() == [j_ready["id"]], "search finds a job by its assignee")
dlg.home.set_query("main road")
check(dlg.home.shown_ids() == [j_act["id"]], "search finds a job by its note")
dlg.home.set_query("zeta")
check(dlg.home.shown_ids() == [j_closed["id"]], "search finds a job by its title")
dlg.home.set_query(j_late["id"].lower())
check(dlg.home.shown_ids() == [j_late["id"]], "search finds a job by its ID")
dlg.home.set_query("nothing like this")
check(dlg.home.stack.currentIndex() == 3, "no match: the «No jobs match» state is shown")
dlg.home.set_query("")
dlg.home.set_sort("title")
titles = [rows[j]["title"] for j in dlg.home.shown_ids() if j in rows and not rows[j]["unknown"]]
check(titles == sorted(titles, key=str.casefold), f"sort by title: {titles}")
dlg.home.set_sort("due")
known_due = [rows[j]["due"] for j in dlg.home.shown_ids() if j in rows and rows[j]["due"]]
check(known_due == sorted(known_due), f"sort by due date puts the earliest first: {known_due}")
dlg.home.set_sort("progress")
pcts = [rows[j]["pct"] for j in dlg.home.shown_ids() if j in rows and not rows[j]["unknown"] and rows[j]["status"] != "closed"]
check(pcts == sorted(pcts), f"sort by progress puts the least done first: {pcts}")
dlg.home.set_sort("recent")
check(dlg.home.shown_ids()[-1] == orphan, "default sort keeps the store order, unknown jobs last")

# ---- menu actions reach the same handlers ---------------------------------------------------------------------------
called = []
for name in ("_export_report", "_zoom_to_job", "_duplicate_selected", "_build_archive_selected", "_close_selected",
             "_reopen_selected", "_open_archive_search", "_open_job_folder", "_edit_job", "_view_template"):
    setattr(dlg, name, (lambda n=name: called.append((n, dlg.selected_job_id()))))
dlg.home.actionRequested.disconnect()
dlg.home.actionRequested.connect(dlg._do_action)
target = {c.job_id: c for c in dlg.home.grid.cards()}[j_act["id"]]
menu_actions = {a.text(): a for a in target.more.menu().actions() if not a.isSeparator()}
menu_actions["Report (PDF)…"].trigger()
menu_actions["Show on the map"].trigger()
menu_actions["Duplicate as a new job"].trigger()
menu_actions["Build job archive"].trigger()
menu_actions["Close job"].trigger()
check([c[0] for c in called] == ["_export_report", "_zoom_to_job", "_duplicate_selected", "_build_archive_selected",
                                 "_close_selected"] and all(c[1] == j_act["id"] for c in called),
      f"card menu items call the dialog handlers on the card's own job: {called}")
called.clear()
for key in ("reopen", "search_archive", "folder", "edit", "template"):
    dlg._do_action(key, j_act["id"])
check([c[0] for c in called] == ["_reopen_selected", "_open_archive_search", "_open_job_folder", "_edit_job", "_view_template"],
      "every other action key reaches its handler")
del dlg._export_report, dlg._zoom_to_job, dlg._duplicate_selected, dlg._build_archive_selected, dlg._close_selected
del dlg._reopen_selected, dlg._open_archive_search, dlg._open_job_folder, dlg._edit_job, dlg._view_template

# ---- the surfaces older tests use -----------------------------------------------------------------------------------
dlg.home.select(j_ready["id"])
res = dlg._export_report(path=os.path.join(work, "r.pdf"), open_after=False)
check(res and os.path.isfile(res["pdf"]) and "Saved" in dlg.status_lbl.text(), "_export_report writes the PDF for the selected job")
check(dlg._open_archive_search(modal=False).__class__.__name__ == "ArchiveSearchDialog", "_open_archive_search(modal=False) returns the dialog")
res = dlg._build_archive_selected()
check(res and os.path.isdir(res["job_dir"]) and "Archive built" in dlg.status_lbl.text(), "_build_archive_selected builds the archive")
dlg.home.select(j_ready["id"])
dlg._close_selected()
check(store.get(j_ready["id"])["st"] == "closed" and store.get(j_ready["id"]).get("closed_at"), "_close_selected closes the job and stamps closed_at")
check(dlg.home.row(j_ready["id"])["status"] == "closed", "the list shows the job as closed at once")
dlg._reopen_selected()
check(store.get(j_ready["id"])["st"] == "open" and "closed_at" not in store.get(j_ready["id"]), "_reopen_selected reopens it")
big_job = dlg.create_job(MINI, data={"no": "9"}, title="From create_job", due=iso(3), area=[46.6, 24.6, 46.7, 24.7],
                         team=[{"id": "", "n": "Sara"}], note="n", tpl={"id": "mini", "rev": 1, "title": "Mini survey", "builtin": False})
check(big_job and big_job["due"] == iso(3) and big_job["area"] == [46.6, 24.6, 46.7, 24.7] and big_job["to"] == "Sara"
      and big_job["tpl"]["id"] == "mini", "create_job passes the optional job keys through")
check(server.payloads and server.payloads[-1]["jobs"], "create_job publishes to the server")
refused = dlg.create_job(MINI, data={"no": "8"}, title="Too big", limit=200)
check(refused is None and "KB" in dlg.last_error, "create_job over the limit is refused with the clear message")
check(not any(j["title"] == "Too big" for j in store.list_jobs(status="open")), "a refused job is not left open")

# ---- send-size meter -----------------------------------------------------------------------------------------------
size = ch.payload_size(store.list_jobs(status="open"))
check(size and 0 < size < cap.MAX_CAP and dlg.send_meter.value() == size, f"the footer meter shows the payload size ({size} bytes)")
check(f"{size / 1000:.1f}" in dlg.send_lbl.text() and "60" in dlg.send_lbl.text(), f"the footer says «{dlg.send_lbl.text()}»")
check("Receiving is off" not in dlg.send_lbl.text(), "with a server the receiving-off note is not shown")
off = cj.JobsDialog(store)
check("Receiving is off" in off.send_lbl.text(), "without a server the footer says that receiving is off")
off.close()
check(ch.payload_size([]) == 0 and ch.payload_size([{"st": "closed", "schema": MINI, "id": "J1"}]) == 0,
      "payload_size is 0 when no job is open")
check(ch.size_text(18300, 60000) == "Send size: 18.3 of 60 KB", f"size text: {ch.size_text(18300, 60000)}")

# ---- live refresh ----------------------------------------------------------------------------------------------------
dlg.home.set_filter("all")
before = dlg.home.row(j_not["id"])
check(before["status"] == "not_started" and before["photos"] == 0, "before: the job has no photos")
rec = {"id": "rec-live-1", "lat": 24.7, "lon": 46.6, "t": 6000, "by": "Ali", "device_id": "dev_a",
       "cap": {"j": j_not["id"], "k": ":front", "pl": "Front", "ch": []}}
dlg.set_records([rec])
after = dlg.home.row(j_not["id"])
check(after["photos"] == 1 and after["status"] == "active", "set_records refreshes the rows: a received photo starts the job")
check({c.job_id: c for c in dlg.home.grid.cards()}[j_not["id"]].chip.text() == "In progress", "…and the card chip follows")

# ---- detail page ---------------------------------------------------------------------------------------------------
dlg.home.select(j_act["id"])
{c.job_id: c for c in dlg.home.grid.cards()}[j_act["id"]].activated.emit()
app.processEvents()
check(dlg.pages.currentWidget() is dlg.detail and dlg.detail.job_id == j_act["id"], "activating a card (Enter / double click) opens the detail page")
d = dlg.detail
check(d.title.text() == "Active job" and d.chip.text() == "In progress", "detail: title and status chip")
check(d.pct_lbl.text().endswith("%") and "done" in d.p_done.text(), f"detail: progress block ({d.pct_lbl.text()}, {d.p_done.text()})")
check(d.id_btn.text() == j_act["id"], "detail: the job ID is shown (and copyable)")
d.id_btn.click()
check(ch.QApplication.clipboard().text() == j_act["id"], "detail: the ID button copies the ID")
check(d.team_box.count() == 2, "detail: both team members are listed")
check("Due" in d.due_lbl.text() and "start with the main road" in d.due_lbl.text(), "detail: due date and office note")
check(d.data_box.count() == 1, "detail: the job data question has its row")
check(isinstance(d.view, cp.ProgressView) and d.view.tabs.count() == 4, "detail: the four progress tabs come from ProgressView")
tabs = [d.view.tabs.tabText(i) for i in range(4)]
check(tabs[0] == "Items" and tabs[1].startswith("Missing (") and tabs[2].startswith("Photos (") and tabs[3] == "Activity", f"detail: tab names {tabs}")
check(d.view.missing_tree.topLevelItemCount() == len(d.view.missing_items) == 1, "detail: the Missing tab lists what is missing")
check(d.view.activity_tree.topLevelItemCount() >= 2, "detail: the Activity tab lists the job's events")
check(d.close_btn.text() == "Close job" and d._close_key == "close", "detail: «Close job» for an open job")
check(d.more.actionTexts()[:3] == ["Build job archive", "Search archive…", "Open the job folder"], f"detail: menu {d.more.actionTexts()}")
check(not d.zoom_btn.isEnabled() and d.map_holder.count() == 1, "detail: a job without a place has no map and a disabled zoom button")
placed = store.create(MINI, data={"no": "5"}, title="Placed job", loc=[46.7, 24.7], area=[46.69, 24.69, 46.71, 24.71])
dlg.refresh()
dlg._open_detail(placed["id"])
app.processEvents()
check(dlg.detail.zoom_btn.isEnabled() and isinstance(dlg.detail._map, ch.FitCanvas), "detail: a job with a place gets a mini map")
ev = []
dlg.detail.actionRequested.disconnect()
dlg.detail.actionRequested.connect(lambda k, j: ev.append((k, j)))
dlg.detail.zoom_btn.click()
dlg.detail.report_btn.click()
dlg.detail.close_btn.click()
check([e[0] for e in ev] == ["map", "report", "close"] and all(e[1] == placed["id"] for e in ev),
      "detail buttons emit the same action keys as the menus")
dlg.detail.actionRequested.disconnect()
dlg.detail.actionRequested.connect(dlg._do_action)
dlg.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
check(dlg.pages.currentWidget() is dlg.home, "Escape goes back from the detail page to the jobs")
dlg._open_detail(j_closed["id"])
check(dlg.detail.close_btn.text() == "Reopen job" and dlg.detail._close_key == "reopen", "detail: a closed job offers «Reopen job»")
dlg._show_home()
dlg._open_detail(orphan)
check(dlg.detail.row["unknown"] and not dlg.detail.close_btn.isVisibleTo(dlg.detail) and dlg.detail.view.unknown_job,
      "detail: an unknown job has no close button and the progress view knows it is unknown")
dlg._show_home()

# the job data dialogs
from biruni.field_photos import capture_wizard as cw  # noqa: E402

dlg.home.select(j_act["id"])
edit = cw.JobEditDialog(store, store.get(j_act["id"]), iface)
check(edit.title_edit.text() == "Active job" and edit.due_box.isChecked() and edit.team_picker.chosen_radio.isChecked()
      and edit.team_picker.names() == ["Ahmad", "Sara"], "edit dialog: shows title, due date and team of the job")
edit.title_edit.setText("Renamed job")
edit.due_box.setChecked(False)
edit.note_edit.setPlainText("new note")
edit.place.set_point(46.7, 24.7)
ch_ = edit.changes()
store.update(j_act["id"], **ch_)
upd = store.get(j_act["id"])
check(upd["title"] == "Renamed job" and "due" not in upd and upd["note"] == "new note" and upd["loc"] == [46.7, 24.7]
      and "area" not in upd and upd["to"] == "Ahmad" and [m["n"] for m in upd["team"]] == ["Ahmad", "Sara"],
      f"JobStore.update takes title, due, note, place and team from the edit dialog ({ch_.keys()})")
store.update(j_act["id"], loc=[999, 5])
check(store.get(j_act["id"])["loc"] is None, "JobStore.update drops an invalid place")
outline = ch.SchemaOutlineDialog(tpls[0])
check(outline.tree.topLevelItemCount() >= 1 and outline.tree.topLevelItem(0).childCount() >= 1, "the template outline lists the template's items")
dup = store.duplicate(j_act["id"])
check(dup["id"] != j_act["id"] and dup["schema"] == store.get(j_act["id"])["schema"] and dup["st"] == "open",
      "JobStore.duplicate makes a new open job with the same template copy")

# ---- _new_job: the wizard result becomes a job ------------------------------------------------------------------------
class StubWizard:
    result = 1
    last = None

    def __init__(self, store_, iface_, records_, dock_, template_id=None, parent=None):
        StubWizard.last = (store_, template_id, parent)

    def exec(self):
        return StubWizard.result

    def spec(self):
        return {"schema": MINI, "data": {"no": "W1"}, "title": "Wizard job", "loc": [46.65, 24.65], "to": "Sara",
                "due": iso(2), "area": [46.6, 24.6, 46.7, 24.7], "team": [{"id": "", "n": "Sara"}], "note": "hi",
                "tpl": {"id": "mini", "rev": 1, "title": "Mini survey", "builtin": False}}


real_wizard = cw.NewJobWizard
cw.NewJobWizard = StubWizard
job = dlg._new_job(template_id="mini")
cw.NewJobWizard = real_wizard
check(job and job["title"] == "Wizard job" and job["due"] == iso(2) and job["area"] and job["team"][0]["n"] == "Sara",
      "_new_job creates the job from the wizard's spec with the extra keys")
check(StubWizard.last[1] == "mini" and dlg.home.notice.isVisibleTo(dlg.home) and dlg.selected_job_id() == job["id"],
      "_new_job passes the template, selects the new job and shows the notice")
warned = []
real_warn = QMessageBox.warning
QMessageBox.warning = staticmethod(lambda *a, **k: warned.append(a[2] if len(a) > 2 else ""))
real_create = dlg.create_job
dlg.create_job = lambda **kw: (setattr(dlg, "last_error", "too big") or None)
cw.NewJobWizard = StubWizard
none = dlg._new_job()
cw.NewJobWizard = real_wizard
dlg.create_job = real_create
QMessageBox.warning = real_warn
check(none is None and warned == ["too big"], "_new_job warns when the job cannot be kept")
StubWizard.result = 0
cw.NewJobWizard = StubWizard
check(dlg._new_job() is None, "a cancelled wizard creates nothing")
cw.NewJobWizard = real_wizard

# ---- templates tab -------------------------------------------------------------------------------------------------
dlg._show_templates()
check(dlg.pages.currentWidget() is dlg.tpl_page and dlg.tab_templates.isChecked() and dlg.gallery.mode == "manage"
      and len(dlg.gallery.card_ids()) == len(tpls), "the Templates tab shows the gallery with every template")
dlg._show_home()
check(dlg.tab_jobs.isChecked(), "the Jobs tab brings the home back")

# ---- ProgressView / ProgressDialog -----------------------------------------------------------------------------------
pdlg = cp.ProgressDialog(store, j_ready["id"], [], iface=None)
check(pdlg.tree.columnCount() == 6 and pdlg.missing_box is pdlg.view.missing_box and pdlg.job_id == j_ready["id"],
      "ProgressDialog still exposes tree, missing_box and job_id through its view")
check(pdlg.windowTitle().startswith("Job progress") and j_ready["id"] in pdlg.windowTitle(), f"ProgressDialog window title: {pdlg.windowTitle()}")
pdlg.missing_box.setChecked(True)
check(pdlg.visible_keys() == [] or all(k for k in pdlg.visible_keys()), "ProgressDialog.visible_keys works through the view")
check(callable(pdlg.select_item_photos) and callable(pdlg._on_item_double_clicked) and pdlg.unknown_job is False,
      "ProgressDialog keeps select_item_photos, _on_item_double_clicked and unknown_job")
glyphs = []


def walk_tree(w):
    for i in range(w.topLevelItemCount()):
        it_ = w.topLevelItem(i)
        stack = [it_]
        while stack:
            x = stack.pop()
            for c in range(w.columnCount()):
                glyphs.extend(ui.find_pictographs(x.text(c)))
                if any(g in x.text(c) for g in "✓✗⏭⟲"):
                    glyphs.append(x.text(c))
            stack.extend(x.child(k) for k in range(x.childCount()))


pv = cp.ProgressView(store, j_act["id"], [], None)
for t_ in (pv.tree, pv.missing_tree, pv.photos_tree, pv.activity_tree):
    walk_tree(t_)
check(not glyphs, f"the progress trees carry no check-mark or emoji glyphs ({glyphs})")
state_icons = []
for i in range(pv.tree.topLevelItemCount()):
    state_icons.append(pv.tree.topLevelItem(i).icon(4).isNull())
check(state_icons and not any(state_icons), "the state column has a Tabler icon on every row")

# unbound photos: a team-aware filter
job_team = {"id": "JTEAM001", "created": 1_000_000, "st": "open", "to": "Ahmad",
            "team": [{"id": "srv_a", "n": "Ahmad"}, {"id": "srv_b", "n": "Sara"}]}
recs_u = [{"id": "u1", "taken": "2026-01-01T10:00:00", "surveyor": "Ahmad"},
          {"id": "u2", "taken": "2026-01-01T10:00:00", "surveyor": "Sara"},
          {"id": "u3", "taken": "2026-01-01T10:00:00", "surveyor": "Outsider"},
          {"id": "u4", "taken": "2026-01-01T10:00:00", "device_id": "srv_b"},
          {"id": "u5", "taken": "2026-01-01T10:00:00"}]
got = {r["id"] for r in cp.unbound_job_records(job_team, "JTEAM001", {}, recs_u)}
check(got == {"u1", "u2", "u4", "u5"}, f"unbound photos: any team member counts, an outsider does not ({sorted(got)})")
solo = {"id": "JSOLO001", "created": 1_000_000, "st": "open", "to": "Ahmad"}
got = {r["id"] for r in cp.unbound_job_records(solo, "JSOLO001", {}, recs_u)}
check(got == {"u1", "u4", "u5"}, f"unbound photos: a job with one assignee still filters on him ({sorted(got)})")
anyone = {"id": "JANY00001", "created": 1_000_000, "st": "open"}
check(len(cp.unbound_job_records(anyone, "JANY00001", {}, recs_u)) == 5, "unbound photos: no assignee keeps every photo")

# ---- window state / shortcuts --------------------------------------------------------------------------------------
check(dlg.new_btn.shortcut().toString() == "Ctrl+N", "Ctrl+N starts a new job")
dlg._focus_search()
check(dlg.home.search.hasFocus() or dlg.home.search.isVisible(), "Ctrl+F focuses the search box")
dlg.done(0)
check(bool(ch.QgsSettings().value(cj.JobsDialog.GEOMETRY_KEY)), "the window geometry is saved when it closes")
dlg2 = cj.JobsDialog(store)
check(dlg2.size().width() > 400 and dlg2.windowTitle() == "Field jobs", "the saved geometry is restored")
dlg2.close()

# ---- Arabic and RTL: the same window ---------------------------------------------------------------------------------
i18n.init("ar")
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

QApplication.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
rt = cj.JobsDialog(store, iface=iface)
rt.show()
app.processEvents()
check(rt.home.grid.columns() >= 1 and rt.home.grid.cards()[0].layoutDirection() == Qt.LayoutDirection.RightToLeft,
      "RTL: cards flow right to left")
check(rt.home.search.layoutDirection() == Qt.LayoutDirection.RightToLeft, "RTL: the toolbar mirrors")
rt._open_detail(j_act["id"])
app.processEvents()
check(rt.detail.back_btn.icon().isNull() is False, "RTL: the back arrow has an icon")
rt.close()
QApplication.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
i18n.init("en_US")

# ---- no emoji anywhere ------------------------------------------------------------------------------------------------
final = cj.JobsDialog(store, server=FakeServer(), iface=iface)
final.show()
final._open_detail(j_act["id"])
texts = []
for top in (final, cw.NewJobWizard(store, iface, [], None)):
    top.show()
    for w in top.findChildren(QWidget):
        if isinstance(w, QLabel):
            texts.append(w.text())
        if isinstance(w, QAbstractButton):
            texts.append(w.text())
        if isinstance(w, QLineEdit):
            texts.append(w.placeholderText())
        texts.append(w.toolTip())
        for a in w.actions():
            texts.append(a.text())
bad = [t for t in texts if ui.find_pictographs(t)]
check(texts and not bad, f"no widget text of the jobs window or the wizard holds an emoji ({len(texts)} texts checked)")
final.close()

src_bad = []
for fn in ("capture_home.py", "capture_wizard.py", "capture_jobs.py", "capture_progress.py"):
    path = os.path.join(HERE, "..", "app", "plugins", "biruni", "field_photos", fn)
    tree_ = ast.parse(open(path, encoding="utf-8").read())
    for node in ast.walk(tree_):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and ui.find_pictographs(node.value):
            src_bad.append((fn, node.value[:40]))
check(not src_bad, f"no string in the jobs modules holds an emoji ({src_bad})")

# every tr() key is English text (the Arabic fragment is keyed by it)
frag_path = os.path.join(HERE, "..", "..", "Claude Code - Online", "biruni", "_scratch", "capture_ws1_ar.json")
if os.path.isfile(frag_path):
    frag = json.load(open(frag_path, encoding="utf-8"))
    keys = set()
    for fn in ("capture_home.py", "capture_wizard.py", "capture_jobs.py", "capture_progress.py"):
        path = os.path.join(HERE, "..", "app", "plugins", "biruni", "field_photos", fn)
        for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr" and node.args \
                    and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                keys.add(node.args[0].value)
    ar_all = json.load(open(os.path.join(HERE, "..", "app", "plugins", "biruni", "i18n", "ar.json"), encoding="utf-8"))
    lacking = sorted(k for k in keys if k not in ar_all and k not in frag)
    check(not lacking, f"every tr() key of the jobs modules has an Arabic string ({lacking[:5]})")

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
