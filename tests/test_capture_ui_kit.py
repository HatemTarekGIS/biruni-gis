r"""The capture widget kit (capture_ui) and the gallery skeleton: tokens in light and dark, RTL, flow grid reflow,
card keyboard activation, stepper, menu button, search box, gallery API, and a guard that no capture text or
widget carries an emoji / pictograph.

Run:  engine\bin\python-qgis.bat tests\test_capture_ui_kit.py
"""
import ast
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

from qgis.PyQt.QtCore import QPoint, QSize, Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402
from qgis.PyQt.QtTest import QTest  # noqa: E402
from qgis.PyQt.QtWidgets import QAbstractButton, QLabel, QLineEdit, QWidget  # noqa: E402

from biruni import i18n  # noqa: E402
from biruni.field_photos import capture_gallery as gal  # noqa: E402
from biruni.field_photos import capture_ui as ui  # noqa: E402
from biruni.theme import TOKENS  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class FakeTheme:
    def __init__(self, dark=False):
        self.dark = dark

    def is_dark(self):
        return self.dark

    def tokens(self):
        return TOKENS["dark" if self.dark else "light"]


class FakePlugin:
    def __init__(self, dark=False):
        self.theme = FakeTheme(dark)


class Host(QWidget):
    def __init__(self, dark=False):
        super().__init__()
        self.plugin = FakePlugin(dark)


# ---- tokens ---------------------------------------------------------------------------------------------------------
host = Host(False)
child = QWidget(host)
grand = QLabel("x", child)
tl, td = ui.tokens(grand), ui.tokens(Host(True))
check(tl["dark"] is False and td["dark"] is True, "tokens: the plugin theme is found through the parent chain, light and dark")
check(tl["accent"] == TOKENS["light"]["accent"] and td["accent"] == TOKENS["dark"]["accent"], "tokens: theme colours pass through")
check(all(k in tl and k in td for k in ("ok", "ok_soft", "warn", "warn_soft", "err", "err_soft")),
      "tokens: status colours exist in both modes")
check(tl["ok"] != td["ok"] and tl["err_soft"] != td["err_soft"], "tokens: status colours differ between light and dark")
check(isinstance(ui.tokens(None), dict) and "panel" in ui.tokens(None), "tokens: a widget with no theme falls back to the palette tokens")
sheet = ui.qss(tl, "CapRoot")
check("#CapRoot QFrame#Card" in sheet and "#CapRoot QFrame#CapCard" in sheet and "QPushButton#Primary" in sheet,
      "qss: reuses the shared panel names and adds the kit's, scoped to the root")
check("#__r__" not in ui.qss(tl) and "QFrame#Card" in ui.qss(tl), "qss: without a root the rules apply to the widget itself")

# ---- Chip ----------------------------------------------------------------------------------------------------------
host = Host(False)
chip = ui.Chip("Late", "warn", icon="alert-triangle", parent=host)
check(chip.text() == "Late" and chip.kind() == "warn", "Chip: text and kind")
check(TOKENS["light"]["amber"] != "" and ui.tokens(chip)["warn_soft"] in chip.styleSheet(), "Chip: warn kind uses the soft warn background")
chip.setKind("nonsense")
check(chip.kind() == "neutral", "Chip: an unknown kind becomes neutral")
chip.setKind("ok")
before = chip.styleSheet()
host.plugin.theme.dark = True
chip._theme_tick()
check(chip.styleSheet() != before and ui.tokens(chip)["ok_soft"] in chip.styleSheet(), "Chip: restyles after a theme switch")
odd = ui.Chip("x", "ok", icon="does-not-exist-icon")
check(odd.text() == "x", "Chip: a missing icon name does not raise")

# ---- MeterBar ------------------------------------------------------------------------------------------------------
m = ui.MeterBar(50, 100)
m.resize(200, 8)
check(abs(m.fraction() - 0.5) < 1e-9 and m.kind() == "accent", "MeterBar: fraction and default kind")
m.setValue(85)
check(m.kind() == "warn", "MeterBar: amber past 80 percent")
m.setValue(130)
check(m.kind() == "err" and m.fraction() == 1.0, "MeterBar: red past 100 percent and the fill is capped")
m.setValue(40)
m.setKind("ok")
check(m.kind() == "ok", "MeterBar: a fixed kind wins")
m.setKind(None)
m.setValue(50)
fill = m.fill_color()


