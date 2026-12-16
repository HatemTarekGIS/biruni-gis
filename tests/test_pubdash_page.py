"""The page that opens a published dashboard (pubmap/web/d/), in a real browser (QtWebEngine, offscreen): the numbers it
works out in the browser against the PC's own (data.Computer) for every filter, in a file with the rows and in a
totals-only file; the signature check (RFC 8032 vectors, small-order keys, the written-out fallback); opening again with
the computer off (the service worker); a phone's width; nothing blocked by the page's policy.

Run:  engine\\bin\\python-qgis.bat tests\\test_pubdash_page.py     (BIRUNI_SHOTS=<folder> to also take pictures)
"""
import json
import os
import subprocess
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


FILTERS = [{}, {"f1": ["North"]}, {"f1": ["North", "West"], "f2": ["Mona"]}, {"f2": ["Hadi"]}]
VECTORS = [   # RFC 8032 section 7.1: (public key, message, signature)
    ("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
]


# ---- the reader's browser, in a process of its own ------------------------------------------------------------------------
def page_main(base, fake, frag_rows, frag_totals, frag_bad, shots, out_json):
    c = lib.Chrome(420, 800, fake)
    res = {}
    snap = ("JSON.stringify(window.BiruniDash.state.data)")

    def look(frag):
        c.go(base + "d/#" + frag)
        ok = c.wait(lib.SHOWN)
        return ok

    def filtered(f):
        c.js("window.BiruniDash.onSend({t:'filter',values:%s})" % json.dumps({"f1": f.get("f1") or None, "f2": f.get("f2") or None}))
        c.pump(0.3)
        return json.loads(c.js(snap))

    for name, frag in (("rows", frag_rows), ("totals", frag_totals)):
        res[name + "_open"] = look(frag)
        res[name + "_hash"] = c.js("location.href")
        res[name + "_gate"] = c.js("document.getElementById('gHead').textContent+' / '+document.getElementById('gText').textContent")
        res[name + "_data"] = [filtered(f) for f in lib.FILTER_LIST]
        res[name + "_def"] = c.js("JSON.stringify(Object.keys(window.BiruniDash.state.widgets))")
        res[name + "_texts"] = c.js("document.body.innerText.length")
    # a click on a chip filters the page
    look(frag_rows)
    c.js("window.BiruniDash.onSend({t:'filter',values:{f1:null}})")
    res["chip"] = c.js("(()=>{const b=[...document.querySelectorAll('.chip')].find(x=>x.dataset.k==='North');if(!b)return false;b.click();return true})()")
    c.pump(0.4)
    res["chip_kpi"] = json.loads(c.js(snap)).get("kpi")
    # phone, desktop and wall: nothing sticks out of the screen, in both directions of writing
    def fits():
        return c.js("(()=>{const w=innerWidth,bad=[...document.querySelectorAll('body *')].filter(e=>{const r=e.getBoundingClientRect();"
                    "const cs=getComputedStyle(e);return r.width>0&&cs.visibility!=='hidden'&&cs.position!=='fixed'&&!e.closest('#sheet,#scrim,.hide,[hidden],.skip')&&!e.classList.contains('skip')&&(r.right>w+1||r.left<-1)});"
                    "return JSON.stringify({sw:document.documentElement.scrollWidth,w:w,bad:bad.slice(0,4).map(e=>e.tagName+'#'+e.id+'.'+e.className)})})()")

    for name, (w, h) in (("phone", (360, 780)), ("desk", (1280, 800)), ("wall", (1920, 1080))):
        c.resize(w, h)
        for lang in ("en", "ar"):
            look(frag_rows)
            c.js("window.BiruniDash.setLang(%s);window.BiruniDash.setTV(%s)" % (json.dumps(lang), "true" if name == "wall" else "false"))
            c.pump(0.5)
            res["fit_%s_%s" % (name, lang)] = fits()
            for mode in ("light", "dark"):
                c.js("window.BiruniDash.setTheme(%s)" % json.dumps("biruni-" + mode))
                if shots:
                    c.shot(os.path.join(shots, "d_%s_%s_%s.png" % (name, lang, mode)))
        c.js("window.BiruniDash.setTV(false)")
    c.resize(420, 800)
    c.js("window.BiruniDash.setLang('en');window.BiruniDash.setTheme('biruni-light')")
    # the signature check inside the page
    c.js("window.__v=null;import(%s).then(async m=>{const u=s=>m.unhex(s);const out=[];"
         "for(const [p,msg,sig] of %s)out.push([await m.verifyEd25519(u(p),u(sig),u(msg),false),await m.verifyEd25519(u(p),u(sig),u(msg),true),"
         "await m.verifyEd25519(u(p),u(sig),u(msg+(msg?'00':'01')),true)]);"
         "const z=new Uint8Array(32);z[0]=1;const t=new Uint8Array(64);out.push([m.smallOrder(z),m.smallOrder(u('d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a'))]);"
         "window.__v=out}).catch(e=>window.__v='err '+e)" % (json.dumps(base + "lib/bpack.mjs"), json.dumps(lib.VECTOR_ARGS)))
    c.wait("window.__v!==null", 60)
    res["sig"] = c.js("JSON.stringify(window.__v)")
    # a signed file whose tables do not match their sizes: the page opens, the widgets that read them say so, nothing crashes
    look(frag_bad)
    res["bad_open"] = c.js("!!window.ready")
    res["bad_data"] = json.loads(c.js(snap)).get("bar")
    res["bad_other"] = json.loads(c.js(snap)).get("kpi")
    # after the first opening it opens again with no computer behind it: the site and Google are both gone
    look(frag_rows)
    c.js("window.__sw=0;navigator.serviceWorker.ready.then(()=>caches.open('biruni-dash-shell-1')).then(x=>x.keys()).then(k=>{window.__sw=k.length})")
    c.wait("window.__sw>=6", 20)
    res["sw_cached"] = c.js("window.__sw")
    go_again = base + "d/#" + frag_rows
    c.go(go_again)
    c.wait(lib.SHOWN)
    res["sw_controlled"] = c.js("!!navigator.serviceWorker.controller")
    c.ctl("stop")
    c.go(go_again)
    res["offline_open"] = c.wait(lib.SHOWN, 30)
    res["offline_widgets"] = c.js("Object.keys(window.BiruniDash.state.widgets).length")
    c.js("window.BiruniDash.onSend({t:'filter',values:{f1:['North']}})")
    c.pump(0.4)
    res["offline_filter"] = json.loads(c.js(snap)).get("kpi")
    res["offline_gate_hidden"] = c.js("document.getElementById('gate').hidden")
    if shots:
        c.shot(os.path.join(shots, "d_offline.png"))
    res["all_logs"] = c.logs[:30]
    c.save(res, out_json)


lib.VECTOR_ARGS = VECTORS
lib.FILTER_LIST = FILTERS
if len(sys.argv) > 1 and sys.argv[1] == "--page":
    page_main(*sys.argv[2:])

fake = lib.start_google()
os.environ["BIRUNI_PUBMAP_API"] = fake

from qgis.core import QgsApplication, QgsProject, QgsSettings  # noqa: E402
from qgis.PyQt.QtCore import QSettings  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = root = tempfile.mkdtemp(prefix="pubdash_page_")
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, root)
app = QgsApplication([], True)
app.initQgis()
app.setOrganizationName("BiruniTest")
app.setApplicationName("pubdashpage")
check(root.replace("\\", "/").lower() in QgsSettings().fileName().replace("\\", "/").lower(), "settings of the test only")

