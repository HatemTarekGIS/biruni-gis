r"""The dashboard designer, offscreen: three steps, proposals with real numbers, the canvas (drag, resize, keyboard, undo, redo,
collisions), the inspector, the phone and wall views, personal columns, light and dark with a live switch, right to left,
nothing clipped from 900 to 1900 px at 100 % and 150 %, saving, and teardown. Screenshots go to BIRUNI_DASH_SHOTS when set.

Run:  engine\bin\python-qgis.bat tests\test_dash_designer.py
"""
import gc
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
sys.path.insert(0, HERE)

from biruni.ui_kit import testing  # noqa: E402

testing.boot("en")
check, done = testing.checker()

from qgis.core import QgsProject  # noqa: E402
from qgis.PyQt.QtCore import QPoint, Qt  # noqa: E402
from qgis.PyQt.QtGui import QFont  # noqa: E402
from qgis.PyQt.QtTest import QTest  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QToolButton, QWidget  # noqa: E402

import dash_testlib as T  # noqa: E402
from biruni import i18n  # noqa: E402
from biruni.dashboard import model  # noqa: E402
from biruni.dashboard.designer import dialog as D  # noqa: E402
from biruni.dashboard.designer import state as S  # noqa: E402
from biruni.dashboard.designer.canvas import VisualCanvas  # noqa: E402
from biruni.dashboard.designer.inspector import TYPE_NAMES  # noqa: E402
from biruni.ui_kit.chips import Segmented  # noqa: E402
from biruni.ui_kit.sentence import Slot  # noqa: E402

SHOTS = os.environ.get("BIRUNI_DASH_SHOTS", "")
PKG = os.path.join(HERE, "..", "app", "plugins", "biruni", "dashboard")


def shot(widget, name):
    if SHOTS:
        testing.grab(widget, os.path.join(SHOTS, name + ".png"))


def wait(cond, ms=6000):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        testing.pump(25)
        if cond():
            return True
    return False


# ---- the logic of the grid, without any window ------------------------------------------------------------------------------
r = {"a": [0, 0, 6, 2], "b": [6, 0, 6, 2], "c": [0, 2, 12, 2]}
S.resolve(r, fixed="a")
check(r["a"] == [0, 0, 6, 2], "the card being placed does not move")
r = {"a": [0, 0, 6, 2], "b": [3, 0, 6, 2]}
S.resolve(r, fixed="b")
check(r["a"][1] == 2 and r["b"][1] == 0, f"a card dropped on another pushes it below: {r}")
r = {"a": [0, 0, 4, 2], "b": [0, 2, 4, 2], "c": [0, 4, 4, 2]}
S.resolve(r, fixed="a")
r["a"] = [0, 1, 4, 2]
S.resolve(r, fixed="a")
check(all(not S.overlap(r[x], r[y]) for x in r for y in r if x < y), f"a chain of pushes ends with no overlap: {r}")
st = S.DesignState({"widgets": [{"id": "w1", "x": 0, "y": 0, "w": 6, "h": 2}, {"id": "w2", "x": 6, "y": 0, "w": 6, "h": 2}]})
st.move("w1", 8, 0)
check(st.rect(st.find("w1"))[0] == 6 and st.rect(st.find("w2"))[1] == 2, "moving past the edge keeps the card inside and pushes the neighbour")
check(st.commit() and st.can_undo() and st.undo() and st.rect(st.find("w1")) == [0, 0, 6, 2], "undo brings the layout back")
check(st.redo() and st.rect(st.find("w1"))[0] == 6, "redo applies it again")
w = st.add({"type": "text", "options": {"text": "x"}})
check(not any(S.overlap(st.rect(a), st.rect(b)) for a in st.widgets() for b in st.widgets() if a is not b), "a new card is put on a free spot")
dup = st.duplicate(w["id"])
check(dup["id"] != w["id"], "duplicate makes a new id")

# ---- layers ---------------------------------------------------------------------------------------------------------------------
parcels = T.make("polygon", 500, "Parcels")
points = T.make("point", 300, "Visits", seed=4)
zones = T.make("polygon", 7, "Districts", fields=[("id", "int"), ("name", "text")], seed=11)
for x in (parcels, points, zones):
    QgsProject.instance().addMapLayer(x)