def px(widget, x, y):
    return QColor(widget.grab().toImage().pixel(x, y))


m.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
check(px(m, 10, 4).name() == fill.name() and px(m, 190, 4).name() != fill.name(), "MeterBar: fills from the left in LTR")
m.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
check(px(m, 190, 4).name() == fill.name() and px(m, 10, 4).name() != fill.name(), "MeterBar: fills from the right in RTL")

# ---- IconBadge -----------------------------------------------------------------------------------------------------
badge_host = Host(False)
b = ui.IconBadge("template", 40, parent=badge_host)
check(b.size() == QSize(40, 40) and not b.pixmap().isNull(), "IconBadge: fixed size and a drawn icon")
b2 = ui.IconBadge("no-such-icon", 40)
check(not b2.pixmap().isNull(), "IconBadge: an unknown icon name falls back to a drawn icon")

# ---- CardFrame keyboard --------------------------------------------------------------------------------------------
card = ui.CardFrame()
card.resize(200, 100)
hits = {"clicked": 0, "activated": 0, "menu": 0}
card.clicked.connect(lambda: hits.__setitem__("clicked", hits["clicked"] + 1))
card.activated.connect(lambda: hits.__setitem__("activated", hits["activated"] + 1))
card.menuRequested.connect(lambda _p: hits.__setitem__("menu", hits["menu"] + 1))
card.show()
check(card.focusPolicy() == Qt.FocusPolicy.StrongFocus, "CardFrame: reachable with the keyboard")
QTest.keyClick(card, Qt.Key.Key_Return)
QTest.keyClick(card, Qt.Key.Key_Enter)
QTest.keyClick(card, Qt.Key.Key_Space)
check(hits["activated"] == 3 and hits["clicked"] == 3, f"CardFrame: Return, Enter and Space activate ({hits})")
QTest.keyClick(card, Qt.Key.Key_Menu)
check(hits["menu"] == 1, "CardFrame: the Menu key asks for the overflow menu")
QTest.keyClick(card, Qt.Key.Key_A)
check(hits["activated"] == 3, "CardFrame: other keys do nothing")
QTest.mouseClick(card, Qt.MouseButton.LeftButton)
check(hits["clicked"] == 4 and hits["activated"] == 3, "CardFrame: a click selects, it does not activate")
QTest.mouseDClick(card, Qt.MouseButton.LeftButton)
check(hits["activated"] == 4, "CardFrame: a double click activates")
check(not card.isSelected(), "CardFrame: not selected by default")
card.setSelected(True)
check(card.isSelected() and card.property("selected") is True, "CardFrame: setSelected sets the property the style uses")
card.close()

# ---- FlowGrid ------------------------------------------------------------------------------------------------------
fg = ui.FlowGrid(cell=(100, 50), spacing=10)
for i in range(7):
    w = QLabel(str(i))
    fg.addCard(w)
check(len(fg.cards()) == 7, "FlowGrid: holds its cards")
wide = fg.heightForWidth(450)
check(fg._flow.heightForWidth(450) == wide and fg.columns() == 4, f"FlowGrid: 4 columns at 450 px ({fg.columns()})")
narrow = fg.heightForWidth(250)
check(fg.columns() == 2 and narrow > wide, f"FlowGrid: reflows to 2 columns at 250 px and gets taller ({wide} -> {narrow})")
fg.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
fg.resize(450, 400)
fg._flow.setGeometry(fg.rect())
c0, c3 = fg.cards()[0], fg.cards()[3]
check(c0.x() == 0 and c3.x() > c0.x() and fg.cards()[4].y() > c0.y(), "FlowGrid: LTR rows start at the left and wrap down")
fg.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
fg._flow.setGeometry(fg.rect())
check(c0.x() + c0.width() == 450 and c3.x() < c0.x(), "FlowGrid: RTL rows start at the right")
fg.clear()
check(fg.cards() == [], "FlowGrid: clear empties it")

# ---- EmptyState ----------------------------------------------------------------------------------------------------
es = ui.EmptyState("clipboard", "No jobs yet", "Pick a template.", "Create the first job", "Browse templates")
got = []
es.primaryClicked.connect(lambda: got.append("p"))
es.secondaryClicked.connect(lambda: got.append("s"))
es.primary.click()
es.secondary.click()
check(got == ["p", "s"] and es.title.text() == "No jobs yet", "EmptyState: title and both actions")
es2 = ui.EmptyState("clipboard", "Nothing")
check(es2.primary.isHidden() and es2.secondary.isHidden() and es2.text.isHidden(), "EmptyState: optional parts stay hidden")

