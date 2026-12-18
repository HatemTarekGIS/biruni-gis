r"""Capture schema model tests (Phase A): clean_schema, templates, completion vectors, merge, stats, cap_payload.

Run:  engine\bin\python-qgis.bat tests\test_capture_schema.py
"""
import ast
import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication, QgsProject  # noqa: E402

SETTINGS_DIR = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = SETTINGS_DIR
app = QgsApplication([], False)
app.initQgis()

from biruni import i18n  # noqa: E402
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_templates as ct  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


# ---- capture.py is pure Python (no Qt import) -----------------------------------------------------------
cap_src = open(os.path.join(HERE, "..", "app", "plugins", "biruni", "field_photos", "capture.py"), encoding="utf-8").read()
cap_ast = ast.parse(cap_src)
imports = []
for node in ast.walk(cap_ast):
    if isinstance(node, ast.Import):
        imports.extend(a.name for a in node.names)
    elif isinstance(node, ast.ImportFrom):
        imports.append(node.module or "")
check(not any("qgis" in m.lower() or "qt" in m.lower() for m in imports),
      "capture.py imports no Qt or qgis modules: " + str(imports))


# ---- test_clean_schema_rejects --------------------------------------------------------------------------
def test_clean_schema_rejects():
    def rejects(raw, why):
        try:
            cap.clean_schema(raw)
            check(False, f"clean_schema rejects {why}")
        except ValueError:
            check(True, f"clean_schema rejects {why}")

    base = {"id": "test_s", "rev": 1, "title": "Test", "nodes": [{"id": "n1", "label": "N1"}]}
    check(cap.clean_schema(base)["id"] == "test_s", "valid minimal schema accepted")

    # duplicate node ids
    rejects({"id": "test_s", "rev": 1, "title": "Test",
             "nodes": [{"id": "dup", "label": "A"}, {"id": "dup", "label": "B"}]},
            "duplicate node ids at root")
    rejects({"id": "test_s", "rev": 1, "title": "Test",
             "nodes": [{"id": "a", "label": "A", "nodes": [{"id": "a", "label": "A2"}]}]},
            "duplicate node id in child")

    # invalid node id
    rejects({"id": "1bad", "rev": 1, "title": "Test", "nodes": [{"id": "n1", "label": "N1"}]},
            "bad schema id starting with digit")
    rejects({"id": "test_s", "rev": 1, "title": "Test", "nodes": [{"id": "BadUpper", "label": "N1"}]},
            "uppercase node id")

    # depth > 6
    deep = {"id": "d7", "label": "L7"}
    for i in range(6, 0, -1):
        deep = {"id": f"d{i}", "label": f"L{i}", "nodes": [deep]}
    rejects({"id": "test_s", "rev": 1, "title": "Test", "nodes": [deep]}, "depth > 6")

    # min > max in photos and repeat
    rejects({"id": "test_s", "rev": 1, "title": "Test",
             "nodes": [{"id": "n1", "label": "N1", "photos": [5, 2]}]}, "photos min > max")
    rejects({"id": "test_s", "rev": 1, "title": "Test",
             "nodes": [{"id": "n1", "label": "N1", "repeat": {"min": 10, "max": 3}}]}, "repeat min > max")
    rejects({"id": "test_s", "rev": 1, "title": "Test",
             "nodes": [{"id": "n1", "label": "N1", "photos": [0, 51]}]}, "photos max > 50")
    rejects({"id": "test_s", "rev": 1, "title": "Test",
             "nodes": [{"id": "n1", "label": "N1", "repeat": {"min": 0, "max": 201}}]}, "repeat max > 200")

    # > 200 nodes
    many = [{"id": f"n_{i}", "label": f"Node {i}"} for i in range(201)]
    rejects({"id": "test_s", "rev": 1, "title": "Test", "nodes": many}, "more than 200 nodes")

    # > 48 KB
    big_q = [{"label": f"Q{i} " + ("x" * 50), "type": "choice",
              "choices": [f"c{j}_" + ("y" * 40) for j in range(40)]} for i in range(25)]
    big_nodes = [{"id": f"n_{i}", "label": f"Node {i}", "q": big_q} for i in range(15)]
    rejects({"id": "test_s", "rev": 1, "title": "Test", "nodes": big_nodes}, "more than 48 KB")


