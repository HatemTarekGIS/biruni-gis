"""Structural rules, live QAction state, trigger lifetimes and latency."""
import ast
import os
from pathlib import Path
from unittest.mock import patch

from menu_fixture import (BuiltMenu, QMenu, app, appearance, capture, host, plugin, project, window)
from qgis.core import QgsVectorLayer
from qgis.PyQt.QtGui import QKeySequence
from biruni.commands import CATALOG
from biruni.menus.testing import rows, timings, trigger
from biruni.menus.keys import shortcut
from biruni.map_studio.tools_ui import PRODUCT_CALLS
from biruni.selection_sets import save_set


def structures():
    root = Path(__file__).resolve().parents[1] / "app/plugins/biruni"
    for source in list((root / "menus").rglob("*.py")) + [root / s for s in (
            "plugin.py", "ribbon.py", "selection_sets.py", "stops/gallery.py", "autosave.py", "support.py",
            "regions/__init__.py", "map_studio/tools_ui.py")]:
        tree = ast.parse(source.read_text(encoding="utf-8"))
        if "menus" in source.parts:
            assert not any(isinstance(n, ast.Lambda) or isinstance(n, ast.Name) and n.id == "partial"
                           for n in ast.walk(tree))
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef):
                continue
            if "menus" not in source.parts and not (fn.name.startswith(("fill_", "_fill_")) and
                                                     ("menu" in fn.name or fn.name == "_fill_filter")
                                                     or fn.name in ("build_menu", "products_menu", "ribbon_menu")):
                continue
            for node in ast.walk(fn):
                assert not isinstance(node, ast.Lambda), (source, fn.name)
                assert node is fn or not isinstance(node, ast.FunctionDef), (source, fn.name)
                assert not (isinstance(node, ast.Call) and ast.unparse(node.func).split(".")[-1] == "partial")


def check_menu(key):
    menu = BuiltMenu(plugin, key, window)
    assert not menu.actions()
    samples = timings(menu)
    print(f"{key} cold {samples[0]:.2f} ms, warm max {max(samples[1:]):.2f} ms", flush=True)
    assert menu.actions() and not menu.failures, key
    assert samples[0] < 50 and max(samples[1:]) < 8
    if key in ("select", "measure", "cad_more", "help", "workspace"):
        capture(menu, key)
    if key in CATALOG and isinstance(CATALOG[key].menu, list):
        assert {a.menu_row.cid for a in rows(menu)} == set(CATALOG[key].menu)
    if key == "cad_more":
        disabled = {a.menu_row.cid for a in rows(menu) if not a.isEnabled()}
        assert {"wrong_place", "ground_grid", "ortho_tiles"} <= disabled
    if key == "map_products":
        assert {a.menu_row.key for a in rows(menu)} == set(PRODUCT_CALLS) and "stat_atlas" in PRODUCT_CALLS
    letters = [QKeySequence.mnemonic(a.text()).toString() for a in menu.actions()]
    letters = [k for k in letters if k]
    assert len(letters) == len(set(letters))
    for action in list(rows(menu)):
        assert action.shortcut().isEmpty()
        if not action.isEnabled():
            assert action.toolTip()
        if action.menu_row.cid and key in ("measure", "select", "cad_more", "open_data", "new_layer"):
            cmd = CATALOG[action.menu_row.cid]
            if cmd.action:
                native = plugin.runner.qaction(cmd.action)
                assert action.isEnabled() == native.isEnabled()
                assert action.isChecked() == native.isChecked()
                assert action.text().endswith(shortcut(native))
            if action.isEnabled():
                n = len(plugin.runner.calls)
                trigger(action)
                assert len(plugin.runner.calls) == n
                app.processEvents()
                assert plugin.runner.calls[-1] == cmd.id
    return menu


structures()
for key in ("select", "measure", "new_layer", "open_data", "cad_more", "workspace", "help", "language",
            "basemap", "map_products", "saved_selections", "autosave", "check_updates", "my_country", "all"):
    check_menu(key)
assert host.variants["measure"] == "measure_bearing"
measure = BuiltMenu(plugin, "measure", window)
measure.prepare()
native = plugin.runner.qaction("mActionMeasure")
native.setShortcut(QKeySequence("Ctrl+Shift+M"))
native.setEnabled(False)
measure.prepare()
assert not measure.actions()[0].isEnabled() and measure.actions()[0].text().endswith(shortcut(native))
assert not measure.actions()[0].shortcut().toString()
native.setEnabled(True)
with patch.object(plugin.runner, "qaction", wraps=plugin.runner.qaction):
    assert plugin.runner.qaction("absentAction") is None
    plugin.runner._indexed = -1e9
    assert plugin.runner.qaction("absentAction") is None and plugin.runner._indexed == -1e9
layer = QgsVectorLayer("Point", "Test", "memory")
project.addMapLayer(layer)
for i in range(16):
    save_set(layer, f"Set {i}")
menu = BuiltMenu(plugin, "saved_selections", window)
capture(menu, "sets")
assert all(isinstance(a.menu_row.args[0], str) for a in rows(menu) if a.menu_row.run == "selection")
menu.show()
project.removeMapLayer(layer.id())
assert not menu.isVisible()
appearance("ar")
menu = BuiltMenu(plugin, "select", window)
menu.prepare()
assert all("&" not in a.text() for a in rows(menu))
with patch.object(menu, "failures", 3):      # after three errors the plain menu is shown
    menu.prepare()
    assert not menu.styleSheet() and len(menu.actions()) == 4
with patch("biruni.menus.built.file_spec", side_effect=ValueError("forced")):
    menu = BuiltMenu(plugin, "file", window)
    for _ in range(4):
        menu.prepare()
    assert menu.failures == 3 and menu.actions()
host.teardown()
assert host.invalidate not in plugin.theme._listeners
print("ALL PASS")
