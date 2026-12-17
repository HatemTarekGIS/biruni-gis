r"""Docked panels: every dock the plugin creates has the icon of its own tool, so a tab bar never shows the program logo
for a pane. Fails when a new dock class is added without one (see panes.ICONS and panes.COMMANDS).

Run:  engine\bin\python-qgis.bat tests\test_dock_icons.py        (offscreen only)
"""
import ast
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.ui_kit import testing  # noqa: E402

testing.boot("en")
check, done = testing.checker()
from qgis.PyQt.QtWidgets import QApplication, QDockWidget, QTabBar  # noqa: E402

from biruni import icons, panes  # noqa: E402

PKG = os.path.join(HERE, "..", "app", "plugins", "biruni")


# ---- 1. every dock class of the plugin, found in the source ----------------------------------------------------------
def dock_classes():
    """{class name: (file, objectName or "")} for every class that is a QDockWidget (through any chain of bases)."""
    found, bases_of = {}, {}
    for root, _dirs, files in os.walk(PKG):
        for fn in files:
            if not fn.endswith(".py"):
                continue
            path = os.path.join(root, fn)
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    bases_of[node.name] = ([b.id if isinstance(b, ast.Name) else getattr(b, "attr", "") for b in node.bases],
                                           path, node)
    is_dock = {"QDockWidget"}
    grew = True
    while grew:
        grew = False
        for name, (bases, _p, _n) in bases_of.items():
            if name not in is_dock and any(b in is_dock for b in bases):
                is_dock.add(name)
                grew = True
    for name in is_dock - {"QDockWidget"}:
        bases, path, node = bases_of[name]
        names = []
        for n in ast.walk(node):
            if not isinstance(n, ast.Call) or not isinstance(n.func, ast.Attribute):
                continue
            f = n.func
            if f.attr == "setObjectName" and isinstance(f.value, ast.Name) and f.value.id == "self" and n.args \
                    and isinstance(n.args[0], ast.Constant):
                names.append(n.args[0].value)
            elif f.attr == "__init__" and len(n.args) > 1 and isinstance(n.args[1], ast.Constant) \
                    and isinstance(n.args[1].value, str):
                names.append(n.args[1].value)      # KitDock(plugin, "ObjectName", ...)
        # the pane's own name is the first one a class gives itself (inner widgets come after it)
        found[name] = (os.path.relpath(path, PKG), names[0] if names else "")
    return found


classes = dock_classes()
check(len(classes) >= 20, f"the source scan finds the plugin's docks ({len(classes)})")
base = {"KitDock"}                          # the shared base has no name of its own and is never shown
shown = {k: v for k, v in classes.items() if k not in base}
check(all(v[1] for v in shown.values()), "every dock class gives itself an objectName: "
      + ", ".join(k for k, v in shown.items() if not v[1]))
for cls, (path, name) in sorted(shown.items()):
    if not name:
        continue
    icon = panes.icon_name(name)
    check(bool(icon) and icons.exists(icon), f"{cls} ({name}, {path}) has an icon of its own: {icon or 'NONE'}")

# ---- 2. the panes in a window: the tab bar shows them, not the logo ---------------------------------------------------
from qgis.PyQt.QtCore import Qt  # noqa: E402

from biruni.identify_ui.dock import IdentifyDock  # noqa: E402
from biruni.select_ui.dock import SelectDock  # noqa: E402
from biruni.style_ui.dock import StyleDock  # noqa: E402

app_icon = icons.app_icon()
QApplication.setWindowIcon(app_icon)
plugin = testing.FakePlugin("light")
mw = plugin.mw
mw.resize(1000, 700)
docks = [SelectDock(plugin), IdentifyDock(plugin), StyleDock(plugin)]
for name, title in (("BiruniFleet", "Vehicles"), ("BiruniPeerReview", "Review"), ("BiruniCoords", "Coordinates"),
                    ("BiruniLiveShare", "See My Map"), ("MessageLog", "Messages")):
    d = QDockWidget(title, mw)
    d.setObjectName(name)
    docks.append(d)
for d in docks:
    mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
    if d is not docks[0]:
        mw.tabifyDockWidget(docks[0], d)
mw.show()
testing.pump(50)
tabs = panes.PaneTabs(plugin)
tabs.icons()
testing.pump(50)


def tab_icons():
    bar = next(b for b in mw.findChildren(QTabBar) if b.count() >= len(docks))
    return bar, [bar.tabIcon(i) for i in range(bar.count())]


logo_key = app_icon.cacheKey()
for d in docks:
    check(not d.windowIcon().isNull() and d.windowIcon().cacheKey() != logo_key,
          f"{d.objectName()}: the window icon is its own, not the logo")
bar, tab_ic = tab_icons()
check(all(not i.isNull() and i.cacheKey() != logo_key for i in tab_ic), "every tab of the bar shows an icon that is not the logo")
check(len({i.cacheKey() for i in tab_ic}) == len(tab_ic), "and the icons differ from one tab to the next")

# ---- 3. a live light/dark switch: the icons are drawn again in the new ink ---------------------------------------------
for mode in ("dark", "light", "dark"):
    plugin.set_theme(mode)
    testing.pump(60)
    now = {d.objectName(): d.windowIcon().cacheKey() for d in docks}
    ink = plugin.theme.tokens()["icon"]
    want = {d.objectName(): icons.icon(panes.icon_name(d.objectName()), ink).cacheKey() for d in docks}
    check(now == want, f"{mode}: the window icons are the ones drawn in {ink}")
    bar, tab_ic = tab_icons()
    check(sorted(i.cacheKey() for i in tab_ic) == sorted(want.values()), f"{mode}: the tab bar follows the switch")

tabs.unload()
for d in docks:
    if hasattr(d, "shutdown"):
        d.shutdown()
raise SystemExit(done())