# ---- test_templates_valid_and_translated ----------------------------------------------------------------
def _walk_template(schema):
    """Yield (node_id, label, questions) for the job header and every node in depth-first order."""
    yield ("__job__", schema["title"], schema.get("job") or [])

    def _visit(nodes):
        for n in nodes:
            yield (n["id"], n["label"], n.get("q") or [])
            yield from _visit(n.get("nodes") or [])

    yield from _visit(schema.get("nodes") or [])


ALL_TEMPLATE_FUNCS = [
    ct.building_template, ct.villa_template, ct.vacant_land_template, ct.shop_template,
    ct.outlet_census_template, ct.asset_audit_template, ct.visit_proof_template, ct.work_order_template,
    ct.utility_inspect_template, ct.street_lights_template, ct.building_violations_template,
]


def _all_templates():
    """Every template function in the module (the shipped list is only two of them, but all must stay valid)."""
    return [f() for f in ALL_TEMPLATE_FUNCS]


def test_templates_valid_and_translated():
    check([t["id"] for t in ct.builtin_templates()] == ["street_lights", "building_violations"],
          "the shipped built-in list is street lights then building violations")
    expected_ids = [
        "building", "villa", "vacant_land", "shop",
        "outlet_census", "asset_audit", "visit_proof", "work_order", "utility_inspect",
        "street_lights", "building_violations",
    ]
    i18n.init("en_US")
    en_tpls = _all_templates()
    check([t["id"] for t in en_tpls] == expected_ids,
          f"all template functions exist in order ({[t['id'] for t in en_tpls]})")
    for t in en_tpls:
        again = cap.clean_schema(t)
        check(again == t, f"clean_schema is idempotent on {t['id']} (en)")
        job_names = {q["name"] for q in t["job"]}
        check({"job_no", "client", "district"}.issubset(job_names),
              f"template {t['id']} job questions include job_no, client, district")

    for code in ("en_US", "ar", "es", "fa", "fr", "pt_BR", "tr"):
        i18n.init(code)
        loc_tpls = _all_templates()
        for en_t, loc_t in zip(en_tpls, loc_tpls):
            tid = loc_t["id"]
            check(cap.clean_schema(loc_t) == loc_t, f"clean_schema is idempotent on {tid} ({code})")
            check(len(loc_t["title"]) < 80, f"template {tid} title under 80 chars ({code})")
            if code != "en_US":
                check(loc_t["title"] != en_t["title"],
                      f"template {tid} title is translated ({code}): {loc_t['title']}")
                if code == "ar":
                    check(any("\u0600" <= c <= "\u06ff" for c in loc_t["title"]),
                          f"template {tid} title has Arabic script: {loc_t['title']}")
            en_walk = list(_walk_template(en_t))
            loc_walk = list(_walk_template(loc_t))
            check(len(en_walk) == len(loc_walk), f"template {tid} structure matches English ({code})")
            seen_ids = set()
            for (en_nid, _en_lbl, en_qs), (nid, lbl, qs) in zip(en_walk, loc_walk):
                if nid != "__job__":
                    check(nid not in seen_ids, f"template {tid} node id {nid} unique ({code})")
                    seen_ids.add(nid)
                    check(len(lbl) < 60, f"template {tid} node {nid} label under 60 chars ({code}): {lbl}")
                q_labels = []
                for eq, lq in zip(en_qs, qs):
                    check(lq["name"].isascii() and lq["name"] not in cap.RESERVED,
                          f"template {tid} q {lq['name']} ASCII and not reserved ({code})")
                    check(len(lq["label"]) < 60,
                          f"template {tid} q {lq['name']} label under 60 chars ({code}): {lq['label']}")
                    q_labels.append(lq["label"])
                    if eq["type"] in ("choice", "multi"):
                        en_ch = eq.get("choices") or []
                        loc_ch = lq.get("choices") or []
                        check(len(loc_ch) == len(en_ch),
                              f"template {tid} q {lq['name']} choice count matches en ({code}): {len(loc_ch)}/{len(en_ch)}")
                        check(all("," not in c and "،" not in c for c in loc_ch),
                              f"template {tid} q {lq['name']} choices have no commas ({code}): {loc_ch}")
                check(len(q_labels) == len(set(q_labels)),
                      f"template {tid} {nid} has no duplicate question labels ({code}): {q_labels}")
    i18n.init("en_US")