# ---- Stepper -------------------------------------------------------------------------------------------------------
st = ui.Stepper(["Choose a template", "Job details", "Assign and send"])
asked = []
st.stepRequested.connect(asked.append)
check(st.count() == 3 and st.current() == 0 and [st.state(i) for i in range(3)] == ["current", "todo", "todo"],
      "Stepper: starts on the first step")
st.setCurrent(2)
check([st.state(i) for i in range(3)] == ["done", "done", "current"], "Stepper: earlier steps are done")
st._dots[0].click()
st._dots[2].click()
check(asked == [0], f"Stepper: only a finished step can be clicked ({asked})")
st.setCurrent(99)
check(st.current() == 2, "Stepper: the index is clamped")
st.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
st.resize(600, 40)
st.show()
st.layout().activate()
ltr_x = [d.x() for d in st._dots]
st.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
st.layout().activate()
rtl_x = [d.x() for d in st._dots]
check(ltr_x == sorted(ltr_x) and rtl_x == sorted(rtl_x, reverse=True), f"Stepper: runs right to left in RTL ({ltr_x} / {rtl_x})")
st.close()

# ---- MoreButton ----------------------------------------------------------------------------------------------------
mb = ui.MoreButton()
called = []
mb.add("Open", lambda: called.append("open"), "plus")
mb.add("Delete", lambda: called.append("del"), danger=True, separator_before=True)
check(mb.actionTexts() == ["Open", "Delete"] and mb.toolTip() != "", "MoreButton: actions and a tooltip")
mb.menu().actions()[0].trigger()
mb.menu().actions()[-1].trigger()
check(called == ["open", "del"], "MoreButton: actions call their handlers")
mb.clearActions()
check(mb.actionTexts() == [], "MoreButton: clearActions")

# ---- SearchBox -----------------------------------------------------------------------------------------------------
sb = ui.SearchBox("Find", delay_ms=40)
seen = []
sb.changed.connect(seen.append)
sb.setText("ab")
sb.setText("abc")
check(seen == [], "SearchBox: waits for a pause before reporting")
QTest.qWait(150)
check(seen == ["abc"], f"SearchBox: reports once, with the final text ({seen})")
sb.setText("z")
sb.commit()
check(seen[-1] == "z", "SearchBox: commit reports at once")

# ---- lri / pictographs ---------------------------------------------------------------------------------------------
i18n.init("en_US")
check(ui.lri("id@2") == "id@2", "lri: plain in LTR languages")
i18n.init("ar")
check(ui.lri("id@2") == "⁦id@2⁩", "lri: isolated in RTL languages")
i18n.init("en_US")
check(ui.find_pictographs("Template") == [] and ui.find_pictographs("a ← b →") == [], "pictographs: plain text and arrows are clean")
check(len(ui.find_pictographs("ok ✅ \U0001F4F7 ✓ ⚠️")) >= 4, "pictographs: emoji, check marks and warning signs are found")
check(ui.find_pictographs("… · •") == [], "pictographs: ellipsis and middle dot are clean")

# ---- Gallery (frozen API) ------------------------------------------------------------------------------------------


def sample(i, source="builtin", icon="template", desc="Poles and lamps"):
    s = {"biruni_capture": 1, "id": f"t_{i}", "rev": 1, "title": f"Template {i}", "job": [],
         "nodes": [{"id": "a", "label": "Item", "req": True, "photos": [1, 2]}]}
    return {"id": s["id"], "rev": 1, "title": s["title"], "schema": s, "meta": {"desc": desc, "icon": icon, "tags": ["lights"]},
            "source": source, "builtin": source == "builtin", "path": "",
            "summary": {"nodes": 1, "questions": 0, "job_questions": 0, "photos_min": 1}, "features": [], "updated": 0}


