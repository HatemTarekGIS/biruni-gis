r"""Capture templates through the template editor and gallery, the jobs window, the jobs store and the server guide carrier.

Run:  engine\bin\python-qgis.bat tests\test_capture_dialog.py
"""
import copy
import http.client
import json
import os
import shutil
import socket
import ssl
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication  # noqa: E402

SETTINGS_DIR = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = SETTINGS_DIR
app = QgsApplication([], True)
app.initQgis()

from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtWidgets import QWidget  # noqa: E402
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_dialog as cd  # noqa: E402
from biruni.field_photos import capture_editdoc as ed  # noqa: E402
from biruni.field_photos import capture_editor as ce  # noqa: E402
from biruni.field_photos import capture_gallery as gal  # noqa: E402
from biruni.field_photos import capture_jobs as cj  # noqa: E402
from biruni.field_photos import capture_library as lib  # noqa: E402
from biruni.field_photos import capture_wizard as cw  # noqa: E402
from biruni.field_photos import capture_templates as ct  # noqa: E402
from biruni.field_photos import form_dialog as fmd  # noqa: E402
from biruni.field_photos import phone_preview as pp  # noqa: E402
from biruni.field_photos import server as fs  # noqa: E402
from biruni.field_photos import tracking_dialog as td  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---- test_editor_roundtrip ------------------------------------------------------------------------------
ALL_TEMPLATES = [ct.building_template, ct.villa_template, ct.vacant_land_template, ct.shop_template, ct.outlet_census_template,
                 ct.asset_audit_template, ct.visit_proof_template, ct.work_order_template, ct.utility_inspect_template,
                 ct.street_lights_template, ct.building_violations_template]


def test_editor_roundtrip():
    # every template function, not only the two that ship as built-ins
    lib_dir = tempfile.mkdtemp()
    for tpl in [f() for f in ALL_TEMPLATES]:
        e = ce.TemplateEditor(tpl, None, lib_dir, None)
        check(e.doc.to_schema() == tpl and not e.doc.dirty, f"the editor roundtrip preserves the {tpl['id']} template")
        e.close()

    # the pickers show the title only: no internal ID and no revision (the new-job wizard's gallery, the Templates tab)
    for mode in ("pick", "manage"):
        g = gal.TemplateGallery(mode, settings_dir=lib_dir)
        for tpl in ct.builtin_templates():
            check(g._cards[tpl["id"]].title.text() == tpl["title"] and "@" not in g._cards[tpl["id"]].title.text(),
                  f"the {mode} gallery hides the internal ID and revision of {tpl['id']}")

    # a schema-wide GPS rule has a control in the editor (the template page); saving must keep it
    gps_tpl = dict(ct.shop_template(), gps={"avg": "req"})
    e = ce.TemplateEditor(gps_tpl, None, lib_dir, None)
    check(e.doc.to_schema().get("gps") == {"avg": "req"}, "the editor keeps a schema-wide gps rule")
    e.doc.set_title("Shop with a GPS rule")
    check(e.save(close=False) and lib.entry("shop", lib_dir)["schema"].get("gps") == {"avg": "req"},
          "saving writes the schema-wide gps rule to the library")
    e.close()

    # a node that does not repeat hides its repeat counts
    plain = ce.TemplateEditor(ct.shop_template(), None, lib_dir, None)
    plain.show()
    first = plain.doc.nodes[0]["id"]
    plain.select(ed.node_ref(first))
    check(not plain.n_repeat.isChecked() and not plain.n_rmin.isVisibleTo(plain) and not plain.n_rmax.isVisibleTo(plain),
          "a non-repeating item hides the repeat counts")
    plain.n_repeat.setChecked(True)
    check(plain.n_rmin.isVisibleTo(plain) and plain.n_rmax.isVisibleTo(plain), "turning repetition on shows them")
    plain._ask_unsaved = lambda: "discard"
    plain.close()

    # the new-job wizard names a built-in by its title only, and offers the office templates too
    wlib = tempfile.mkdtemp()
    w = cw.NewJobWizard(cj.JobStore(os.path.join(work, "wiz_jobs")), None, [], None, settings_dir=wlib)
    w.gallery.select("street_lights")
    check(w.info_title.text() == ct.street_lights_template()["title"] and "@" not in w.info_title.text(),
          "the new-job wizard shows a built-in template by title, without its ID and revision")
    w.close()

    # add a node, edit its properties, save to the office library
    e = ce.TemplateEditor(ct.shop_template(), None, lib_dir, None)
    e.show()
    e.doc.set_identity(sid="custom_shop")
    e.doc.set_title("Custom shop survey")
    nid = e.doc.add_node(parent="")
    e.doc.set_node(nid, "label", "Parking lot")
    e.doc.set_node(nid, "req", False)
    e.doc.set_node(nid, "repeat", {"min": 0, "max": 5})
    e.doc.set_node(nid, "photos", [1, 4])
    e.flush()
    check(e.save(close=False), "the editor saves an edited copy of the shop template")
    loaded = {s["id"]: s for s in cd.load_office_schemas(lib_dir)}
    node = next((n for n in loaded.get("custom_shop", {}).get("nodes", []) if n["label"] == "Parking lot"), None)
    check("custom_shop" in loaded and loaded["custom_shop"]["title"] == "Custom shop survey"
          and node is not None and node["repeat"] == {"min": 0, "max": 5} and node["photos"] == [1, 4] and node["req"] is False,
          "the edited node (repeat, photos, required) is saved and loaded from the library folder")
    e._ask_unsaved = lambda: "discard"
    e.close()