# ---- test_missing_vectors -------------------------------------------------------------------------------
def test_missing_vectors():
    vec_path = os.path.join(HERE, "data", "capture_vectors.json")
    data = json.load(open(vec_path, encoding="utf-8"))
    schemas = {k: cap.clean_schema(v) for k, v in data["schemas"].items()}
    check(len(data["vectors"]) >= 5, f"loaded {len(data['vectors'])} completion vectors")
    for v in data["vectors"]:
        s = schemas[v["schema"]]
        st = cap.clean_state(v["state"], s)
        recs = v.get("records") or []
        miss = cap.missing(s, st, recs)
        got_keys = [m["k"] for m in miss]
        st_info = cap.stats(s, st, recs)
        check(got_keys == v["expected_missing_keys"] and st_info["complete"] == v["expected_complete"],
              f"vector {v['name']}: got {got_keys} (expected {v['expected_missing_keys']})")


# ---- test_merge_rev_and_lww -----------------------------------------------------------------------------
def test_merge_rev_and_lww():
    i18n.init("en_US")
    s = ct.building_template()
    # Same device: older rev ignored even if passed second
    s1_new = {"v": 1, "job": "J1111111", "dev": "devA0001", "by": "Ali", "rev": 5, "t": 5000,
              "inst": {"f10001": {"n": "floors", "p": "", "o": 1, "t": 100, "del": 0}},
              "ans": {}, "note": {":entrance": ["New note", 5000]}, "ph": {":front": ["p1"]}, "skip": {}}
    s1_old = {"v": 1, "job": "J1111111", "dev": "devA0001", "by": "Ali", "rev": 3, "t": 9000,
              "inst": {}, "ans": {}, "note": {":entrance": ["Stale rev note", 9000]}, "ph": {}, "skip": {}}
    m1 = cap.merge_states([s1_new, s1_old], s)
    check(m1["rev"] == 5 and m1["note"][":entrance"][0] == "New note" and "f10001" in m1["inst"],
          "per device: highest rev wins, older replayed snapshot is ignored")

    # Across devices: union of instances, later del wins, LWW by timestamp on ans/note/skip, union of ph
    s2 = {"v": 1, "job": "J1111111", "dev": "devB0002", "by": "Sara", "rev": 2, "t": 6000,
          "inst": {
              "f10001": {"n": "floors", "p": "", "o": 1, "t": 100, "del": 6000},
              "f20002": {"n": "floors", "p": "", "o": 2, "t": 200, "del": 0},
              "a20002": {"n": "apts", "p": "f20002", "o": 1, "t": 210, "del": 0},
          },
          "ans": {"a20002:apts": {"apt_no": ["201", 6000], "condition": ["Fair", 6000]}},
          "note": {":entrance": ["Sara newer note", 6000]},
          "ph": {":front": ["p2"]},
          "skip": {":stairs": ["Locked door", 6000]}}
    s1_ans = dict(s1_new, rev=6, t=5500,
                  ans={"a20002:apts": {"apt_no": ["201-old", 5500], "condition": ["Good", 7000]}})
    m2 = cap.merge_states([s1_ans, s2], s)
    check(m2["inst"]["f10001"]["del"] == 6000 and m2["inst"]["f20002"]["del"] == 0,
          "across devices: inst union by iid and later del wins")
    check(m2["ans"]["a20002:apts"]["apt_no"][0] == "201"
          and m2["ans"]["a20002:apts"]["condition"][0] == "Good",
          "across devices: answers are last-writer-wins per question by t")
    check(m2["note"][":entrance"][0] == "Sara newer note", "across devices: notes are LWW by t")
    check(m2["ph"][":front"] == ["p1", "p2"], "across devices: photo ids are a union")