data = [sample(1), sample(2, "custom", desc="My own"), sample(3, "modified")]
picked, used, edited = [], [], []
g = gal.TemplateGallery("pick", entries_fn=lambda: data)
g.picked.connect(picked.append)
g.useRequested.connect(used.append)
g.editRequested.connect(edited.append)
g.resize(900, 600)
g.show()
check(g.card_ids() == ["t_1", "t_2", "t_3"] and g.current() is None, "Gallery: one card per template, nothing selected")
g.select("t_2")
check(g.current() == "t_2" and g._cards["t_2"].isSelected() and not g._cards["t_1"].isSelected(), "Gallery: select(id) marks one card")
g._cards["t_3"].clicked.emit()
check(g.current() == "t_3", "Gallery: clicking a card selects it")
QTest.keyClick(g._cards["t_1"], Qt.Key.Key_Return)
check(picked == ["t_1"] and g.current() == "t_1" and used == [], "Gallery (pick): Enter on a card emits picked")
g.select("nope")
check(g.current() is None, "Gallery: selecting an unknown id clears the selection")
g.search.setText("own")
g.search.commit()
check(g.card_ids() == ["t_2"], "Gallery: search filters the cards by title, description and tags")
g.search.setText("zzz")
g.search.commit()
check(g.card_ids() == [] and not g.empty.isHidden(), "Gallery: no match shows the empty state")
g.search.setText("")
g.search.commit()
g.select("t_2")
data.append(sample(4))
g.reload()
check(g.card_ids() == ["t_1", "t_2", "t_3", "t_4"] and g.current() == "t_2", "Gallery: reload picks up new templates and keeps the selection")
data[:] = [d for d in data if d["id"] != "t_2"]
g.reload()
check(g.current() is None, "Gallery: reload drops a selection that no longer exists")
chips = {c.entry["id"]: c.chip.text() for c in g._cards.values()}
check(chips["t_1"] == "Built-in" and chips["t_3"] == "Built-in, edited", f"Gallery: origin chips ({chips})")

gm = gal.TemplateGallery("manage", entries_fn=lambda: data)
gm.useRequested.connect(used.append)
gm.editRequested.connect(edited.append)
QTest.keyClick(gm._cards["t_1"], Qt.Key.Key_Return)
check(used == ["t_1"] and gm.current() == "t_1", "Gallery (manage): Enter emits useRequested")
acts = gm._cards["t_1"].more.menu().actions()
acts[0].trigger()
acts[1].trigger()
check(used[-1] == "t_1" and edited == ["t_1"], "Gallery (manage): the card menu reaches useRequested and editRequested")
check(gm._cards["t_1"].more.actionTexts()[1] == "Customise a copy" and gm._cards["t_3"].more.actionTexts()[1] == "Edit",
      "Gallery (manage): built-ins offer a copy, office templates offer Edit")
try:
    gal.TemplateGallery("nonsense")
    check(False, "Gallery: a bad mode raises")
except ValueError:
    check(True, "Gallery: a bad mode raises")

# the real library works too (whatever the built-in list is)
real = gal.TemplateGallery("pick", settings_dir=tempfile.mkdtemp())
from biruni.field_photos import capture_templates as ct  # noqa: E402

check(real.card_ids() == [t["id"] for t in ct.builtin_templates()], "Gallery: shows whatever builtin_templates() returns")

# ---- no emoji anywhere ---------------------------------------------------------------------------------------------
texts = []
for root in (g, gm, real, es, st, mb, sb, chip, ui.Chip("Ready", "ok", icon="check")):
    widgets = [root] + root.findChildren(QWidget)
    for w in widgets:
        if isinstance(w, QLabel) or isinstance(w, QAbstractButton):
            texts.append(w.text())
        if isinstance(w, QLineEdit):
            texts.append(w.placeholderText())
        texts.append(w.toolTip())
        texts.append(w.accessibleName())
    for w in widgets:
        for a in w.actions():
            texts.append(a.text())
bad = [t for t in texts if ui.find_pictographs(t)]
check(texts and not bad, f"no widget text of the kit or the gallery holds an emoji or pictograph ({len(texts)} texts checked)")

src_bad = []
for fn in ("capture_ui.py", "capture_gallery.py", "capture_library.py"):
    path = os.path.join(HERE, "..", "app", "plugins", "biruni", "field_photos", fn)
    tree = ast.parse(open(path, encoding="utf-8").read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr" and node.args \
                and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            if ui.find_pictographs(node.args[0].value):
                src_bad.append((fn, node.args[0].value))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and ui.find_pictographs(node.value) and \
                not (fn == "capture_ui.py" and ("←" in node.value or "\U0001f000" in node.value)):
            src_bad.append((fn, node.value[:40]))
check(not src_bad, f"no string in the capture UI modules holds an emoji ({src_bad})")

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
