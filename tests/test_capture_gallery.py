r"""The template gallery: two sections (ready templates, my templates), search with the shared folding, read-only
built-ins and «customise a copy», the card menu (use, edit, duplicate, export, history, delete), import (a template
file or a job file), the details pane with its single live preview, the version-history dialog, plain-language diffs.

Run:  engine\bin\python-qgis.bat tests\test_capture_gallery.py
"""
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


def simple(sid="my_tpl", rev=1, title="My template", extra_nodes=()):
    return cap.clean_schema({
        "biruni_capture": 1, "id": sid, "rev": rev, "title": title,
        "job": [{"name": "job_no", "label": "Job number", "type": "text", "req": True, "title": True}],
        "nodes": [{"id": "front", "label": "Front", "req": True, "photos": [1, 2]}] + list(extra_nodes)})


built = ct.builtin_templates()
check(len(built) >= 1, "there is at least one built-in template")
B = built[0]
sd = tempfile.mkdtemp()
lib.save_office_schema(simple("my_tpl", 1, "Lighting audit"), sd, meta={"desc": "Our own audit", "icon": "bulb", "tags": ["zebra"]})
lib.save_office_schema(simple("zz_other", 1, "Zeta survey"), sd, meta={"desc": "Another one"})
mod = dict(B, rev=B["rev"] + 1, title=B["title"] + " (office)")
lib.save_office_schema(mod, sd)

g = gal.TemplateGallery("manage", settings_dir=sd)
g.resize(1100, 700)
g.show()
app.processEvents()
sec = g.section_ids()
check(sec["ready"] == [t["id"] for t in built if t["id"] != B["id"]] and set(sec["mine"]) == {B["id"], "my_tpl", "zz_other"},
      f"two sections: the pristine built-ins, then office templates and office versions ({sec})")
check(g.card_ids() == [t["id"] for t in built] + ["my_tpl", "zz_other"], "card_ids are in library order")
check(g.ready.title.text() == "Built-in templates" and g.mine.title.text() == "My templates", "section titles")
chips = {c.entry["id"]: c.chip.text() for c in g._cards.values()}
check(chips["my_tpl"].startswith("Custom v") and chips[B["id"]] == "Built-in, edited", f"origin chips ({chips})")
from qgis.PyQt.QtWidgets import QPushButton  # noqa: E402

check(not [b for b in g.findChildren(QPushButton) if b.isCheckable()], "no category chips: only two sections and a search box")

# ---- empty "my templates" ---------------------------------------------------------------------------------------------
g0 = gal.TemplateGallery("manage", settings_dir=tempfile.mkdtemp())
g0.show()
check(g0.section_ids()["mine"] == [] and not g0.mine.hint.isHidden() and "appear here" in g0.mine.hint.text(),
      "no office templates yet: a hint says where they will appear")

# ---- search -------------------------------------------------------------------------------------------------------
g.search.setText("lighting")
g.search.commit()
check("my_tpl" in g.card_ids(), "search by title")
g.search.setText("another")
g.search.commit()
check(g.card_ids() == ["zz_other"], "search by description")
g.search.setText("ZEBRA")
g.search.commit()
check(g.card_ids() == ["my_tpl"], "search by tag, case-insensitive")
g.search.setText("zzzzzz")
g.search.commit()
check(g.card_ids() == [] and not g.empty.isHidden() and g.scroll.isHidden(), "no match shows the empty state")
g.search.setText("")
g.search.commit()
check(len(g.card_ids()) == len(built) + 2, "clearing the search brings the cards back")
arab = [{"id": "t_a", "rev": 1, "title": "قالب إنارة الشوارع", "schema": simple("t_a"), "meta": {"desc": "مصابيح وأعمدة", "icon": "bulb"},
         "source": "custom", "builtin": False, "path": "", "summary": {"nodes": 1, "questions": 0, "job_questions": 1, "photos_min": 1},
         "features": [], "updated": 0}]
ga = gal.TemplateGallery("pick", entries_fn=lambda: arab)
ga.search.setText("انارة")
ga.search.commit()
check(ga.card_ids() == ["t_a"], "search folds Arabic letters (إنارة is found by انارة)")
ga.search.setText("مصابيح")
ga.search.commit()
check(ga.card_ids() == ["t_a"], "search finds Arabic description words")