# ---- test_stats_building --------------------------------------------------------------------------------
def test_stats_building():
    i18n.init("en_US")
    s = ct.building_template()
    state = {
        "v": 1, "job": "J2222222", "dev": "devA0001", "rev": 10, "t": 10000,
        "inst": {
            "fl0001": {"n": "floors", "p": "", "o": 1, "t": 100, "del": 0},
            "ap0001": {"n": "apts", "p": "fl0001", "o": 1, "t": 110, "del": 0},
            "ap0002": {"n": "apts", "p": "fl0001", "o": 2, "t": 120, "del": 0},
            "rm0001": {"n": "rooms", "p": "ap0001", "o": 1, "t": 130, "del": 0},
            "rm0002": {"n": "rooms", "p": "ap0001", "o": 2, "t": 140, "del": 0},
        },
        "ans": {
            "fl0001:floors": {"floor_name": ["Ground", 100]},
            "ap0001:apts": {"apt_no": ["1", 110], "use": ["Residential", 110],
                            "condition": ["Good", 110], "rooms_count": [4, 110]},
            "ap0002:apts": {"apt_no": ["2", 120], "use": ["Commercial", 120],
                            "condition": ["Good", 120], "rooms_count": [3, 120]},
            "rm0001:rooms": {"room_type": ["Kitchen", 130]},
            "rm0002:rooms": {"room_type": ["Bedroom", 140]},
        },
        "note": {},
        "ph": {
            ":front": ["pf1"], ":right": ["pr1"], ":left": ["pl1"], ":back": ["pb1"],
            ":entrance": ["pe1"], ":stairs": ["ps1"],
            "rm0001:rooms": ["r1p1", "r1p2"],
            "rm0002:rooms": ["r2p1", "r2p2"],
        },
        "skip": {
            "ap0002:apts": ["Tenant absent", 200],
        },
    }
    recs = [{"id": "extra1", "cap": {"j": "J2222222", "k": "*", "pl": "*", "ch": []}}]
    st = cap.stats(s, state, recs)
    check(st["complete"] is True and st["missing"] == [], "building job with one complete apt and one skipped apt is complete")
    check(st["instances"] == {"floors": 1, "apts": 2, "rooms": 2},
          f"instance counts: {st['instances']}")
    check(st["choices"].get("apts.condition") == {"Good": 2}
          and st["choices"].get("apts.use") == {"Residential": 1, "Commercial": 1}
          and st["choices"].get("rooms.room_type") == {"Kitchen": 1, "Bedroom": 1},
          f"choice tallies: {st['choices']}")
    check(st["sums"].get("apts.rooms_count") == 7, f"integer sum rooms_count = 7 ({st['sums']})")
    check(st["section_photos"].get("Facades") == 4 and st["section_photos"].get("Floor") == 4
          and st["extra_photos"] == 1,
          f"photos per section & extra: {st['section_photos']}, extra={st['extra_photos']}")
    check(len(st["skipped"]) == 1 and st["skipped"][0]["reason"] == "Tenant absent",
          "skipped items list carries reason")
    pl = cap.path_label(s, state, "rm0001:rooms", [["floors", "fl0001", 1], ["apts", "ap0001", 1], ["rooms", "rm0001", 1]])
    check(pl == "Ground › 1 › Kitchen", f"path_label uses title answers: {pl}")


# ---- test_cap_payload_limit -----------------------------------------------------------------------------
def test_cap_payload_limit():
    i18n.init("en_US")
    s = ct.building_template()
    check(cap.cap_payload([]) is None, "no jobs -> cap_payload is None")
    j1 = cap.new_job(s, {"job_no": "B-100", "client": "ACME"}, loc=[46.675, 24.713])
    p = cap.cap_payload([j1])
    check(p is not None and "building@1" in p["schemas"] and len(p["jobs"]) == 1
          and p["jobs"][0]["title"] == "B-100",
          "cap_payload bundles open job and its schema")
    closed_j = dict(j1, st="closed")
    check(cap.cap_payload([closed_j]) is None, "closed jobs are not sent in cap_payload")
    try:
        cap.cap_payload([j1], limit=100)
        check(False, "cap_payload enforces byte limit")
    except ValueError:
        check(True, "cap_payload enforces byte limit")


