r"""Capture model v2 (Phase 0 of the jobs / templates redesign): the new optional schema and job keys, conditions,
collision-safe payload keys and the derived job status, plus the guard that nothing changes for a schema or job
that does not use them.

The guard compares the live clean_schema / new_job / cap_payload with tests/_capture_v1_ref.py (the model exactly as
it was before the redesign) for every shipped template function in all seven UI languages and for a set of odd
old-style inputs; the output must be byte-identical.

Run:  engine\bin\python-qgis.bat tests\test_capture_model_v2.py
"""
import copy
import datetime as dt
import json
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
sys.path.insert(0, HERE)

from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

import _capture_v1_ref as old  # noqa: E402
from biruni import i18n  # noqa: E402
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_jobs as cj  # noqa: E402
from biruni.field_photos import capture_templates as ct  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def js(o):
    return json.dumps(o, ensure_ascii=False, separators=(",", ":"))


def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except ValueError as e:
        return str(e)
    return None


MAX_REPEAT_OK = cap.MAX_REPEAT == 200
check(MAX_REPEAT_OK, "MAX_REPEAT stays 200")

# =====================================================================================================================
# 1. Old schemas and jobs are byte-identical
# =====================================================================================================================
TEMPLATE_FUNCS = [ct.building_template, ct.villa_template, ct.vacant_land_template, ct.shop_template,
                  ct.outlet_census_template, ct.asset_audit_template, ct.visit_proof_template, ct.work_order_template,
                  ct.utility_inspect_template, ct.street_lights_template, ct.building_violations_template]
LANGS = ["en_US", "ar", "es", "pt_BR", "fr", "tr", "fa"]
real_time = time.time
time.time = lambda: 1_700_000_000.0
same_schema = same_job = same_payload = n_checked = 0
try:
    for code in LANGS:
        i18n.init(code)
        jobs_new, jobs_old = [], []
        for i, fn in enumerate(TEMPLATE_FUNCS):
            t = fn()
            raw = json.loads(js(t))
            if cap.schema_features(raw):
                continue  # a template that uses the new keys is outside the guarantee
            n_checked += 1
            same_schema += js(cap.clean_schema(raw)) == js(old.clean_schema(raw))
            data = {q["name"]: "x" for q in t.get("job") or ()}
            kw = dict(data=data, loc=[46.7, 24.7], to="Ali", job_id=f"JOB{i:04d}A")
            jn, jo = cap.new_job(raw, **kw), old.new_job(raw, **kw)
            same_job += js(jn) == js(jo)
            jobs_new.append(jn)
            jobs_old.append(jo)
        same_payload += js(cap.cap_payload(jobs_new, limit=10_000_000)) == js(old.cap_payload(jobs_old, limit=10_000_000))
finally:
    time.time = real_time
    i18n.init("en_US")
check(n_checked >= 7 and same_schema == n_checked, f"clean_schema: {same_schema}/{n_checked} template x language outputs are byte-identical")
check(same_job == n_checked, f"new_job: {same_job}/{n_checked} outputs are byte-identical")
check(same_payload == len(LANGS), f"cap_payload: {same_payload}/{len(LANGS)} language payloads are byte-identical")


def _walk(nodes):
    for n in nodes or ():
        yield n
        yield from _walk(n.get("nodes"))


odd = [
    {"biruni_capture": 1, "id": "odd1", "rev": 4, "title": "  Odd  ", "extra": {"x": 1}, "meta": {"desc": "dropped"},
     "job": [{"label": "Name", "type": "weird", "title": True}, {"label": "Pick", "type": "choice", "choices": ["a", "a", " b "]},
             {"label": "Empty choice", "type": "choice", "choices": []}, {"name": "fid", "label": "Reserved", "type": "number", "min": 9, "max": 2},
             {"label": "Code", "type": "barcode", "req": 1}, "junk", {"label": ""}],
     "nodes": [{"id": "a", "label": "A", "photos": [0, 2], "repeat": {"min": 0, "max": 3}, "unknown": 1,
                "q": [{"label": "Q one", "type": "yesno", "keep": True, "title": True}, {"label": "Q two", "type": "date"}],
                "nodes": [{"id": "b", "label": "B", "req": False, "gps": {"avg": "auto", "n": 99, "sd": -1}}]},
               {"id": "c", "label": "C", "req": None, "gps": {"avg": "bad"}}], "gps": {"n": 10, "t": 30, "acc": 5}},
    {"biruni_capture": 2, "id": "odd2", "title": "T", "nodes": [{"id": "n", "label": "N"}], "ui": {"pages": True}, "extra": 1},
    {"id": "odd3", "rev": "7", "title": "Seven", "job": None, "nodes": [{"id": "z", "label": "Z", "q": [{"label": "L", "type": "text", "name": "bad name!"}]}]},
]
for i, raw in enumerate(odd):
    a, b = copy.deepcopy(raw), copy.deepcopy(raw)
    ra, rb = raises(cap.clean_schema, a), raises(old.clean_schema, b)
    if raw.get("ui"):  # `ui` is a new key: only compare the rest
        a.pop("ui")
        ra, rb = raises(cap.clean_schema, a), raises(old.clean_schema, b)
    same = (ra == rb) and (ra is not None or js(cap.clean_schema(a)) == js(old.clean_schema(b)))
    check(same, f"odd old-style schema {i + 1} cleans exactly as before")
