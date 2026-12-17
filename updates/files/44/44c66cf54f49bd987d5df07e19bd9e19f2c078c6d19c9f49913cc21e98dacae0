"""One expression editor of the engine and the text box that stands in for it.

The engine's editor stays the owner of the expression: it is only hidden, and every change in the box is written to it
at once, so the preview, the function list, OK and everything that reads the editor go on as before. Any fault here
brings the engine's editor back with the text in it."""
import traceback

from qgis.core import Qgis, QgsExpression, QgsMessageLog, QgsSettings
from qgis.gui import QgsExpressionBuilderWidget
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt, QTimer
from qgis.PyQt.QtWidgets import QApplication, QHBoxLayout, QToolButton, QVBoxLayout, QWidget

from ..i18n import tr
from ..ui_kit import safe
from ..version import APP_NAME
from . import text as tx
from .widget import MirrorEdit, _functions

MODE = "biruni/expr-mirror/mode"            # auto | off


def parts(sci):
    """(builder, container, the engine's wrapper in it) of an expression editor; None where it is not in a builder."""
    wrapper, container = sci, sci.parentWidget()
    while container is not None and container.objectName() != "mExpressionEditorContainer":
        wrapper, container = container, container.parentWidget()
    if container is None or container.layout() is None or container.layout().indexOf(wrapper) < 0:
        return None
    builder = container.parentWidget()
    while builder is not None and not is_builder(builder):
        builder = builder.parentWidget()
    return (sip.cast(builder, QgsExpressionBuilderWidget), container, wrapper) if builder is not None else None


def is_builder(w):
    """By its name: Python may know the widget only as a plain QWidget, when it met it before the class was loaded."""
    return w.metaObject().className() == "QgsExpressionBuilderWidget"


