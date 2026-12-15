r"""The document behind the template editor (capture_editdoc): every operation and its refusals, property setters,
undo and redo, load-then-save of every built-in and every template function in seven languages, lint rules.

Run:  engine\bin\python-qgis.bat tests\test_capture_editdoc.py
"""
import copy
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from biruni import i18n  # noqa: E402
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_editdoc as ed  # noqa: E402
from biruni.field_photos import capture_library as lib  # noqa: E402
from biruni.field_photos import capture_templates as ct  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def refused(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except ed.EditRefused as e:
        return str(e)
    return None


def codes(doc, features=()):
    return [p["code"] for p in doc.lint(phone_features=features)]


# ---- load-then-save is unchanged ----------------------------------------------------------------------------------
fns = [getattr(ct, n) for n in sorted(dir(ct)) if n.endswith("_template") and not n.startswith("is_")]
check(len(fns) >= 9, f"found the template functions ({len(fns)})")
bad = []
for code in ("en_US", "ar", "fr", "es", "tr", "fa", "pt_BR"):
    i18n.init(code)
    for s in [f() for f in fns] + ct.builtin_templates():
        doc = ed.EditorDoc(s)
        out = doc.to_schema()
        if out != s or cap.clean_schema(out) != out or doc.dirty:
            bad.append((code, s["id"]))
i18n.init("en_US")
check(not bad, f"load-then-save of every template function and built-in is unchanged in seven languages ({bad[:3]})")
check(all(not [p for p in ed.EditorDoc(s).lint(phone_features=()) if p["level"] == "error"] for s in ct.builtin_templates()),
      "no built-in has an error")
meta = {"desc": "Poles", "icon": "bulb", "tags": ["a"], "base": "x@1", "note": "n"}
check(ed.EditorDoc(ct.builtin_templates()[0], meta).to_meta() == meta, "meta is kept as it was")

# ---- a blank document ---------------------------------------------------------------------------------------------
d = ed.EditorDoc()
s0 = d.to_schema()
check(s0["id"] == "my_template" and len(s0["nodes"]) == 1 and s0["job"][0]["name"] == "job_no", "a blank template is valid")
check(ed.EditorDoc(taken_ids={"my_template"}).id != "my_template", "a blank template avoids taken ids")
check(not d.dirty and not d.can_undo and not d.can_redo, "a fresh document is clean")

# ---- adding -------------------------------------------------------------------------------------------------------
d = ed.EditorDoc()
seen = []
d.subscribe(lambda kind, ref: seen.append(kind))
sec = d.add_node("section")
rep = d.add_node("repeat", parent=sec)
pho = d.add_node("photo", parent=rep)
check(d.depth_of(pho) == 3 and d.node(rep)["repeat"] == {"min": 1, "max": 10} and d.node(pho)["photos"] == [1, 1],
      "add_node: section, repeating group and photo item with their defaults")
check(d.node(rep)["q"][0].get("title") is True, "a repeating group starts with a naming question")
check(seen.count("structure") == 3 and d.dirty, "every change is announced once")
first = d.add_node("section", index=0)
check(d.nodes[0]["id"] == first, "add_node honours the index")
q = d.add_question(pho, "choice")
check(d.question(pho, q)["choices"] and d.question(pho, q)["type"] == "choice", "a choice question starts with two options")
jq = d.add_question("", "yesno", label="Done?")
check(d.question("", jq)["label"] == "Done?" and d.job_questions[-1]["name"] == jq, "add_question to the job data")
check(refused(d.add_question, "nope", "text") is not None, "a question outside an item is refused")
check(refused(d.add_node, "section", parent="nope") is not None, "a node under a missing parent is refused")
ids = d.node_ids()
check(len(ids) == len(set(ids)), "node ids stay unique")
d2 = ed.EditorDoc()
names = [d2.add_question("photo", "text", label="Same") for _ in range(3)]
check(len(set(names)) == 3, "question names stay unique inside an item")

# ---- limits -------------------------------------------------------------------------------------------------------
d = ed.EditorDoc()
parent = ""
made = 0
why = None
for _ in range(ed.MAX_DEPTH + 2):
    try:
        parent = d.add_node("section", parent=parent)
        made += 1
    except ed.EditRefused as e:
        why = str(e)
        break
check(why and d.depth_of(parent) == ed.MAX_DEPTH, f"nesting stops at {ed.MAX_DEPTH} levels with a reason ({why})")
d = ed.EditorDoc()
n = 0
why = None
while n < 300:
    try:
        d.add_node("section")
        n += 1
    except ed.EditRefused as e:
        why = str(e)
        break
check(why and d.count_nodes() == ed.MAX_NODES, f"the item count stops at {ed.MAX_NODES} ({d.count_nodes()})")
d = ed.EditorDoc()
for _ in range(ed.MAX_FIELDS):
    d.add_question("photo", "text")
why = refused(d.add_question, "photo", "text")
check(why and len(d.questions("photo")) == ed.MAX_FIELDS, "30 questions fit in an item, the 31st is refused")
why = refused(d.duplicate, ed.q_ref("photo", d.questions("photo")[0]["name"]))
check(why is not None, "duplicating a question into a full item is refused")

# ---- moving -------------------------------------------------------------------------------------------------------
d = ed.EditorDoc()
a, b, c = d.add_node("section"), d.add_node("section"), d.add_node("section")
child = d.add_node("photo", parent=a)
base = [n["id"] for n in d.nodes]
d.move_node(c, "", 0)
check([n["id"] for n in d.nodes][0] == c, "move_node to the front")
d.move_node(c, "", None)
check([n["id"] for n in d.nodes][-1] == c, "move_node to the end")
before = [n["id"] for n in d.nodes]
d.move_node(before[0], "", 2)  # index counts positions before the item leaves
check([n["id"] for n in d.nodes] == [before[1], before[0]] + before[2:], "move_node: index counts the old list (moving down)")
check(refused(d.move_node, a, child) is not None, "an item cannot go into its own contents")
check(refused(d.move_node, a, a) is not None, "an item cannot go into itself")
d.move_node(b, a)
check(d.parent_of(ed.node_ref(b)) == a and d.depth_of(b) == 2, "move_node into another item")
snap = d.to_raw()
chain = ""
d3 = ed.EditorDoc()
for _ in range(ed.MAX_DEPTH):
    chain = d3.add_node("section", parent=chain)
other = d3.add_node("section")
d3.add_node("section", parent=other)
why = refused(d3.move_node, other, chain)
check(why is not None, "moving a subtree below the depth limit is refused")
check(d.to_raw() == snap, "a refused move changes nothing")
check(d.shift(ed.node_ref(a), 1) and not d.shift(ed.node_ref(d.nodes[-1]["id"]), 1), "shift moves down and stops at the end")
d4 = ed.EditorDoc()
x, y = d4.add_node("section"), d4.add_node("section")
check(d4.indent(y) and d4.parent_of(ed.node_ref(y)) == x, "indent moves into the item above")
check(d4.outdent(y) and d4.parent_of(ed.node_ref(y)) == "" and d4.nodes[d4.nodes.index(d4.node(x)) + 1]["id"] == y,
      "outdent moves out, right after the parent")
check(d4.outdent(y) is False and d4.indent(d4.nodes[0]["id"]) is False, "outdent at the top and indent of the first item do nothing")
# questions
d5 = ed.EditorDoc()
k1 = d5.add_question("photo", "text", label="One")
k2 = d5.add_question("photo", "number", label="Two")
k3 = d5.add_question("photo", "date", label="Three")
d5.move_question("photo", k3, "photo", 0)
check([q["name"] for q in d5.questions("photo")] == [k3, k1, k2], "move_question within an item")
other = d5.add_node("photo")
r = d5.move_question("photo", k1, other)
check(r == ed.q_ref(other, k1) and [q["name"] for q in d5.questions("photo")] == [k3, k2], "move_question to another item")
r = d5.move_question(other, k1, "")
check(any(q["name"] == k1 for q in d5.job_questions) and "q" not in d5.node(other), "move_question into the job data (an emptied item loses its q)")
check(refused(d5.move_question, "photo", k2, "nope") is not None, "move_question to a missing item is refused")
d5.add_question(other, "text", label="Two")
d5.move_question("photo", k2, other)
check(len({q["name"] for q in d5.questions(other)}) == 2, "a moved question gets a new name when the name is taken")

# ---- duplicating, removing ----------------------------------------------------------------------------------------
d = ed.EditorDoc()
g = d.add_node("section")
sub = d.add_node("photo", parent=g)
qn = d.add_question(sub, "text", label="Tag")
ref = d.duplicate(ed.node_ref(g))
copy_id = ref[1]
check(copy_id != g and d.has_node(copy_id) and d.node(copy_id)["label"].endswith("(copy)"), "duplicate copies an item with a new label")
sub_ids = [x["id"] for x in d.node(copy_id)["nodes"]]
check(sub_ids and sub_ids[0] != sub and len(set(d.node_ids())) == len(d.node_ids()), "the contents of a copy get new ids")
check(d.node(copy_id)["nodes"][0]["q"][0]["name"] == qn, "questions keep their names in a copy")
check(d.nodes.index(d.node(copy_id)) == d.nodes.index(d.node(g)) + 1, "the copy sits right after the original")
qref = d.duplicate(ed.q_ref(sub, qn))
check(qref[2] != qn and d.question(sub, qref[2])["label"].endswith("(copy)"), "duplicate a question")
count = d.count_nodes()
d.remove(ed.node_ref(copy_id))
check(d.count_nodes() == count - 2 and not d.has_node(copy_id), "remove takes an item with everything inside it")
d.remove(ed.q_ref(sub, qref[2]))
d.remove(ed.q_ref(sub, qn))
check("q" not in d.node(sub), "removing the last question drops the empty list")
d.remove(ed.node_ref(sub))
check("nodes" not in d.node(g), "removing the last child drops the empty list")
check(refused(d.remove, ed.TEMPLATE) is not None, "the template itself cannot be removed")
d_all = ed.EditorDoc()
d_all.remove(ed.node_ref("photo"))
check(any(p["code"] == "no_nodes" for p in d_all.lint()), "removing everything is allowed and reported")
try:
    d_all.to_schema()
    check(False, "an empty template cannot be saved")
except ValueError as e:
    check("item" in str(e), f"an empty template cannot be saved ({e})")

# ---- properties ---------------------------------------------------------------------------------------------------
d = ed.EditorDoc()
nid = d.add_node("photo")
d.set_node(nid, "label", "Pole")
d.set_node(nid, "req", False)
d.set_node(nid, "photos", [5, 2])
check(d.node(nid)["photos"] == [2, 2] and d.node(nid)["req"] is False and d.node(nid)["label"] == "Pole",
      "set_node: label, required, photos (min above max is pulled down)")
d.set_node(nid, "photos", [0, 0])
check("photos" not in d.node(nid), "a photo maximum of 0 means no photos")
d.set_node(nid, "repeat", {"min": 9, "max": 3})
check(d.node(nid)["repeat"] == {"min": 3, "max": 3}, "set_node: repeat range is ordered and clamped")
d.set_node(nid, "repeat", {"min": 0, "max": 5000})
check(d.node(nid)["repeat"]["max"] == ed.MAX_REPEAT, "set_node: repeat is capped")
d.set_node(nid, "repeat", None)
d.set_node(nid, "gps", {"avg": "auto", "n": 8})
d.set_node(nid, "hint", "  Stand back  ")
check(d.node(nid)["gps"] == {"avg": "auto", "n": 8} and d.node(nid)["hint"] == "Stand back", "set_node: gps and hint")
d.set_node(nid, "hint", "")
check("hint" not in d.node(nid), "an empty hint is removed")
try:
    d.set_node(nid, "id", "x")
    check(False, "the id of an item cannot be set")
except ValueError:
    check(True, "the id of an item cannot be set")
qn = d.add_question(nid, "text", label="Tag")
d.set_question(nid, qn, "type", "choice")
check(d.question(nid, qn)["choices"] == ["Option 1", "Option 2"], "changing a question to a choice type seeds two options")
d.set_question(nid, qn, "choices", [" A ", "", "B", "B"])
check(d.question(nid, qn)["choices"] == ["A", "B", "B"], "set_question: choices are trimmed, blanks dropped")
d.set_question(nid, qn, "type", "info")
check("req" not in d.question(nid, qn), "an info question has no required flag")
d.set_question(nid, qn, "type", "number")
d.set_question(nid, qn, "min", 3)
d.set_question(nid, qn, "max", 30)
d.set_question(nid, qn, "dec", 2)
d.set_question(nid, qn, "unit", "m")
sch = d.to_schema()
qq = [x for x in sch["nodes"][-1]["q"] if x["name"] == qn][0]
check(qq["min"] == 3 and qq["max"] == 30 and qq["dec"] == 2 and qq["unit"] == "m" and qq["type"] == "number",
      "property edits reach clean_schema")
d.set_question(nid, qn, "if", {"mode": "all", "c": [{"q": "zzz", "op": "eq", "v": 1}]})
check("if" not in [x for x in d.to_schema()["nodes"][-1]["q"] if x["name"] == qn][0], "a dangling condition is dropped by the cleaner")
for bad_key in ("nope",):
    try:
        d.set_question(nid, qn, bad_key, 1)
        check(False, "an unknown question key is refused")
    except ValueError:
        check(True, "an unknown question key is refused")
d.set_title("A new title")
d.set_gps({"avg": "req"})
d.set_pages(True)
d.set_meta("desc", "About")
d.set_meta("icon", "bulb")
d.set_meta("icon", "not an icon!")
sch = d.to_schema()
check(sch["title"] == "A new title" and sch["gps"] == {"avg": "req"} and sch["ui"] == {"pages": True}, "template settings reach the schema")
check(d.meta.get("desc") == "About" and "icon" not in d.meta, "meta is cleaned (a bad icon name is dropped)")
d.set_pages(False)
d.set_gps(None)
check("ui" not in d.to_schema() and "gps" not in d.to_schema(), "settings can be removed")

# ---- unfinished drafts never lose data silently -------------------------------------------------------------------
d = ed.EditorDoc()
qn = d.add_question("photo", "choice", label="Kind")
d.set_question("photo", qn, "choices", [])
msgs = [p["msg"] for p in d.lint() if p["level"] == "error"]
check(any("choice" in m for m in msgs), f"a choice question with no choices is an error, not a silent drop ({msgs})")
try:
    d.to_schema()
    check(False, "to_schema refuses a choice question with no choices")
except ValueError:
    check(True, "to_schema refuses a choice question with no choices")
d.set_question("photo", qn, "choices", ["a", "b"])
d.set_question("photo", qn, "label", "  ")
check("q_no_label" in codes(d), "a question without text is an error")
try:
    d.to_schema()
    check(False, "to_schema refuses a question without text")
except ValueError:
    check(True, "to_schema refuses a question without text")
d.set_question("photo", qn, "label", "Kind")
d.set_node("photo", "label", "")
check("no_label" in codes(d) and d.lint()[0]["ref"] == ed.node_ref("photo"), "an item without a name is an error that points at it")
d.set_node("photo", "label", "Photo")
d.set_title("")
check("no_title" in codes(d), "a missing title is an error")
d.set_title("T")
check(not [p for p in d.lint() if p["level"] == "error"], "fixing the drafts clears the errors")
big = ed.EditorDoc()
for i in range(30):
    qn = big.add_question("photo", "choice", label=f"Q{i}")
    big.set_question("photo", qn, "choices", [f"{'x' * 55}{j:02d}" for j in range(50)])
try:
    big.to_schema()
    check(False, "a template over 48 KB cannot be saved")
except ValueError as e:
    check("48 KB" in str(e), f"a template over 48 KB cannot be saved, in plain words ({e})")
check(big.stats()["valid"] is False, "stats of an invalid draft are marked invalid")

# ---- undo and redo ------------------------------------------------------------------------------------------------
d = ed.EditorDoc()
states = [d.to_raw()]
a = d.add_node("section")
states.append(d.to_raw())
q = d.add_question(a, "text")
states.append(d.to_raw())
d.set_node(a, "label", "Renamed")
states.append(d.to_raw())
d.move_node(a, "", 0)
states.append(d.to_raw())
d.remove(ed.q_ref(a, q))
states.append(d.to_raw())
ok = True
for expected in reversed(states[:-1]):
    ok = d.undo() and d.to_raw() == expected and ok
check(ok and not d.can_undo, "undo returns the exact document, step by step")
ok = True
for expected in states[1:]:
    ok = d.redo() and d.to_raw() == expected and ok
check(ok and not d.can_redo, "redo returns the exact document, step by step")
check(d.undo() and d.can_redo, "undo makes redo available")
d.add_node("section")
check(not d.can_redo, "a new edit clears redo")
d = ed.EditorDoc()
a = d.add_node("section")
d.mark_saved()
check(not d.dirty, "mark_saved makes the document clean")
d.set_node(a, "label", "X")
check(d.dirty, "an edit makes it dirty")
d.undo()
check(not d.dirty, "undoing back to the saved state makes it clean again")
# coalescing typing
d = ed.EditorDoc()
a = d.add_node("section")
for text in ("A", "Ab", "Abc"):
    d.set_node(a, "label", text, coalesce=f"n:{a}:label")
check(d.node(a)["label"] == "Abc", "typing sets the label")
d.undo()
check(d.node(a)["label"] == "Section", "typing in one field is a single undo step")
d.redo()
d.set_node(a, "label", "Abcd", coalesce=f"n:{a}:label")
d.break_coalesce()
d.set_node(a, "label", "Abcde", coalesce=f"n:{a}:label")
d.undo()
check(d.node(a)["label"] == "Abcd", "break_coalesce starts a new undo step")
d = ed.EditorDoc()
a = d.add_node("section")
before = len(d._undo)
d.set_node(a, "req", True)
check(len(d._undo) == before, "setting the same value adds no undo step")
for _ in range(ed.UNDO_LIMIT + 20):
    d.add_node("section") if d.count_nodes() < 190 else d.set_node(a, "label", str(len(d._undo)))
check(len(d._undo) <= ed.UNDO_LIMIT, "the undo history is capped")
# a refused edit leaves nothing behind
d = ed.EditorDoc()
snap, undo_n = d.to_raw(), len(d._undo)
refused(d.add_node, "section", parent="nope")
check(d.to_raw() == snap and len(d._undo) == undo_n and not d.dirty, "a refused edit changes nothing")

# ---- conditions' scope --------------------------------------------------------------------------------------------
d = ed.EditorDoc()
top = d.add_node("section")
q1 = d.add_question(top, "choice", label="Kind")
q2 = d.add_question(top, "text", label="Other")
kid = d.add_node("photo", parent=top)
q3 = d.add_question(kid, "number", label="Count")
sc = [c["name"] for c in d.condition_scope(ed.q_ref(top, q2))]
check(sc == [q1], f"a question may depend on the questions before it ({sc})")
sc = [c["name"] for c in d.condition_scope(ed.q_ref(kid, q3))]
check(sc == [q1, q2], f"a child's question may depend on its parents' questions ({sc})")
check([c["name"] for c in d.condition_scope(ed.node_ref(kid))] == [q1, q2], "an item may depend on its parents' questions")
check(d.condition_scope(ed.node_ref(top)) == [], "a top-level item has nothing to depend on")
d.set_question(kid, q3, "if", {"mode": "all", "c": [{"q": q1, "op": "eq", "v": "Option 1"}]})
check("if" in d.to_schema()["nodes"][-1]["nodes"][0]["q"][0], "a valid condition survives the cleaner")
d.remove(ed.q_ref(top, q1))
check("dangling_cond" in codes(d), "removing a question that a condition uses is reported")

# ---- lint ---------------------------------------------------------------------------------------------------------
d = ed.EditorDoc()
g = d.add_node("repeat")
d.set_question(g, d.questions(g)[0]["name"], "title", False)
check("repeat_untitled" in codes(d), "lint: a repeating group without a naming question")
d = ed.EditorDoc()
qn = d.add_question("photo", "choice")
d.set_question("photo", qn, "choices", ["only"])
check("choice_few" in codes(d), "lint: a choice with fewer than two choices")
d = ed.EditorDoc()
d.add_question("photo", "text", label="Twin")
d.add_question("photo", "text", label="Twin")
check("dup_label" in codes(d), "lint: duplicate labels")
d = ed.EditorDoc()
d.set_node("photo", "photos", [0, 3])
check("photo_min0" in codes(d), "lint: a required photo item with minimum 0")
d = ed.EditorDoc()
d.set_node("photo", "req", False)
d.set_question("", "job_no", "req", False)
check("empty_job" in codes(d), "lint: a template that can be finished without doing anything")
d = ed.EditorDoc()
while d.count_nodes() < int(ed.MAX_NODES * 0.9) + 2:
    d.add_node("section")
check("near_limit" in codes(d), "lint: near a size limit")
d = ed.EditorDoc()
qn = d.add_question("photo", "text", label="Tag")
d.set_question("photo", qn, "hint", "help")
check("phone_gap" in codes(d, ()), "lint: a template that uses a feature the phone does not support yet is flagged")
check("phone_gap" not in codes(d, ("hint",)), "lint: no flag when the phone declares the feature")
check(d.uses_features() == ["hint"], "uses_features lists them")
p = [p for p in d.lint(phone_features=()) if p["code"] == "phone_gap"][0]
check("help text" in p["msg"], f"the warning names the feature in words ({p['msg']})")
check(ed.EditorDoc().lint(()) == [], "a blank template has no problems")
d = ed.EditorDoc()
d.set_node("photo", "label", "")
d.add_question("photo", "text", label="A")
d.add_question("photo", "text", label="A")
lv = [p["level"] for p in d.lint()]
check(lv and lv[0] == "error", "errors are listed first")
check(all(d.has_ref(p["ref"]) for p in d.lint()), "every problem points at something that exists")

# ---- feature table ------------------------------------------------------------------------------------------------
check(set(ed.feature_names()) == {"hint", "unit", "dec", "default", "cond", "len", "pat", "other", "node_hint", "shot", "pages", "new_types"},
      "every Tier B feature has a plain name")
check(set(ed.FEATURE_OF_Q.values()) | set(ed.FEATURE_OF_NODE.values()) <= set(ed.feature_names()), "the key to feature tables agree with the names")
check(ed.unique_id("Pole 3", {"pole"}) == "pole_2" and ed.unique_id("", set()) == "item", "unique_id")

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
