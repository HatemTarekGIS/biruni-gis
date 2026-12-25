"""One row of the window (lane A): name and sentence, control, scope badge, changed dot, reset.

``refresh(locked)`` reads the row's store again and repaints; it never writes. The row asks the window to do things
through signals that carry its id."""
import os

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from ..i18n import tr
from ..project_ui.base import button, label
from . import controls, model, office_file, office_ui, registry, store

SCOPE_WIDTH = 150
_EFFECTS = {model.NEXT_PROJECT: tr("Applies to the next new project."),
            model.NEXT_LAYER: tr("Applies to the next layer."),
            model.NEXT_USE: tr("Applies the next time it is used."),
            model.RESTART: tr("Needs Biruni to be restarted.")}


def _plain(text, name, wrap=True):
    lab = label("", name, wrap)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setText(text)
    return lab


def _round(value):
    "12, not 12.0, in the lines under a row."
    return int(value) if isinstance(value, float) and value.is_integer() else value


class RowWidget(QFrame):
    edited = pyqtSignal(str, object)
    reset_asked = pyqtSignal(str)
    run_asked = pyqtSignal(str)
    goto = pyqtSignal(str)
    restart_asked = pyqtSignal()

    def __init__(self, row, parent=None, show_default=False):
        super().__init__(parent)
        self.row_data = row
        self.show_default = show_default
        self.changed = False
        self.ok = True
        self.locked = False
        self.shown = True
        self.restart_wanted = False
        self.setObjectName("SRow")
        self.setProperty("rowId", row.id)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(4, 8, 4, 8)
        outer.setSpacing(12)

        gutter = QWidget()
        gutter.setFixedWidth(8)
        dots = QVBoxLayout(gutter)
        dots.setContentsMargins(0, 7, 0, 0)
        self.dot = QFrame()
        self.dot.setObjectName("ChangedDot")
        self.dot.setFixedSize(8, 8)
        self.dot.setToolTip(tr("Differs from the default"))
        self.dot.setAccessibleName(tr("Differs from the default"))
        self.dot.hide()
        dots.addWidget(self.dot)
        dots.addStretch(1)
        outer.addWidget(gutter)

        words = QVBoxLayout()
        words.setSpacing(1)
        self.name = _plain(row.name, "RowName")
        english = model.texts(row.name)
        if len(english) > 1 and english[1] != row.name:
            self.name.setToolTip(english[1])        # what the engine's help and the web call it
        words.addWidget(self.name)
        self.hint = _plain(row.hint, "Hint")
        words.addWidget(self.hint)
        self.extra = _plain("", "Effect")
        words.addWidget(self.extra)
        self.extra.setVisible(False)
        self.problem = _plain("", "Problem")
        words.addWidget(self.problem)
        self.problem.setVisible(False)
        links = QHBoxLayout()
        links.setContentsMargins(0, 0, 0, 0)
        self.twin_button = button("", "Link", self._twin)
        self.twin_button.setVisible(False)
        links.addWidget(self.twin_button)
        self.restart_button = button(tr("Restart now"), "Link", self._restart)
        self.restart_button.setVisible(False)
        links.addWidget(self.restart_button)
        links.addStretch(1)
        words.addLayout(links)
        words.addStretch(1)
        outer.addLayout(words, 1)

        self.control = controls.make(row)
        self.control.picked.connect(self._picked)
        if hasattr(self.control, "run_asked"):
            self.control.run_asked.connect(self._run)
        outer.addWidget(self.control, 0, Qt.AlignmentFlag.AlignVCenter)

        scope = QWidget()
        scope.setFixedWidth(SCOPE_WIDTH)
        side = QVBoxLayout(scope)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(3)
        self.badge = _plain("", "Badge", wrap=False)
        side.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignLeading)
        self.reset_button = button(tr("Reset to default"), "Link", self._reset)
        self.reset_button.setVisible(False)
        side.addWidget(self.reset_button, 0, Qt.AlignmentFlag.AlignLeading)
        self.badge.setVisible(row.kind != model.DOOR)
        outer.addWidget(scope, 0, Qt.AlignmentFlag.AlignVCenter)

    # ---- reading ---------------------------------------------------------------------------------------------
    def refresh(self, locked=""):
        """``locked``: why a project row may not be changed, or ""."""
        row = self.row_data
        project = row.scope == model.PROJECT
        available = row.is_available()
        reason = locked if project else ""
        if not available and not reason:
            reason = getattr(row, "locked_reason", "")
        # a row whose setting this computer does not have is left out; a locked one is shown, with why
        self.shown = available or bool(reason)
        self.locked = bool(reason)
        if not self.shown:
            self.setVisible(False)
            return
        self.setVisible(True)
        value, office = None, False
        self.ok, self.changed = True, False
        if row.store is not None:
            read = row.store.read() if row.store.available() else None
            if read is not None:
                value, self.ok = read.value, read.ok
                self.changed = available and row.store.changed()
                if row.portable and not project:
                    theirs = office_file.office_value(row.id)
                    office = theirs is not None and read.ok and store.same(read.value, theirs)
        self.control.show_value(value)
        self.control.setEnabled(not self.locked)
        self.badge.setText(tr("The office") if office else
                           tr("This project") if project else tr("This computer"))
        self.dot.setVisible(self.changed)
        can_reset = row.store is not None and (self.changed or not self.ok) and not self.locked \
            and row.store.default() is not None
        self.reset_button.setVisible(can_reset)
        problem = ""
        if not self.ok:
            problem = tr("The saved value is not understood. The program works with the default.")
        elif self.locked:
            problem = reason if reason != locked else ""        # the page's note already says why
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))
        lines = []
        if row.effect in _EFFECTS:
            lines.append(_EFFECTS[row.effect])
        if self.show_default and row.store is not None:
            lines.append(tr("Default: {value}").format(value=office_ui.value_text(row, _round(row.store.default()))))
        self.extra.setText("\n".join(lines))
        self.extra.setVisible(bool(lines))
        self.restart_button.setVisible(self.restart_wanted and bool(os.environ.get("BIRUNI_LAUNCHER")))
        self._refresh_twin()

    def _refresh_twin(self):
        row = self.row_data
        twin = registry.row(row.twin) if row.twin else None
        if twin is None or not twin.is_available():
            self.twin_button.setVisible(False)
            return
        read = twin.store.read()
        self.twin_button.setText(tr("Default for new projects: {value}").format(
            value=office_ui.value_text(twin, _round(read.value))))
        self.twin_button.setVisible(True)

    # ---- asking the window -----------------------------------------------------------------------------------
    def _picked(self, value):
        self.edited.emit(self.row_data.id, value)

    def _run(self):
        self.run_asked.emit(self.row_data.id)

    def _reset(self, _checked=False):
        self.reset_asked.emit(self.row_data.id)

    def _twin(self, _checked=False):
        self.goto.emit(self.row_data.twin)

    def _restart(self, _checked=False):
        self.restart_asked.emit()
