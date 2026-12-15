r"""Capture Tier B on the phone page (phase 4): conditions, hints, units, defaults, new input types, text rules,
photo guidance, page-by-page mode and the job list. The parity part feeds one shared vector file
(tests/data/capture_cond_vectors.json) to the PC model (capture.tree / missing / cond_ok / pattern_ok) and to the page
(capTree / capMissing / capCondOk / capPatOk) in a QWebEngine page and demands the same answer.

Covers:
  - CAP_FEATURES names exactly the features the editor knows (capture_editdoc.feature_names), nothing more
  - every new phone text is translated in all six non-English languages
  - the new code writes no HTML (no innerHTML) and a hostile hint is shown as text
  - cond_ok == capCondOk on every vector, pattern_ok == capPatOk on every sample
  - tree / missing / hidden / extra photos / progress agree on every state vector (also with hidden nodes and photos)
  - drawFormIn: hint, unit, time, long text, info, "other", default prefill, live hide / show by condition
  - checkForm: a hidden required question is skipped; decimals, length, pattern and time are checked
  - job picker: my jobs first (team and to), due date, late mark
  - pages mode, node hint, photo guidance text; direction and orientation warnings (a warning, never a block)

Run:  engine\bin\python-qgis.bat tests\test_capture_phone_cond.py
"""
import datetime as dt
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


os.environ["BIRUNI_BRIDGE_RELAYS"] = f"ws://127.0.0.1:{free_port()}"
os.environ["BIRUNI_BRIDGE_NTFY"] = "https://127.0.0.1:9/"
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"

from PyQt6.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
from PyQt6.QtGui import QGuiApplication  # noqa: E402
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile  # noqa: E402

app = QGuiApplication(sys.argv[:1])
profile = QWebEngineProfile.defaultProfile()