# ---- built-ins are read-only ----------------------------------------------------------------------------------------
pristine = [t["id"] for t in built if t["id"] != B["id"]]
pid = pristine[0] if pristine else None
if pid:
    texts = g._cards[pid].more.actionTexts()
    check("Delete" not in texts and "Restore the original built-in version" not in texts, f"a built-in has no delete ({texts})")
    check(texts[1] == "Customise a copy", "a built-in offers «Customise a copy»")
    check(g.delete_template(pid) is False and any(t["id"] == pid for t in lib.entries(sd)), "delete_template refuses a built-in")
texts = g._cards["my_tpl"].more.actionTexts()
check(texts[:2] == ["Use in a new job", "Edit"] and "Duplicate" in texts and "Export…" in texts and "Version history…" in texts and "Delete" in texts,
      f"an office template offers use, edit, duplicate, export, history, delete ({texts})")
check("Restore the original built-in version" in g._cards[B["id"]].more.actionTexts(), "an office version of a built-in offers to restore the shipped one")

# ---- signals ----------------------------------------------------------------------------------------------------------
used, edited, new_req, changed = [], [], [], []
g.useRequested.connect(used.append)
g.editRequested.connect(edited.append)
g.newRequested.connect(lambda: new_req.append(1))
g.libraryChanged.connect(lambda: changed.append(1))
g.select("my_tpl")
g.use_btn.click()
g.edit_btn.click()
check(used == ["my_tpl"] and edited == ["my_tpl"] and g.edit_btn.text() == "Edit", "the details buttons emit useRequested and editRequested")
if pid:
    g.select(pid)
    check(g.edit_btn.text() == "Customise a copy", "the details button of a built-in says «Customise a copy»")
    g.edit_btn.click()
    check(edited[-1] == pid, "«Customise a copy» emits editRequested with the built-in id")
g.new_btn.click()
check(new_req == [1], "the toolbar button emits newRequested")
QTest.keyClick(g._cards["my_tpl"], Qt.Key.Key_Return)
check(used[-1] == "my_tpl", "Enter on a card emits useRequested in manage mode")

# ---- currentChanged ---------------------------------------------------------------------------------------------------
seen = []
g.currentChanged.connect(seen.append)
g.select("zz_other")
g.select("zz_other")
g._cards["my_tpl"].clicked.emit()
g.select(None)
check(seen == ["zz_other", "my_tpl", ""], f"currentChanged fires once per change, with '' for none ({seen})")
g.select("my_tpl")
g.search.setText("zebra")
g.search.commit()
g.search.setText("another")
g.search.commit()
check(seen[-1] == "", "a selection hidden by the search reports ''")
g.search.setText("")
g.search.commit()
g.currentChanged.disconnect(seen.append)

# ---- the details pane -----------------------------------------------------------------------------------------------
g.select("my_tpl")
check(g.d_title.text() == "Lighting audit" and g.d_desc.text() == "Our own audit", "the details pane shows the title and description")
check(g.d_contents.topLevelItemCount() == 2 and g.d_contents.topLevelItem(0).childCount() == 1, "the contents outline: job data, then items")
check(g.d_contents.topLevelItem(1).text(1).endswith("photos") or "photos" in g.d_contents.topLevelItem(1).text(1), "the outline shows photo counts")
g.select(None)
check(not g.use_btn.isEnabled() and g.d_title.text() == "Select a template", "nothing selected: the pane asks for a selection")
g.select("my_tpl")
g.tabs.setCurrentIndex(1)
check(g._preview is not None and gal.preview_owner() is g, "the preview tab claims the single live preview")
check(g._preview.state["cap"] is not None and "Lighting audit" in json.dumps(g._preview.state["cap"], ensure_ascii=False),
      "the preview receives the selected template")
g.select("zz_other")
check("Zeta survey" in json.dumps(g._preview.state["cap"], ensure_ascii=False), "selecting another card updates the preview")


class Owner:
    def lose(self):
        self.lost = True


other = Owner()
gal.claim_preview(other, other.lose)
check(g.tabs.currentIndex() == 0 and getattr(other, "lost", False) is False and gal.preview_owner() is other,
      "another screen claiming the preview sends the gallery back to the contents tab")
g.tabs.setCurrentIndex(1)
check(getattr(other, "lost", False) and gal.preview_owner() is g, "the gallery taking it back tells the previous owner")
gal.release_preview(g)
check(gal.preview_owner() is None, "release_preview frees the slot")
g.tabs.setCurrentIndex(0)

