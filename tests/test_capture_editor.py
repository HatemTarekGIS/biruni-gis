r"""The template editor (capture_editor): copy of a built-in, saving as the next version with history, property edits
reaching the schema, the choices editor, drag and drop that always rebuilds from the document, the typing simulator,
the problems pane, capability gating of controls for features the phone does not support yet, the single live
preview, the unsaved-changes prompt, shortcuts, light and dark, Arabic.

Run:  engine\bin\python-qgis.bat tests\test_capture_editor.py
"""
import ast
import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["BIRUNI_NO_PREVIEW"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from qgis.PyQt.QtCore import QPoint, Qt  # noqa: E402
from qgis.PyQt.QtTest import QTest  # noqa: E402
from qgis.PyQt.QtWidgets import QAbstractButton, QLabel, QLineEdit, QWidget  # noqa: E402

from biruni import i18n  # noqa: E402
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_editdoc as ed  # noqa: E402
from biruni.field_photos import capture_editor as ce  # noqa: E402
from biruni.field_photos import capture_gallery as gal  # noqa: E402
from biruni.field_photos import capture_library as lib  # noqa: E402
from biruni.field_photos import capture_templates as ct  # noqa: E402
from biruni.field_photos import capture_ui as ui  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


i18n.init("en_US")
REAL_FEATURES = lib.phone_features


def features(*names):
    lib.phone_features = lambda: tuple(names)


def expected_refs(doc):
    out = [ce.JOB_REF] + [ed.q_ref("", q["name"]) for q in doc.job_questions]

    def go(nodes):
        for n in nodes:
            out.append(ed.node_ref(n["id"]))
            out.extend(ed.q_ref(n["id"], q["name"]) for q in n.get("q") or ())
            go(n.get("nodes") or ())
    go(doc.nodes)
    return out


def in_sync(e):
    return e.outline_refs() == expected_refs(e.doc)


def typed(widget, text):
    widget.setFocus()
    widget.selectAll()
    QTest.keyClicks(widget, text)


def schema(**extra):
    s = {"biruni_capture": 1, "id": "poles", "rev": 1, "title": "Pole survey",
         "job": [{"name": "job_no", "label": "Job number", "type": "text", "req": True, "title": True}],
         "nodes": [{"id": "pole", "label": "Pole", "req": True, "photos": [2, 3],
                    "q": [{"name": "height", "label": "Height", "type": "number", "req": True, "min": 3, "max": 30},
                          {"name": "material", "label": "Kind", "type": "choice", "req": True, "choices": ["Steel", "Concrete"]},
                          {"name": "remarks", "label": "Note", "type": "text",
                           "if": {"mode": "all", "c": [{"q": "material", "op": "eq", "v": "Steel"}]}}]},
                   {"id": "cabinet", "label": "Cabinet", "req": False, "photos": [0, 2]}]}
    s.update(extra)
    return cap.clean_schema(s)


built = ct.builtin_templates()
B = built[0]
sd = tempfile.mkdtemp()

# ---- a copy of a built-in is not written until saved ---------------------------------------------------------------
e = ce.TemplateEditor.for_template(B["id"], sd)
e.show()
app.processEvents()
saved = []
e.saved.connect(saved.append)
check(e.doc.id != B["id"] and e.doc.meta.get("base") == f"{B['id']}@{B['rev']}" and e.is_new and e.doc.rev == 1,
      f"a built-in opens as a copy with a new id and a base ({e.doc.id})")
check(lib.entry(e.doc.id, sd) is None and not os.path.isdir(lib.library_folder(sd)), "nothing is written before saving")
check(e.title_edit.text().endswith("(copy)") and e.save_btn.text() == "Save as version 1" and e.save_btn.isEnabled(), "a new copy can be saved as version 1")
check(not e.dirty_chip.isVisible() and e.state_chip.text() == "New template", "a fresh copy is not 'unsaved changes'")
orig = lib.entry(B["id"], sd)
check(orig["source"] == "builtin", "the built-in itself is untouched")
check(e.save(close=False), "save succeeds")
cur = lib.entry(e.doc.id, sd)
check(cur and cur["rev"] == 1 and cur["meta"].get("base") == f"{B['id']}@{B['rev']}" and saved == [e.doc.id], "version 1 is in the library with its base, and `saved` fired")
check([h["rev"] for h in lib.history(e.doc.id, sd)] == [1], "saving wrote the history")
check(not e.is_new and e.state_chip.text() == "Custom v1" and e.save_btn.text() == "Save as version 2" and not e.save_btn.isEnabled(),
      "after saving: the next save is version 2 and nothing is pending")
e.select(ed.node_ref(e.doc.nodes[0]["id"]))
typed(e.n_label, "Renamed item")
check(e.doc.nodes[0]["label"] == "Renamed item" and e.dirty_chip.isVisible() and e.save_btn.isEnabled(), "an edit is pending")
e.doc.set_meta("note", "Renamed the first item")
check(e.save(close=False), "second save")
cur = lib.entry(e.doc.id, sd)
check(cur["rev"] == 2 and [h["rev"] for h in lib.history(e.doc.id, sd)] == [2, 1] and cur["meta"].get("note") == "Renamed the first item",
      "saving bumps the revision and keeps both versions with the note")
check(e.doc.meta.get("note") is None and e.save_btn.text() == "Save as version 3", "the version note is cleared for the next version")
check(cur["schema"]["nodes"][0]["label"] == "Renamed item", "the saved schema has the edit")
rev_before = lib.entry(e.doc.id, sd)["rev"]
e.doc.set_node(e.doc.nodes[0]["id"], "label", "")
e.flush()
check(e.save(close=False) is False and lib.entry(e.doc.id, sd)["rev"] == rev_before and e.tabs.currentIndex() == 2,
      "a draft with an error is not saved; the problems tab opens")
check(e.problems.count() >= 1 and "no name" in e.problems.item(0).text(), "the error is listed in plain words")
e.undo()
e.close()

# ---- load-then-save of every template through the editor --------------------------------------------------------------
fns = [getattr(ct, n) for n in sorted(dir(ct)) if n.endswith("_template") and not n.startswith("is_")]
bad = []
for s in [f() for f in fns] + built:
    ee = ce.TemplateEditor(s, None, tempfile.mkdtemp(), None)
    if ee.doc.to_schema() != s or ee.doc.dirty or not in_sync(ee):
        bad.append(s["id"])
check(not bad, f"every template opens in the editor unchanged and with a matching outline ({bad})")

# ---- the outline follows the document --------------------------------------------------------------------------------
d2 = tempfile.mkdtemp()
e = ce.TemplateEditor(schema(), None, d2, None)
e.resize(1280, 780)
e.show()
app.processEvents()
check(in_sync(e) and e.current_ref() == ce.JOB_REF, "the outline matches the document; the job data row is selected first")
check(e.row_texts(ed.node_ref("pole"))[0] == "Pole" and e.row_texts(ed.node_ref("pole"))[1].endswith("photos") and e.row_texts(ed.node_ref("pole"))[2] == "*",
      f"a row shows its name, photo range and required mark ({e.row_texts(ed.node_ref('pole'))})")
check(e.row_texts(ed.node_ref("cabinet"))[2] == "" and "optional" in e.row_texts(ed.node_ref("cabinet"))[1], "an optional item has no star")
check(e.tree.topLevelItem(0).flags() & Qt.ItemFlag.ItemIsDragEnabled == Qt.ItemFlag(0), "the job data row cannot be dragged")
check(ce.NEW_MIME in e.tree.mimeTypes(), "the outline accepts new items dragged from the palette")

# palette
e.select(ed.node_ref("pole"))
new = e.add("node:photo")
check(new and e.doc.nodes[1]["id"] == new[1] and in_sync(e) and e.current_ref() == new, "a palette click adds an item right after the selection and selects it")
check(e.pages.currentIndex() == 2, "the new item's properties are shown")
q = e.add("q:number")
check(q and q[1] == new[1] and e.doc.questions(new[1])[-1]["type"] == "number" and e.current_ref() == q, "a question goes into the selected item")
q2 = e.add("q:text")
check(e.doc.questions(new[1])[-1]["name"] == q2[2] and e.doc.index_of(q2) == 1, "a question goes right after the selected question")
e.select(ce.JOB_REF)
j = e.add("q:yesno")
check(j and j[1] == "" and e.doc.job_questions[-1]["type"] == "yesno", "with the job data selected a question joins the job data")
e.select(ed.TEMPLATE)
check(e.add("q:text") is None and "Select an item first" in e.status.text(), "a question with nothing selected is refused with a reason")
n2 = e.add("node:section")
check(n2 and e.doc.nodes[-1]["id"] == n2[1], "with nothing selected an item goes to the end")
e.select(n2)
e.shift(-1)
check(e.doc.nodes[-2]["id"] == n2[1] and in_sync(e) and e.current_ref() == n2, "move up keeps the selection")
e.shift(1)
check(e.doc.nodes[-1]["id"] == n2[1], "move down")
check(e.indent() and e.doc.parent_of(n2) != "" and in_sync(e), "indent moves into the item above")
check(e.outdent() and e.doc.parent_of(n2) == "" and in_sync(e), "outdent moves back out")
dup = e.duplicate()
check(dup and e.doc.has_node(dup[1]) and e.current_ref() == dup and in_sync(e), "duplicate selects the copy")
check(e.remove_selected() and not e.doc.has_node(dup[1]) and in_sync(e) and e.current_ref() == n2, "remove selects the neighbour")
check(e.undo() and e.doc.has_node(dup[1]) and in_sync(e), "undo brings the removed item back and the outline follows")
check(e.redo() and not e.doc.has_node(dup[1]) and in_sync(e), "redo removes it again")
check(not e.redo_btn.isEnabled() and e.undo_btn.isEnabled(), "the undo and redo buttons follow the history")

# ---- drag and drop always rebuilds from the document -------------------------------------------------------------
d3 = tempfile.mkdtemp()
e = ce.TemplateEditor(schema(), None, d3, None)
e.show()
ids = lambda: [n["id"] for n in e.doc.nodes]  # noqa: E731
snap = e.doc.to_raw()
check(e.apply_drop(("move", ed.node_ref("cabinet")), ed.node_ref("pole"), "above") and ids() == ["cabinet", "pole"] and in_sync(e), "drop above a row")
check(e.apply_drop(("move", ed.node_ref("cabinet")), ed.node_ref("pole"), "below") and ids() == ["pole", "cabinet"] and in_sync(e), "drop below a row")
check(e.apply_drop(("move", ed.node_ref("cabinet")), ed.node_ref("pole"), "on") and e.doc.parent_of(ed.node_ref("cabinet")) == "pole" and in_sync(e),
      "drop on a row makes it a child")
check(e.apply_drop(("move", ed.node_ref("cabinet")), None, "viewport") and ids() == ["pole", "cabinet"] and in_sync(e), "drop on empty space moves to the top level end")
check(e.apply_drop(("move", ed.node_ref("cabinet")), ed.q_ref("pole", "height"), "below") and e.doc.parent_of(ed.node_ref("cabinet")) == "pole",
      "drop beside a question puts the item inside that question's item")
check(e.apply_drop(("move", ed.node_ref("cabinet")), ce.JOB_REF, "above") and ids()[0] == "cabinet" and in_sync(e), "an item dropped on the job data row goes to the front")
check(e.apply_drop(("new", "node:photo"), ed.node_ref("pole"), "below") and len(ids()) == 3 and in_sync(e), "a new item dropped from the palette")
check(e.apply_drop(("new", "q:integer"), ed.node_ref("pole"), "on") and e.doc.questions("pole")[-1]["type"] == "integer" and in_sync(e),
      "a new question dropped on an item joins its questions")
check(e.apply_drop(("new", "q:date"), ed.q_ref("pole", "height"), "above") and e.doc.questions("pole")[0]["type"] == "date" and in_sync(e),
      "a new question dropped above a question lands before it")
check(e.apply_drop(("move", ed.q_ref("pole", "material")), ed.node_ref("cabinet"), "on") and any(q["name"] == "material" for q in e.doc.questions("cabinet")) and in_sync(e),
      "a question dropped on another item moves there")
check(e.apply_drop(("move", ed.q_ref("cabinet", "material")), ce.JOB_REF, "on") and any(q["name"] == "material" for q in e.doc.job_questions) and in_sync(e),
      "a question dropped on the job data joins it")
keep = e.doc.to_raw()
check(e.apply_drop(("move", ed.q_ref("", "material")), None, "viewport") is False and "inside an item" in e.status.text() and e.doc.to_raw() == keep and in_sync(e),
      "a question dropped outside any item is refused, with the reason, and nothing changes")
check(e.apply_drop(("move", ed.q_ref("", "material")), ed.node_ref("pole"), "above") is False and e.doc.to_raw() == keep, "a question beside a top-level item is refused")
check(e.apply_drop(("new", "q:text"), ed.TEMPLATE, "on") is False, "a question dropped on the template row is refused")
chain, parent = [], ""
d4 = ed.EditorDoc()
for _ in range(ed.MAX_DEPTH):
    parent = d4.add_node("section", parent=parent)
e4 = ce.TemplateEditor(d4.to_schema(), None, tempfile.mkdtemp(), None)
e4.show()
deepest = d4.node_ids()[-1]
keep = e4.doc.to_raw()
check(e4.apply_drop(("new", "node:section"), ed.node_ref(deepest), "on") is False and "levels" in e4.status.text() and e4.doc.to_raw() == keep,
      "a drop below the depth limit is refused with a reason")
check(e4.apply_drop(("move", ed.node_ref(d4.node_ids()[0])), ed.node_ref(deepest), "on") is False, "moving an item into its own contents is refused")
# the signal path used by a real drop
e.tree.dropRequested.emit(("move", ed.node_ref("cabinet")), ed.node_ref("pole"), "below")
check(ids().index("cabinet") == ids().index("pole") + 1 and in_sync(e), "the outline's dropRequested signal reaches the editor")
check(e.doc.undo() and in_sync(e), "a drop can be undone")

# ---- property edits reach the schema ---------------------------------------------------------------------------------
d5 = tempfile.mkdtemp()
e = ce.TemplateEditor(schema(), None, d5, None)
e.resize(1280, 780)
e.show()
e.select(ed.node_ref("pole"))
check(e.pages.currentIndex() == 2 and e.n_label.text() == "Pole" and e.n_req.isChecked() and (e.n_pmin.value(), e.n_pmax.value()) == (2, 3), "the item's properties are shown")
typed(e.n_label, "Lamp pole")
e.doc.break_coalesce()
check(e.doc.node("pole")["label"] == "Lamp pole" and e.row_texts(ed.node_ref("pole"))[0] == "Lamp pole", "typing a name edits the item and its row")
e.n_req.setChecked(False)
check(e.doc.node("pole")["req"] is False and e.row_texts(ed.node_ref("pole"))[2] == "", "the required box edits the item")
e.n_pmax.setValue(5)
e.n_pmin.setValue(4)
check(e.doc.node("pole")["photos"] == [4, 5] and "4 to 5 photos" in e.row_texts(ed.node_ref("pole"))[1], "the photo spin boxes edit the item")
e.n_pmin.setValue(9)
check(e.doc.node("pole")["photos"] == [5, 5] and e.n_pmin.value() == 5, "a minimum above the maximum is pulled back, on screen too")
e.n_pmax.setValue(0)
check("photos" not in e.doc.node("pole"), "a maximum of 0 removes the photos")
e.n_pmax.setValue(3)
e.n_pmin.setValue(1)
e.n_repeat.setChecked(True)
check(e.doc.node("pole")["repeat"] == {"min": 1, "max": 10} and not e.n_rmin.isHidden(), "the repeating box turns repetition on and shows its range")
e.n_rmax.setValue(40)
check(e.doc.node("pole")["repeat"]["max"] == 40, "the repeat range edits the item")
e.n_repeat.setChecked(False)
check("repeat" not in e.doc.node("pole"), "turning repetition off removes it")
e.n_adv.set_open(True)
e.n_gps.mode.setCurrentIndex(e.n_gps.mode.findData("auto"))
e.n_gps.n.setValue(8)
check(e.doc.node("pole")["gps"] == {"avg": "auto", "n": 8}, "the advanced GPS box edits the item")
check(e.n_id.text().replace("⁦", "").replace("⁩", "") == "pole", "the item id is shown under Advanced")
e.select(ed.q_ref("pole", "height"))
check(e.pages.currentIndex() == 3 and e.q_label.text() == "Height" and e.q_type.currentData() == "number" and e.q_min.text() == "3" and e.q_max.text() == "30",
      "the question's properties are shown")
typed(e.q_label, "Pole height")
e.doc.break_coalesce()
check(e.doc.question("pole", "height")["label"] == "Pole height" and e.row_texts(ed.q_ref("pole", "height"))[0] == "Pole height", "typing edits the question and its row")
typed(e.q_min, "2.5")
typed(e.q_max, "40")
q = e.doc.question("pole", "height")
check(q["min"] == 2.5 and q["max"] == 40, "the allowed range edits the question")
e.q_max.setFocus()
e.q_max.selectAll()
QTest.keyClick(e.q_max, Qt.Key.Key_Backspace)
check(e.doc.question("pole", "height").get("max") is None, "an empty maximum clears it")
e.q_req.setChecked(False)
check(e.doc.question("pole", "height")["req"] is False, "the required box edits the question")
e.q_type.setCurrentIndex(e.q_type.findData("integer"))
check(e.doc.question("pole", "height")["type"] == "integer" and e.row_texts(ed.q_ref("pole", "height"))[1].startswith("Whole number"), "changing the type updates the row")
check(not e.q_choices.isVisibleTo(e) and e.q_min.isVisibleTo(e), "a whole-number question shows a range, not choices")
e.select(ed.q_ref("pole", "material"))
check(e.q_choices.isVisibleTo(e) and e.q_choices.choices() == ["Steel", "Concrete"] and not e.q_min.isVisibleTo(e), "a choice question shows its choices")
e.q_choices.add_choice("Wood")
check(e.doc.question("pole", "material")["choices"] == ["Steel", "Concrete", "Wood"], "the choices editor adds a choice")
e.q_choices.paste_many("Alloy\nSteel\n\nGlass")
check(e.doc.question("pole", "material")["choices"] == ["Steel", "Concrete", "Wood", "Alloy", "Glass"], "pasting lines adds the new ones, skipping duplicates and blanks")
e.q_choices.list.setCurrentRow(4)
e.q_choices.shift(-1)
check(e.doc.question("pole", "material")["choices"][3] == "Glass", "a choice moves up")
e.q_choices.list.setCurrentRow(3)
e.q_choices.remove_choice()
check(e.doc.question("pole", "material")["choices"] == ["Steel", "Concrete", "Wood", "Alloy"], "a choice is removed")
e.q_choices.list.item(0).setText("Metal")
check(e.doc.question("pole", "material")["choices"][0] == "Metal", "renaming a choice edits the question")
e.q_choices.set_choices(["a", "a"])
check("same" in e.q_choices.warn.text() and not e.q_choices.warn.isHidden(), "duplicate choices are warned about")
e.q_choices.set_choices(["only"])
check("two" in e.q_choices.warn.text(), "a single choice is warned about")
e.q_choices.set_choices(["a, b", "c"])
check("comma" in e.q_choices.warn.text(), "a comma inside a choice is warned about")
check(e.doc.to_schema()["nodes"][0]["q"][1]["choices"][0] == "Metal", "the schema carries the edits")
e.select(ed.TEMPLATE)
check(e.pages.currentIndex() == 0, "no selection shows the template settings")
typed(e.t_desc, "For poles")
e.t_icon.setCurrentIndex(e.t_icon.findData("road"))
check(e.doc.meta["desc"] == "For poles" and e.doc.meta["icon"] == "road", "the template page edits the gallery data")
typed(e.title_edit, "Poles 2")
check(e.doc.title == "Poles 2" and e.doc.to_schema()["title"] == "Poles 2", "the title edits the template")

# typing is one undo step
e = ce.TemplateEditor(schema(), None, tempfile.mkdtemp(), None)
e.show()
e.select(ed.node_ref("pole"))
n_before = len(e.doc._undo)
typed(e.n_label, "Abcdef")
check(len(e.doc._undo) == n_before + 1, "typing a whole name is one undo step")
e.undo()
check(e.doc.node("pole")["label"] == "Pole" and e.n_label.text() == "Pole", "undo restores the name in the document and in the field")

# ---- capability gating ---------------------------------------------------------------------------------------------------
def visible_features(ed_):
    out = set()
    for feat, widgets in ed_.tier_b_widgets().items():
        if any(w.isVisibleTo(ed_) for w in widgets):
            out.add(feat)
    return out


features()
e = ce.TemplateEditor(schema(), None, tempfile.mkdtemp(), None)
e.resize(1280, 780)
e.show()
for adv in (e.t_adv, e.n_adv, e.q_adv):
    adv.set_open(True)
e.select(ed.q_ref("pole", "height"))
check(visible_features(e) == set(), f"no phone features: every Tier B control of a number question is hidden ({visible_features(e)})")
e.select(ed.q_ref("pole", "remarks"))
check(visible_features(e) == set(), "no phone features: a text question shows none either")
e.select(ed.node_ref("pole"))
check(visible_features(e) == set() and e.n_gps.isVisibleTo(e) and e.n_id.isVisibleTo(e), "no phone features: an item shows only its GPS rule and id")
e.select(ed.TEMPLATE)
check(visible_features(e) == set() and e.t_gps.isVisibleTo(e), "no phone features: the template page hides the pages switch")
for spec in ("q:time", "q:longtext", "q:info"):
    check(e.palette_buttons[spec].isHidden(), f"no phone features: the palette hides {spec}")
for spec in ("q:text", "q:number", "node:photo"):
    check(not e.palette_buttons[spec].isHidden(), f"the palette keeps {spec}")
e.select(ed.q_ref("pole", "remarks"))
check(e.q_type.findData("time") < 0 and e.q_type.findData("info") < 0 and e.q_type.findData("barcode") >= 0, "no phone features: the type list leaves out the new types")
check(e.q_def.isHidden() is True, "no phone features: a node question has no default control")
e.select(ed.q_ref("", "job_no"))
check(e.q_def.isVisibleTo(e), "a job-data question keeps its default control (the office wizard honours it)")
check(visible_features(e) == {"default"}, f"...and nothing else ({visible_features(e)})")

features("hint", "unit", "dec", "default", "cond", "len", "pat", "other", "node_hint", "shot", "pages", "new_types")
e.select(ed.q_ref("pole", "height"))
check(visible_features(e) == {"hint", "unit", "dec", "default", "cond"}, f"all features: a number question shows hint, unit, decimals, default, condition ({visible_features(e)})")
e.select(ed.q_ref("pole", "remarks"))
check(visible_features(e) == {"hint", "default", "len", "pat", "cond"}, f"all features: a text question ({visible_features(e)})")
e.select(ed.q_ref("pole", "material"))
check(visible_features(e) == {"hint", "default", "other", "cond"}, f"all features: a choice question ({visible_features(e)})")
e.select(ed.node_ref("pole"))
check(visible_features(e) == {"node_hint", "shot", "cond"}, f"all features: an item ({visible_features(e)})")
e.select(ed.TEMPLATE)
check(visible_features(e) == {"pages"}, f"all features: the template page ({visible_features(e)})")
check(all(not e.palette_buttons[s].isHidden() for s in ("q:time", "q:longtext", "q:info")), "all features: the palette shows the new types")
e.select(ed.q_ref("pole", "remarks"))
check(e.q_type.findData("time") >= 0 and e.q_type.findData("longtext") >= 0, "all features: the type list offers them")
features("hint")
e.select(ed.q_ref("pole", "height"))
check(visible_features(e) == {"hint"}, f"one feature: only its control appears ({visible_features(e)})")
check(e.feature_visible("hint") and not e.feature_visible("cond"), "feature_visible reflects the declaration")

# Tier B edits reach the schema (when the controls are shown) and are kept when they are hidden
features("hint", "unit", "dec", "default", "cond", "len", "pat", "other", "node_hint", "shot", "pages", "new_types")
d6 = tempfile.mkdtemp()
e = ce.TemplateEditor(schema(), None, d6, None)
e.resize(1280, 780)
e.show()
for adv in (e.t_adv, e.n_adv, e.q_adv):
    adv.set_open(True)
e.select(ed.q_ref("pole", "height"))
typed(e.q_hint, "From the ground")
typed(e.q_unit, "m")
e.q_dec.setValue(1)
typed(e.q_def_text, "8")
q = e.doc.to_schema()["nodes"][0]["q"][0]
check(q["hint"] == "From the ground" and q["unit"] == "m" and q["dec"] == 1 and q["def"] == 8, f"hint, unit, decimals and default reach the schema ({q})")
e.select(ed.q_ref("pole", "remarks"))
e.q_lmin.setValue(2)
e.q_lmax.setValue(40)
e.q_pat.setCurrentIndex(e.q_pat.findData("digits"))
q = e.doc.to_schema()["nodes"][0]["q"][2]
check(q["len"] == [2, 40] and q["pat"] == "digits", "text length and pattern reach the schema")
check(e.q_cond.value() is not None and e.q_cond.value()["c"][0] == {"q": "material", "op": "eq", "v": "Steel"}, "an existing condition is shown")
e.q_cond.add_clause()
check(len(e.q_cond._rows) == 2, "a second clause can be added")
e.q_cond.mode.setCurrentIndex(e.q_cond.mode.findData("any"))
c = e.doc.question("pole", "remarks")["if"]
check(c["mode"] == "any" and c["c"][0]["q"] == "material", f"the condition box edits the question ({c})")
e.q_cond.set_value(None)
e.q_cond.add_clause({"q": "material", "op": "in", "v": ["Steel"]})
e.q_cond._rows[0]["val"].setText("Steel, Alloy")
check(e.doc.question("pole", "remarks")["if"]["c"][0] == {"q": "material", "op": "in", "v": ["Steel", "Alloy"]}, "an «is one of» clause takes a comma list")
e.q_cond._rows[0]["op"].setCurrentIndex(e.q_cond._rows[0]["op"].findData("set"))
check(e.doc.question("pole", "remarks")["if"]["c"][0] == {"q": "material", "op": "set"}, "«has an answer» needs no value")
e.select(ed.q_ref("pole", "material"))
e.q_other.setChecked(True)
check(e.doc.to_schema()["nodes"][0]["q"][1]["other"] is True, "the free-text choice switch reaches the schema")
e.select(ed.node_ref("pole"))
typed(e.n_hint, "Stand back")
e.n_bearing.setValue(90)
e.n_tol.setValue(20)
e.n_orient.setCurrentIndex(e.n_orient.findData("p"))
n = e.doc.to_schema()["nodes"][0]
check(n["hint"] == "Stand back" and n["shot"] == {"dir": [90, 20], "orient": "p"}, f"item instructions and photo direction reach the schema ({n.get('shot')})")
e.select(ed.TEMPLATE)
e.t_pages.setChecked(True)
check(e.doc.to_schema()["ui"] == {"pages": True}, "the pages switch reaches the schema")
e.select(ed.q_ref("pole", "height"))
e.q_type.setCurrentIndex(e.q_type.findData("time"))
check(e.doc.question("pole", "height")["type"] == "time", "a new question type can be chosen when the phone supports it")
features()
e.select(ed.q_ref("pole", "height"))
check(e.q_type.findData("time") >= 0 and e.doc.to_schema()["nodes"][0]["q"][0]["type"] == "time", "a template that already uses a new type keeps it and shows it, even when the phone does not")
check(any(p["code"] == "phone_gap" for p in e.doc.lint()), "a template using unsupported features is flagged")
e.flush()
check(any("does not support" in e.problems.item(i).text() for i in range(e.problems.count())), "the problems pane says which features the phone does not support yet")
lib.phone_features = REAL_FEATURES

# ---- the preview ----------------------------------------------------------------------------------------------------------
e = ce.TemplateEditor(schema(), None, tempfile.mkdtemp(), None)
e.resize(1280, 780)
e.show()
app.processEvents()
check(e.preview is not None and gal.preview_owner() is e and e.tabs.currentIndex() == 0, "opening the editor claims the live preview")
check(e.preview.state["mode"] == "cap" and "Pole survey" in json.dumps(e.preview.state["cap"], ensure_ascii=False), "the preview receives the schema")
e.select(ed.node_ref("pole"))
check(e.preview.state["node"] == "pole", "selecting an item shows its sheet in the preview")
e.select(ed.q_ref("pole", "height"))
check(e.preview.state["node"] == "pole", "selecting a question shows its item")
e.doc.set_node("pole", "label", "Totally new label")
e.flush()
check("Totally new label" in json.dumps(e.preview.state["cap"], ensure_ascii=False), "an edit reaches the preview")
last = json.dumps(e.preview.state["cap"], ensure_ascii=False)
e.doc.set_node("cabinet", "label", "")
e.flush()
check(json.dumps(e.preview.state["cap"], ensure_ascii=False) == last and "Fix the problems" in e.preview_note.text(),
      "an invalid draft keeps the last picture and says why")
e.doc.set_node("cabinet", "label", "Cabinet")
e.flush()
check(e.preview_note.text() == "", "the note goes when the draft is valid again")
e.dark_btn.setChecked(True)
check(e.preview.state["theme"] == "dark", "the dark button sets the preview theme")
check(e.preview.fallback and "turned off" in e.preview.line.text(), "BIRUNI_NO_PREVIEW=1 shows the fallback line")
g = gal.TemplateGallery("manage", settings_dir=tempfile.mkdtemp())
g.show()
g.select(g.card_ids()[0])
g.tabs.setCurrentIndex(1)
check(gal.preview_owner() is g and e.tabs.currentIndex() == 1, "the gallery taking the preview moves the editor off the preview tab")
e.tabs.setCurrentIndex(0)
check(gal.preview_owner() is e and g.tabs.currentIndex() == 0, "the editor taking it back moves the gallery off it")
e.tabs.setCurrentIndex(2)
check(gal.preview_owner() is None, "leaving the preview tab frees it")
e.tabs.setCurrentIndex(0)
e._ask_unsaved = lambda: "discard"
e.close()
check(gal.preview_owner() is None, "closing the editor frees the preview")

# ---- the simulator -----------------------------------------------------------------------------------------------------
e = ce.TemplateEditor(schema(), None, tempfile.mkdtemp(), None)
e.show()
e.select(ed.node_ref("pole"))
e.tabs.setCurrentIndex(1)
sim = e.sim
check(set(sim.inputs) == {"height", "material", "remarks"} and sim.photos is not None, "the simulator lists the item's questions and a photo counter")
r = sim.evaluate()
check(not r["complete"] and r["rows"]["height"] == "empty" and r["rows"]["remarks"] == "hidden" and not sim.inputs["remarks"][0].isEnabled(),
      "empty required answers: not complete; a conditional question is hidden")
sim.set_answer("height", "50")
check(sim.last["rows"]["height"] == "rejected" and any("not accepted" in p for p in sim.last["problems"]), "an out-of-range number is rejected by the office rules")
sim.set_answer("height", "abc")
check(sim.last["rows"]["height"] == "rejected", "text in a number is rejected")
sim.set_answer("height", "12")
sim.set_answer("material", "Steel")
check(sim.last["rows"]["height"] == "ok" and sim.last["rows"]["remarks"] == "empty" and sim.inputs["remarks"][0].isEnabled(), "a satisfied condition shows the question")
check(not sim.last["complete"] and any("photos" in p for p in sim.last["problems"]), "answers done but photos missing: not complete, and it says so")
sim.set_photos(2)
check(sim.last["complete"] and sim.result.text() == "Complete", "photos taken: complete")
sim.set_answer("material", "Concrete")
check(sim.last["rows"]["remarks"] == "hidden" and sim.last["complete"], "a hidden question is not required")
e.doc.set_question("pole", "remarks", "req", True)
e.flush()
sim.set_answer("material", "Steel")
check(not sim.last["complete"], "a required question shown by a condition blocks completion")
sim.set_answer("remarks", "ok")
check(sim.last["complete"], "answering it completes the item")
check(sim.values[("pole", "height")] == "12" or sim.inputs["height"][0].text() == "12", "typed answers survive a rebuild")
e.select(ed.node_ref("cabinet"))
check(sim.photos is not None and not sim.inputs, "an optional item with only photos can be tried")
sim.set_photos(0)
check(sim.last["complete"], "an optional item is complete with no photos")
e.select(ce.JOB_REF)
check(set(sim.inputs) == {"job_no"} and sim.photos is None, "the job data row simulates the job questions")
sim.set_answer("job_no", "J-1")
check(sim.last["complete"], "the job data completes once required answers are in")
e.select(ed.TEMPLATE)
check(sim.result.isHidden() and "Select an item" in sim.note.text(), "nothing to try for the template row")

# patterns and lengths are flagged for review
features("len", "pat")
s7 = schema()
s7["nodes"][0]["q"][2] = {"name": "remarks", "label": "Phone", "type": "text", "pat": "phone_eg", "len": [5, 12]}
e = ce.TemplateEditor(s7, None, tempfile.mkdtemp(), None)
e.show()
e.select(ed.node_ref("pole"))
e.sim.set_answer("remarks", "123")
check(e.sim.last["rows"]["remarks"] == "review", "a text that does not match its pattern is accepted but flagged for review")
e.sim.set_answer("remarks", "01012345678")
check(e.sim.last["rows"]["remarks"] == "ok", "a matching text is fine")
lib.phone_features = REAL_FEATURES

# ---- problems pane -----------------------------------------------------------------------------------------------------
features("cond")
e = ce.TemplateEditor(schema(), None, tempfile.mkdtemp(), None)
e.show()
e.flush()
check(e.problems.count() == 0 and e.problem_chip.text() == "No problems" and e.tabs.tabText(2) == "Problems", "a clean template has no problems")
e.doc.set_question("pole", "material", "choices", ["only"])
e.doc.add_question("pole", "text", label="Note")
e.flush()
msgs = [e.problems.item(i).text() for i in range(e.problems.count())]
# three: the choice the condition on the second question waits for is gone as well (L04-07)
check(len(msgs) == 3 and e.tabs.tabText(2) == "Problems (3)" and e.problem_chip.kind() == "warn", f"warnings are listed and counted ({msgs})")
e.problems.itemClicked.emit(e.problems.item(0))
check(e.current_ref() == e.problems.item(0).data(Qt.ItemDataRole.UserRole) and e.current_ref() != ce.JOB_REF, "clicking a problem selects the row it is about")
e.problems.itemClicked.emit(e.problems.item(1))
check(e.current_ref() == e.problems.item(1).data(Qt.ItemDataRole.UserRole), "...whichever problem it is")
e.doc.set_node("pole", "label", "")
e.flush()
check(e.problem_chip.kind() == "err" and e.problems.item(0).text() == "An item has no name", "an error comes first and turns the chip red")
e.problems.itemClicked.emit(e.problems.item(0))
check(e.current_ref() == ed.node_ref("pole"), "clicking the error selects the item")
e.problem_chip.mousePressEvent(None)
check(e.tabs.currentIndex() == 2, "the problems chip opens the problems tab")
check(e.size_label.text().startswith("Size: not counted"), "the size line waits for a valid template")
e.doc.set_node("pole", "label", "Pole")
e.flush()
check("of 48 KB" in e.size_label.text() and 0 < e.meter.value() < cap.MAX_SCHEMA_BYTES, f"the size meter counts bytes ({e.size_label.text()})")

# ---- unsaved changes and closing --------------------------------------------------------------------------------------
d8 = tempfile.mkdtemp()
lib.save_office_schema(schema(), d8)
e = ce.TemplateEditor.for_template("poles", d8)
e.show()
check(e.saved_rev == 1 and e.state_chip.text() == "Custom v1" and not e.dirty_chip.isVisible() and not e.save_btn.isEnabled() and e.save_btn.text() == "Save as version 2",
      "an office template opens as it is: version 1, nothing pending")
e.reject()
check(not e.isVisible(), "closing a clean editor needs no question")
e = ce.TemplateEditor.for_template("poles", d8)
e.show()
asked = []
e._ask_unsaved = lambda: asked.append(1) or "cancel"
e.doc.set_node("pole", "label", "Edited")
e.reject()
check(asked and e.isVisible() and e.doc.dirty, "closing with changes asks, and «keep editing» stays")
e._ask_unsaved = lambda: "discard"
e.reject()
check(not e.isVisible() and lib.entry("poles", d8)["schema"]["nodes"][0]["label"] == "Pole" and lib.entry("poles", d8)["rev"] == 1, "«discard» closes without writing")
e = ce.TemplateEditor.for_template("poles", d8)
e.show()
e.doc.set_node("pole", "label", "Edited again")
e._ask_unsaved = lambda: "save"
e.reject()
check(not e.isVisible() and lib.entry("poles", d8)["rev"] == 2 and lib.entry("poles", d8)["schema"]["nodes"][0]["label"] == "Edited again",
      "«save» writes version 2 and closes")
e = ce.TemplateEditor.for_template("poles", d8)
e.show()
out = []
e.saved.connect(out.append)
e.doc.set_node("pole", "label", "Third")
e.save_btn.click()
check(out == ["poles"] and not e.isVisible() and lib.entry("poles", d8)["rev"] == 3, "the save button saves and closes")
e = ce.TemplateEditor.for_template("poles", d8)
e.show()
e.doc.set_node("pole", "label", "Fourth")
e._ask_unsaved = lambda: "save"
e.close()
check(lib.entry("poles", d8)["rev"] == 4, "the window's close button asks too")
# history from the editor
e._after_restore(None)
lib.restore("poles", 1, d8)
e._after_restore(None)
check(e.doc.node("pole")["label"] == "Pole" and e.saved_rev == 5 and not e.doc.dirty and in_sync(e), "restoring a version in the history loads it into the editor")
e2 = ce.TemplateEditor.new_template(d8)
warn = []
e2._warn_box = warn.append
check(e2.show_history() is None and warn, "a new template has no history to show")
path = os.path.join(tempfile.mkdtemp(), "x.json")
check(e.export_draft(path) == path and json.load(open(path, encoding="utf-8"))["id"] == "poles", "the draft can be exported")
back = lib.import_template(path, tempfile.mkdtemp())
check(back["id"] == "poles", "an exported draft imports again")
check(callable(ce.edit_template), "edit_template exists for the shell")

# ---- a new blank template ---------------------------------------------------------------------------------------------
e = ce.TemplateEditor.new_template(tempfile.mkdtemp())
e.show()
check(e.is_new and e.doc.to_schema()["nodes"][0]["id"] == "photo" and e.save_btn.text() == "Save as version 1", "a new template starts with one photo item")
typed(e.title_edit, "Brand new")
check(e.save(close=False) and lib.entry(e.doc.id, e.settings_dir)["title"] == "Brand new", "a new template can be saved")

# ---- shortcuts ------------------------------------------------------------------------------------------------------------
e = ce.TemplateEditor(schema(), None, tempfile.mkdtemp(), None)
e.resize(1280, 780)
e.show()
e.activateWindow()
app.processEvents()
e.select(ed.node_ref("cabinet"))
e.tree.setFocus()
QTest.keyClick(e.tree, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
check(len(e.doc.nodes) == 3, "Ctrl+D duplicates the selection")
QTest.keyClick(e.tree, Qt.Key.Key_Delete)
check(len(e.doc.nodes) == 2, "Del removes the selection")
QTest.keyClick(e, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
check(len(e.doc.nodes) == 3, "Ctrl+Z undoes")
QTest.keyClick(e, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
check(len(e.doc.nodes) == 2, "Ctrl+Y redoes")
QTest.keyClick(e.tree, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
check(e.doc.nodes[0]["id"] == "cabinet" or e.doc.nodes[0]["id"] == "pole", "Alt+Up moves")
e.doc.set_title("Saved by shortcut")
QTest.keyClick(e, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
check(lib.entry(e.doc.id, e.settings_dir) is not None and e.isVisible(), "Ctrl+S saves and keeps the editor open")
check(e.save_btn.isDefault() is False, "the save button is not hijacked as default")

# ---- RTL, dark and no emoji ------------------------------------------------------------------------------------------------
i18n.init("ar")
e = ce.TemplateEditor(schema(), None, tempfile.mkdtemp(), None)
e.resize(1280, 780)
e.show()
app.processEvents()
pal = e.palette_buttons["q:text"].mapTo(e, QPoint(0, 0)).x()
tree_x = e.tree.mapTo(e, QPoint(0, 0)).x()
side_x = e.tabs.mapTo(e, QPoint(0, 0)).x()
check(e.layoutDirection() == Qt.LayoutDirection.RightToLeft and pal > tree_x > side_x, "Arabic: palette at the right, then outline, properties and the side pane")
i18n.init("en_US")


class DarkTheme:
    def is_dark(self):
        return True

    def tokens(self):
        from biruni.theme import TOKENS
        return TOKENS["dark"]


class Host(QWidget):
    def __init__(self):
        super().__init__()
        self.theme = DarkTheme()


host = Host()
e = ce.TemplateEditor(schema(), None, tempfile.mkdtemp(), None, parent=host)
check("20252b" in e.styleSheet().lower() and "14171b" in e.styleSheet().lower(), "dark theme tokens reach the editor")

texts = []
features("hint", "unit", "dec", "default", "cond", "len", "pat", "other", "node_hint", "shot", "pages", "new_types")
e = ce.TemplateEditor(schema(), None, tempfile.mkdtemp(), None)
e.show()
for ref in (ce.JOB_REF, ed.node_ref("pole"), ed.q_ref("pole", "material"), ed.TEMPLATE):
    e.select(ref)
    for w in [e] + e.findChildren(QWidget):
        if isinstance(w, (QLabel, QAbstractButton)):
            texts.append(w.text())
        if isinstance(w, QLineEdit):
            texts.append(w.placeholderText())
        texts += [w.toolTip(), w.accessibleName()]
for i in range(e.tree.topLevelItemCount()):
    texts.append(e.tree.topLevelItem(i).text(0))
for t in ("text", "number", "integer", "choice", "multi", "yesno", "date", "barcode", "time", "longtext", "info"):
    texts.append(ed.type_name(t))
bad = [t for t in texts if ui.find_pictographs(t)]
check(texts and not bad, f"no editor text holds an emoji or pictograph ({len(texts)} checked)")
src_bad = []
for fn in ("capture_editor.py", "capture_editdoc.py"):
    path = os.path.join(HERE, "..", "app", "plugins", "biruni", "field_photos", fn)
    for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and ui.find_pictographs(node.value):
            src_bad.append((fn, node.value[:40]))
check(not src_bad, f"no string of the editor modules holds an emoji ({src_bad})")
lib.phone_features = REAL_FEATURES
check(lib.phone_features() == REAL_FEATURES(), "the real capability check is restored")

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
