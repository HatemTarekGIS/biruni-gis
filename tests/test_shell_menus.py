"""Exercise the actual context events, deferred commands and settings in an isolated profile."""
from menu_fixture import app, host, plugin, window, QMenu, Qt
from test_canvas_menu import language, picture
from qgis.PyQt.QtCore import QEvent, QPoint
from qgis.PyQt.QtGui import QContextMenuEvent
from qgis.PyQt.QtWidgets import QDockWidget, QToolBar
from biruni.menus.specs.shell import hidden_buttons
from biruni.menus.testing import rows
from biruni.ribbon import Ribbon, RibbonBar
from biruni.shell import Shell
from types import SimpleNamespace
from biruni.command_tips import tip_for
from biruni.commands import CATALOG


def context(widget):
    pos = QPoint(4, 4)
    app.sendEvent(widget, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, widget.mapToGlobal(pos)))
    menu = app.activePopupWidget()
    assert isinstance(menu, QMenu)
    return menu


def choose(menu, key):
    action = next(a for a in rows(menu) if a.menu_row.key == key)
    menu.close()
    action.trigger()
    app.processEvents()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


def rebuild(name):
    ribbon.use_workbench(name)
    build(ribbon)


def build(r):
    page = r.add_tab("home", "Home")
    r.group(page, "Navigate").smalls("identify", "pan")


shell = plugin.shell = Shell(plugin)
host.owners["shell"] = shell
plugin.choose_workbench = rebuild
plugin.build_file_menu = QMenu
plugin.fill_language_menu = plugin.fill_help_menu = plugin.fill_all_menus = None
ribbon = shell.ribbon = Ribbon(plugin)
build(ribbon)
bar = shell.bar = RibbonBar(ribbon, window)
window.addToolBar(bar)
classic = QToolBar("Classic", window)
window.addToolBar(classic)
classic.hide()
window.installEventFilter(shell)
for name in ("Layers", "Browser", "Processing"):
    dock = QDockWidget(name, window)
    dock.setObjectName(name)
    window.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
window.resize(1000, 700)
window.show()
app.processEvents()
button = ribbon.buttons[0]
for lang, mode in (("ar", "light"), ("ar", "dark"), ("fr", "light")):
    language(lang, mode)
    for widget, key in ((button, "ribbon"), (window, "panels")):
        menu = context(widget)
        picture(menu, f"{key}_{lang}_{mode}")
        if key == "panels":
            assert len(list(rows(menu))) == 3 and all(a.isChecked() for a in rows(menu))
        menu.close()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
choose(context(window), "2")
assert dock.isHidden() and classic.isHidden()
said = []
shell.iface = SimpleNamespace(messageBar=lambda: SimpleNamespace(pushInfo=lambda *a: said.append(a)))
choose(context(button), "explain")
assert plugin.runner.calls == ["learn"] if not tip_for(CATALOG["identify"]) else len(said) == 1
choose(context(ribbon.buttons[1]), "explain")
choose(context(button), "hide")
assert hidden_buttons() == {"identify"}
fresh = Ribbon(plugin)
build(fresh)
assert [b.cmd.id for b in fresh.buttons] == ["pan"]
choose(context(bar), "restore")
assert not hidden_buttons() and "identify" in [b.cmd.id for b in ribbon.buttons]
choose(context(bar), "collapse")
assert ribbon._collapsed
choose(context(bar), "collapse")
assert not ribbon._collapsed
assert not any(m.isVisible() for m in window.findChildren(QMenu))
window.removeEventFilter(shell)
host.teardown()
print("ALL PASS", flush=True)