test_clean_schema_rejects()
test_templates_valid_and_translated()
test_missing_vectors()
test_merge_rev_and_lww()
test_stats_building()
test_cap_payload_limit()


# =====================================================================================================================
# Part 2: the record schema of a phone photo: camera direction (hd, az_*) and picture quality (pq, pq_r, pq_s).
# Written for the field-four build. Package P0 (seams and schema) delivers the hooks, the columns and the call
# structure of clean_meta; the cleaners themselves are stubs that return None until P2 (heading) and P3 (quality)
# fill them. What P0 can assert is asserted below. The bound checks that belong to P2 and P3 are written out in full
# in the two CONTRACT sections, and run once the owner sets the READY flag to True in the same commit as the cleaner.
# =====================================================================================================================
import base64  # noqa: E402
import hashlib  # noqa: E402
import math  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402

from biruni.field_photos import bridge, dock, heading, photo_quality, server  # noqa: E402

P2_HEADING_READY = True    # heading.clean_hd / heading.fields are in (P2)
P3_QUALITY_READY = True    # photo_quality.clean_pq is in (P3)

NEW_COLUMNS = ("az_mag", "az_decl", "az_true", "az_method", "az_tilt", "az_acc", "az_lag", "pq", "pq_sharp")
BASE_META = {"id": "schema-p0-0001", "lat": 30.0444, "lon": 31.2357, "alt": 12.5, "t": 1_800_000_000_000}


def skipped(owner, what):
    print(f"SKIP ({owner} owns it) {what}")


# ---- P0: the columns exist in the layer schema and in both reserved sets -------------------------------------------
def test_columns_and_reserved():
    names = [n for n, _t in dock.FIELDS]
    check(len(names) == len(set(names)), "dock.FIELDS has no duplicate column")
    for col in NEW_COLUMNS:
        check(col in names, f"dock.FIELDS has the column {col}")
        check(col in server.RESERVED, f"server.RESERVED holds {col}, so a question never takes the name")
        check(col in cap.RESERVED, f"capture.RESERVED holds {col}, so a template question never takes the name")
    check(set(server.RESERVED) == set(cap.RESERVED), "server.RESERVED and capture.RESERVED are the same set")
    check(set(names) - {"geom"} <= set(server.RESERVED) | {"fid"}, "every layer column is reserved against questions")
    check(server.column_name("pq", set()) != "pq" and server.column_name("az_true", set()) != "az_true",
          "a question labelled like a new column gets another name")
    check(dock.ARROW_EXPR == 'coalesce("az_true", "compass", "heading")',
          f"the arrow angle prefers the true camera direction ({dock.ARROW_EXPR})")


