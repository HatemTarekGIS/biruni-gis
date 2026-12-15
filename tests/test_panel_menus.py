"""Offscreen panel menu regressions and visual samples."""
from types import SimpleNamespace

from menu_fixture import host
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QPoint
from qgis.PyQt.QtWidgets import QWidget
from biruni.field_photos.capture_ui import MoreButton
from biruni.menus.panels import Popup, fill
from biruni.menus.specs import panels, stops
from biruni.menus.testing import rows
from biruni.stops.pane import StopsPane
from biruni.stops.stoplist import COLOURS

from menu_fixture import app, appearance, i18n, plugin, shots, window

def look(lang, mode):
    appearance(lang, mode)


def shot(menu, name):
    menu.ensurePolished()
    menu.resize(menu.sizeHint())
    assert menu.height() <= 768, (name, menu.height())
    assert menu.grab().save(str(shots / (name + ".png")))
    print(name, menu.width(), menu.height(), flush=True)


class Panel(QWidget):
    _view_menu = StopsPane._view_menu

    def __init__(self):
        super().__init__(window)
        self.plugin = plugin
        self.store = self
        self.calls = []

    def groups(self):
        return ("Delta", "Cairo")

    def _member_action(self, *args):
        self.calls.append(args)

    def run(self, key):
        self.calls.append(key)

    def more(self):
        self.calls.append("more")


panel = Panel()
member = {"name": "Dana Ali", "id": "m4", "rights": {"1": "view"}}
layers = tuple((str(i), f"Delta {i}") for i in range(30))
for count in (0, 6, 7, 30):
    menu = Popup(panel, panels.member_spec(member, layers[:count], True))
    actions = list(rows(menu))
    assert sum(a.menu_row.key == "view" for a in actions) == count
    assert actions[-1].menu_row.key == "remove"
    if count:
        assert (actions[0].menu_row.key == "0") == (count <= 6)
        next(a for a in actions if a.menu_row.key == "view" and a.isChecked()).trigger()
        assert not panel.calls
        app.processEvents()
        assert panel.calls.pop() == ("m4", "rights", "1", "view")
    sip.delete(menu)

for i in range(25):
    menu = Popup(panel, panels.tool_spec("buffer", False))
    menu.popup(QPoint(10, 10))
    app.processEvents()
    fill(menu, panel, panels.tool_spec("other", True))
    action = next(rows(menu))
    menu.close()
    action.trigger()
    assert not panel.calls
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(menu)
    app.processEvents()
    assert panel.calls.pop() == "buffer"
assert not panel.findChildren(Popup)
button = MoreButton(panel)
button.add("Test", panel.more)
button.menu().popup(QPoint(20, 20))
app.processEvents()
button.menu().actions()[0].trigger()
assert not panel.calls
button.menu().close()
app.processEvents()
assert panel.calls.pop() == "more"
stop = SimpleNamespace(name="Delta 2026", id="s1", group="Delta", color=COLOURS[4])
for lang, mode in (("ar", "light"), ("ar", "dark"), ("fr", "light")):
    look(lang, mode)
    tag = f"{lang}_{mode}"
    menu = panel._view_menu([stop])
    colours = next(a.menu() for a in rows(menu) if a.menu_row.key == "colours")
    assert len(colours.actions()) == 9 and colours.actions()[5].isChecked()
    assert all("#" not in a.text() and not a.icon().isNull() for a in colours.actions())
    shot(menu, "views_" + tag)
    shot(colours, "colours_" + tag)
    sip.delete(menu)
    for key, spec in (
            ("team", panels.member_spec(member, layers[:7], True)),
            ("field", panels.field_spec((("id", "Dana Ali"),), True)),
            ("tree", panels.tree_spec(("node", "one"))),
            ("history", panels.history_spec([([], "Delta 30.0, 31.2")])),
            ("health", panels.health_spec("id", [(i18n.tr("Unsaved changes"), [(i18n.tr("Save the edits now"), "save")])])),
            ("filter", stops.filter_spec("group:Delta", panel.groups())),
            ("more", stops.more_spec(False, ())),
            ("templates", panels.templates(["Map"])),
            ("extensions", panels.extensions([("one", "Open", "folder", None)])),
            ("tool", panels.tool_spec("tool", True)), ("modify", panels.tool_spec("tool", False, True))):
        menu = Popup(panel, spec)
        actions = list(rows(menu))
        assert actions and all(not a.icon().isNull() or a.isCheckable() for a in actions)
        assert all(a.isEnabled() or a.menu_row.reason for a in actions)
        if key == "field":
            assert len(spec.sections) == 4 and len(actions) == 12
            assert actions[-1].menu_row.key == "_block_selected_device"
        shot(menu, key + "_" + tag)
        sip.delete(menu)
assert not host.pending
print("ALL PASS")
