r"""Check the offline atlas against the running plugin and source tree.

Run: engine\bin\python-qgis.bat tests\test_mindmap.py
"""
import ast
from collections import Counter
from fnmatch import fnmatchcase
import inspect
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from types import SimpleNamespace

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app/plugins"), str(ROOT / "scripts/dev")]
import mindmap as mm
from qgis.core import QgsApplication

config = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = config.name
app = QgsApplication([], True)
app.initQgis()
from biruni import workbench
from biruni.algorithms import algorithm_classes
from biruni.commands import CATALOG
from biruni.plugin import BiruniPlugin

failures = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        failures.append(msg)


class Rec:
    def __init__(self):
        self.items = []
        self.pages = {}

    def clear_page(self, key):
        assert key == "plugins"

    def refresh_theme(self):
        pass

    def custom(self, widget):
        assert not widget.isVisible()

    def add_tab(self, key, title):
        self.pages[key] = key
        return key

    def group(self, tab, name):
        self.key = tab + "/" + name
        return self

    def large(self, cid):
        self.items.append((self.key, cid, "L"))

    def smalls(self, *ids):
        self.items.extend((self.key, cid, "S") for cid in ids)


def runtime(d):
    features = d["features"]
    commands = [f for f in features if f.get("command")]
    check(Counter(f["id"] for f in commands) == Counter(CATALOG.keys()), "catalogue exactly once")
    check(all(CATALOG[f["id"]].label == f["raw"] and CATALOG[f["id"]].icon == f["icon"]
              for f in commands), "labels and icons")
    rec = Rec()
    BiruniPlugin.build_ribbon(SimpleNamespace(build_plugins_tab=lambda r=None: None), rec)
    BiruniPlugin.build_plugins_tab(SimpleNamespace(mw=SimpleNamespace(findChildren=lambda cls: [])), rec)
    places = {(p["group"], f["id"]): p for f in features for p in f["places"] if p["via"] == "ribbon"}
    layout = [(g["id"], cid, places[g["id"], cid]["size"]) for g in d["groups"]
              if g["tab"] not in mm.EXTRA for cid in g["items"]]
    check(rec.items == layout, "ribbon order and sizes")
    check(all(p["hidden_in"] == [w for w in workbench.WORKBENCHES
                                 if workbench.Hidden(w).button(*group.split("/", 1), cid)]
              for (group, cid), p in places.items()), "workspaces by placement")
    algorithms = algorithm_classes()
    classes = {"biruni:" + c.ID: Path(inspect.getfile(c)).resolve() for c in algorithms}
    check({"biruni:" + c.ID: c.GROUP for c in algorithms} ==
          {f["alg"]: f["algorithm"]["group"] for f in features if "algorithm" in f}, "algorithm groups")
    check(classes == {f["alg"]: ROOT / d["files"][f["entry"]["f"]]["path"]
                      for f in features if f["alg"].startswith("biruni:")}, "algorithm ids and source files")
    print("Unresolved:", d["meta"]["unresolved"])
    check(not d["meta"]["unresolved"], "entry points")


