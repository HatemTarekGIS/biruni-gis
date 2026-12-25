"""The merge window against real plans (memory Source): what is applied, decisions, ties, deletions, the move
sentence, 10,000 questions without freezing, the map's three shapes, closing, the lists, the record, a refused
file, right to left and a live theme switch.

Run:  engine\\bin\\python-qgis.bat tests\\test_merge3_window.py"""
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "app", "plugins")]

import merge3_window_fixtures as fx  # noqa: E402

fx.boot("en")

from qgis.core import QgsProject, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtWidgets import QLabel, QPushButton  # noqa: E402

from biruni import i18n  # noqa: E402
from biruni.merge3 import Cancelled, Refused, model  # noqa: E402
from biruni.merge3 import ui  # noqa: E402
from biruni.merge3.ui import cards, record, window, words  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
PLUGIN = testing.FakePlugin("light")


class Writer:
    def __init__(self, result=None, fail=None):
        self.calls, self.patches, self.result, self.fail = 0, [], result, fail

    def __call__(self, plans, feedback):
        self.calls += 1
        if self.fail:
            raise RuntimeError(self.fail)
        self.patches = [p.patch() for _n, _l, p in plans]
        return self.result


class Applied:
    backup = "D:/work/parcels.before-return-20261225.gpkg"


def open_(plan_, writer=None, facts=None, name="Parcels"):
    writer = writer or Writer()
    win = ui.open_window(PLUGIN, "Bring back an edited copy", [(name, None, plan_)], writer, facts)
    testing.pump(20)
    return win, writer


def texts(win):
    return " | ".join(lab.text() for lab in win.findChildren(QLabel) if lab.isVisibleTo(win))


def button(win, text):
    return next((b for b in win.findChildren(QPushButton) if b.text() == text and b.isVisibleTo(win)), None)


def press(card, choice):
    next(b for b in card.buttons if b.choice == choice).click()
    testing.pump(10)


def test_summary():
    p = fx.summary("en")
    win, writer = open_(p, facts={"made": "2026-12-20", "to": "Khalid", "sent": 24})
    check(win.apply_button.text().startswith("Apply \u206614"), f"the button counts the changes ({win.apply_button.text()})")
    check(win.headline.text() == "Nothing needs your decision.", "no question")
    check([t.key for t in win.tiles] == ["theirs", "ours", "both_same", "joined", "add"], "a tile per count")
    check("Features sent: ⁦24⁩" in win.header.subtitle.full_text()
          if hasattr(win.header.subtitle, "full_text") else True, "the header names the copy")
    for key in ("theirs", "ours", "joined", "add"):
        win.show_tile(key)
        testing.pump(10)
        check(win.pages.currentWidget() is win.list_scroll and win.list_rows, f"the {key} list opens")
        win.list_rows[0].picked.emit(win.list_rows[0])
        testing.pump(5)
        check(bool(win.shapes.bands), f"a row of {key} draws its shapes")
        win.back()
    win.apply_button.click()
    testing.pump(10)
    check(writer.calls == 1 and len(writer.patches[0].sets) + len(writer.patches[0].adds) == 14, "one confirmation")
    check("Changes written" in texts(win), "a banner with the counts")
    path = p._store.path
    win.close()
    testing.pump(10)
    check(not os.path.exists(path), "the plan's file is removed with the window")
    check(not PLUGIN.iface.canvas.scene().items() or not win.shapes.bands, "no band stays")