bad_inputs = [{"id": "x"}, {"id": "ok_id", "title": "T", "nodes": []}, {"id": "ok_id", "title": "T", "nodes": [{"id": "A", "label": "x"}]},
              {"id": "ok_id", "title": "T", "nodes": [{"id": "a", "label": "x", "repeat": {"min": 5, "max": 2}}]},
              {"id": "ok_id", "title": "T", "nodes": [{"id": "a", "label": "x", "repeat": {"min": 1, "max": 201}}]},
              {"id": "ok_id", "title": "T", "nodes": [{"id": "a", "label": "x"}, {"id": "a", "label": "y"}]}, "x", None]
check(all(raises(cap.clean_schema, copy.deepcopy(x)) is not None
          and raises(cap.clean_schema, copy.deepcopy(x)) == raises(old.clean_schema, copy.deepcopy(x)) for x in bad_inputs),
      "invalid schemas raise the same errors as before (repeat over 200 included)")

# every shipped repeat is inside MAX_REPEAT (a repeat above it makes clean_schema raise, which breaks the library)
check(all(cap.clean_schema(json.loads(js(fn()))) for fn in TEMPLATE_FUNCS) and
      all(n["repeat"]["max"] <= cap.MAX_REPEAT for fn in TEMPLATE_FUNCS for n in _walk(fn()["nodes"]) if n.get("repeat")),
      "every template repeat is capped at MAX_REPEAT")

# an old job.json (no new keys) loads, derives a status and goes into a payload
tmp = tempfile.mkdtemp()
old_job = old.new_job(ct.shop_template(), data={"job_no": "S1", "client": "C"}, loc=[46.7, 24.7], to="Ali", job_id="JOLD0001")
os.makedirs(os.path.join(tmp, "jobs", "JOLD0001"))
with open(os.path.join(tmp, "jobs", "JOLD0001", "job.json"), "w", encoding="utf-8") as f:
    json.dump(old_job, f, ensure_ascii=False)
st = cj.JobStore(tmp)
lj = st.get("JOLD0001")
check(lj is not None and lj["schema"] == old_job["schema"] and "due" not in lj and "team" not in lj and "closed_at" not in lj,
      "an old job.json still loads and gains no keys")
check(cap.job_status(lj, cap.progress_counts(lj["schema"])) == "not_started", "an old job has a derived status")
pl = cap.cap_payload([lj])
check(pl["jobs"][0].keys() == {"id", "title", "s", "data", "loc", "to", "st"}, "an old job puts no new keys in the payload")

# =====================================================================================================================
# 2. New keys: kept, clamped or dropped
# =====================================================================================================================
Q = cap.clean_questions


def q1(**kw):
    d = {"label": "Q", "type": "text"}
    d.update(kw)
    out = Q([d])
    return out[0] if out else None


check(q1(hint="h" * 200)["hint"] == "h" * 120, "hint is cut to 120")
check("hint" not in q1(hint="  ") and "hint" not in q1(hint=5), "an empty or non-text hint is dropped")
n = q1(type="number", unit="u" * 20, dec=2, min=0, max=100)
check(n["unit"] == "u" * 12 and n["dec"] == 2, "unit is cut to 12, dec is kept")
check("dec" not in q1(type="number", dec=9) and "dec" not in q1(type="number", dec=-1) and "dec" not in q1(type="number", dec=1.5),
      "dec outside 0..6 or not whole is dropped")
check("unit" not in q1(type="text", unit="m") and "dec" not in q1(type="integer", dec=2) and "unit" in q1(type="integer", unit="m"),
      "unit belongs to number and integer, dec to number only")
check(q1(type="number", min=0, max=10, **{"def": 5})["def"] == 5 and "def" not in q1(type="number", min=0, max=10, **{"def": 50}),
      "def is cleaned like an answer: in range or dropped")
check(q1(type="yesno", **{"def": False})["def"] is False and "def" not in q1(type="yesno", **{"def": "yes"}), "def for yes/no: only a real boolean")
check(q1(type="choice", choices=["a", "b"], **{"def": "b"})["def"] == "b" and "def" not in q1(type="choice", choices=["a", "b"], **{"def": "z"}),
      "def for a choice must be one of the choices")
check(q1(type="multi", choices=["a", "b", "c"], **{"def": "a; z; c"})["def"] == "a; c", "def for a multi keeps the valid choices")
check(q1(**{"def": "x" * 300})["def"] == "x" * 250 and "def" not in q1(**{"def": ""}), "def for text is cut like an answer; empty is dropped")
check(q1(type="date", **{"def": "2026-02-30"}) is not None and "def" not in q1(type="date", **{"def": "2026-02-30"})
      and q1(type="date", **{"def": "2026-02-28"})["def"] == "2026-02-28", "def for a date must be a real date")
check(q1(len=[2, 10])["len"] == [2, 10] and "len" not in q1(len=[10, 2]) and "len" not in q1(len=[0, 250]) and "len" not in q1(len=[1]),
      "len [min, max] kept only when valid and not the default range")
