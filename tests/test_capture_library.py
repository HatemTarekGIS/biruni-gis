r"""The office template library (capture_library): loading, meta, revisions of built-in overrides, history and
restore, duplicate, delete, import / export, diff, lint, phone features.

Run:  engine\bin\python-qgis.bat tests\test_capture_library.py
"""
import copy
import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
sys.path.insert(0, HERE)

from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

import _capture_v1_ref as old_cap  # noqa: E402  (the unchanged cleaner as it was before the redesign)
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_dialog as cd  # noqa: E402
from biruni.field_photos import capture_library as lib  # noqa: E402
from biruni.field_photos import capture_templates as ct  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def fresh():
    return tempfile.mkdtemp()


def simple(sid="my_tpl", rev=1, title="My template", **extra):
    s = {"biruni_capture": 1, "id": sid, "rev": rev, "title": title,
         "job": [{"name": "job_no", "label": "Job number", "type": "text", "req": True, "title": True}],
         "nodes": [{"id": "front", "label": "Front", "req": True, "photos": [1, 2]},
                   {"id": "rooms", "label": "Room", "req": True, "repeat": {"min": 1, "max": 5},
                    "q": [{"name": "room_kind", "label": "Kind", "type": "choice", "req": True, "title": True,
                           "choices": ["Bedroom", "Kitchen"]}]}]}
    s.update(extra)
    return cap.clean_schema(s)


builtins = ct.builtin_templates()
check(len(builtins) >= 1, "there is at least one built-in template to test against")
B = builtins[0]

# ---- re-exports ----------------------------------------------------------------------------------------------------
check(cd.library_folder is lib.library_folder and cd.load_office_schemas is lib.load_office_schemas
      and cd.save_office_schema is lib.save_office_schema, "capture_dialog re-exports the library functions")
sd = fresh()
check(lib.library_folder(sd) == os.path.join(sd, "biruni", "capture_schemas"), "library_folder keeps its place")

# ---- bare old schemas load -----------------------------------------------------------------------------------------
d = fresh()
folder = lib.library_folder(d)
os.makedirs(folder)
s1 = simple("old_one", 3, "Old one")
with open(os.path.join(folder, "old_one.json"), "w", encoding="utf-8") as f:
    json.dump(s1, f)
with open(os.path.join(folder, "broken.json"), "w", encoding="utf-8") as f:
    f.write("{not json")
with open(os.path.join(folder, "notes.txt"), "w", encoding="utf-8") as f:
    f.write("x")
with open(os.path.join(folder, "wrong.json"), "w", encoding="utf-8") as f:
    json.dump({"id": "x"}, f)
loaded = {s["id"]: s for s in lib.load_office_schemas(d)}
check(loaded.get("old_one") == s1, "a bare old schema file loads as it is")
check(set(loaded) == {t["id"] for t in builtins} | {"old_one"}, "broken and foreign files are skipped, built-ins stay")
es = {e["id"]: e for e in lib.entries(d)}
check(es["old_one"]["source"] == "custom" and es["old_one"]["meta"] == {} and es["old_one"]["rev"] == 3,
      "a bare file is a custom entry with no meta")
check([e["id"] for e in lib.entries(d)][:len(builtins)] == [t["id"] for t in builtins], "entries: built-ins first, in order")
check(all(e["source"] == "builtin" and e["summary"]["nodes"] > 0 for e in lib.entries(d) if e["id"] in {t["id"] for t in builtins}),
      "entries: built-ins are marked and summarised")

# ---- meta round trip -----------------------------------------------------------------------------------------------
d = fresh()
meta = {"desc": "Houses and shops", "icon": "template", "cat": "property", "tags": ["a", "b", "a"], "base": "shop@1",
        "note": "first", "junk": 1, "updated": "no"}
s = simple("with_meta")
saved = lib.save_office_schema(s, d, meta=meta)
path = os.path.join(lib.library_folder(d), "with_meta.json")
raw = json.load(open(path, encoding="utf-8"))
check("meta" in raw and raw["meta"]["desc"] == "Houses and shops" and raw["meta"]["tags"] == ["a", "b"]
      and "junk" not in raw["meta"] and isinstance(raw["meta"]["updated"], int), f"meta is stored beside the schema, cleaned ({raw['meta']})")