# ---- test_node_questions_use_form_dialog ----------------------------------------------------------------
def test_node_questions_use_form_dialog():
    # FormDialog with keep=False hides the Keep column (column 6); title=True adds Title (column 7)
    fd_default = fmd.FormDialog([])
    check(not fd_default.table.isColumnHidden(6), "FormDialog shows Keep column by default")

    qs = [{"label": "Room type", "type": "choice", "choices": ["Kitchen", "Bedroom"], "req": True, "title": True}]
    fd_node = fmd.FormDialog(qs, keep=False, title=True)
    check(fd_node.table.isColumnHidden(6), "FormDialog(keep=False) hides the Keep column")
    check(fd_node.table.columnCount() == 8 and fd_node.table.item(0, 7).checkState() == Qt.CheckState.Checked,
          "FormDialog(title=True) preserves the title flag on node questions")
    err, cleaned = fd_node._check()
    check(err is None and cleaned[0].get("title") is True and cleaned[0].get("keep") is False,
          "FormDialog(keep=False, title=True) outputs title=True and keep=False")

    # Reserved columns include job_id and job_item so a question named job_id is renamed
    q_res = fs.clean_form([{"label": "job_id", "type": "text"}, {"label": "job_item", "type": "text"}])
    check(q_res[0]["name"] == "job_id_2" and q_res[1]["name"] == "job_item_2",
          "server.RESERVED blocks job_id and job_item from being used as question column names")

    fd_signed = fmd.FormDialog([{"label": "Offset", "type": "number", "min": -30, "max": 30}])
    check(fd_signed.table.item(0, 3).text() == "\u2066-30\u2069"
          and fd_signed._row(0)["min"] == -30,
          "signed limits display in an LTR isolate and still parse as numbers")


def test_work_hours_are_ltr():
    class FakeDock:
        def _cert_folder(self):
            return os.path.join(work, "tracking_cert")

        def _active_folder(self):
            return os.path.join(work, "tracking_photos")

    parent = QWidget()
    dlg = td.TrackingDialog(FakeDock(), parent=parent)
    check(all(start.layoutDirection() == Qt.LayoutDirection.LeftToRight
              and end.layoutDirection() == Qt.LayoutDirection.LeftToRight
              for _day, _check, start, end in dlg.day_rows),
          "work-hours time editors stay LTR in RTL interfaces")
    check(all(start.lineEdit().text() == "08:00" and end.lineEdit().text() == "17:00"
              for _day, _check, start, end in dlg.day_rows),
          "work-hours times read 08:00 / 17:00, not 00:08 / 00:17")


# ---- test_job_create_freezes_schema ---------------------------------------------------------------------
def test_job_create_freezes_schema():
    folder = os.path.join(work, "photos_jobs")
    store = cj.JobStore(folder)
    s_v1 = ct.shop_template()
    job = store.create(s_v1, data={"job_no": "SH-10", "client": "Al-Noor"}, loc=[46.7, 24.7])
    check(job["s"] == "shop@1" and job["title"] == "SH-10" and os.path.isfile(os.path.join(folder, "jobs", job["id"], "job.json")),
          "JobStore.create writes jobs/<jobId>/job.json with title from title question")

    # Mutate template to rev 2 and save; the existing job must keep its frozen shop@1 snapshot
    s_v2 = copy.deepcopy(s_v1)
    s_v2["rev"] = 2
    s_v2["title"] = "Shop survey v2"
    s_v2["nodes"].append({"id": "back_door", "label": "Back door", "req": True, "photos": [1, 2]})
    cd.save_office_schema(s_v2)

    store2 = cj.JobStore(folder)
    reloaded = store2.get(job["id"])
    check(reloaded["s"] == "shop@1" and reloaded["schema"]["rev"] == 1
          and not any(n["id"] == "back_door" for n in reloaded["schema"]["nodes"]),
          "job keeps its frozen schema snapshot after the template is edited")