check("len" not in q1(type="number", len=[1, 5]) and q1(type="longtext", len=[1, 1500])["len"] == [1, 1500] and "len" not in q1(len=[1, 900]),
      "len belongs to text types; it is capped at 250 (text) or 2000 (long text)")
check(q1(pat="phone_eg")["pat"] == "phone_eg" and "pat" not in q1(pat="^a+$") and "pat" not in q1(type="number", pat="digits"),
      "pat is one of the presets, text only")
check(set(cap.TEXT_PATTERNS) == {"digits", "phone_eg", "phone_sa", "nid_eg", "nid_sa", "email", "plate"}, "the pattern presets are the planned seven")
check(q1(type="choice", choices=["a", "b"], other=True)["other"] is True and "other" not in q1(type="choice", choices=["a", "b"], other="yes")
      and "other" not in q1(other=True), "other: a choice question, a real true")
plain = {"name": "q_plain", "label": "Plain", "type": "text", "req": False, "keep": False}
check(q1(name="q_plain", label="Plain") == plain, "a question with no new keys comes out exactly as before")

# new types
check([q1(type=t)["type"] for t in ("time", "longtext", "info")] == ["time", "longtext", "info"], "time, longtext and info are question types")
check(q1(type="nonsense")["type"] == "text" and q1(type="Time")["type"] == "text", "an unknown type still falls back to text")
info = q1(type="info", req=True, title=True, hint="Read this")
check(info["req"] is False and "title" not in info and info["hint"] == "Read this", "an info row is never required and never names an item")
cv = cap.clean_values
check(cv([q1(type="time", name="t")], {"t": "07:30"}) == {"t": "07:30"} and cv([q1(type="time", name="t")], {"t": "24:00"}) == {}
      and cv([q1(type="time", name="t")], {"t": "7:3"}) == {}, "time answers are HH:MM")
check(cv([q1(type="longtext", name="l")], {"l": "y" * 3000}) == {"l": "y" * 2000}, "long text answers are cut at 2000")
check(cv([q1(type="info", name="i")], {"i": "x"}) == {}, "an info row never holds an answer")
check(set(cap.NEW_TYPES) == {"time", "longtext", "info"} and set(cap.NEW_TYPES) <= set(cap.FIELD_TYPES), "NEW_TYPES are part of FIELD_TYPES")

# conditions
C = cap.clean_cond
check(C({"c": [{"q": "a", "op": "eq", "v": "x"}]}) == {"mode": "all", "c": [{"q": "a", "op": "eq", "v": "x"}]}, "clean_cond: a simple clause, mode all")
check(C({"mode": "any", "c": [{"q": "a", "op": "set"}]})["mode"] == "any" and C({"mode": "weird", "c": [{"q": "a", "op": "set"}]})["mode"] == "all",
      "clean_cond: mode any or all")
check(len(C({"c": [{"q": f"q{i}", "op": "set"} for i in range(6)]})["c"]) == 3, "clean_cond: at most 3 clauses")
check(C({"c": [{"q": "a", "op": "bogus"}]}) is None and C({"c": []}) is None and C("x") is None and C({}) is None, "clean_cond: nothing valid gives None")
check(C({"c": [{"q": "a", "op": "eq"}]}) is None and C({"c": [{"q": "a", "op": "gt", "v": True}]}) is None and C({"c": [{"q": "a", "op": "in", "v": []}]}) is None,
      "clean_cond: an operator that needs a value without one is dropped")
check(C({"c": [{"q": "a", "op": "in", "v": ["x", "x", "y", 3, True, None, ""]}]})["c"][0]["v"] == ["x", "y", 3, True], "clean_cond: in-list is de-duplicated and typed")
check(C({"c": [{"q": "a", "op": "set", "v": "ignored"}]})["c"][0] == {"q": "a", "op": "set"}, "clean_cond: set / unset carry no value")
check(C({"c": [{"q": "a", "op": "ge", "v": "07:30"}]}) is not None and C({"c": [{"q": "a", "op": "eq", "v": 2.0}]})["c"][0]["v"] == 2,
      "clean_cond: text for dates and times, whole numbers as integers")
check(C({"c": [{"q": "a", "op": "set"}, {"q": "b", "op": "set"}]}, known={"b"})["c"] == [{"q": "b", "op": "set"}], "clean_cond: `known` limits what a clause may refer to")
check(C({"c": [{"q": "bad name", "op": "set"}]}) is None, "clean_cond: a clause needs a valid question name")

qs = Q([{"name": "wkind", "label": "Kind", "type": "choice", "choices": ["Wall", "Other"]},
        {"name": "other_txt", "label": "Which", "type": "text", "if": {"c": [{"q": "wkind", "op": "eq", "v": "Other"}]}},
        {"name": "later", "label": "Later", "type": "text", "if": {"c": [{"q": "after", "op": "set"}]}},
        {"name": "after", "label": "After", "type": "text"},
        {"name": "anc", "label": "From ancestor", "type": "text", "if": {"c": [{"q": "up", "op": "set"}]}}], scope={"up"})
by = {q["name"]: q for q in qs}
check("if" in by["other_txt"] and "if" not in by["later"] and "if" in by["anc"],
      "a question condition may use an earlier question or an ancestor's, never a later one")