# ---- duplicate, export, import, delete -------------------------------------------------------------------------------
warns = []
g._warn = warns.append
before = len(changed)
new_id = g.duplicate_template("my_tpl")
e = lib.entry(new_id, sd)
check(new_id and new_id != "my_tpl" and e["meta"].get("base") == "my_tpl@1" and g.current() == new_id and len(changed) == before + 1,
      "duplicate makes an office copy with a base, selects it and announces the change")
path = os.path.join(tempfile.mkdtemp(), "out.json")
g._save_path = lambda default: path
check(g.export_template("my_tpl") == path and json.load(open(path, encoding="utf-8"))["id"] == "my_tpl", "export writes the template file")
imp_dir = tempfile.mkdtemp()
g2 = gal.TemplateGallery("manage", settings_dir=imp_dir)
g2._warn = warns.append
got = g2.import_template(path)
check(got == "my_tpl" and "my_tpl" in g2.card_ids() and g2.section_ids()["mine"] == ["my_tpl"], "import adds the template to the library")
job = {"biruni_job": 1, "id": "J7K2ABCD", "title": "A job", "schema": simple("from_job", 3, "From a job"), "data": {}}
jp = os.path.join(tempfile.mkdtemp(), "job.json")
json.dump(job, open(jp, "w", encoding="utf-8"))
got = g2.import_template(jp)
check(got == "from_job" and lib.entry("from_job", imp_dir)["rev"] == 3, "import also reads the frozen schema of a job file")
bad_path = os.path.join(tempfile.mkdtemp(), "bad.json")
open(bad_path, "w").write("{nope")
check(g2.import_template(bad_path) is None and warns and "could not be imported" in warns[-1], "a bad file is refused with a message")
g2._open_path = lambda: ""
check(g2.import_template() is None, "cancelling the import dialog does nothing")
g._confirm = lambda title, text: False
check(g.delete_template(new_id) is False and lib.entry(new_id, sd) is not None, "declining the confirmation keeps the template")
asked = []
g._confirm = lambda title, text: asked.append(text) or True
check(g.delete_template(new_id) is True and lib.entry(new_id, sd) is None and new_id not in g.card_ids()
      and "keep their own copy" in asked[-1], "deleting an office template removes it after a confirmation that jobs keep their copy")
g.delete_template(B["id"])
check(lib.entry(B["id"], sd)["source"] == "builtin" and "shipped" in asked[-1] and "history" in asked[-1],
      "deleting an office version returns the shipped one and says the history stays")
check(B["id"] in g.section_ids()["ready"], "the shipped built-in is back in the ready section")

# ---- version history ----------------------------------------------------------------------------------------------
h = tempfile.mkdtemp()
v1 = simple("hist", 1, "History demo")
lib.save_office_schema(v1, h)
v2 = simple("hist", 2, "History demo", [{"id": "side", "label": "Side wall", "req": True, "photos": [1, 1]}])
lib.save_office_schema(v2, h, meta={"note": "Added the side wall"})
v3 = dict(v2, rev=3, title="History demo v3")
v3["nodes"] = [dict(v3["nodes"][0], label="Front wall")] + v3["nodes"][1:]
lib.save_office_schema(v3, h)
dlg = gal.HistoryDialog("hist", h)
check([r["rev"] for r in dlg.revs] == [3, 2, 1] and dlg.selected_rev() == 3 and dlg.list.count() == 3, "history lists the newest first and selects it")
check(not dlg.restore_btn.isEnabled(), "the current version cannot be restored over itself")
dlg.list.setCurrentRow(2)
check(dlg.restore_btn.isEnabled() and dlg.contents.topLevelItemCount() >= 1, "an old version shows its contents")
lines = [dlg.changes.item(i).text() for i in range(dlg.changes.count())]
check(any("Side wall" in t and "added" in t for t in lines) and any("Front" in t for t in lines), f"compared with the current version: {lines}")
dlg.compare.setCurrentIndex(1)
lines = [dlg.changes.item(i).text() for i in range(dlg.changes.count())]
check(lines == ["Nothing to compare with"], f"the first version has no previous one ({lines})")
dlg.list.setCurrentRow(1)
lines = [dlg.changes.item(i).text() for i in range(dlg.changes.count())]
check(any("Side wall" in t for t in lines), f"compared with the version before it ({lines})")
got = []
dlg.restored.connect(got.append)
dlg.list.setCurrentRow(2)
dlg._restore()
top = lib.history("hist", h)[0]
check(got and top["rev"] == 4 and lib.entry("hist", h)["schema"]["title"] == "History demo" and "Restored" in top["note"],
      "restore makes version 1 the newest (4) and records where it came from")
