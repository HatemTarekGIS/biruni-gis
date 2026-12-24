"""The Processing rows: written through ProcessingConfig they survive the engine's own page being accepted and a new
process; without Processing they are not available.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_processing.py
"""
import os
import sys

import settings_c_testlib as lib

PHASE = sys.argv[1] if len(sys.argv) > 1 else "main"
base = lib.boot(sys.argv[2] if len(sys.argv) > 2 else None, processing=PHASE != "none")

from qgis.core import QgsSettings  # noqa: E402

from biruni.settings_ui import office_file, registry, store  # noqa: E402

check, done = lib.checker()
IDS = ("tools.invalid_geometry", "tools.warn_crs", "tools.keep_open", "tools.output_format")
SET = {"tools.invalid_geometry": "skip", "tools.warn_crs": False, "tools.keep_open": False,
       "tools.output_format": "shp"}
rows = {i: registry.row(i) for i in IDS}

if PHASE == "none":
    check(not any(r.is_available() for r in rows.values()), "without Processing the rows are not available")
    check(registry.check() == [], f"and the registry is still clean: {registry.check()}")
    check(not any(r.store.write(SET[i]) for i, r in rows.items()), "and write nothing")
    check(not set(IDS) & set(office_file.collect()), "and stay out of the office file")
    sys.exit(done())

from processing.core.ProcessingConfig import ProcessingConfig  # noqa: E402

if PHASE == "read":
    for i, row in rows.items():
        check(row.store.read().value == SET[i], f"fresh process: {i} = {row.store.read().value!r}")
    check(ProcessingConfig.getSetting("FILTER_INVALID_GEOMETRIES") == 1, "the engine reads skip")
    sys.exit(done())

from processing.gui.ConfigDialog import ConfigDialog  # noqa: E402

check(all(r.is_available() for r in rows.values()), "the four rows are available")
check([rows[i].store.read().value for i in IDS] == ["stop", True, True, "gpkg"], "their first values")
before = lib.profile()
check(not any(r.store.changed() for r in rows.values()) and lib.profile() == before, "nothing is changed or written")
for i, row in rows.items():
    check(row.store.write(SET[i]) and row.store.read().value == SET[i] and row.store.changed(), f"write {i}")
ConfigDialog(showSearch=False).accept()
for i, row in rows.items():
    check(row.store.read().value == SET[i], f"after the engine's page is accepted: {i} = {row.store.read().value!r}")
check(rows["tools.output_format"].store.write("xyz") is False, "an unknown format writes nothing")
check(rows["tools.invalid_geometry"].store.write(1) is False, "the engine's index is not a value of the row")
QgsSettings().sync()
check(lib.child(os.path.abspath(__file__), "read", base) == 0, "a fresh process reads them")
for row in rows.values():
    row.store.reset()
check([rows[i].store.read().value for i in IDS] == ["stop", True, True, "gpkg"], "reset")
check(not any(k.startswith(("Processing/Configuration", "qgis/configuration/default-output")) for k in lib.profile()
              if k.split("/")[-1] in ("FILTER_INVALID_GEOMETRIES", "KEEP_DIALOG_OPEN", "WARN_UNMATCHING_CRS",
                                      "default-output-vector-ext")), "the defaults leave no key")
check(lib.child(os.path.abspath(__file__), "none") == 0, "a process without Processing")
sys.exit(done())
