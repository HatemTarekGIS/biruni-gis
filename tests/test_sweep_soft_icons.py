r"""A list whose chosen row is a light wash keeps the drawing of that row. An icon of ours is drawn white when its row is
chosen (right on the accent highlight); on a soft highlight that leaves an empty square. Found on 25 December in pictures of
the real program: Add Data's places and the Data Charter's sections.

Run:  engine\bin\python-qgis.bat tests\test_sweep_soft_icons.py        (offscreen only)
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.ui_kit import testing  # noqa: E402

testing.boot("en")
check, done = testing.checker()
from qgis.PyQt.QtCore import QSize  # noqa: E402
from qgis.PyQt.QtGui import QIcon  # noqa: E402

from biruni import add_data, icons  # noqa: E402
from biruni.charter import dialog as charter  # noqa: E402

plugin = testing.FakePlugin("light")
plugin.iface.activeLayer = lambda: None


def same(icon):
    """True when the row's drawing is the same chosen or not."""
    size = QSize(20, 20)
    return icon.pixmap(size, QIcon.Mode.Normal).toImage() == icon.pixmap(size, QIcon.Mode.Selected).toImage()


ink = plugin.tokens()["icon"]
check(same(icons.icon("database", ink, soft=True)), "soft: the chosen row keeps its drawing")
check(not same(icons.icon("database", ink)), "on the accent highlight the drawing still turns white")


def rows(widget, what):
    items = [widget.item(i) for i in range(widget.count())]
    drawn = [i for i in items if not i.icon().isNull()]
    check(drawn, what + ": has icons")
    check(all(same(i.icon()) for i in drawn), what + ": every chosen row keeps its drawing")


window = add_data.open_dialog(plugin)
testing.pump(50)
rows(window.nav, "Add Data, the rail")
window.close()

window = charter.open_charter(plugin)
testing.pump(50)
rows(window.sections, "Data Charter, the sections")
window.close()

done()
