"""The template editor: a palette to add things, an outline to arrange them, a properties panel, and on the side the
live phone preview, a typing simulator and the list of problems.

Everything the user changes goes through `capture_editdoc.EditorDoc`; the outline is always rebuilt from that
document (a drag and drop only asks the document to move something), so the tree and the template cannot disagree.
Controls for features the phone page does not honour yet (help text, units, conditions, text length and pattern,
photo guidance, pages, the new question types) are built but hidden until `capture_library.phone_features()` lists
the feature; the data of a template that already uses them is kept either way.

`TemplateEditor.for_template(id)` opens an office template, or a copy of a built-in (nothing is written until it is
saved); `TemplateEditor.new_template()` starts a blank one; `edit_template(id)` runs the dialog and returns the saved
id."""
from qgis.PyQt.QtCore import QMimeData, QPoint, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QDrag, QKeySequence, QShortcut
from qgis.PyQt.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout,
                                 QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget,
                                 QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
                                 QSplitter, QStackedWidget, QTabWidget, QToolButton, QTreeWidget, QTreeWidgetItem,
                                 QVBoxLayout, QWidget)

from ..i18n import tr
from . import capture, capture_library
from .capture import COND_OPS, GPS_AVG_MODES, MAX_PHOTOS, MAX_REPEAT, TEXT_PATTERNS
from .capture_editdoc import (TEMPLATE, EditorDoc, EditRefused, node_kind, node_ref, q_ref, type_name, type_names)
from .capture_gallery import (KIND_ICON, TYPE_ICON, ContentsTree, HistoryDialog, claim_preview, ic, make_preview_panel,
                              node_detail, question_detail, release_preview)
from .capture_ui import Chip, MeterBar, MoreButton, lri, qss, tokens
from ..safe_text import shown as safe_shown

NEW_MIME = "application/x-biruni-capture-new"
JOB_REF = ("job",)
NEW_TYPES = capture.NEW_TYPES
ICON_CHOICES = (("template", "Document"), ("building", "Building"), ("home", "House"), ("road", "Road"),
                ("bulb", "Lighting"), ("droplet", "Water"), ("map-pin", "Place"), ("tools", "Tools"),
                ("clipboard-check", "Checklist"), ("camera", "Camera"), ("trees", "Trees"),
                ("building-store", "Shop"), ("flame", "Fire"), ("school", "School"), ("pipeline", "Pipeline"),
                ("antenna", "Network"))


def _icon_names():
    return {"Document": tr("Document"), "Building": tr("Building"), "House": tr("House"), "Road": tr("Road"),
            "Lighting": tr("Lighting"), "Water": tr("Water"), "Place": tr("Place"), "Tools": tr("Tools"),
            "Checklist": tr("Checklist"), "Camera": tr("Camera"), "Trees": tr("Trees"), "Shop": tr("Shop"),
            "Fire": tr("Fire"), "School": tr("School"), "Pipeline": tr("Pipeline"), "Network": tr("Network")}


def _op_names():
    return {"eq": tr("is"), "ne": tr("is not"), "in": tr("is one of"), "gt": tr("is more than"),
            "ge": tr("is at least"), "lt": tr("is less than"), "le": tr("is at most"), "set": tr("has an answer"),
            "unset": tr("has no answer")}


def _pattern_names():
    return {"digits": tr("Digits only"), "phone_eg": tr("Egyptian mobile number"), "phone_sa": tr("Saudi mobile number"),
            "nid_eg": tr("Egyptian national ID"), "nid_sa": tr("Saudi national ID"), "email": tr("Email address"),
            "plate": tr("Vehicle plate")}


def _row_visible(form, widget, on):
    lab = form.labelForField(widget)
    widget.setVisible(on)
    if lab is not None:
        lab.setVisible(on)


class _Disclosure(QWidget):
    """A «more» header that shows or hides its body."""

    def __init__(self, text, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        self.button = QPushButton(text)
        self.button.setObjectName("Link")
        self.button.setCheckable(True)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.toggled.connect(self.set_open)
        v.addWidget(self.button, 0, Qt.AlignmentFlag.AlignLeading)
        self.body = QWidget()
        self.form = QFormLayout(self.body)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignLeading)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.body.setVisible(False)
        v.addWidget(self.body)
        self.set_open(False)

    def set_open(self, on):
        self.body.setVisible(bool(on))
        t = tokens(self)
        self.button.setIcon(ic("chevron-up" if on else "chevron-down", t["accent"]))
        if self.button.isChecked() != bool(on):
            self.button.setChecked(bool(on))

    def is_open(self):
        return self.body.isVisibleTo(self) and self.button.isChecked()


class GpsBox(QWidget):
    """GPS averaging of an item or of the whole template: mode, samples, seconds, spread, accuracy."""

    changed = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        f = QFormLayout(self)
        f.setContentsMargins(0, 0, 0, 0)
        self.mode = QComboBox()
        for key, text in (("", tr("Default")), ("off", tr("No: one quick reading")), ("opt", tr("The field member chooses (Average button)")),
                          ("auto", tr("Automatic when standing still")), ("req", tr("Before every photo (the report notes a skip)"))):
            self.mode.addItem(text, key)
        self.n = QSpinBox()
        self.n.setRange(2, 60)
        self.n.setSpecialValueText(tr("Default"))
        self.t = QSpinBox()
        self.t.setRange(4, 120)
        self.t.setSpecialValueText(tr("Default"))
        self.t.setSuffix(" " + tr("s"))
        self.sd = QDoubleSpinBox()
        self.sd.setRange(0, 1000)
        self.sd.setDecimals(1)
        self.sd.setSpecialValueText(tr("Default"))
        self.sd.setSuffix(" " + tr("m"))
        self.acc = QDoubleSpinBox()
        self.acc.setRange(0, 10000)
        self.acc.setDecimals(1)
        self.acc.setSpecialValueText(tr("Default"))
        self.acc.setSuffix(" " + tr("m"))
        f.addRow(tr("Improve photo position (several readings):"), self.mode)
        self.mode.setToolTip(tr("Default uses the setting of the whole template, or the one in Field Photos > Setup. The fields below change how many readings are taken and how strict the average is."))
        f.addRow(tr("Readings to average"), self.n)
        self.n.setToolTip(tr("The average is not ready before at least this many readings are taken."))
        f.addRow(tr("Minimum time"), self.t)
        self.t.setToolTip(tr("The average is not ready before this many seconds have passed."))
        f.addRow(tr("Largest spread allowed"), self.sd)
        self.sd.setToolTip(tr("How much the readings may scatter around their average (root mean square, in metres). Leave on Default for no limit."))
        f.addRow(tr("Ignore readings worse than"), self.acc)
        self.acc.setToolTip(tr("A reading whose accuracy reported by the phone is worse than this (in metres) is not used."))
        self._loading = False
        for w in (self.mode,):
            w.currentIndexChanged.connect(self._edited)
        for w in (self.n, self.t, self.sd, self.acc):
            w.valueChanged.connect(self._edited)

    def set_value(self, gps):
        self._loading = True
        gps = gps or {}
        self.mode.setCurrentIndex(max(0, self.mode.findData(gps.get("avg", ""))))
        self.n.setValue(gps.get("n", 2))
        self.t.setValue(gps.get("t", 4))
        self.sd.setValue(float(gps.get("sd", 0)))
        self.acc.setValue(float(gps.get("acc", 0)))
        self._loading = False

    def value(self):
        g = {}
        if self.mode.currentData():
            g["avg"] = self.mode.currentData()
        if self.n.value() >= 3:
            g["n"] = self.n.value()
        if self.t.value() >= 5:
            g["t"] = self.t.value()
        if self.sd.value() > 0:
            g["sd"] = round(self.sd.value(), 1)
        if self.acc.value() > 0:
            g["acc"] = round(self.acc.value(), 1)
        return g or None

    def _edited(self, *_a):
        if not self._loading:
            self.changed.emit(self.value())


class ChoicesEditor(QWidget):
    """The choices of a one-choice or several-choices question: add, rename, reorder, paste many lines."""

    changed = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        self.list = QListWidget()
        self.list.setMaximumHeight(150)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.list.itemChanged.connect(lambda _i: self._emit())
        v.addWidget(self.list)
        row = QHBoxLayout()
        row.setSpacing(2)
        self.buttons = {}
        for key, tip, icon, fn in (("add", tr("Add a choice"), "plus", self.add_choice),
                                   ("remove", tr("Remove"), "trash", self.remove_choice),
                                   ("up", tr("Up"), "chevron-up", lambda: self.shift(-1)),
                                   ("down", tr("Down"), "chevron-down", lambda: self.shift(1)),
                                   ("paste", tr("Paste several lines"), "list", self.paste_many)):
            b = QToolButton()
            b.setObjectName("Flat")
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.clicked.connect(lambda _=False, f=fn: f())
            row.addWidget(b)
            self.buttons[key] = (b, icon)
        row.addStretch(1)
        v.addLayout(row)
        self.warn = QLabel("")
        self.warn.setObjectName("Hint")
        self.warn.setWordWrap(True)
        v.addWidget(self.warn)
        self._loading = False
        self._icons()

    def _icons(self):
        t = tokens(self)
        for b, icon in self.buttons.values():
            b.setIcon(ic(icon, t["icon"]))

    def showEvent(self, e):  # noqa: N802
        self._icons()
        super().showEvent(e)

    def set_choices(self, choices):
        self._loading = True
        self.list.clear()
        for c in choices or ():
            self._append(c)
        self._loading = False
        self._check()

    def _append(self, text):
        it = QListWidgetItem(text)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
        self.list.addItem(it)
        return it

    def choices(self):
        return [self.list.item(i).text().strip() for i in range(self.list.count()) if self.list.item(i).text().strip()]

    def _check(self):
        ch = self.choices()
        msg = ""
        if len(ch) < 2:
            msg = tr("Give at least two choices")
        elif len(set(ch)) < len(ch):
            msg = tr("Some choices are the same")
        elif any("," in c or "،" in c for c in ch):
            msg = tr("A comma inside a choice splits it when it is exported")
        self.warn.setText(msg)
        self.warn.setVisible(bool(msg))

    def _emit(self):
        if self._loading:
            return
        self._check()
        self.changed.emit(self.choices())

    def add_choice(self, text=None):
        it = self._append(text or tr("Option {n}").format(n=self.list.count() + 1))
        self.list.setCurrentItem(it)
        self._emit()
        if text is None:
            self.list.editItem(it)

    def remove_choice(self):
        r = self.list.currentRow()
        if r >= 0:
            self.list.takeItem(r)
            self._emit()

    def shift(self, delta):
        r = self.list.currentRow()
        j = r + delta
        if r < 0 or not 0 <= j < self.list.count():
            return
        it = self.list.takeItem(r)
        self.list.insertItem(j, it)
        self.list.setCurrentRow(j)
        self._emit()

    def paste_many(self, text=None):
        if text is None:
            text, ok = QInputDialog.getMultiLineText(self, tr("Paste several lines"), tr("One choice per line"), "")
            if not ok:
                return
        seen = set(self.choices())
        for line in str(text).splitlines():
            line = line.strip()
            if line and line not in seen:
                seen.add(line)
                self._append(line)
        self._emit()


