r"""The message bar in Biruni's colours: every level, light and dark, right to left, and the stock bar after unload.

Run:  engine\bin\python-qgis.bat tests\test_bar_look.py
"""
import os
import sys
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
from biruni.ui_kit import testing  # noqa: E402

app = testing.boot("ar")
from qgis.core import Qgis  # noqa: E402
from qgis.gui import QgsMessageBar  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtWidgets import QTextEdit  # noqa: E402

from biruni import bar_look  # noqa: E402
from biruni.theme import TOKENS  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + str(msg))
    if not cond:
        failures.append(msg)


class Theme:
    mode, _listeners = "light", []

    def tokens(self):
        return TOKENS[self.mode]

    def on_change(self, fn):
        self._listeners.append(fn)


bar = QgsMessageBar()
bar.resize(700, 40)
bar.show()
theme = Theme()
undo = bar_look.install(SimpleNamespace(theme=theme, iface=SimpleNamespace(messageBar=lambda: bar)))
level = Qgis.MessageLevel
for kind, lv in (("warning", level.Warning), ("info", level.Info), ("danger", level.Critical), ("success", level.Success)):
    bar.pushMessage("Biruni", "رسالة", lv, 0)
    app.processEvents()
    check(TOKENS["light"][kind + "_soft"] in bar.styleSheet() and "border-right: 4px" in bar.styleSheet(), f"{kind}: our colours")
edit = bar.currentItem().findChild(QTextEdit, "textEdit")
check(edit.document().defaultTextOption().textDirection() == Qt.LayoutDirection.RightToLeft, "the text runs from the right")
bar.popWidget()
app.processEvents()
check(TOKENS["light"]["danger_soft"] in bar.styleSheet(), "the message under it gets its own colour back")
theme.mode = "dark"
for fn in theme._listeners:
    fn()
check(TOKENS["dark"]["danger_soft"] in bar.styleSheet(), "a message on the screen follows the theme")
bar.clearWidgets()
app.processEvents()
for fn in theme._listeners:
    fn()
undo()
bar.pushInfo("w", "z")
bar.pushWarning("x", "y")
app.processEvents()
check("#ffc800" in bar.styleSheet().lower() and not theme._listeners, f"after unload the bar is the engine's again: {theme._listeners} {bar.styleSheet()[:80]}")
print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.exit(1 if failures else 0)
