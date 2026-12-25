"""The window that stays beside the map when work comes back: what will be applied, what needs a decision, the three
shapes of one feature on the map, and one button.

``MergeWindow(plugin, title, plans, apply, facts)``

* ``plans``: [(name, layer id or None, plan.Plan)], or a callable ``build(feedback) -> that list`` that is run in a
  background job (the window shows progress and Cancel while it compares). The window owns the plans and closes
  them when it closes.
* ``apply(plans, feedback) -> result``: writes. With ``facts["background"]`` it runs in a job (an OGR writer);
  without, on the window thread (the sliced edit-buffer writer, which keeps the window alive itself).
* ``facts`` (all optional): ``made`` (ISO date), ``to``, ``sent`` (count), ``names`` ({column: alias}),
  ``background``, ``line`` (one more line under the title), ``kept`` (a sentence about where the old state is),
  ``undo(result)``, ``questions(result)``, ``on_error(text)`` (the comparison failed: the caller may use the previous
  way).

Jobs and their limits: comparing = ``build`` (the caller's; cancellable); counting what the answers amount to =
``Plan.patch`` (in a job above ``SMALL`` items; not cancellable, about 4 s for 100,000 changes); writing = ``apply``.
A plan is used by one thread at a time: while a job holds it, nothing in the window touches it."""
import logging
import math
import os
import threading

from qgis.core import QgsCoordinateReferenceSystem, QgsFeedback, QgsUnitTypes, Qgis
from qgis.PyQt.QtCore import QEvent, QPoint, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QGuiApplication, QPainter, QPen
from qgis.PyQt.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                                 QStackedWidget, QVBoxLayout, QWidget)

from ... import widgets
from ...i18n import tr
from ...project_ui.base import KitDialog, button, main_window, path_text
from ...safe_text import shown as safe_shown
from ...ui_kit import safe, tokens as tk
from ...ui_kit.banner import Banner
from ...ui_kit.dialogs import screen_room
from ...ui_kit.jobs import JobRunner
from ...ui_kit.states import LOADING, StateStack
from .. import Cancelled, Refused, model
from . import cards, mapview, style, words
from .cards import Options, QuestionList, RowButton, clear_layout, plain

_log = logging.getLogger("biruni.merge3")
WIDTH = 520
HEIGHT = 760
SMALL = 3000                # items: below this the counting is done at once
TILE_PAGE = 20
_INFO_KINDS = (model.NOT_ALLOWED, model.UNREADABLE, model.HEIGHTS, model.PARTS, model.OTHER_SYSTEM, model.NO_BASE,
               model.NEW_COLUMN, model.CHILD_OF_NEW)


def _tiles():
    """(count key, big words, small words) in the order of the plan's mockup."""
    return (("theirs", tr("Changed in the copy only"), tr("will be applied")),
            ("ours", tr("Changed here only"), tr("stays")),
            ("both_same", tr("The same change on both sides"), tr("nothing to do")),
            ("joined", tr("Changed on both sides and joined"), tr("will be applied")),
            ("add", tr("New in the copy"), tr("will be added")),
            ("missing", tr("Not in the copy"), tr("see below")))


def metres_per_unit(crs_wkt, latitude=None):
    """How many metres one unit of this system is, near ``latitude`` for degrees. 1.0 when the system is unknown."""
    crs = QgsCoordinateReferenceSystem.fromWkt(crs_wkt) if crs_wkt else QgsCoordinateReferenceSystem()
    if not crs.isValid():
        return 1.0
    if crs.isGeographic():
        lat = max(-85.0, min(85.0, latitude or 0.0))
        return 111320.0 * math.sqrt(math.cos(math.radians(lat)))
    return QgsUnitTypes.fromUnitToUnitFactor(crs.mapUnits(), Qgis.DistanceUnit.Meters) or 1.0


def _info_questions(plan, groups):
    """Open questions that offer nothing to decide."""
    n = 0
    for g in groups:
        if g.kind not in _INFO_KINDS:
            continue
        for at in range(0, g.count, 500):
            n += sum(1 for r in plan.rows(g.like, at, 500)
                     if not r.choice and model.THEIRS not in r.choices and model.JOIN not in r.choices)
    return n