# ---- test_guide_without_jobs_unchanged & test_guide_carries_cap -----------------------------------------
def test_guide_without_jobs_unchanged_and_carries_cap():
    folder = os.path.join(work, "photos_srv")
    port = free_port()
    TEXTS = {"title": "Biruni", "intro": "x", "start": "Start", "waiting": "w", "shoot": "Take",
             "note": "n", "sent": "s", "queued": "q", "connected": "c", "lost": "l", "denied": "d", "insecure": "i"}
    srv = fs.PhotoServer(folder, os.path.join(work, "cert"), {"en": TEXTS}, "en", [], port, ["127.0.0.1"])
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    def get_guide():
        c = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=15)
        c.request("GET", f"/{srv.token}/guide")
        raw = c.getresponse().read()
        c.close()
        return raw

    try:
        # 1. With no jobs, guide bytes are byte-identical to guide_bytes(v, items) and have no 'cap' key
        raw0 = get_guide()
        check(raw0 == fs.guide_bytes(0, [])[0] and b'"cap"' not in raw0,
              "initial guide with no jobs has no 'cap' key and is byte-identical")
        items = [{"k": "pt", "n": "P1", "c": [46.675, 24.713]}]
        srv.set_guide(items)
        raw1 = get_guide()
        check(raw1 == fs.guide_bytes(1, items)[0] and b'"cap"' not in raw1,
              "set_guide with no jobs stays byte-identical to guide_bytes (no 'cap' key)")

        # 2. When a job is created and published, guide carries 'cap' alongside guide items
        store = cj.JobStore(folder)
        dlg = cj.JobsDialog(store, server=srv)
        job = dlg.create_job(ct.building_violations_template(), data={"job_no": "BLD-1", "client": "Owner A"}, loc=[46.675, 24.713])
        check(job is not None, "JobsDialog.create_job created and published job")
        check(dlg.table.topLevelItem(0).text(2) == ct.building_violations_template()["title"],
              "jobs list hides built-in template ID and revision")
        raw2 = get_guide()
        g2 = json.loads(raw2.decode("utf-8"))
        check("cap" in g2 and g2["cap"]["jobs"][0]["id"] == job["id"]
              and "building_violations@1" in g2["cap"]["schemas"] and g2["items"][0]["n"] == "P1",
              "guide carries 'cap' with open job and schema while preserving guide items")

        # 3. Closing all jobs removes 'cap' so guide is byte-identical to guide_bytes again
        dlg._close_selected()
        raw3 = get_guide()
        check(raw3 == fs.guide_bytes(srv.guide_v, items)[0] and b'"cap"' not in raw3,
              "after closing all jobs, guide has no 'cap' key and is byte-identical again")
    finally:
        srv.stop()


# ---- test_cap_over_limit_refused_with_message -----------------------------------------------------------
def test_cap_over_limit_refused_with_message():
    folder = os.path.join(work, "photos_limit")
    store = cj.JobStore(folder)
    dlg = cj.JobsDialog(store)
    res = dlg.create_job(ct.building_template(), data={"job_no": "BLD-BIG", "client": "C"}, limit=200)
    check(res is None and bool(dlg.last_error) and "KB" in dlg.last_error,
          f"cap over limit is refused with a clear message: {dlg.last_error}")
    check(store.list_jobs(status="open") == [], "refused job is not left open")