# ---- P0: clean_meta calls the cleaners with their final signatures and keeps nothing it was not told to -------------
def test_clean_meta_structure():
    # the stubs: nothing comes of a hostile or unknown record, and the photo is kept
    bare = server.clean_meta(dict(BASE_META))
    check(not any(k in bare for k in ("hd", "pq", "pq_r", "pq_s", *heading.AZ_KEYS)),
          "a photo without hd and pq carries none of their fields")
    hostile = server.clean_meta(dict(BASE_META, hd={"v": 9, "m": float("nan")}, pq="blur"))
    check(not any(k in hostile for k in ("hd", "pq", "pq_r", "pq_s", *heading.AZ_KEYS)) and hostile["id"] == BASE_META["id"],
          "a hostile hd and pq are dropped and the photo is still kept")

    calls = {}
    real = (heading.clean_hd, heading.fields, photo_quality.clean_pq)
    good_hd = {"v": 1, "m": 100.0}
    try:
        def fake_hd(v):
            calls["hd"] = v
            return dict(good_hd) if isinstance(v, dict) and v.get("v") == 1 else None

        def fake_fields(hd, lat, lon, alt, t_ms):
            calls["fields"] = (hd, lat, lon, alt, t_ms)
            return {"az_mag": 100.0, "az_true": 104.5, "az_method": "camera", "stray": 1, "az_decl": None}

        def fake_pq(v):
            calls["pq"] = v
            return {"v": 1, "r": "blur", "s": 0.031} if isinstance(v, dict) and v.get("v") == 1 else None

        heading.clean_hd, heading.fields, photo_quality.clean_pq = fake_hd, fake_fields, fake_pq
        rec = server.clean_meta(dict(BASE_META, hd={"v": 1, "m": 100.0}, pq={"v": 1, "r": "blur", "s": 0.031}))
        check(calls.get("hd") == {"v": 1, "m": 100.0} and calls.get("pq") == {"v": 1, "r": "blur", "s": 0.031},
              "clean_meta hands the raw hd and pq values to their cleaners")
        fh = calls.get("fields")
        check(fh is not None and fh[0] == good_hd and fh[1] == BASE_META["lat"] and fh[2] == BASE_META["lon"]
              and fh[3] == BASE_META["alt"] and abs(fh[4] - BASE_META["t"]) < 1,
              f"heading.fields gets (hd, lat, lon, alt, time in ms) ({fh})")
        check(rec.get("hd") == good_hd and rec.get("az_mag") == 100.0 and rec.get("az_true") == 104.5
              and rec.get("az_method") == "camera",
              "the checked hd and its az_* fields reach the record")
        check("stray" not in rec and "az_decl" not in rec,
              "only the az_* names of heading.AZ_KEYS with a value are taken from heading.fields")
        check(rec.get("pq") == {"v": 1, "r": "blur", "s": 0.031} and rec.get("pq_r") == "blur" and rec.get("pq_s") == 0.031,
              "the checked pq reaches the record with pq_r and pq_s")

        # a cleaner that returns None drops the record whole, and fields is not asked
        calls.clear()
        rec = server.clean_meta(dict(BASE_META, hd={"v": 2}, pq={"v": 2}))
        check(not any(k in rec for k in ("hd", "pq", "pq_r", "pq_s", *heading.AZ_KEYS)) and "fields" not in calls,
              "when a cleaner says None, hd / pq and everything derived from them are dropped")

        # a cleaner that fails on hostile input must cost no photo
        def boom(*_a):
            raise ValueError("boom")

        heading.clean_hd, photo_quality.clean_pq = boom, boom
        rec = server.clean_meta(dict(BASE_META, hd={"v": 1}, pq={"v": 1}))
        check(rec["id"] == BASE_META["id"] and "hd" not in rec and "pq" not in rec,
              "a cleaner that raises ValueError drops its record and the photo is kept")
        heading.clean_hd, heading.fields = fake_hd, boom
        rec = server.clean_meta(dict(BASE_META, hd={"v": 1}))
        check(rec["id"] == BASE_META["id"] and rec.get("hd") == good_hd and "az_true" not in rec,
              "heading.fields raising ValueError leaves hd without az_* fields and keeps the photo")
    finally:
        heading.clean_hd, heading.fields, photo_quality.clean_pq = real


# ---- P0: the layer takes the new columns from a record --------------------------------------------------------------
def test_layer_columns():
    folder = tempfile.mkdtemp(prefix="biruni_schema_layer_")
    try:
        lyr = dock.open_layer(folder, add=False)
        check(all(lyr.fields().indexOf(c) >= 0 for c in NEW_COLUMNS), "a new photo layer has every new column")
        photo = os.path.join(folder, "a.jpg")
        rec = dict(server.clean_meta(dict(BASE_META)), photo=photo,
                   az_mag=100.0, az_decl=4.5, az_true=104.5, az_method="camera", az_tilt=12, az_acc=15.0, az_lag=2,
                   pq_r="blur", pq_s=0.031)
        added = dock.add_records(lyr, [rec, dict(server.clean_meta(dict(BASE_META, id="schema-p0-0002")), photo=photo)])
        check(len(added) == 2, "add_records writes both records")
        got = {f["photo_id"]: f for f in lyr.getFeatures()}
        f1, f2 = got["schema-p0-0001"], got["schema-p0-0002"]
        check(f1["az_true"] == 104.5 and f1["az_mag"] == 100.0 and f1["az_decl"] == 4.5 and f1["az_method"] == "camera"
              and f1["az_tilt"] == 12 and f1["az_acc"] == 15.0 and f1["az_lag"] == 2
              and f1["pq"] == "blur" and f1["pq_sharp"] == 0.031,
              "a record's az_* and pq fields land in the layer columns")
        check(all(f2[c] is None or str(f2[c]) == "NULL" for c in NEW_COLUMNS),
              "a record without them leaves the new columns empty")
        arrow = lyr.renderer().symbol().symbolLayer(0)
        expr = arrow.dataDefinedProperties().property(arrow.Property.Angle).expressionString()
        check(expr == dock.ARROW_EXPR, f"the layer's arrow uses the new angle expression ({expr})")
    finally:
        QgsProject.instance().removeAllMapLayers()
        shutil.rmtree(folder, ignore_errors=True)