check(all(k not in raw for k in ("desc", "icon", "tags")), "meta sits in its own key, not mixed into the schema")
check(cap.clean_schema(raw) == saved and "meta" not in cap.clean_schema(raw), "clean_schema drops meta")
check(old_cap.clean_schema(raw) == saved, "the unchanged old cleaner reads a library file with meta")
e = lib.entry("with_meta", d)
check(e["meta"]["base"] == "shop@1" and e["meta"]["note"] == "first" and e["updated"] == e["meta"]["updated"], "entries return the meta")
lib.save_office_schema(dict(simple("with_meta"), title="Renamed"), d)
check(lib.entry("with_meta", d)["meta"]["desc"] == "Houses and shops", "saving without meta keeps the existing meta")
lib.save_office_schema(dict(simple("with_meta"), title="Renamed 2"), d, meta={})
check(lib.entry("with_meta", d)["meta"] == {}, "saving with empty meta clears it")
check(lib.clean_meta({"icon": "Bad Icon!", "cat": "x" * 80, "base": "not valid", "desc": " d "}) == {"desc": "d"},
      "clean_meta drops bad icon, category and base")
check(lib.clean_meta("x") == {} and lib.clean_meta(None) == {}, "clean_meta: not a dict gives {}")

# ---- revisions of built-in overrides ------------------------------------------------------------------------------
d = fresh()
ov = copy.deepcopy(B)
ov["title"] = B["title"] + " (office)"
sv = lib.save_office_schema(ov, d)
check(sv["rev"] == B["rev"] + 1, f"first override of a built-in id gets rev = built-in rev + 1 ({sv['rev']})")
check(lib.entry(B["id"], d)["source"] == "modified", "the entry of an overridden built-in is 'modified'")
same = fresh()
sv0 = lib.save_office_schema(copy.deepcopy(B), same)
check(sv0["rev"] == B["rev"], "saving the unchanged built-in keeps its revision")
ov2 = dict(sv, title="Again")
sv2 = lib.save_office_schema(ov2, d)
check(sv2["rev"] == sv["rev"] + 1, "a later change bumps past the saved file's revision")
ov3 = dict(sv2)
check(lib.save_office_schema(ov3, d)["rev"] == sv2["rev"], "saving the same content again keeps the revision")
check(lib.load_office_schemas(d)[[t["id"] for t in builtins].index(B["id"])]["title"] == "Again",
      "load_office_schemas puts the office version in the built-in's place")
check(lib.delete(B["id"], d) is True and lib.entry(B["id"], d)["source"] == "builtin", "deleting the override brings the built-in back")
check(lib.delete(B["id"], d) is False, "delete: nothing to delete is False")
check(lib.delete("../evil", d) is False, "delete: refuses a path-like id")

# ---- history and restore -------------------------------------------------------------------------------------------
d = fresh()
for i in range(1, 26):
    lib.save_office_schema(simple("hist", i, f"Title {i}"), d, meta={"note": f"note {i}"})
h = lib.history("hist", d)
check(len(h) == 20 and h[0]["rev"] == 25 and h[-1]["rev"] == 6, f"history keeps the newest 20 ({len(h)}: {h[0]['rev']}..{h[-1]['rev']})")
check(h[0]["current"] is True and h[1]["current"] is False and h[0]["note"] == "note 25", "history: marks the current one and carries the note")
check(not os.path.exists(os.path.join(lib.library_folder(d), ".history", "hist", "5.json")), "history: old revisions are pruned from disk")
check(all(n.endswith(".json") for n in os.listdir(lib.library_folder(d)) if n != ".history"), "the history folder does not look like a template")
check(len(lib.load_office_schemas(d)) == len(builtins) + 1, "the history folder is not loaded as templates")
r = lib.restore("hist", 10, d)
check(r["rev"] == 26 and r["title"] == "Title 10", f"restore: old content comes back as the next revision ({r['rev']}, {r['title']})")
check(lib.history("hist", d)[0]["rev"] == 26 and "10" in lib.entry("hist", d)["meta"]["note"], "restore: recorded in the history with a note")
try:
    lib.restore("hist", 2, d)
    check(False, "restore: a pruned revision raises KeyError")
except KeyError:
    check(True, "restore: a pruned revision raises KeyError")
check(lib.history("nothing", d) == [], "history of an unknown id is empty")
lib.delete("hist", d)
check(lib.restore("hist", 26, d)["rev"] == 27 and lib.entry("hist", d) is not None, "restore works after the template was deleted")

