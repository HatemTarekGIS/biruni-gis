"""Labels only. The original action remains the sole shortcut owner."""
from qgis.PyQt.QtGui import QKeySequence

from .. import i18n
from .plate import isolate


def shortcut(action):
    if action is None or action.shortcut().isEmpty():
        return ""
    return "\t" + isolate(action.shortcut().toString(QKeySequence.SequenceFormat.NativeText))


def mnemonic(text, used):
    text = text.replace("&", "&&")
    if not i18n.is_rtl():
        for i, char in enumerate(text):
            if char.isalpha() and char.casefold() not in used:
                used.add(char.casefold())
                return text[:i] + "&" + text[i:]
    return text