class _Held:
    """Keeps the plans alive while a job reads them, and closes them when both are done with them."""

    def __init__(self):
        self.lock = threading.Lock()
        self.busy = 0
        self.closing = False
        self.plans = []
        self.closed = None          # called once, after the plans are closed

    def start(self):
        with self.lock:
            self.busy += 1

    def end(self):
        with self.lock:
            self.busy -= 1
            if self.closing and not self.busy:
                self._close()

    def close(self):
        with self.lock:
            self.closing = True
            if not self.busy:
                self._close()

    def _close(self):
        for plan in self.plans:
            try:
                plan.close()
            except Exception:  # noqa: BLE001 - a file that cannot be removed is left for the temp folder
                _log.warning("merge3: a plan could not be closed", exc_info=True)
        self.plans = []
        done, self.closed = self.closed, None
        if callable(done):
            try:
                done()
            except Exception:  # noqa: BLE001
                _log.warning("merge3: what was to follow the window's closing failed", exc_info=True)


def _count_work(args, feedback):
    """Worker: ``Plan.patch`` of each plan (and the questions without a choice, the first time)."""
    held, plans, first = args
    try:
        out = []
        for plan in plans:
            patch = plan.patch()
            info = _info_questions(plan, plan.groups()) if first else None
            out.append((len(patch.sets) + len(patch.adds) + len(patch.dels), plan.open(), info))
        return out
    finally:
        held.end()


def _build_work(args, feedback):
    """Worker: the caller's comparison; its refusals are results, not error texts."""
    held, build = args
    try:
        try:
            plans = list(build(feedback) or [])
        except Refused as e:
            return "refused", e
        except Cancelled:
            return "cancelled", None
        held.plans.extend(p for _n, _l, p in plans)
        return "plans", plans
    finally:
        held.end()


def _apply_work(args, feedback):
    held, apply, plans = args
    try:
        try:
            return "done", apply(plans, feedback)
        except Refused as e:
            return "refused", e
        except Cancelled:
            return "cancelled", None
    finally:
        held.end()


def _apply_apart(args, feedback):
    """The writer in a job, with a feedback of its own: cancelling asks the writer only, so the job's result still
    arrives and the window says what really happened."""
    held, apply, plans, own = args
    own.progressChanged.connect(feedback.setProgress)
    return _apply_work((held, apply, plans), own)


class Tile(QPushButton):
    pressed_key = pyqtSignal(str)

    def __init__(self, key, number, text, hint, parent=None):
        super().__init__(parent)
        self.key = key
        self.setObjectName("Tile")
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        col = QVBoxLayout(self)
        col.setContentsMargins(10, 8, 10, 8)
        col.setSpacing(1)
        for w in (plain(words.count(number), "TileNumber", False), plain(text, "TileText"), plain(hint, "TileHint")):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            col.addWidget(w)
        col.addStretch(1)
        self.setAccessibleName(f"{number} {text}")
        self.clicked.connect(self._emit)

    def _emit(self, _checked=False):
        self.pressed_key.emit(self.key)

    def sizeHint(self):
        return self.layout().sizeHint()

    def minimumSizeHint(self):
        return self.layout().minimumSize()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self.layout().totalHeightForWidth(width)