class CondBox(QWidget):
    """«Show only if…»: up to three clauses on earlier questions, combined with all / any."""

    changed = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scope = []
        self._loading = False
        self._rows = []
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        top = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItem(tr("All of these"), "all")
        self.mode.addItem(tr("Any of these"), "any")
        self.mode.currentIndexChanged.connect(self._edited)
        top.addWidget(self.mode)
        top.addStretch(1)
        self.mode_row = QWidget()
        self.mode_row.setLayout(top)
        v.addWidget(self.mode_row)
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(4)
        v.addLayout(self.rows_box)
        self.add_btn = QPushButton(tr("Add a condition"))
        self.add_btn.setObjectName("Link")
        self.add_btn.clicked.connect(lambda: self.add_clause())
        v.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignLeading)
        self.empty = QLabel(tr("There is no earlier question this could depend on."))
        self.empty.setObjectName("Hint")
        self.empty.setWordWrap(True)
        v.addWidget(self.empty)
        self._refresh()

    def set_scope(self, scope):
        self._scope = list(scope)
        self._refresh()

    def set_value(self, cond):
        self._loading = True
        for r in list(self._rows):
            self._drop(r)
        cond = cond or {}
        self.mode.setCurrentIndex(max(0, self.mode.findData(cond.get("mode", "all"))))
        for c in cond.get("c") or ():
            self.add_clause(c, emit=False)
        self._loading = False
        self._refresh()

    def _q(self, name):
        return next((q for q in self._scope if q["name"] == name), None)

    def add_clause(self, clause=None, emit=True):
        if len(self._rows) >= capture.MAX_COND or not self._scope:
            return
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        qcb = QComboBox()
        for q in self._scope:
            qcb.addItem(q["label"], q["name"])
        opcb = QComboBox()
        for op, text in _op_names().items():
            opcb.addItem(text, op)
        valbox = QHBoxLayout()
        valbox.setContentsMargins(0, 0, 0, 0)
        valw = QWidget()
        valw.setLayout(valbox)
        rm = QToolButton()
        rm.setObjectName("Flat")
        rm.setToolTip(tr("Remove"))
        rm.setIcon(ic("x", tokens(self)["icon"]))
        h.addWidget(qcb, 2)
        h.addWidget(opcb, 2)
        h.addWidget(valw, 2)
        h.addWidget(rm)
        entry = {"row": row, "q": qcb, "op": opcb, "valw": valw, "valbox": valbox, "val": None}
        clause = clause or {}
        if clause.get("q"):
            qcb.setCurrentIndex(max(0, qcb.findData(clause["q"])))
        opcb.setCurrentIndex(max(0, opcb.findData(clause.get("op", "eq"))))
        self._rows.append(entry)
        self.rows_box.addWidget(row)
        self._make_value(entry, clause.get("v"))
        qcb.currentIndexChanged.connect(lambda _i, e=entry: (self._make_value(e, None), self._edited()))
        opcb.currentIndexChanged.connect(lambda _i, e=entry: (self._make_value(e, None), self._edited()))
        rm.clicked.connect(lambda _=False, e=entry: (self._drop(e), self._refresh(), self._edited()))
        self._refresh()
        if emit:
            self._edited()

    def _drop(self, entry):
        if entry in self._rows:
            self._rows.remove(entry)
        entry["row"].setParent(None)
        entry["row"].deleteLater()

    def _make_value(self, e, v):
        box = e["valbox"]
        while box.count():
            w = box.takeAt(0).widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        op, q = e["op"].currentData(), self._q(e["q"].currentData())
        e["val"] = None
        if op in ("set", "unset") or q is None:
            return
        if q["type"] == "yesno" and op in ("eq", "ne"):
            w = QComboBox()
            w.addItem(tr("Yes"), True)
            w.addItem(tr("No"), False)
            w.setCurrentIndex(0 if v in (None, True) else 1)
            w.currentIndexChanged.connect(self._edited)
        elif q["type"] == "choice" and op in ("eq", "ne"):
            w = QComboBox()
            for c in q["choices"]:
                w.addItem(c, c)
            w.setCurrentIndex(max(0, w.findData(v)))
            w.currentIndexChanged.connect(self._edited)
        else:
            w = QLineEdit()
            if isinstance(v, list):
                w.setText(", ".join(str(x) for x in v))
            elif v is not None:
                w.setText(str(v))
            w.setPlaceholderText(tr("a, b, c") if op == "in" else tr("value"))
            w.textChanged.connect(self._edited)
        box.addWidget(w)
        e["val"] = w

    def _scalar(self, text, q):
        text = text.strip()
        if q is not None and q["type"] in ("number", "integer"):   # "007" of a text or a choice stays as written
            try:
                n = float(text)
                return int(n) if n == int(n) else n
            except ValueError:
                return text
        return text

    def value(self):
        out = []
        for e in self._rows:
            q, op = self._q(e["q"].currentData()), e["op"].currentData()
            c = {"q": e["q"].currentData(), "op": op}
            w = e["val"]
            if op not in ("set", "unset"):
                if isinstance(w, QComboBox):
                    c["v"] = w.currentData()
                elif isinstance(w, QLineEdit):
                    t = w.text().strip()
                    if not t:
                        continue
                    if op == "in":
                        c["v"] = [self._scalar(x, q) for x in t.replace("،", ",").split(",") if x.strip()]
                    else:
                        c["v"] = self._scalar(t, q)
                else:
                    continue
            out.append(c)
        if not out:
            return None
        return {"mode": self.mode.currentData(), "c": out}

    def _refresh(self):
        self.add_btn.setVisible(bool(self._scope) and len(self._rows) < capture.MAX_COND)
        self.empty.setVisible(not self._scope)
        self.mode_row.setVisible(len(self._rows) > 1)

    def _edited(self, *_a):
        self._refresh()
        if not self._loading:
            self.changed.emit(self.value())


class OutlineTree(QTreeWidget):
    """The outline. It never moves rows itself: a drop becomes `dropRequested(source, target_ref, position)` (source is
    ("new", spec) or ("move", ref); position is above / below / on / viewport) and the editor rebuilds the rows."""

    dropRequested = pyqtSignal(object, object, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(3)
        self.setHeaderHidden(True)
        self.setObjectName("CapOutline")
        self.setIndentation(18)
        self.setUniformRowHeights(True)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        h = self.header()
        h.setStretchLastSection(False)
        # the name is never squeezed away by a long detail: the name takes what it needs, the detail takes the rest
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)

    def mimeTypes(self):  # noqa: N802
        return ["application/x-qabstractitemmodeldatalist", NEW_MIME]

    def ref_of(self, item):
        return item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None

    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasFormat(NEW_MIME):
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):  # noqa: N802
        super().dragMoveEvent(e)
        if e.mimeData().hasFormat(NEW_MIME):
            e.acceptProposedAction()

    def dropEvent(self, e):  # noqa: N802
        pos = {QAbstractItemView.DropIndicatorPosition.AboveItem: "above",
               QAbstractItemView.DropIndicatorPosition.BelowItem: "below",
               QAbstractItemView.DropIndicatorPosition.OnItem: "on"}.get(self.dropIndicatorPosition(), "viewport")
        item = self.itemAt(e.position().toPoint())
        target = self.ref_of(item)
        if e.mimeData().hasFormat(NEW_MIME):
            source = ("new", bytes(e.mimeData().data(NEW_MIME)).decode("utf-8"))
        elif e.source() is self and self.currentItem() is not None:
            source = ("move", self.ref_of(self.currentItem()))
        else:
            e.ignore()
            return
        self.setState(QAbstractItemView.State.NoState)
        self.viewport().update()
        e.ignore()  # the editor rebuilds the rows; Qt must not move or delete any
        QTimer.singleShot(0, lambda: self.dropRequested.emit(source, target, pos))


class PaletteButton(QPushButton):
    """An entry of the palette: a click adds it after the selection, a drag drops it where wanted."""

    def __init__(self, spec, text, icon, parent=None):
        super().__init__(text, parent)
        self.spec = spec
        self.icon_name = icon
        self.setObjectName("PaletteBtn")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr("Click to add after the selection, or drag it into the outline"))
        self._press = None

    def mousePressEvent(self, e):  # noqa: N802
        self._press = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._press is not None and (e.position().toPoint() - self._press).manhattanLength() > 10:
            self._press = None
            mime = QMimeData()
            mime.setData(NEW_MIME, self.spec.encode("utf-8"))
            drag = QDrag(self)
            drag.setMimeData(mime)
            drag.exec(Qt.DropAction.CopyAction)
            return
        super().mouseMoveEvent(e)


# ---- the typing simulator -----------------------------------------------------------------------------------------