# ---- duplicate -----------------------------------------------------------------------------------------------------
d = fresh()
dup = lib.duplicate(B["id"], settings_dir=d)
check(dup["id"] not in {t["id"] for t in builtins} and cap.NODE_ID_RE.match(dup["id"]), f"duplicate gives a valid unique id ({dup['id']})")
check(dup["rev"] == 1 and dup["source"] == "custom" and dup["meta"]["base"] == f"{B['id']}@{B['rev']}", f"duplicate: rev 1 and base ({dup['meta']})")
check(B["title"] in dup["title"] and dup["schema"]["nodes"] == B["nodes"], "duplicate: title mentions the original, content is the same")
dup2 = lib.duplicate(B["id"], title="Mine", settings_dir=d)
check(dup2["id"] != dup["id"] and dup2["title"] == "Mine", "duplicate again: another unique id and a custom title")
dup3 = lib.duplicate(dup["id"], settings_dir=d)
check(dup3["meta"]["base"] == dup["meta"]["base"], "duplicate of a copy keeps the original as base")
check(len({dup["id"], dup2["id"], dup3["id"]}) == 3, "three duplicates, three ids")
try:
    lib.duplicate("no_such_template", settings_dir=d)
    check(False, "duplicate: unknown id raises KeyError")
except KeyError:
    check(True, "duplicate: unknown id raises KeyError")
check(lib.unique_id("x" * 40, set()) == "x" * 19 and lib.unique_id("1abc", set()).startswith("t_"), "unique_id: valid and short")
taken = {"abc", "abc_copy", "abc_copy2"}
check(lib.unique_id("abc", taken) == "abc_copy3", "unique_id: counts up past taken ids")

# ---- delete a custom template --------------------------------------------------------------------------------------
check(lib.delete(dup["id"], d) is True and lib.entry(dup["id"], d) is None, "delete: a custom template is removed")
check(lib.history(dup["id"], d) != [], "delete: its history stays so it can be restored")

# ---- export / import -----------------------------------------------------------------------------------------------
d = fresh()
mine = lib.save_office_schema(simple("exp_me"), d, meta={"desc": "Exported", "icon": "template"})
out = os.path.join(tempfile.mkdtemp(), "t.json")
lib.export_template("exp_me", out, d)
exported = json.load(open(out, encoding="utf-8"))
check(old_cap.clean_schema(exported) == mine, "an export is importable by the unchanged clean_schema")
check(exported["meta"]["desc"] == "Exported", "an export carries the meta")
out2 = lib.export_template("exp_me", os.path.join(tempfile.mkdtemp(), "t2.json"), d, with_meta=False)
check("meta" not in json.load(open(out2, encoding="utf-8")), "an export can leave the meta out")
lib.export_template(mine, os.path.join(tempfile.mkdtemp(), "t3.json"), d)
check(True, "exporting a schema object works")
d2 = fresh()
imp = lib.import_template(out, d2)
check(imp["id"] == "exp_me" and imp["schema"] == mine and imp["meta"]["desc"] == "Exported", "import: a new id keeps schema and meta")
again = lib.import_template(out, d2)
check(again["id"] == "exp_me" and len([e for e in lib.entries(d2) if e["source"] == "custom"]) == 1, "import: the same content twice adds nothing")
changed = dict(json.load(open(out, encoding="utf-8")), title="Other content")
ren = lib.import_template(changed, d2)
check(ren["id"] != "exp_me" and ren["meta"]["base"] == "exp_me@1" and ren["rev"] == 1, f"import: a taken id is renamed and keeps a base ({ren['id']})")
rep = lib.import_template(changed, d2, on_conflict="replace")
check(rep["id"] == "exp_me" and rep["rev"] == 2 and rep["title"] == "Other content", "import: replace saves the next revision")
bi = dict(json.load(open(out, encoding="utf-8")), id=B["id"])
imp_b = lib.import_template(bi, d2)
check(imp_b["id"] != B["id"], "import: a built-in id is never overwritten by default")
for bad in ({"id": "x"}, {"biruni_capture": 1, "id": "Bad Id", "rev": 1, "title": "t", "nodes": [{"id": "a", "label": "A"}]}):
    try:
        lib.import_template(bad, d2)
        check(False, f"import: invalid template raises ({bad.get('id')})")
    except ValueError:
        check(True, f"import: invalid template raises ({bad.get('id')})")
