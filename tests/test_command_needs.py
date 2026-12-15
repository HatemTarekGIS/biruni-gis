r"""Tests for biruni.command_needs: every catalogue command is covered, no unknown ids,
all values are tuples of valid requirement tokens, and representative commands match
what their implementations actually require.

Run:  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 \
          engine/bin/python-qgis.bat tests/test_command_needs.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir(r"C:\Windows\Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "app", "plugins"))

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni import command_needs, commands  # noqa: E402

ALLOWED = frozenset({"layer", "vector", "raster", "selection", "editing", "saved_project", "layers_any"})

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


catalog_ids = set(commands.CATALOG.keys())
needs_ids = set(command_needs.NEEDS.keys())

missing = sorted(catalog_ids - needs_ids)
extra = sorted(needs_ids - catalog_ids)

check(not missing, f"every command in CATALOG has an entry in NEEDS ({len(catalog_ids)} commands; missing={missing[:10]})")
check(not extra, f"every id in NEEDS exists in CATALOG (extra={extra[:10]})")
check(command_needs.VALID_NEEDS == ALLOWED, f"VALID_NEEDS matches the seven specified tokens ({sorted(command_needs.VALID_NEEDS)})")

bad_types = []
bad_tokens = []
dup_tokens = []
for cid, reqs in command_needs.NEEDS.items():
    if not isinstance(reqs, tuple):
        bad_types.append(f"{cid}: {type(reqs).__name__}")
        continue
    if len(set(reqs)) != len(reqs):
        dup_tokens.append(f"{cid}: {reqs}")
    for tok in reqs:
        if not isinstance(tok, str) or tok not in ALLOWED:
            bad_tokens.append(f"{cid}: {tok!r}")

check(not bad_types, f"every NEEDS value is a tuple (bad={bad_types[:5]})")
check(not bad_tokens, f"every requirement token is in VALID_NEEDS (bad={bad_tokens[:5]})")
check(not dup_tokens, f"no duplicate tokens within any entry (dup={dup_tokens[:5]})")

# Spot-check real semantics across all 7 token categories
expected_spot = {
    "new": (),
    "pan": (),
    "measure": (),
    "add_data": (),
    "zoom_layer": ("layer",),
    "export_layer": ("layer",),
    "export_lyrx": ("layer",),
    "select": ("vector",),
    "attribute_table": ("vector",),
    "toggle_edit": ("vector",),
    "buffer": ("vector",),
    "tabular_labels": ("vector",),
    "raster_calc": ("raster",),
    "geoai_digitise": ("raster",),
    "terrain_style": ("raster",),
    "wbt_watershed": ("raster", "vector"),
    "zoom_selection": ("vector", "selection"),
    "copy": ("vector", "selection"),
    "save_edits": ("vector", "editing"),
    "review_save": ("editing",),
    "delete": ("vector", "editing", "selection"),
    "project_folder": ("saved_project",),
    "package": ("saved_project",),
    "lock_project": ("saved_project",),
    "copy_project_path": ("saved_project",),
    "consolidate": ("saved_project", "layers_any"),
    "full_extent": ("layers_any",),
    "export_aprx": ("layers_any",),
}
spot_bad = [f"{k}: got {command_needs.NEEDS.get(k)} expected {v}"
            for k, v in expected_spot.items() if command_needs.NEEDS.get(k) != v]
check(not spot_bad, f"spot checks across all 7 requirement categories match ({len(expected_spot)} checked; bad={spot_bad})")

# Every editing-only or selection-only vector action carries consistent tokens
check(command_needs.needs_for("delete") == ("vector", "editing", "selection")
      and command_needs.needs_for("no_such_cmd") == (),
      "needs_for() returns entry tuple and () for unknown ids")

print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
app.exitQgis()
os._exit(1 if failures else 0)