class SimulatorPane(QWidget):
    """«تجربة الإدخال»: a native form of the selected item. The answers typed here go through the office's own rules
    (`capture.clean_values`, show-if conditions, `capture.missing`), so it also shows what the phone page does not
    render yet."""

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 6, 0, 0)
        v.setSpacing(6)
        self.head = QLabel("")
        self.head.setObjectName("Title")
        self.head.setWordWrap(True)
        v.addWidget(self.head)
        self.note = QLabel("")
        self.note.setObjectName("Hint")
        self.note.setWordWrap(True)
        v.addWidget(self.note)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.form_host = QWidget()
        self.form = QFormLayout(self.form_host)
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignLeading)
        self.scroll.setWidget(self.form_host)
        v.addWidget(self.scroll, 1)
        row = QHBoxLayout()
        self.result = Chip("", "neutral")
        row.addWidget(self.result)
        row.addStretch(1)
        v.addLayout(row)
        self.lines = QListWidget()
        self.lines.setMaximumHeight(120)
        self.lines.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        v.addWidget(self.lines)
        self.doc = None
        self.ref = None
        self.inputs = {}      # question name -> (widget, type)
        self.photos = None
        self.node = None
        self.values = {}      # (scope, name) -> typed value, kept across rebuilds
        self.last = None
        self._building = False

    # -- building -------------------------------------------------------------------------------------------------
    def set_context(self, doc, ref):
        self.doc, self.ref = doc, ref
        self._remember()
        while self.form.rowCount():
            self.form.removeRow(0)
        self.inputs, self.photos, self.node = {}, None, None
        self.lines.clear()
        self.last = None
        scope = None
        if ref and ref[0] == "node" and doc.has_node(ref[1]):
            scope, self.node = ref[1], doc.node(ref[1])
        elif ref and ref[0] == "q" and (ref[1] == "" or doc.has_node(ref[1])):
            scope = ref[1]
            self.node = doc.node(scope) if scope else None
        elif ref == JOB_REF:
            scope = ""
        if scope is None:
            self.head.setText(tr("Try it"))
            self.note.setText(tr("Select an item or a question to type sample answers and see what the office would accept."))
            self.result.setText("")
            self.result.setVisible(False)
            return
        self.scope = scope
        self.head.setText(self.node["label"] if self.node else tr("Job data (filled in at the office)"))
        self.note.setText(tr("Sample answers are not saved."))
        self.result.setVisible(True)
        self._building = True
        for q in doc.questions(scope):
            self._add_input(q)
        if self.node and self.node.get("photos") and self.node["photos"][1] > 0:
            self.photos = QSpinBox()
            self.photos.setRange(0, MAX_PHOTOS)
            self.photos.setValue(self.values.get((scope, "__photos__"), 0))
            self.photos.valueChanged.connect(self.evaluate)
            self.form.addRow(tr("Photos taken"), self.photos)
        self._building = False
        self.evaluate()

    def _remember(self):
        if self.doc is None or getattr(self, "scope", None) is None:
            return
        for name, (w, _t) in self.inputs.items():
            self.values[(self.scope, name)] = self._read(w)
        if self.photos is not None:
            self.values[(self.scope, "__photos__")] = self.photos.value()

    def _add_input(self, q):
        t = q["type"]
        if t == "info":
            lab = QLabel(safe_shown(q["label"]))
            lab.setObjectName("Hint")
            lab.setWordWrap(True)
            self.form.addRow(lab)
            return
        if t == "yesno":
            w = QComboBox()
            w.addItem("", None)
            w.addItem(tr("Yes"), True)
            w.addItem(tr("No"), False)
            w.currentIndexChanged.connect(self.evaluate)
        elif t == "choice":
            w = QComboBox()
            w.addItem("", None)
            for c in q.get("choices") or ():
                w.addItem(c, c)
            w.currentIndexChanged.connect(self.evaluate)
        elif t == "multi":
            w = QListWidget()
            w.setMaximumHeight(90)
            for c in q.get("choices") or ():
                it = QListWidgetItem(c)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Unchecked)
                w.addItem(it)
            w.itemChanged.connect(lambda _i: self.evaluate())
        else:
            w = QLineEdit()
            w.setPlaceholderText({"date": "YYYY-MM-DD", "time": "HH:MM"}.get(t, ""))
            w.textChanged.connect(self.evaluate)
        old = self.values.get((self.scope, q["name"]))
        if old is not None:
            self._write(w, old)
        self.inputs[q["name"]] = (w, t)
        label = q["label"] + (" *" if q.get("req") else "")
        if q.get("unit"):
            label += f" ({q['unit']})"
        self.form.addRow(label, w)

    @staticmethod
    def _read(w):
        if isinstance(w, QComboBox):
            return w.currentData()
        if isinstance(w, QListWidget):
            return [w.item(i).text() for i in range(w.count()) if w.item(i).checkState() == Qt.CheckState.Checked]
        return w.text()

    @staticmethod
    def _write(w, v):
        if isinstance(w, QComboBox):
            w.setCurrentIndex(max(0, w.findData(v)))
        elif isinstance(w, QListWidget):
            for i in range(w.count()):
                w.item(i).setCheckState(Qt.CheckState.Checked if w.item(i).text() in (v or ()) else Qt.CheckState.Unchecked)
        else:
            w.setText(str(v))

    def set_answer(self, name, value):
        """Type an answer (used by tests and by the editor to seed a sample)."""
        w, _t = self.inputs[name]
        self._write(w, value)
        self.evaluate()

    def set_photos(self, n):
        if self.photos is not None:
            self.photos.setValue(n)

    # -- judging --------------------------------------------------------------------------------------------------
    def _typed(self):
        out = {}
        for name, (w, _t) in self.inputs.items():
            v = self._read(w)
            if isinstance(v, list):
                v = "; ".join(v)
            if v is None or v == "":
                continue
            out[name] = v
        return out

    def _context(self):
        """(ancestor questions as plain dicts with req off, their answers: none) for the show-if lookups."""
        return []

    def evaluate(self, *_a):
        """Judge the typed answers; returns {complete, rows, problems}. rows[name] is ok / empty / rejected / review /
        hidden / info."""
        if self.doc is None or getattr(self, "scope", None) is None or self._building:
            return None
        qs = [q for q in self.doc.questions(self.scope)]
        raw = self._typed()
        rows, problems, shown, missing = {}, [], [], []      # missing: what no row shows
        look = {}
        for q in qs:
            if q["type"] == "info":
                rows[q["name"]] = "info"
                continue
            cond_ok = capture.cond_ok(q.get("if"), lambda n: look.get(n)) if q.get("if") else True
            w, _t = self.inputs[q["name"]]
            w.setEnabled(cond_ok)
            if not cond_ok:
                rows[q["name"]] = "hidden"
                continue
            shown.append(q)
            if q["name"] not in raw:
                rows[q["name"]] = "empty"
                if q.get("req"):
                    problems.append(tr("«{label}» is required").format(label=q["label"]))
                    missing.append(problems[-1])
                continue
            clean = capture.clean_values([q], {q["name"]: self._as_value(q, raw[q["name"]])})
            if q["name"] not in clean or (q["type"] == "choice" and clean[q["name"]] not in (q.get("choices") or ())):
                rows[q["name"]] = "rejected"
                problems.append(tr("«{label}» is not accepted").format(label=q["label"]))
                continue
            look[q["name"]] = clean[q["name"]]
            rows[q["name"]] = "ok"
            text = str(clean[q["name"]])
            bad = None
            if q.get("pat") and not capture.pattern_ok(q["pat"], text):
                bad = tr("«{label}» does not match its pattern").format(label=q["label"])
            elif q.get("len") and not (q["len"][0] <= len(text) <= q["len"][1]):
                bad = tr("«{label}» has an unusual length").format(label=q["label"])
            if bad:
                rows[q["name"]] = "review"
                problems.append(bad)
        complete = not any(q.get("req") and rows.get(q["name"]) in ("empty", "rejected") for q in shown)
        if self.node is not None:
            need = self._node_missing(raw)
            if need is not None:
                complete = complete and not need.get("need_photos") and not need.get("missing_q")
                if need.get("need_photos"):
                    problems.append(tr("{n} more photos are needed").format(n=need["need_photos"]))
                    missing.append(problems[-1])
        self.last = {"complete": complete, "rows": rows, "problems": problems, "missing": missing}
        self._show(self.last)
        return self.last

    @staticmethod
    def _as_value(q, v):
        if q["type"] == "multi" and isinstance(v, str):
            return [x.strip() for x in v.split(";")]
        return v

    def _node_missing(self, typed):
        """The office's own `capture.missing` for this item alone (its parents' questions stand in as an unrequired
        wrapper, so show-if conditions on the item resolve)."""
        try:
            nid = self.node["id"]
            ctx, chain = [], []
            self._ancestors(self.doc.nodes, nid, chain)
            for a in chain:
                for q in a.get("q") or ():
                    ctx.append(dict(q, req=False))
            wrapper = "sim_ctx" if nid != "sim_ctx" else "sim_ctx2"
            child = {k: v for k, v in self.node.items() if k not in ("nodes", "repeat")}
            mini = {"biruni_capture": 1, "id": "sim", "rev": 1, "title": "Sim", "job": [],
                    "nodes": [{"id": wrapper, "label": "ctx", "req": True, "q": ctx, "nodes": [child]}]}
            mini = capture.clean_schema(mini)
            ph = [f"p{i}" for i in range(self.photos.value() if self.photos is not None else 0)]
            ans = {f":{nid}": {k: [self._as_value({"type": dict(self.inputs)[k][1]}, v), 0] for k, v in typed.items()}}
            state = {"job": "", "inst": {}, "ans": ans, "note": {}, "ph": {f":{nid}": ph} if ph else {},
                     "skip": {}, "closed": None}
            for e in capture.missing(mini, state, ()):
                if e["id"] == nid:
                    return e
            return {}
        except (ValueError, KeyError):
            return None

    def _ancestors(self, nodes, nid, chain):
        for n in nodes:
            if n["id"] == nid:
                return True
            if self._ancestors(n.get("nodes") or (), nid, chain):
                chain.insert(0, n)
                return True
        return False

    def _show(self, res):
        t = tokens(self)
        self.result.setText(tr("Complete") if res["complete"] else tr("Not complete yet"))
        self.result.setKind("ok" if res["complete"] else "warn")
        self.lines.clear()
        icon = {"ok": ("check", t["ok"]), "rejected": ("x", t["err"]), "review": ("alert-triangle", t["warn"]),
                "hidden": ("eye-off", t["text_dim"])}
        for name, state in res["rows"].items():
            q = next((x for x in self.doc.questions(self.scope) if x["name"] == name), None)
            if q is None or state in ("empty", "info"):
                continue
            text = {"ok": tr("accepted"), "rejected": tr("not accepted"), "review": tr("accepted, for review"),
                    "hidden": tr("hidden by its condition")}[state]
            it = QListWidgetItem(ic(*icon[state]), f"{q['label']}: {text}")
            self.lines.addItem(it)
        for p in res["missing"]:
            self.lines.addItem(QListWidgetItem(ic("alert-triangle", t["warn"]), p))


# ---- the editor ---------------------------------------------------------------------------------------------------