big = os.path.join(tempfile.mkdtemp(), "big.json")
open(big, "w", encoding="utf-8").write(" " * (lib.IMPORT_MAX_BYTES + 10))
try:
    lib.import_template(big, d2)
    check(False, "import: an oversized file raises ValueError")
except ValueError:
    check(True, "import: an oversized file raises ValueError")
try:
    lib.import_template(os.path.join(d2, "missing.json"), d2)
    check(False, "import: a missing file raises ValueError")
except ValueError:
    check(True, "import: a missing file raises ValueError")
bom = os.path.join(tempfile.mkdtemp(), "bom.json")
open(bom, "w", encoding="utf-8-sig").write(json.dumps(simple("bom_one")))
check(lib.import_template(bom, d2)["id"] == "bom_one", "import: a file with a byte-order mark")

# ---- diff ----------------------------------------------------------------------------------------------------------
a = simple("df")
b = copy.deepcopy(a)
check(lib.diff(a, b) == [], "diff: identical templates have no changes")
b["title"] = "New title"
b["nodes"][0]["label"] = "Front door"
b["nodes"][0]["photos"] = [2, 3]
b["nodes"].append({"id": "roof", "label": "Roof", "req": False, "photos": [0, 1]})
b["nodes"][1]["q"][0]["choices"] = ["Bedroom", "Kitchen", "Hall"]
b["job"].append({"name": "client", "label": "Client", "type": "text"})
b = cap.clean_schema(b)
df = lib.diff(a, b)
kinds = {(c["kind"], c["what"], c["id"], c["field"]) for c in df}
check(("changed", "setting", "title", "title") in kinds, "diff: title change")
check(("changed", "node", "front", "label") in kinds and ("changed", "node", "front", "photos") in kinds, "diff: node field changes")
check(("added", "node", "roof", "") in kinds, "diff: added node")
check(("changed", "question", "rooms.room_kind", "choices") in kinds, "diff: question choices change")
check(("added", "question", ".client", "") in kinds, "diff: added job question")
c = copy.deepcopy(a)
c["nodes"].reverse()
c["nodes"][1] = a["nodes"][0]
c = cap.clean_schema(dict(c, nodes=[a["nodes"][1], a["nodes"][0]]))
mv = lib.diff(a, c)
check(any(x["kind"] == "moved" and x["what"] == "node" for x in mv), "diff: reordered nodes are 'moved'")
rm = lib.diff(b, a)
check(any(x["kind"] == "removed" and x["id"] == "roof" for x in rm) and any(x["kind"] == "removed" and x["id"] == ".client" for x in rm),
      "diff: removed node and question")

# ---- lint ----------------------------------------------------------------------------------------------------------


def codes(s):
    return {i["code"] for i in lib.lint(s)}


check(lib.lint({"id": "x"})[0]["code"] == "invalid" and lib.lint({"id": "x"})[0]["level"] == "error", "lint: an invalid template is one error")
check(lib.lint("not a dict")[0]["code"] == "invalid", "lint: a non-dict is invalid")
check(all(i["level"] != "error" for t in builtins for i in lib.lint(t)), "lint: no built-in has an error")
good = simple("good")
check(codes(good) == set(), f"lint: a clean template has no problems ({codes(good)})")

rep_no_title = {"biruni_capture": 1, "id": "l1", "rev": 1, "title": "T", "nodes": [
    {"id": "g", "label": "Group", "req": True, "repeat": {"min": 1, "max": 3}, "photos": [1, 1]}]}
check("repeat_untitled" in codes(rep_no_title), "lint: a repeating group without a naming question")
few = {"biruni_capture": 1, "id": "l2", "rev": 1, "title": "T", "nodes": [
    {"id": "g", "label": "Group", "req": True, "photos": [1, 1],
     "q": [{"name": "c", "label": "C", "type": "choice", "choices": ["only"]}]}]}
check("choice_few" in codes(few), "lint: a choice with one choice")
few_job = dict(few, id="l2b", nodes=[{"id": "g", "label": "G", "req": True, "photos": [1, 1]}],
               job=[{"name": "c", "label": "C", "type": "choice", "choices": ["only"]}])
check("choice_few" in codes(few_job), "lint: a header choice with one choice")
dup_l = {"biruni_capture": 1, "id": "l3", "rev": 1, "title": "T", "nodes": [
    {"id": "a", "label": "Same", "req": True, "photos": [1, 1]}, {"id": "b", "label": "same", "req": True, "photos": [1, 1]}]}