from biruni.dashboard import data, model, pub_build, pub_pack  # noqa: E402
from biruni.pubmap import page  # noqa: E402

prj = QgsProject.instance()
zones, parcels = lib.make_layers(prj)
D = lib.make_dashboard(model, zones, parcels)
check(not model.validate(D), "the test dashboard is valid")

KEY, KEY2, SEED = bytes(range(32)), bytes(range(1, 33)), b"\x07" * 32
t0 = time.time()
rows = pub_build.build(D, KEY, SEED, "d_rows", 1, by="Test office", project=prj)
tot = pub_build.build(D, KEY2, SEED, "d_tot", 1, by="Test office", project=prj, totals_only=True)
print(f"built: rows {rows['size']:,} bytes, totals {tot['size']:,} bytes, {time.time() - t0:.2f} s", flush=True)
check(rows["mode"] == "rows" and tot["mode"] == "totals" and tot["k"] == 5, "both kinds of file are made")


def put(fid, blob):
    lib.G.files[fid] = {"data": blob, "rev": "r1", "name": "biruni-dash-x.bdash"}
    lib.G.perms[fid] = ["anyoneWithLink"]


put("file-rows-0001", rows["data"])
put("file-totals-001", tot["data"])
pub = rows["pub"][:32]
KEY3 = bytes(range(2, 34))
idx_, parts_ = pub_pack.unpack_dashboard(rows["data"], KEY)
xf_ = json.loads(__import__("gzip").decompress(parts_["xf.json.gz"]))
for dim in xf_["src"]["s1"]["dims"].values():
    dim["c"] = dim["c"][:-7]                          # too short: a table that does not match its size
