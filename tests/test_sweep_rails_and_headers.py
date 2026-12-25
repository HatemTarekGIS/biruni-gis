r"""The side rail of the Data Charter is as wide as its longest section («Build the charter from the data» scrolled
sideways under the list), and Field Rules' column headers are whole (the tick columns read «Requirec» and «Jniqu»).

Run:  engine\bin\python-qgis.bat tests\test_sweep_rails_and_headers.py        (offscreen only)
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.ui_kit import testing  # noqa: E402

testing.boot("en", point=11)   # a wider face, as the real Windows style draws it
check, done = testing.checker()
from qgis.core import QgsProject, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtWidgets import QStyle, QStyleOptionHeader  # noqa: E402

from biruni import rules  # noqa: E402
from biruni.charter import dialog as charter  # noqa: E402

plugin = testing.FakePlugin("dark")
layer = QgsVectorLayer("Point?crs=EPSG:4326&field=name:string&field=number:integer", "points", "memory")
QgsProject.instance().addMapLayer(layer)
plugin.iface.activeLayer = lambda: layer

window = charter.open_charter(plugin)
testing.pump(80)
sections = window.sections
check(sections.sizeHintForColumn(0) <= sections.viewport().width(), "the longest section name fits the rail")
check(sections.horizontalScrollBar().maximum() == 0, "the rail does not scroll sideways")
window.close()

table_window = rules.RulesDialog(plugin, layer)
table_window.show()
testing.pump(80)
table = table_window.table
header = table.horizontalHeader()
for column in range(table.columnCount()):
    words = table.horizontalHeaderItem(column).text()
    check(header.sectionSize(column) >= header.sectionSizeFromContents(column).width(), "the header is whole: " + words)
table_window.close()
done()