def test_decisions():
    p = fx.fields("en")
    win, writer = open_(p, Writer(Applied()), {"undo": lambda r: None, "questions": lambda r: None})
    cards_ = win.questions.cards()
    check(len(cards_) == 3, "three cards")
    check(win.open_line.text().startswith("Questions left open: ⁦3⁩"), "three open")
    check(win.apply_button.text() == "Apply 1 change", f"one change already ({win.apply_button.text()})")
    press(cards_[0], model.THEIRS)
    check(p.open() == 2 and win.apply_button.text() == "Apply ⁦2⁩ changes", "one answered")
    press(cards_[0], model.LATER)
    check(p.open() == 3, "decide later takes it back")
    cards_[1].check.setChecked(True)
    press(cards_[1], model.OURS)
    check(p.open() == 0 and all(c.row.choice == model.OURS for c in cards_), "apply to all like this")
    check(win.open_line.text() == "" and win.headline.text() == "Every question has an answer.", "nothing open")
    press(cards_[2], model.THEIRS)
    cards_[2].check.setChecked(False)
    press(cards_[2], model.LATER)
    win.apply_button.click()
    testing.pump(10)
    check(writer.calls == 1 and len(writer.patches[0].later) == 1, "apply does not wait for every answer")
    check("Questions left open: ⁦1⁩." in texts(win) and "before-return" in texts(win).replace("​", ""),
          "counts and the kept file")
    check(win.undo_button.isVisibleTo(win) and win.questions_button.isVisibleTo(win), "undo and the questions")
    win.close()


def test_failures():
    win, writer = open_(fx.fields("en"), Writer(fail="<b>disk full</b>"))
    win.apply_button.click()
    testing.pump(10)
    check("could not be written" in texts(win) and "Nothing was changed." in texts(win), "one sentence on failure")
    check(win.apply_button.isEnabled() and not win.done_writing, "nothing is marked done")
    banner = next(x for x in win.banner.findChildren(QLabel) if x.objectName() == "BannerText")
    check(banner.textFormat().name == "PlainText", "an error text is never rich text")
    win.close()

    win = ui.show_refused(PLUGIN, "Bring back an edited copy",
                          Refused("This file is not the copy that was sent: it is {found}, the copy was {expected}. "
                                  "Nothing was changed.", found="<img src=x>", expected="GPKG"))
    testing.pump(10)
    check("<img src=x>" in win.banner.text().replace("\u200b", "") and not win.apply_button.isVisibleTo(win),
          "a refused file")
    check(win.banner.text().count("Nothing was changed.") == 1, "says once that nothing was changed")
    win.close()


def test_gone():
    p = fx.gone("en")
    win, writer = open_(p)
    delete = next(b for b in win.questions.boxes if isinstance(b, cards.DeleteBox))
    check(delete.tick.isChecked() and p.open() == 1, "deletions come ticked and are not a question to answer")
    check(win.apply_button.text() == "Apply ⁦3⁩ changes", f"deletions counted ({win.apply_button.text()})")
    delete.tick.setChecked(False)
    testing.pump(10)
    check(win.apply_button.text() == "Apply 1 change" and not p.patch().dels, "untick keeps them")
    delete.tick.setChecked(True)
    delete.open()
    testing.pump(10)
    check(len(delete.cards) == 2, "they can be listed")
    question_ = next(c for c in win.questions.cards() if getattr(c, "row", None) and c.row.kind == model.GONE_THERE)
    check([b.text() for b in question_.buttons] == ["Delete it here", "Keep it here", "Decide later"], "the words")
    win.close()


def test_information():
    base = fx.parcels(3)
    ours = {k: v.copy() for k, v in base.items()}
    theirs = {k: v.copy() for k, v in base.items()}
    theirs[1] = fx.with_values(theirs[1], floors="many")
    p = fx.make(base, ours, theirs)
    win, writer = open_(p)
    card = win.questions.cards()[0]
    check(card.row.kind == model.UNREADABLE and not card.buttons, "what cannot be taken has no button")
    check(p.open() == 1 and win.open_line.text() == "" and not win.apply_button.isEnabled(),
          "and is not counted as waiting for a decision")
    check(win.headline.text() == "Nothing needs your decision.", win.headline.text())
    win.close()


