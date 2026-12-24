"""The panel that shows which operation is used, how accurate it is and what the others would give.

Sections: the operation in use; the others valid at the place, with how far each puts it from the one in use; missing
correction grids; a test against a known control point; heights; the history of decisions. A part of Biruni that is
not there leaves its section out."""
import os
import shutil

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject,
                       QgsTask)
from qgis.PyQt.QtCore import QPointF, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QPainter, QPen, QPolygonF
from qgis.PyQt.QtWidgets import (QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QMessageBox, QPushButton,
                                 QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from .. import coords, i18n, proj_grids
from ..crs import catalog, control, heights, names, operations, record
from ..i18n import tr
from ..ui_kit import dialogs, fmt, safe, tokens
from ..ui_kit.banner import Banner
from ..ui_kit.draw import ElidedLabel
from ..ui_kit.section import Section
from . import facts
from .style import ThemedDialog, start_labels, wrapped

_AXIS_NOTE = " (with axis order normalized for visualization)"


def operation_name(name):
    return fmt.isolate((name or "").replace(_AXIS_NOTE, "")) if name else tr("No transformation is needed")


def accuracy_of(op):
    """"about 3 m (2 m + 1 m, as stated by EPSG)" for a composed chain, "18 m" for one step."""
    if op.accuracy is None:
        return tr("not known")
    parts = [s[2] for s in op.steps if len(s) > 2 and s[2] is not None]
    if op.chain and len(parts) > 1:
        return tr("about {m} ({parts}, as stated by EPSG)").format(
            m=facts.metres(op.accuracy), parts=" + ".join(facts.metres(p) for p in parts))
    return facts.metres(op.accuracy)


def decision_words(what):
    """The words of crs.record's history in the user's language."""
    return {"pin": tr("Transformation chosen"), "undo": tr("Choice undone"),
            "keep previous": tr("Kept the one the project was saved with"),
            "accept new": tr("Accepted the new one"), "keep current": tr("Kept the current one")}.get(what, str(what))


def area_words(area):
    return fmt.isolate(area.rstrip(". ")) if area else tr("not known")


def confirm(parent, text):
    """Asks before a choice moves layers. A function of its own so that a test can answer."""
    box = QMessageBox(QMessageBox.Icon.Question, tr("Use this transformation"), text,
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, parent)
    box.button(QMessageBox.StandardButton.Yes).setText(tr("Use it"))
    box.button(QMessageBox.StandardButton.Cancel).setText(tr("Cancel"))
    box.setDefaultButton(QMessageBox.StandardButton.Cancel)
    return dialogs.run_dialog(box) == QMessageBox.StandardButton.Yes


class Arrows(QWidget):
    """Where each operation puts the place, seen from the one in use, with a scale in metres. North is up."""

    def __init__(self, shifts, parent=None):
        super().__init__(parent)
        self.shifts = shifts                  # [(number, east, north)]
        self.setMinimumSize(240, 200)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(280, 220)

    def step(self):
        """A round number of metres for the scale bar: the longest arrow is a few of them."""
        longest = max([max(abs(e), abs(n)) for _k, e, n in self.shifts] + [0.5])
        step = 0.1
        while True:
            for k in (1, 2, 5):
                if step * k * 2 >= longest:
                    return step * k, longest
            step *= 10

    def paintEvent(self, _event):
        t = tokens.ambient(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(t["border"]), 1))
        p.setBrush(QColor(t["alt_base"]))
        p.drawRoundedRect(frame, 8, 8)
        step, longest = self.step()
        centre = QPointF(self.width() / 2, (self.height() - 24) / 2)
        scale = (min(self.width() / 2, centre.y()) - 26) / longest
        p.setPen(QPen(QColor(t["mid"]), 1, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(centre.x(), 8), QPointF(centre.x(), self.height() - 28))
        p.drawLine(QPointF(8, centre.y()), QPointF(self.width() - 8, centre.y()))
        p.setPen(QColor(t["text_dim"]))
        p.setLayoutDirection(self.layoutDirection())
        p.drawText(QRectF(centre.x() + 6, 6, 80, 16), int(Qt.AlignmentFlag.AlignVCenter), tr("north"))
        tags = []                             # [(box, [numbers])]: arrows that end together share one tag
        for number, east, north in self.shifts:
            end = facts.offset_point(centre, east, north, scale)
            accent = QColor(t["accent"])
            p.setPen(QPen(accent, 2))
            p.drawLine(centre, end)
            v = end - centre
            length = (v.x() ** 2 + v.y() ** 2) ** 0.5
            if length > 6:
                ux, uy = v.x() / length, v.y() / length
                head = QPolygonF([end, QPointF(end.x() - 8 * ux - 4 * uy, end.y() - 8 * uy + 4 * ux),
                                  QPointF(end.x() - 8 * ux + 4 * uy, end.y() - 8 * uy - 4 * ux)])
                p.setBrush(accent)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawPolygon(head)
            at = QPointF(end)
            if length > 6:
                at += QPointF(12 * v.x() / length, 12 * v.y() / length)
            for near, numbers in tags:
                if abs(near.x() - at.x()) < 20 and abs(near.y() - at.y()) < 20:
                    numbers.append(number)
                    break
            else:
                tags.append((at, [number]))
        for at, numbers in tags:
            text = " · ".join(str(n) for n in numbers)
            wide = max(18.0, p.fontMetrics().horizontalAdvance(text) + 10.0)
            tag = QRectF(at.x() - wide / 2, at.y() - 9, wide, 18)
            tag.moveLeft(max(2.0, min(tag.left(), self.width() - wide - 2.0)))
            p.setPen(QPen(QColor(t["accent"]), 1))
            p.setBrush(QColor(t["base"]))
            p.drawRoundedRect(tag, 9, 9)
            p.setPen(QColor(t["text"]))
            p.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            p.drawText(tag, int(Qt.AlignmentFlag.AlignCenter), text)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["text"]))
        p.drawEllipse(centre, 4, 4)
        width = step * scale
        left, y = 12.0, self.height() - 12.0
        p.setPen(QPen(QColor(t["text"]), 2))
        p.drawLine(QPointF(left, y), QPointF(left + width, y))
        p.drawLine(QPointF(left, y - 4), QPointF(left, y + 4))
        p.drawLine(QPointF(left + width, y - 4), QPointF(left + width, y + 4))
        p.setLayoutDirection(Qt.LayoutDirection.LeftToRight)        # the bar and its length stay together
        p.drawText(QRectF(left + width + 8, y - 9, 120, 18), int(Qt.AlignmentFlag.AlignVCenter), facts.metres(step))


