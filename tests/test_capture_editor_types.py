r"""Desktop editor for the new phone features (Task 06): barcode question type, GPS averaging per step,
templates that use them.

Run:  engine\bin\python-qgis.bat tests\test_capture_editor_types.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from qgis.PyQt.QtCore import Qt  # noqa: E402
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_dialog as cd  # noqa: E402
from biruni.field_photos import capture_templates as ct  # noqa: E402
from biruni.field_photos import form_dialog as fmd  # noqa: E402
from biruni.field_photos import server as fs  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


# ---- barcode type -------------------------------------------------------------------------------------------------
names = dict(fmd.type_names())
check("barcode" in names and names["barcode"] == "Barcode or QR code", f"the form designer offers the barcode type ({names.get('barcode')})")
check(set(names) <= set(fs.FIELD_TYPES) and set(names) <= set(cap.FIELD_TYPES), "every designer type is a type the server and capture accept")
form = fs.clean_form([{"label": "Meter", "type": "barcode"}])
check(form and form[0]["type"] == "barcode", f"server.clean_form keeps a barcode field ({form})")
dlg = fmd.FormDialog([{"label": "Meter", "type": "barcode"}])
rows = dlg.rows()
check(rows and rows[0].get("type") == "barcode", f"FormDialog shows and returns a barcode field ({rows})")
box = dlg.table.cellWidget(0, 1) if hasattr(dlg, "table") else None
check(box is None or box.findData("barcode") >= 0, "the type list in the designer row includes the barcode type")

# ---- templates ----------------------------------------------------------------------------------------------------
# every template function, not only the two that ship as built-ins
tpls = {t["id"]: t for t in [f() for f in [
        ct.building_template, ct.villa_template, ct.vacant_land_template, ct.shop_template, ct.outlet_census_template,
        ct.asset_audit_template, ct.visit_proof_template, ct.work_order_template, ct.utility_inspect_template,
        ct.street_lights_template, ct.building_violations_template]]}


def find_q(node_list, name):
    for n in node_list or ():
        for q in n.get("q") or ():
            if q.get("name") == name:
                return q
        r = find_q(n.get("nodes"), name)
        if r:
            return r
    return None


def all_q(t, name):
    for q in t.get("job") or ():
        if q.get("name") == name:
            return q
    return find_q(t.get("nodes"), name)


hits = {n: [tid for tid, t in tpls.items() if (all_q(t, n) or {}).get("type") == "barcode"] for n in ("asset_tag", "asset_code")}
check(hits["asset_tag"] and hits["asset_code"], f"the asset tag and asset code questions are barcode questions ({hits})")
land = tpls.get("vacant_land")
corners = next((n for n in (land or {}).get("nodes", []) if n.get("id") == "corners"), None)
check(corners is not None and corners.get("gps") == {"avg": "auto"}, f"land plot corners average automatically ({corners and corners.get('gps')})")
check(all(t == cap.clean_schema(t) for t in tpls.values()), "every built-in template is already clean (clean_schema keeps it unchanged)")

# ---- the step editor's GPS averaging combo ----------------------------------------------------------------------
sd = cd.SchemaDialog(land)
items = [sd.tree.topLevelItem(i) for i in range(sd.tree.topLevelItemCount())]
ci = next((it for it in items if (it.data(0, Qt.ItemDataRole.UserRole) or {}).get("id") == "corners"), None)
check(ci is not None, "the corners step is in the editor tree")
if ci is not None:
    sd.tree.setCurrentItem(ci)
    check(sd.gps_avg_combo.currentData() == "auto", f"selecting the corners step shows 'Automatic' ({sd.gps_avg_combo.currentData()})")
    ci.setData(0, Qt.ItemDataRole.UserRole, dict(ci.data(0, Qt.ItemDataRole.UserRole), gps={"avg": "auto", "n": 12}))
    sd._set_panel_item(ci)
    sd.gps_avg_combo.setCurrentIndex(sd.gps_avg_combo.findData("req"))
    g = (ci.data(0, Qt.ItemDataRole.UserRole) or {}).get("gps")
    check(g == {"avg": "req", "n": 12}, f"choosing 'Required' sets the mode and keeps the other settings ({g})")
    sd.gps_avg_combo.setCurrentIndex(sd.gps_avg_combo.findData(""))
    g = (ci.data(0, Qt.ItemDataRole.UserRole) or {}).get("gps")
    check(g == {"n": 12}, f"'Default' removes only the mode ({g})")
    ci.setData(0, Qt.ItemDataRole.UserRole, dict(ci.data(0, Qt.ItemDataRole.UserRole), gps={"avg": "off"}))
    sd._set_panel_item(ci)
    sd.gps_avg_combo.setCurrentIndex(0)
    check("gps" not in (ci.data(0, Qt.ItemDataRole.UserRole) or {}), "'Default' with nothing else drops the gps block")
    sd.gps_avg_combo.setCurrentIndex(sd.gps_avg_combo.findData("opt"))
    err, built = sd._check()
    bc = next((n for n in (built or {}).get("nodes", []) if n.get("id") == "corners"), {})
    check(err is None and bc.get("gps") == {"avg": "opt"}, f"the saved template carries the chosen mode ({err}, {bc.get('gps')})")
    other = next((it for it in items if it is not ci), None)
    if other is not None:
        sd.tree.setCurrentItem(other)
        want = ((other.data(0, Qt.ItemDataRole.UserRole) or {}).get("gps") or {}).get("avg") or ""
        check(sd.gps_avg_combo.currentData() == want, "moving to another step shows that step's own mode")

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