# ---- test_preview_hooks_without_spawning ----------------------------------------------------------------
def test_preview_hooks_without_spawning():
    # Constructing dialogs offscreen (without show()) must NEVER spawn the shared preview host process
    prev_env = os.environ.get("BIRUNI_NO_PREVIEW")
    os.environ["BIRUNI_NO_PREVIEW"] = "1"
    try:
        fd_form = fmd.FormDialog([{"label": "Pole", "type": "text"}], preview="form")
        check(fd_form.preview is not None and fd_form.splitter is not None,
              "FormDialog(preview='form') builds QSplitter with PhonePreviewPanel")
        check(pp._shared is None or not pp._shared.alive(),
              "FormDialog construction does not spawn the preview host")

        calls = []
        orig_set_form = fd_form.preview.set_form

        def spy_set_form(form, kinds=(), **kw):
            calls.append([f["label"] for f in form])
            return orig_set_form(form, kinds, **kw)

        fd_form.preview.set_form = spy_set_form
        # itemChanged
        fd_form.table.item(0, 0).setText("Pole ID")
        check(bool(calls) and calls[-1] == ["Pole ID"], "FormDialog itemChanged calls panel.set_form")
        # add
        calls.clear()
        fd_form._add({"label": "Height", "type": "number"})
        check(bool(calls) and calls[-1] == ["Pole ID", "Height"], "FormDialog _add calls panel.set_form")
        # type combo change
        calls.clear()
        combo = fd_form.table.cellWidget(1, 1)
        combo.setCurrentIndex(combo.findData("integer"))
        check(bool(calls) and fd_form.preview.state["form"][1]["type"] == "integer",
              "FormDialog type combo change calls panel.set_form")
        # move
        calls.clear()
        fd_form.table.setCurrentCell(1, 0)
        fd_form._move(-1)
        check(bool(calls) and calls[-1] == ["Height", "Pole ID"], "FormDialog _move calls panel.set_form")
        # remove
        calls.clear()
        fd_form.table.setCurrentCell(0, 0)
        fd_form._remove()
        check(bool(calls) and calls[-1] == ["Pole ID"], "FormDialog _remove calls panel.set_form")

        fd_job = fmd.FormDialog([{"label": "Client", "type": "text"}], keep=False, title=True, preview=None)
        check(fd_job.preview is None and fd_job.preview_note is not None and bool(fd_job.preview_note.text()),
              "FormDialog(preview=None) shows an office note instead of PhonePreviewPanel")

        # the template editor: the same hooks, through the editor's preview panel
        te = ce.TemplateEditor(ct.shop_template(), None, tempfile.mkdtemp(), None)
        check(te.preview is None and (pp._shared is None or not pp._shared.alive()),
              "template editor construction does not create the preview or spawn the preview host")
        te.show()
        app.processEvents()
        check(te.preview is not None and te.preview.parent() is not None,
              "showing the template editor places a PhonePreviewPanel in its side pane")

        sc_calls, show_calls = [], []
        orig_set_schema = te.preview.set_schema
        orig_show_item = te.preview.show_item

        def spy_set_schema(s):
            res = orig_set_schema(s)
            sc_calls.append((s.get("title"), len(s.get("nodes") or ()), res))
            return res

        def spy_show_item(nid):
            show_calls.append(nid)
            return orig_show_item(nid)

        te.preview.set_schema = spy_set_schema
        te.preview.show_item = spy_show_item

        # title edit -> set_schema
        te.doc.set_title("Updated Shop")
        te.flush()
        check(bool(sc_calls) and sc_calls[-1][0] == "Updated Shop" and sc_calls[-1][2] is True,
              "template editor title edit calls panel.set_schema")
        # outline selection -> show_item
        show_calls.clear()
        ids = [n["id"] for n in te.doc.nodes]
        if len(ids) >= 2:
            te.select(ed.node_ref(ids[1]))
            check(bool(show_calls) and show_calls[-1] == ids[1], "selecting an item in the outline calls panel.show_item(id)")
        # property edit -> set_schema
        sc_calls.clear()
        te.doc.set_node(ids[0], "label", "Renamed Hall")
        te.flush()
        check(bool(sc_calls) and sc_calls[-1][2] is True, "template editor property edit calls panel.set_schema")
        # add / move / remove -> set_schema
        sc_calls.clear()
        new_id = te.doc.add_node(parent="")
        te.flush()
        n_after_add = sc_calls[-1][1] if sc_calls else 0
        check(bool(sc_calls) and sc_calls[-1][2] is True, "template editor add item calls panel.set_schema")
        sc_calls.clear()
        te.doc.move_node(new_id, "", 0)
        te.flush()
        check(bool(sc_calls) and sc_calls[-1][2] is True, "template editor move item calls panel.set_schema")
        sc_calls.clear()
        te.doc.remove(ed.node_ref(new_id))
        te.flush()
        check(bool(sc_calls) and sc_calls[-1][1] == n_after_add - 1, "template editor remove item calls panel.set_schema")

        # invalid draft -> keeps the last schema in the panel state and says why
        last_cap = te.preview.state.get("cap")
        te.doc.set_node(ids[0], "label", "")
        te.flush()
        check(bool(te.preview_note.text()) and te.preview.state.get("cap") is last_cap,
              "template editor invalid draft keeps the last preview state and says why")
        te._ask_unsaved = lambda: "discard"
        te.close()
    finally:
        if prev_env is None:
            os.environ.pop("BIRUNI_NO_PREVIEW", None)
        else:
            os.environ["BIRUNI_NO_PREVIEW"] = prev_env


