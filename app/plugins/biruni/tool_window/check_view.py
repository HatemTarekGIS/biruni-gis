"""The strip "before the run": one summary line always in sight, the notes under it, a button for each fix, and the
link that runs past a stop. It opens by itself when there is a stop or a warning."""
from qgis.PyQt.QtCore import QEvent, QRect, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPainterPath
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import tr
from ..ui_kit.draw import StatusGlyph, Themed, kind_colors, smooth, visual
from ..ui_kit.flow import FlowLayout
from . import findings as fd
from . import log

KIND = {fd.STOP: "danger", fd.WARN: "warning", fd.INFO: "info", fd.OK: "success"}
CAP = 170       # the notes never take more than this height: the form and the buttons stay in sight


def link(text):
    b = QPushButton(text)
    b.setObjectName("biruniLink")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setAutoDefault(False)
    b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return b


class _FixButton(QPushButton):
    picked = pyqtSignal(object)

    def __init__(self, fix):
        super().__init__(fix.label)
        self.fix = fix
        self.setObjectName("biruniLink")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoDefault(False)
        self.clicked.connect(self._pressed)

    def _pressed(self, _checked=False):
        self.picked.emit(self.fix)


class Note(Themed, QFrame):
    """One finding: the sign and the bar at the reading start carry its kind, the fixes stand under the words."""

    def __init__(self, finding):
        super().__init__()
        self.finding = finding
        self.kind = KIND.get(finding.severity, "info")
        self.buttons = []
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 5, 12, 5)
        row.setSpacing(8)
        row.addWidget(StatusGlyph(self.kind, 18), 0, Qt.AlignmentFlag.AlignTop)
        column = QVBoxLayout()
        column.setSpacing(2)
        self.label = QLabel(finding.text)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        self.label.setMinimumWidth(60)
        if self.isRightToLeft():
            self.label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute)
        column.addWidget(self.label)
        if finding.fixes:
            box = QWidget()
            flow = FlowLayout(box, 0, 8)
            for fix in finding.fixes:
                button = _FixButton(fix)
                self.buttons.append(button)
                flow.addWidget(button)
            column.addWidget(box)
        row.addLayout(column, 1)

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        strong, soft = kind_colors(t, self.kind)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 7, 7)
        p.fillPath(path, QColor(soft))
        p.setClipPath(path)
        p.fillRect(visual(self, QRect(0, 0, 4, self.height())), strong)


class _Fit(QScrollArea):
    """As high as its content, up to a cap; then it scrolls."""

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.body = QWidget()
        self.body.setObjectName("biruniNotes")
        self.column = QVBoxLayout(self.body)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(4)
        self.setWidget(self.body)
        self.body.installEventFilter(self)

    def fit(self):
        width = max(120, self.viewport().width())
        height = self.column.heightForWidth(width) if self.column.hasHeightForWidth() else self.body.sizeHint().height()
        height = min(CAP, max(0, height))
        if height != self.height() or height != self.maximumHeight():
            self.setFixedHeight(height)

    def eventFilter(self, obj, event):
        if obj is self.body and event.type() == QEvent.Type.LayoutRequest:
            self.fit()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def sizeHint(self):
        return QSize(200, self.maximumHeight() if self.maximumHeight() < CAP + 1 else CAP)


class CheckView(QWidget):
    fix = pyqtSignal(object)        # findings.Fix
    run_anyway = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("biruniCheck")
        self.findings = []
        self.notes = []
        self._chosen = None             # the user folded or unfolded the list by hand
        self._busy = ""
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 2, 0, 2)
        column.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(8)
        title = QLabel(tr("Before the run"))
        title.setObjectName("biruniSection")
        top.addWidget(title)
        self.summary = QLabel()
        self.summary.setObjectName("biruniSummary")
        top.addWidget(self.summary)
        rule = QFrame()
        rule.setObjectName("biruniRule")
        top.addWidget(rule, 1)
        self.anyway = link(tr("Run anyway"))
        self.anyway.clicked.connect(self._anyway)
        top.addWidget(self.anyway)
        self.toggle = link("")
        self.toggle.clicked.connect(self._fold)
        top.addWidget(self.toggle)
        column.addLayout(top)
        self.list = _Fit()
        column.addWidget(self.list)
        self.setVisible(False)

    def set(self, findings):
        findings = list(findings or [])
        if findings == self.findings and self.notes:
            return
        worst = {f.severity for f in findings}
        if {f.id for f in findings if f.severity in (fd.STOP, fd.WARN)} != \
                {f.id for f in self.findings if f.severity in (fd.STOP, fd.WARN)}:
            self._chosen = None         # something new to say opens the list again
        self.findings = findings
        for note in self.notes:
            note.hide()
            self.list.column.removeWidget(note)
            note.deleteLater()
        self.notes = []
        for finding in findings:
            note = Note(finding)
            for button in note.buttons:
                button.picked.connect(self._picked)
            self.list.column.addWidget(note)
            self.notes.append(note)
            note.show()
        stops = [f for f in findings if f.severity == fd.STOP]
        self.anyway.setVisible(bool(stops) and not any(f.hard for f in stops))
        self.summary.setText(self._summary(worst))
        self._sync()

    def set_busy(self, text):
        """A line that says a fix is being prepared; "" when it is done."""
        self._busy = text
        self.summary.setText(text or self._summary({f.severity for f in self.findings}))
        self._sync()

    def _summary(self, worst):
        if fd.STOP in worst:
            return tr("The run is stopped")
        warnings = sum(f.severity == fd.WARN for f in self.findings)
        if warnings:
            return tr("Warnings: {n}").format(n=warnings)
        return tr("Nothing stands in the way") if self.findings else ""

    def is_open(self):
        if self._chosen is not None:
            return self._chosen
        severities = [f.severity for f in self.findings]
        # one quiet line shows itself; more of them wait for a click, unless there is a stop or a warning
        return fd.STOP in severities or fd.WARN in severities

    def _sync(self):
        is_open = self.is_open() and bool(self.findings)
        quiet = not any(f.severity in (fd.STOP, fd.WARN) for f in self.findings)
        for index, note in enumerate(self.notes):
            note.setVisible(is_open or (quiet and index == 0))
        shown = is_open or (quiet and bool(self.findings))
        self.list.setVisible(shown)
        self.summary.setVisible(not (quiet and shown) or bool(self._busy))
        self.toggle.setVisible(len(self.findings) > 1 or (bool(self.findings) and not shown))
        self.toggle.setText(tr("Hide") if is_open else tr("Show notes: {n}").format(n=len(self.findings)))
        self.setVisible(bool(self.findings) or bool(self._busy))
        if shown:
            self.list.fit()

    def _fold(self, _checked=False):
        self._chosen = not self.is_open()
        self._sync()

    def _anyway(self, _checked=False):
        self.run_anyway.emit()

    def _picked(self, fix):
        try:
            self.fix.emit(fix)
        except Exception as e:  # noqa: BLE001 - a slot
            log(f"fix: {e}")
