r"""Names from outside are shown as they are: in the message bar (which always reads HTML) and in the labels, tooltips
and boxes that read HTML when a text looks like it. A name must never be cut at "<" nor load a picture.

Run:  engine\bin\python-qgis.bat tests\test_outside_text.py
"""
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
from biruni.ui_kit import testing  # noqa: E402

app = testing.boot("en")
from qgis.core import Qgis, QgsProject, QgsVectorLayer  # noqa: E402
from qgis.gui import QgsMessageBar  # noqa: E402
from qgis.PyQt.QtGui import QColor, QImage  # noqa: E402
from qgis.PyQt.QtWidgets import QLabel, QTextBrowser  # noqa: E402

check, done = testing.checker()
tmp = tempfile.mkdtemp(prefix="text_")
picture = os.path.join(tmp, "x.png")
image = QImage(120, 120, QImage.Format.Format_RGB32)
image.fill(QColor("red"))
image.save(picture)
NAME = f'a & b < c <img src="{picture.replace(chr(92), "/")}">'

bar = QgsMessageBar()
bar.resize(1200, 400)
bar.show()
iface = types.SimpleNamespace(messageBar=lambda: bar)
plugin = types.SimpleNamespace(iface=iface)


def said():
    """What the newest message shows, as a reader sees it."""
    testing.pump(20)
    item = bar.currentItem()
    text = " ".join(b.toPlainText() for b in item.findChildren(QTextBrowser)) if item else ""
    bar.clearWidgets()
    testing.pump(20)
    return text


def part(name, work, expect=NAME):
    try:
        work()
        text = said()
        check(expect in text, f"{name}: the name is shown whole and as text ({text[-160:]!r})")
    except Exception as e:  # noqa: BLE001 - reported
        check(False, f"{name}: {type(e).__name__}: {e}")


def layer(name=NAME):
    made = QgsVectorLayer("Point?crs=EPSG:4326", name, "memory")
    return made


def dwg():
    from biruni.dwg.ui import _bar

    _bar(plugin, f"Saved {NAME}")


def fingerprint():
    from biruni.fingerprint.ui import _bar

    _bar(plugin, f"Checked {NAME}", Qgis.MessageLevel.Info, 5)


def geoai():
    from biruni.geoai.ui import _bar

    _bar(plugin, f"Done {NAME}", Qgis.MessageLevel.Info, 5)


def shparc():
    from biruni.shparc.ui import _bar

    _bar(plugin, f"Kept as {NAME}", Qgis.MessageLevel.Info, 5)


def create_pane():
    from biruni.editing.create_pane import CreateFeaturesPane

    CreateFeaturesPane._say(types.SimpleNamespace(iface=iface), f"Added to {NAME}")


def layers_panel():
    from biruni.layers_panel.panel import LayersPanel as Panel

    Panel._say(types.SimpleNamespace(iface=iface), f"Removed {NAME}", "ok")


def team():
    from biruni.team.dock import TeamDock

    TeamDock._bar(types.SimpleNamespace(iface=iface), f"{NAME} joined")


def edit_guard():
    from biruni.edit_guard import EditGuard

    mine = layer()
    QgsProject.instance().addMapLayer(mine)
    mine.startEditing()
    mine.triggerRepaint()
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY

    feature = QgsFeature(mine.fields())
    feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(1, 1)))
    mine.addFeature(feature)
    EditGuard(plugin).check()
    mine.rollBack()
    QgsProject.instance().removeAllMapLayers()


def autosave():
    from biruni.autosave import AutoSaver

    AutoSaver.remind(types.SimpleNamespace(iface=iface, _later=None, _save_edits=None), [layer()])


def two_lines():
    from biruni.editing.create_pane import CreateFeaturesPane

    CreateFeaturesPane._say(types.SimpleNamespace(iface=iface), "first line\nsecond <b> line")


for name, work in (("DWG", dwg), ("certificate", fingerprint), ("GeoAI", geoai), ("arcs", shparc),
                   ("create features", create_pane), ("layers panel", layers_panel), ("team room", team),
                   ("unsaved edits", edit_guard), ("autosave reminder", autosave)):
    part(name, work)
part("lines stay apart", two_lines, expect="first line\nsecond <b> line")


# ---- the helpers ---------------------------------------------------------------------------------------------
def helpers():
    from biruni.safe_text import bar_text, outside, shown

    check(bar_text("Saved.") == "Saved." and shown("a & b") == "a & b", "a text that needs nothing is not touched")
    link = f'<a href="x">open</a> {outside(NAME)}'
    label = QLabel(link)
    check("<a href" in label.text() and "&lt;img" in label.text(), "markup of our own keeps its link")
    plain = QLabel(shown(f'name <img src="{picture.replace(chr(92), "/")}">'))
    plain.resize(plain.sizeHint())
    shot = plain.grab().toImage()
    red = sum(shot.pixelColor(x, y) == QColor("red") for x in range(shot.width()) for y in range(shot.height()))
    check(red == 0, "a label loads no picture from a name")
    wrong = QLabel(f'name <img src="{picture.replace(chr(92), "/")}">')
    wrong.resize(wrong.sizeHint())
    shot = wrong.grab().toImage()
    red = sum(shot.pixelColor(x, y) == QColor("red") for x in range(shot.width()) for y in range(shot.height()))
    check(red > 0, "(without the helper it does)")


def widgets():
    from biruni.identify_ui.card import PhotoTile
    from biruni.vault import preview
    from biruni.vault.catalog import Entry

    entry = Entry("item", "k", NAME, "layer", subtitle=NAME)
    from biruni.theme import TOKENS

    head = preview._Header(entry, TOKENS["light"])
    texts = [w.text() for w in head.findChildren(QLabel) if "img" in w.text()]
    check(texts and all("<img" not in t for t in texts), f"catalog: the name in the quick look's head ({texts})")
    tip = PhotoTile(os.path.join(tmp, "a<img src=z>.jpg")).toolTip()
    check("<img" not in tip, f"identify: a picture's name in its tooltip ({tip!r})")


for name, work in (("helpers", helpers), ("widgets", widgets)):
    try:
        work()
    except Exception as e:  # noqa: BLE001 - reported
        check(False, f"{name}: {type(e).__name__}: {e}")
done()
