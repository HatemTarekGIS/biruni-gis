"""From a dashboard to a file (dashboard/pub_build.py): what leaves and what never does. The totals-only file is read back
and searched: no row, no exact point, no group of fewer than 5 features, no personal value. Personal columns stay out
unless the user ticks them; widgets that read one are left out with the reason; the list of what leaves is true.

Run:  engine\\bin\\python-qgis.bat tests\\test_pubdash_build.py
"""
import gzip
import json
import os
import re
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
import pubdash_lib as lib  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


from qgis.core import QgsApplication, QgsProject  # noqa: E402
from qgis.PyQt.QtCore import QSettings  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = root = tempfile.mkdtemp(prefix="pubdash_build_")
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, root)
app = QgsApplication([], True)
app.initQgis()
app.setOrganizationName("BiruniTest")
app.setApplicationName("pubdashbuild")

from biruni.dashboard import model, pub_build, pub_pack  # noqa: E402
from biruni.secure import crypto  # noqa: E402

prj = QgsProject.instance()
zones, parcels = lib.make_layers(prj)
D = lib.make_dashboard(model, zones, parcels)
D["widgets"].append(lib.W("feed", "feed", source=None))
D["widgets"].append(lib.W("choro", "choropleth", measure={"op": "count"}, group={"zones": zones.id(), "label": "name"}))
D["widgets"].append(lib.W("who", "bar", measure={"op": "count"}, group={"field": "owner_name"}))
D["widgets"].append(lib.W("phones", "table", measure={"op": "count"}, group={"field": "phone"}))
check(not model.validate(D), "the test dashboard is valid")
KEY, SEED = bytes(range(32)), b"\x07" * 32
PUB = crypto.public_key(SEED).hex()


def make(**k):
    t = time.time()
    r = pub_build.build(D, KEY, SEED, "d_build", k.pop("rev", 1), project=prj, **k)
    r["secs"] = time.time() - t
    index, parts = pub_pack.unpack_dashboard(r["data"], KEY, PUB[:32], k.get("password", ""))
    r["index"] = index
    r["dash"] = json.loads(gzip.decompress(parts["dash.json.gz"]))
    r["xf"] = json.loads(gzip.decompress(parts["xf.json.gz"]))
    r["text"] = json.dumps(r["dash"], ensure_ascii=False) + json.dumps(r["xf"], ensure_ascii=False)
    return r


def lists(x, out):
    if isinstance(x, dict):
        for v in x.values():
            lists(v, out)
    elif isinstance(x, list):
        out.append(len(x))
        for v in x:
            lists(v, out)
    return out


def shown(r):
    return {w["id"] for w in r["dash"]["def"]["widgets"]}


# ---- what looks personal ----
check(pub_build.hidden_fields(D, prj) == ["owner_name", "phone"], "the owner and the phone are personal: left out by default")
cols = {c["name"]: c for s in pub_build.source_fields(D, prj) for c in s["fields"]}
check(cols["owner_name"]["personal"] and not cols["owner_name"]["allowed"] and cols["status"]["allowed"] and not cols["status"]["personal"],
      "the list of columns says which are personal and which may leave")
check(pub_build.hidden_fields(D, prj, include=("owner_name",)) == ["phone"], "a column the user ticks is no longer hidden")

# ---- rows ----
R = make(by="Test office", title="Survey")
check(R["mode"] == "rows" and R["k"] == 0 and not R["warnings"], "the rows file, no warnings")
check("SECRET" not in R["text"] and not re.search(r"\b05\d{8}\b", R["text"]) and "owner_name" not in R["text"] and "phone" not in R["text"],
      "no owner, no phone: not as a value and not as a column")
check({"who", "phones", "feed", "choro"} & shown(R) == {"choro"} or "choro" not in shown(R), "widgets that read a personal column or a feed are not in the file")
why = {x["id"]: x["why"] for x in R["listing"]["left_out"]}
check(why.get("who") == "personal" and why.get("phones") == "personal" and why.get("feed") == "feed", f"each widget left out has its reason {why}")
tbl = next(w for w in R["dash"]["def"]["widgets"] if w["id"] == "table")
check([c["key"] for c in R["dash"]["plan"]["table"]["cols"]] == ["district", "status", "area"] and "owner_name" not in json.dumps(tbl), "a table loses only its personal column")
check(R["index"]["title"] == "Survey" and R["index"]["by"] == "Test office" and R["index"]["pub"] == PUB, "the title and who published it are in the signed index")
src = R["xf"]["src"]["s1"]
check(src["n"] == 400 and sorted(src["dims"]) and all(len(d["c"]) == 400 for d in src["dims"].values()), "the rows file has one value per feature, for the columns that widgets read")
mp = R["dash"]["init"]["map"]
feats = mp["geojson"]["features"]
check(len(feats) == 400 and all(set(f["properties"]) <= {"id", "status"} for f in feats), "the map's features carry the columns the map shows, no personal one")
lst = R["listing"]
sent = {c["name"] for s in lst["sources"] for c in s["columns"] if c["sent"]}
left = {c["name"] for s in lst["sources"] for c in s["columns"] if c["left"]}
check({"district", "status", "area", "day", "crew"} <= sent and left == {"owner_name", "phone"} and lst["rows"] == 400, f"the plain list: sent {sorted(sent)}, left {sorted(left)}")

