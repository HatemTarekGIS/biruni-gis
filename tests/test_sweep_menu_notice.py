r"""The warning at the top of a layer's menu is read whole. It was held to one line of 326 px and cut («Another
coordinate system than the map (EPSG:4326 on a»), and a menu shows no tooltip to give the rest.

Run:  engine\bin\python-qgis.bat tests\test_sweep_menu_notice.py        (offscreen only)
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
from qgis.PyQt.QtWidgets import QLabel, QMenu  # noqa: E402

from biruni.menus import plate  # noqa: E402

plugin = testing.FakePlugin("light")
colours = plate.colours(plugin.theme)
menu = QMenu(plugin.mw)
plate.style(menu, colours)
words = "Another coordinate system than the map (EPSG:4326 on a EPSG:32636 map): it is reprojected while drawing"
plate.heading(menu, words, colours, problem=True)
menu.addAction("What does this mean?")
menu.popup(plugin.mw.pos())
testing.pump(150)
labels = [l for l in menu.findChildren(QLabel) if "coordinate" in l.text() or "coordinate" in l.toolTip()]
check(len(labels) == 1, "the warning is in the menu")
notice = labels[0]
check("reprojected while drawing" in notice.text() and "\u2026" not in notice.text()
      and "Another coordinate system" in notice.text(), "none of its words are cut")
check(notice.wordWrap() and notice.height() >= notice.heightForWidth(notice.width()) > notice.fontMetrics().height() * 1.5,
      "it has the lines it needs")
menu.close()
done()