check("dup_label" in codes(dup_l), "lint: duplicate labels among siblings (case-insensitive)")
dup_q = {"biruni_capture": 1, "id": "l3q", "rev": 1, "title": "T", "nodes": [
    {"id": "a", "label": "A", "req": True, "photos": [1, 1],
     "q": [{"name": "x", "label": "Q", "type": "text"}, {"name": "y", "label": "Q", "type": "text"}]}]}
check("dup_label" in codes(dup_q), "lint: duplicate question labels in one node")
p0 = {"biruni_capture": 1, "id": "l4", "rev": 1, "title": "T", "nodes": [
    {"id": "a", "label": "A", "req": True, "photos": [0, 3]}, {"id": "b", "label": "B", "req": True, "photos": [1, 1]}]}
check("photo_min0" in codes(p0), "lint: a required photo item with minimum 0")
p0_ok = dict(p0, id="l4b", nodes=[{"id": "a", "label": "A", "req": False, "photos": [0, 3]}, {"id": "b", "label": "B", "req": True, "photos": [1, 1]}])
check("photo_min0" not in codes(p0_ok), "lint: an optional item may have minimum 0")
idle = {"biruni_capture": 1, "id": "l5", "rev": 1, "title": "T", "nodes": [{"id": "a", "label": "A", "req": False, "photos": [0, 3]}]}
check("empty_job" in codes(idle) and "empty_job" not in codes(good), "lint: a template that can be finished by doing nothing")
dang = {"biruni_capture": 1, "id": "l6", "rev": 1, "title": "T", "nodes": [
    {"id": "a", "label": "A", "req": True, "photos": [1, 1],
     "q": [{"name": "k", "label": "K", "type": "text"},
           {"name": "m", "label": "M", "type": "text", "if": {"c": [{"q": "ghost", "op": "set"}]}}]}]}
check("dangling_cond" in codes(dang), "lint: a question condition pointing at a missing question")
dang_node = {"biruni_capture": 1, "id": "l6b", "rev": 1, "title": "T", "nodes": [
    {"id": "a", "label": "A", "req": True, "photos": [1, 1], "if": {"c": [{"q": "ghost", "op": "set"}]}}]}
check("dangling_cond" in codes(dang_node), "lint: a node condition with no question above it")
fine_cond = {"biruni_capture": 1, "id": "l6c", "rev": 1, "title": "T", "nodes": [
    {"id": "a", "label": "A", "req": True, "photos": [1, 1], "q": [{"name": "k", "label": "K", "type": "yesno"}],
     "nodes": [{"id": "b", "label": "B", "req": True, "photos": [1, 1], "if": {"c": [{"q": "k", "op": "eq", "v": True}]}}]}]}
check("dangling_cond" not in codes(fine_cond), "lint: a node condition on an ancestor's question is fine")
deep = {"biruni_capture": 1, "id": "l7", "rev": 1, "title": "T", "nodes": [{"id": "n1", "label": "L1", "req": True, "nodes": [
    {"id": "n2", "label": "L2", "req": True, "nodes": [{"id": "n3", "label": "L3", "req": True, "nodes": [
        {"id": "n4", "label": "L4", "req": True, "nodes": [{"id": "n5", "label": "L5", "req": True, "nodes": [
            {"id": "n6", "label": "L6", "req": True, "photos": [1, 1]}]}]}]}]}]}]}
check("near_limit" in codes(deep), "lint: depth at the limit is flagged")
msgs = [i["msg"] for i in lib.lint(dang)] + [i["msg"] for i in lib.lint(idle)]
check(all(isinstance(m, str) and m and "{" not in m for m in msgs), "lint: messages are filled-in text")
check(all(set(i) == {"level", "code", "where", "msg"} for i in lib.lint(dang)), "lint: items have the four documented keys")

# ---- phone features ------------------------------------------------------------------------------------------------
from biruni.field_photos import server  # noqa: E402

had = hasattr(server, "CAP_FEATURES")
check(lib.phone_features() == (), "phone_features: empty until the phone page declares features") if not had else None
server.CAP_FEATURES = ("cond", "hint")
check(lib.phone_features() == ("cond", "hint"), "phone_features: reads server.CAP_FEATURES")
if not had:
    del server.CAP_FEATURES

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