check(dlg.revs[0]["rev"] == 4 and dlg.revs[0]["current"], "the dialog refreshes after a restore")
empty = gal.HistoryDialog("never_saved", h)
check(not empty.empty.isHidden() and empty.body.isHidden(), "no saved versions: an empty state")

# ---- diff in words ----------------------------------------------------------------------------------------------
a = simple("d", 1, "Old")
b = simple("d", 2, "New", [{"id": "x", "label": "Extra", "req": True, "photos": [0, 2]}])
b["job"] = b["job"] + [{"name": "area", "label": "Area", "type": "number", "req": False, "min": 1, "max": 9}]
b = cap.clean_schema(b)
kinds = {k: t for k, t in gal.diff_lines(a, b)}
texts = [t for _k, t in gal.diff_lines(a, b)]
check(any("title changed" in t.lower() for t in texts) and any("Item «Extra» was added" == t for t in texts)
      and any("Question «Area» was added to «Job data»" == t for t in texts), f"diff_lines: {texts}")
b2 = cap.clean_schema(dict(b, nodes=[dict(b["nodes"][0], photos=[2, 3], req=False)] + b["nodes"][1:]))
texts = [t for _k, t in gal.diff_lines(b, b2)]
check(any("photos changed from 1–2 to 2–3" in t for t in texts) and any("required changed from yes to no" in t for t in texts), f"diff_lines values: {texts}")
check(gal.diff_lines(a, a) == [], "no differences, no lines")

# ---- pick mode ------------------------------------------------------------------------------------------------------
gp = gal.TemplateGallery("pick", settings_dir=sd)
check(gp.detail is None and gp.import_btn is None and gp.new_btn is None, "pick mode has no details pane, no import and no new button")
gp2 = gal.TemplateGallery("pick", settings_dir=sd, details=True)
check(gp2.detail is not None, "details can be asked for in pick mode")
picked = []
gp.picked.connect(picked.append)
gp.show()
QTest.keyClick(gp._cards["my_tpl"], Qt.Key.Key_Return)
check(picked == ["my_tpl"], "pick mode: Enter picks")
check(gp.section_ids()["ready"] and gp.section_ids()["mine"], "pick mode shows the same two sections")

# ---- Arabic, RTL, dark -------------------------------------------------------------------------------------------------
i18n.init("ar")
gr = gal.TemplateGallery("manage", settings_dir=sd)
gr.resize(1100, 700)
gr.show()
app.processEvents()
c0 = gr._cards[gr.card_ids()[0]]
check(gr.layoutDirection() == Qt.LayoutDirection.RightToLeft and c0.geometry().center().x() > gr.scroll.width() // 2,
      "Arabic: the cards start at the right")
check(gr.detail.mapTo(gr, QPoint(0, 0)).x() < gr.scroll.mapTo(gr, QPoint(0, 0)).x(), "Arabic: the details pane sits on the left")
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
gd = gal.TemplateGallery("manage", settings_dir=sd, parent=host)
host.show()
check("#20252B" in gd.styleSheet().upper() or "20252b" in gd.styleSheet().lower(), "dark theme tokens reach the gallery")

# ---- no emoji ---------------------------------------------------------------------------------------------------------
texts = []
for root in (g, gp, g0, dlg, empty):
    for w in [root] + root.findChildren(QWidget):
        if isinstance(w, (QLabel, QAbstractButton)):
            texts.append(w.text())
        if isinstance(w, QLineEdit):
            texts.append(w.placeholderText())
        texts += [w.toolTip(), w.accessibleName()] + [a.text() for a in w.actions()]
bad = [t for t in texts if ui.find_pictographs(t)]
check(texts and not bad, f"no gallery or history text holds an emoji or pictograph ({len(texts)} checked)")
import ast  # noqa: E402

src_bad = []
path = os.path.join(HERE, "..", "app", "plugins", "biruni", "field_photos", "capture_gallery.py")
for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and ui.find_pictographs(node.value):
        src_bad.append(node.value[:40])
check(not src_bad, f"no string of capture_gallery.py holds an emoji ({src_bad})")

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