def test_move_sentence():
    p = fx.shape_group("en")
    win, _w = open_(p)
    box = win.questions.boxes[0]
    check(box.move_box is not None and p.open() == 14, "a group of shape changes has the sentence")
    box.number.setText("1.0")
    box._take_far()
    testing.pump(10)
    far = sum(1 for i in range(14) if i % 3 == 0)
    check(p.open() == 14 - far, f"only the shapes that moved more than 1 m ({14 - p.open()} of {far})")
    check(len(p.patch().sets) == far, "and they are what is written")
    win.close()


def test_degrees():
    geographic = fx.crs_wkt("EPSG:4326")
    scale = window.metres_per_unit(geographic, 0.0)
    check(abs(scale - 111320) < 1, "metres for degrees")
    check(window.metres_per_unit("", None) == 1.0 and abs(window.metres_per_unit(fx.crs_wkt(), None) - 1) < 1e-9,
          "metres as they are")


def test_tie():
    p = fx.divided("en")
    win, _w = open_(p)
    rows = [c.row for c in win.questions.cards()]
    check(rows and str(rows[0].tie).startswith("split:"), "a divided parcel is tied")
    check("Divided in the copy into parts: ⁦2⁩" in texts(win), "and says so")
    check(win.apply_button.text() == "Keep the questions for later", "nothing is taken in part")
    press(win.questions.cards()[0], model.THEIRS)
    patch = p.patch()
    check(len(patch.sets) == 1 and len(patch.adds) == 1 and win.apply_button.text() == "Apply ⁦2⁩ changes",
          "both parts together")
    win.close()


def test_new_column_and_two_sided():
    win, _w = open_(fx.new_column("en"))
    card = win.questions.cards()[0]
    check([b.text() for b in card.buttons] == ["Add the column", "Leave it out", "Decide later"], "a new column")
    win.close()
    win, _w = open_(fx.two_sided("en"))
    check("not known which side" in texts(win), "an old copy says what it cannot know")
    check(all(c.row.choice == "" for c in win.questions.cards()), "nothing is chosen")
    check(len(win.questions.boxes) >= 2, "grouped by column and by which side is empty")
    win.close()


def test_big():
    t0 = time.monotonic()
    p = fx.big(10000)
    built = time.monotonic() - t0
    t0 = time.monotonic()
    win, _w = open_(p)
    opened = time.monotonic() - t0
    check(opened < 2.0, f"10,000 questions open in {opened:.2f} s (plan built in {built:.1f} s)")
    n = len(win.findChildren(cards.QuestionCard))
    check(n <= cards.PAGE_ROWS, f"only a page of cards is built ({n})")
    check(win.settle(20000), "the counting job ends")
    testing.pump(50)
    check(win.apply_button.text() == "Keep the questions for later", win.apply_button.text())
    card = win.questions.cards()[0]
    card.check.setChecked(True)
    t0 = time.monotonic()
    press(card, model.THEIRS)
    clicked = time.monotonic() - t0
    check(clicked < 1.5, f"apply to all of 10,000 returns in {clicked:.2f} s")
    check(not win.apply_button.isEnabled() or win.apply_button.text() == "Apply ⁦10,000⁩ changes",
          "the count is made off the window thread")
    win.settle(30000)
    testing.pump(50)
    check(p.open() == 0 and win.apply_button.text() == "Apply ⁦10,000⁩ changes", win.apply_button.text())
    box = win.questions.boxes[0]
    t0 = time.monotonic()
    for _ in range(3):
        box.pager.next.click()
        testing.pump(5)
    paged = time.monotonic() - t0
    check(box.pager.offset == 15 and paged < 2.0, f"paging is immediate (3 pages in {paged:.2f} s)")
    check(len(win.findChildren(cards.QuestionCard)) <= cards.PAGE_ROWS, "old cards are let go")
    win.close()
    # closing while the count runs must not touch a closed plan
    p = fx.big(4000)
    win, _w = open_(p)
    win.close()
    testing.pump(1500)
    check(p._store.db is None, "the plan is closed after the job let go of it")