check(raises(cap.clean_schema, {"id": "ok_id", "title": "T", "nodes": [{"id": "a", "label": "A", "if": {"c": [{"q": "x", "op": "set"}]}}]}) is None,
      "an unusable condition is dropped, not an error")


def S(nodes, **kw):
    d = {"biruni_capture": 1, "id": "m2", "rev": 1, "title": "M2", "job": [], "nodes": nodes}
    d.update(kw)
    return cap.clean_schema(d)


s_nodes = S([{"id": "site", "label": "Site", "req": True, "hint": "h" * 200,
              "shot": {"dir": [370, 30], "orient": "p"},
              "q": [{"name": "has_pole", "label": "Pole?", "type": "yesno", "req": True}],
              "nodes": [{"id": "pole", "label": "Pole", "photos": [1, 2], "if": {"c": [{"q": "has_pole", "op": "eq", "v": True}]}},
                        {"id": "top", "label": "Top", "photos": [1, 1], "if": {"c": [{"q": "nobody", "op": "set"}]}}]}],
           ui={"pages": True})
site = s_nodes["nodes"][0]
check(site["hint"] == "h" * 160, "node hint is cut to 160")
check(site["shot"] == {"orient": "p"}, f"node shot: a bearing above 360 is dropped, the rest is kept ({site['shot']})")
check(S([{"id": "a", "label": "A", "shot": {"dir": [360, 30.5]}}])["nodes"][0]["shot"] == {"dir": [0, 30.5]}, "node shot: 360 is north (0), the tolerance may be fractional")
check(S([{"id": "a", "label": "A", "shot": {"dir": [10, 500], "orient": "x"}}])["nodes"][0].get("shot") is None
      and S([{"id": "a", "label": "A", "shot": {"orient": "l"}}])["nodes"][0]["shot"] == {"orient": "l"}
      and S([{"id": "a", "label": "A", "shot": {"dir": "N"}}])["nodes"][0].get("shot") is None, "node shot: out-of-range parts are dropped")
check("if" in site["nodes"][0] and "if" not in site["nodes"][1], "a node condition may use an ancestor's question, not an unknown one")
check(s_nodes["ui"] == {"pages": True} and "ui" not in S([{"id": "a", "label": "A"}], ui={"pages": "yes"}) and "ui" not in S([{"id": "a", "label": "A"}]),
      "ui.pages is a real true or absent")
check(raises(cap.clean_schema, {"id": "big_one", "title": "T", "nodes": [{"id": "a", "label": "A", "hint": "x" * 100}] * 1,
                                "pad": "p" * 49_000}) is not None, "the 48 KB limit still applies")
check(cap.clean_schema(json.loads(js(s_nodes))) == s_nodes, "a schema with the new keys is stable through clean_schema (idempotent)")
check(cap.schema_features(s_nodes) == ["cond", "node_hint", "pages", "shot"], f"schema_features names what the phone must honour ({cap.schema_features(s_nodes)})")

# =====================================================================================================================
# 3. cond_ok
# =====================================================================================================================
ok = cap.cond_ok


def one(op, v, a):
    return ok({"mode": "all", "c": [{"q": "x", "op": op, "v": v}]}, {"x": a} if a is not None else {})


check(ok(None, {}) and ok({}, {}) and ok({"c": []}, {}), "cond_ok: no condition means shown")
check(one("eq", "a", "a") and not one("eq", "a", "b") and not one("eq", "a", None), "cond_ok: eq")
check(not one("ne", "a", "a") and one("ne", "a", "b") and one("ne", "a", None), "cond_ok: ne (no answer is not equal)")
check(one("eq", 2, 2.0) and one("eq", True, True) and not one("eq", 1, True) and not one("eq", True, 1), "cond_ok: numbers compare as numbers, booleans only with booleans")
check(one("eq", "b", "a; b; c") and not one("eq", "z", "a; b; c") and one("eq", "b", ["a", "b"]), "cond_ok: eq against a multi answer means 'is chosen'")
check(one("in", ["a", "b"], "b") and not one("in", ["a", "b"], "c") and one("in", ["a", "b"], "x; b"), "cond_ok: in")
check(one("gt", 5, 6) and not one("gt", 5, 5) and one("ge", 5, 5) and one("lt", 5, 4) and one("le", 5, 5) and not one("lt", 5, 5), "cond_ok: gt ge lt le")
check(one("gt", 5, "7") and not one("gt", "x", 3) and not one("gt", 5, True), "cond_ok: a numeric text compares, nonsense does not")
check(one("ge", "07:30", "08:00") and not one("lt", "2026-01-01", "2026-06-01") and one("gt", "2026-01-01", "2026-06-01"), "cond_ok: dates and times compare in order")
check(not one("gt", 5, None) and not one("le", 5, None), "cond_ok: no answer fails an ordering")
check(one("set", None, "a") and not one("set", None, None) and not one("set", None, "") and one("set", None, False) and one("set", None, 0), "cond_ok: set")
check(one("unset", None, None) and one("unset", None, "") and not one("unset", None, "a") and not one("unset", None, False), "cond_ok: unset")
two = {"mode": "all", "c": [{"q": "a", "op": "set"}, {"q": "b", "op": "eq", "v": 1}]}
check(ok(two, {"a": "x", "b": 1}) and not ok(two, {"a": "x", "b": 2}), "cond_ok: all")
two["mode"] = "any"
check(ok(two, {"a": "x", "b": 2}) and not ok(two, {"b": 2}), "cond_ok: any")
check(ok(two, lambda name: {"a": "x"}.get(name)), "cond_ok: a lookup function works as well as a dict")

