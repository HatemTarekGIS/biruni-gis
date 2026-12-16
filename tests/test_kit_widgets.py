r"""Every kit widget: builds in light and dark, is right to left in Arabic, follows a theme switch without making
a new widget, paints non-empty pictures that carry the accent colour. Pictures are written when a folder is given.

Run:  engine\bin\python-qgis.bat tests\test_kit_widgets.py [folder for pictures]
"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
shots = sys.argv[1] if len(sys.argv) > 1 else None

t_import = time.perf_counter()
from biruni.ui_kit import testing  # noqa: E402

app = testing.boot("en")
check, done = testing.checker()
from qgis.core import QgsSettings  # noqa: E402
from qgis.PyQt import sip  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402
from qgis.PyQt.QtWidgets import QDockWidget, QLabel, QPushButton, QWidget  # noqa: E402

from biruni import theme  # noqa: E402

t0 = time.perf_counter()
from biruni.ui_kit import dock as kitdock, fmt, qss, taskbar, tokens as tk  # noqa: E402

print(f"import of the K1 modules: {(time.perf_counter() - t0) * 1000:.0f} ms")


class Listener:
    def __init__(self):
        self.n = 0

    def changed(self):
        self.n += 1


# ---- tokens and qss ------------------------------------------------------------------------------------------
plugin = testing.FakePlugin("light")
t = tk.tokens(plugin)
check(all(k in t for k in theme.TOKENS["light"]) and t["window"] == theme.TOKENS["light"]["window"], "tokens(): full light set")
check(tk.tokens(object())["accent"] == theme.TOKENS["light"]["accent"], "tokens(): a plugin without a theme gets light, no error")
check(tk.mode_of(t) == "light" and tk.mode_of(theme.TOKENS["dark"]) == "dark", "mode_of()")
check(tk.ambient()["window"] == theme.TOKENS["light"]["window"], "ambient(): light palette gives light tokens")
lis = Listener()
tk.theme_listen(plugin, lis.changed)
plugin.set_theme("dark")
check(lis.n == 1 and tk.tokens(plugin)["window"] == theme.TOKENS["dark"]["window"], "theme_listen(): called once after a switch; tokens are dark")
check(tk.ambient()["window"] == theme.TOKENS["dark"]["window"], "ambient(): dark palette gives dark tokens")
tk.theme_unlisten(plugin, lis.changed)
plugin.set_theme("light")
check(lis.n == 1, "theme_unlisten(): not called after it")
check(abs(tk.mix("#000000", "#ffffff", 0.5).red() - 128) <= 1 and tk.alpha("#102030", 0.5).alphaF() > 0.49, "mix() and alpha()")

q = qss.kit_qss(theme.TOKENS["dark"], "Foo")
check("#Foo QFrame#Card" in q and "#Foo QFrame#KitHeader" in q and theme.TOKENS["dark"]["accent"] in q, "kit_qss(): panel rules plus the kit's own, dark colours")
check("left" not in q.lower().replace("selection", "") or "text-align" not in q, "kit_qss(): names no side")

# ---- fmt -----------------------------------------------------------------------------------------------------
check(fmt.count(3402) == "3,402" and fmt.number(1250.5) == "1,250.5" and fmt.number(12.0) == "12", "fmt: count and number")
check(fmt.number(1234.567, 1) == "1,234.6" and fmt.number(None) == "", "fmt.number(): fixed decimals, None")
check(fmt.isolate("a") == "⁦a⁩", "fmt.isolate(): LTR isolate marks")
check(fmt.length(141.2) == "141.2 m" and fmt.length(1240) == "1.24 km", f"fmt.length(): {fmt.length(141.2)!r} {fmt.length(1240)!r}")
check(fmt.area(1204.6) == "1,204.6 m²" and fmt.area(3_400_000) == "3.4 km²", f"fmt.area(): {fmt.area(1204.6)!r} {fmt.area(3_400_000)!r}")
check(fmt.date("2026-03-12") == "12 March 2026", f"fmt.date(): {fmt.date('2026-03-12')!r}")
check(fmt.date("not a date") == "not a date" and fmt.date(None) == "", "fmt.date(): odd input comes back as text")
QgsSettings().setValue("biruni/region", "EG")
check("feddan" in fmt.area(10000) or "قيراط" in fmt.area(10000) or "qirat" in fmt.area(10000), f"fmt.area(): Egypt gives its own units {fmt.area(10000)!r}")
QgsSettings().setValue("biruni/region", "US")
check("ft" in fmt.length(100) or "foot" in fmt.length(100), f"fmt.length(): US gives feet {fmt.length(100)!r}")
QgsSettings().setValue("biruni/region", "")
dd, dms, utm = fmt.coord(31.234567, 30.123456, "dd"), fmt.coord(31.234567, 30.123456, "dms"), fmt.coord(31.234567, 30.123456, "utm")
check(dd == "⁦30.123456, 31.234567⁩", f"fmt.coord(dd): {dd!r}")
check("N" in dms and "E" in dms and "°" in dms and dms.startswith("⁦"), f"fmt.coord(dms): {dms!r}")
check("36N" in utm and utm.endswith("⁩"), f"fmt.coord(utm): {utm!r}")
QgsSettings().setValue("biruni/statusbar/coord-format", "dms")
check(fmt.coord(31.0, 30.0) == fmt.coord(31.0, 30.0, "dms"), "fmt.coord(): no style reads the status bar's choice")
QgsSettings().remove("biruni/statusbar/coord-format")
testing.boot("ar")
check(fmt.count(3402) == "3,402", "fmt.count(): Latin digits in Arabic")
check(fmt.length(141.2).startswith("141.2") and "م" in fmt.length(141.2), f"fmt.length(): Arabic unit after the number {fmt.length(141.2)!r}")
testing.boot("en")

# ---- test helpers --------------------------------------------------------------------------------------------
for kind in ("point", "line", "polygon"):
    lyr = testing.make_layer(kind, 50)
    check(lyr.isValid() and lyr.featureCount() == 50 and lyr.fields().count() == 5, f"make_layer({kind}): 50 features, 5 fields")
lyr3857 = testing.make_layer("polygon", 20, "EPSG:3857")
check(abs(lyr3857.extent().center().x()) > 1000, "make_layer(): another CRS gives that CRS's coordinates")
testing.gc_storm(2)
check(True, "gc_storm()")


# ---- KitDock -------------------------------------------------------------------------------------------------
def count_widgets(root):
    return len(root.findChildren(QWidget))


def build_dock(plugin, name="KitDemo"):
    d = kitdock.KitDock(plugin, name, "Style", glyph="palette", subtitle="Parcels · polygons · 3,402 features")
    for i in range(3):
        card = QLabel(f"card {i}")
        card.setObjectName("Card")
        d.add(card)
    d.body.addStretch(1)
    foot = QPushButton("Apply")
    foot.setObjectName("Primary")
    d.add_footer(foot)
    return d


t0 = time.perf_counter()
dock = build_dock(plugin)
build_ms = (time.perf_counter() - t0) * 1000
print(f"build of a KitDock: {build_ms:.0f} ms")
plugin.mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
plugin.mw.resize(1000, 700)
plugin.mw.show()
dock.show()
testing.pump(30)
check(dock.objectName() == "KitDemo" and dock.windowTitle() == "Style", "KitDock: objectName and title")
check(not dock.header.isHidden() and dock.header.title.full_text() == "Style" and "Parcels" in dock.header.subtitle.full_text(), "KitDock: header shows glyph, title, subtitle")
check(dock.footer_frame.isVisibleTo(dock) and dock.scroll.widget() is dock.body_widget, "KitDock: footer shown after add_footer, body scrolls")
bare = kitdock.KitDock(plugin, "KitBare", "Plain")
check(bare.header.isHidden() and bare.footer_frame.isHidden(), "KitDock: no header and no footer until they are used")
bare.shutdown()
n_before = count_widgets(dock)
sheet_light = dock.root.styleSheet()
plugin.set_theme("dark")
testing.pump(20)
check(dock.root.styleSheet() != sheet_light and theme.TOKENS["dark"]["panel"] in dock.root.styleSheet(), "KitDock: found by the theme hook, now dark")
plugin.set_theme("light")
plugin.set_theme("dark")
plugin.set_theme("light")
check(count_widgets(dock) == n_before, "KitDock: a theme switch makes no new widget")
check(dock.root.styleSheet() == sheet_light, "KitDock: back to light, the same stylesheet")
dock.set_header(title="Parcels", subtitle="")
check(dock.header.title.full_text() == "Parcels" and dock.header.subtitle.isHidden(), "KitDock.set_header(): changes a part, hides an empty subtitle")

placed = []
kitdock.open_beside(plugin, dock)
check(plugin.mw.dockWidgetArea(dock) == Qt.DockWidgetArea.RightDockWidgetArea and dock.isVisible(), "open_beside(): the dock is at the right and shown")

# the painted shell, light and dark, English
if shots:
    plugin.mw.resize(1000, 700)
    for mode in ("light", "dark"):
        plugin.set_theme(mode)
        testing.grab(dock.root, os.path.join(shots, f"k1_dock_en_{mode}.png"))
    plugin.set_theme("light")

dock.shutdown()
testing.gc_storm()
check(plugin.mw.findChild(QDockWidget, "KitDemo") is None or sip.isdeleted(dock), "KitDock.shutdown(): removed from the window")
dock.shutdown()
check(True, "KitDock.shutdown() twice is harmless")

# ---- Arabic --------------------------------------------------------------------------------------------------
testing.boot("ar")
plugin_ar = testing.FakePlugin("light")
dock_ar = build_dock(plugin_ar, "KitDemoAr")
dock_ar.set_header(title="الطبقة: قطع الأراضي", subtitle="مضلعات · 3,402 عنصر")
plugin_ar.mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock_ar)
plugin_ar.mw.resize(1000, 700)
plugin_ar.mw.show()
dock_ar.show()
testing.pump(30)
try:
    testing.assert_rtl(dock_ar.root)
    check(True, "KitDock in Arabic: right to left, header and rows run from the right")
except AssertionError as e:
    check(False, f"KitDock in Arabic: {e}")
check(dock_ar.header.title.layoutDirection() == Qt.LayoutDirection.RightToLeft, "KitDock in Arabic: labels follow the direction")
tile_x = dock_ar.header.tile.mapTo(dock_ar.root, dock_ar.header.tile.rect().center()).x()
check(tile_x > dock_ar.root.width() / 2, "KitDock in Arabic: the glyph tile sits at the right")
if shots:
    for mode in ("light", "dark"):
        plugin_ar.set_theme(mode)
        testing.grab(dock_ar.root, os.path.join(shots, f"k1_dock_ar_{mode}.png"))
dock_ar.shutdown()
testing.boot("en")

# ---- taskbar -------------------------------------------------------------------------------------------------
from biruni import branding  # noqa: E402

seen = []


class Recorder:
    @staticmethod
    def mark(win):
        seen.append(win)


real_mark, real_native = branding.mark_window, taskbar.native
w = QWidget()
w.show()
taskbar.give_identity(w)
check(not w.windowIcon().isNull() and not seen, "give_identity(): window icon set; offscreen it does not touch a window handle")
branding.mark_window, taskbar.native = Recorder.mark, (lambda: True)
taskbar.give_identity(w)
child = QWidget(w)
taskbar.give_identity(child)
taskbar.give_identity(None)
branding.mark_window, taskbar.native = real_mark, real_native
check(len(seen) == 1 and seen[0] is w.windowHandle(), "give_identity(): delegates to branding.mark_window with the window; a child or None does nothing")
w.close()


# ======================================================================================================
# K2
# ======================================================================================================
from qgis.core import QgsGeometry, QgsProject, QgsRectangle  # noqa: E402
from qgis.PyQt.QtCore import QObject, QPoint  # noqa: E402
from qgis.PyQt.QtGui import QImage  # noqa: E402
from qgis.PyQt.QtTest import QTest  # noqa: E402
from qgis.PyQt.QtWidgets import QHBoxLayout  # noqa: E402

_plugin_k2 = testing.FakePlugin("light")
t0 = time.perf_counter()
from biruni.ui_kit import (banner, cards, chips, count, demo, flow, pictures, preview, section,  # noqa: E402
                           sentence, states)

print(f"import of the K2 modules: {(time.perf_counter() - t0) * 1000:.0f} ms")


class Got(QObject):
    """Collects what widgets emit."""

    def __init__(self):
        super().__init__()
        self.log = []

    def one(self, *a):
        self.log.append(a[0] if len(a) == 1 else a)

    def clear(self):
        self.log.clear()


def close_to(img, colour, tol=24, min_alpha=110):
    c = QColor(colour)
    n = 0
    for y in range(img.height()):
        for x in range(img.width()):
            px = img.pixelColor(x, y)
            if px.alpha() >= min_alpha and abs(px.red() - c.red()) <= tol and abs(px.green() - c.green()) <= tol \
                    and abs(px.blue() - c.blue()) <= tol:
                n += 1
    return n


def digest(pm):
    img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    return hash(bytes(img.constBits().asarray(img.sizeInBytes())))


# ---- pictures --------------------------------------------------------------------------------------------------
t_pics = time.perf_counter()
seen_hash = {}
for mode in ("light", "dark"):
    t = theme.TOKENS[mode]
    hashes = set()
    for name in pictures.NAMES:
        pm = pictures.picture(name, t, (60, 40), 1.0, False)
        img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
        solid = sum(1 for y in range(img.height()) for x in range(img.width()) if img.pixelColor(x, y).alpha() > 0)
        acc = close_to(img, t["accent"])
        check(solid > 150 and acc > 8, f"picture {name} ({mode}): {solid} pixels drawn, {acc} in the accent colour")
        hashes.add(digest(pm))
        seen_hash[(name, mode)] = digest(pm)
    check(len(hashes) == len(pictures.NAMES), f"the {len(pictures.NAMES)} pictures all differ ({mode})")
check(all(seen_hash[(n, "light")] != seen_hash[(n, "dark")] for n in pictures.NAMES), "every picture is drawn differently in dark")
print(f"first draw of {len(pictures.NAMES) * 2} pictures with checks: {(time.perf_counter() - t_pics) * 1000:.0f} ms")
tl = theme.TOKENS["light"]
a_pm = pictures.picture("rel_intersect", tl, (60, 40), 1.0, False)
check(pictures.picture("rel_intersect", tl, (60, 40), 1.0, False) is a_pm, "picture(): cached per name, mode, size, ratio and direction")
r_pm = pictures.picture("rel_intersect", tl, (60, 40), 1.0, True)
mirror = a_pm.toImage().mirrored(True, False)
diff = sum(1 for y in range(40) for x in range(60) if abs(mirror.pixelColor(x, y).alpha() - r_pm.toImage().pixelColor(x, y).alpha()) > 60)
check(r_pm is not a_pm and diff < 60, f"picture(rtl=True) is the mirror image ({diff} different pixels of 2400)")
t0 = time.perf_counter()
for _ in range(2000):
    pictures.picture("rel_intersect", tl, (60, 40), 1.0, False)
cached_us = (time.perf_counter() - t0) / 2000 * 1e6
check(cached_us < 50, f"a cached picture costs {cached_us:.1f} microseconds")
big = pictures.picture("style_type", tl, (60, 40), 1.5, False)
check((big.width(), big.height()) == (90, 60) and big.devicePixelRatio() == 1.5 and big.deviceIndependentSize().width() == 60,
      f"picture at ratio 1.5 is {big.width()}x{big.height()} physical pixels")
check(close_to(big.toImage(), tl["accent"]) > 12, "picture at ratio 1.5 carries the accent colour")
try:
    pictures.picture("nope", tl, 60)
    check(False, "picture(): a wrong name raises")
except KeyError:
    check(True, "picture(): a wrong name raises")
wkbs = demo._wkb()
for kind, wkb in zip(("polygon", "line", "point"), wkbs):
    th = pictures.shape_thumb(wkb, tl, 64)
    img = th.toImage()
    check(th.width() == 64 and close_to(img, tl["accent"]) > 5, f"shape_thumb({kind}) draws in the accent colour")
check(pictures.shape_thumb(b"", tl, 64).width() == 64, "shape_thumb(): empty or bad bytes give an empty picture, no error")

# ---- FlowLayout ------------------------------------------------------------------------------------------------
host = QWidget()
fl = flow.FlowLayout(host)
fl.setContentsMargins(0, 0, 0, 0)
labels = []
for i in range(5):
    lab = QLabel(f"w{i}", host)
    lab.setFixedSize(100, 20)
    fl.addWidget(lab)
    labels.append(lab)
host.resize(250, 100)
host.show()
testing.pump(10)
check(len({lab.y() for lab in labels}) == 3 and [lab.y() for lab in labels[:2]] == [0, 0], "FlowLayout wraps into rows of two")
check(fl.heightForWidth(250) == 3 * 20 + 2 * 8, f"FlowLayout.heightForWidth(250) = {fl.heightForWidth(250)}")
check(labels[0].x() < labels[1].x(), "FlowLayout: left to right")
host.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
host.resize(251, 100)
testing.pump(10)
check(labels[0].x() > labels[1].x() and labels[0].geometry().right() >= 245, "FlowLayout: right to left, rows start at the right edge")
host.close()
host = QWidget()
eq = flow.FlowLayout(host, equal=True)
eq.setContentsMargins(0, 0, 0, 0)
eq_items = []
for i in range(6):
    lab = QLabel(f"c{i}", host)
    lab.setMinimumSize(84, 40)
    eq.addWidget(lab)
    eq_items.append(lab)
host.resize(340, 200)
host.show()
testing.pump(10)
check(len({lab.x() for lab in eq_items}) == 3 and len({lab.y() for lab in eq_items}) == 2, "FlowLayout(equal): six cards make 3 + 3, not 4 + 2")
check(len({lab.width() for lab in eq_items}) == 1 and eq_items[2].geometry().right() == 339, "FlowLayout(equal): equal widths that fill the row")
host.close()

# ---- PictureCard and CardGrid ----------------------------------------------------------------------------------
def make_grid():
    g = cards.CardGrid()
    g.set_cards([("a", "rel_intersect", "Intersect", "Share a point"), ("b", "rel_inside", "Inside", "Fall inside"),
                 ("c", "rel_contain", "Contain", "Contain it"), ("d", "rel_touch", "Touch", "Meet at the border"),
                 ("e", "style_heat", "Heat map", "Dense points", "For point layers"),
                 ("f", "rel_apart", "Apart", "Do not meet")])
    g.resize(340, 220)
    return g


grid = make_grid()
grid.show()
testing.pump(20)
got, bad = Got(), Got()
grid.chosen.connect(got.one)
grid.refused.connect(bad.one)
grid.set_current("a")
check(grid.current() == "a" and grid.card("a").isChecked() and not grid.card("b").isChecked(), "CardGrid.set_current(): one card checked")
check(grid.line.text() == "Share a point", "CardGrid: the hint line shows the current card's hint")
QTest.mouseClick(grid.card("b"), Qt.MouseButton.LeftButton)
check(got.log == ["b"] and grid.current() == "b" and grid.card("b").isChecked() and not grid.card("a").isChecked(), f"clicking a card chooses it {got.log}")
QTest.mouseClick(grid.card("b"), Qt.MouseButton.LeftButton)
check(got.log == ["b"] and grid.card("b").isChecked(), "clicking the chosen card again changes nothing")
QTest.mouseClick(grid.card("e"), Qt.MouseButton.LeftButton)
check(bad.log == [("e", "For point layers")] and got.log == ["b"] and grid.current() == "b" and not grid.card("e").isChecked(),
      f"a dimmed card refuses with its reason {bad.log}")
check(grid.card("e").toolTip() == "For point layers" and "Dense points" in grid.card("e").accessibleDescription()
      and grid.card("e").accessibleName() == "Heat map", "a dimmed card: tooltip is the reason, accessible name and description set")
grid.set_reason("e", "")
QTest.mouseClick(grid.card("e"), Qt.MouseButton.LeftButton)
check(got.log == ["b", "e"], "set_reason('') makes the card usable")
grid.card("b").setFocus(Qt.FocusReason.TabFocusReason)
testing.pump(5)
check(grid.line.text() == "Fall inside", "CardGrid: the hint line follows the keyboard focus")
QTest.keyClick(grid.card("b"), Qt.Key.Key_Right)
check(grid.card("c").hasFocus(), "keyboard: Right goes to the card at the right (left to right)")
QTest.keyClick(grid.card("c"), Qt.Key.Key_Down)
check(grid.card("f").hasFocus(), "keyboard: Down goes to the row below")
QTest.keyClick(grid.card("f"), Qt.Key.Key_Return)
check(got.log[-1] == "f", f"keyboard: Enter chooses {got.log}")
QTest.mouseMove(grid.card("a"), QPoint(20, 20))
testing.pump(20)
check(grid.line.text() in ("Share a point",) or grid.card("a").underMouse(), "pointer over a card shows its hint")
grid.close()
grid.deleteLater()

testing.boot("ar")
grid_ar = make_grid()
grid_ar.show()
testing.pump(20)
check(grid_ar.card("a").x() > grid_ar.card("b").x() > grid_ar.card("c").x(), "CardGrid in Arabic: the first card is at the right")
grid_ar.card("c").setFocus(Qt.FocusReason.TabFocusReason)
QTest.keyClick(grid_ar.card("c"), Qt.Key.Key_Right)
check(grid_ar.card("b").hasFocus(), "keyboard in Arabic: Right goes to the previous card (the one at the right)")
grid_ar.close()
grid_ar.deleteLater()
testing.boot("en")

# ---- Slot and Sentence -----------------------------------------------------------------------------------------
sl_a, sl_b = sentence.Slot("Streets"), sentence.Slot("intersect")
sent = sentence.Sentence("Select from {a} those that {b}", {"a": sl_a, "b": sl_b})
sent.resize(420, 80)
sent.show()
testing.pump(20)
order = [sent.flow.itemAt(i).widget() for i in range(sent.flow.count())]
xs = [w.geometry().x() for w in order if w.geometry().y() == order[0].geometry().y()]
check(len(order) == 6 and xs == sorted(xs) and order.index(sl_a) == 2 and order.index(sl_b) == 5, "Sentence: words and slots in template order, left to right")
try:
    sentence.Sentence("Select {nope}", {"a": sentence.Slot("x")})
    check(False, "Sentence: a template that does not match its slots raises")
except ValueError:
    check(True, "Sentence: a template that does not match its slots raises")
sent.set_template("{b} then {a}")
testing.pump(10)
order = [sent.flow.itemAt(i).widget() for i in range(sent.flow.count())]
check(order[0] is sl_b and order[-1] is sl_a and len(order) == 3, "Sentence.set_template(): the same slots, a new order")
sl_a.set_items([("x", "Streets"), ("y", "Parcels"), ("z", "Buildings")], "x")
got.clear()
sl_a.chosen.connect(got.one)
check(sl_a.text() == "Streets" and sl_a.value_key() == "x", "Slot.set_items(): the current item is the value")
QTest.mouseClick(sl_a, Qt.MouseButton.LeftButton)
testing.pump(20)
pop = sl_a._popup
opts = pop.findChildren(sentence._Option)
check(sl_a.is_open() and len(opts) == 3 and pop.isVisible(), "Slot: a click opens the list under it")
check(pop.geometry().top() >= sl_a.mapToGlobal(QPoint(0, 0)).y() + sl_a.height() - 1 or pop.geometry().bottom() < sl_a.mapToGlobal(QPoint(0, 0)).y(),
      "Slot: the list does not cover the slot")
QTest.mouseClick(opts[1], Qt.MouseButton.LeftButton)
testing.pump(20)
check(got.log == ["y"] and sl_a.text() == "Parcels" and sl_a.value_key() == "y" and not sl_a.is_open(), f"Slot: picking an item sets the value and closes {got.log}")
QTest.keyClick(sl_a, Qt.Key.Key_Down)
testing.pump(20)
check(sl_a.is_open(), "Slot: the Down key opens the list")
sl_a.close_popup()
custom = QLabel("my chooser")
sl_a.set_chooser(custom)
sl_a.open_popup()
testing.pump(20)
check(sl_a.is_open() and custom.isVisible(), "Slot.set_chooser(): any widget can be the chooser")
sl_a.pick("q", "Chosen")
check(sl_a.text() == "Chosen" and got.log[-1] == "q" and not sl_a.is_open(), "Slot.pick(): sets, closes, emits")
sl_a.setEnabled(False)
sl_a.open_popup()
check(not sl_a.is_open(), "a disabled Slot does not open")
sent.close()

# ---- Chip ------------------------------------------------------------------------------------------------------
chip = chips.Chip("Data: 2 conditions", removable=True)
plain = chips.Chip("Colour by use", checkable=True)
chip.show()
plain.show()
testing.pump(10)
got.clear()
rem, clk = Got(), Got()
chip.removed.connect(rem.one)
chip.clicked.connect(clk.one)
check(chip.sizeHint().width() > chips.Chip("Data: 2 conditions").sizeHint().width() and chip.sizeHint().height() == chips.CHIP_H, "Chip: a removable chip is wider")
QTest.mouseClick(chip, Qt.MouseButton.LeftButton, pos=QPoint(chip.width() - 12, chip.height() // 2))
check(rem.log == [()] or len(rem.log) == 1, "Chip: a click on the cross emits removed")
check(not clk.log, "Chip: and not clicked")
QTest.mouseClick(chip, Qt.MouseButton.LeftButton, pos=QPoint(20, chip.height() // 2))
check(len(clk.log) == 1 and len(rem.log) == 1, "Chip: a click on the text emits clicked")
chip.setFocus(Qt.FocusReason.TabFocusReason)
QTest.keyClick(chip, Qt.Key.Key_Delete)
check(len(rem.log) == 2, "Chip: the Delete key removes")
QTest.mouseClick(plain, Qt.MouseButton.LeftButton)
check(plain.isChecked(), "Chip: a checkable chip keeps its tick")
QTest.mouseClick(plain, Qt.MouseButton.LeftButton)
check(not plain.isChecked(), "Chip: and takes it off")
plain.setEnabled(False)
QTest.mouseClick(plain, Qt.MouseButton.LeftButton)
check(not plain.isChecked(), "Chip: a disabled chip does nothing")
chip.close()
plain.close()

# ---- Segmented -------------------------------------------------------------------------------------------------
seg = chips.Segmented()
seg.set_items([("new", "New"), ("add", "Add"), ("remove", "Remove"), ("common", "Keep common", "Keep only what is common")])
seg.resize(360, chips.SEG_H)
seg.show()
testing.pump(10)
got.clear()
seg.changed.connect(got.one)
check(seg.current() == "new", "Segmented: the first item is current at first")
QTest.mouseClick(seg, Qt.MouseButton.LeftButton, pos=seg._rects()[2].center())
check(got.log == ["remove"] and seg.current() == "remove", f"Segmented: a click chooses the segment {got.log}")
seg.setFocus(Qt.FocusReason.TabFocusReason)
QTest.keyClick(seg, Qt.Key.Key_Right)
check(seg.current() == "common", "Segmented: Right moves right (left to right)")
QTest.keyClick(seg, Qt.Key.Key_Right)
check(seg.current() == "common", "Segmented: and stops at the end")
seg.set_current("add")
check(seg.current() == "add" and got.log == ["remove", "common"], "Segmented.set_current(): silent")
seg.resize(150, chips.SEG_H)
testing.pump(10)
seg.grab()
check(True, "Segmented: a narrow width elides instead of failing")
seg.close()
testing.boot("ar")
seg_ar = chips.Segmented()
seg_ar.set_items([("new", "جديد"), ("add", "إضافة"), ("remove", "إزالة")])
seg_ar.resize(300, chips.SEG_H)
seg_ar.show()
testing.pump(10)
check(seg_ar._index_at(QPoint(290, 10)) == 0 and seg_ar._index_at(QPoint(10, 10)) == 2, "Segmented in Arabic: the first segment is at the right")
seg_ar.setFocus(Qt.FocusReason.TabFocusReason)
QTest.keyClick(seg_ar, Qt.Key.Key_Left)
check(seg_ar.current() == "add", "Segmented in Arabic: Left moves to the next one (visually left)")
seg_ar.close()
testing.boot("en")

# ---- Banner ----------------------------------------------------------------------------------------------------
for kind in ("info", "success", "warning", "danger"):
    b = banner.Banner(kind, "Something to know about the state of the layer " * 2, "Fix it" if kind == "danger" else "")
    b.resize(320, 10)
    b.show()
    testing.pump(5)
    check(b.height() >= 36 and b.kind == kind and (b.action_button() is not None) == (kind == "danger"), f"Banner({kind}): builds, wraps to {b.height()} px")
    img = b.grab().toImage()
    check(close_to(img, tk.ambient(b)[kind]) > 20, f"Banner({kind}): its colour is drawn")
    b.close()
b = banner.Banner("danger", "x", "Try again")
b.show()
got.clear()
b.action.connect(got.one)
QTest.mouseClick(b.action_button(), Qt.MouseButton.LeftButton)
check(len(got.log) == 1, "Banner: the button emits action")
b.set_action("")
check(b.action_button() is None, "Banner.set_action(''): the button goes")
b.set_kind("bogus")
check(b.kind == "info", "Banner: an unknown kind is info")
b.close()
testing.boot("ar")
b = banner.Banner("warning", "نص", "إجراء")
b.show()
m = b.layout().contentsMargins()
check(m.right() > m.left(), "Banner in Arabic: the wider margin is at the right, beside the bar")
b.close()
testing.boot("en")

# ---- StateStack ------------------------------------------------------------------------------------------------
st = states.StateStack()
st.resize(300, 220)
inner = QLabel("content")
st.set_content(inner)
st.show()
testing.pump(10)
got.clear()
for sig in ("act", "cancel", "retry"):
    getattr(st, sig).connect(got.one if False else Got().one)
acts, cancels, retries = Got(), Got(), Got()
st.act.connect(acts.one)
st.cancel.connect(cancels.one)
st.retry.connect(retries.one)
check(st.state() == "content" and inner.isVisible() and not st._spinner.running(), "StateStack: content first, no spinner")
st.show_empty("map", "Add a vector layer first", "Open a file.", "Add data")
check(st.state() == "empty" and not inner.isVisible() and st._empty_btn.isVisible(), "StateStack.show_empty()")
QTest.mouseClick(st._empty_btn, Qt.MouseButton.LeftButton)
check(len(acts.log) == 1, "StateStack: the empty page's button emits act")
st.show_empty("map", "Nothing", "", "")
check(not st._empty_btn.isVisible() and not st._empty_hint.isVisible(), "StateStack.show_empty(): no hint and no button when not given")
st.show_loading("Reading the values…")
testing.pump(10)
check(st.state() == "loading" and st._spinner.running(), "StateStack.show_loading(): the spinner turns")
QTest.mouseClick(st._cancel_btn, Qt.MouseButton.LeftButton)
check(len(cancels.log) == 1, "StateStack: Cancel emits cancel")
st.show_error("The service did not answer")
testing.pump(10)
check(st.state() == "error" and not st._spinner.running(), "StateStack.show_error(): the spinner stops")
QTest.mouseClick(st._retry_btn, Qt.MouseButton.LeftButton)
check(len(retries.log) == 1, "StateStack: Try again emits retry")
st.show_loading("again", cancelable=False)
check(not st._cancel_btn.isVisible(), "StateStack: a job that cannot be cancelled has no Cancel")
st.hide()
testing.pump(10)
check(not st._spinner.running(), "StateStack: no timer runs while the stack is hidden")
st.show()
testing.pump(10)
check(st._spinner.running(), "StateStack: and it turns again when shown")
st.show_content()
check(st.state() == "content" and not st._spinner.running(), "StateStack.show_content(): back, timer stopped")
st.close()

# ---- CountBar --------------------------------------------------------------------------------------------------
cb = count.CountBar()
cb.resize(340, 60)
cb.show()
testing.pump(10)
got.clear()
cb.cancel.connect(got.one)
cb.set_counting()
testing.pump(80)
check(cb.state() == "counting" and cb.button.isVisible() and cb.limb.timer_active() and "Counting" in cb.text(), "CountBar.set_counting(): Cancel shown, the limb sweeps")
QTest.mouseClick(cb.button, Qt.MouseButton.LeftButton)
check(len(got.log) == 1, "CountBar: Cancel emits cancel")
cb.set_result(128, 3402)
check(cb.state() == "result" and not cb.button.isVisible() and not cb.limb.timer_active(), "CountBar.set_result(): Cancel gone, no timer")
check("128" in cb.text() and "3,402" in cb.text() and "features match" in cb.text() and "<b>128</b>" in cb.text(), f"CountBar: '{cb.text()[:70]}'")
check(abs(cb.limb.fraction - 128 / 3402) < 1e-9 and not cb.limb.open_end, "CountBar: the limb is filled to n/total")
cb.set_result(3402, 3402)
check("All" in cb.text() and cb.limb.fraction == 1.0, "CountBar: all of them")
cb.set_result(5000, 1_000_000, partial=True)
check("At least" in cb.text() and cb.limb.open_end, "CountBar: partial says 'at least' and ends open")
cb.set_result(0, 0)
check(cb.limb.fraction == 0.0, "CountBar: nothing counted does not divide by zero")
cb.set_dim(True)
check(not cb.label.isEnabled() and cb.limb.dim, "CountBar.set_dim(): the last count is greyed")
cb.close()
testing.boot("ar")
cb_ar = count.CountBar()
cb_ar.show()
cb_ar.set_counting()
check("جارٍ العد" in cb_ar.text(), "CountBar in Arabic: the translated word")
cb_ar.set_result(128, 3402)
check("من" in cb_ar.text() and "عنصر مطابق" in cb_ar.text(), f"CountBar in Arabic: {cb_ar.text()[:60]}")
cb_ar.close()
testing.boot("en")

# ---- Section ---------------------------------------------------------------------------------------------------
sec = section.Section("Location")
sec.resize(300, 24)
sec.show()
img = sec.grab().toImage()
ta = tk.ambient(sec)
check(close_to(img, ta["brass_text"], 40) > 10 and close_to(img, ta["brass"], 70, 60) > 100, "Section: brass text and a brass rule")
sec.close()

# ---- the sheet: themes, no new widgets, Arabic -------------------------------------------------------------------
plugin = testing.FakePlugin("light")
t_sheet = time.perf_counter()
sheet = demo.build_sheet(plugin, "en")
sheet_ms = (time.perf_counter() - t_sheet) * 1000
print(f"build of the demo sheet (about 200 widgets): {sheet_ms:.0f} ms")
sheet.show()
testing.pump(40)
n_light = count_widgets(sheet)
card = sheet.findChildren(cards.PictureCard)[1]
bg_light = card.grab().toImage().pixelColor(card.width() // 2, card.height() - 3).name()
for mode in ("dark", "light", "dark", "light"):
    plugin.set_theme(mode)
    testing.pump(20)
check(count_widgets(sheet) == n_light, f"a theme switch creates no widget ({n_light})")
bg_after = card.grab().toImage().pixelColor(card.width() // 2, card.height() - 3).name()
plugin.set_theme("dark")
testing.pump(20)
bg_dark = card.grab().toImage().pixelColor(card.width() // 2, card.height() - 3).name()
check(bg_light == bg_after and bg_light != bg_dark, f"painted cards follow the theme with no register: light {bg_light}, dark {bg_dark}")
plugin.set_theme("light")
if shots:
    for mode in ("light", "dark"):
        plugin.set_theme(mode)
        testing.pump(20)
        testing.grab(sheet, os.path.join(shots, f"k2_sheet_en_{mode}.png"))
    plugin.set_theme("light")
sheet.close()
sheet.deleteLater()
testing.gc_storm()

testing.boot("ar")
plugin_ar = testing.FakePlugin("light")
sheet_ar = demo.build_sheet(plugin_ar, "ar")
sheet_ar.show()
testing.pump(40)
try:
    testing.assert_rtl(sheet_ar)
    check(True, "the sheet in Arabic: every row and every wrapped row runs from the right")
except AssertionError as e:
    check(False, f"the sheet in Arabic: {e}")
check(len(sheet_ar.states) == 3, "the sheet has its state pages")
if shots:
    for mode in ("light", "dark"):
        plugin_ar.set_theme(mode)
        testing.pump(20)
        testing.grab(sheet_ar, os.path.join(shots, f"k2_sheet_ar_{mode}.png"))
sheet_ar.close()
sheet_ar.deleteLater()
testing.gc_storm()
testing.boot("en")

# ---- hover, pressed and focus are different from rest ----------------------------------------------------------
plugin = testing.FakePlugin("light")
row = QWidget()
rl = QHBoxLayout(row)
c1 = cards.PictureCard("a", "rel_near", "Near", "x")
c2 = cards.PictureCard("b", "rel_near", "Near", "x")
c3 = cards.PictureCard("c", "rel_near", "Near", "x")
for c in (c1, c2, c3):
    rl.addWidget(c)
row.show()
testing.pump(20)
rest = c1.grab().toImage()
QTest.mouseMove(c1, QPoint(30, 30))
testing.pump(30)
hover = c1.grab().toImage()
QTest.mouseMove(row, QPoint(row.width() - 2, 2))
testing.pump(30)
c2.setFocus(Qt.FocusReason.TabFocusReason)
testing.pump(20)
focus = c2.grab().toImage()
c3.setFocus(Qt.FocusReason.MouseFocusReason)
c3.setChecked(True)
testing.pump(20)
checked = c3.grab().toImage()
check(rest != hover, "PictureCard: hover looks different from rest")
check(rest != focus and close_to(focus, tl["accent"], 12) > close_to(rest, tl["accent"], 12) + 20, "PictureCard: the keyboard focus draws a ring")
check(close_to(checked, tl["accent"], 12) > close_to(rest, tl["accent"], 12) + 40 and focus != checked, "PictureCard: checked has a border, a tick, and no ring after a mouse click")
if shots:
    pm = row.grab()
    pm.save(os.path.join(shots, "k2_card_states_en_light.png"))
row.close()

# ---- Preview ---------------------------------------------------------------------------------------------------
plugin = testing.FakePlugin("light")
canvas = plugin.iface.mapCanvas()
canvas.resize(400, 300)
canvas.setExtent(QgsRectangle(0, 0, 100, 100))
prev = preview.Preview(canvas)
base = len(canvas.scene().items())
polys = [QgsGeometry.fromRect(QgsRectangle(i, i, i + 0.5, i + 0.5)) for i in range(50)]
pts = [QgsGeometry.fromPointXY(__import__("qgis.core", fromlist=["x"]).QgsPointXY(i, 5)) for i in range(20)]
prev.show(polys, "preview")
check(prev.band_count() == 1 and len(canvas.scene().items()) == base + 1, "Preview.show(): one rubber band for the polygons")
prev.show(pts, "preview")
check(prev.band_count() == 1, "Preview.show(): the same role replaces what it showed")
prev.show(polys + pts, "current")
check(prev.band_count() == 3, f"Preview: one band per role and geometry type ({prev.band_count()})")
prev.clear("current")
check(prev.band_count() == 1, "Preview.clear(role): only that role goes")
prev.clear()
check(prev.band_count() == 0 and len(canvas.scene().items()) == base, "Preview.clear(): every band is out of the scene")
many = [QgsGeometry.fromRect(QgsRectangle(i % 90, i // 90, i % 90 + 0.4, i // 90 + 0.4)) for i in range(3000)]
t0 = time.perf_counter()
prev.show(many, "preview")
ms = (time.perf_counter() - t0) * 1000
band = next(iter(prev._bands.values()))
check(prev.band_count() == 1 and band.numberOfVertices() <= 2000 * 5 + 4, f"Preview: at most 2,000 geometries ({band.numberOfVertices()} vertices)")
print(f"Preview.show of 2,000 polygons: {ms:.1f} ms")
check(ms < 120, f"Preview.show of 2,000 polygons {ms:.0f} ms")
prev.clear()
prev.show(polys, "preview")
QgsProject.instance().clear()
check(prev.band_count() == 0 and len(canvas.scene().items()) == base, "Preview: a project clear removes the bands")
lyr = testing.make_layer("polygon", 3)
QgsProject.instance().addMapLayer(lyr)
prev.show(polys, "preview", layer_id=lyr.id())
QgsProject.instance().removeMapLayer(lyr.id())
check(prev.band_count() == 0, "Preview: removing the layer it came from removes the bands")
prev.show([None, QgsGeometry()], "preview")
check(prev.band_count() == 0, "Preview: null and empty geometries are skipped")
prev.show(polys, "preview")
prev.teardown()
check(prev.band_count() == 0 and len(canvas.scene().items()) == base, "Preview.teardown(): nothing left in the scene")
prev.show(polys, "preview")
check(prev.band_count() == 0, "Preview: nothing is shown after teardown")
from qgis.gui import QgsMapCanvas  # noqa: E402

c2_ = QgsMapCanvas()
p2 = preview.Preview(c2_)
p2.show(polys, "preview")
sip.delete(c2_)
p2.teardown()
check(True, "Preview: teardown after the canvas is gone does not raise")

print(f"total import + run time {(time.perf_counter() - t_import):.1f} s")
raise SystemExit(done())