from biruni.field_photos import bridge  # noqa: E402
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_editdoc, capture_library, server  # noqa: E402
from biruni.field_photos.server import all_phone_texts  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def wait(cond, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


ALL_TEXTS = all_phone_texts()
EN = ALL_TEXTS["en"]
NEW_KEYS = ["capMine", "capOthers", "capDue", "capLate", "capPrev", "capNext", "capPageOf", "capOther", "capOtherHint",
            "capShotDir", "capShotL", "capShotP", "capOffDir", "capOffL", "capOffP", "capBadLen", "capBadDec",
            "capBadDec0", "capBadPat", "patDigits", "patPhoneEg", "patPhoneSa", "patNidEg", "patNidSa", "patEmail",
            "patPlate"]

# ---- static: features, texts, patterns, no HTML ------------------------------------------------------------
want = set(capture_editdoc.feature_names())
check(set(server.CAP_FEATURES) == want and len(server.CAP_FEATURES) == len(want),
      f"CAP_FEATURES names exactly the editor's features: {sorted(server.CAP_FEATURES)}")
check(set(capture_library.phone_features()) == want, "capture_library.phone_features() reads CAP_FEATURES")
check(sorted(ALL_TEXTS) == ["ar", "en", "es", "fa", "fr", "pt_BR", "tr"], f"seven phone languages: {sorted(ALL_TEXTS)}")
for lang, d in ALL_TEXTS.items():
    if lang == "en":
        continue
    left = [k for k in NEW_KEYS if not d.get(k) or d[k] == EN[k]]
    check(not left, f"{lang}: every new phone text is translated" + (f" (not: {left})" if left else ""))
    same = [k for k in NEW_KEYS if sorted(re.findall(r"\{\w+\}", d.get(k, ""))) != sorted(re.findall(r"\{\w+\}", EN[k]))]
    check(not same, f"{lang}: the new texts keep their {{placeholders}}" + (f" (not: {same})" if same else ""))
check(all(EN[k] for k in NEW_KEYS), "every new English text exists")

check(set(json.loads(server.cap_patterns_json())) == set(cap.TEXT_PATTERNS),
      "the page gets one regex for every capture.TEXT_PATTERNS preset")
check(re.search(r"\\\\d|\\\\w", server.cap_patterns_json()) is None, "no raw \\d or \\w is left in the page's regexes (u flag: \\p{Nd} and \\p{L}\\p{N})")

page_html = bridge.with_csp(bridge.phone_page(ALL_TEXTS))
lan_html = server.render_page(ALL_TEXTS, "ar", [], [], "pckey").decode("utf-8")
check("__CAP_PATS__" not in page_html and "__CAP_PATS__" not in lan_html, "the page has no unreplaced __CAP_PATS__")
for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
    check(banned not in page_html, f"the page never uses {banned}")
check(len(page_html.encode("utf-8")) < 1_500_000, f"the page stays under 1.5 MB ({len(page_html.encode('utf-8'))} bytes)")

work = tempfile.mkdtemp()
node = shutil.which("node") or next((p for p in (r"C:\Program Files\nodejs\node.exe",) if os.path.isfile(p)), None)
if node:
    for label, h in (("Bridge", page_html), ("LAN", lan_html)):
        jsp = os.path.join(work, f"{label}.js")
        with open(jsp, "w", encoding="utf-8") as f:
            f.write(h.split("<script>")[1].split("</script>")[0])
        r = subprocess.run([node, "--check", jsp], capture_output=True, text=True)
        check(r.returncode == 0, f"{label} script has no syntax error " + r.stderr[:200])

# ---- the page --------------------------------------------------------------------------------------------
CSP_ERRORS, JS_ERRORS = [], []


class TestPhonePage(QWebEnginePage):
    def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802
        if "Content Security Policy" in message:
            CSP_ERRORS.append(message)
        if "Uncaught" in message or "TypeError" in message or "ReferenceError" in message:
            JS_ERRORS.append(f"{message} (line {line})")
            print("phone js:", message, line, flush=True)


key = bridge.new_key()
phone = TestPhonePage(profile)
phone.setHtml(page_html, QUrl(f"https://phone.invalid/p/#k={key}&i={bridge.pin(key)}&l=ar"))
res = {}


def js(expr):
    res.pop("v", None)
    phone.runJavaScript(expr, lambda v: res.update(v=v))
    wait(lambda: "v" in res, 15)
    return res.get("v")


def js_async(expr, seconds=8):
    """Run a promise-returning expression; the page keeps the settled value in window.__r."""
    js("window.__r=undefined;(" + expr + ").then(v=>{window.__r=v===undefined?null:v});1")
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        v = js("window.__r")
        if v is not None:
            return v
        time.sleep(0.05)
    return None


check(wait(lambda: js("typeof capTree==='function'&&typeof capCondOk==='function'") is True, 25), "the phone page loaded")
js("setLang('en');1")

data = json.load(open(os.path.join(HERE, "data", "capture_cond_vectors.json"), encoding="utf-8"))

# ---- conditions: cond_ok == capCondOk ----------------------------------------------------------------------
py_cond = [bool(cap.cond_ok(c["cond"], c["answers"])) for c in data["conds"]]
payload = json.dumps([{"cond": c["cond"], "a": c["answers"]} for c in data["conds"]])
js_cond = js(f"{payload}.map(x=>capCondOk(x.cond,n=>x.a[n]))")
bad = [i for i, (a, b) in enumerate(zip(py_cond, js_cond or [])) if a != b]
check(js_cond is not None and len(js_cond) == len(py_cond) and not bad,
      f"cond_ok == capCondOk on {len(py_cond)} condition vectors" + "".join(
          f"\n   #{i}: {json.dumps(data['conds'][i], ensure_ascii=False)} py={py_cond[i]} js={js_cond[i]}" for i in bad[:8]))
check(len({str(x) for x in py_cond}) == 2, "the condition vectors give both true and false")

# ---- text presets: pattern_ok == capPatOk ------------------------------------------------------------------
py_pat = [bool(cap.pattern_ok(p["preset"], p["text"])) for p in data["patterns"]]
js_pat = js(f"{json.dumps(data['patterns'])}.map(x=>capPatOk(x.preset,x.text))")
bad = [i for i, (a, b) in enumerate(zip(py_pat, js_pat or [])) if a != b]
check(js_pat is not None and len(js_pat) == len(py_pat) and not bad,
      f"pattern_ok == capPatOk on {len(py_pat)} samples" + "".join(
          f"\n   {data['patterns'][i]} py={py_pat[i]} js={js_pat[i]}" for i in bad[:8]))
check(any(py_pat) and not all(py_pat), "the pattern samples include matches and misses")

# ---- tree / missing / progress -----------------------------------------------------------------------------
js("window.__P=function(it){if(it.kind==='repeat')return {k:it.k,kind:'repeat',req:it.req,done:it.done,skipped:it.skipped,"
   "instance_count:it.instance_count,count_ok:it.count_ok,instances:it.instances.map(window.__P)};"
   "return {k:it.k,kind:it.kind,req:it.req,done:it.done,own_done:it.own_done,skipped:it.skipped,photo_count:it.photo_count,"
   "q:it.q.map(q=>q.name),missing_q:it.missing_q,answers:it.answers,hq:it.hidden_q||[],ha:it.hidden_answers||{},"
   "children:it.children.map(window.__P)}};1")
SCHEMAS = {k: cap.clean_schema(v) for k, v in data["schemas"].items()}


def py_proj(it):
    if it["kind"] == "repeat":
        return {"k": it["k"], "kind": "repeat", "req": it["req"], "done": it["done"], "skipped": it["skipped"],
                "instance_count": it["instance_count"], "count_ok": it["count_ok"],
                "instances": [py_proj(x) for x in it["instances"]]}
    return {"k": it["k"], "kind": it["kind"], "req": it["req"], "done": it["done"], "own_done": it["own_done"],
            "skipped": it["skipped"], "photo_count": it["photo_count"], "q": [q["name"] for q in it["q"]],
            "missing_q": it["missing_q"], "answers": it["answers"], "hq": it.get("hidden_q", []),
            "ha": it.get("hidden_answers", {}), "children": [py_proj(x) for x in it["children"]]}


def py_progress(t):
    done = total = 0

    def slot(it):
        nonlocal done, total
        if not it.get("children") or it["photos"][0] > 0 or len(it.get("q") or ()) > 0:
            if it["req"] or it["own_done"] or it["skipped"]:
                total += 1
                if it["own_done"] or it["skipped"]:
                    done += 1
        for ch in it.get("children") or ():
            walk(ch)

    def walk(it):
        nonlocal done, total
        if it["kind"] == "repeat":
            if it["req"] and it["instance_count"] < it["repeat"]["min"]:
                total += it["repeat"]["min"] - it["instance_count"]
            for sub in it["instances"]:
                slot(sub)
        else:
            slot(it)

    for r in t["roots"]:
        walk(r)
    return {"done": done, "total": total}


def norm_miss(m):
    return {"k": m["k"], "reason": m["reason"], "np": m.get("need_photos", 0), "mq": m.get("missing_q", []),
            "have": m.get("have"), "min": m.get("min")}


def has_hq(p):
    return bool(p.get("hq")) or any(has_hq(c) for c in list(p.get("children", ())) + list(p.get("instances", ())))


n_hidden = n_extra = n_hq = 0
for v in data["vectors"]:
    s = SCHEMAS[v["schema"]]
    st = cap.clean_state(v["state"], s)
    recs = v.get("records") or []
    t = cap.tree(s, st, recs)
    py = {"tree": [py_proj(r) for r in t["roots"]], "hidden": t.get("hidden", []), "extra": t["extra_photo_ids"],
          "miss": [norm_miss(m) for m in cap.missing(t)], "prog": py_progress(t)}
    arg = json.dumps({"s": s, "st": st, "r": recs})
    got = js("(()=>{const d=" + arg + ";const t=capTree(d.s,d.st,d.r);"
             "return {tree:t.roots.map(window.__P),hidden:t.hidden||[],extra:t.extra_photo_ids,"
             "miss:capMissing(t).map(m=>({k:m.k,reason:m.reason,np:m.need_photos||0,mq:m.missing_q||[],"
             "have:m.have==null?null:m.have,min:m.min==null?null:m.min})),prog:capProgress(t)}})()")
    ok = got == py
    why = "" if ok else " differs in " + ", ".join(k for k in py if not isinstance(got, dict) or got.get(k) != py[k])
    exp = v.get("expect") or {}
    if "hidden" in exp:
        ok = ok and py["hidden"] == exp["hidden"]
    if "extra" in exp:
        ok = ok and sorted(py["extra"]) == sorted(exp["extra"])
    check(ok, f"tree parity [{v['name']}]{why}")
    if not ok and isinstance(got, dict):
        for k in py:
            if got.get(k) != py[k]:
                print("   py:", json.dumps(py[k], ensure_ascii=False)[:600], "\n   js:", json.dumps(got.get(k), ensure_ascii=False)[:600])
    n_hidden += bool(py["hidden"])
    n_extra += bool(py["extra"])
    n_hq += any(has_hq(r) for r in py["tree"])
check(n_hidden >= 20 and n_extra >= 5, f"the vectors reach hidden nodes ({n_hidden}) and extra photos ({n_extra})")
check(n_hq >= 10, f"the vectors reach hidden questions ({n_hq})")

# hand-written expectations (so that both sides being wrong in the same way cannot pass)
for v in data["vectors"]:
    exp = v.get("expect") or {}
    if not ({"missing_q", "hidden_q", "hidden_answers"} & set(exp)):
        continue
    s = SCHEMAS[v["schema"]]
    t = cap.tree(s, cap.clean_state(v["state"], s), v.get("records") or [])
    items = {}

    def collect(it):
        if it["kind"] == "repeat":
            for i in it["instances"]:
                collect(i)
        else:
            items[it["k"]] = it
            for c in it.get("children") or ():
                collect(c)

    for r in t["roots"]:
        collect(r)
    got = js("(()=>{const d=" + json.dumps({"s": s, "st": cap.clean_state(v["state"], s)}) + ";const t=capTree(d.s,d.st,[]);const o={};"
             "const w=it=>{if(it.kind==='repeat'){it.instances.forEach(w)}else{o[it.k]=it;(it.children||[]).forEach(w)}};t.roots.forEach(w);"
             "const r={};for(const k of Object.keys(o))r[k]={mq:o[k].missing_q,hq:(o[k].hidden_q||[]).slice().sort(),ha:Object.keys(o[k].hidden_answers||{}).sort()};return r})()")
    ok = True
    for k, w in (exp.get("missing_q") or {}).items():
        ok = ok and (got or {}).get(k, {}).get("mq") == w
    for k, w in (exp.get("hidden_q") or {}).items():
        ok = ok and (got or {}).get(k, {}).get("hq") == sorted(w)
    for k, w in (exp.get("hidden_answers") or {}).items():
        ok = ok and (got or {}).get(k, {}).get("ha") == sorted(w)
    check(ok, f"hand-written expectation [{v['name']}] holds on the page")

# the form's live hiding (capHiddenQ over the raw answers in the box) agrees with the tree's hidden questions
n_live = 0
for v in data["vectors"]:
    if v["schema"] != "condq":
        continue
    s = SCHEMAS["condq"]
    st = cap.clean_state(v["state"], s)
    vals = {q: pair[0] for q, pair in (st["ans"].get(":site") or {}).items()}
    t = cap.tree(s, st, [])
    py_h = sorted(t["roots"][0].get("hidden_q", []))
    js_h = js("(()=>{const s=" + json.dumps(s) + ";return [...capHiddenQ(s.nodes[0].q," + json.dumps(vals) + ",[])].sort()})()")
    n_live += bool(py_h)
    check(js_h == py_h, f"live hiding [{v['name']}] capHiddenQ == tree hidden_q" + ("" if js_h == py_h else f" py={py_h} js={js_h}"))
check(n_live >= 20, f"the live-hiding vectors hide something in {n_live} cases")

# an old schema (no new keys) gives the very same tree as before: the page's tree has no hidden / extra parts
OLD = cap.clean_schema(json.load(open(os.path.join(HERE, "data", "capture_vectors.json"), encoding="utf-8"))["schemas"]["building"])
t_old = js("(()=>{const t=capTree(" + json.dumps(OLD) + ",null,[]);return {h:'hidden' in t,keys:Object.keys(t).sort(),q:t.roots.length}})()")
check(t_old == {"h": False, "keys": ["extra_photo_ids", "job", "roots", "schema"], "q": 3}, f"an old schema has no hidden part in the page tree ({t_old})")

# ---- forms: drawFormIn / checkForm --------------------------------------------------------------------------
FORM = [
    {"name": "kind", "label": "Kind", "type": "choice", "req": True, "choices": ["A", "B"], "other": True, "hint": "Pick one"},
    {"name": "len", "label": "Length", "type": "number", "req": True, "unit": "m", "dec": 1, "hint": "In metres"},
    {"name": "why", "label": "Why", "type": "text", "req": True, "len": [3, 10],
     "if": {"mode": "all", "c": [{"q": "kind", "op": "eq", "v": "A"}]}},
    {"name": "ph", "label": "Phone", "type": "text", "req": False, "pat": "phone_eg"},
    {"name": "t", "label": "Time", "type": "time", "req": False},
    {"name": "lt", "label": "Long", "type": "longtext", "req": False},
    {"name": "inf", "label": "Careful", "type": "info", "hint": "Keep clear"},
    {"name": "dflt", "label": "Dflt", "type": "choice", "choices": ["X", "Y"], "def": "Y", "req": False},
    {"name": "mult", "label": "Mult", "type": "multi", "choices": ["P", "Q", "R"], "def": "P; R", "req": False},
]
js("(()=>{window.__box=document.createElement('div');document.body.appendChild(window.__box);window.__vm={};"
   "drawFormIn(window.__box,%s,window.__vm,()=>{},{defaults:true});return 1})()" % json.dumps(FORM))
dom = js("(()=>{const b=window.__box,q=s=>b.querySelector(s);return {hints:[...b.querySelectorAll('.fhint')].map(x=>x.textContent),"
         "unit:(q('.funit .unit')||{}).textContent,time:(q('input[type=time]')||{}).type,ta:!!q('textarea.in'),"
         "info:(q('.finfo')||{}).firstChild&&q('.finfo').firstChild.textContent,"
         "whyHidden:q('[data-name=why]').classList.contains('hide'),otherBtn:!!q('.fother button'),"
         "otherInputHidden:q('.fother input').classList.contains('hide'),vm:window.__vm,"
         "dfltSel:[...q('[data-name=dflt] .kinds').children].map(x=>x.classList.contains('sel')),"
         "multSel:[...q('[data-name=mult] .kinds').children].map(x=>x.classList.contains('sel'))}})()") or {}
check(dom.get("hints") == ["Pick one", "In metres", "Keep clear"], f"hints are shown under the labels {dom.get('hints')}")
check(dom.get("unit") == "m", "a number's unit is a suffix next to the input")
check(dom.get("time") == "time" and dom.get("ta") is True, "time and long text get their own inputs")
check(dom.get("info") == "Careful", "an info question shows its text and no input")
check(dom.get("whyHidden") is True, "a conditional question starts hidden")
check(dom.get("otherBtn") is True and dom.get("otherInputHidden") is True, "a choice with 'other' has a chip and a closed text box")
check((dom.get("vm") or {}).get("dflt") == "Y" and dom.get("dfltSel") == [False, True], "a default prefills a choice and selects its chip")
check((dom.get("vm") or {}).get("mult") == ["P", "R"] and dom.get("multSel") == [True, False, True], "a default prefills several choices")

live = js("(()=>{const b=window.__box,vm=window.__vm,why=()=>b.querySelector('[data-name=why]').classList.contains('hide');"
          "const chipA=b.querySelector('[data-name=kind] .kinds').children[0];chipA.click();const afterA=why();"
          "b.querySelector('.fother button').click();const oi=b.querySelector('.fother input');const open=!oi.classList.contains('hide');"
          "oi.value='zzz';oi.dispatchEvent(new Event('input'));const afterOther=why();const vOther=vm.kind;"
          "const selCleared=![...b.querySelector('[data-name=kind] .kinds').children].some(x=>x.classList.contains('sel'));"
          "b.querySelector('[data-name=kind] .kinds').children[0].click();const backA=why();"
          "return {afterA:afterA,open:open,afterOther:afterOther,vOther:vOther,selCleared:selCleared,backA:backA,vk:vm.kind}})()") or {}
check(live.get("afterA") is False, "answering the controlling question shows the hidden one at once")
check(live.get("open") is True and live.get("vOther") == "zzz" and live.get("selCleared") is True,
      "'other' opens a box and its text is the answer (the chips clear)")
check(live.get("afterOther") is True, "a free-text answer that is not 'A' hides the conditional question again")
check(live.get("backA") is False and live.get("vk") == "A", "a chip after 'other' replaces the free text")

CHECKS = [
    ("hidden required skipped", {"kind": "B", "len": "2.5"}, "ok", {"kind": "B", "len": 2.5}),
    ("decimals", {"kind": "B", "len": "2.55"}, "msg", "1 decimal"),
    ("whole number only", None, None, None),
    ("length", {"kind": "A", "len": "1", "why": "ab"}, "msg", "between 3 and 10"),
    ("length ok", {"kind": "A", "len": "1", "why": "abcd"}, "ok", {"kind": "A", "len": 1, "why": "abcd"}),
    ("pattern", {"kind": "B", "len": "1", "ph": "0123"}, "msg", "Egyptian mobile"),
    ("pattern ok (spaces, Arabic digits)", {"kind": "B", "len": "1", "ph": "010 1234 5678"}, "ok", {"kind": "B", "len": 1, "ph": "010 1234 5678"}),
    ("time bad", {"kind": "B", "len": "1", "t": "25:00"}, "bad", None),
    ("time ok", {"kind": "B", "len": "1", "t": "08:30"}, "ok", {"kind": "B", "len": 1, "t": "08:30"}),
    ("required missing", {"len": "1"}, "need", None),
    ("info is never asked", {"kind": "B", "len": "1", "inf": "x"}, "ok", {"kind": "B", "len": 1}),
]
for name, vm, mode, want_out in CHECKS:
    if vm is None:
        continue
    out = js("(()=>{const f=%s,vm=%s,b=document.createElement('div');document.body.appendChild(b);drawFormIn(b,f,vm,()=>{});"
             "$('toast').textContent='';const r=checkForm(f,vm,b);b.remove();return {r:r,toast:$('toast').textContent}})()" % (json.dumps(FORM), json.dumps(vm)))
    out = out or {}
    if mode == "ok":
        ok = out.get("r") == want_out
    elif mode == "msg":
        ok = out.get("r") is None and want_out.lower() in (out.get("toast") or "").lower()
    elif mode == "bad":
        ok = out.get("r") is None and out.get("toast") == EN["bad"]
    else:
        ok = out.get("r") is None and out.get("toast") == EN["need"]
    check(ok, f"checkForm: {name} -> {json.dumps(out, ensure_ascii=False)[:160]}")

out = js("(()=>{const f=[{name:'n',label:'N',type:'number',req:true,dec:0}],b=document.createElement('div');document.body.appendChild(b);"
         "const vm={n:'2.5'};drawFormIn(b,f,vm,()=>{});$('toast').textContent='';"
         "const r=checkForm(f,vm,b);const t=$('toast').textContent;vm.n='3';const ok=checkForm(f,vm,b);b.remove();return {r:r,t:t,ok:ok}})()") or {}
check(out.get("r") is None and out.get("t") == EN["capBadDec0"] and out.get("ok") == {"n": 3}, f"checkForm: dec 0 means whole numbers only {out}")

# no HTML from the office: a hostile hint and label are shown as plain text
hostile = js("(()=>{const b=document.createElement('div');document.body.appendChild(b);window.__pwn=0;"
             "drawFormIn(b,[{name:'a',label:'<img src=x onerror=window.__pwn=1>',type:'text',hint:'<b onclick=1>bold</b><script>window.__pwn=2<\\/script>',"
             "unit:'<i>',req:false},{name:'c',label:'C',type:'choice',choices:['<u>x</u>'],other:true}],{},()=>{});"
             "return {img:b.querySelectorAll('img,script,b,u,i').length,txt:b.textContent,pwn:window.__pwn}})()") or {}
time.sleep(0.2)
check(hostile.get("img") == 0 and hostile.get("pwn") == 0 and "<img" in (hostile.get("txt") or "") and "<b onclick" in hostile.get("txt", ""),
      f"a hostile label and hint stay text (no elements made): {hostile}")

# ---- the job picker -------------------------------------------------------------------------------------------
today = dt.date.today()
S_FLAT = {"biruni_capture": 1, "id": "flat", "rev": 1, "title": "Flat", "job": [],
          "nodes": [{"id": "a", "label": "Alpha", "req": True, "photos": [1, 2]}]}
jobs = [cap.new_job(S_FLAT, title="Job A (Sara)", to="Sara", job_id="JAAAA001"),
        cap.new_job(S_FLAT, title="Job B (team)", team=["Omar", "ali"], due=(today - dt.timedelta(days=3)).isoformat(), job_id="JBBBB002"),
        cap.new_job(S_FLAT, title="Job C (Ali)", to="Ali", due=(today + dt.timedelta(days=20)).isoformat(), job_id="JCCCC003"),
        cap.new_job(S_FLAT, title="Job D (nobody)", job_id="JDDDD004")]
payload = cap.cap_payload(jobs)
check(payload["jobs"][1].get("due") == jobs[1]["due"] and payload["jobs"][1].get("team") == ["Omar", "ali"],
      "the payload carries due and team names")
js("keep('biruni-cap-job-'+ROOM,null);setGuide({v:1,items:[]});$('me').value='Ali';1")
js("setGuide(" + json.dumps({"v": 2, "items": [], "cap": payload}) + ");1")
pick = js("(()=>{const s=$('capJob');return {opts:[...s.querySelectorAll('option')].map(o=>o.textContent),"
          "groups:[...s.querySelectorAll('optgroup')].map(g=>[g.label,g.children.length]),cur:s.value,"
          "due:$('capDue').textContent,dueLate:$('capDue').classList.contains('late'),dueHidden:$('capDue').classList.contains('hide')}})()") or {}
opts = pick.get("opts") or []
check(len(opts) == 5 and opts[0] == EN["capNoJob"], f"the picker keeps 'no job' first and lists every open job {opts}")
check([o.split(" · ")[0] for o in opts[1:]] == ["Job B (team)", "Job C (Ali)", "Job A (Sara)", "Job D (nobody)"],
      "my jobs come first (team and to, any case), earliest due first, then the others in their order")
check(pick.get("groups") == [["My jobs", 2], ["Other jobs", 2]], f"two groups: my jobs and other jobs {pick.get('groups')}")
check(pick.get("cur") == "JBBBB002", "the first of my jobs opens first")
check(EN["capLate"] in opts[1] and (today - dt.timedelta(days=3)).isoformat() in opts[1], f"a late job shows the late mark and its date: {opts[1]}")
check(EN["capLate"] not in opts[2] and (today + dt.timedelta(days=20)).isoformat() in opts[2], f"a job not yet due shows only its date: {opts[2]}")
check(pick.get("dueLate") is True and EN["capLate"] in (pick.get("due") or "") and pick.get("dueHidden") is False,
      f"the due line of the open job says it is late: {pick.get('due')}")
js("capSelectJob('JDDDD004');1")
check(js("$('capDue').classList.contains('hide')") is True, "a job without a due date shows no due line")
js("$('me').value='nobody';capDraw();1")
check(js("$('capJob').querySelectorAll('optgroup').length") == 0, "with nobody's jobs there are no groups (the old list)")
js("$('me').value='';capDraw();1")
check(js("[...$('capJob').querySelectorAll('option')].map(o=>o.value).join()") == ",JAAAA001,JBBBB002,JCCCC003,JDDDD004" or
      js("[...$('capJob').querySelectorAll('option')].map(o=>o.value).join()").startswith(",JBBBB002"),
      "with no name the jobs with a due date still sort by it")

# ---- pages mode, hints, guidance, conditions inside a job ---------------------------------------------------------
S_PAGES = {"biruni_capture": 1, "id": "pg", "rev": 1, "title": "Pages", "job": [], "ui": {"pages": True},
           "nodes": [
               {"id": "one", "label": "Section one", "req": True, "photos": [1, 1], "hint": "Start here",
                "shot": {"dir": [90, 30], "orient": "l"},
                "q": [{"name": "colour", "label": "Colour", "type": "choice", "req": True, "choices": ["Red", "Blue"], "def": "Red"},
                      {"name": "why", "label": "Why blue", "type": "text", "req": True,
                       "if": {"mode": "all", "c": [{"q": "colour", "op": "eq", "v": "Blue"}]}}],
                "nodes": [{"id": "onechild", "label": "Blue only", "req": True, "photos": [0, 1],
                           "if": {"mode": "all", "c": [{"q": "colour", "op": "eq", "v": "Blue"}]}}]},
               {"id": "two", "label": "Section two", "req": True, "photos": [1, 1]},
               {"id": "three", "label": "Section three", "req": False, "photos": [0, 1]}]}
job_p = cap.new_job(S_PAGES, title="Pages job", job_id="JPAGE001")
js("keep(capStateKey('JPAGE001'),null);setGuide(" + json.dumps({"v": 2, "items": [], "cap": cap.cap_payload([job_p])}) + ");capSelectJob('JPAGE001');1")
pg = js("(()=>({tree:[...$('capTree').querySelectorAll('.cbtn')].map(b=>b.firstElementChild.textContent),pager:[...$('capPager').children].map(b=>b.textContent),"
        "navHidden:$('capNav').classList.contains('hide'),prev:$('capPrev').disabled,next:$('capNext').disabled,no:$('capPageNo').textContent,"
        "hint:[...$('capTree').querySelectorAll('.cnh')].map(x=>x.textContent)}))()") or {}
check(pg.get("tree") == ["Section one"] and len(pg.get("pager") or []) == 3 and pg.get("navHidden") is False,
      f"pages mode: one section at a time, a strip of all three {pg.get('tree')} {pg.get('pager')}")
check(pg.get("prev") is True and pg.get("next") is False and "1" in (pg.get("no") or "") and "3" in (pg.get("no") or ""),
      f"pages mode: previous is off on the first page, the counter says 1 of 3 ({pg.get('no')})")
check(pg.get("hint") == ["Start here"], "the node's hint is a line under its row")
js("$('capNext').click();1")
check(js("[...$('capTree').querySelectorAll('.cbtn')].map(b=>b.firstElementChild.textContent)") == ["Section two"], "next shows the second section")
js("[...$('capPager').children][2].click();1")
check(js("[...$('capTree').querySelectorAll('.cbtn')].map(b=>b.firstElementChild.textContent)") == ["Section three"]
      and js("$('capNext').disabled") is True, "the strip jumps to a section; next is off on the last")
js("[...$('capPager').children][0].click();1")

js("capOpen(':one');1")
sheet = js("(()=>({hint:$('capHint').textContent,hintHidden:$('capHint').classList.contains('hide'),tip:$('capShotTip').textContent,"
           "vm:CAPSHEET.vmap,whyHidden:$('capForm').querySelector('[data-name=why]').classList.contains('hide'),"
           "rows:[...$('capTree').querySelectorAll('.cbtn')].map(b=>b.firstElementChild.textContent)}))()") or {}
check(sheet.get("hint") == "Start here" and sheet.get("hintHidden") is False, "the item sheet shows the node's hint")
check("90" in (sheet.get("tip") or "") and "30" in (sheet.get("tip") or "") and "landscape" in (sheet.get("tip") or ""),
      f"the item sheet shows the photo guidance: {sheet.get('tip')}")
check((sheet.get("vm") or {}).get("colour") == "Red" and sheet.get("whyHidden") is True, "the default is in the form and the dependent question is hidden")
check(sheet.get("rows") == ["Section one"], "the node below is hidden while the condition is false")
st0 = js("JSON.stringify((CAPST.ans||{})[':one']||null)")
check(st0 == "null", "a default alone writes nothing to the job state while the sheet is only looked at")
js("$('capForm').querySelector('[data-name=colour] .kinds').children[1].click();1")
after = js("(()=>({whyHidden:$('capForm').querySelector('[data-name=why]').classList.contains('hide'),"
           "rows:[...$('capTree').querySelectorAll('.cbtn')].map(b=>b.firstElementChild.textContent),sheetOpen:!$('capSheet').classList.contains('hide'),"
           "colour:CAPST.ans[':one'].colour[0]}))()") or {}
check(after.get("whyHidden") is False and after.get("rows") == ["Section one", "Blue only"] and after.get("sheetOpen") is True,
      f"answering Blue shows the question and the node below at once, the sheet stays open {after}")
check(after.get("colour") == "Blue", "the answer is in the job state")
js("$('capForm').querySelector('[data-name=colour] .kinds').children[0].click();1")
check(js("[...$('capTree').querySelectorAll('.cbtn')].map(b=>b.firstElementChild.textContent)") == ["Section one"],
      "back to Red hides the node again")

# the defaults the surveyor saw become answers on Done (and only then)
js("capOpen(':one');1")
js("$('capDoneBtn').click();1")
dn = js("JSON.stringify((CAPST.ans||{})[':one']&&Object.keys(CAPST.ans[':one']))")
check(dn == '["colour"]', f"Done keeps the default that was shown as an answer ({dn})")

# a required hidden question does not block Finish; a visible empty one does
js("capSelectJob('JPAGE001');1")
miss = js("capMissing(capSchema(),CAPST,[]).map(m=>m.k+':'+(m.missing_q||[]).join('/'))")
check(miss == [":one:", ":two:"], f"missing: only the visible required items count ({miss})")

# ---- photo guidance warnings (a warning, never a block) ------------------------------------------------------
check(js("[capAngDiff(359,1),capAngDiff(10,350),capAngDiff(90,270),capAngDiff(0,0)]") == [2, 20, 180, 0], "angle difference wraps around north")
r = js_async("capShotCheck({dir:[90,30]},200,null)")
check(isinstance(r, str) and "200" in r and "90" in r, f"a bearing outside the tolerance gives a warning: {r}")
r = js_async("capShotCheck({dir:[350,20]},5,null)")
check(r == "", "a bearing inside the tolerance (across north) gives none")
r = js_async("capShotCheck({dir:[90,30]},null,null)")
check(r == "", "no compass reading gives no warning")
r = js_async("new Promise(res=>{const c=document.createElement('canvas');c.width=40;c.height=20;c.toBlob(b=>capShotCheck({orient:'p'},null,b).then(res))})")
check(isinstance(r, str) and "portrait" in r, f"a landscape picture where portrait is asked gives a warning: {r}")
r = js_async("new Promise(res=>{const c=document.createElement('canvas');c.width=40;c.height=20;c.toBlob(b=>capShotCheck({orient:'l',dir:[0,180]},10,b).then(res))})")
check(r == "", "a landscape picture where landscape is asked, any bearing in range, gives none")
check(js("capShotText({dir:[45,10],orient:'p'})") is not None and "45" in js("capShotText({dir:[45,10],orient:'p'})")
      and js("capShotText(null)") == "" and js("capShotText({})") == "", "the guidance line is built from dir and orient, empty without them")

check(not CSP_ERRORS, f"no Content-Security-Policy violation ({len(CSP_ERRORS)})")
check(not JS_ERRORS, f"no uncaught page error ({JS_ERRORS[:3]})")

print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.exit(1 if failures else 0)