parts_["xf.json.gz"] = __import__("gzip").compress(json.dumps(xf_).encode())
put("file-bad-000001", pub_pack.pack_dashboard(parts_, {"v": 1, "title": "Bad", "mode": "rows", "k": 0}, KEY3, SEED, "ab" * 16, 1))


def frag(fid, key=KEY):
    return pub_pack.link(key, rows["pub"], fid).split("#", 1)[1]


site = os.path.join(root, "site")
written = page.write_site(site)
check(all(os.path.exists(os.path.join(site, *x.split("/"))) for x in ("d/index.html", "d/page.js", "d/page.css", "d/boot.js", "d/engine.js", "d/sw.js", "lib/bpack.mjs")),
      "the site has the dashboard viewer")
lib.write_config(site, fake)
ws = lib.start_site(site, {"HEADERS": page.HEADERS, "DRIVE": page.DRIVE}, fake)


def stop():
    ws.shutdown()
    ws.server_close()
    lib.G.server.shutdown()
    lib.G.server.server_close()
    return {}


lib.G.ctl = {"stop": stop}
out = os.path.join(root, "page.json")
pr = subprocess.run([sys.executable, os.path.abspath(__file__), "--page", f"http://localhost:{ws.server_port}/", fake,
                     frag("file-rows-0001"), frag("file-totals-001", KEY2), frag("file-bad-000001", KEY3), os.environ.get("BIRUNI_SHOTS", ""), out], capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=600)
R = json.load(open(out, encoding="utf-8")) if os.path.exists(out) else {}
if not R:
    print(pr.stdout[-3000:], pr.stderr[-3000:])
g = R.get
check(g("rows_open") and g("totals_open"), "both files open in the page with the link alone")

card_all = {"hide": sorted(pub_build.hidden_fields(D, prj)), "widgets": "*"}
comp = data.Computer(D, prj)
ENGINE_IDS = ["kpi", "gauge", "spark", "line", "area", "bar", "pie", "gtable", "prog", "lead", "ratio", "owners", "flt", "flt2"]


def norm(x):
    """JSON's numbers are the same whether 5 or 5.0 (the browser has only one kind)."""
    if isinstance(x, dict):
        return {k: norm(v) for k, v in x.items()}
    if isinstance(x, list):
        return [norm(v) for v in x]
    return int(x) if isinstance(x, float) and x == int(x) else x


