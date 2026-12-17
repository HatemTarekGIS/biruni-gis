"""The text box of the Arabic expression editor."""
from qgis.core import QgsExpression
from qgis.gui import QgsCodeEditor, QgsCodeEditorColorScheme
from qgis.PyQt.QtCore import QMimeData, QStringListModel, Qt, pyqtSignal
from qgis.PyQt.QtGui import (QColor, QKeySequence, QPalette, QSyntaxHighlighter, QTextCharFormat, QTextCursor,
                             QTextOption)
from qgis.PyQt.QtWidgets import QCompleter, QPlainTextEdit, QTextEdit

from . import marks
from . import text as tx

_ROLE = QgsCodeEditorColorScheme.ColorRole
_COLOURS = {tx.STRING: _ROLE.SingleQuote, tx.FIELD: _ROLE.DoubleQuote, tx.NUMBER: _ROLE.Number,
            tx.COMMENT: _ROLE.Comment, tx.VARIABLE: _ROLE.Identifier, tx.KEYWORD: _ROLE.Keyword,
            tx.FUNCTION: _ROLE.Method}
_WORD_END = " \t\n()[]{}+-*/%^=<>!|,;:'\""


class _Colours(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.formats = {}
        self.load()

    def load(self):
        for kind, role in _COLOURS.items():
            f = QTextCharFormat()
            f.setForeground(QgsCodeEditor.color(role))
            self.formats[kind] = f

    def highlightBlock(self, line):
        found, state = tx.tokens(line, max(self.previousBlockState(), 0))
        wide = any(ord(c) > 0xFFFF for c in line)
        for a, b, kind in found:
            if wide:
                a, b = tx.u16_index(line, a), tx.u16_index(line, b)
            self.setFormat(a, b - a, self.formats[kind])
        self.setCurrentBlockState(state)


class MirrorEdit(QPlainTextEdit):
    """A plain text box that always reads left to right. Positions given and taken are UTF-16 ones in the expression,
    without the marks."""
    edited = pyqtSignal()
    moved = pyqtSignal()

    def __init__(self, parent=None, words=None):
        super().__init__(parent)
        self.setObjectName("BiruniExprMirrorEdit")
        self.words = words or (lambda: [])
        self.marked = False
        self._quiet = False
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        option = QTextOption(Qt.AlignmentFlag.AlignLeft)
        option.setTextDirection(Qt.LayoutDirection.LeftToRight)
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDefaultTextOption(option)
        self.colours = _Colours(self.document())
        self.restyle()
        self.completer = QCompleter(self)
        self.completer.setWidget(self)
        self.completer.setModel(QStringListModel(self.completer))
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setFilterMode(Qt.MatchFlag.MatchStartsWith)
        self.completer.activated.connect(self._complete)
        self.textChanged.connect(self._changed)
        self.cursorPositionChanged.connect(self._moved)
        self.selectionChanged.connect(self._moved)

    def restyle(self):
        font = QgsCodeEditor.getMonospaceFont()
        # Courier New, the engine's default, has Arabic letters of its own that are hard to read
        first = ["Cascadia Mono", "Consolas"] if font.family() == "Courier New" else [font.family()]
        font.setFamilies(first + ["Segoe UI", "Tahoma"])
        self.setFont(font)
        self.setTabStopDistance(4 * self.fontMetrics().horizontalAdvance(" "))
        p = self.palette()
        for role, colour in ((QPalette.ColorRole.Base, _ROLE.Background), (QPalette.ColorRole.Text, _ROLE.Default),
                             (QPalette.ColorRole.Highlight, _ROLE.SelectionBackground),
                             (QPalette.ColorRole.HighlightedText, _ROLE.SelectionForeground)):
            p.setColor(role, QgsCodeEditor.color(colour))
        self.setPalette(p)
        self.setStyleSheet("QPlainTextEdit#BiruniExprMirrorEdit{background:%s;color:%s;selection-background-color:%s;"
                           "selection-color:%s}" % tuple(QgsCodeEditor.color(c).name() for c in (
                               _ROLE.Background, _ROLE.Default, _ROLE.SelectionBackground, _ROLE.SelectionForeground)))
        self.colours.load()
        self.colours.rehighlight()

    # ---- the text ------------------------------------------------------------------------------------------------------
    def _raw(self):
        return tx.from_doc(self.document().toRawText(), "\n")

    def plain(self):
        return marks.strip(self._raw()) if self.marked else self._raw()

    def load(self, plain):
        self._quiet = True
        try:
            self.marked = marks.usable(plain)
            self.setPlainText(plain)
            self._mark()
            self.document().clearUndoRedoStacks()
        finally:
            self._quiet = False

    def replace(self, start, removed, text):
        """One step in the box's own undo; the cursor goes behind the new text."""
        raw = self._raw()
        self._quiet = True
        try:
            c = QTextCursor(self.document())
            c.setPosition(marks.to_raw(raw, start) if self.marked else start)
            end = start + removed
            c.setPosition(marks.to_raw(raw, end) if self.marked else end, QTextCursor.MoveMode.KeepAnchor)
            c.beginEditBlock()
            c.insertText(marks.strip(text) if self.marked else text)
            c.endEditBlock()
            self._mark()
            self.setTextCursor(c)
        finally:
            self._quiet = False

    def _mark(self):
        """Put the marks where they belong now, as part of the step that was just made."""
        raw = self._raw()
        plain = marks.strip(raw)
        if not self.marked:
            return
        if not marks.usable(plain):
            want = set()
        else:
            want = {tx.u16_index(plain, i) for i in marks.spots(plain)}
        have = {marks.to_plain(raw, i): i for i in marks._marks16(raw)}
        if len(have) == raw.count(marks.MARK) and set(have) == want:
            return
        c = QTextCursor(self.document())
        c.joinPreviousEditBlock()
        for i in reversed(marks._marks16(raw)):
            at = marks.to_plain(raw, i)
            if at in want and have.get(at) == i:
                continue
            c.setPosition(i)
            c.deleteChar()
        raw = self._raw()
        for at in sorted(want - {marks.to_plain(raw, i) for i in marks._marks16(raw)}, reverse=True):
            c.setPosition(marks.to_raw(raw, at) if at else 0)
            c.insertText(marks.MARK)
        c.endEditBlock()

    def _changed(self):
        if self._quiet:
            return
        self._quiet = True
        try:
            self._mark()
        finally:
            self._quiet = False
        self.edited.emit()

    def undo(self):
        self._back(super().undo, self.document().isUndoAvailable)

    def redo(self):
        self._back(super().redo, self.document().isRedoAvailable)

    def _back(self, step, more):
        """A step that only moved marks is not one the person made: go on to the next."""
        was = self.plain()
        self._quiet = True
        try:
            while more():
                step()
                if self.plain() != was:
                    break
        finally:
            self._quiet = False
        if self.plain() != was:
            self.edited.emit()

    def contextMenuEvent(self, e):
        menu = self.createStandardContextMenu(e.pos())
        for a in menu.actions():
            fn = {"edit-undo": self.undo, "edit-redo": self.redo}.get(a.objectName())
            if fn is not None:
                a.triggered.disconnect()
                a.triggered.connect(lambda _=False, f=fn: f())
        menu.exec(e.globalPos())
        menu.deleteLater()

    # ---- the cursor ----------------------------------------------------------------------------------------------------
    def span(self):
        """(anchor, position) in the expression."""
        c = self.textCursor()
        if not self.marked:
            return c.anchor(), c.position()
        raw = self._raw()
        return marks.to_plain(raw, c.anchor()), marks.to_plain(raw, c.position())

    def select(self, anchor, position):
        raw = self._raw()
        c = self.textCursor()
        last = self.document().characterCount() - 1
        c.setPosition(min(marks.to_raw(raw, anchor) if self.marked else anchor, last))
        c.setPosition(min(marks.to_raw(raw, position) if self.marked else position, last),
                      QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(c)

    def _moved(self):
        if not self._quiet:
            self.moved.emit()

    def _beside(self, before):
        doc, at = self.document(), self.textCursor().position() - (1 if before else 0)
        return at >= 0 and doc.characterAt(at) == marks.MARK

    def underline(self, ranges, tip=""):
        out = []
        raw = self._raw()
        for a, b in ranges:
            s = QTextEdit.ExtraSelection()
            s.cursor = QTextCursor(self.document())
            s.cursor.setPosition(marks.to_raw(raw, a) if self.marked else a)
            s.cursor.setPosition(marks.to_raw(raw, b) if self.marked else b, QTextCursor.MoveMode.KeepAnchor)
            s.format.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
            s.format.setUnderlineColor(QColor("#D9534F"))
            out.append(s)
        self.setExtraSelections(out)
        self.setToolTip(tip)

    # ---- keys ----------------------------------------------------------------------------------------------------------
    def keyPressEvent(self, e):
        popup = self.completer.popup()
        key = e.key()
        if popup.isVisible():
            if key in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Tab):
                popup.hide()
                self._complete(popup.currentIndex().data() or self.completer.currentCompletion())
                return
            if key == Qt.Key.Key_Escape:
                popup.hide()
                return
        if e.matches(QKeySequence.StandardKey.Undo) or e.matches(QKeySequence.StandardKey.Redo):
            (self.undo if e.matches(QKeySequence.StandardKey.Undo) else self.redo)()
            return
        if key == Qt.Key.Key_Space and e.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self._offer(1)
            return
        if key == Qt.Key.Key_Backtab:
            self.focusNextPrevChild(False)
            return
        if key == Qt.Key.Key_Backspace and not self.textCursor().hasSelection() and self._beside(True):
            self.moveCursor(QTextCursor.MoveOperation.Left)
        elif key == Qt.Key.Key_Delete and not self.textCursor().hasSelection() and self._beside(False):
            self.moveCursor(QTextCursor.MoveOperation.Right)
        steps = key in (Qt.Key.Key_Left, Qt.Key.Key_Right)
        skip = steps and self.marked and self._beside(key == Qt.Key.Key_Left)
        super().keyPressEvent(e)
        if skip and self.textCursor().position() != 0:
            super().keyPressEvent(e)
        if e.text() and not e.text().isspace() and e.text().isprintable():
            self._offer(3)
        elif popup.isVisible():
            popup.hide()

    def _word(self):
        c = self.textCursor()
        line, at = c.block().text(), c.positionInBlock()
        a = at
        while a > 0 and line[a - 1] not in _WORD_END and line[a - 1] != marks.MARK:
            a -= 1
        return line[a:at]

    def _offer(self, least):
        """Names that start with the word before the cursor; nothing inside a text or a comment."""
        word = self._word()
        c = self.textCursor()
        line = c.block().text()
        found, _ = tx.tokens(line, max(c.block().previous().userState(), 0))
        inside = any(a < c.positionInBlock() <= b and kind in (tx.STRING, tx.COMMENT) for a, b, kind in found)
        if len(word) < least or inside:
            self.completer.popup().hide()
            return
        self.completer.model().setStringList(self.words())
        self.completer.setCompletionPrefix(word)
        n = self.completer.completionCount()
        if not n or (n == 1 and self.completer.currentCompletion().lower() == word.lower()):
            self.completer.popup().hide()
            return
        popup = self.completer.popup()
        popup.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        popup.setCurrentIndex(self.completer.completionModel().index(0, 0))
        r = self.cursorRect()
        r.setWidth(popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width() + 16)
        self.completer.complete(r)

    def _complete(self, name):
        if not name:
            return
        c = self.textCursor()
        c.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, len(self._word()))
        known = name.startswith("@") or name in _functions() or name.lower() in tx.KEYWORDS
        c.insertText(name if known else QgsExpression.quotedColumnRef(name))
        self.setTextCursor(c)

    # ---- the marks stay here ---------------------------------------------------------------------------------------------
    def createMimeDataFromSelection(self):
        data = QMimeData()
        text = tx.from_doc(self.textCursor().selectedText(), "\n")
        data.setText(marks.strip(text) if self.marked else text)
        return data

    def insertFromMimeData(self, source):
        text = source.text().replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
        self.textCursor().insertText(marks.strip(text) if self.marked else text)

    def event(self, e):
        # the dialog's own shortcuts must not take the keys of the box
        if e.type() == e.Type.ShortcutOverride and e.matches(QKeySequence.StandardKey.Copy):
            e.accept()
            return True
        return super().event(e)


def _functions():
    return {f.name() for f in QgsExpression.Functions()}