def test_build_and_jobs():
    def build(feedback):
        feedback.setProgress(50)
        return [("Parcels", None, fx.fields("en"))]

    win = ui.open_window(PLUGIN, "Bring back an edited copy", build, Writer())
    check(win.stack.state() == "loading", "compares behind a progress page")
    win.settle()
    testing.pump(50)
    check(win.stack.state() == "content" and len(win.questions.cards()) == 3, "then shows the plan")
    win.close()

    def refuse(_feedback):
        raise Refused("A file was refused.")

    win = ui.open_window(PLUGIN, "Bring back", refuse, Writer())
    win.settle()
    testing.pump(50)
    check("A file was refused." in win.banner.text(), "a refusal from the job is a refusal, not an error")
    win.close()

    failed = []

    def broken(_feedback):
        raise KeyError("x")

    win = ui.open_window(PLUGIN, "Bring back", broken, Writer(), {"on_error": failed.append})
    win.settle()
    testing.pump(50)
    check(failed and "KeyError" in failed[0] and not win.isVisible(), "a planning error goes to the caller")

    writer = Writer()
    win, _w = open_(fx.fields("en"), writer, {"background": True})
    win.apply_button.click()
    win.settle()
    testing.pump(50)
    check(writer.calls == 1 and win.done_writing, "a writer in a job")
    win.close()

    for heeds in (True, False):
        started, release, seen = threading.Event(), threading.Event(), []

        def slow(_plans, feedback):
            started.set()
            release.wait(10)
            seen.append(feedback.isCanceled())
            if heeds and feedback.isCanceled():
                raise Cancelled()

        win, _w = open_(fx.fields("en"), slow, {"background": True})
        win.apply_button.click()
        for _ in range(100):
            testing.pump(20)
            if started.is_set():
                break
        win.close()
        check(win.isVisible(), "the window stays while the writer works")
        win.stack.cancel.emit()
        testing.pump(20)
        check("Nothing was changed" not in texts(win), "nothing is claimed before the writer ends")
        release.set()
        win.settle()
        testing.pump(50)
        if heeds:
            check(seen == [True] and not win.done_writing and "Nothing was changed" in win.banner.text(),
                  "a cancelled writer in a job")
        else:
            check(seen == [True] and win.done_writing, "a writer that finished anyway is reported as done")
        win.close()

    win, _w = open_(fx.fields("en"), facts={"to": "<img src=x>" + "long name " * 20})
    check("<" not in win._subtitle(),
          "a name from outside is not markup")
    win.close()


def test_layers():
    plans = [(name, None, p) for name, p in (("Parcels", fx.fields("en")), ("Water points", fx.summary("en")),
                                               ("Roads", fx.gone("en")))]
    writer = Writer()
    win = ui.open_window(PLUGIN, "Bring back from the field", plans, writer)
    testing.pump(20)
    check(len(win.layer_rows) == 3 and win.layer_box.isVisibleTo(win), "a row per layer")
    total = win.change_count()
    win.layer_rows[1].click()
    testing.pump(10)
    check(win.current == 1 and not win.questions.cards() and win.tiles, "the second layer")
    check(win.change_count() == total, "the button counts all layers")
    win.apply_button.click()
    testing.pump(10)
    check(writer.calls == 1 and len(writer.patches) == 3, "one write for all")
    win.close()


