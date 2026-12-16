r"""Taking engine pieces over and giving them back, on a fake main window.

Hidden, DockSwap, ActionStandIn and ActionIcons each restore the exact previous state; a stand-in fires once and
the engine action does not.

Run:  engine\bin\python-qgis.bat tests\test_kit_takeover.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.ui_kit import testing  # noqa: E402

app = testing.boot("en")
from qgis.PyQt import sip  # noqa: E402
from qgis.PyQt.QtCore import QObject, Qt  # noqa: E402
from qgis.PyQt.QtGui import QAction, QColor, QIcon, QKeySequence, QPixmap  # noqa: E402
from qgis.PyQt.QtWidgets import QDockWidget, QLabel, QToolBar, QWidget  # noqa: E402

from biruni.ui_kit import takeover  # noqa: E402

check, done = testing.checker()
plugin = testing.FakePlugin("light")
mw = plugin.mw
mw.resize(900, 600)
mw.show()
testing.pump(10)

# ---- Hidden --------------------------------------------------------------------------------------------------
holder = QWidget(mw)
shown, was_hidden, doomed = QLabel("a", holder), QLabel("b", holder), QLabel("c", holder)
was_hidden.setVisible(False)
holder.show()
hid = takeover.Hidden()
hid.hide(shown)
hid.hide(was_hidden)
hid.hide(shown)
hid.hide(doomed)
check(hid.count() == 3 and shown.isHidden() and was_hidden.isHidden(), "Hidden: widgets are hidden, once each")
shown.setVisible(True)
hid.rehide()
check(shown.isHidden(), "Hidden.rehide(): a widget that showed itself is hidden again")
sip.delete(doomed)
hid.restore()
check(not shown.isHidden(), "Hidden.restore(): a widget that was shown is shown again")
check(was_hidden.isHidden(), "Hidden.restore(): a widget that was hidden stays hidden")
check(hid.count() == 0, "Hidden.restore(): nothing is kept (a deleted widget did not raise)")
hid.restore()
check(True, "Hidden.restore() twice is harmless")

# ---- DockSwap ------------------------------------------------------------------------------------------------


class Opener(QObject):
    def __init__(self):
        super().__init__()
        self.opened = 0

    def open(self):
        self.opened += 1


stock = QDockWidget("Layer Styling", mw)
stock.setObjectName("LayerStyling")
stock.setWidget(QLabel("stock"))
mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, stock)
stock.show()
testing.pump(10)
op = Opener()
swap = takeover.DockSwap(mw, "LayerStyling", op.open)
testing.pump(20)
check(op.opened == 0 and not stock.isHidden(), "DockSwap: nothing happens at once for a dock that is already open")
swap.swap_if_visible()
testing.pump(20)
check(op.opened == 1 and stock.isHidden(), "DockSwap.swap_if_visible(): ours opens, the stock one closes")
stock.show()
check(op.opened == 1, "DockSwap: the swap is not run inside the stock dock's own signal")
testing.pump(20)
check(op.opened == 2 and stock.isHidden(), "DockSwap: opening the stock dock opens ours one turn later")
swap.pause()
stock.show()
testing.pump(20)
check(op.opened == 2 and not stock.isHidden(), "DockSwap.pause(): the stock dock stays")
stock.hide()
testing.pump(20)
check(swap.paused(), "DockSwap.pause(): stays paused when the stock dock hides")
swap.resume()
stock.show()
testing.pump(20)
check(op.opened == 3 and stock.isHidden(), "DockSwap.resume(): swapping again")
swap.pause(until_hidden=True)
stock.show()
testing.pump(20)
stock.hide()
testing.pump(20)
check(not swap.paused(), "DockSwap.pause(until_hidden=True): resumes when the stock dock hides")
stock.show()
testing.pump(20)
check(op.opened == 4, "DockSwap: swapping after that resume")
swap.teardown()
stock.show()
testing.pump(20)
check(op.opened == 4 and not stock.isHidden(), "DockSwap.teardown(): the stock dock is left as it is")
late = takeover.DockSwap(mw, "NoSuchDock", op.open)
check(not late.rebind(), "DockSwap: a stock dock that does not exist yet is not an error")
late.teardown()
swap2 = takeover.DockSwap(mw, "LayerStyling", op.open)
swap2.teardown()
check(True, "DockSwap: teardown right after creation")

# ---- ActionStandIn -------------------------------------------------------------------------------------------


class Counter(QObject):
    def __init__(self):
        super().__init__()
        self.n = 0

    def hit(self, *_a):
        self.n += 1


menu = mw.menuBar().addMenu("Vector")
bar = QToolBar("tools", mw)
mw.addToolBar(bar)
other = QAction("other", mw)
engine = QAction("Select by expression", mw)
engine.setObjectName("mActionSelectByExpression")
engine.setShortcut(QKeySequence("F3"))
engine.setToolTip("stock tip")
for w in (menu, bar):
    w.addAction(other)
    w.addAction(engine)
engine_count, ours_count = Counter(), Counter()
engine.triggered.connect(engine_count.hit)
before_visible, before_keys = engine.isVisible(), engine.shortcuts()

stand = takeover.ActionStandIn(plugin, "mActionSelectByExpression", "Select by data", QIcon(), ours_count.hit)
check(stand.installed, "ActionStandIn: the engine action was found")
for what, w in (("menu", menu), ("toolbar", bar)):
    acts = w.actions()
    check(acts.index(stand.action) == acts.index(engine) - 1, f"ActionStandIn: ours sits right before the engine action in the {what}")
check(not engine.isVisible() and engine.shortcuts() == [], "ActionStandIn: engine action hidden, shortcut taken away")
check(stand.action.shortcuts() == before_keys, "ActionStandIn: the shortcut moved to ours")
stand.action.trigger()
check(ours_count.n == 1 and engine_count.n == 0, "ActionStandIn: ours fires once, the engine action does not")
stand.install()
check(menu.actions().count(stand.action) == 1, "ActionStandIn.install() again adds nothing twice")
mw.activateWindow()
testing.pump(20)
from qgis.PyQt.QtTest import QTest  # noqa: E402

QTest.keyClick(mw, Qt.Key.Key_F3)
testing.pump(20)
if ours_count.n == 2:
    check(engine_count.n == 0, "ActionStandIn: the shortcut runs ours and not the engine action")
else:
    print("NOTE the shortcut could not be sent offscreen (focus); checked through the key list instead")
ours_before = ours_count.n
stand_action = stand.action
stand.teardown()
testing.pump(20)
check(stand_action not in menu.actions() and stand_action not in bar.actions(), "ActionStandIn.teardown(): ours is out of every menu and toolbar")
check(engine.isVisible() == before_visible and engine.shortcuts() == before_keys, "ActionStandIn.teardown(): engine action visible again, shortcut back")
check([a.objectName() or a.text() for a in menu.actions()] == ["other", "mActionSelectByExpression"],
      "ActionStandIn.teardown(): the menu is as it was")
engine.trigger()
check(engine_count.n == 1 and ours_count.n == ours_before, "ActionStandIn.teardown(): the engine action works again")
missing = takeover.ActionStandIn(plugin, "mActionNotThere", "x", QIcon(), ours_count.hit)
check(not missing.installed, "ActionStandIn: an engine action that is not there installs nothing")
missing.teardown()

# ---- ActionIcons ---------------------------------------------------------------------------------------------


def stock_icon(color):
    pm = QPixmap(16, 16)
    pm.fill(QColor(color))
    return QIcon(pm)


a1, a2, a3 = QAction("one", mw), QAction("two", mw), QAction("three", mw)
a1.setIcon(stock_icon("#ff0000"))
a2.setIcon(stock_icon("#00ff00"))
keys = (a1.icon().cacheKey(), a2.icon().cacheKey())
by_name = {"mActionOne": a1, "mActionTwo": a2, "mActionThree": a3}
ai = takeover.ActionIcons()
n = ai.apply(by_name, {"mActionOne": "map", "mActionTwo": "stack-2", "mActionGone": "map"}, "#33414C")
check(n == 2, "ActionIcons.apply(): the actions that exist get an icon")
check(a1.icon().cacheKey() != keys[0] and a2.icon().cacheKey() != keys[1], "ActionIcons.apply(): the icons changed")
check(a3.icon().isNull(), "ActionIcons.apply(): an action that is not in the map is left alone")
ai.apply_theme(by_name, {"mActionOne": "map"}, plugin.tokens())
ai.apply(by_name, {"mActionOne": "map-pin"}, "#D3D9DF")
check(len(ai._backup) == 2, "ActionIcons.apply() again: the stock icon is saved only once")
ai.restore()
check((a1.icon().cacheKey(), a2.icon().cacheKey()) == keys, "ActionIcons.restore(): the exact stock icons are back")
check(ai.restore() == 0, "ActionIcons.restore() twice does nothing")
sip.delete(a2)
ai.apply(by_name, {"mActionOne": "map", "mActionTwo": "stack-2"}, "#33414C")
ai.restore()
check(True, "ActionIcons: a deleted action is skipped")

raise SystemExit(done())