# =====================================================================================================================
# 4. tree / missing / progress with conditions
# =====================================================================================================================
sch = S([{"id": "site", "label": "Site", "req": True,
          "q": [{"name": "has_pole", "label": "Pole?", "type": "yesno", "req": True},
                {"name": "pole_h", "label": "Height", "type": "number", "req": True, "min": 0, "max": 50,
                 "if": {"c": [{"q": "has_pole", "op": "eq", "v": True}]}},
                {"name": "why", "label": "Why none", "type": "text", "req": True, "len": [5, 40], "pat": "digits",
                 "if": {"c": [{"q": "has_pole", "op": "eq", "v": False}]}}],
          "nodes": [{"id": "pole", "label": "Pole", "req": True, "photos": [1, 2],
                     "if": {"c": [{"q": "has_pole", "op": "eq", "v": True}]}},
                    {"id": "empty", "label": "Empty spot", "req": True, "photos": [1, 1],
                     "if": {"c": [{"q": "has_pole", "op": "eq", "v": False}]}}]}])


def state(ans=None, ph=None, job="JOB00001"):
    return {"job": job, "dev": "d1", "rev": 1, "t": 5, "ans": {k: {n: [v, 5] for n, v in q.items()} for k, q in (ans or {}).items()},
            "ph": ph or {}}


def ids(items, kids="children"):
    out = []
    for it in items:
        out.append(it["id"])
        out += ids(it.get(kids) or [], kids)
    return out


t0 = cap.tree(sch, state())
check(ids(t0["roots"]) == ["site"] and sorted(t0.get("hidden", [])) == ["empty", "pole"], f"tree: with no answer both conditional items are hidden ({ids(t0['roots'])})")
check([q["name"] for q in t0["roots"][0]["q"]] == ["has_pole"] and t0["roots"][0]["hidden_q"] == ["pole_h", "why"], "tree: hidden questions leave the row")
m0 = cap.missing(sch, state())
check(len(m0) == 1 and m0[0]["missing_q"] == ["has_pole"], "missing: only the visible required question counts")
t1 = cap.tree(sch, state({":site": {"has_pole": True}}))
check(ids(t1["roots"]) == ["site", "pole"] and t1["roots"][0]["hidden_q"] == ["why"], "tree: answer yes shows the pole branch")
m1 = cap.missing(sch, state({":site": {"has_pole": True}}))
check({x["id"]: (x["need_photos"], x["missing_q"]) for x in m1} == {"site": (0, ["pole_h"]), "pole": (1, [])}, f"missing: the shown required items are listed ({m1})")
pc1 = cap.progress_counts(sch, state({":site": {"has_pole": True}}))
check(pc1["total"] == 2 and pc1["done"] == 0 and pc1["missing"] == 2, f"progress_counts: hidden items are not counted ({pc1})")
full = state({":site": {"has_pole": True, "pole_h": 12}}, ph={":pole": ["p1"]})
check(cap.missing(sch, full) == [] and cap.progress_counts(sch, full)["percent"] == 100, "a finished conditional job reaches 100 percent")
t2 = cap.tree(sch, state({":site": {"has_pole": False}}))
check(ids(t2["roots"]) == ["site", "empty"] and cap.missing(sch, state({":site": {"has_pole": False}}))[0]["missing_q"] == ["why"], "answer no shows the other branch and question")
sw = state({":site": {"has_pole": False, "pole_h": 9}})
t3 = cap.tree(sch, sw)
check(t3["roots"][0]["hidden_answers"] == {"pole_h": 9} and "pole_h" not in t3["roots"][0]["answers"], "an answer to a hidden question is kept beside it, never dropped")
# a photo already taken for an item that became hidden is not lost
rec = {"id": "r1", "cap": {"j": "JOB00001", "k": ":pole", "pl": "", "ch": []}}
t4 = cap.tree(sch, sw, [rec])
check([r["id"] for r in t4["extra_records"]] == ["r1"] and "r1" in t4["extra_photo_ids"], "a photo of a now-hidden item moves to the extra photos")
t5 = cap.tree(sch, state({":site": {"has_pole": True}}), [rec])
check(t5["extra_records"] == [] and t5["roots"][0]["children"][0]["photo_count"] == 1, "the same photo stays on its item while the item is shown")
check(cap.stats(sch, full)["complete"] is True, "stats: complete when the shown items are done")
rv = cap.review_items(sch, state({":site": {"has_pole": False, "why": "abc"}}))
check(rv and rv[0]["q"] == "why" and rv[0]["why"] == "len", f"review_items: a too-short answer is flagged ({rv})")
rv2 = cap.review_items(sch, state({":site": {"has_pole": False, "why": "abcdefg"}}))
check(rv2 and rv2[0]["why"] == "pat", "review_items: a pattern mismatch is flagged")
check(cap.review_items(sch, state({":site": {"has_pole": False, "why": "123456"}})) == [], "review_items: a matching answer is not flagged")
check(cap.pattern_ok("phone_eg", "010 1234 5678") and cap.pattern_ok("phone_eg", "٠١٠١٢٣٤٥٦٧٨") and
      not cap.pattern_ok("phone_eg", "123") and cap.pattern_ok("email", "a@b.co") and not cap.pattern_ok("email", "ab") and
      cap.pattern_ok("nid_sa", "1234567890") and cap.pattern_ok("plate", "ABC 1234") and cap.pattern_ok("nope", "anything"),
      "pattern_ok: presets, Arabic digits, unknown preset passes")