class TemplateEditor(QDialog):
    """Edit one template. `saved(id)` is emitted after every save. Build it with `for_template`, `new_template` or
    directly from a schema."""

    saved = pyqtSignal(str)

    def __init__(self, schema=None, meta=None, settings_dir=None, saved_rev=None, parent=None, jobs_using=None):
        super().__init__(parent)
        self.setObjectName("CapEditor")
        self.setWindowTitle(tr("Template editor"))
        self.resize(1280, 780)
        self.setMinimumSize(980, 600)
        self.settings_dir = settings_dir
        taken = {t["id"] for t in capture_library.entries(settings_dir)}
        self.doc = EditorDoc(schema, meta, taken_ids=taken)
        self.saved_rev = saved_rev
        self.is_new = saved_rev is None
        self.jobs_using = jobs_using
        self._ref = None
        self._loading = 0
        self._items = {}
        self._features = set()
        self._gated = []        # (feature, form, widget, bypass_job)
        self._rows = {}         # row name -> (form, widget)
        self.preview = None
        self._preview_note = None
        self._ask_unsaved = self._prompt_unsaved
        self._tick = QTimer(self)
        self._tick.setSingleShot(True)
        self._tick.setInterval(220)
        self._tick.timeout.connect(self._refresh_side)
        self._say_timer = QTimer(self)
        self._say_timer.setSingleShot(True)
        self._say_timer.timeout.connect(lambda: self.say(""))
        self._applied = None

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)
        self._build_top(root)
        body = QSplitter()
        body.setChildrenCollapsible(False)
        body.addWidget(self._build_palette())
        body.addWidget(self._build_outline())
        body.addWidget(self._build_props())
        body.addWidget(self._build_side())
        body.setStretchFactor(1, 2)
        body.setStretchFactor(2, 2)
        body.setStretchFactor(3, 2)
        body.setSizes([165, 325, 400, 320])
        root.addWidget(body, 1)
        self._build_bottom(root)
        self._shortcuts()
        self.doc.subscribe(self._on_doc)
        self._restyle()
        self.rebuild_tree()
        self.select(JOB_REF if self.doc.job_questions else TEMPLATE)
        self._update_chrome()
        self._refresh_side()

    # ---- construction -------------------------------------------------------------------------------------------
    @classmethod
    def for_template(cls, sid, settings_dir=None, parent=None, jobs_using=None):
        """The editor of an office template, or of a copy of a built-in (nothing is written until it is saved)."""
        e = capture_library.entry(sid, settings_dir)
        if e is None:
            raise KeyError(sid)
        if e["source"] == "builtin":
            taken = {t["id"] for t in capture_library.entries(settings_dir)}
            s = dict(e["schema"], id=capture_library.unique_id(sid + "_copy", taken), rev=1,
                     title=tr("{title} (copy)").format(title=e["title"])[:80])
            meta = dict(e["meta"], base=f"{sid}@{e['rev']}")
            meta.pop("note", None)
            return cls(s, meta, settings_dir, None, parent, jobs_using)
        return cls(e["schema"], e["meta"], settings_dir, e["rev"], parent, jobs_using)

    @classmethod
    def new_template(cls, settings_dir=None, parent=None):
        return cls(None, None, settings_dir, None, parent)

    def _build_top(self, root):
        top = QHBoxLayout()
        top.setSpacing(8)
        self.title_edit = QLineEdit(self.doc.title)
        self.title_edit.setPlaceholderText(tr("Template title"))
        self.title_edit.setAccessibleName(tr("Template title"))
        self.title_edit.setMinimumWidth(280)
        self.title_edit.setMaxLength(80)
        self.title_edit.textEdited.connect(lambda t: self.doc.set_title(t))
        top.addWidget(self.title_edit, 2)
        self.state_chip = Chip("", "neutral")
        self.dirty_chip = Chip(tr("Unsaved changes"), "warn")
        top.addWidget(self.state_chip)
        top.addWidget(self.dirty_chip)
        top.addStretch(1)
        self.undo_btn = self._tool(tr("Undo"), "arrow-back-up", self.undo)
        self.redo_btn = self._tool(tr("Redo"), "arrow-forward-up", self.redo)
        top.addWidget(self.undo_btn)
        top.addWidget(self.redo_btn)
        self.settings_btn = self._tool(tr("Template settings"), "adjustments", lambda: self.select(TEMPLATE))
        top.addWidget(self.settings_btn)
        self.menu_btn = MoreButton()
        self.menu_btn.add(tr("Version history…"), self.show_history, "history")
        self.menu_btn.add(tr("Export…"), self.export_draft, "file-export")
        top.addWidget(self.menu_btn)
        root.addLayout(top)
        self.note_line = QLabel("")
        self.note_line.setObjectName("Hint")
        root.addWidget(self.note_line)

    def _tool(self, tip, icon, fn):
        b = QToolButton()
        b.setObjectName("Flat")
        b.setToolTip(tip)
        b.setAccessibleName(tip)
        b.clicked.connect(lambda _=False: fn())
        return b

    def _build_palette(self):
        box = QFrame()
        box.setObjectName("CapPalette")
        box.setMinimumWidth(150)
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(4)
        self.palette_buttons = {}

        def group(title):
            lab = QLabel(safe_shown(title))
            lab.setObjectName("Hint")
            v.addWidget(lab)

        group(tr("Structure"))
        for spec, text, icon in (("node:section", tr("Section"), "section"), ("node:repeat", tr("Repeating group"), "stack-2"),
                                 ("node:photo", tr("Photo item"), "photo")):
            self._palette_add(v, spec, text, icon)
        v.addSpacing(8)
        group(tr("Questions"))
        names = dict(type_names())
        for t in ("text", "number", "integer", "choice", "multi", "yesno", "date", "barcode", "time", "longtext", "info"):
            self._palette_add(v, f"q:{t}", names[t], TYPE_ICON[t])
        v.addStretch(1)
        return box

    def _palette_add(self, layout, spec, text, icon):
        b = PaletteButton(spec, text, icon)
        b.clicked.connect(lambda _=False, s=spec: self.add(s))
        layout.addWidget(b)
        self.palette_buttons[spec] = b

    def _build_outline(self):
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        bar = QHBoxLayout()
        title = QLabel(tr("Template structure"))
        title.setObjectName("Title")
        bar.addWidget(title)
        bar.addStretch(1)
        self.up_btn = self._tool(tr("Move up"), "chevron-up", lambda: self.shift(-1))
        self.down_btn = self._tool(tr("Move down"), "chevron-down", lambda: self.shift(1))
        self.dup_btn = self._tool(tr("Duplicate"), "copy", self.duplicate)
        self.del_btn = self._tool(tr("Remove"), "trash", self.remove_selected)
        for b in (self.up_btn, self.down_btn, self.dup_btn, self.del_btn):
            bar.addWidget(b)
        v.addLayout(bar)
        self.tree = OutlineTree()
        self.tree.currentItemChanged.connect(self._on_current)
        self.tree.dropRequested.connect(self.apply_drop)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        v.addWidget(self.tree, 1)
        self.status = QLabel("")
        self.status.setObjectName("Hint")
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        return box

    # ---- properties panel ---------------------------------------------------------------------------------------
    def _build_props(self):
        self.pages = QStackedWidget()
        self.pages.addWidget(self._page_template())
        self.pages.addWidget(self._page_job())
        self.pages.addWidget(self._page_node())
        self.pages.addWidget(self._page_question())
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(8, 0, 4, 0)
        self.props_title = QLabel("")
        self.props_title.setObjectName("Title")
        hl.addWidget(self.props_title)
        hl.addWidget(self.pages)
        hl.addStretch(1)
        scroll.setWidget(holder)
        scroll.setMinimumWidth(360)
        return scroll

    @staticmethod
    def _form():
        f = QFormLayout()
        f.setLabelAlignment(Qt.AlignmentFlag.AlignLeading)
        f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        f.setVerticalSpacing(8)
        return f

    def _gate(self, feature, form, widget, job_ok=False):
        self._gated.append((feature, form, widget, job_ok))

    def _page_template(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        f = self._form()
        v.addLayout(f)
        self.t_desc = QLineEdit()
        self.t_desc.setMaxLength(200)
        self.t_desc.setPlaceholderText(tr("What this template is for"))
        self.t_desc.textEdited.connect(lambda t: self.doc.set_meta("desc", t, coalesce=True))
        f.addRow(tr("Description"), self.t_desc)
        self.t_icon = QComboBox()
        names = _icon_names()
        for key, name in ICON_CHOICES:
            self.t_icon.addItem(ic(key, tokens(self)["icon"]), names[name], key)
        self.t_icon.currentIndexChanged.connect(self._on_icon)
        f.addRow(tr("Icon"), self.t_icon)
        self.t_note = QLineEdit()
        self.t_note.setMaxLength(300)
        self.t_note.setPlaceholderText(tr("What changed in this version (optional)"))
        self.t_note.textEdited.connect(lambda t: self.doc.set_meta("note", t, coalesce=True))
        f.addRow(tr("Version note"), self.t_note)
        self.t_adv = _Disclosure(tr("Advanced"))
        v.addWidget(self.t_adv)
        self.t_id = QLabel("")
        self.t_id.setObjectName("Hint")
        self.t_id.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.t_adv.form.addRow(tr("Template ID"), self.t_id)
        self.t_gps = GpsBox()
        self.t_gps.changed.connect(lambda g: self._loading or self.doc.set_gps(g))
        self.t_adv.form.addRow(self.t_gps)
        self.t_pages = QCheckBox(tr("Show one section at a time"))
        self.t_pages.toggled.connect(lambda on: self._loading or self.doc.set_pages(on))
        self.t_adv.form.addRow(self.t_pages)
        self._gate("pages", self.t_adv.form, self.t_pages)
        self._rows["t_pages"] = (self.t_adv.form, self.t_pages)
        return page

    def _page_job(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        lab = QLabel(tr("These questions are answered at the office when a job is created. The job takes its name from "
                        "the question marked as naming it."))
        lab.setObjectName("Hint")
        lab.setWordWrap(True)
        v.addWidget(lab)
        b = QPushButton(tr("Add a question"))
        b.clicked.connect(lambda: self.add("q:text"))
        v.addWidget(b, 0, Qt.AlignmentFlag.AlignLeading)
        return page

    def _page_node(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        f = self._form()
        v.addLayout(f)
        self.n_label = QLineEdit()
        self.n_label.setMaxLength(60)
        self.n_label.textEdited.connect(lambda t: self._set_node("label", t, True))
        f.addRow(tr("Name"), self.n_label)
        self.n_req = QCheckBox(tr("Required"))
        self.n_req.toggled.connect(lambda on: self._loading or self._set_node("req", on))
        f.addRow(self.n_req)
        ph = QWidget()
        pl = QHBoxLayout(ph)
        pl.setContentsMargins(0, 0, 0, 0)
        self.n_pmin = QSpinBox()
        self.n_pmax = QSpinBox()
        for s in (self.n_pmin, self.n_pmax):
            s.setRange(0, MAX_PHOTOS)
            s.valueChanged.connect(self._on_photos)
        self.n_pmin.setPrefix(tr("Min:") + " ")
        self.n_pmax.setPrefix(tr("Max:") + " ")
        pl.addWidget(self.n_pmin)
        pl.addWidget(self.n_pmax)
        f.addRow(tr("Photos"), ph)
        self.n_photo_hint = QLabel(tr("Set the maximum to 0 for an item without photos."))
        self.n_photo_hint.setObjectName("Hint")
        self.n_photo_hint.setWordWrap(True)
        f.addRow(self.n_photo_hint)
        self.n_repeat = QCheckBox(tr("Repeating group (added in the field)"))
        self.n_repeat.toggled.connect(self._on_repeat)
        f.addRow(self.n_repeat)
        rp = QWidget()
        rl = QHBoxLayout(rp)
        rl.setContentsMargins(0, 0, 0, 0)
        self.n_rmin = QSpinBox()
        self.n_rmax = QSpinBox()
        for s in (self.n_rmin, self.n_rmax):
            s.setRange(0, MAX_REPEAT)
            s.valueChanged.connect(self._on_repeat_range)
        self.n_rmin.setPrefix(tr("Min:") + " ")
        self.n_rmax.setPrefix(tr("Max:") + " ")
        rl.addWidget(self.n_rmin)
        rl.addWidget(self.n_rmax)
        f.addRow(tr("Repeat count:"), rp)
        self._node_form = f
        self._rows["n_repeat_range"] = (f, rp)
        adv = _Disclosure(tr("Advanced"))
        v.addWidget(adv)
        self.n_adv = adv
        self.n_id = QLabel("")
        self.n_id.setObjectName("Hint")
        self.n_id.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        adv.form.addRow(tr("Item ID:"), self.n_id)
        self.n_gps = GpsBox()
        self.n_gps.changed.connect(lambda g: self._loading or self._set_node("gps", g))
        adv.form.addRow(self.n_gps)
        self.n_hint = QLineEdit()
        self.n_hint.setMaxLength(160)
        self.n_hint.textEdited.connect(lambda t: self._set_node("hint", t, True))
        adv.form.addRow(tr("Instructions"), self.n_hint)
        self._gate("node_hint", adv.form, self.n_hint)
        sh = QWidget()
        sl = QHBoxLayout(sh)
        sl.setContentsMargins(0, 0, 0, 0)
        self.n_bearing = QSpinBox()
        self.n_bearing.setRange(-1, 359)
        self.n_bearing.setSpecialValueText(tr("Any"))
        self.n_bearing.setSuffix("°")
        self.n_tol = QSpinBox()
        self.n_tol.setRange(1, 180)
        self.n_tol.setValue(30)
        self.n_tol.setPrefix("± ")
        self.n_tol.setSuffix("°")
        self.n_orient = QComboBox()
        self.n_orient.addItem(tr("Any"), "")
        self.n_orient.addItem(tr("Landscape"), "l")
        self.n_orient.addItem(tr("Portrait"), "p")
        for w in (self.n_bearing, self.n_tol):
            w.valueChanged.connect(self._on_shot)
        self.n_orient.currentIndexChanged.connect(self._on_shot)
        sl.addWidget(self.n_bearing)
        sl.addWidget(self.n_tol)
        sl.addWidget(self.n_orient)
        adv.form.addRow(tr("Camera direction"), sh)
        sh.setToolTip(tr("Optional guide for the phone: the bearing the camera should face (0-359° from north), how far it may be off (±), and whether to hold the phone sideways or upright. Any means no requirement."))
        self._gate("shot", adv.form, sh)
        self.n_cond = CondBox()
        self.n_cond.changed.connect(lambda c: self._loading or self._set_node("if", c))
        adv.form.addRow(tr("Show only if…"), self.n_cond)
        self._gate("cond", adv.form, self.n_cond)
        self._rows["n_shot"] = (adv.form, sh)
        return page

    def _page_question(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        f = self._form()
        v.addLayout(f)
        self._qform = f
        self.q_label = QLineEdit()
        self.q_label.setMaxLength(60)
        self.q_label.textEdited.connect(lambda t: self._set_q("label", t, True))
        f.addRow(tr("Question"), self.q_label)
        self.q_type = QComboBox()
        self.q_type.currentIndexChanged.connect(self._on_qtype)
        f.addRow(tr("Type"), self.q_type)
        self.q_req = QCheckBox(tr("Required"))
        self.q_req.toggled.connect(lambda on: self._loading or self._set_q("req", on))
        f.addRow(self.q_req)
        self.q_title = QCheckBox(tr("Use the answer as the name"))
        self.q_title.setToolTip(tr("For a repeating group or a job: what is answered here titles each copy, for example the name of the floor or of the job."))
        self.q_title.toggled.connect(lambda on: self._loading or self._set_q("title", on))
        f.addRow(self.q_title)
        self.q_choices = ChoicesEditor()
        self.q_choices.changed.connect(lambda c: self._loading or self._set_q("choices", c, True))
        f.addRow(tr("Choices"), self.q_choices)
        mm = QWidget()
        ml = QHBoxLayout(mm)
        ml.setContentsMargins(0, 0, 0, 0)
        self.q_min = QLineEdit()
        self.q_max = QLineEdit()
        for w, ph in ((self.q_min, tr("Min:")), (self.q_max, tr("Max:"))):
            w.setPlaceholderText(ph)
            w.textEdited.connect(self._on_minmax)
            ml.addWidget(w)
        f.addRow(tr("Allowed range"), mm)
        self._rows["q_range"] = (f, mm)
        adv = _Disclosure(tr("Advanced"))
        v.addWidget(adv)
        self.q_adv = adv
        af = adv.form
        self.q_name = QLabel("")
        self.q_name.setObjectName("Hint")
        self.q_name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        af.addRow(tr("Column name"), self.q_name)
        self.q_hint = QLineEdit()
        self.q_hint.setMaxLength(120)
        self.q_hint.textEdited.connect(lambda t: self._set_q("hint", t, True))
        af.addRow(tr("Help text"), self.q_hint)
        self._gate("hint", af, self.q_hint)
        self.q_unit = QLineEdit()
        self.q_unit.setMaxLength(12)
        self.q_unit.textEdited.connect(lambda t: self._set_q("unit", t, True))
        af.addRow(tr("Unit"), self.q_unit)
        self._gate("unit", af, self.q_unit)
        self.q_dec = QSpinBox()
        self.q_dec.setRange(-1, 6)
        self.q_dec.setSpecialValueText(tr("Any"))
        self.q_dec.valueChanged.connect(lambda n: self._loading or self._set_q("dec", None if n < 0 else n))
        af.addRow(tr("Decimals"), self.q_dec)
        self._gate("dec", af, self.q_dec)
        self.q_def_text = QLineEdit()
        self.q_def_text.textEdited.connect(lambda t: self._set_q("def", t, True))
        self.q_def_combo = QComboBox()
        self.q_def_combo.currentIndexChanged.connect(lambda _i: self._loading or self._set_q("def", self.q_def_combo.currentData()))
        self.q_def = QStackedWidget()
        self.q_def.addWidget(self.q_def_text)
        self.q_def.addWidget(self.q_def_combo)
        self.q_def.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        af.addRow(tr("Default value"), self.q_def)
        self._gate("default", af, self.q_def, job_ok=True)
        ln = QWidget()
        ll = QHBoxLayout(ln)
        ll.setContentsMargins(0, 0, 0, 0)
        self.q_lmin = QSpinBox()
        self.q_lmax = QSpinBox()
        for s in (self.q_lmin, self.q_lmax):
            s.setRange(0, 2000)
            s.valueChanged.connect(self._on_len)
        self.q_lmin.setPrefix(tr("Min:") + " ")
        self.q_lmax.setPrefix(tr("Max:") + " ")
        self.q_lmax.setValue(250)
        ll.addWidget(self.q_lmin)
        ll.addWidget(self.q_lmax)
        af.addRow(tr("Text length"), ln)
        self._gate("len", af, ln)
        self.q_pat = QComboBox()
        self.q_pat.addItem(tr("Any text"), "")
        for key, name in _pattern_names().items():
            self.q_pat.addItem(name, key)
        self.q_pat.currentIndexChanged.connect(lambda _i: self._loading or self._set_q("pat", self.q_pat.currentData() or None))
        af.addRow(tr("Text must be"), self.q_pat)
        self._gate("pat", af, self.q_pat)
        self.q_other = QCheckBox(tr("Let the surveyor write another answer"))
        self.q_other.toggled.connect(lambda on: self._loading or self._set_q("other", on))
        af.addRow(self.q_other)
        self._gate("other", af, self.q_other)
        self.q_cond = CondBox()
        self.q_cond.changed.connect(lambda c: self._loading or self._set_q("if", c))
        af.addRow(tr("Show only if…"), self.q_cond)
        self._gate("cond", af, self.q_cond)
        self._qrows = {"hint": (af, self.q_hint), "unit": (af, self.q_unit), "dec": (af, self.q_dec), "def": (af, self.q_def),
                       "len": (af, ln), "pat": (af, self.q_pat), "other": (af, self.q_other), "cond": (af, self.q_cond)}
        return page

    # ---- side pane and bottom -----------------------------------------------------------------------------------
    def _build_side(self):
        self.tabs = QTabWidget()
        self.tabs.setMinimumWidth(300)
        ph = QWidget()
        pv = QVBoxLayout(ph)
        pv.setContentsMargins(0, 6, 0, 0)
        bar = QHBoxLayout()
        bar.addStretch(1)
        self.dark_btn = QPushButton(tr("Dark"))
        self.dark_btn.setCheckable(True)
        self.dark_btn.toggled.connect(self._on_dark)
        bar.addWidget(self.dark_btn)
        pv.addLayout(bar)
        self.preview_host = QVBoxLayout()
        pv.addLayout(self.preview_host, 1)
        self.preview_note = QLabel("")
        self.preview_note.setObjectName("Hint")
        self.preview_note.setWordWrap(True)
        pv.addWidget(self.preview_note)
        self.tabs.addTab(ph, tr("Phone preview"))
        self.sim = SimulatorPane()
        self.tabs.addTab(self.sim, tr("Try it"))
        pr = QWidget()
        prv = QVBoxLayout(pr)
        prv.setContentsMargins(0, 6, 0, 0)
        self.problems = QListWidget()
        self.problems.itemClicked.connect(self._on_problem)
        self.problems.setWordWrap(True)
        prv.addWidget(self.problems)
        self.tabs.addTab(pr, tr("Problems"))
        self.tabs.currentChanged.connect(self._tab_changed)
        return self.tabs

    def _build_bottom(self, root):
        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.size_label = QLabel("")
        self.size_label.setObjectName("Hint")
        self.meter = MeterBar(0, capture.MAX_SCHEMA_BYTES)
        self.meter.setFixedWidth(140)
        self.problem_chip = Chip("", "ok")
        self.problem_chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.problem_chip.mousePressEvent = lambda e: self.tabs.setCurrentIndex(2)
        bar.addWidget(self.size_label)
        bar.addWidget(self.meter)
        bar.addWidget(self.problem_chip)
        bar.addStretch(1)
        self.cancel_btn = QPushButton(tr("Close"))
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = QPushButton("")
        self.save_btn.setObjectName("Primary")
        self.save_btn.clicked.connect(lambda: self.save(close=True))
        bar.addWidget(self.cancel_btn)
        bar.addWidget(self.save_btn)
        root.addLayout(bar)

    def _shortcuts(self):
        def sc(keys, fn, ctx=Qt.ShortcutContext.WindowShortcut, widget=None):
            s = QShortcut(QKeySequence(keys), widget or self)
            s.setContext(ctx)
            s.activated.connect(fn)
            return s
        sc("Ctrl+Z", self.undo)
        sc("Ctrl+Y", self.redo)
        sc("Ctrl+Shift+Z", self.redo)
        sc("Ctrl+S", lambda: self.save(close=False))
        sc("Ctrl+D", self.duplicate, Qt.ShortcutContext.WidgetWithChildrenShortcut, self.tree)
        sc("Del", self.remove_selected, Qt.ShortcutContext.WidgetShortcut, self.tree)
        sc("Alt+Up", lambda: self.shift(-1), Qt.ShortcutContext.WidgetWithChildrenShortcut, self.tree)
        sc("Alt+Down", lambda: self.shift(1), Qt.ShortcutContext.WidgetWithChildrenShortcut, self.tree)

    # ---- look ---------------------------------------------------------------------------------------------------
    def _restyle(self):
        t = tokens(self)
        if t == self._applied:
            return
        self._applied = t
        self.setStyleSheet(qss(t, "CapEditor") + f"""
#CapEditor QTreeWidget, #CapEditor QListWidget {{ background: {t['base']}; border: 1px solid {t['border']}; border-radius: 8px; }}
#CapEditor QTreeWidget::item {{ padding: 3px 2px; }}
#CapEditor QTreeWidget::item:selected {{ background: {t['accent_soft']}; color: {t['text']}; }}
#CapEditor QListWidget::item:selected {{ background: {t['accent_soft']}; color: {t['text']}; }}
#CapEditor QTabWidget::pane {{ border: none; border-top: 1px solid {t['border']}; }}
#CapEditor QPushButton#PaletteBtn {{ text-align: start; padding: 6px 10px; border: 1px solid {t['border']}; border-radius: 6px;
    background: {t['panel']}; }}
#CapEditor QPushButton#PaletteBtn:hover {{ background: {t['hover']}; border-color: {t['mid']}; }}
#CapEditor QPushButton#PaletteBtn:disabled {{ color: {t['text_disabled']}; }}
#CapEditor QLineEdit, #CapEditor QComboBox, #CapEditor QSpinBox, #CapEditor QDoubleSpinBox {{ padding: 4px 6px; }}
""")
        for b, name in ((self.undo_btn, "arrow-back-up"), (self.redo_btn, "arrow-forward-up"), (self.settings_btn, "adjustments"),
                        (self.up_btn, "chevron-up"), (self.down_btn, "chevron-down"), (self.dup_btn, "copy"),
                        (self.del_btn, "trash")):
            b.setIcon(ic(name, t["icon"]))
        for b in self.palette_buttons.values():
            b.setIcon(ic(b.icon_name, t["icon"]))
        self.dark_btn.setIcon(ic("moon", t["icon"]))
        self.save_btn.setIcon(ic("device-floppy", t["accent_text"]))
        self.t_adv.set_open(self.t_adv.button.isChecked())
        self.n_adv.set_open(self.n_adv.button.isChecked())
        self.q_adv.set_open(self.q_adv.button.isChecked())

    def showEvent(self, e):  # noqa: N802
        self._restyle()
        super().showEvent(e)
        if self.tabs.currentIndex() == 0:
            self._tab_changed(0)

    def changeEvent(self, e):  # noqa: N802
        super().changeEvent(e)
        if e.type() == e.Type.PaletteChange:
            self._applied = None
            self._restyle()

    # ---- outline ------------------------------------------------------------------------------------------------
    def _row(self, parent, ref, text, icon, detail, req=False):
        t = tokens(self)
        it = QTreeWidgetItem(parent, [text, detail, "*" if req else ""])
        it.setData(0, Qt.ItemDataRole.UserRole, ref)
        it.setIcon(0, ic(icon, t["icon"], soft=True))
        it.setForeground(1, QColor(t["text_dim"]))
        it.setForeground(2, QColor(t["accent"]))
        if req:
            it.setToolTip(2, tr("Required"))
        return it

    def _q_text(self, q):
        return q["label"] or tr("(no text)")

    def _fill_node(self, parent, n, names):
        it = self._row(parent, node_ref(n["id"]), n["label"] or tr("(no name)"), KIND_ICON[node_kind(n)], node_detail(n),
                       n.get("req", True))
        self._items[node_ref(n["id"])] = it
        for q in n.get("q") or ():
            qi = self._row(it, q_ref(n["id"], q["name"]), self._q_text(q), TYPE_ICON.get(q["type"], "abc"),
                           question_detail(q, names), q.get("req"))
            self._items[q_ref(n["id"], q["name"])] = qi
        for c in n.get("nodes") or ():
            self._fill_node(it, c, names)
        return it

    def rebuild_tree(self):
        """Rebuild every row from the document (keeps the selection and what was folded)."""
        names = dict(type_names())
        folded = {r for r, it in self._items.items() if not it.isExpanded()}
        keep = self._ref
        self.tree.blockSignals(True)
        self.tree.clear()
        self._items = {}
        job = self._row(self.tree, JOB_REF, tr("Job data (filled in at the office)"), KIND_ICON["job"], "")
        job.setFlags(job.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
        self._items[JOB_REF] = job
        for q in self.doc.job_questions:
            qi = self._row(job, q_ref("", q["name"]), self._q_text(q), TYPE_ICON.get(q["type"], "abc"),
                           question_detail(q, names), q.get("req"))
            self._items[q_ref("", q["name"])] = qi
        for n in self.doc.nodes:
            self._fill_node(self.tree, n, names)
        self.tree.expandAll()
        for r in folded:
            if r in self._items:
                self._items[r].setExpanded(False)
        self.tree.blockSignals(False)
        if keep in self._items:
            self.tree.setCurrentItem(self._items[keep])

    def _update_row(self, ref):
        it = self._items.get(ref)
        if it is None or not self.doc.has_ref(ref):
            return
        names = dict(type_names())
        if ref[0] == "node":
            n = self.doc.node(ref[1])
            it.setText(0, n["label"] or tr("(no name)"))
            it.setText(1, node_detail(n))
            it.setText(2, "*" if n.get("req", True) else "")
            it.setIcon(0, ic(KIND_ICON[node_kind(n)], tokens(self)["icon"], soft=True))
        elif ref[0] == "q":
            q = self.doc.question(ref[1], ref[2])
            it.setText(0, self._q_text(q))
            it.setText(1, question_detail(q, names))
            it.setText(2, "*" if q.get("req") else "")
            it.setIcon(0, ic(TYPE_ICON.get(q["type"], "abc"), tokens(self)["icon"], soft=True))

    def row_texts(self, ref):
        it = self._items[ref]
        return [it.text(i) for i in range(3)]

    def outline_refs(self):
        """The refs of the rows in display order."""
        out = []

        def go(parent):
            for i in range(parent.childCount()):
                c = parent.child(i)
                out.append(c.data(0, Qt.ItemDataRole.UserRole))
                go(c)
        go(self.tree.invisibleRootItem())
        return out

    def select(self, ref):
        """Select a row (or the template settings with TEMPLATE) and show its properties."""
        if ref in self._items:
            self.tree.setCurrentItem(self._items[ref])
        else:
            self.tree.setCurrentItem(None)
            self._ref = ref if ref == TEMPLATE else None
            self._show_ref(self._ref)

    def _on_current(self, cur, _prev):
        ref = self.tree.ref_of(cur)
        if ref != self._ref:
            self.doc.break_coalesce()
        self._ref = ref
        self._show_ref(ref)
        self._update_chrome()
        self._tick.start()

    def current_ref(self):
        return self._ref

    def say(self, text, warn=True):
        """A one-line message under the outline (why a move was refused)."""
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {tokens(self)['warn' if warn else 'text_dim']};" if text else "")
        if text:
            self._say_timer.start(7000)

    # ---- editing the structure ----------------------------------------------------------------------------------
    def _node_slot(self, ref):
        if ref and ref[0] == "node":
            return self.doc.parent_of(ref), self.doc.index_of(ref) + 1
        if ref and ref[0] == "q" and ref[1]:
            nref = node_ref(ref[1])
            return self.doc.parent_of(nref), self.doc.index_of(nref) + 1
        return "", None

    def _question_slot(self, ref):
        if ref and ref[0] == "q":
            return ref[1], self.doc.index_of(ref) + 1
        if ref and ref[0] == "node":
            return ref[1], None
        if ref == JOB_REF:
            return "", None
        raise EditRefused(tr("Select an item first, then add the question"))

    def add(self, spec):
        """Add what the palette entry `spec` names ("node:section", "node:photo", "node:repeat", "q:text" ...) after
        the selection; returns the new ref (None when refused, the reason is shown under the outline)."""
        kind, _, what = spec.partition(":")
        try:
            if kind == "node":
                parent, idx = self._node_slot(self._ref)
                new = node_ref(self.doc.add_node(what, parent, idx))
            else:
                scope, idx = self._question_slot(self._ref)
                new = q_ref(scope, self.doc.add_question(scope, what, idx))
        except EditRefused as e:
            self.say(str(e))
            return None
        self.say("")
        self.select(new)
        self._focus_name()
        return new

    def _focus_name(self):
        w = self.n_label if self._ref and self._ref[0] == "node" else self.q_label if self._ref and self._ref[0] == "q" else None
        if w is not None:
            w.setFocus()
            w.selectAll()

    def remove_selected(self):
        ref = self._ref
        if not ref or ref[0] not in ("node", "q") or not self.doc.has_ref(ref):
            return False
        lst, i = self.doc.siblings(ref), self.doc.index_of(ref)
        others = [x for j, x in enumerate(lst) if j != i]
        if others:  # the neighbour that takes its place
            x = others[min(i, len(others) - 1)]
            cand = node_ref(x["id"]) if ref[0] == "node" else q_ref(ref[1], x["name"])
        elif ref[0] == "q":
            cand = node_ref(ref[1]) if ref[1] else JOB_REF
        else:
            parent = self.doc.parent_of(ref)
            cand = node_ref(parent) if parent else TEMPLATE
        try:
            self.doc.remove(ref)
        except EditRefused as e:
            self.say(str(e))
            return False
        self.select(cand)
        return True

    def duplicate(self):
        if not self._ref or self._ref[0] not in ("node", "q"):
            return None
        try:
            new = self.doc.duplicate(self._ref)
        except EditRefused as e:
            self.say(str(e))
            return None
        self.select(new)
        return new

    def shift(self, delta):
        ref = self._ref
        if not ref or ref[0] not in ("node", "q"):
            return False
        try:
            moved = self.doc.shift(ref, delta)
        except EditRefused as e:
            self.say(str(e))
            return False
        self.select(ref)
        return moved

    def outdent(self):
        ref = self._ref
        if ref and ref[0] == "node":
            try:
                ok = self.doc.outdent(ref[1])
            except EditRefused as e:
                self.say(str(e))
                return False
            self.select(ref)
            return ok
        return False

    def indent(self):
        ref = self._ref
        if ref and ref[0] == "node":
            try:
                ok = self.doc.indent(ref[1])
            except EditRefused as e:
                self.say(str(e))
                return False
            self.select(ref)
            return ok
        return False

    def undo(self):
        return self.doc.undo()

    def redo(self):
        return self.doc.redo()

    def _tree_menu(self, pos):
        ref = self.tree.ref_of(self.tree.itemAt(pos))
        if ref is None:
            return
        if ref != self._ref and ref in self._items:
            self.select(ref)
        from ..menus.panels import Popup
        from ..menus.specs.panels import tree_spec

        if ref[0] in ("node", "q"):
            menu = Popup(self, tree_spec(ref))
            menu.popup(self.tree.viewport().mapToGlobal(pos))

    def _tree_action(self, ref, op):
        if ref != self._ref or ref not in self._items:
            return
        if op in ("up", "down"):
            self.shift(-1 if op == "up" else 1)
        else:
            getattr(self, op)()

    # ---- drag and drop ------------------------------------------------------------------------------------------
    def apply_drop(self, source, target, pos):
        """Carry out a drop: `source` is ("new", spec) or ("move", ref); `target` is the ref under the pointer (None:
        empty space); `pos` is above / below / on / viewport. A refused drop says why and changes nothing."""
        try:
            kind = source[0]
            ref = source[1] if kind == "move" else None
            if kind == "new":
                what, _, sub = source[1].partition(":")
                is_node = what == "node"
            else:
                is_node = ref[0] == "node"
            if is_node:
                parent, idx = self._drop_node_slot(target, pos)
                if kind == "new":
                    new = node_ref(self.doc.add_node(sub, parent, idx))
                else:
                    self.doc.move_node(ref[1], parent, idx)
                    new = ref
            else:
                scope, idx = self._drop_q_slot(target, pos)
                if kind == "new":
                    new = q_ref(scope, self.doc.add_question(scope, sub, idx))
                else:
                    new = self.doc.move_question(ref[1], ref[2], scope, idx)
        except EditRefused as e:
            self.say(str(e))
            return False
        self.say("")
        self.select(new)
        return True

    def _drop_node_slot(self, target, pos):
        d = self.doc
        if target is None or pos == "viewport" or target in (JOB_REF, TEMPLATE):
            return "", (0 if target == JOB_REF and pos in ("above", "on", "below") else None)
        if target[0] == "q":
            if not target[1]:
                return "", 0
            return target[1], None
        parent = d.parent_of(target)
        if pos == "on":
            return target[1], None
        i = d.index_of(target)
        return parent, i if pos == "above" else i + 1

    def _drop_q_slot(self, target, pos):
        d = self.doc
        if target is None or pos == "viewport" or target == TEMPLATE:
            raise EditRefused(tr("A question must be inside an item"))
        if target == JOB_REF:
            return "", None
        if target[0] == "q":
            i = d.index_of(target)
            return target[1], i if pos == "above" else i + 1
        if pos == "on":
            return target[1], None
        parent = d.parent_of(target)
        if not parent:
            raise EditRefused(tr("A question must be inside an item"))
        return parent, None

    # ---- the document changed -----------------------------------------------------------------------------------
    def _on_doc(self, kind, ref):
        if kind == "prop":
            self._update_row(ref)
        else:
            self.rebuild_tree()
            if self._ref not in self._items and self._ref != TEMPLATE:
                self._ref = None
                self.tree.setCurrentItem(self._items.get(JOB_REF))
            if kind in ("history", "settings") or self._ref is None or self._ref == TEMPLATE:
                self._show_ref(self._ref)
            if kind == "history":
                self._sync_title()
        self._update_chrome()
        self._tick.start()

    def _sync_title(self):
        if self.title_edit.text() != self.doc.title and not self.title_edit.hasFocus():
            self.title_edit.setText(self.doc.title)

    def _update_chrome(self):
        d = self.doc
        self.undo_btn.setEnabled(d.can_undo)
        self.redo_btn.setEnabled(d.can_redo)
        sel = self._ref
        real = bool(sel) and sel[0] in ("node", "q") and d.has_ref(sel)
        for b in (self.dup_btn, self.del_btn, self.up_btn, self.down_btn):
            b.setEnabled(real)
        if self.is_new:
            self.state_chip.setText(tr("New template"))
            self.state_chip.setKind("accent")
        else:
            self.state_chip.setText(tr("Custom v{n}").format(n=self.saved_rev))
            self.state_chip.setKind("accent")
        self.dirty_chip.setVisible(d.dirty)
        self.save_btn.setText(tr("Save as version {n}").format(n=self.next_rev()))
        self.save_btn.setEnabled(d.dirty or self.is_new)
        if self.jobs_using:
            self.note_line.setText(tr("Changes apply to new jobs only; {n} existing jobs keep their own copy.").format(n=self.jobs_using))
        else:
            self.note_line.setText(tr("Changes apply to new jobs only. Jobs already created keep their own copy."))
        base = d.meta.get("base")
        if base and self.is_new:
            self.note_line.setText(self.note_line.text() + "  " + tr("Based on {base}").format(base=lri(base)))

    def next_rev(self):
        """The version number the next save writes."""
        return self.doc.rev if self.saved_rev is None else self.saved_rev + 1

    # ---- showing the properties of the selection ----------------------------------------------------------------
    def refresh_features(self):
        self._features = set(capture_library.phone_features())
        for spec, b in self.palette_buttons.items():
            if spec.startswith("q:") and spec[2:] in NEW_TYPES:
                b.setVisible("new_types" in self._features)

    def feature_visible(self, feature):
        return feature in self._features

    def _gate_rows(self, job=False):
        for feature, form, widget, job_ok in self._gated:
            on = feature in self._features or (job and job_ok)
            applies = getattr(widget, "_applies", True)
            _row_visible(form, widget, on and applies)

    def tier_b_widgets(self):
        """{feature: [widgets]} of the controls that exist only for phone features (visible or not)."""
        out = {}
        for feature, _form, widget, _j in self._gated:
            out.setdefault(feature, []).append(widget)
        return out

    def _show_ref(self, ref):
        self.refresh_features()
        self._loading += 1
        try:
            if ref and ref[0] == "node" and self.doc.has_node(ref[1]):
                self.props_title.setText(tr("Item"))
                self._fill_node_page(ref[1])
                self.pages.setCurrentIndex(2)
            elif ref and ref[0] == "q" and self.doc.has_ref(ref):
                self.props_title.setText(tr("Question"))
                self._fill_q_page(ref[1], ref[2])
                self.pages.setCurrentIndex(3)
            elif ref == JOB_REF:
                self.props_title.setText(tr("Job data"))
                self.pages.setCurrentIndex(1)
            else:
                self.props_title.setText(tr("Template settings"))
                self._fill_template_page()
                self.pages.setCurrentIndex(0)
        finally:
            self._loading -= 1
        self.sim.set_context(self.doc, ref if ref != TEMPLATE else None)
        self._push_preview_item()

    def _fill_template_page(self):
        m = self.doc.meta
        self.t_desc.setText(m.get("desc", ""))
        self.t_icon.setCurrentIndex(max(0, self.t_icon.findData(m.get("icon", "template"))))
        self.t_note.setText(m.get("note", ""))
        self.t_id.setText(lri(f"{self.doc.id}@{self.doc.rev}"))
        self.t_gps.set_value(self.doc.gps)
        self.t_pages.setChecked(self.doc.pages)
        self._gate_rows()

    def _fill_node_page(self, nid):
        n = self.doc.node(nid)
        self.n_label.setText(n["label"])
        self.n_req.setChecked(n.get("req", True))
        ph = n.get("photos") or [0, 0]
        self.n_pmin.setValue(ph[0])
        self.n_pmax.setValue(ph[1])
        rep = n.get("repeat")
        self.n_repeat.setChecked(bool(rep))
        self.n_rmin.setValue(rep["min"] if rep else 1)
        self.n_rmax.setValue(rep["max"] if rep else 10)
        _row_visible(self._node_form, self._rows["n_repeat_range"][1], bool(rep))
        self.n_id.setText(lri(n["id"]))
        self.n_gps.set_value(n.get("gps"))
        self.n_hint.setText(n.get("hint", ""))
        shot = n.get("shot") or {}
        d = shot.get("dir")
        self.n_bearing.setValue(int(d[0]) if d else -1)
        self.n_tol.setValue(int(d[1]) if d else 30)
        self.n_orient.setCurrentIndex(max(0, self.n_orient.findData(shot.get("orient", ""))))
        self.n_cond.set_scope(self.doc.condition_scope(node_ref(nid)))
        self.n_cond.set_value(n.get("if"))
        self._gate_rows()

    def _fill_type_combo(self, current):
        self.q_type.clear()
        for key, name in type_names():
            if key in NEW_TYPES and "new_types" not in self._features and key != current:
                continue
            self.q_type.addItem(name, key)
        self.q_type.setCurrentIndex(max(0, self.q_type.findData(current)))

    def _fill_q_page(self, scope, name):
        q = self.doc.question(scope, name)
        t = q["type"]
        self.q_label.setText(q["label"])
        self._fill_type_combo(t)
        self.q_req.setChecked(bool(q.get("req")))
        self.q_title.setChecked(bool(q.get("title")))
        self.q_choices.set_choices(q.get("choices") or [])
        self.q_min.setText("" if q.get("min") is None else _num_text(q["min"]))
        self.q_max.setText("" if q.get("max") is None else _num_text(q["max"]))
        self.q_name.setText(lri(q["name"]))
        self.q_hint.setText(q.get("hint", ""))
        self.q_unit.setText(q.get("unit", ""))
        self.q_dec.setValue(q.get("dec", -1))
        self._fill_default(q)
        ln = q.get("len") or [0, 250 if t != "longtext" else 2000]
        self.q_lmax.setMaximum(2000 if t == "longtext" else 250)
        self.q_lmin.setValue(ln[0])
        self.q_lmax.setValue(ln[1])
        self.q_pat.setCurrentIndex(max(0, self.q_pat.findData(q.get("pat", ""))))
        self.q_other.setChecked(bool(q.get("other")))
        self.q_cond.set_scope(self.doc.condition_scope(q_ref(scope, name)))
        self.q_cond.set_value(q.get("if"))
        # which controls this type uses
        node = self.doc.node(scope) if scope else None
        _row_visible(self._qform, self.q_req, t != "info")
        _row_visible(self._qform, self.q_title, t != "info" and (not scope or bool(node and node.get("repeat"))))
        _row_visible(self._qform, self.q_choices, t in ("choice", "multi"))
        _row_visible(self._qform, self._rows["q_range"][1], t in ("number", "integer"))
        use = {"hint": True, "unit": t in ("number", "integer"), "dec": t == "number", "def": t not in ("info", "multi"),
               "len": t in ("text", "longtext"), "pat": t == "text", "other": t == "choice", "cond": True}
        for key, (form, w) in self._qrows.items():
            w._applies = use[key]
        self._gate_rows(job=not scope)

    def _fill_default(self, q):
        t = q["type"]
        self.q_def_combo.blockSignals(True)
        self.q_def_combo.clear()
        if t in ("choice", "yesno"):
            self.q_def_combo.addItem(tr("No default"), None)
            if t == "yesno":
                self.q_def_combo.addItem(tr("Yes"), True)
                self.q_def_combo.addItem(tr("No"), False)
            else:
                for c in q.get("choices") or ():
                    self.q_def_combo.addItem(c, c)
            d = q.get("def")
            idx = next((i for i in range(self.q_def_combo.count()) if self.q_def_combo.itemData(i) == d and
                        isinstance(self.q_def_combo.itemData(i), bool) == isinstance(d, bool)), 0)
            self.q_def_combo.setCurrentIndex(idx)
            self.q_def.setCurrentIndex(1)
        else:
            self.q_def_text.setText("" if q.get("def") is None else str(q["def"]))
            self.q_def.setCurrentIndex(0)
        self.q_def_combo.blockSignals(False)

    # ---- property handlers --------------------------------------------------------------------------------------
    def _set_node(self, key, value, typing=False):
        if self._loading or not self._ref or self._ref[0] != "node":
            return
        nid = self._ref[1]
        self.doc.set_node(nid, key, value, coalesce=f"n:{nid}:{key}" if typing else None)

    def _set_q(self, key, value, typing=False):
        if self._loading or not self._ref or self._ref[0] != "q":
            return
        _k, scope, name = self._ref
        self.doc.set_question(scope, name, key, value, coalesce=f"q:{scope}:{name}:{key}" if typing else None)

    def _on_photos(self, _v=None):
        if self._loading:
            return
        lo, hi = self.n_pmin.value(), self.n_pmax.value()
        self._set_node("photos", [lo, hi] if hi > 0 else None)
        self._resync_node_spins()

    def _resync_node_spins(self):
        if not self._ref or self._ref[0] != "node" or not self.doc.has_node(self._ref[1]):
            return
        n = self.doc.node(self._ref[1])
        ph = n.get("photos") or [0, 0]
        self._loading += 1
        self.n_pmin.setValue(ph[0] if ph[1] else self.n_pmin.value())
        if ph[1]:
            self.n_pmax.setValue(ph[1])
        self._loading -= 1

    def _on_repeat(self, on):
        if self._loading:
            return
        self._set_node("repeat", {"min": self.n_rmin.value(), "max": max(1, self.n_rmax.value())} if on else None)
        _row_visible(self._node_form, self._rows["n_repeat_range"][1], on)

    def _on_repeat_range(self, _v=None):
        if not self._loading and self.n_repeat.isChecked():
            self._set_node("repeat", {"min": self.n_rmin.value(), "max": max(1, self.n_rmax.value())})

    def _on_shot(self, *_a):
        if self._loading:
            return
        shot = {}
        if self.n_bearing.value() >= 0:
            shot["dir"] = [self.n_bearing.value(), self.n_tol.value()]
        if self.n_orient.currentData():
            shot["orient"] = self.n_orient.currentData()
        self._set_node("shot", shot or None)

    def _on_qtype(self, _i):
        if self._loading or not self._ref or self._ref[0] != "q":
            return
        self._set_q("type", self.q_type.currentData())
        self._show_ref(self._ref)

    def _on_minmax(self, _t=None):
        if self._loading:
            return
        for key, w in (("min", self.q_min), ("max", self.q_max)):
            txt = w.text().strip().replace("،", ".").replace(",", ".")
            try:
                v = float(txt) if txt else None
            except ValueError:
                continue
            if v is not None and v == int(v):
                v = int(v)
            self._set_q(key, v, True)

    def _on_len(self, _v=None):
        if self._loading:
            return
        lo, hi = self.q_lmin.value(), self.q_lmax.value()
        full = self.q_lmax.maximum()
        self._set_q("len", None if (lo, hi) == (0, full) or lo > hi else [lo, hi])

    def _on_icon(self, _i):
        if not self._loading:
            self.doc.set_meta("icon", self.t_icon.currentData())

    # ---- the side pane ------------------------------------------------------------------------------------------
    def _tab_changed(self, i):
        if i == 0:
            self._ensure_preview()
            self._push_preview()
        else:
            release_preview(self)

    def _ensure_preview(self):
        claim_preview(self, self._lose_preview)
        if self.preview is None:
            self.preview = make_preview_panel()
            if self.preview is None:
                self.preview_note.setText(tr("Live preview is not available on this computer."))
            else:
                self.preview_host.addWidget(self.preview)
                self.preview.set_theme(self.dark_btn.isChecked() or tokens(self)["dark"])
                self.dark_btn.setChecked(tokens(self)["dark"])

    def _lose_preview(self):
        if self.tabs.currentIndex() == 0:
            self.tabs.setCurrentIndex(1)

    def _on_dark(self, on):
        if self.preview is not None:
            self.preview.set_theme(on)

    def _push_preview(self):
        if self.preview is None:
            return
        try:
            schema = self.doc.to_schema()
        except ValueError as e:
            self.preview_note.setText(tr("Fix the problems to update the preview") + ": " + str(e))
            return
        self.preview_note.setText("")
        self.preview.set_schema(schema)
        self._push_preview_item()

    def _push_preview_item(self):
        if self.preview is None:
            return
        ref = self._ref
        nid = ref[1] if ref and ref[0] == "node" else (ref[1] if ref and ref[0] == "q" and ref[1] else None)
        if nid and not self.doc.has_node(nid):
            nid = None
        self.preview.show_item(nid)

    def flush(self):
        """Refresh the side pane now (problems, size, preview, simulator) instead of after the short delay."""
        self._tick.stop()
        self._refresh_side()

    def _refresh_side(self):
        self._refresh_problems()
        st = self.doc.stats()
        if st["valid"]:
            self.size_label.setText(tr("Size: {a} of {b} KB").format(a=round(st["bytes"] / 1000, 1), b=capture.MAX_SCHEMA_BYTES // 1000))
            self.meter.setValue(st["bytes"])
        else:
            self.size_label.setText(tr("Size: not counted until the template is valid"))
            self.meter.setValue(0)
        if self.tabs.currentIndex() == 0:
            self._push_preview()
        if self.tabs.currentIndex() == 1 or self.sim.doc is not None:
            if self.doc.has_ref(self._ref) if self._ref and self._ref != TEMPLATE else False:
                self.sim.set_context(self.doc, self._ref)

    def _refresh_problems(self):
        self.lint_items = self.doc.lint()
        t = tokens(self)
        self.problems.clear()
        for p in self.lint_items:
            it = QListWidgetItem(ic("alert-octagon" if p["level"] == "error" else "alert-triangle",
                                    t["err"] if p["level"] == "error" else t["warn"]), p["msg"])
            it.setData(Qt.ItemDataRole.UserRole, p["ref"])
            self.problems.addItem(it)
        n = len(self.lint_items)
        errs = sum(1 for p in self.lint_items if p["level"] == "error")
        self.tabs.setTabText(2, tr("Problems ({n})").format(n=n) if n else tr("Problems"))
        if not n:
            self.problem_chip.setText(tr("No problems"))
            self.problem_chip.setKind("ok")
        else:
            self.problem_chip.setText(tr("Problems ({n})").format(n=n))
            self.problem_chip.setKind("err" if errs else "warn")

    def _on_problem(self, item):
        ref = item.data(Qt.ItemDataRole.UserRole)
        if ref == TEMPLATE or ref in self._items:
            self.select(ref)

    # ---- saving and leaving -------------------------------------------------------------------------------------
    def _warn_box(self, text):
        QMessageBox.warning(self, tr("Template editor"), text)

    def save(self, close=False):
        """Write the draft as the next version. False (and why on screen) when it has errors or cannot be written."""
        self.flush()
        errs = [p for p in self.doc.lint() if p["level"] == "error"]
        if errs:
            self.tabs.setCurrentIndex(2)
            self.say(errs[0]["msg"])
            if self.problems.count():
                self._on_problem(self.problems.item(0))
            return False
        try:
            schema = dict(self.doc.to_schema(), rev=self.next_rev())
            out = capture_library.save_office_schema(schema, self.settings_dir, meta=self.doc.to_meta())
        except (OSError, ValueError) as e:
            self._warn_box(tr("The template could not be saved: {e}").format(e=e))
            return False
        self.doc.set_identity(rev=out["rev"])
        self.doc.set_meta("note", "")
        self.doc.mark_saved()
        self.saved_rev = out["rev"]
        self.is_new = False
        self._update_chrome()
        self._show_ref(self._ref)
        self.say(tr("Saved as version {n}").format(n=out["rev"]), warn=False)
        self.saved.emit(out["id"])
        if close:
            self.accept()
        return True

    def _prompt_unsaved(self):
        box = QMessageBox(self)
        box.setWindowTitle(tr("Template editor"))
        box.setText(tr("Save the changes to this template?"))
        save = box.addButton(tr("Save"), QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton(tr("Discard"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(tr("Keep editing"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return "save" if box.clickedButton() is save else "discard" if box.clickedButton() is discard else "cancel"

    def reject(self):
        if self.doc.dirty:
            answer = self._ask_unsaved()
            if answer == "cancel":
                return
            if answer == "save" and not self.save(close=False):
                return
        release_preview(self)
        super().reject()

    def closeEvent(self, e):  # noqa: N802
        super().closeEvent(e)     # a visible dialog closes through reject(), which asks; asking here too asked twice
        if e.isAccepted():
            release_preview(self)

    def done(self, r):
        release_preview(self)
        super().done(r)

    # ---- history and export -------------------------------------------------------------------------------------
    def show_history(self):
        if self.is_new:
            self._warn_box(tr("This template has not been saved yet, so it has no versions."))
            return None
        dlg = HistoryDialog(self.doc.id, self.settings_dir, self)
        dlg.restored.connect(self._after_restore)
        dlg.may_restore = lambda: not self.doc.dirty or self._ask_drop_edits()
        dlg.exec()
        return dlg

    def _ask_drop_edits(self):
        return QMessageBox.question(
            self, tr("Version history"), tr("Restoring replaces the changes you have not saved. Restore anyway?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def _after_restore(self, schema):
        """A version was made current again on disk: load it into the editor (drops unsaved edits)."""
        e = capture_library.entry(self.doc.id, self.settings_dir)
        if e is None:
            return
        self.doc = EditorDoc(e["schema"], e["meta"])
        self.doc.subscribe(self._on_doc)
        self.saved_rev = e["rev"]
        self.is_new = False
        self.title_edit.setText(self.doc.title)
        self.rebuild_tree()
        self.select(self._ref if self._ref in self._items else JOB_REF)
        self._update_chrome()
        self.flush()

    def export_draft(self, path=None):
        try:
            schema = self.doc.to_schema()
        except ValueError as e:
            self._warn_box(str(e))
            return None
        path = path or QFileDialog.getSaveFileName(self, tr("Export capture template"), f"{schema['id']}.json", "JSON (*.json)")[0]
        if not path:
            return None
        try:
            capture_library.export_template(dict(schema, meta=self.doc.to_meta()), path)
        except (OSError, ValueError) as e:
            self._warn_box(tr("The template could not be exported: {e}").format(e=e))
            return None
        return path


def _num_text(v):
    if v is None:
        return ""
    return str(int(v)) if float(v) == int(v) else str(v)


def edit_template(sid=None, settings_dir=None, parent=None, jobs_using=None):
    """Run the editor for template `sid` (None: a new blank one); returns the saved template id, or None."""
    ed = TemplateEditor.for_template(sid, settings_dir, parent, jobs_using) if sid else TemplateEditor.new_template(settings_dir, parent)
    out = []
    ed.saved.connect(out.append)
    ed.exec()
    return out[-1] if out else None