# ---- P0: the composed pages still parse ---------------------------------------------------------------------------
def test_pages_parse():
    node = shutil.which("node") or next((p for p in (r"C:\Program Files\nodejs\node.exe",) if os.path.isfile(p)), None)
    if not node:
        skipped("the machine", "node is not installed, the page syntax check")
        return
    csp_html = bridge.with_csp(bridge.phone_page(server.all_phone_texts()))
    pages = (("LAN page", server.PAGE), ("bridge page", csp_html))
    tmp = tempfile.mkdtemp(prefix="biruni_schema_js_")
    try:
        for label, html in pages:
            body = html.split("<script>", 1)[1].split("</script>", 1)[0]
            path = os.path.join(tmp, label.replace(" ", "_") + ".js")
            with open(path, "w", encoding="utf-8") as f:
                f.write(body)
            r = subprocess.run([node, "--check", path], capture_output=True, text=True)
            check(r.returncode == 0, f"the {label} script passes node --check {r.stderr[:160]}")
            check(html.count("<script>") == 1 and html.count("<style>") == 1, f"the {label} keeps one script and one style")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # the CSP names the hash of the page as it is now: a changed page with an old hash would not run on a phone
    body = csp_html.split("<script>", 1)[1].split("</script>", 1)[0]
    h = "'sha256-" + base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode("ascii") + "'"
    check(f"script-src {h}" in csp_html, "the bridge page's CSP carries the hash of its changed script")


# ---- P2 CONTRACT: hd (the camera direction record) and heading.fields. P2 (heading) extends this. ------------------
HD_OK = {"v": 1, "m": 123.4, "k": "c", "src": "a", "e": -10.5, "sp": 3.2, "ac": 12.0, "n": 10, "lag": 2}
HD_BAD = (   # each of these makes the whole record invalid
    ("v", 2), ("v", True), ("m", 360.1), ("m", -0.1), ("m", float("nan")), ("m", float("inf")), ("m", "12"),
    ("k", "x"), ("src", "z"), ("e", 90.5), ("e", -90.5), ("sp", 180.5), ("sp", -1), ("ac", 4.9), ("ac", 90.5),
    ("ia", 180.5), ("n", 0), ("n", 33), ("n", 1.5), ("lag", 3601), ("lag", -1),
)


def test_hd_contract():
    if not P2_HEADING_READY:
        skipped("P2", "hd bounds, unknown keys and heading.fields: see test_hd_contract (set P2_HEADING_READY)")
        return
    check(heading.clean_hd(dict(HD_OK)) == HD_OK, "clean_hd keeps a valid hd as it is")
    check(heading.clean_hd(dict(HD_OK, zz=1)) == HD_OK, "clean_hd drops a key it does not know")
    for key, bad in HD_BAD:
        check(heading.clean_hd(dict(HD_OK, **{key: bad})) is None, f"clean_hd drops the whole hd for {key}={bad!r}")
    check(heading.clean_hd(None) is None and heading.clean_hd([]) is None and heading.clean_hd("x") is None,
          "clean_hd of a value that is no dict is None")
    check(heading.clean_hd(dict(HD_OK, lag=None)) in (HD_OK, {k: v for k, v in HD_OK.items() if k != "lag"}),
          "lag is optional")
    f = heading.fields(heading.clean_hd(dict(HD_OK)), 30.0, 31.0, 10.0, 1_800_000_000_000)
    check(isinstance(f, dict) and set(f) <= set(heading.AZ_KEYS), "heading.fields returns only names of AZ_KEYS")
    if isinstance(f, dict) and f.get("az_true") is not None:
        check(abs((f["az_true"] - (f["az_mag"] + f["az_decl"]) + 180) % 360 - 180) < 0.11,
              "az_true is az_mag plus the declination, wrapped to 0-360")
        # three methods: c the camera axis, u the picture's upper edge, t the phone's top edge (coordinator change 1218)
        check(0 <= f["az_true"] < 360 and f["az_method"] in ("camera", "edge", "top"), "az_true and az_method are in range")
    for k, word in (("c", "camera"), ("u", "edge"), ("t", "top")):
        check(heading.clean_hd(dict(HD_OK, k=k)) is not None
              and heading.fields(heading.clean_hd(dict(HD_OK, k=k)), 30.0, 31.0, 10.0, 1_800_000_000_000).get("az_method") == word,
              f"method {k} is kept and gives az_method {word}")
    check(heading.fields(None, 30.0, 31.0, 10.0, 1_800_000_000_000) == {}, "fields of nothing is an empty dict")


