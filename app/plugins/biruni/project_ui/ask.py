"""Messages and questions of the Project windows, in Biruni's own look instead of the stock box.

``notify(where, kind, headline, detail)`` tells something; ``confirm(...)`` asks and returns True for the one
Primary button; ``ask_text(...)`` asks for a line of text. Each is modal, so a window that waits for the answer is a
true question. Tests: ``answers`` holds the answers to give in turn, ``sent`` records what was said, and on the
offscreen platform nothing is ever shown (a question is answered with "no" unless ``answers`` says otherwise)."""
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QVBoxLayout

from ..i18n import tr
from ..version import APP_NAME
from .base import KitDialog, Mark, button, label

LEVEL = {"info": "info", "success": "ok", "warning": "warn", "danger": "bad", "question": "info"}
sent = []        # [kind, headline, detail] of everything said, newest last (kept short)
answers = []     # answers a test gives in turn: True / False, or a text for ask_text


class AskDialog(KitDialog):
    """A mark, one sentence in bold, what follows from it, and the buttons."""

    def __init__(self, plugin, kind, headline, detail="", yes="", no="", field=None, parent=None):
        super().__init__(plugin, "BiruniAsk", "", "", "", parent, width=420)
        self.setWindowTitle(APP_NAME)
        self.edit = None
        row = QHBoxLayout()
        row.setSpacing(12)
        self.mark = Mark(LEVEL.get(kind, "info"), 26)
        row.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(4)
        self.headline = label(headline, "Value")
        col.addWidget(self.headline)
        self.detail = label(detail, "Hint")
        self.detail.setVisible(bool(detail))
        col.addWidget(self.detail)
        if field is not None:
            col.addWidget(label(field[0], "Hint"))
            self.edit = QLineEdit(field[1])
            self.edit.returnPressed.connect(self.accept)
            col.addWidget(self.edit)
        row.addLayout(col, 1)
        self.body.addLayout(row)
        self.cancel = button(no, "Secondary", self.reject) if no else None
        self.ok = button(yes or tr("OK"), "Primary", self.accept)
        self.ok.setDefault(True)
        self.foot(end=([self.cancel] if self.cancel else []) + [self.ok])
        self.finish()

    def text(self):
        return self.edit.text().strip() if self.edit is not None else ""


def _offscreen():
    return QGuiApplication.platformName() == "offscreen"


def _result(dlg, kind, headline, detail):
    """Show ``dlg`` and give (pressed the Primary button, the text). Offscreen it is never shown; a test gives the
    answers in turn through ``answers``."""
    sent.append([kind, headline, detail])
    del sent[:-100]
    text = ""
    if answers:
        a = answers.pop(0)
        ok, text = (True, a) if isinstance(a, str) else (bool(a), "")
    elif _offscreen():
        ok = False
    else:
        ok = dlg.exec() == QDialog.DialogCode.Accepted
        text = dlg.text() if ok else ""
    dlg.release()
    dlg.deleteLater()
    return ok, text


def _plugin_of(where, plugin):
    return plugin if plugin is not None else getattr(where, "plugin", None)


def notify(where, kind, headline, detail="", plugin=None):
    """Tell one thing. ``kind``: info, success, warning or danger."""
    _result(AskDialog(_plugin_of(where, plugin), kind, headline, detail, parent=where), kind, headline, detail)


def confirm(where, headline, detail, yes, no=None, kind="warning", plugin=None):
    """Ask. The Primary button is ``yes`` and says what will be done; ``no`` defaults to Cancel."""
    dlg = AskDialog(_plugin_of(where, plugin), kind, headline, detail, yes, no or tr("Cancel"), parent=where)
    return _result(dlg, kind, headline, detail)[0]


def ask_text(where, headline, field_label, value="", yes=None, plugin=None):
    """Ask for a line of text. -> (text, True), or ("", False) when it was cancelled."""
    dlg = AskDialog(_plugin_of(where, plugin), "info", headline, "", yes or tr("Save"), tr("Cancel"),
                    (field_label, value), parent=where)
    ok, text = _result(dlg, "info", headline, field_label)
    return (text, True) if ok else ("", False)