# a condition inside a repeating group sees that instance's own answers
rep = S([{"id": "rooms", "label": "Room", "req": True, "repeat": {"min": 1, "max": 5},
          "q": [{"name": "rtype", "label": "Type", "type": "choice", "choices": ["Wet", "Dry"], "req": True, "title": True}],
          "nodes": [{"id": "drain", "label": "Drain", "req": True, "photos": [1, 1],
                     "if": {"c": [{"q": "rtype", "op": "eq", "v": "Wet"}]}}]}])
rs = {"job": "JOB00002", "dev": "d1", "rev": 1, "t": 5,
      "inst": {"aaaa": {"n": "rooms", "p": "", "o": 1, "t": 1, "del": 0}, "bbbb": {"n": "rooms", "p": "", "o": 2, "t": 1, "del": 0}},
      "ans": {"aaaa:rooms": {"rtype": ["Wet", 5]}, "bbbb:rooms": {"rtype": ["Dry", 5]}}}
tr_ = cap.tree(rep, rs)
inst = tr_["roots"][0]["instances"]
check([bool(i["children"]) for i in inst] == [True, False], "conditions inside a repeat are per instance")
check({x["iid"] for x in cap.missing(rep, rs) if x["id"] == "drain"} == {"aaaa"}, "missing: only the instance that needs the drain photo")

# old schemas: tree output has no new keys
plain_t = cap.tree(S([{"id": "a", "label": "A", "photos": [1, 1]}]), state())
check("hidden" not in plain_t and "hidden_q" not in plain_t["roots"][0], "a schema without conditions gets no hidden keys in its tree")

# header questions (job data): default and condition
hs = S([{"id": "a", "label": "A", "photos": [1, 1]}],
       job=[{"name": "jtype", "label": "Kind", "type": "choice", "choices": ["Home", "Shop"], "def": "Shop", "title": True},
            {"name": "shop_name", "label": "Shop name", "type": "text", "if": {"c": [{"q": "jtype", "op": "eq", "v": "Shop"}]}}])
j_a = cap.new_job(hs, data={"shop_name": "Corner"}, job_id="JOBH0001")
check(j_a["data"] == {"jtype": "Shop", "shop_name": "Corner"} and j_a["title"] == "Shop", f"new_job: defaults fill the header ({j_a['data']})")
j_b = cap.new_job(hs, data={"jtype": "Home", "shop_name": "Gone"}, job_id="JOBH0002")
check(j_b["data"] == {"jtype": "Home"}, "new_job: an answer to a hidden header question is dropped")

# =====================================================================================================================
# 5. new_job extras, JobStore
# =====================================================================================================================
sh = ct.shop_template()
j = cap.new_job(sh, data={"job_no": "A1", "client": "C"}, title="", loc=[46.7, 24.7], to="Ali", job_id="JOBX0001",
                due="2026-12-20", area=[47.1, 24.9, 46.5, 24.5], team=[{"id": "dev1", "n": "Sara"}, "Omar", {"id": "dev1", "n": "Sara again"}, {"id": "", "n": ""}, 5],
                note="  call first  ", tpl={"id": "shop", "rev": 1, "title": "Shop survey", "builtin": True, "base": "shop"})
check(j["due"] == "2026-12-20" and j["area"] == [46.5, 24.5, 47.1, 24.9], "new_job: due and area (corners swapped into order)")
check(j["team"] == [{"id": "dev1", "n": "Sara"}, {"id": "", "n": "Omar"}] and j["to"] == "Sara", "new_job: team cleaned and `to` stays the first name")
check(j["note"] == "call first" and j["tpl"] == {"id": "shop", "rev": 1, "title": "Shop survey", "builtin": True, "base": "shop"}, "new_job: note and tpl")
jb = cap.new_job(sh, job_id="JOBX0002", due="2026-02-30", area=[1, 2, 3], team="x", note=" ", tpl={"id": "Bad"})
check(not any(k in jb for k in ("due", "area", "team", "note", "tpl")), "new_job: invalid extras are left out")
check(cap.new_job(sh, job_id="JOBX0003", area=[200, 0, 10, 10]).get("area") is None and cap.clean_due(dt.date(2026, 12, 20)) == "2026-12-20",
      "clean_area range check; clean_due takes a date")
check(len(cap.clean_team([{"n": f"P{i}"} for i in range(30)])) == 12, "team is limited to 12")
check(len(cap.new_job(sh, job_id="JOBX0004", note="n" * 400)["note"]) == 300, "note is limited to 300")

