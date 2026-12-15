r"""The shipped capture templates: only street lights and building violations. Both must be valid and stable through
clean_schema in every UI language, fit the model limits, have a gallery entry (icon and a translated one-line
description), and be handed out as copies. Old jobs and office overrides of the removed ids must keep working.

Run:  engine\bin\python-qgis.bat tests\test_capture_templates_pack.py
"""
import copy
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
sys.path.insert(0, HERE)

from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from biruni import i18n  # noqa: E402
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_catalog as cc  # noqa: E402
from biruni.field_photos import capture_library as lib  # noqa: E402
from biruni.field_photos import capture_templates as ct  # noqa: E402

failures = []
ICONS = os.path.join(HERE, "..", "app", "plugins", "biruni", "resources", "icons")
LANGS = ("en_US", "ar", "es", "fa", "fr", "pt_BR", "tr")
IDS = ["street_lights", "building_violations"]


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def walk(nodes):
    for n in nodes or ():
        yield n
        yield from walk(n.get("nodes"))


def required_leaf(schema):
    """At least one required question (job header or node) or one required node with a minimum photo count."""
    if any(q.get("req") for q in schema.get("job") or ()):
        return True
    return any(any(q.get("req") for q in n.get("q") or ()) or (n.get("req", True) and (n.get("photos") or (0, 0))[0] > 0)
               for n in walk(schema.get("nodes")))


# ---- the list ------------------------------------------------------------------------------------------------------
i18n.init("en_US")
built = ct.builtin_templates()
check([t["id"] for t in built] == IDS, f"builtin_templates() is street lights then building violations ({[t['id'] for t in built]})")
check(ct.template_by_id("street_lights") == built[0] and ct.template_by_id("building_violations") == built[1],
      "template_by_id follows the shipped list")
check(ct.template_by_id("building") is None and ct.template_by_id("shop") is None, "a removed id is no longer a built-in")
check(ct.is_builtin_template(built[0]) and ct.is_builtin_template(built[1]), "is_builtin_template: the shipped two")
check(not ct.is_builtin_template(ct.building_template()), "is_builtin_template: a removed built-in is not one")
changed = copy.deepcopy(built[0])
changed["title"] += " (office)"
check(not ct.is_builtin_template(changed), "is_builtin_template: a changed copy is not unchanged")

# ---- both templates, all seven languages ------------------------------------------------------------------------
for code in LANGS:
    i18n.init(code)
    for t in ct.builtin_templates():
        tid = t["id"]
        check(cap.clean_schema(t) == t, f"{tid} is idempotent through clean_schema ({code})")
        check(cap.clean_schema(cap.clean_schema(t)) == cap.clean_schema(t), f"{tid} stays stable on a second pass ({code})")
        reps = [n["repeat"]["max"] for n in walk(t["nodes"]) if n.get("repeat")]
        check(reps and all(r <= cap.MAX_REPEAT for r in reps), f"{tid}: every repeat is at most MAX_REPEAT ({code}: {reps})")
        check(required_leaf(t), f"{tid}: at least one required leaf ({code})")
        check(sum(1 for _ in walk(t["nodes"])) <= cap.MAX_NODES,
              f"{tid}: within MAX_NODES ({code})")
        job = cap.new_job(t, data={"job_no": "T-1", "client": "C", "district": "D"}, job_id="JPACK0001")
        try:
            payload = cap.cap_payload([job])
            fits = payload is not None
        except ValueError:
            fits = False
        check(fits, f"{tid}: one job fits MAX_CAP ({code})")
i18n.init("en_US")

# ---- copies, cached per language -----------------------------------------------------------------------------------
a = ct.builtin_templates()
a[0]["title"] = "CHANGED"
a[0]["nodes"][0]["label"] = "CHANGED"
a[1]["job"].clear()
b = ct.builtin_templates()
check(b[0]["title"] != "CHANGED" and b[0]["nodes"][0]["label"] != "CHANGED" and b[1]["job"],
      "builtin_templates() returns copies: changing one does not touch the next call")
t1 = ct.template_by_id("street_lights")
t1["id"] = "x"
check(ct.template_by_id("street_lights") is not None, "template_by_id returns a copy as well")
i18n.init("ar")
ar1 = ct.builtin_templates()
i18n.init("en_US")
en1 = ct.builtin_templates()
check(ar1[0]["title"] != en1[0]["title"], "the cache is per UI language (Arabic and English titles differ)")
check(ct.builtin_templates() == en1, "the same language gives the same templates again")

# ---- the catalogue ------------------------------------------------------------------------------------------------
cat = cc.catalog()
check(sorted(cat) == sorted(IDS), f"catalog() has an entry for each built-in and nothing else ({sorted(cat)})")
check(cc.categories() == [], "categories() is empty: the gallery shows none")
for tid in IDS:
    e = cat[tid]
    check(os.path.isfile(os.path.join(ICONS, e["icon"] + ".svg")), f"{tid}: icon file {e['icon']}.svg exists")
    check(0 < len(e["desc"]) <= 200 and e["desc"].endswith("."), f"{tid}: one short sentence ({len(e['desc'])} chars)")
