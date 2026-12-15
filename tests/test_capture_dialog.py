r"""Capture schema PC dialog, jobs store, and server guide carrier tests (Phase B).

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
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_dialog as cd  # noqa: E402
from biruni.field_photos import capture_jobs as cj  # noqa: E402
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


# ---- test_schema_dialog_roundtrip -----------------------------------------------------------------------
def test_schema_dialog_roundtrip():
    # every template function, not only the two that ship as built-ins
    for tpl in [f() for f in [
        ct.building_template, ct.villa_template, ct.vacant_land_template, ct.shop_template, ct.outlet_census_template,
        ct.asset_audit_template, ct.visit_proof_template, ct.work_order_template, ct.utility_inspect_template,
        ct.street_lights_template, ct.building_violations_template]]:
        dlg = cd.SchemaDialog(tpl)
        err, built = dlg._check()
        check(err is None and built == tpl, f"SchemaDialog roundtrip preserves {tpl['id']} template")
        if ct.is_builtin_template(tpl):  # a template that is no longer shipped has no entry in the picker
            check(dlg.tpl_combo.currentText() == tpl["title"],
                  f"built-in template picker hides internal ID for {tpl['id']}")

    # a schema-wide GPS rule has no control in the editor; saving must keep it, not drop it
    gps_tpl = dict(ct.shop_template(), gps={"avg": "req"})
    err, built = cd.SchemaDialog(gps_tpl)._check()
    check(err is None and built.get("gps") == {"avg": "req"}, f"the editor keeps a schema-wide gps rule ({built and built.get('gps')})")

    plain = cd.SchemaDialog(ct.shop_template())
    check(not plain.rep_min.isEnabled() and not plain.rep_max.isEnabled()
          and plain.rep_min.isHidden() and plain.rep_max.isHidden(),
          "non-repeating node hides disabled repeat counts")
    new_job = cj.NewJobDialog([ct.street_lights_template()], parent=plain)
    check(new_job.tpl_combo.currentText() == ct.street_lights_template()["title"],
          "new-job template picker hides built-in internal ID and revision")

    # Add a node, edit its properties in the side panel, save to office library
    dlg = cd.SchemaDialog(ct.shop_template())
    dlg.id_edit.setText("custom_shop")
    dlg.title_edit.setText("Custom shop survey")
    dlg._add_node(child=False)
    dlg.node_id_edit.setText("parking_lot")
    dlg.node_label_edit.setText("Parking lot")
    dlg.node_req_box.setChecked(False)
    dlg.repeat_box.setChecked(True)
    dlg.rep_min.setValue(0)
    dlg.rep_max.setValue(5)
    dlg.photos_box.setChecked(True)
    dlg.ph_min.setValue(1)
    dlg.ph_max.setValue(4)
    dlg._ok()
    check(dlg.schema["id"] == "custom_shop" and any(n["id"] == "parking_lot" for n in dlg.schema["nodes"]),
          "SchemaDialog edits and saves new node to office library")
    loaded = {s["id"]: s for s in cd.load_office_schemas()}
    check("custom_shop" in loaded and loaded["custom_shop"]["title"] == "Custom shop survey",
          "saved office schema is loaded from library folder")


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

    parent = cd.SchemaDialog(ct.shop_template())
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

        sd = cd.SchemaDialog(ct.shop_template())
        check(sd.preview is not None and sd.splitter is not None and sd.splitter.count() == 3,
              "SchemaDialog places PhonePreviewPanel in a third splitter pane")
        check(pp._shared is None or not pp._shared.alive(),
              "SchemaDialog construction does not spawn the preview host")

        sc_calls, show_calls = [], []
        orig_set_schema = sd.preview.set_schema
        orig_show_item = sd.preview.show_item

        def spy_set_schema(s):
            res = orig_set_schema(s)
            sc_calls.append((s.get("title"), len(s.get("nodes") or ()), res))
            return res

        def spy_show_item(nid):
            show_calls.append(nid)
            return orig_show_item(nid)

        sd.preview.set_schema = spy_set_schema
        sd.preview.show_item = spy_show_item

        # title edit -> set_schema
        sd.title_edit.setText("Updated Shop")
        check(bool(sc_calls) and sc_calls[-1][0] == "Updated Shop" and sc_calls[-1][2] is True,
              "SchemaDialog title edit calls panel.set_schema")
        # tree selection -> show_item
        show_calls.clear()
        if sd.tree.topLevelItemCount() >= 2:
            sd.tree.setCurrentItem(sd.tree.topLevelItem(1))
            d1 = sd.tree.topLevelItem(1).data(0, Qt.ItemDataRole.UserRole) or {}
            check(bool(show_calls) and show_calls[-1] == d1.get("id"),
                  "SchemaDialog tree.currentItemChanged calls panel.show_item(id)")
        # _apply_panel_to_item -> set_schema
        sc_calls.clear()
        sd.node_label_edit.setText("Renamed Hall")
        check(bool(sc_calls) and sc_calls[-1][2] is True,
              "SchemaDialog _apply_panel_to_item calls panel.set_schema")
        # _add_node / _move_node / _remove_node / _load_schema -> set_schema
        sc_calls.clear()
        sd._add_node(child=False)
        n_after_add = sc_calls[-1][1] if sc_calls else 0
        check(bool(sc_calls) and sc_calls[-1][2] is True, "SchemaDialog _add_node calls panel.set_schema")
        sc_calls.clear()
        sd._move_node(-1)
        check(bool(sc_calls) and sc_calls[-1][2] is True, "SchemaDialog _move_node calls panel.set_schema")
        sc_calls.clear()
        sd._remove_node()
        check(bool(sc_calls) and sc_calls[-1][1] == n_after_add - 1,
              "SchemaDialog _remove_node calls panel.set_schema")
        sc_calls.clear()
        sd._load_schema(ct.building_template())
        check(bool(sc_calls) and sc_calls[-1][2] is True, "SchemaDialog _load_schema calls panel.set_schema")

        # invalid draft -> keeps last schema in panel state and shows clean_schema error text
        last_cap = sd.preview.state.get("cap")
        sd.id_edit.setText("BAD ID !!")
        check(bool(sd.preview.error) and sd.preview_err.text() == sd.preview.error
              and sd.preview.state.get("cap") is last_cap,
              "SchemaDialog invalid draft keeps last preview state and shows clean_schema error")
    finally:
        if prev_env is None:
            os.environ.pop("BIRUNI_NO_PREVIEW", None)
        else:
            os.environ["BIRUNI_NO_PREVIEW"] = prev_env


test_schema_dialog_roundtrip()
test_node_questions_use_form_dialog()
test_work_hours_are_ltr()
test_job_create_freezes_schema()
test_guide_without_jobs_unchanged_and_carries_cap()
test_cap_over_limit_refused_with_message()
test_preview_hooks_without_spawning()

shutil.rmtree(work, ignore_errors=True)
print("ALL PASS" if not failures else f"{len(failures)} FAILED")
app.exitQgis()
sys.exit(1 if failures else 0)