folder = tempfile.mkdtemp()
store = cj.JobStore(folder)
job = store.create(sh, data={"job_no": "A1", "client": "C"}, loc=[46.7, 24.7], to="Ali", due="2026-12-20",
                   team=[{"id": "d1", "n": "Sara"}], tpl={"id": "shop", "rev": 1, "title": "Shop"})
check(store.get(job["id"])["due"] == "2026-12-20" and "closed_at" not in store.get(job["id"]), "JobStore.create takes the new keys")
reread = cj.JobStore(folder).get(job["id"])
check(reread["team"] == [{"id": "d1", "n": "Sara"}] and reread["tpl"]["id"] == "shop", "the new keys survive a reload")
t_before = int(real_time() * 1000)
closed = store.set_status(job["id"], "closed")
check(isinstance(closed.get("closed_at"), int) and closed["closed_at"] >= t_before - 1000, "set_status('closed') writes closed_at")
check(cj.JobStore(folder).get(job["id"])["closed_at"] == closed["closed_at"], "closed_at is on disk")
again = store.set_status(job["id"], "closed")
check(again["closed_at"] == closed["closed_at"], "closing a closed job keeps the first closed_at")
reopened = store.set_status(job["id"], "open")
check("closed_at" not in reopened and reopened["st"] == "open", "reopening removes closed_at")
upd = store.update(job["id"], title="New title", due="2027-01-05", note="n", team=[{"id": "d2", "n": "Omar"}, {"id": "d3", "n": "Lina"}], to="ignored")
check(upd["title"] == "New title" and upd["due"] == "2027-01-05" and upd["to"] == "Omar" and len(upd["team"]) == 2, "JobStore.update: office fields")
upd2 = store.update(job["id"], due="", team=[], area=[46.5, 24.5, 47.1, 24.9])
check("due" not in upd2 and "team" not in upd2 and upd2["area"] == [46.5, 24.5, 47.1, 24.9] and upd2["schema"] == job["schema"],
      "JobStore.update: empty values remove the key, the schema stays frozen")
try:
    store.update("NOJOB000", title="x")
    check(False, "JobStore.update: unknown job raises KeyError")
except KeyError:
    check(True, "JobStore.update: unknown job raises KeyError")
store.update(job["id"], due="2027-01-05", team=[{"id": "d9", "n": "Mona"}], note="keep me")
dup = store.duplicate(job["id"], title="Copy of it")
sj = store.get(job["id"])
check(dup["id"] != job["id"] and dup["title"] == "Copy of it" and dup["st"] == "open" and dup["schema"] == sj["schema"]
      and dup["team"] == sj["team"] and dup["due"] == sj["due"] and dup["note"] == "keep me" and dup["data"] == sj["data"]
      and "closed_at" not in dup, "JobStore.duplicate: same schema, data, team and due; a new open job")
check(store.get(dup["id"]) is not None, "JobStore.duplicate: the copy is stored")

# =====================================================================================================================
# 6. Collision-safe payload keys
# =====================================================================================================================
a1 = cap.new_job(S([{"id": "a", "label": "A", "photos": [1, 1]}], id="clash", rev=2), job_id="JCLASH01")
a2 = cap.new_job(S([{"id": "a", "label": "A changed", "photos": [1, 1]}], id="clash", rev=2), job_id="JCLASH02")
a3 = cap.new_job(S([{"id": "a", "label": "A", "photos": [1, 1]}], id="clash", rev=2), job_id="JCLASH03")
a4 = cap.new_job(S([{"id": "a", "label": "A third", "photos": [1, 1]}], id="clash", rev=2), job_id="JCLASH04")
pl = cap.cap_payload([a1, a2, a3, a4])
keys = {j["id"]: j["s"] for j in pl["jobs"]}
check(keys["JCLASH01"] == "clash@2" and keys["JCLASH03"] == "clash@2", f"cap_payload: the first schema and its twin keep id@rev ({keys})")
check(keys["JCLASH02"].startswith("clash@2.") and len(keys["JCLASH02"].split(".")[1]) == 4 and keys["JCLASH02"] != keys["JCLASH04"], "cap_payload: a different schema with the same id@rev gets id@rev.<4 hex>")
check(len(pl["schemas"]) == 3 and pl["schemas"][keys["JCLASH02"]]["nodes"][0]["label"] == "A changed", "cap_payload: each job's key points at its own schema")
check(all(len(k) <= 37 for k in pl["schemas"]) and all(cap.clean_schema(s) == s for s in pl["schemas"].values()), "payload keys are at most 37 characters")
check(cap.schema_digest(a1["schema"]) == cap.schema_digest(a3["schema"]) != cap.schema_digest(a2["schema"]) and len(cap.schema_digest(a1["schema"], 4)) == 4,
      "schema_digest identifies content")
check(cap.schema_digest(json.loads(js(a1["schema"]))) == cap.schema_digest(dict(reversed(list(a1["schema"].items())))), "schema_digest does not depend on key order")
check(js(cap.cap_payload([a1, a2])) == js(cap.cap_payload([a1, a2])), "cap_payload is deterministic")
pd = cap.cap_payload([dict(a1, due="2026-12-20", team=[{"id": "d", "n": "Sara"}, {"id": "", "n": "Omar"}])])
check(pd["jobs"][0]["due"] == "2026-12-20" and pd["jobs"][0]["team"] == ["Sara", "Omar"], "cap_payload: due and team names for the phone")
check(cap.cap_payload([dict(a1, st="closed")]) is None, "cap_payload: closed jobs are not sent")
try:
    cap.cap_payload([a1], limit=50)
    check(False, "cap_payload: the size limit still raises")