# ---- rows, with the personal column ticked ----
R2 = make(include=("owner_name",))
check("SECRET-OWNER-7" in R2["text"] and "who" in shown(R2) and "phone" not in R2["text"], "a ticked column is sent, the one not ticked is not")
tbl2 = next(w for w in R2["dash"]["def"]["widgets"] if w["id"] == "table")
check("owner_name" in [c["key"] for c in R2["dash"]["plan"]["table"]["cols"]], "and the table shows it")

# ---- totals only ----
T = make(totals_only=True)
x = T["xf"]
check(T["mode"] == "totals" and x["k"] == 5 and "src" not in x and x["mode"] == "totals", "totals only: no table of rows at all")
check(max(lists(x, [])) < 200 and max(lists(T["dash"]["init"], [])) < 200, "no list is as long as the 400 features: nothing is one row per feature")
check("SECRET" not in T["text"] and not re.search(r"\b05\d{8}\b", T["text"]) and lib.RARE not in T["text"],
      "no personal value, and the district of 3 parcels is not named")
small = [(wid, i, w) for wid, c in x["cubes"].items() for i, w in enumerate(c["w"]) if w < 5]
check(not small and x["cubes"], f"every cell of every cube holds at least 5 features ({sum(len(c['w']) for c in x['cubes'].values())} cells)")
bad = []
ends = {wid for wid, c in x["cubes"].items() for n in c["nums"].values() if any(v is not None for v in n["lo"] + n["hi"])}
uses = {w["id"] for w in D["widgets"] if any(o in json.dumps(w.get("measure") or {}) for o in ('"min"', '"max"'))}
check(ends <= uses, f"the least and greatest values are only in widgets that show them {sorted(ends)}")
for wid, c in x["cubes"].items():           # every label of a group is backed by cells that add up to 5 or more
    for name, dim in c["dims"].items():
        tot = {}
        for i, code in enumerate(dim["c"]):
            if code >= 0:
                tot[code] = tot.get(code, 0) + c["w"][i]
        bad += [(wid, name, dim["d"][code]) for code, n in tot.items() if n < 5]
check(not bad, "every group's total is at least 5")
geoms = json.dumps(T["dash"]["init"])
check('"Point"' not in geoms and '"MultiPoint"' not in geoms and "Polygon" in geoms, "the map is squares, no exact point")
sq = [f for L in T["dash"]["init"]["map"]["layers"] for f in L["geojson"]["features"]]
check(sq and all(f["properties"]["n"] >= 5 for f in sq), f"every square holds at least 5 features ({len(sq)} squares)")
why = {x["id"]: x["why"] for x in T["listing"]["left_out"]}
check(why.get("table") == "totals" and why.get("choro") == "totals" and why.get("who") == "personal", f"tables of rows and shaded zones are left out of a totals-only file {why}")
check(T["warnings"] and T["listing"]["ignored"] and T["index"]["mode"] == "totals", "it says that small groups were merged, and which charts ignore a filter")
for r in (T, R):
    check(r["size"] < 40_000, f"the file is small: {r['size']:,} bytes in {r['secs']:.2f} s ({r['mode']})")

# ---- the same dashboard twice: another file each time, same numbers ----
a, b = make(rev=1), make(rev=2)
check(a["data"] != b["data"] and a["xf"] == b["xf"], "two files of one dashboard differ (new nonces) but hold the same numbers")

# ---- password and expiry go into the file ----
P = make(password="open sesame", exp=int(time.time()) + 86400)
check(pub_pack.needs_password(P["data"]) and P["index"]["exp"] and "SECRET" not in P["text"], "a password and an expiry are in the file")

# ---- a source that is too big, and speed ----
big = lib.make_layers(prj, n=20000, seed=5)[1]
D2 = lib.make_dashboard(model, zones, big)
t = time.time()
r = pub_build.build(D2, KEY, SEED, "d_big", 1, project=prj)
print(f"  20,000 features, rows file: {r['size']:,} bytes in {time.time() - t:.2f} s", flush=True)
check(r["size"] < 2_000_000 and time.time() - t < 20, "20,000 features: a few hundred kilobytes, a few seconds")
t = time.time()
r = pub_build.build(D2, KEY, SEED, "d_big", 1, project=prj, totals_only=True)
print(f"  20,000 features, totals only: {r['size']:,} bytes in {time.time() - t:.2f} s", flush=True)
old = pub_build.MAX_ROWS
pub_build.MAX_ROWS = 100
try:
    pub_build.build(D2, KEY, SEED, "d_big", 1, project=prj)
    check(False, "a source over the limit is refused")
except pub_build.BuildError as e:
    check("too many" in str(e), "a source over the limit is refused with the reason")
pub_build.MAX_ROWS = old
try:
    pub_build.build(dict(D, widgets=[]), KEY, SEED, "d_x", 1, project=prj)
    check(False, "a dashboard with no widgets is refused")
except pub_build.BuildError:
    check(True, "a dashboard with no widgets is refused")
print("\nFAILED: " + "; ".join(failures) if failures else "\nALL PASSED", flush=True)
os._exit(1 if failures else 0)