i18n.init("ar")
ar_cat = cc.catalog()
for tid in IDS:
    d = ar_cat[tid]["desc"]
    check(any("؀" <= c <= "ۿ" for c in d) and d != cat[tid]["desc"],
          f"{tid}: the description is translated into Arabic ({d[:40]})")
i18n.init("en_US")

# ---- the library picks the catalogue up; removed ids still load as office templates --------------------------------
sd = tempfile.mkdtemp()
ents = lib.entries(sd)
check([e["id"] for e in ents] == IDS and all(e["source"] == "builtin" for e in ents), "library entries: the two built-ins, nothing else")
check(all(e["meta"].get("icon") == cat[e["id"]]["icon"] and e["meta"].get("desc") == cat[e["id"]]["desc"] for e in ents),
      "library entries carry the icon and description from capture_catalog")
check([s["id"] for s in lib.load_office_schemas(sd)] == IDS, "load_office_schemas: only the two on a fresh library")
old = ct.villa_template()  # an office override of a removed built-in id
saved = lib.save_office_schema(old, sd)
ents = lib.entries(sd)
vill = next((e for e in ents if e["id"] == "villa"), None)
check(vill is not None and vill["source"] == "custom" and not vill["builtin"], "an office override of a removed id shows as an office template")
check([e["id"] for e in ents][:2] == IDS and [e["id"] for e in ents][2:] == ["villa"], "built-ins first, then the office template")
check("villa" in [s["id"] for s in lib.load_office_schemas(sd)], "load_office_schemas still returns the office template")
check(cap.clean_schema(vill["schema"]) == vill["schema"] and saved["id"] == "villa", "the office copy of a removed template is valid")
# an old job keeps its frozen schema
job = cap.new_job(ct.building_template(), data={"job_no": "B-1", "client": "C"}, job_id="JOLD00001")
check(cap.clean_schema(job["schema"])["id"] == "building" and not ct.is_builtin_template(job["schema"]),
      "an old job keeps its own frozen schema (not a built-in any more)")

# ---- report and workbook: revision, unit suffix, hidden questions ----------------------------------------------------
from biruni.field_photos import archive_xlsx as ax  # noqa: E402
from biruni.field_photos import capture_report as cr  # noqa: E402

rs = cap.clean_schema({
    "biruni_capture": 1, "id": "rep_unit", "rev": 3, "title": "Unit test",
    "job": [{"name": "job_no", "label": "Job number", "type": "text", "req": True, "title": True}],
    "nodes": [{"id": "a", "label": "Pole", "req": True, "photos": [0, 1],
               "q": [{"name": "ok", "label": "Works", "type": "yesno"},
                     {"name": "len", "label": "Length", "type": "number", "unit": "m"},
                     {"name": "why", "label": "Reason", "type": "text",
                      "if": {"c": [{"q": "ok", "op": "eq", "v": True}]}}]}]})
rjob = cap.new_job(rs, data={"job_no": "R-1"}, job_id="JREP00001")
rstate = cap.clean_state({"job": "JREP00001", "dev": "d1", "rev": 1, "t": 1,
                          "ans": {":a": {"ok": [False, 1], "len": [12.5, 1], "why": ["old answer", 1]}}}, rs)
model = cr.report_model(rjob, rstate, [])
item = next(i for i in model["items"] if i["id"] == "a")
check(model["template_rev"] == 3, "report model carries the template revision")
check(("Length", "12.5 m") in item["answers"], f"a number answer shows its unit ({item['answers']})")
check(all(lbl != "Reason" for lbl, _v in item["answers"]), "a question hidden by a condition is left out of the item")
check(item["hidden_answers"] == [("Reason", "old answer")], f"its answer is kept in the hidden-answers list ({item['hidden_answers']})")
check(model["stats"]["hidden_answer_rows"] and model["stats"]["hidden_answer_rows"][0]["value"] == "old answer",
      "the hidden answer is listed in the statistics (not lost)")
check(any(kind == "hidden_answers" for page in cr._build_stats_pages(model) for kind, _rows in page),
      "the statistics pages carry a hidden-answers table")
check("3" in cr._cover_template_text(dict(model, builtin_template=True, schema_ref="")),
      "the cover names the template revision")
pdf_path = os.path.join(tempfile.mkdtemp(), "job.pdf")
cr.write_report(pdf_path, model)
check(os.path.isfile(pdf_path) and os.path.getsize(pdf_path) > 1000, "the PDF report with a hidden-answers table is written")
wb_path = os.path.join(tempfile.mkdtemp(), "job.xlsx")
ax.write_job_xlsx(wb_path, rjob, model, [], rtl=False)
from openpyxl import load_workbook  # noqa: E402

wbk = load_workbook(wb_path)
items_ws = wbk[i18n.tr("Items")]
heads = [c.value for c in items_ws[1]]
check("Length (m)" in heads, f"the workbook header carries the unit ({heads})")
check(items_ws.cell(row=2, column=heads.index("Reason") + 1).value in (None, ""), "the hidden question's cell in the items sheet stays empty")
check(items_ws.cell(row=2, column=heads.index("Length (m)") + 1).value == 12.5, "the cell stays a number")
stats_ws = wbk[i18n.tr("Statistics")]
check(any(r[2] == "old answer" for r in stats_ws.iter_rows(values_only=True)), "the workbook lists the hidden answer")

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