except ValueError:
    check(True, "cap_payload: the size limit still raises")

# =====================================================================================================================
# 7. job_status, schema_summary
# =====================================================================================================================
today = "2026-12-15"
opn = {"id": "J", "st": "open"}
none_done = {"done": 0, "total": 5, "missing": 5, "percent": 0}
some = {"done": 2, "total": 5, "missing": 3, "percent": 40}
alld = {"done": 5, "total": 5, "missing": 0, "percent": 100}
check(cap.job_status(dict(opn), none_done, today) == "not_started", "job_status: nothing done")
check(cap.job_status(dict(opn), some, today) == "active", "job_status: some done is active")
check(cap.job_status(dict(opn), dict(none_done, photos=3), today) == "active", "job_status: photos alone count as started")
check(cap.job_status(dict(opn), alld, today) == "ready", "job_status: nothing missing is ready to close")
check(cap.job_status(dict(opn, due="2026-12-14"), some, today) == "late", "job_status: past due and incomplete is late")
check(cap.job_status(dict(opn, due="2026-12-14"), none_done, today) == "late", "job_status: past due and not started is late")
check(cap.job_status(dict(opn, due="2026-12-14"), alld, today) == "ready", "job_status: complete wins over late")
check(cap.job_status(dict(opn, due="2026-12-15"), some, today) == "active" and cap.job_status(dict(opn, due="2026-12-16"), some, today) == "active",
      "job_status: due today or later is not late")
check(cap.job_status(dict(opn, st="closed", due="2020-01-01"), some, today) == "closed", "job_status: closed wins")
check(cap.job_status(dict(opn), None, today) == "unknown" and cap.job_status(None, some, today) == "unknown" and cap.job_status(dict(opn, unknown=True), some, today) == "unknown",
      "job_status: unknown without progress, without a job, or flagged unknown")
check(cap.job_status(dict(opn, due="2026-12-14"), some, dt.date(2026, 12, 15)) == "late" and cap.job_status(dict(opn, due="bad"), some, today) == "active",
      "job_status: a date object for today; a bad due date is ignored")
check(cap.job_status(dict(opn, due=(dt.date.today() - dt.timedelta(days=1)).isoformat()), some) == "late", "job_status: today defaults to the real date")
check(set(cap.JOB_STATES) == {"not_started", "active", "ready", "late", "closed", "unknown"}, "the six derived states")
no_work = S([{"id": "a", "label": "A", "req": False}])
check(cap.job_status(dict(opn), dict(cap.progress_counts(no_work), photos=0, answers=0), today) == "not_started"
      and cap.job_status(dict(opn), dict(cap.progress_counts(no_work), photos=1), today) == "ready",
      "job_status: with real activity counts an all-optional job is not 'ready' before anything is done")

sm = cap.schema_summary(cap.clean_schema(old.clean_schema(ct.building_template())))
check(sm["nodes"] > 5 and sm["repeats"] >= 2 and sm["depth"] >= 3 and sm["questions"] > 3 and sm["job_questions"] == 4 and sm["photos_max"] >= sm["photos_min"] > 0
      and sm["bytes"] < cap.MAX_SCHEMA_BYTES and sm["features"] == [], f"schema_summary: counts of a real template ({sm})")
tiny = S([{"id": "a", "label": "A", "photos": [1, 2]}, {"id": "r", "label": "R", "repeat": {"min": 2, "max": 3}, "photos": [1, 2],
                                                         "q": [{"name": "x", "label": "X", "type": "info"}, {"name": "y", "label": "Y", "type": "text", "req": True}]}])
st_ = cap.schema_summary(tiny)
check(st_["nodes"] == 2 and st_["leaves"] == 2 and st_["repeats"] == 1 and st_["questions"] == 1 and st_["required_questions"] == 1
      and st_["photos_min"] == 1 + 2 and st_["photos_max"] == 2 + 6 and st_["depth"] == 1, f"schema_summary: repeats multiply photos, info rows are not questions ({st_})")
check(cap.schema_summary(s_nodes)["features"] == cap.schema_features(s_nodes), "schema_summary carries the features")

# clean_state with the new types
ts = S([{"id": "a", "label": "A", "photos": [1, 1], "q": [{"name": "at", "label": "At", "type": "time"}, {"name": "memo", "label": "Memo", "type": "longtext"},
                                                         {"name": "tip", "label": "Tip", "type": "info"}]}])
cs = cap.clean_state({"job": "JOB00009", "dev": "d1", "rev": 1, "t": 1,
                      "ans": {":a": {"at": ["07:45", 1], "memo": ["z" * 3000, 1], "tip": ["x", 1]}}}, ts)
check(cs["ans"][":a"] == {"at": ["07:45", 1], "memo": ["z" * 2000, 1]}, "clean_state: new types are cleaned, an info row holds nothing")

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