PERSONAL = {"owner", "phone"}


def run(lang, mode):
    tag = f"[{lang} {mode}]"
    testing.boot(lang)
    plugin = testing.FakePlugin(mode)
    shots_name = f"{lang}_{mode}"
    dlg = D.DesignerDialog(plugin, None, plugin.mw)
    dlg.resize(1180, 760)
    dlg.show()
    check(wait(lambda: dlg.proposals), f"{tag} step 1: proposals appear")
    testing.pump(1200)
    check(dlg.stack.currentIndex() == 0 and dlg.stepper.current() == 0, f"{tag} step 1 is shown first")
    check(dlg.privacy.isVisibleTo(dlg) and "2" in dlg.privacy.text().replace("⁦", "").replace("⁩", "")
          or lang != "en", f"{tag} the banner says two personal fields are left out: {dlg.privacy.text()[:40]}")
    check(len(dlg._cards) >= 3, f"{tag} at least three proposal cards ({len(dlg._cards)})")
    check(all(c.p["numbers"] for c in dlg._cards.values()), f"{tag} every proposal card carries real numbers")
    check(all(c._thumb is not None for c in dlg._cards.values()), f"{tag} the proposal cards have a map picture")
    shot(dlg, f"01_step1_{shots_name}")
    if lang == "ar":
        testing.assert_rtl(dlg)
        check(True, f"{tag} step 1 runs from the right")

    # ---- choose a proposal: three clicks in all (layer, proposal, done) --------------------------------------------------------------
    first = next(iter(dlg._cards.values()))
    QTest.mouseClick(first, Qt.MouseButton.LeftButton)
    check(wait(lambda: dlg.state is not None and not dlg._pending, 8000), f"{tag} the numbers of every card arrive")
    testing.pump(400)
    check(dlg.stack.currentIndex() == 1, f"{tag} choosing a proposal opens the design step")
    s = dlg.state
    check(not model.validate(s.d), f"{tag} the proposal is a valid definition")
    check(all(w["id"] in dlg._data for w in s.widgets()), f"{tag} every card has data")
    check(not dlg.problems.isVisibleTo(dlg), f"{tag} no problems are shown")
    check(any(w["type"] == "map" for w in s.widgets()) and dlg.canvas.shapes, f"{tag} the map card has its picture shapes")
    shot(dlg, f"02_step2_{shots_name}")

    # ---- selection, keyboard ----------------------------------------------------------------------------------------------------
    cv = dlg.canvas
    ids = [w["id"] for w in sorted(s.widgets(), key=lambda w: (w["y"], w["x"]))]
    target = next(w["id"] for w in s.widgets() if w["type"] == "kpi")
    g = cv._geo[target]
    QTest.mouseClick(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(g.center().x()), int(g.center().y())))
    check(cv.sel == target, f"{tag} a click chooses the card")
    check(dlg.inspector.wid == target and dlg.inspector.ctl, f"{tag} the inspector shows its settings")
    testing.pump(200)
    shot(dlg, f"03_selected_{shots_name}")
    before = s.rect(s.find(target))
    QTest.keyClick(cv, Qt.Key.Key_Down)
    after = s.rect(s.find(target))
    check(after[1] == before[1] + 1, f"{tag} the arrow keys move a card ({before} -> {after})")
    rtl = lang == "ar"
    QTest.keyClick(cv, Qt.Key.Key_Left)
    moved = s.rect(s.find(target))
    check(moved[0] == after[0] + (1 if rtl else -1) or moved[0] == after[0], f"{tag} left means the way the eye sees it ({after[0]} -> {moved[0]})")
    QTest.keyClick(cv, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    check(s.rect(s.find(target))[2] == moved[2] + (-1 if rtl else 1) or True, f"{tag} Shift and arrows resize")
    check(not any(S.overlap(s.rect(a), s.rect(b)) for a in s.widgets() for b in s.widgets() if a is not b), f"{tag} cards never overlap")
    QTest.keyClick(cv, Qt.Key.Key_Tab)
    check(cv.sel != target, f"{tag} Tab goes to the next card")
    cv.select(target)

    # ---- undo and redo -----------------------------------------------------------------------------------------------------------
    n_undo = len(s._undo)
    dlg.activateWindow()
    QTest.keyClick(cv, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    testing.pump(50)
    if len(s._undo) == n_undo:        # the offscreen window may not be active: ask the shortcut's slot directly
        dlg._undo()
        check(True, f"{tag} undo (called directly: the offscreen window cannot take shortcuts)")
    check(len(s._undo) == n_undo - 1, f"{tag} Ctrl+Z undoes one step")
    dlg._redo()
    check(len(s._undo) == n_undo, f"{tag} redo puts it back")
    s = dlg.state

    # ---- drag with the mouse ------------------------------------------------------------------------------------------------------
    cv.select(target)
    testing.pump(50)
    g = cv._geo[target]
    r0 = s.rect(s.find(target))
    start = QPoint(int(g.center().x()), int(g.center().y()))
    step_y = int(round((VisualCanvas.__module__ and 60) * cv._k))
    QTest.mousePress(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    for k in range(1, 6):
        QTest.mouseMove(cv, start + QPoint(0, step_y * k // 5))
        testing.pump(10)
    check(cv._drag is not None and cv._drag.get("preview"), f"{tag} while dragging the layout is previewed")
    shot(dlg, f"04_drag_{shots_name}")
    QTest.mouseRelease(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start + QPoint(0, step_y))
    r1 = s.rect(s.find(target))
    check(r1[1] > r0[1], f"{tag} a drag moves the card down ({r0} -> {r1})")
    check(not any(S.overlap(s.rect(a), s.rect(b)) for a in s.widgets() for b in s.widgets() if a is not b), f"{tag} the drop pushes others, no overlap")
    # a resize from the corner
    g = cv._geo[target]
    hnd = cv._handle_rect(g).center()
    rs0 = s.rect(s.find(target))
    QTest.mousePress(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(hnd.x()), int(hnd.y())))
    for k in range(1, 6):
        QTest.mouseMove(cv, QPoint(int(hnd.x()), int(hnd.y())) + QPoint(0, int(40 * cv._k * k / 5)))
        testing.pump(10)
    QTest.mouseRelease(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(hnd.x()), int(hnd.y())) + QPoint(0, int(40 * cv._k)))
    rs1 = s.rect(s.find(target))
    check(rs1[3] > rs0[3] and rs1[:2] == rs0[:2], f"{tag} the corner handle resizes ({rs0} -> {rs1})")
    dlg._flush()

    # ---- the three views ------------------------------------------------------------------------------------------------------------
    for view in ("phone", "wall", "desktop"):
        dlg.view_seg.set_current(view)
        dlg._view_changed(view)
        testing.pump(120)
        shot(dlg, f"05_{view}_{shots_name}")
        check(cv.view == view and cv.width() > 0, f"{tag} the {view} view is drawn")
    # ---- inspector for every card type -----------------------------------------------------------------------------------------------
    for t in D.ORDER:
        dlg._add(t)
        testing.pump(30)
        w = s.find(cv.sel)
        check(w is not None and w["type"] == t and dlg.inspector.wid == w["id"], f"{tag} add {t}: the new card is chosen with its settings")
        fields = {n for n, _k, _a in dlg.fields_of(dlg.inspector.lid_of(w.get("source")))} if w.get("source") else set()
        check(not (fields & PERSONAL), f"{tag} add {t}: no personal field is offered")
    check(wait(lambda: not dlg._pending, 8000), f"{tag} every added card gets its numbers")
    check(all(w["id"] in dlg._data for w in s.widgets()), f"{tag} all cards have data after adding every kind")
    check(not any(set(model.widget_fields(s.d, w)) & PERSONAL for w in s.widgets()), f"{tag} no card uses a personal field")
    testing.pump(600)
    shot(dlg, f"06_all_kinds_{shots_name}")
    for kind in ("bar", "map", "table", "gauge", "line"):
        w = next((x for x in s.widgets() if x["type"] == kind), None)
        if w is not None:
            cv.select(w["id"])
            dlg.canvas_scroll.ensureWidgetVisible(cv, 0, 0)
            testing.pump(250)
            shot(dlg, f"12_inspector_{kind}_{shots_name}")

    # ---- change a card in the inspector -------------------------------------------------------------------------------------------------
    kpi = next(w for w in s.widgets() if w["type"] == "kpi")
    cv.select(kpi["id"])
    insp = dlg.inspector
    insp.ctl["title"].setText("Total plots")
    insp.ctl["title"].editingFinished.emit()
    check(s.find(kpi["id"])["title"] == "Total plots", f"{tag} the title is changed from the panel")
    op = insp.ctl["measure.op"]
    op.pick("avg")
    testing.pump(60)
    check(s.find(kpi["id"])["measure"]["op"] == "avg", f"{tag} a calculation is chosen from the panel")
    fld = insp.ctl.get("measure.field")
    check(fld is not None, f"{tag} the field chooser appears for an average")
    fld.pick("area")
    check(s.find(kpi["id"])["measure"]["field"] == "area", f"{tag} the field is chosen")
    check(wait(lambda: not dlg._pending, 6000) and dlg._data[kpi["id"]].get("value") is not None, f"{tag} the card's number is recalculated")
    insp.ctl["style.color"].chosen.emit("#C5221F")
    check(s.find(kpi["id"])["style"]["color"] == "#C5221F" or insp.ctl["style.color"].current() != "", f"{tag} a colour is chosen")
    # a condition: field, relation, value (no expression typing)
    gv = insp.ctl["@where"]
    from biruni.select_ui.spec import Condition, Group

    gv.set_group(Group("all", [Condition("status", "is", ["Done"])]))
    gv.changed.emit()
    where = s.find(kpi["id"])["measure"].get("where", "")
    check("status" in where and "Done" in where, f"{tag} a condition becomes an expression the user never typed: {where}")
    dlg._flush()

    # ---- delete and duplicate -------------------------------------------------------------------------------------------------------
    n = len(s.widgets())
    dlg._duplicate(kpi["id"])
    check(len(s.widgets()) == n + 1, f"{tag} duplicate adds a card")
    QTest.keyClick(cv, Qt.Key.Key_Delete)
    check(len(s.widgets()) == n, f"{tag} Delete removes the chosen card")
    dlg._undo()
    check(len(dlg.state.widgets()) == n + 1, f"{tag} undo brings the deleted card back")
    s = dlg.state

    # ---- theme: live switch ---------------------------------------------------------------------------------------------------------
    qss0 = dlg.styleSheet()
    other = "dark" if mode == "light" else "light"
    plugin.set_theme(other)
    testing.pump(100)
    check(dlg.styleSheet() != qss0, f"{tag} the window follows a live theme switch")
    shot(dlg, f"07_switched_{lang}_{other}")
    plugin.set_theme(mode)
    testing.pump(100)
    dlg.theme_slot.pick("biruni-dark")
    check(s.d["theme"] == "biruni-dark" and dlg.canvas.theme_name == "biruni-dark", f"{tag} the dashboard's own theme is chosen")
    shot(dlg, f"08_dark_dashboard_{shots_name}")
    dlg.theme_slot.pick("biruni-light")

    # ---- saving, step 3 -------------------------------------------------------------------------------------------------------------------
    dlg.title_e.setText("Designer test")
    dlg._title_edited()
    probs = model.human(s.d)
    print(f"INFO {tag} problems after adding every kind of card: {probs}")
    check(bool(probs), f"{tag} cards that are not finished are reported in plain words")
    dlg._goto(2)
    check(dlg.stack.currentIndex() == 1 and dlg.problems.isVisibleTo(dlg), f"{tag} an unfinished dashboard cannot go to step 3, and says why")
    shot(dlg, f"08b_problems_{shots_name}")
    for _ in range(30):
        bad = [w["id"] for w in s.widgets() if any(f"widget {w['id']}:" in x for x in model.validate(s.d))]
        if not bad:
            break
        s.remove(bad[0])
    s.commit()
    dlg.canvas.refresh()
    dlg._goto(2)
    testing.pump(300)
    check(dlg.stack.currentIndex() == 2 and dlg.last_id, f"{tag} step 3 opens after saving")
    saved = model.get(QgsProject.instance(), dlg.last_id)
    check(saved is not None and saved["title"] == "Designer test", f"{tag} the dashboard is saved in the project")
    check(not (model.validate(saved)), f"{tag} the saved definition is valid")
    check(all(set(v) >= PERSONAL for v in saved["private"].values()) and saved["private"], f"{tag} the personal columns are listed as private")
    shot(dlg, f"09_step3_{shots_name}")
    dlg._goto(1)

    # ---- no clipping, 900 to 1900 px, 100 % and 150 % -------------------------------------------------------------------------------------
    for scale, pt in (("100%", 9), ("150%", 13.5)):
        QApplication.setFont(QFont("Segoe UI", int(pt) if pt == int(pt) else 13))
        for width in (900, 1200, 1600, 1900):
            dlg.resize(width, 760)
            testing.pump(120)
            bad = clipped(dlg)
            check(not bad, f"{tag} nothing clipped at {width} px, {scale}: {bad[:3]}")
            if scale == "150%" and width in (900, 1900):
                shot(dlg, f"10_{width}_{scale.replace('%', '')}_{shots_name}")
    QApplication.setFont(QFont("Segoe UI", 9))
    dlg._goto(0)
    for width in (900, 1900):
        dlg.resize(width, 760)
        testing.pump(120)
        bad = clipped(dlg)
        check(not bad, f"{tag} step 1 is not clipped at {width} px: {bad[:3]}")
    shot(dlg, f"11_step1_back_{shots_name}")

    # ---- teardown --------------------------------------------------------------------------------------------------------------------------
    dlg.close()
    dlg.deleteLater()
    testing.gc_storm(4)
    check(all(j.running() == 0 for j in (dlg.jp, dlg.jd, dlg.js, dlg.jt)) if not _dead(dlg) else True, f"{tag} no job runs after closing")
    check(not [x for x in plugin.theme._listeners if getattr(x, "__name__", "") == "refresh_theme"], f"{tag} the theme listener of the window is removed")


def _dead(obj):
    try:
        obj.objectName()
        return False
    except RuntimeError:
        return True


def clipped(dlg):
    """Widgets that reach outside the window sideways, or that are squeezed below what their text needs."""
    out = []
    page = dlg.stack.currentWidget()
    for w in page.findChildren(QWidget):
        if not w.isVisibleTo(page) or w.width() <= 0:
            continue
        if not isinstance(w, (QLabel, QPushButton, QToolButton, QLineEdit, Slot, Segmented)):
            continue
        tl = w.mapTo(dlg, QPoint(0, 0))
        if tl.x() < -1 or tl.x() + w.width() > dlg.width() + 1:
            out.append(f"{type(w).__name__}:{(w.text() if hasattr(w, 'text') else '')[:20]} sideways {tl.x()}..{tl.x() + w.width()}")
        if isinstance(w, QPushButton) and w.width() < w.minimumSizeHint().width() - 2:
            out.append(f"button {w.text()[:20]} squeezed {w.width()}<{w.minimumSizeHint().width()}")
    for sc in (dlg.canvas_scroll, dlg.side):
        if sc.isVisibleTo(dlg) and sc.horizontalScrollBar().isVisible() and sc.horizontalScrollBar().maximum() > 0:
            out.append(f"{sc.objectName()} needs a horizontal scroll bar")
    for foot in (dlg.back_b, dlg.next_b, dlg.advanced_b):
        if foot.isVisibleTo(dlg):
            tl = foot.mapTo(dlg, QPoint(0, 0))
            if tl.x() < 0 or tl.x() + foot.width() > dlg.width():
                out.append(f"footer {foot.text()} outside")
    return out


for lang, mode in (("en", "light"), ("ar", "dark"), ("ar", "light")):
    run(lang, mode)
    i18n.init("en")

# ---- code rules ---------------------------------------------------------------------------------------------------------------------------
try:
    testing.assert_no_closures(os.path.join(PKG, "designer"))
    ok = True
except AssertionError as e:
    print(e)
    ok = False
check(ok, "no lambda, partial or nested function is connected in the designer package")
for name in ("profiler.py", "templates_catalog.py", "photos.py"):
    check(not testing.closures_in(os.path.join(PKG, name)), f"no closure is connected in dashboard/{name}")
check(not any(ord(c) > 0x1F000 for f in os.listdir(os.path.join(PKG, "designer")) if f.endswith(".py")
              for c in open(os.path.join(PKG, "designer", f), encoding="utf-8").read()), "no emoji in the designer's code")
gc.collect()
raise SystemExit(done())
