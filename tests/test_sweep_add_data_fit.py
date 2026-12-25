r"""Add Data fits its own words in Arabic: the rail of sources did not (a sideways scrollbar under «قواعد البيانات
والخدمات»), and the file list cut its «تفاصيل» column behind another one.

Run:  engine\bin\python-qgis.bat tests\test_sweep_add_data_fit.py        (offscreen only)
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.ui_kit import testing  # noqa: E402

testing.boot("ar")
check, done = testing.checker()
from biruni import add_data  # noqa: E402

plugin = testing.FakePlugin("light")
plugin.iface.activeLayer = lambda: None
folder = tempfile.mkdtemp(prefix="biruni_add_fit_")
for name in ("خطوط المياه بالحي الثالث - المرحلة الثانية.geojson", "points.geojson"):
    with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
        f.write('{"type":"FeatureCollection","features":[{"type":"Feature","properties":{},'
                '"geometry":{"type":"Point","coordinates":[31,30]}}]}')

window = add_data.open_dialog(plugin)
window.resize(1100, 650)
window.browser.navigate(folder)
testing.pump(1500)
nav = window.nav
check(nav.sizeHintForColumn(0) <= nav.viewport().width(), f"the rail is as wide as its longest name ({nav.sizeHintForColumn(0)} / {nav.viewport().width()} / {nav.width()} / {nav.sizeHintForRow(0)})")
check(nav.horizontalScrollBar().maximum() == 0, "the rail does not scroll sideways")
tree = window.browser.tree
check(tree.topLevelItemCount() >= 2, "the folder is listed")
check(tree.horizontalScrollBar().maximum() == 0, "the file list does not scroll sideways")
header = tree.header()
check(header.sectionSize(1) >= tree.sizeHintForColumn(1), "the kind is shown whole")
check(header.sectionSize(2) >= 48, f"the details keep a place ({header.sectionSize(2)})")
long_name = tree.sizeHintForColumn(0)
check(header.sectionSize(0) >= min(long_name, tree.viewport().width() - header.sectionSize(1) - 60),
      f"the name comes first ({header.sectionSize(0)} of {long_name})")
window.resize(1900, 650)
testing.pump(300)
check(header.sectionSize(0) >= tree.sizeHintForColumn(0), "in a wide window the longest name is whole")
check(tree.horizontalScrollBar().maximum() == 0, "and still nothing scrolls sideways")
window.close()
done()