def same(a, b):
    return json.dumps(norm(a), sort_keys=True, ensure_ascii=False) == json.dumps(norm(b), sort_keys=True, ensure_ascii=False)


for n, f in enumerate(FILTERS):
    want = comp.compute(card_all, f)["widgets"]
    got = g("rows_data")[n]
    for wid in ENGINE_IDS:
        if wid not in want:
            continue
        w, h = want[wid], got.get(wid)
        if wid in ("kpi", "gauge", "ratio", "owners"):
            w = {k: v for k, v in w.items() if k not in ("prev", "delta")}
            h = {k: v for k, v in (h or {}).items() if k not in ("prev", "delta")}
        check(same(w, h), f"rows file, filter {n}: {wid} is what the PC works out" + ("" if same(w, h) else f"\n  PC {json.dumps(w)[:160]}\n  JS {json.dumps(h)[:160]}"))
    if n == 0:
        check("owner_name" not in json.dumps(g("rows_data")) and "SECRET" not in json.dumps(g("rows_data")), "no personal value in what the page shows")

# a totals-only file: the PC's numbers with k_min 5 (what the file may show), for filters that keep clear of the small groups
D5 = dict(D, k_min=5)
comp5 = data.Computer(D5, prj)
ign = {x["id"]: x for x in tot["listing"]["ignored"]}
print("charts that ignore a filter in the totals-only file:", sorted(ign), flush=True)
for n in (1, 2):
    want = comp5.compute(card_all, FILTERS[n])["widgets"]
    got = g("totals_data")[n]
    for wid in ENGINE_IDS:
        if wid not in want or wid in ign or wid in ("spark", "line", "area"):
            continue
        w, h = want[wid], got.get(wid)
        w = {k: v for k, v in w.items() if k not in ("prev", "delta")}
        h = {k: v for k, v in (h or {}).items() if k not in ("prev", "delta")}
        check(same(w, h), f"totals-only file, filter {n}: {wid} is what the PC works out" + ("" if same(w, h) else f"\n  PC {json.dumps(w)[:200]}\n  JS {json.dumps(h)[:200]}"))
check(g("bad_open") and g("bad_data") == {"error": "data"} and g("bad_other") == {"error": "data"}, "a signed file with tables that do not match their size: the widgets say so, the page does not crash")
bar0 = g("totals_data")[0]["bar"]["items"]
check(lib.RARE not in [i["key"] for i in bar0] and len(bar0) == 4, "the district with 3 parcels is not in the totals-only file's chart")
for name in ("phone", "desk", "wall"):
    for lang in ("en", "ar"):
        f = json.loads(g(f"fit_{name}_{lang}") or "{}")
        check(f and not f["bad"] and f["sw"] <= f["w"], f"{name}, {lang}: nothing sticks out of the screen ({f.get('sw')} of {f.get('w')} px)")
check(g("sw_controlled") and (g("sw_cached") or 0) >= 6, f"the page's own files are kept by the service worker ({g('sw_cached')} files)")
check(g("offline_open") and g("offline_widgets") == 16 and g("offline_gate_hidden") and (g("offline_filter") or {}).get("value") == 54,
      "with the site and Google both gone, it opens again and filters in the browser")
check(g("sig") == "[[true,true,false],[true,true,false],[true,false]]", "Ed25519: RFC 8032 vectors verify with WebCrypto and with the written-out fallback, an altered message does not, small-order keys are told apart")
check(g("logs") == [] and g("errors") == [], "nothing blocked by the page's policy, no error in the page")
check(g("chip") and (g("chip_kpi") or {}).get("value") == 54, "a tap on a chip filters the page")
print(json.dumps({k: v for k, v in R.items() if k not in ("rows_data", "totals_data")}, indent=1)[:2500])
print("\nFAILED: " + "; ".join(failures) if failures else "\nALL PASSED", flush=True)
os._exit(1 if failures else 0)