def sources(d):
    paths = [x["path"] for x in d["files"]]
    check(all((ROOT / p).is_file() for p in paths), "paths exist")
    tests = {paths[t["f"]] for t in d["tests"]}
    check(all(p.relative_to(ROOT).as_posix() in tests for p in (ROOT / "tests").glob("test_*.py")), "test inventory")
    ar = json.loads(mm.read(mm.PREFIX + "i18n/ar.json"))
    labels = d["tabs"] + d["groups"] + d["features"]
    check(all(ar.get(x["raw"]) and ar[x["raw"]].replace("\n", " ") == x["ar"] if "raw" in x
              else re.search("[ء-ي]", x["ar"]) for x in labels), "translations and registry titles")
    translations = mm.read(mm.PREFIX + "i18n/ar.json").splitlines()
    check(all(json.JSONDecoder().raw_decode(translations[x["line"] - 1].strip())[0] == x["raw"]
              for x in labels if "raw" in x), "translation line numbers")
    ribbon = mm.read(mm.PREFIX + "plugin.py").splitlines()
    check(all(1 <= p["line"] <= len(ribbon) and ("g.large(" in ribbon[p["line"] - 1]
              or "g.smalls(" in ribbon[p["line"] - 1]) for f in d["features"] for p in f["places"]
              if p["via"] == "ribbon"), "ribbon line numbers")
    lines = {}
    for f in d["features"]:
        for key in ("def", "entry"):
            ref = f[key]
            if not ref:
                continue
            path = paths[ref["f"]]
            if path not in lines:
                lines[path] = mm.read(path).splitlines()
            assert 1 <= ref["line"] <= len(lines[path]), f["id"]
            if key == "entry":
                assert re.search(r"\b(?:def|class)\s+" + ref["name"] + r"\b", lines[path][ref["line"] - 1]), f["id"]
    check(all(1 <= ref["line"] <= d["files"][ref["f"]]["lines"]
              for ref in d["flow"]["edges"] + d["meta"]["dynamic"]), "source references")
    claimed = set().union(*(mm.file_ids(f) for f in d["features"]))
    gaps = set(d["meta"]["unclaimed"])
    neighbors = set().union(*(f["files"]["neighbors"] for f in d["features"]))
    covered = claimed | set(d["meta"]["hubs"]) | gaps | neighbors
    check(not neighbors.intersection(claimed | gaps | set(d["meta"]["hubs"])), "distinct neighboring files")
    for feature in d["features"]:
        areas = {d["files"][i]["area"] for i in feature["files"]["home"]}
        expected = sorted(i for i in gaps | neighbors if "/" in paths[i].removeprefix(mm.PREFIX)
                          and d["files"][i]["area"] in areas)
        assert feature["files"]["neighbors"] == expected, feature["id"]
    check(all(d["files"][i]["doc"] and ast.get_docstring(ast.parse(mm.read(paths[i]))).replace("\n", " ")
              .startswith(d["files"][i]["doc"]) for i in gaps), "unattached file descriptions")
    for cid, name in (("field_photos", "field_photos"), ("dwg_open", "dwg")):
        feature = next(f for f in d["features"] if f["id"] == cid)
        first = d["tests"][feature["tests"][0]["t"]]
        check(paths[first["f"]] == f"tests/test_{name}.py", f"feature test first for {cid}")
    edge = next(e for e in d["flow"]["edges"] if (e["a"], e["b"]) == ("drive", "office"))
    check(d["flow"]["nodes"]["drive"]["ar"] == "Google Drive" and
          mm.read(paths[edge["f"]]).splitlines()[edge["line"] - 1].startswith("class DriveIntake:"), "Drive intake")
    plugin = set()
    for base, dirs, names in os.walk(ROOT / mm.PREFIX):
        dirs[:] = [x for x in dirs if x not in mm.SKIP]
        plugin.update((Path(base) / n).relative_to(ROOT).as_posix() for n in names if n.endswith(".py"))
    check(plugin == {paths[i] for i in covered if paths[i] in plugin}, "plugin coverage")
    check(not claimed.intersection(d["meta"]["unclaimed"]), "unclaimed modules are disjoint")
    check(all(set(f["files"]["home"]).isdisjoint(d["meta"]["hubs"]) for f in d["features"]), "shared foundation")
    rows = json.loads(mm.read(mm.HERE / "mindmap_extra.json"))
    tree = ast.parse(mm.read(mm.PREFIX + "plugin.py"))
    parts = next(n.value for n in ast.walk(tree) if isinstance(n, ast.Assign) and mm.leaf(n.targets[0]) == "parts")
    check({ast.literal_eval(n.elts[0]) for n in parts.elts} <= {r["key"] for r in rows}, "startup parts")
    patterns = [g for r in rows for g in r["globs"]]
    roots = {p.name for p in ROOT.iterdir() if p.is_dir() and p.name not in mm.SKIP and not p.name.startswith(".")}
    check(roots <= {g.split("/")[0] for g in patterns}, "top-level components")
    check(all(any(fnmatchcase(p, g) for p in paths) for g in patterns + [g for t in d["targets"] for g in t["globs"]]),
          "registry and rebuild globs")
    mods = {mm.module(p): i for i, p in enumerate(paths) if p.startswith(mm.PREFIX) and p.endswith(".py")}
    for script, key in (("bridge", "sites"), ("map", "map_site")):
        tree = ast.parse(mm.read(f"scripts/build_{script}_page.py"))
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("biruni."):
                for a in n.names:
                    base = n.module[7:]
                    idx = mods.get(base + "." + a.name, mods.get(base))
                    assert idx is not None and key in d["files"][idx]["rebuild"], n.module
    check(True, "build imports")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        mm.generate(out)
        first = {p.name: p.read_bytes() for p in out.iterdir()}
        d = json.loads(first["data.json"])
        runtime(d)
        sources(d)
        html = first["index.html"].decode()
        check("<title>خريطة Biruni</title>" in html and "كل ميزة، وكيف تُفتح، وأين شيفرتها" in html, "title")
        check(re.search(r"(?m)^- `field_photos` .*?`tests/test_field_photos.py`", first["INDEX.md"].decode()),
              "index leads with the feature test")
        inline = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)
        check(inline and json.loads(inline[1]) == d, "inline data")
        check('lang="ar" dir="rtl"' in html and not re.search(r"[\U0001F300-\U0001FAFF]", html), "Arabic, no emoji")
        check(not re.search(r"""(?:src\s*=|href\s*=|url\(|@import|fetch\()\s*['"]?https?:""", html, re.I),
              "offline resources")
        ids = re.findall(r"(?m)^- \x60([^\x60]+)\x60", first["INDEX.md"].decode())
        check(Counter(ids) == Counter(f["id"] for f in d["features"]), "one index line per feature")
        mm.generate(out)
        check(first == {p.name: p.read_bytes() for p in out.iterdir()}, "byte-identical regeneration")
    print("FAIL" if failures else "ALL PASS", flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
