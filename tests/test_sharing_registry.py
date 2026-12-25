r"""sharing_ui.registry: every old sharing command keeps a door; the tables agree with the catalogue (R5 WP0).

Run:  engine\bin\python-qgis.bat tests\test_sharing_registry.py
"""
from sharing_testlib import check, finish

from biruni.commands import CATALOG
from biruni.sharing_ui import registry
from biruni.sharing_ui.model import DOORS, Purpose, Way

# plan section 1, written out: tables 1.1 (18) and 1.2 (36)
OLD = """phone_hub phone_gps field_photos vehicles qfield_send qfield_back publish_map live_share web_map dashboard
team_room team_pigeon team_vault review_send sales_map map_service diwan package
dashboard_builder dashboard_seal_check map_service_check portal portal_viewer scrub_file light_send light_receive
team_compute team_compute_share review_draw review_mine review_results review_back sales_back publish_site export_kmz
portfolio basemap_pack site_preview indoor_send indoor_codes live_qr export_layers export_track parcel_bundle
copies_compare copies_certificate copies_package copies_apply copies_share_hidden copies_mark copies_private_match
delivery_check seal_files package_health""".split()

check(len(OLD) == 54 == len(set(OLD)), f"{len(OLD)} old entries")
missing = [c for c in OLD if c not in CATALOG]
check(not missing, f"each is in the catalogue {missing}")
for cid in OLD:
    doors = [d for d in DOORS if cid in registry.commands(d)]
    if len(doors) != (2 if cid == "review_send" else 1):
        check(False, f"{cid} is behind {doors}")
check(set(OLD) == {c for d in DOORS for c in registry.commands(d)}, "the doors hold these and nothing else")
check(registry.check() == [], f"registry.check() is clean {registry.check()}")
for door in DOORS:
    ps = registry.purposes(door)
    check(ps and all(isinstance(p, Purpose) and p.title and p.hint and p.door == door for p in ps),
          f"door {door}: {len(ps)} purposes")
    main = {registry.way(w).old_cid for p in ps if not p.advanced for w in p.ways}
    advanced = set(registry.advanced_commands(door))
    special = {registry.way(w).old_cid for p in ps if p.advanced for w in p.ways}
    lost = set(registry.commands(door)) - main - advanced - special
    check(not lost and not (main & advanced), f"door {door}: every command is a purpose or under Advanced {lost or ''}")
for wid in registry.way_ids():
    w = registry.way(wid)
    ok = isinstance(w, Way) and w.title and w.sentence and w.stays and len(w.steps) <= 3
    if not ok:
        check(False, f"way {wid} is incomplete")
check(registry.way("package_zip").all_columns and not registry.way("qfield").all_columns,
      "ZIP copies every column; QField leaves the marked ones out")
# a broken table is seen
saved = registry._WAYS["qfield"]
registry._WAYS["qfield"] = (("nothing",), "no_such", "file", {})
bad = registry.check()
registry._WAYS["qfield"] = saved
check(any("no_such" in b for b in bad) and any("nothing" in b for b in bad), "check() sees a wrong table")
finish()