class Legend(QWidget):
    """The three line styles with their names, painted as they are drawn on the map."""

    SAMPLE = 26

    def __init__(self, parent=None, labels=None):
        super().__init__(parent)
        labels = labels or (tr("Here"), tr("In the copy"), tr("When the copy was made"))
        self.items = tuple(zip((style.HERE, style.THEIRS, style.BASE), labels))
        self.setMinimumHeight(20)

    def paintEvent(self, _event):
        t = tk.ambient(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fm = p.fontMetrics()
        rtl = self.isRightToLeft()
        x = self.width() if rtl else 0
        step = -1 if rtl else 1
        y = self.height() // 2
        for side, text in self.items:
            _token, pen, width = style.LINES[side]
            p.setPen(QPen(style.line_color(t, side), width, pen, Qt.PenCapStyle.RoundCap))
            p.drawLine(x + step * 2, y, x + step * self.SAMPLE, y)
            x += step * (self.SAMPLE + 6)
            w = fm.horizontalAdvance(text)
            p.setPen(QColor(t["text"]))
            p.drawText(x - w if rtl else x, y + (fm.ascent() - fm.descent()) // 2, text)
            x += step * (w + 18)


class LayerRow(QPushButton):
    pressed_at = pyqtSignal(int)

    def __init__(self, at, name, note, parent=None):
        super().__init__(parent)
        self.at = at
        self.setObjectName("Tile")
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 5, 10, 5)
        self.name = plain(words.name(name), "Headline")
        self.note = plain(note, "TileHint", False)
        for w in (self.name, self.note):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(self.name, 1)
        lay.addWidget(self.note)
        self.clicked.connect(self._emit)

    def _emit(self, _checked=False):
        self.pressed_at.emit(self.at)

    def sizeHint(self):
        return self.layout().sizeHint()

    def minimumSizeHint(self):
        return self.layout().minimumSize()


class MergeWindow(KitDialog):
    applied = pyqtSignal(object)          # the result of ``apply``

    def __init__(self, plugin, title, plans, apply, facts=None, parent=None):
        self.facts = dict(facts or {})
        self._apply = apply
        self._held = _Held()
        self._held.closed = self.facts.get("closed")
        self.plans = []
        self.summary = []          # per plan: [changes, open, information]
        self.current = 0
        self.result_value = None
        self.done_writing = False
        self._writing = None       # the feedback of a write on this thread
        self._counting = False
        self._job = ""
        super().__init__(plugin, "BiruniMerge", title, "arrows-exchange", self._subtitle(), parent, width=WIDTH)
        self.runner = JobRunner(self, debounce_ms=0)
        self.runner.done.connect(self._job_done)
        self.runner.failed.connect(self._job_failed)
        self.runner.progress.connect(self._job_progress)
        canvas = None
        try:
            canvas = plugin.iface.mapCanvas()
        except Exception:  # noqa: BLE001 - a host without a map
            pass
        self.shapes = mapview.Shapes(canvas, self) if canvas is not None else None
        self._build_body()
        self.finish()
        if callable(plans):
            self._build = plans
            self._start_build()
        else:
            self._held.plans.extend(p for _n, _l, p in plans)
            self.set_plans(list(plans))

    def _subtitle(self):
        f = self.facts
        parts = []
        if f.get("made") and f.get("to"):
            parts.append(tr("Copy made on {date} for {name}").format(date=words.when(f["made"]),
                                                                     name=words.name(f["to"])))
        elif f.get("made"):
            parts.append(tr("Copy made on {date}").format(date=words.when(f["made"])))
        elif f.get("to"):
            parts.append(tr("From {name}").format(name=words.name(f["to"])))
        if f.get("sent") is not None:
            parts.append(tr("Features sent: {n}").format(n=words.count(f["sent"])))
        # the header shows a cut line in a tooltip, which would read "<...>" in a name as rich text
        return words.directed(" · ".join(parts).replace("<", "‹"))

    # ---- layout ------------------------------------------------------------------------------------------------
    def _build_body(self):
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(0)
        self.stack = StateStack()
        self.stack.cancel.connect(self._cancel_job)
        self.body.addWidget(self.stack, 1)

        self.layer_box = QWidget()
        self.layer_box.setObjectName("MergeBody")
        self.layer_lay = QVBoxLayout(self.layer_box)
        self.layer_lay.setContentsMargins(18, 10, 18, 4)
        self.layer_lay.setSpacing(4)
        self.layer_box.hide()
        self.stack.content_layout.addWidget(self.layer_box)

        self.pages = QStackedWidget()
        self.stack.content_layout.addWidget(self.pages, 1)
        self.main_scroll, self.main = self._scroll_page()
        self.list_scroll, self.list_page = self._scroll_page()
        self.pages.addWidget(self.main_scroll)
        self.pages.addWidget(self.list_scroll)

        self.banner = Banner("success", "")
        self.banner.hide()
        self.main.addWidget(self.banner)
        _plain_banner(self.banner)
        self.after = QWidget()
        row = QHBoxLayout(self.after)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.undo_button = button(tr("Undo"), "Secondary", self._undo)
        self.questions_button = button(tr("Open the questions"), "Secondary", self._open_questions)
        row.addWidget(self.undo_button)
        row.addWidget(self.questions_button)
        row.addStretch(1)
        self.after.hide()
        self.main.addWidget(self.after)
        self.line = plain(self.facts.get("line", ""), "Hint")
        self.line.setVisible(bool(self.facts.get("line")))
        self.main.addWidget(self.line)
        self.mode_line = plain("", "Hint")
        self.mode_line.hide()
        self.main.addWidget(self.mode_line)
        self.tile_box = QWidget()
        self.tile_grid = QGridLayout(self.tile_box)
        self.tile_grid.setContentsMargins(0, 0, 0, 0)
        self.tile_grid.setSpacing(8)
        self.main.addWidget(self.tile_box)
        self.headline = plain("", "Headline")
        self.main.addWidget(self.headline)
        self.questions = QuestionList()
        self.questions.decided.connect(self._decided)
        self.questions.picked.connect(self._picked)
        self.main.addWidget(self.questions)
        self.main.addStretch(1)

        self.legend = Legend()
        holder = QWidget()
        holder.setObjectName("MergeBody")
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(18, 6, 18, 6)
        hl.addWidget(self.legend)
        self.legend_box = holder
        holder.hide()
        self.body.addWidget(holder)
        self.open_line = plain("", "Hint")
        box = QWidget()
        box.setObjectName("MergeBody")
        bl = QVBoxLayout(box)
        bl.setContentsMargins(18, 4, 18, 8)
        bl.addWidget(self.open_line)
        self.open_box = box
        box.hide()
        self.body.addWidget(box)

        self.cancel_button = button(tr("Cancel"), "Secondary", self.close)
        self.apply_button = button(tr("Apply"), "Primary", self._apply_clicked)
        self.apply_button.setEnabled(False)
        self.foot(end=[self.cancel_button, self.apply_button])

    def _scroll_page(self):
        scroll = QScrollArea()
        scroll.setObjectName("MergeScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("MergeBody")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(18, 12, 18, 12)
        lay.setSpacing(12)
        scroll.setWidget(inner)
        scroll.viewport().setAutoFillBackground(False)
        inner.setAutoFillBackground(False)
        return scroll, lay

    def themed(self, t):
        qss = self.styleSheet() + style.part_qss(t, self._name)
        self.setStyleSheet(qss)
        if hasattr(self, "legend"):
            self.legend.update()

    def fit(self):
        """One width, and the height of the screen it is on at most: the body scrolls."""
        self.setMinimumHeight(0)
        self.resize(WIDTH, min(HEIGHT, screen_room(self)))

    def place_beside_map(self):
        mw = main_window(self.plugin)
        if mw is None or not mw.isVisible():
            return
        screen = (mw.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        frame = mw.frameGeometry()
        right_to_left = QApplication.layoutDirection() == Qt.LayoutDirection.RightToLeft
        x = frame.left() + 8 if right_to_left else frame.right() - self.width() - 8
        x = max(screen.left(), min(x, screen.right() - self.width()))
        y = max(screen.top(), screen.top() + (screen.height() - self.height() - cards.PAGE_ROWS * 6) // 2)
        self.move(x, y)

    def _covered(self):
        """The parts of the map's width this window lies over: (at the left, at the right)."""
        canvas = self.shapes.canvas
        if not self.isVisible() or not canvas.isVisible() or canvas.width() <= 0:
            return 0.0, 0.0
        left = canvas.mapToGlobal(QPoint(0, 0)).x()
        right = left + canvas.width()
        mine = self.frameGeometry()
        a, b = max(left, mine.left()), min(right, mine.right() + 1)
        if b <= a:
            return 0.0, 0.0
        share = (b - a) / canvas.width()
        return (share, 0.0) if (a + b) / 2 < (left + right) / 2 else (0.0, share)

    # ---- loading -----------------------------------------------------------------------------------------------
    def _start_build(self):
        self._job = "build"
        self.stack.show_loading(tr("Comparing the copy with the main file…"), True)
        self.apply_button.hide()
        self._held.start()
        self.runner.submit(_build_work, (self._held, self._build))

    def set_plans(self, plans):
        self.plans = plans
        self._facts_from(plans)
        self.summary = [[0, p.open(), 0] for _n, _l, p in plans]
        self.stack.show_content()
        self.apply_button.show()
        self._fill_layers()
        self.show_plan(0)
        self._count(first=True)

    def _facts_from(self, plans):
        """What is only known once the copy has been read: the title's second line and the roads' notes."""
        try:
            after = self.facts.get("after_build")
            if callable(after):
                self.facts.update(after(plans))
                self.header.set_text(self.windowTitle(), self._subtitle())
            lines = [self.facts["line"]] if self.facts.get("line") else []
            for _n, _l, plan in plans:
                for text, values in getattr(plan, "notes", ()):
                    line = tr(text).format(**{k: words.name(v) for k, v in values.items()})
                    if line not in lines:
                        lines.append(line)
            self.line.setText(words.directed("\n".join(lines)))
            self.line.setVisible(bool(lines))
        except Exception:  # noqa: BLE001 - a note that cannot be said never stops the window
            _log.warning("merge3: the notes of a comparison could not be shown", exc_info=True)

    def _size(self):
        total = 0
        for _n, _l, p in self.plans:
            total += sum(v for k, v in p.counts.items() if k != "same")
        return total

    def _nothing(self):
        return all(not any(v for k, v in p.counts.items() if k != "same") and not p.column_counts
                   for _n, _l, p in self.plans)

    def _fill_layers(self):
        clear_layout(self.layer_lay)
        self.layer_rows = []
        self.layer_box.setVisible(len(self.plans) > 1)
        if len(self.plans) < 2:
            return
        for at, (name, _lid, plan) in enumerate(self.plans):
            row = LayerRow(at, name, self._layer_note(at, plan))
            row.pressed_at.connect(self.show_plan)
            self.layer_lay.addWidget(row)
            self.layer_rows.append(row)

    def _layer_note(self, at, plan):
        changes = sum(plan.counts.get(k, 0) for k in ("theirs", "joined", "add", "missing"))
        asks = max(0, self.summary[at][1] - self.summary[at][2])
        return tr("Changes: {a} · Questions: {b}").format(a=words.count(changes), b=words.count(asks))

    def show_plan(self, at):
        """Show the layer at ``at`` (one plan: always 0)."""
        if not self.plans:
            return
        self.current = at
        for row in getattr(self, "layer_rows", []):
            row.setChecked(row.at == at)
        if self.shapes is not None:
            self.shapes.clear()
        self.legend_box.hide()
        self.pages.setCurrentWidget(self.main_scroll)
        _name, layer_id, plan = self.plans[at]
        mode = getattr(plan, "mode", "ticket")
        text = ""
        if mode == "two-sided":
            text = tr("There is no record of what was sent, so it is not known which side changed each value. "
                      "Nothing is chosen for you.")
        elif mode == "feature":
            text = tr("This copy was made by an older version of Biruni: each feature that changed on both sides is "
                      "asked about column by column.")
        self.mode_line.setText(text)
        self.mode_line.setVisible(bool(text))
        self._fill_tiles(plan)
        self._groups = plan.groups()
        options = Options(self._names(layer_id), plan.schema, self._scale(plan, self._groups),
                          bool(getattr(plan.source, "partial", False)), self.done_writing)
        self.questions.set_groups(self._groups, plan.rows, options)
        widgets.rtl_labels(self)
        self._refresh_counts()
        if self._nothing():
            self.stack.show_empty("check", tr("The copy has no changes. Nothing was changed."))
            self.apply_button.hide()
            self.cancel_button.setText(tr("Close"))

    def _names(self, layer_id):
        out = {}
        layer = safe.layer(layer_id)
        if layer is not None:
            for i, field in enumerate(layer.fields()):
                out[field.name()] = layer.attributeDisplayName(i)
        out.update(self.facts.get("names") or {})
        return out

    def _scale(self, plan, groups):
        schema = plan.schema
        wkt = schema.crs if schema is not None else ""
        latitude = None
        crs = QgsCoordinateReferenceSystem.fromWkt(wkt) if wkt else None
        if crs is not None and crs.isValid() and crs.isGeographic():
            for g in groups:
                if g.moved_max > 0:
                    rows = plan.rows(g.like, 0, 1)
                    wkbs = plan.shapes(rows[0].key) if rows else ()
                    for data in wkbs:
                        if data:
                            from qgis.core import QgsGeometry

                            geom = QgsGeometry()
                            geom.fromWkb(data)
                            latitude = geom.boundingBox().center().y()
                            break
                    break
        return metres_per_unit(wkt, latitude)

    def _fill_tiles(self, plan):
        clear_layout(self.tile_grid)
        self.tiles = []
        shown = [(k, t, h) for k, t, h in _tiles() if plan.counts.get(k, 0)]
        if len(shown) == 1:
            cols = 1
        elif len(shown) in (2, 4):
            cols = 2
        else:
            cols = 3
        for i, (key, text, hint) in enumerate(shown):
            tile = Tile(key, plan.counts[key], text, hint)
            tile.pressed_key.connect(self.show_tile)
            self.tile_grid.addWidget(tile, i // cols, i % cols)
            self.tiles.append(tile)
        for c in range(3):
            self.tile_grid.setColumnStretch(c, 1 if c < cols else 0)
        self.tile_box.setVisible(bool(shown))

    # ---- counting ----------------------------------------------------------------------------------------------
    def _count(self, first=False):
        """What the answers so far amount to (``Plan.patch``): at once for a small plan, else in a job."""
        plans = [p for _n, _l, p in self.plans]
        if not plans:
            return
        self._held.start()
        if self._size() <= SMALL:
            self._counted(_count_work((self._held, plans, first), None), first)
            return
        self._counting = True
        self._first_count = first
        self._job = "count"
        self._set_busy(True)
        self.runner.submit(_count_work, (self._held, plans, first))

    def _counted(self, got, first):
        for at, (changes, open_, info) in enumerate(got):
            self.summary[at][0] = changes
            self.summary[at][1] = open_
            if first:
                self.summary[at][2] = info
        self._counting = False
        for row in getattr(self, "layer_rows", []):
            row.note.setText(self._layer_note(row.at, self.plans[row.at][2]))
        self._refresh_counts()

    def _set_busy(self, on):
        """While a job reads the plans nothing may touch them."""
        for w in (self.questions, self.tile_box, self.layer_box, self.list_scroll):
            w.setEnabled(not on)
        if on:
            self.apply_button.setEnabled(False)
            self.apply_button.setText(tr("Counting…"))

    def open_questions(self):
        return sum(max(0, s[1] - s[2]) for s in self.summary)

    def change_count(self):
        return sum(s[0] for s in self.summary)

    def _refresh_counts(self):
        if self.done_writing or not self.summary or self._counting:
            return
        asks = self.open_questions()
        _name, _lid, plan = self.plans[self.current]
        here = max(0, self.summary[self.current][1] - self.summary[self.current][2])
        any_question = sum(g.count for g in self._groups if g.kind != model.NOT_IN_COPY) > self.summary[self.current][2]
        if here:
            self.headline.setText(tr("Needs your decision: {n}").format(n=words.count(here)))
        elif any_question:
            self.headline.setText(tr("Every question has an answer."))
        else:
            self.headline.setText(tr("Nothing needs your decision."))
        changes = self.change_count()
        if changes == 1:
            self.apply_button.setText(tr("Apply 1 change"))
        elif changes:
            self.apply_button.setText(tr("Apply {n} changes").format(n=words.count(changes)))
        elif asks:
            self.apply_button.setText(tr("Keep the questions for later"))
        else:
            self.apply_button.setText(tr("Apply"))
        # an undo with nothing left to write is still finished here: its features are already back
        settles = any(getattr(p, "settles", False) for _n, _l, p in self.plans)
        self.apply_button.setEnabled(bool(changes or asks or settles) and self._apply is not None)
        self.open_line.setText(tr("Questions left open: {n}. The main file's values stay until you decide, here or "
                                  "later from “What came back”.").format(n=words.count(asks)) if asks else "")
        self.open_box.setVisible(bool(asks))

    # ---- answers -----------------------------------------------------------------------------------------------
    def _decided(self, qids, choice, like, min_move):
        if self.done_writing or self._counting:
            return
        try:
            plan = self.plans[self.current][2]
            if like:
                plan.answer(choice, like=like, min_move=min_move)
            else:
                plan.answer(choice, qids=qids)
            self._groups = plan.groups()
            self.questions.update_groups(self._groups)
            self._count()
        except Exception:  # noqa: BLE001 - a slot: say it, keep the window
            _log.exception("merge3: an answer could not be kept")
            self._say("danger", tr("The decision could not be kept."))

    def _picked(self, row):
        """Draw the three shapes of a row and zoom to them."""
        if self.shapes is None or self._counting or row.kind == model.NEW_COLUMN:
            return
        try:
            _name, layer_id, plan = self.plans[self.current]
            base, ours, theirs = plan.shapes(row.key)
            crs = plan.schema.crs if plan.schema is not None else ""
            drawn = self.shapes.show(base, ours, theirs, layer_id, crs, covered=self._covered())
            self.legend_box.setVisible(drawn)
        except Exception:  # noqa: BLE001
            _log.warning("merge3: the shapes could not be shown", exc_info=True)

    # ---- the lists behind the tiles ------------------------------------------------------------------------------
    def show_tile(self, key, offset=0):
        if self._counting or not self.plans:
            return
        try:
            self._tile_page(key, offset)
        except Exception:  # noqa: BLE001
            _log.exception("merge3: the list could not be shown")

    def _tile_page(self, key, offset):
        _name, layer_id, plan = self.plans[self.current]
        names, schema = self._names(layer_id), plan.schema
        total = plan.counts.get(key, 0)
        clear_layout(self.list_page)
        head = QHBoxLayout()
        back = button(tr("Back"), "Secondary", self.back)
        head.addWidget(back)
        title = next((t for k, t, _h in _tiles() if k == key), "")
        head.addWidget(plain(title, "Headline"), 1)
        self.list_page.addLayout(head)
        self.list_key = key
        self.list_rows = []
        if key == "missing":
            # deletions are questions already answered: their rows come from that group
            likes = [g for g in plan.groups() if g.kind == model.NOT_IN_COPY]
            rows = plan.rows(likes[0].like, offset, TILE_PAGE) if likes else []
            total = likes[0].count if likes else 0
        else:
            rows = plan.rows("#" + key, offset, TILE_PAGE)
        for row in rows:
            if key == "theirs":
                detail = words.changes(row.ours or row.base, row.theirs, names, schema)
            elif key in ("joined", "both_same"):
                here = words.changes(row.base, row.ours, names, schema)
                there = words.changes(row.base, row.theirs, names, schema)
                detail = [tr("{field}: {value}").format(field=tr("Here"), value=x) for x in here]
                detail += [tr("{field}: {value}").format(field=tr("In the copy"), value=x) for x in there]
            elif key == "add":
                detail = words.contents(row.theirs, names, schema, 4)
            elif key == "ours":
                detail = words.changes(row.base, row.ours, names, schema)
            else:
                detail = words.contents(row.base or row.ours, names, schema, 3)
            item = RowButton(row, words.name(row.label), detail)
            item.picked.connect(self._pick_item)
            self.list_page.addWidget(item)
            self.list_rows.append(item)
        pager = cards.Pager(TILE_PAGE)
        pager.set(offset, total)
        pager.moved.connect(self._tile_move)
        self.list_page.addWidget(pager)
        self.list_page.addStretch(1)
        widgets.rtl_labels(self)
        self.pages.setCurrentWidget(self.list_scroll)

    def _tile_move(self, offset):
        self.show_tile(self.list_key, offset)

    def _pick_item(self, item):
        for other in self.list_rows:
            other.set_selected(other is item)
        self._picked(item.row)

    def back(self, _checked=False):
        self.pages.setCurrentWidget(self.main_scroll)

    # ---- writing -----------------------------------------------------------------------------------------------
    def _apply_clicked(self, _checked=False):
        if self._apply is None or self.done_writing or self._counting or self._job == "apply":
            return
        self.pages.setCurrentWidget(self.main_scroll)
        ready = self.facts.get("ready")
        why = ready() if callable(ready) else ""
        if why:
            self._say("warning", why)
            return
        if self.facts.get("background"):
            self._job = "apply"
            self._set_writing(True)
            self._writing = QgsFeedback()
            self.stack.show_loading(tr("Writing the changes…"), True)
            self._held.start()
            self.runner.submit(_apply_apart, (self._held, self._apply, list(self.plans), self._writing))
            return
        self._job = "apply"
        self._set_writing(True)
        self._writing = QgsFeedback()
        self.stack.show_loading(tr("Writing the changes…"), True)
        QApplication.processEvents()
        self._held.start()
        try:
            got = _apply_work((self._held, self._apply, list(self.plans)), self._writing)
        except Exception as e:  # noqa: BLE001 - the writer rolled back
            _log.exception("merge3: writing failed")
            self._write_failed(str(e))
            return
        finally:
            self._writing = None
        self._write_ended(got)

    def _set_writing(self, on):
        self.apply_button.setEnabled(not on)
        self.cancel_button.setEnabled(not on)

    def _write_ended(self, got):
        how, value = got
        self._job, self._writing = "", None
        self.stack.show_content()
        self._set_writing(False)
        if how == "refused":
            self._say("danger", _refusal(value))
            self._refresh_counts()
            return
        if how == "cancelled":
            self._say("warning", tr("Cancelled. Nothing was changed."))
            self._refresh_counts()
            return
        asks = self.open_questions()
        written = self.change_count()
        self.done_writing = True
        self.result_value = value
        text = [tr("Done. Changes written: {n}.").format(n=words.count(written))]
        backup = getattr(value, "backup", None)
        if backup:
            text.append(tr("The file as it was is kept beside it: {f}.").format(f=words.fmt.isolate(os.path.basename(backup))))
            self.banner.setToolTip(safe_shown(path_text(backup)))
        if self.facts.get("kept"):
            text.append(self.facts["kept"])
        if asks:
            text.append(tr("Questions left open: {n}.").format(n=words.count(asks)))
        warnings = value.get("warnings") if isinstance(value, dict) else getattr(value, "warnings", None)
        said = [_warning(w) for w in warnings or ()]
        self._say("warning" if said else "success", " ".join(text + list(dict.fromkeys(said))))
        self.undo_button.setVisible(callable(self.facts.get("undo")) and getattr(value, "run_id", True) != "")
        self.questions_button.setVisible(bool(asks) and callable(self.facts.get("questions")))
        self.after.setVisible(not self.undo_button.isHidden() or not self.questions_button.isHidden())
        for w in (self.tile_box, self.headline, self.questions, self.open_box, self.legend_box, self.mode_line,
                  self.line, self.apply_button, self.layer_box):
            w.hide()
        if self.shapes is not None:
            self.shapes.clear()
        self.cancel_button.setText(tr("Close"))
        self.applied.emit(value)

    def _write_failed(self, why):
        self._job, self._writing = "", None
        self.stack.show_content()
        self._set_writing(False)
        self._refresh_counts()
        self._say("danger", tr("The changes could not be written: {reason} Nothing was changed.").format(
            reason=words.clean(why, 300)))

    def _say(self, kind, text):
        self.banner.set_kind(kind)
        self.banner.set_text(text)
        self.banner.show()
        self.main_scroll.verticalScrollBar().setValue(0)

    def show_refused(self, error):
        """The file was refused: one sentence, nothing else to do."""
        self.stack.show_content()
        for w in (self.tile_box, self.headline, self.questions, self.open_box, self.legend_box, self.apply_button,
                  self.layer_box, self.mode_line):
            w.hide()
        self.cancel_button.setText(tr("Close"))
        self._say("danger", _refusal(error))

    def _undo(self, _checked=False):
        try:
            self.facts["undo"](self.result_value)
        except Exception:  # noqa: BLE001
            _log.exception("merge3: undo failed")
            self._say("danger", tr("The run could not be undone."))

    def _open_questions(self, _checked=False):
        try:
            self.facts["questions"](self.result_value)
        except Exception:  # noqa: BLE001
            _log.exception("merge3: the questions could not be opened")

    # ---- jobs --------------------------------------------------------------------------------------------------
    def _job_progress(self, _gen, fraction):
        if self.stack.state() == LOADING and self._job in ("build", "apply"):
            text = tr("Comparing the copy with the main file…") if self._job == "build" else tr("Writing the changes…")
            self.stack.show_loading(tr("{text} {percent}%").format(
                text=text, percent=words.fmt.isolate(str(int(fraction * 100)))), True)

    def _job_done(self, _gen, result):
        try:
            job, self._job = self._job, ""
            if job == "count":
                self._set_busy(False)
                self._counted(result, self._first_count)
            elif job == "build":
                how, value = result
                if how == "plans":
                    self.set_plans(value)
                elif how == "refused":
                    self.show_refused(value)
                else:
                    self.close()
            elif job == "apply":
                self._write_ended(result)
        except Exception:  # noqa: BLE001 - a slot
            _log.exception("merge3: the window could not take the result of a job")

    def _job_failed(self, _gen, error):
        try:
            job, self._job = self._job, ""
            _log.error("merge3: the %s job failed: %s", job, error)
            if job == "apply":
                self._write_failed(error)
            elif job == "count":
                self._set_busy(False)
                self._counting = False
                self.stack.show_error(tr("The comparison could not be read. Nothing was changed."), False)
            elif job == "build":
                on_error = self.facts.get("on_error")
                if callable(on_error):
                    self.close()
                    on_error(error)
                else:
                    self.stack.show_error(tr("The copy could not be compared. Nothing was changed."), False)
        except Exception:  # noqa: BLE001
            _log.exception("merge3: a failed job could not be reported")

    def _cancel_job(self):
        if self._writing is not None:
            self._writing.cancel()
        elif self._job == "build":
            self.runner.cancel()
            self.close()

    # ---- closing -----------------------------------------------------------------------------------------------
    def reject(self):
        if self._writing is not None:       # the writer must finish or be cancelled first
            return
        super().reject()

    def closeEvent(self, event):
        if self._writing is not None:
            event.ignore()
            return
        super().closeEvent(event)

    def stopped(self):
        if self._writing is not None:       # the program is unloading the window
            self._writing.cancel()
        if self.shapes is not None:
            self.shapes.teardown()
        self._held.close()

    def changeEvent(self, event):
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "legend"):
            self.legend.update()
        super().changeEvent(event)


def _warning(warning):
    """The sentence for a writer's note that something after the write failed."""
    if str(warning).startswith("record"):
        return tr("The changes are written, but their record could not be saved. It is completed the next time this "
                  "copy is brought back.")
    if str(warning).startswith("history"):
        return tr("The changes are written, but the history of the file could not be updated.")
    return words.clean(str(warning), 300)


def _refusal(error):
    """The refusal's sentence; it says once that nothing was changed."""
    reason = words.refused(error)
    if tr("Nothing was changed.") in reason:
        return reason
    return tr("{reason} Nothing was changed.").format(reason=reason)


def _plain_banner(banner):
    """A banner's words may hold names from outside: never read as rich text."""
    for lab in banner.findChildren(QLabel):
        if lab.objectName() == "BannerText":
            lab.setTextFormat(Qt.TextFormat.PlainText)
