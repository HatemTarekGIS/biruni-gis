"""File contents, real actions, stock ownership, measurements and project states."""
from time import perf_counter
from unittest.mock import patch

from menu_fixture import (BuiltMenu, QMenu, QgsSettings, app, appearance, capture, host, plugin,
                          profile, project, window)
from qgis.core import QgsVectorLayer
from biruni.menus.testing import rows, timings, trigger
from biruni.menus.specs.app_file import plain_file
from biruni.plugin import BiruniPlugin


def commands(menu):
    return {a.menu_row.key for a in rows(menu)}


def main():
    menu = BuiltMenu(plugin, "file", window)
    old = {"new_project", "template", "open", "recent", "save", "save_as_folder", "save_as", "close",
           "project_folder", "history_versions", "system_health", "backup_sync", "store_temporary",
           "consolidate", "package", "activity_report", "timesheet", "record", "project_props", "open_arcgis",
           "smart_table", "exchange", "layouts", "options", "plugins", "about", "exit"}
    assert old == {r.key for s in plain_file(plugin).sections for r in s.rows}
    moved = {"open_arcgis", "smart_table", "activity_report", "timesheet", "system_health"}
    with patch("biruni.menus.built.screen_height", return_value=768):
        samples = timings(menu)
        print(f"File cold {samples[0]:.2f} ms, warm max {max(samples[1:]):.2f} ms", flush=True)
        assert not menu.failures
        assert samples[0] < 50 and max(samples[1:]) < 8
        assert old - commands(menu) == moved, old - commands(menu)
        assert "project_doctor" not in commands(menu)
        assert not next(a for a in rows(menu) if a.menu_row.key == "copy_project_path").isEnabled()
        assert all(a.shortcut().isEmpty() for a in rows(menu))
        assert all(a.text().startswith("Original") for a in window.menuBar().actions())
        help_menu = QMenu()
        BiruniPlugin.fill_help_menu(plugin, help_menu)
        assert "system_health" in commands(help_menu)
        assert all(not a.menu() for a in help_menu.actions())
        project.setDirty(True)
        menu.prepare()
        assert menu.signature[1].header.problems == (("Unsaved changes", "save_all"),)
        project.setTitle("Nile Delta")
        assert project.write(profile.name + "/Delta.qgz")
        project.addMapLayer(QgsVectorLayer("Point", "Samples", "memory"))
        project.addMapLayer(QgsVectorLayer(profile.name + "/missing.shp", "Roads", "ogr"))
        project.setDirty(True)
        for n in range(1, 6):
            QgsSettings().setValue(f"UI/recentProjects/{n}/path", f"D:/Maps/Delta {n}.qgz")
        for lang, mode in (("ar", "light"), ("ar", "dark"), ("fr", "light")):
            appearance(lang, mode)
            capture(menu, f"file_{lang}_{mode}")
            assert len(menu.signature[1].header.problems) == 3
            assert "project_doctor" in commands(menu)
            assert all(f"recent{i}" in commands(menu) for i in range(5))
            assert not old - moved - commands(menu)
        plate = menu.actions()[0].defaultWidget()
        plate.grab()
        start = perf_counter()
        for _ in range(50):
            plate.grab()
        paint = (perf_counter() - start) * 1000 / 50
        print(f"Header mean paint {paint:.2f} ms")
        assert paint < 2
        assert len([a for a in menu.actions() if a.data() and a.data()[1].startswith("recent")]) == 5
        for action in rows(menu):
            if action.menu_row.cid and action.isEnabled():
                trigger(action)
                app.processEvents()
                assert plugin.runner.calls[-1] == action.menu_row.cid
        menu.show()
        original = menu.actions()
        host.invalidate()
        menu.prepare()
        assert original == menu.actions()
        menu.close()
    project.clear()
    host.teardown()
    print("ALL PASS")


main()
