"""No path probes, including on the first catalogue context click."""
import os
from contextlib import ExitStack
from unittest.mock import patch

from pathlib import Path

from menu_fixture import project
from qgis.core import QgsVectorLayer
from qgis.PyQt import sip
from biruni.vault.catalog import Entry
from biruni.vault.dock import VaultDock
from biruni.menus.testing import rows

from menu_fixture import app, appearance, plugin, shots, window

def look(lang, mode):
    appearance(lang, mode)


def shot(menu, name):
    menu.ensurePolished()
    menu.resize(menu.sizeHint())
    assert menu.height() <= 768, (name, menu.height())
    assert menu.grab().save(str(shots / (name + ".png")))
    print(name, menu.width(), menu.height(), flush=True)


def fail(*args, **kwargs):
    raise AssertionError(("disk access while opening catalogue menu", args))


dock = VaultDock(plugin)
roads = Entry("item", "roads", "Nile roads.shp", "vector", path=r"Z:\Delta\Nile roads.shp",
              layer_type="vector", sealed=False)
places = Entry("item", "places", "Places", "vector", path=r"Z:\Delta\places.gpkg",
               layer_type="vector", sealed=True, table="places", user_db=True)
dock.entries = [roads, places]
layer = project.addMapLayer(QgsVectorLayer("Point?crs=EPSG:4326", "Survey", "memory"))
with ExitStack() as stack:
    for module, methods in ((os.path, ("isfile", "isdir", "exists", "getmtime", "getsize")),
                            (Path, ("is_file", "is_dir", "exists", "stat", "open", "resolve")),
                            (os, ("stat", "listdir", "scandir"))):
        for method in methods:
            stack.enter_context(patch.object(module, method, fail))
    stack.enter_context(patch("builtins.open", fail))
    menu = dock.build_menu(roads)
    db = dock.build_menu(places)
assert {"Properties", "Add a verification seal…", "Compare with the layer on the map", "Delete…"} <= {
    a.text() for a in rows(menu)}
assert "Check the seal" in [a.text() for a in rows(db)]
assert "Delete…" not in [a.text() for a in rows(db)]
with patch.object(dock, "quick_look") as action:
    next(a for a in rows(menu) if a.text() == "Quick look").trigger()
    assert not action.called
    sip.delete(menu)
    app.processEvents()
    action.assert_called_once_with(roads)
sip.delete(db)
with patch.object(dock, "selected_entries", return_value=[roads, places]):
    for lang, mode in (("ar", "light"), ("ar", "dark"), ("fr", "light")):
        look(lang, mode)
        dock.refresh_theme()
        menu = dock.build_menu(roads)
        assert "group" in {a.menu_row.key for a in rows(menu)}
        shot(menu, f"catalog_{lang}_{mode}")
        sip.delete(menu)
        dock._fill_add_menu()
        shot(dock.add_menu, f"add_{lang}_{mode}")
dock.shutdown()
project.clear()
print("ALL PASS")