# ---- the Templates tab of the jobs window ---------------------------------------------------------------
def test_templates_tab():
    folder = os.path.join(work, "photos_tab")
    store = cj.JobStore(folder)
    dlg = cj.JobsDialog(store)
    bv = ct.building_violations_template()
    tpl = {"id": bv["id"], "rev": bv["rev"], "title": bv["title"], "builtin": True}
    for n in (1, 2):
        dlg.create_job(bv, data={"job_no": f"BV-{n}", "client": "C"}, tpl=tpl)
    old = ct.shop_template()  # a template that is no longer shipped: its jobs keep their frozen copy
    j_old = dlg.create_job(old, data={"job_no": "SH-1", "client": "C"})
    j_named = dlg.create_job(old, data={"job_no": "SH-2", "client": "C"},
                             tpl={"id": "shop", "rev": 1, "title": "Shop survey (2025)", "builtin": False})
    check(dlg.tpl_page is None, "the templates page is built only when the tab is opened")
    dlg._show_templates()
    g = dlg.gallery
    check(g.mode == "manage" and dlg.pages.currentWidget() is g and dlg.tab_templates.isChecked(),
          "the Templates tab shows the manage gallery")
    check({"street_lights", "building_violations"} <= set(g.card_ids()) and "outlet_census" not in g.card_ids(),
          "the gallery lists the two built-ins and not the removed ones")
    check(dlg.jobs_using("building_violations") == 2 and dlg.jobs_using("shop") == 2 and dlg.jobs_using("nope") == 0,
          "jobs_using counts the jobs made from a template id (by their template note, or their frozen copy)")

    # labels: the name the office gave, else the frozen copy's title: never «title (id@rev)»
    labels = {jid: dlg._rows[jid]["template"] for jid in dlg._rows}
    check(labels[j_old["id"]] == old["title"] and labels[j_named["id"]] == "Shop survey (2025)"
          and all("@" not in v and "(" not in v.replace("Shop survey (2025)", "") for v in labels.values()),
          f"a job of a removed built-in is labelled by its title ({sorted(labels.values())})")

    # the card actions reach the editor with the right arguments
    calls = []
    orig = ce.edit_template
    ce.edit_template = lambda sid=None, settings_dir=None, parent=None, jobs_using=None: calls.append((sid, jobs_using, parent is dlg))
    try:
        g.editRequested.emit("building_violations")
        check(calls[-1] == ("building_violations", 2, True), f"editRequested opens the editor with the job count ({calls[-1]})")
        g.newRequested.emit()
        check(calls[-1] == (None, None, True), f"newRequested opens a blank template ({calls[-1]})")

        # "customise a copy" of a built-in never edits it in place
        builtin_before = lib.entry("street_lights")
        made = []

        def real(sid=None, settings_dir=None, parent=None, jobs_using=None):
            e = ce.TemplateEditor.for_template(sid, settings_dir, parent, jobs_using) if sid else ce.TemplateEditor.new_template(settings_dir, parent)
            e.doc.set_title("Street lights, our version")
            made.append((e, e.save(close=False)))
            return e.doc.id

        ce.edit_template = real
        refreshes = []
        dlg.refresh = lambda: refreshes.append(1)
        g.editRequested.emit("street_lights")
        new_id = made[-1][0].doc.id
        after = lib.entry("street_lights")
        check(made[-1][1] and new_id != "street_lights" and after["source"] == "builtin" and after["schema"] == builtin_before["schema"],
              f"customising a built-in saves a copy ({new_id}) and leaves the built-in as it was")
        check(new_id in g.section_ids()["mine"] and g.current() == new_id and refreshes,
              "the gallery shows the copy under My templates, selects it and the jobs home is refreshed")
        del dlg.refresh
        refreshes.clear()
        dlg.refresh = lambda: refreshes.append(1)
        g.libraryChanged.emit()
        check(refreshes, "a library change (import, duplicate, delete, restore) refreshes the jobs home")
        del dlg.refresh

        # "use in a new job" opens the wizard on that template
        used = []
        dlg._new_job = lambda template_id=None: used.append(template_id)
        g.useRequested.emit("street_lights")
        check(used == ["street_lights"], "use-in-a-new-job starts the wizard on that template")
    finally:
        ce.edit_template = orig


test_editor_roundtrip()
test_node_questions_use_form_dialog()
test_work_hours_are_ltr()
test_job_create_freezes_schema()
test_guide_without_jobs_unchanged_and_carries_cap()
test_cap_over_limit_refused_with_message()
test_preview_hooks_without_spawning()
test_templates_tab()

shutil.rmtree(work, ignore_errors=True)
print("ALL PASS" if not failures else f"{len(failures)} FAILED")
app.exitQgis()
sys.exit(1 if failures else 0)