# ---- P3 CONTRACT: pq (the picture-quality record). P3 (quality) extends this. --------------------------------------
PQ_OK = {"v": 1, "r": "blur", "s": 0.031, "d": 0.2, "m": 100.0, "p": 150.0, "c": 0.01, "T": 0.05, "cal": 0, "re": 0}
PQ_BAD = (
    ("v", 2), ("r", "zzz"), ("r", 5), ("s", 20.5), ("s", -0.1), ("s", float("nan")), ("d", 1.5), ("d", -0.1),
    ("m", 255.5), ("p", -1), ("c", 1.5), ("T", 0.019), ("T", 0.151), ("cal", 2), ("re", 10), ("re", -1),
)


def test_pq_contract():
    if not P3_QUALITY_READY:
        skipped("P3", "pq bounds and unknown keys: see test_pq_contract (set P3_QUALITY_READY)")
        return
    check(photo_quality.clean_pq(dict(PQ_OK)) == PQ_OK, "clean_pq keeps a valid pq as it is")
    check(photo_quality.clean_pq(dict(PQ_OK, zz=1)) == PQ_OK, "clean_pq drops a key it does not know")
    for key, bad in PQ_BAD:
        check(photo_quality.clean_pq(dict(PQ_OK, **{key: bad})) is None, f"clean_pq drops the whole pq for {key}={bad!r}")
    check(photo_quality.clean_pq(None) is None and photo_quality.clean_pq("x") is None, "clean_pq of no dict is None")
    for code in ("ok", "soft", "blur", "dark", "bright", "flat", "cov"):
        check(photo_quality.clean_pq(dict(PQ_OK, r=code)) is not None, f"clean_pq accepts the verdict {code}")
        check(bool(photo_quality.label(code, lambda s: s)), f"photo_quality.label has words for {code}")
    check(photo_quality.label("nope", lambda s: s) == "", "label of an unknown code is empty")
    check(photo_quality.clean_pq(dict(PQ_OK, a="k"))["a"] == "k" and photo_quality.clean_pq(dict(PQ_OK, a="x")) is None,
          "a is kept only as k; any other value drops the whole record")
    for key, bad in (("s", True), ("s", "0.1"), ("d", float("inf")), ("cal", 0.5), ("re", 1.5), ("v", True), ("T", None)):
        check(photo_quality.clean_pq(dict(PQ_OK, **{key: bad})) is None, f"clean_pq drops the whole pq for {key}={bad!r}")
    rec = server.clean_meta(dict(BASE_META, pq=dict(PQ_OK)))
    check(rec.get("pq_r") == "blur" and rec.get("pq_s") == 0.031, "a valid pq gives pq_r and pq_s in the record")


# ---- P2 / P3: office outputs (archive, xlsx, report) and the end-to-end page tests live in their own test files ----
# test_phone_heading.py, test_geomag.py (P2), test_phone_quality.py (P3), test_capture_outputs.py (P4).

test_columns_and_reserved()
test_clean_meta_structure()
test_layer_columns()
test_pages_parse()
test_hd_contract()
test_pq_contract()

print("ALL PASS" if not failures else f"{len(failures)} FAILED")
app.exitQgis()
sys.exit(1 if failures else 0)