class Link(QObject):
    def __init__(self, sci, builder, container, wrapper):
        super().__init__(container)
        self.sci, self.builder, self.container, self.wrapper = sci, builder, container, wrapper
        self.edit = None
        self.eol = "\n"
        self.failed = False
        self.closed_by_user = False
        self._busy = False
        self.row = QWidget(container)
        lay = QHBoxLayout(self.row)
        lay.setContentsMargins(0, 2, 0, 0)
        self.button = QToolButton(self.row)
        self.button.setObjectName("BiruniExprMirrorSwitch")
        self.button.setAutoRaise(True)
        self.button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.button.clicked.connect(self._switch)
        lay.addStretch(1)
        lay.addWidget(self.button)
        container.layout().addWidget(self.row)
        self._marks_timer = QTimer(self)
        self._marks_timer.setSingleShot(True)
        self._marks_timer.setInterval(150)
        self._marks_timer.timeout.connect(self._errors)
        self._look_timer = QTimer(self)
        self._look_timer.setSingleShot(True)
        self._look_timer.timeout.connect(self._look)
        sci.textChanged.connect(self._engine_changed)
        builder.expressionParsed.connect(self._parsed)
        self._look()

    # ---- which of the two is out ---------------------------------------------------------------------------------------
    def _safe(self, fn, *args):
        """Never lets an error out of a slot (PyQt ends the program): the engine's editor comes back instead."""
        try:
            return fn(*args)
        except Exception:  # noqa: BLE001
            self.failed = True
            QgsMessageLog.logMessage(traceback.format_exc(), APP_NAME, Qgis.MessageLevel.Warning)
            try:
                self.detach()
                self.row.hide()
            except Exception:  # noqa: BLE001
                pass
        return None

    def _look(self):
        self._safe(self._decide)

    def _decide(self):
        if not safe.alive(self.sci) or self.failed:
            return
        text = self.sci.text()
        rtl = tx.has_rtl(text)
        if self.edit is None and rtl and not self.closed_by_user \
                and QgsSettings().value(MODE, "auto") != "off":
            self.attach()
        self.row.setVisible(rtl or self.edit is not None or QApplication.isRightToLeft())
        self.button.setText(tr("Arabic editor") if self.edit is None else tr("Standard editor"))
        self.button.setToolTip(tr("Shows Arabic text in the right order") if self.edit is None else "")

    def _switch(self, *_):
        self._safe(self._do_switch)

    def _do_switch(self):
        self.closed_by_user = self.edit is not None
        if self.edit is None:
            self.attach()
        else:
            self.detach()
        self._decide()

    def attach(self):
        text = self.sci.text()
        if self.edit is not None or not tx.can_mirror(text):
            return False
        focused = self.sci.hasFocus()
        doc, self.eol = tx.to_doc(text)
        self.holder = QWidget(self.container)
        self.holder.setObjectName("BiruniExprMirror")
        lay = QVBoxLayout(self.holder)
        lay.setContentsMargins(0, 0, 0, 0)
        edit = MirrorEdit(self.holder, self._words)
        lay.addWidget(edit)
        self.container.layout().insertWidget(self.container.layout().indexOf(self.wrapper), self.holder, 1)
        edit.load(doc)
        la, ia, lb, ib = self.sci.getSelection()
        if la < 0:
            la, ia = lb, ib = self.sci.getCursorPosition()
        edit.select(self._to_pos(doc, la, ia), self._to_pos(doc, lb, ib))
        self.edit = edit
        edit.edited.connect(lambda: self._safe(self._push))
        edit.moved.connect(lambda: self._safe(self._push_cursor))
        self.wrapper.hide()
        self.holder.show()
        self.sci.setFocusProxy(edit)         # the engine gives its editor the focus after it inserts something
        if focused:
            edit.setFocus()
        self._marks_timer.start()
        return True

    def detach(self):
        if self.edit is None:
            return
        edit, self.edit = self.edit, None
        focused = edit.hasFocus()
        self._marks_timer.stop()
        if safe.alive(self.sci):
            self.sci.setFocusProxy(None)
        if safe.alive(self.wrapper):
            self.wrapper.show()
        self.holder.hide()
        self.holder.deleteLater()
        if focused and safe.alive(self.sci):
            self.sci.setFocus()

    def close(self):
        """Biruni goes away: leave the engine's dialog as it was."""
        self._safe(self.detach)
        for sig, slot in ((self.sci.textChanged, self._engine_changed), (self.builder.expressionParsed, self._parsed)):
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self.row.hide()
        self.row.deleteLater()
        self.deleteLater()

    # ---- positions -------------------------------------------------------------------------------------------------------
    @staticmethod
    def _to_pos(doc, line, index):
        lines = doc.split("\n")
        line = min(max(line, 0), len(lines) - 1)
        return sum(tx.u16_index(ln, len(ln)) + 1 for ln in lines[:line]) + tx.u16_index(lines[line], index)

    @staticmethod
    def _to_line(doc, pos):
        before = doc[:tx.cp_index(doc, pos)]
        line = before.count("\n")
        return line, len(before) - (before.rfind("\n") + 1)

    # ---- box -> engine -----------------------------------------------------------------------------------------------------
    def _push(self):
        if self._busy or self.edit is None:
            return
        plain = self.edit.plain()
        new = plain.replace("\n", self.eol)
        if new != self.sci.text():
            self._busy = True
            try:
                self.sci.setText(new)
            finally:
                self._busy = False
            if self.sci.text() != new:
                raise RuntimeError("the engine's editor did not take the text")
        self._push_cursor()

    def _push_cursor(self):
        if self._busy or self.edit is None:
            return
        plain = self.edit.plain()
        a, b = self.edit.span()
        self.sci.setSelection(*self._to_line(plain, a), *self._to_line(plain, b))

    # ---- engine -> box -----------------------------------------------------------------------------------------------------
    def _engine_changed(self):
        if self._busy:
            return
        if self.edit is None:
            if not self.failed:
                self._look_timer.start(0)
            return
        self._safe(self._pull)

    def _pull(self):
        raw = self.sci.text()
        doc = raw.replace("\r\n", "\n").replace("\r", "\n")
        if not tx.can_mirror(doc):
            self.detach()
            return
        old = self.edit.plain()
        start, removed, new = tx.diff(old, doc)
        if removed or new:
            a = tx.u16_index(old, start)
            self.edit.replace(a, tx.u16_index(old, start + removed) - a, new)
        if not removed and not new and raw == doc.replace("\n", self.eol):
            return
        QTimer.singleShot(0, self._after_pull)          # the engine is still in the middle of its own change

    def _after_pull(self):
        self._safe(self._push)

    # ---- help while writing --------------------------------------------------------------------------------------------------
    def _parsed(self, *_):
        if self.edit is not None:
            self._marks_timer.start()

    def _errors(self):
        self._safe(self._mark_errors)

    def _mark_errors(self):
        if self.edit is None:
            return
        plain = self.edit.plain()
        e = QgsExpression(plain)
        ranges = tx.error_ranges(plain, e.parserErrors()) if plain.strip() and e.hasParserError() else []
        self.edit.underline(ranges, e.parserErrorString() if ranges else "")

    def _words(self):
        out = sorted(n for n in _functions() if not n.startswith("$_"))
        try:
            lyr = self.builder.layer()
            fields = [f.name() for f in lyr.fields()] if lyr is not None else []
            names = ["@" + v for v in self.builder.expressionContext().variableNames()]
        except Exception:  # noqa: BLE001 - a builder without a layer or a context
            fields, names = [], []
        return fields + sorted(names) + out + sorted(k.upper() for k in tx.KEYWORDS)

    def restyle(self):
        if self.edit is not None:
            self._safe(self.edit.restyle)