class _Download(QgsTask):
    def __init__(self, panel, name):
        super().__init__(tr("Downloading the correction grid {g}").format(g=name), QgsTask.Flag.CanCancel)
        self.panel, self.name, self.result = panel, name, ""

    def run(self):
        try:
            self.result = proj_grids.download([self.name]).get(self.name, "")
        except Exception as exc:  # noqa: BLE001
            self.result = str(exc)
        return os.path.isfile(self.result)

    def finished(self, ok):
        if safe.alive(self.panel):
            self.panel.grid_done(self.name, ok, self.result)


class TruthPanel(ThemedDialog):
    ROOT = "BiruniCrsTruth"

    def __init__(self, plugin=None, layer=None, point=None, src=None, dst=None, parent=None):
        if parent is None and plugin is not None:
            parent = plugin.iface.mainWindow()
        super().__init__(parent)
        self.plugin = plugin
        self.project = QgsProject.instance()
        self.layer_id = layer.id() if layer is not None else None
        self.layer_name = layer.name() if layer is not None else ""
        map_crs = self.project.crs()
        src = src if src is not None else (layer.crs() if layer is not None else None)
        if src is None or not src.isValid():
            src = map_crs if map_crs.isValid() else facts.wgs84()
        dst = dst if dst is not None and dst.isValid() else (map_crs if map_crs.isValid() else facts.wgs84())
        if src == dst:
            dst = facts.wgs84()
        self.src, self.dst = src, dst
        self.lonlat = self._place(layer, point)
        self.data = self._data(layer)
        self.token = None
        self.best = None
        self.build_errors = []
        self._build()
        self.restyle()
        self.refresh()

    # ---- the place -----------------------------------------------------------------------------------------------
    def _place(self, layer, point):
        if point is not None:
            xy = facts.to_lonlat(self.project.crs() if self.project.crs().isValid() else facts.wgs84(),
                                 point.x() if hasattr(point, "x") else point[0],
                                 point.y() if hasattr(point, "y") else point[1])
            if xy is not None:
                return xy
        if layer is not None:
            box = facts.lonlat_box(layer.crs(), layer.extent())
            if box is not None:
                return (box.center().x(), box.center().y())
        area = self.src.bounds()
        if not area.isEmpty():
            return (area.center().x(), area.center().y())
        return (0.0, 0.0)

    def _data(self, layer):
        if layer is not None:
            box = facts.lonlat_box(layer.crs(), layer.extent())
            if box is not None:
                return facts.corners(box)
        return [self.lonlat]

    # ---- layout --------------------------------------------------------------------------------------------------
    def _build(self):
        self.setWindowTitle(tr("Transformation truth"))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        head = QFrame()
        head.setObjectName("KitHeader")
        hv = QVBoxLayout(head)
        hv.setContentsMargins(14, 9, 14, 9)
        hv.setSpacing(2)
        title = ElidedLabel(tr("Transformation truth") + (f" · {self.layer_name}" if self.layer_name else ""))
        title.setObjectName("Title")
        hv.addWidget(title)
        pair = tr("From {a} to {b}, at {place}").format(a=self._system(self.src), b=self._system(self.dst),
                                                        place=facts.place_text(self.lonlat))
        hv.addWidget(wrapped(pair))
        outer.addWidget(head)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("Plain")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setAutoFillBackground(False)
        outer.addWidget(self.scroll, 1)
        foot = QFrame()
        foot.setObjectName("KitFooter")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(14, 9, 14, 9)
        note = wrapped(tr("Scripts that use arcpy do not read the transformation stored in the project."))
        fl.addWidget(note, 1)
        close = QPushButton(tr("Close"))
        close.setObjectName("Secondary")
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        fl.addWidget(close)
        outer.addWidget(foot)
        dialogs.only_primary(self)          # Enter in a field of the panel must not close it
        room = self.screen().availableGeometry() if self.screen() is not None else None
        width, height = 860, 740
        if room is not None:
            width, height = min(width, room.width() - 40), min(height, room.height() - dialogs.TITLE_BAR)
        self.setMinimumSize(min(720, width), min(520, height))
        self.resize(width, height)

    @staticmethod
    def _system(crs):
        entry = catalog.entry_for(crs)
        if entry is None:
            return tr("not set")
        code = crs.authid()
        return names.display(entry.name, entry.kind) + (f" ({fmt.isolate(code)})" if code else "")

    def refresh(self, message=None):
        """Builds the sections again. ``message``: (kind, text, action text) shown first."""
        body = QWidget()
        body.setObjectName("Plain")
        v = QVBoxLayout(body)
        v.setContentsMargins(14, 10, 14, 14)
        v.setSpacing(8)
        self.message = None
        if message:
            kind, text, action = message
            self.message = Banner(kind, text, action)
            if action:
                self.message.action.connect(self.undo)
            v.addWidget(self.message)
        lonlats = self.data
        self.candidates = facts.attempt("candidates", operations.candidates, self.src, self.dst, lonlats,
                                        self.project.transformContext(), default=[]) or []
        self.in_use = facts.attempt("in use", operations.in_use, self.src, self.dst, self.project, lonlats)
        self.sections = {}
        for key, build in (("use", self._section_in_use), ("others", self._section_others),
                           ("grids", self._section_grids), ("control", self._section_control),
                           ("height", self._section_height), ("history", self._section_history)):
            try:
                widget = build()
            except Exception as exc:  # noqa: BLE001 - one section fails, the others stay
                facts.log(f"truth panel, {key}", exc)
                self.build_errors.append((key, exc))
                widget = None
            if widget is not None:
                self.sections[key] = widget
                v.addWidget(widget)
        v.addStretch(1)
        start_labels(body)
        self.scroll.setWidget(body)

    def _section(self, heading):
        box = QWidget()
        box.setObjectName("Plain")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        lay.addWidget(Section(heading))
        return box, lay

    def _card(self):
        card = QFrame()
        card.setObjectName("CrsCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(2)
        return card, lay

    def _inside(self, op):
        if op.inside is not None:
            return op.inside
        return all(proj_grids.covers(op.bounds, p) for p in self.data)

    # ---- 1: in use -----------------------------------------------------------------------------------------------
    def _section_in_use(self):
        box, lay = self._section(tr("In use now"))
        card, c = self._card()
        lay.addWidget(card)
        state = self.in_use
        op = getattr(state, "operation", None)
        if state is not None:
            fallback, source = state.fallback, state.source
        engine = facts.engine_operation(self.src, self.dst, self.lonlat, self.project)
        if state is None:
            if engine is None:
                c.addWidget(wrapped(tr("No transformation between these two systems is known here."), "Outside"))
                return box
            fallback = engine.fallback or engine.ballpark
            source = "project" if engine.stored else "engine"
            name, accuracy = operation_name(engine.name), facts.metres(engine.accuracy)
            inside = None
        elif op is None:
            name, accuracy, inside = tr("No transformation is needed"), "", None
        else:
            name, accuracy, inside = operation_name(op.name), accuracy_of(op), self._inside(op)
        c.addWidget(wrapped(name, "Name"))
        if op is not None:
            for code, step, value in (s[:3] for s in op.steps):
                line = f"{fmt.isolate(code)} · {fmt.isolate(step)}"
                if value is not None and len(op.steps) > 1:
                    line += f" · {facts.metres(value)}"
                c.addWidget(wrapped(line))
        if accuracy:
            c.addWidget(wrapped(tr("Stated accuracy: {m}").format(m=accuracy), "Body"))
        if op is not None:
            c.addWidget(wrapped(tr("Area of use: {area}").format(area=area_words(op.area))))
        if inside is not None:
            c.addWidget(wrapped(tr("Your data is inside this area.") if inside else
                                tr("Your data is outside the area this operation was made for."),
                                "Good" if inside else "Outside"))
        words = {"engine": tr("Chosen by the engine"), "project": tr("Stored in the project"),
                 "rule": tr("A Biruni rule in this project")}
        c.addWidget(wrapped(words.get(source, source)))
        if fallback:
            c.addWidget(wrapped(tr("An approximate operation is in use: the places may be far from the truth."),
                                "Outside"))
        return box

    # ---- 2: the others -------------------------------------------------------------------------------------------
    def shift_of(self, op):
        current = getattr(self.in_use, "operation", None)
        if current is None:
            return None
        return facts.attempt("shift", operations.shift, current, op, self.src, self.dst, self.lonlat)

    def _section_others(self):
        if not self.candidates:
            return None
        box, lay = self._section(tr("All operations valid here"))
        here = [op for op in self.candidates if self._inside(op)]
        away = [op for op in self.candidates if not self._inside(op)]
        current = getattr(self.in_use, "operation", None)
        shifts, rows = [], []
        for number, op in enumerate(here, 1):
            used = current is not None and op.key == current.key
            moved = None if used else self.shift_of(op)
            if moved is not None:
                shifts.append((number, moved[0], moved[1]))
            rows.append(self._operation_row(number, op, used, moved))
        row = QHBoxLayout()
        row.setSpacing(10)
        column = QVBoxLayout()
        column.setSpacing(5)
        for widget in rows:
            column.addWidget(widget)
        column.addStretch(1)
        row.addLayout(column, 1)
        self.arrows = None
        if shifts:
            side = QVBoxLayout()
            self.arrows = Arrows(shifts)
            side.addWidget(self.arrows)
            side.addWidget(wrapped(tr("Each arrow shows where an operation puts the place, seen from the one in use.")))
            side.addStretch(1)
            holder = QWidget()
            holder.setObjectName("Plain")
            holder.setLayout(side)
            holder.setFixedWidth(290)
            row.addWidget(holder)
        lay.addLayout(row)
        if away:
            button = QPushButton(tr("Operations for other areas ({n})").format(n=len(away)))
            button.setObjectName("Link")
            button.setAutoDefault(False)
            button.setCheckable(True)
            folded = QWidget()
            folded.setObjectName("Plain")
            fv = QVBoxLayout(folded)
            fv.setContentsMargins(0, 0, 0, 0)
            for op in away:
                fv.addWidget(self._operation_row(None, op, False, None))
            folded.setVisible(False)
            button.toggled.connect(folded.setVisible)
            lay.addWidget(button, 0, Qt.AlignmentFlag.AlignLeading)
            lay.addWidget(folded)
        return box

    def _operation_row(self, number, op, used, moved):
        card, c = self._card()
        card.setProperty("selected", used)
        top = QHBoxLayout()
        title = operation_name(op.name)
        if number is not None:
            title = f"{fmt.isolate(str(number))}. {title}"
        top.addWidget(wrapped(title, "Name"), 1)
        if number is not None and not used and op.available:
            button = QPushButton(tr("Use this transformation"))
            button.setObjectName("Secondary")
            button.setAutoDefault(False)
            button.setProperty("operation", op.key)
            button.clicked.connect(self._use_clicked)
            top.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        c.addLayout(top)
        parts = [tr("Stated accuracy: {m}").format(m=accuracy_of(op))]
        if op.chain:
            parts.append(tr("composed by Biruni of two operations"))
        c.addWidget(wrapped(" · ".join(parts), "Body"))
        c.addWidget(wrapped(area_words(op.area)))
        if used:
            c.addWidget(wrapped(tr("This is the one in use."), "Good"))
        elif moved is not None:
            distance = (moved[0] ** 2 + moved[1] ** 2) ** 0.5
            c.addWidget(wrapped(tr("Puts the place {d} to the {way} of the one in use").format(
                d=facts.metres(distance), way=facts.direction(*moved)) if distance >= 0.005 else
                tr("Puts the place where the one in use does"), "Body"))
        if not op.available:
            c.addWidget(wrapped(tr("Needs a correction grid that is not on this computer."), "Outside"))
        return card

    # ---- choosing an operation -----------------------------------------------------------------------------------
    def _use_clicked(self, _checked=False):
        try:
            self.use(str(self.sender().property("operation")))
        except Exception as exc:  # noqa: BLE001 - a slot must not raise into Qt
            facts.log("use transformation", exc)
            self.refresh(("danger", tr("This could not be done: {e}").format(e=exc), ""))

    def use(self, key):
        op = next((o for o in self.candidates if o.key == key), None)
        if op is None:
            return
        pairs, layers = operations.affected(self.project, op, self.src, self.dst)
        moved = self.shift_of(op)
        lines = [tr("Layers that will move on the map: {n}.").format(n=len(layers))]
        if moved is not None:
            distance = (moved[0] ** 2 + moved[1] ** 2) ** 0.5
            lines.append(tr("They move {d} to the {way}.").format(d=facts.metres(distance),
                                                                 way=facts.direction(*moved)))
        lines.append(tr("No file is rewritten: the numbers in your files stay as they are."))
        lines.append(tr("Anything traced over imagery with the old operation will now sit that far off."))
        if not confirm(self, "\n".join(lines)):
            return
        self.token = operations.pin(self.project, op, self.src, self.dst)
        self._refresh_map()
        text = tr("The transformation of {n} layers changed.").format(n=len(layers))
        if moved is not None:
            text += " " + tr("Their drawing on the map moved {d}. The numbers in the files did not change.").format(
                d=facts.metres((moved[0] ** 2 + moved[1] ** 2) ** 0.5))
        self.refresh(("success", text, tr("Undo")))

    def undo(self):
        try:
            if self.token is None:
                return
            token, self.token = self.token, None
            operations.undo(self.project, token)
            self._refresh_map()
            self.refresh(("info", tr("The previous transformation is in use again."), ""))
        except Exception as exc:  # noqa: BLE001
            facts.log("undo transformation", exc)
            self.refresh(("danger", tr("This could not be done: {e}").format(e=exc), ""))

    def _refresh_map(self):
        if self.plugin is not None:
            self.plugin.iface.mapCanvas().refreshAllLayers()

    # ---- 3: grids ------------------------------------------------------------------------------------------------
    def missing_grids(self):
        """[(grid dict, what it would improve)]"""
        out, seen = [], set()
        for op in self.candidates:
            if not self._inside(op):
                continue
            for grid in op.grids:
                if grid.get("here") or grid.get("name") in seen:
                    continue
                seen.add(grid.get("name"))
                out.append((grid, tr("Would give {op} with an accuracy of {m}").format(
                    op=operation_name(op.name), m=accuracy_of(op))))
        for grid in facts.attempt("height grids", heights.grids, default=[]) or []:
            if not grid.get("here") and grid.get("name") not in seen:
                seen.add(grid.get("name"))
                out.append(({**grid, "open": bool(grid.get("url"))},
                            fmt.isolate(grid.get("note") or grid.get("model", ""))))
        return out

    def _section_grids(self):
        missing = self.missing_grids()
        if not missing:
            return None
        box, lay = self._section(tr("Missing correction grids"))
        for grid, better in missing:
            card, c = self._card()
            name = str(grid.get("name", ""))
            top = QHBoxLayout()
            size = grid.get("size")
            words = fmt.isolate(name)
            if size:
                words += " · " + fmt.isolate(f"{size / 1e6:.1f} MB")
            top.addWidget(wrapped(words, "Name"), 1)
            url = str(grid.get("url") or "")
            if grid.get("open") and url.startswith(proj_grids.CDN):
                get = QPushButton(tr("Download"))
                get.setObjectName("Secondary")
                get.setAutoDefault(False)
                get.setProperty("grid", name)
                get.clicked.connect(self._download_clicked)
                top.addWidget(get)
            public = grid.get("open") or url
            if public:
                add = QPushButton(tr("Add a file from this computer…"))
                add.setObjectName("Secondary")
                add.setAutoDefault(False)
                add.setProperty("grid", name)
                add.clicked.connect(self._add_clicked)
                top.addWidget(add)
            c.addLayout(top)
            c.addWidget(wrapped(better, "Body"))
            if not public:
                c.addWidget(wrapped(tr("This grid is not public. Biruni cannot bring it; the mapping authority of the "
                                       "country decides who may have it.")))
            lay.addWidget(card)
        return box

    def _download_clicked(self, _checked=False):
        button = self.sender()
        name = str(button.property("grid"))
        button.setEnabled(False)
        button.setText(tr("Downloading…"))
        self._task = _Download(self, name)
        QgsApplication.taskManager().addTask(self._task)

    def grid_done(self, name, ok, result):
        if ok:
            QgsCoordinateTransform.invalidateCache()
            self.refresh(("success", tr("The grid {g} is on this computer now.").format(g=fmt.isolate(name)), ""))
        else:
            self.refresh(("danger", tr("The grid {g} could not be downloaded: {e}").format(
                g=fmt.isolate(name), e=result), ""))

    def _add_clicked(self, _checked=False):
        name = str(self.sender().property("grid"))
        path, _ = QFileDialog.getOpenFileName(self, tr("Add a file from this computer…"), "", "*.*")
        if path:
            self.add_grid(name, path)

    def add_grid(self, name, path):
        """Copies a grid file the user has into Biruni's proj folder under the name PROJ looks for."""
        if os.path.basename(path).lower() != name.lower():
            self.refresh(("danger", tr("The file must be named {g}.").format(g=fmt.isolate(name)), ""))
            return
        target = os.path.join(proj_grids.install_dir(), name)
        try:
            if os.path.exists(target):
                raise OSError(tr("There is already a file of that name. Choose another name: nothing is replaced."))
            shutil.copyfile(path, target + ".part")
            os.rename(target + ".part", target)
        except OSError as exc:
            self.refresh(("danger", str(exc), ""))
            return
        QgsCoordinateTransform.invalidateCache()
        self.refresh(("success", tr("The grid {g} is on this computer now.").format(g=fmt.isolate(name)), ""))

    # ---- 4: a known point ----------------------------------------------------------------------------------------
    def _points(self):
        return facts.attempt("control points", control.load, self.project)

    def _section_control(self):
        points = self._points()
        if points is None or not self.candidates:
            return None
        box, lay = self._section(tr("Test with a known control point"))
        lay.addWidget(wrapped(tr("Give a point as it is written in the layer, and where it really is. Each operation is "
                                 "measured against it. One point tests an operation but does not prove it."), "Body"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        self.cp_name = QLineEdit()
        self.cp_x = QLineEdit()
        self.cp_y = QLineEdit()
        self.cp_known = QLineEdit()
        for field in (self.cp_x, self.cp_y, self.cp_known):
            field.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.cp_known.setPlaceholderText("24.713600, 46.675300")
        geographic = self.src.isGeographic()
        for column, (words, widget) in enumerate((
                (tr("Name"), self.cp_name),
                (tr("Longitude in the layer") if geographic else tr("X in the layer"), self.cp_x),
                (tr("Latitude in the layer") if geographic else tr("Y in the layer"), self.cp_y),
                (tr("Known position (WGS 84 latitude, longitude)"), self.cp_known))):
            grid.addWidget(wrapped(words), 0, column)
            grid.addWidget(widget, 1, column)
        for column, stretch in enumerate((2, 2, 2, 4)):
            grid.setColumnStretch(column, stretch)
        add = QPushButton(tr("Test"))
        add.setObjectName("Primary")
        add.setAutoDefault(False)
        add.clicked.connect(self.add_point)
        grid.addWidget(add, 1, 4)
        lay.addLayout(grid)
        self.cp_error = wrapped("", "Outside")
        self.cp_error.setVisible(False)
        lay.addWidget(self.cp_error)
        if not points:
            return box
        for number, point in enumerate(points):
            row = QHBoxLayout()
            row.addWidget(wrapped(f"{fmt.isolate(point.name)} · {facts.coordinates(self.src, *point.source)} · "
                                  f"{facts.place_text(point.known)}"), 1)
            remove = QPushButton(tr("Remove"))
            remove.setObjectName("Link")
            remove.setAutoDefault(False)
            remove.setProperty("point", number)
            remove.clicked.connect(self._remove_clicked)
            row.addWidget(remove)
            lay.addLayout(row)
        self.scores = facts.attempt("control check", control.check, points, self.src, facts.wgs84(),
                                    self._ops_to_wgs(), default=[]) or []
        here = {op.key for op in self.candidates if self._inside(op) and op.available}
        for place, score in enumerate(self.scores):
            card, c = self._card()
            top = QHBoxLayout()
            top.addWidget(wrapped(operation_name(score.operation.name), "Name"), 1)
            if place == 0 and self._match(score.operation) in here:
                best = QPushButton(tr("Use this transformation"))
                best.setObjectName("Secondary")
                best.setAutoDefault(False)
                best.setProperty("operation", self._match(score.operation))
                best.clicked.connect(self._use_clicked)
                top.addWidget(best, 0, Qt.AlignmentFlag.AlignTop)
                self.best = best
            c.addLayout(top)
            if len(points) == 1:
                east, north = score.misses[0]
                miss = (east ** 2 + north ** 2) ** 0.5
                text = tr("Misses the known position by {d}").format(d=facts.metres(miss))
            else:
                text = tr("Root mean square miss over {n} points: {d}").format(n=len(points),
                                                                             d=facts.metres(score.rms))
            c.addWidget(wrapped(text, "Good" if place == 0 else "Body"))
            lay.addWidget(card)
        return box

    def _ops_to_wgs(self):
        """The operations to measure the known positions (WGS 84) against."""
        wgs = facts.wgs84()
        if self.dst == wgs:
            return self.candidates
        return facts.attempt("candidates to WGS 84", operations.candidates, self.src, wgs, self.data,
                             self.project.transformContext(), default=[]) or []

    def _match(self, op):
        """The key, among the operations shown for this pair, of an operation scored to WGS 84."""
        for candidate in self.candidates:
            if candidate.key == op.key:
                return candidate.key
        return None

    def add_point(self, _checked=False):
        try:
            x, y = self._numbers(self.cp_x.text(), self.cp_y.text())
            known = coords.parse_any(self.cp_known.text())
            if x is None or known is None:
                self.cp_error.setText(tr("Give two numbers for the point in the layer, and its known latitude and "
                                         "longitude."))
                self.cp_error.setVisible(True)
                return
            points = list(self._points() or [])
            name = self.cp_name.text().strip() or tr("Point {n}").format(n=len(points) + 1)
            points.append(control.ControlPoint(name, (x, y), (known[0], known[1])))
            control.save(self.project, points)
            self.refresh()
        except Exception as exc:  # noqa: BLE001
            facts.log("control point", exc)
            self.cp_error.setText(tr("This could not be done: {e}").format(e=exc))
            self.cp_error.setVisible(True)

    @staticmethod
    def _numbers(x, y):
        from ..search_text import _MAP

        try:
            values = [float(str(v).translate(_MAP).replace(",", "").replace(" ", "")) for v in (x, y)]
        except ValueError:
            return None, None
        return values[0], values[1]

    def _remove_clicked(self, _checked=False):
        try:
            points = list(self._points() or [])
            number = int(self.sender().property("point"))
            if 0 <= number < len(points):
                del points[number]
                control.save(self.project, points)
                self.refresh()
        except Exception as exc:  # noqa: BLE001
            facts.log("control point", exc)

    # ---- 5: heights ----------------------------------------------------------------------------------------------
    def _section_height(self):
        lines = []
        layer = safe.layer(self.layer_id) if self.layer_id else None
        if layer is not None:
            kind = facts.attempt("height reference", heights.kind_of, layer)
            if kind:
                lines.append(tr("Heights of this layer: {text}").format(text=kind[1]))
        lon, lat = self.lonlat
        for model, words in ((heights.EGM96, "EGM96"), (heights.EGM2008, "EGM2008")):
            value = facts.attempt("geoid", heights.undulation, lat, lon, model)
            if value is not None:
                number = fmt.isolate(f"{value:+.2f}")
                lines.append(tr("Geoid {model} at this place: {n} m above the ellipsoid").format(
                    model=fmt.isolate(words), n=number))
        if not lines:
            return None
        box, lay = self._section(tr("Height"))
        for line in lines:
            lay.addWidget(wrapped(line, "Body"))
        return box

    # ---- 6: history ----------------------------------------------------------------------------------------------
    def _section_history(self):
        items = facts.attempt("history", record.history, self.project)
        if items is None:
            return None
        box, lay = self._section(tr("History of decisions in this project"))
        if not items:
            lay.addWidget(wrapped(tr("No decision was made in this project yet.")))
        for item in items[:30]:
            parts = [fmt.date(item.get("when")), fmt.isolate(item.get("who", "")),
                     decision_words(item.get("what", ""))]
            before, after = item.get("from", ""), item.get("to", "")
            change = f"{before} → {after}" if before and after and before != after else after
            if change:
                parts.append(fmt.isolate(change))
            metres = item.get("metres")
            if metres is not None:
                parts.append(facts.metres(metres))
            lay.addWidget(wrapped(" · ".join(p for p in parts if p and p != fmt.isolate("")), "Body"))
        return box


_OPEN = []


def open(plugin, layer=None, point=None, src=None, dst=None, parent=None):  # noqa: A001
    """For a layer, a point of the map (in the map's system) or two systems. -> the window.

    Opened from a modal window it is modal itself; otherwise it stays beside the map."""
    panel = TruthPanel(plugin, layer, point, src, dst, parent)
    for old in list(_OPEN):
        if not safe.alive(old) or not old.isVisible():
            _OPEN.remove(old)
            if safe.alive(old):
                old.deleteLater()
    _OPEN.append(panel)
    if parent is not None and parent.isModal():
        panel.setModal(True)
    panel.show()
    panel.raise_()
    return panel