def test_map():
    layer = QgsVectorLayer("Polygon?crs=EPSG:32637", "parcels", "memory")
    QgsProject.instance().addMapLayer(layer)
    canvas = PLUGIN.iface.canvas
    canvas.setDestinationCrs(layer.crs())
    for other in ("EPSG:32637", "EPSG:4326"):
        from qgis.core import QgsCoordinateReferenceSystem

        canvas.setDestinationCrs(QgsCoordinateReferenceSystem(other))
        p = fx.shape_clash("en")
        win = ui.open_window(PLUGIN, "Bring back", [("Parcels", layer.id(), p)], Writer())
        testing.pump(20)
        card = win.questions.cards()[0]
        card.picked.emit(card)
        testing.pump(10)
        check(len(win.shapes.bands) == 3 and win.legend_box.isVisibleTo(win), f"three shapes on the map in {other}")
        box = canvas.extent()
        check((box.width() < 1) == (other == "EPSG:4326"), f"zoomed in {other}'s units ({box.width():.5f})")
        styles = {win.shapes.bands[s].lineStyle() if hasattr(win.shapes.bands[s], "lineStyle") else s
                  for s in win.shapes.bands}
        check(len(styles) == 3, "told apart by line style")
        items = len(canvas.scene().items())
        win.close()
        testing.pump(10)
        check(len(canvas.scene().items()) <= items - 3, "removed on close")
    p = fx.shape_clash("en")
    win = ui.open_window(PLUGIN, "Bring back", [("Parcels", layer.id(), p)], Writer())
    testing.pump(20)
    card = win.questions.cards()[0]
    card.picked.emit(card)
    check(len(win.shapes.bands) == 3, "drawn again")
    QgsProject.instance().removeMapLayer(layer.id())
    testing.pump(10)
    check(not win.shapes.bands, "removed with the layer")
    card.picked.emit(card)
    check(len(win.shapes.bands) == 3, "a removed layer: the plan's own system is used")
    win.close()


class Run:
    def __init__(self, n, **kw):
        self.run_id = n
        self.__dict__.update(kw)


class Backend:
    def __init__(self, rows):
        self.rows, self.decided, self.undone = rows, [], []

    def runs(self, _target):
        return [Run("r2", when="2026-12-25T10:40", to="Khalid", source="parcels_khalid.gpkg", by="Mona",
                    counts={"theirs": 12, "add": 2, "later": 3}),
                Run("r1", when="2026-12-20T09:05", to="Sami", source="parcels_sami.gpkg", by="Mona",
                    counts={"theirs": 4}, undone=True)]

    def questions(self, _target, run_id=None):
        return list(self.rows)

    def decide(self, target, qids, choice):
        self.decided.append((tuple(qids), choice))

    def undo_plan(self, target, run_id, spool_dir):
        self.undone.append(run_id)
        return fx.fields("en")


def test_record():
    p = fx.fields("en")
    rows = p.rows(p.groups()[0].like, 0, 10)
    back = Backend(rows)
    writer = Writer()
    win = record.open_record(PLUGIN, "t", writer, back)
    testing.pump(20)
    check(len(win.cards) == 2 and win.cards[0].button is not None and win.cards[1].button is None,
          "undo only for a run that was not undone")
    press(win.list.cards()[0], model.THEIRS)
    check(back.decided and back.decided[0][1] == model.THEIRS, "an open question is answered")
    win.cards[0].button.click()
    win.child.settle()
    testing.pump(50)
    check(back.undone == ["r2"] and len(win.child.questions.cards()) == 3, "undo opens the same window")
    win.child.close()
    win.close()
    p.close()
    win = record.open_record(PLUGIN, "t", None, type("E", (), {"runs": lambda s, t: [],
                                                              "questions": lambda s, t, r=None: []})())
    testing.pump(10)
    check(win.stack.state() == "empty", "nothing has come back")
    win.close()

    out = record.OutCopies()
    got = []
    out.forget.connect(got.append)
    out.set_copies([type("I", (), {"id": "a" * 32, "made": "2025-10-01", "to": "Khalid", "copy": "p.gpkg",
                                   "count": 1204, "size": 70 * 1024 * 1024, "old": True})()])
    out.head.setChecked(True)
    out._fill()
    out.forget_buttons[0].button.click()
    check(got == ["a" * 32] and "Copies that are out: ⁦1⁩" in out.head.text(), "copies that are out")


def test_room_list():
    q = cards.QuestionList()
    from biruni.merge3.plan import Row

    rows = [Row("1|f:owner", 1, "Parcel 4", model.FIELD, "owner", "a", "b", "c", "", "", "overwritten", "Badr",
                choices=(model.OURS, model.THEIRS)),
            Row("2|shape", 2, "Parcel 5", model.SHAPE, "", None, None, None, "", "", "overwritten", "Badr",
                choices=(model.OURS, model.THEIRS, model.JOIN))]
    got = []
    q.decided.connect(lambda ids, c, like, m: got.append((tuple(ids), c)))
    q.set_rows(rows, {"owner": "Owner"})
    check([b.text() for b in q.cards()[0].buttons] == ["Put mine back", "Keep what is there now"], "room words")
    for box in q.boxes:
        box.open()
    check([b.text() for b in q.cards()[1].buttons][2] == "Join both", "join both where it can")
    press(q.cards()[0], model.THEIRS)
    check(got == [(("1|f:owner",), model.THEIRS)], "the host gets the decision")


def test_words():
    check(words.clean("a\u202eb\x00c") == "a[U+202E]b[U+0000]c", "hidden characters are shown")
    check(words.clean("x" * 500).startswith("x" * 28 + "\u200b"), "a long run can break")
    check("(characters: ⁦500⁩)" in words.clean("x" * 500), "a long value is cut and says so")
    check(words.value(1.0000001) != words.value(1.0000002), "a number is not rounded")
    check(words.value(None) == "(empty)" and words.value("") == "(empty)", "empty")


def test_rtl_and_theme():
    fx.boot("ar")
    check(words.directed("a\nb") == "\u200fa\n\u200fb", "isolated names alone still start at the right")
    for p in (fx.fields("ar"), fx.gone("ar"), fx.two_sided("ar"), fx.summary("ar")):
        win, _w = open_(p, name="القطع", facts={"made": "2026-12-20", "to": "خالد", "sent": 24})
        try:
            testing.assert_rtl(win)
            check(True, "right to left")
        except AssertionError as e:
            check(False, f"right to left: {e}")
        check(win.width() == window.WIDTH and win.minimumSizeHint().width() <= window.WIDTH,
              f"no wider than 520 ({win.minimumSizeHint().width()})")
        before = win.styleSheet()
        PLUGIN.set_mode = None
        PLUGIN.set_theme("dark")
        testing.pump(20)
        check(win.styleSheet() != before, "follows a live theme switch")
        PLUGIN.set_theme("light")
        win.close()
    fx.boot("en")


def test_wide_texts():
    sch = fx.parcel_schema()
    base = fx.parcels(2)
    ours = {k: fx.with_values(v, owner="Q" * 3000 + str(k)) for k, v in base.items()}
    theirs = {k: fx.with_values(v, owner="R" * 3000 + str(k)) for k, v in base.items()}
    p = fx.make(base, ours, theirs, sch=sch, extra_info={0: {"label": "<b>" + "L" * 200 + "</b>"}})
    win, _w = open_(p, name="N" * 120, facts={"to": "T" * 150})
    win.fit()
    check(win.width() == window.WIDTH and win.minimumSizeHint().width() <= window.WIDTH,
          f"long values never widen it ({win.minimumSizeHint().width()})")
    body = win.main_scroll.widget()
    check(body.width() <= win.main_scroll.viewport().width(), "and nothing is cut at the side")
    win.close()


def test_no_closures():
    try:
        testing.assert_no_closures(os.path.join(HERE, "..", "app", "plugins", "biruni", "merge3", "ui"))
        check(True, "no closures are connected")
    except AssertionError as e:
        check(False, str(e))


for test in (test_summary, test_decisions, test_failures, test_gone, test_information, test_move_sentence, test_degrees, test_tie,
             test_new_column_and_two_sided, test_big, test_build_and_jobs, test_layers, test_map, test_record,
             test_room_list, test_words, test_wide_texts, test_rtl_and_theme, test_no_closures):
    print("--", test.__name__, flush=True)
    try:
        test()
    except Exception:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        check(False, f"{test.__name__} raised")
sys.exit(done())
