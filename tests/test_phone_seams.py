r"""Phone page contract & seams tests (Task 00).

Checks:
- module split exports (JS, CSS, HTML, texts) and single inline <script> / <style>
- CSP SHA-256 hash matches inline script and style
- all phone hooks (the 14 of the first modules, plus the location-quality ones, plus the export / heading / quality
  seams of the field-four build) appear guarded with typeof <name> === 'function'
- IndexedDB durability 'strict' and non-discarding capture on low space
- barcode field type and cleaning in server.py and capture.py
- new optional photo meta keys (and the gq location-quality record) survive clean_meta and reach photos.jsonl
- gps schema object accepted on root and nodes, invalid values dropped
- PhotoServer.set_options reaches guide.opt (with nav defaulting to True)
- clean_hs accepts mem, bd, orph, ct, rv, ex and ignores unknown/invalid values
- LAN routes scan.js and zxing_reader.wasm return 404 when absent

Run:  engine\bin\python-qgis.bat tests\test_phone_seams.py
"""
import base64
import hashlib
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from biruni.field_photos import (  # noqa: E402
    bridge,
    capture,
    export_manifest,
    heading,
    page_avg,
    page_day,
    page_export,
    page_gnss,
    page_heading,
    page_nav,
    page_quality,
    page_safe,
    page_scan,
    photo_quality,
    server,
)

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---- 1. Module exports & single script/style + CSP hash --------------------------------------------------
for name, mod in (
    ("page_avg", page_avg),
    ("page_gnss", page_gnss),
    ("page_scan", page_scan),
    ("page_nav", page_nav),
    ("page_day", page_day),
    ("page_safe", page_safe),
    # the field-four seams: stubs until their packages land, but the shape is final
    ("page_export", page_export),
    ("page_heading", page_heading),
    ("page_quality", page_quality),
):
    check(
        isinstance(mod.JS, str) and isinstance(mod.CSS, str) and isinstance(mod.HTML, str)
        and callable(mod.texts) and isinstance(mod.texts(lambda s: s), dict),
        f"{name} exports JS, CSS, HTML strings and texts(tr) dict",
    )

check(
    all(callable(f) for f in (heading.clean_hd, heading.fields, photo_quality.clean_pq, photo_quality.label,
                              export_manifest.clean, export_manifest.take, export_manifest.status)),
    "the office-side seams heading, photo_quality and export_manifest export their final functions",
)

all_texts = server.all_phone_texts()
lan_html = server.render_page(
    all_texts,
    lang="en",
    kinds=("Pole",),
    form=({"label": "Asset tag", "type": "barcode", "req": True},),
    pckey="TESTKEY",
).decode("utf-8")
bridge_raw = bridge.phone_page(all_texts)
bridge_csp = bridge.with_csp(bridge_raw)

for label, html in (("server.PAGE", server.PAGE), ("LAN render_page", lan_html), ("Bridge with_csp", bridge_csp)):
    check(
        html.count("<script>") == 1 and html.count("</script>") == 1 and "<script " not in html,
        f"{label}: exactly one inline <script> block",
    )
    check(
        html.count("<style>") == 1 and html.count("</style>") == 1 and "<style " not in html,
        f"{label}: exactly one inline <style> block",
    )

# Verify CSP hashes match inline script and style bodies
script_body = bridge_csp.split("<script>", 1)[1].split("</script>", 1)[0]
style_body = bridge_csp.split("<style>", 1)[1].split("</style>", 1)[0]
exp_script_hash = "'sha256-" + base64.b64encode(hashlib.sha256(script_body.encode("utf-8")).digest()).decode("ascii") + "'"
exp_style_hash = "'sha256-" + base64.b64encode(hashlib.sha256(style_body.encode("utf-8")).digest()).decode("ascii") + "'"
m_csp = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">', bridge_csp)
csp_val = m_csp.group(1) if m_csp else ""
check(exp_script_hash in csp_val and f"script-src {exp_script_hash}" in csp_val,
      "Bridge CSP script-src SHA-256 matches inline <script>")
check(exp_style_hash in csp_val and f"style-src {exp_style_hash}" in csp_val,
      "Bridge CSP style-src SHA-256 matches inline <style>")

# Verify JS syntax with node if available
node = shutil.which("node") or next((p for p in (r"C:\Program Files\nodejs\node.exe",) if os.path.isfile(p)), None)
if node:
    tmp_dir = tempfile.mkdtemp(prefix="biruni_seams_js_")
    try:
        for label, html in (("LAN", lan_html), ("Bridge", bridge_csp)):
            jsp = os.path.join(tmp_dir, f"{label}.js")
            with open(jsp, "w", encoding="utf-8") as f:
                f.write(html.split("<script>", 1)[1].split("</script>", 1)[0])
            r = subprocess.run([node, "--check", jsp], capture_output=True, text=True)
            check(r.returncode == 0, f"{label} inline JS passes node --check {r.stderr[:160]}")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

# ---- 2. Guarded phone hooks & two fixes ------------------------------------------------------------------
HOOKS = (
    "avgOnFix",
    "avgMeta",
    "avgGate",
    "safePutFailed",
    "safeRescue",
    "safeSeq",
    "safeHs",
    "allRooms",
    "scanField",
    "scanCan",
    "scanStart",
    "scanStop",
    "navJob",
    "navActive",
    # the photo log (page_day.py): the three seams in the core, each a guarded, never-awaited call
    "dayAdd",
    "dayNote",
    "dayLabel",
    # location quality (page_gnss.py): called from the averaging, shift and photo code only when present
    "gqMeta",
    "gqHs",
    "gqEstimate",
    "gqSetEst",
    "gqMoving",
    "gqNoteMoved",
    "gqNativeLive",
    "gqRenderAvg",
    "gqTick",
    "gqAppEvent",
    "gqAppReady",
    # export, camera direction and picture quality (page_export.py, page_heading.py, page_quality.py)
    "xpStrip",
    "setXmCap",
    "hdgShow",
    "hdgShot",
    "hdgMeta",
    "pqGate",
    "pqAfter",
)
page_js = server.PAGE.split("<script>", 1)[1].split("</script>", 1)[0]
for hk in HOOKS:
    guarded = bool(re.search(rf"typeof\s+{re.escape(hk)}\s*===\s*'function'", page_js))
    check(guarded, f"hook {hk} appears guarded with typeof {hk} === 'function'")

# every module's markers were replaced by its script, and the core's retake helper is there
check(not re.search(r"/\*MOD:\w+\*/", page_js), "no /*MOD:...*/ marker is left in the composed page")
for mod_name, mod in (("export", page_export), ("heading", page_heading), ("quality", page_quality)):
    check(mod.JS.strip() in page_js, f"the {mod_name} module's script is inside the composed page")
check("function shotAgain(" in page_js, "the core helper shotAgain() is in the page")
check(re.search(r"j&&j\.xm===1&&typeof setXmCap==='function'", page_js) is not None
      and re.search(r"m&&m\.xm===1&&typeof setXmCap==='function'", bridge_raw) is not None,
      "alive() and the bridge hello turn on the xm:1 capability only through the guarded setXmCap")
check(bridge.RECV_JS.count("xm:1") >= 3, "the office's three bridge hello objects carry xm:1")

check("indexedDB.open('biruni-photos',1)" in page_js, "IndexedDB version remains 1")
check("{durability:'strict'}" in page_js, "tx() uses {durability:'strict'} for readwrite transactions")
check(
    "if(typeof checkStorageSpace==='function'&&!await checkStorageSpace(blob.size*2)){pending=null;return}" not in page_js,
    "low-space capture no longer discards just-taken photo",
)

# ---- 3. Barcode field type & cleaning in Python ----------------------------------------------------------
check("barcode" in server.FIELD_TYPES and "barcode" in capture.FIELD_TYPES,
      "barcode present in both server.FIELD_TYPES and capture.FIELD_TYPES")

bc_form_srv = server.clean_form([{"label": "Asset tag", "type": "barcode", "req": True}])
bc_form_cap = capture.clean_questions([{"label": "Asset tag", "type": "barcode", "req": True}])
check(bc_form_srv[0]["type"] == "barcode" and bc_form_cap[0]["type"] == "barcode",
      "clean_form and clean_questions preserve type='barcode'")

raw_code = "  ABC\x00123\tDEF\r\nGHI\x7f" + ("Z" * 300)
expected_code = ("ABC 123 DEF  GHI " + ("Z" * 300))[:250]
srv_vals = server.clean_values(bc_form_srv, {"asset_tag": raw_code})
cap_vals = capture.clean_values(bc_form_cap, {"asset_tag": raw_code})
check(
    srv_vals.get("asset_tag") == expected_code and cap_vals.get("asset_tag") == expected_code
    and len(srv_vals["asset_tag"]) == 250,
    "barcode cleaning replaces control chars with spaces, trims, and caps at 250 chars",
)
check(
    server.clean_values(bc_form_srv, {"asset_tag": "\x00\t\n\r"}) == {}
    and capture.clean_values(bc_form_cap, {"asset_tag": "\x00\t\n\r"}) == {},
    "control-character-only barcode value is dropped as empty",
)

# ---- 4. New optional photo meta keys & photos.jsonl ------------------------------------------------------
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
work = tempfile.mkdtemp(prefix="biruni_seams_")
try:
    good_meta = {
        "id": "seams-meta-0001",
        "lat": 30.0444,
        "lon": 31.2357,
        "acc": 4.2,
        "avg_n": 10,
        "avg_sd": 0.9,
        "avg_best": 1.8,
        "avg_dur": 19.5,
        "avg_raw": 14,
        "avg_m": "a",
        "avg_ok": False,
        "seq": 0,
        "gq": {"v": 1, "src": "web", "r68": 3.2, "r95": 6.4, "ne": 1.0, "rej": 0, "tilt": 8, "fl": ["moved"]},
    }
    cleaned = server.clean_meta(good_meta)
    check(
        cleaned.get("avg_best") == 1.8
        and cleaned.get("avg_dur") == 19.5
        and cleaned.get("avg_raw") == 14
        and cleaned.get("avg_m") == "a"
        and cleaned.get("avg_ok") is False
        and cleaned.get("seq") == 0,
        f"clean_meta preserves all 6 new optional photo meta keys ({cleaned})",
    )
    check(
        cleaned.get("gq") == {"v": 1, "src": "web", "r68": 3.2, "r95": 6.4, "ne": 1.0, "rej": 0, "tilt": 8, "fl": ["moved"]},
        f"clean_meta keeps the gq location-quality record ({cleaned.get('gq')})",
    )

    bad_meta = {
        "id": "seams-meta-0002",
        "lat": 30.0444,
        "lon": 31.2357,
        "avg_best": -2,
        "avg_dur": "fast",
        "avg_raw": 3.5,
        "avg_m": "z",
        "avg_ok": "yes",
        "seq": -1,
        "gq": {"v": 7, "src": "app"},
        # camera direction and picture quality: an unknown version is dropped whole, with every field derived from it
        "hd": {"v": 7, "m": 12.5, "k": "c"},
        "pq": {"v": 7, "r": "blur"},
    }
    cleaned_bad = server.clean_meta(bad_meta)
    check(
        all(k not in cleaned_bad for k in ("avg_best", "avg_dur", "avg_raw", "avg_m", "avg_ok", "seq", "gq")),
        "clean_meta drops invalid values for the 6 new meta keys and an unknown gq version",
    )
    check(
        all(k not in cleaned_bad for k in ("hd", "pq", "pq_r", "pq_s", *heading.AZ_KEYS)),
        "clean_meta drops an hd / pq record of an unknown version, and the fields derived from it",
    )

    store = server.PhotoStore(os.path.join(work, "photos"))
    rec, new = store.save(good_meta, JPEG)
    log_path = os.path.join(work, "photos", server.LOG_NAME)
    logged = json.loads(open(log_path, encoding="utf-8").read().splitlines()[0])
    check(
        new is True
        and logged.get("avg_best") == 1.8
        and logged.get("avg_dur") == 19.5
        and logged.get("avg_raw") == 14
        and logged.get("avg_m") == "a"
        and logged.get("avg_ok") is False
        and logged.get("seq") == 0
        and logged.get("gq", {}).get("r68") == 3.2,
        "new optional photo meta keys (and gq) reach photos.jsonl",
    )

    # ---- 5. gps schema cleaning --------------------------------------------------------------------------
    schema_in = {
        "id": "gps_test",
        "rev": 1,
        "title": "GPS test",
        "gps": {"avg": "auto", "n": 12, "t": 25, "sd": 1.5, "acc": 15.0, "extra": 99},
        "nodes": [
            {
                "id": "corner",
                "label": "Corner",
                "gps": {"avg": "req", "n": 60, "t": 120, "sd": 0.8, "acc": 8.0},
            },
            {
                "id": "bad_gps",
                "label": "Bad GPS",
                "gps": {"avg": "bogus", "n": 2, "t": 4, "sd": -1, "acc": 0},
            },
            {
                "id": "partial_gps",
                "label": "Partial GPS",
                "gps": {"avg": "opt", "n": 61, "t": 121, "sd": "nan", "acc": 20},
            },
        ],
    }
    s_clean = capture.clean_schema(schema_in)
    check(
        s_clean.get("gps") == {"avg": "auto", "n": 12, "t": 25, "sd": 1.5, "acc": 15.0},
        f"clean_schema keeps valid root gps and drops unknown keys ({s_clean.get('gps')})",
    )
    check(
        s_clean["nodes"][0].get("gps") == {"avg": "req", "n": 60, "t": 120, "sd": 0.8, "acc": 8.0},
        "clean_schema keeps valid node gps at range boundaries",
    )
    check("gps" not in s_clean["nodes"][1], "clean_schema drops node gps when all values are invalid")
    check(
        s_clean["nodes"][2].get("gps") == {"avg": "opt", "acc": 20.0},
        f"clean_schema drops only invalid fields inside partial gps ({s_clean['nodes'][2].get('gps')})",
    )
    check(capture.clean_schema(s_clean) == s_clean, "clean_schema with gps is idempotent")

    # ---- 6. clean_hs new heartbeat keys ------------------------------------------------------------------
    hs_ok = server.clean_hs({
        "d": "dev_seams_001",
        "q": [1, 2, 0, 0],
        "mem": 3,
        "bd": 1,
        "orph": 4,
        "ct": 25,
        "rv": 2,
        "ex": 7,
        "gc": 3,
        "unknown_key": 123,
    })
    check(
        hs_ok is not None
        and hs_ok.get("mem") == 3
        and hs_ok.get("bd") == 1
        and hs_ok.get("orph") == 4
        and hs_ok.get("ct") == 25
        and hs_ok.get("rv") == 2
        and hs_ok.get("ex") == 7
        and hs_ok.get("gc") == 3
        and "unknown_key" not in hs_ok,
        f"clean_hs accepts new heartbeat keys and ignores unknown keys ({hs_ok})",
    )
    hs_bad = server.clean_hs({
        "d": "dev_seams_002",
        "mem": -1,
        "bd": True,
        "orph": 1.5,
        "ct": "abc",
        "rv": -5,
        "ex": 10**12,
    })
    check(
        hs_bad is not None and all(k not in hs_bad for k in ("mem", "bd", "orph", "ct", "rv", "ex")),
        f"clean_hs drops invalid new heartbeat values ({hs_bad})",
    )

    # ---- 7. PhotoServer.set_options -> guide.opt & LAN routes scan.js / zxing_reader.wasm ----------------
    port = free_port()
    srv = server.PhotoServer(
        os.path.join(work, "srv_photos"),
        os.path.join(work, "certs"),
        all_texts,
        port=port,
        addresses=("127.0.0.1",),
        bind="127.0.0.1",
    )
    ctx = ssl._create_unverified_context()
    try:
        base = f"https://127.0.0.1:{port}/{srv.token}/"

        # Default options with gps and omitted nav -> nav defaults to True
        srv.set_options({"gps": {"avg": "auto", "n": 10, "t": 20, "sd": 2.0, "acc": 15.0, "bad": 1}})
        with urllib.request.urlopen(base + "guide", context=ctx, timeout=5) as resp:
            g1 = json.loads(resp.read().decode("utf-8"))
        check(
            g1.get("opt") == {"nav": True, "gps": {"avg": "auto", "n": 10, "t": 20, "sd": 2.0, "acc": 15.0}},
            f"set_options delivers guide.opt with default nav=True ({g1.get('opt')})",
        )

        # nav=False and invalid gps values dropped
        srv.set_options({"nav": False, "gps": {"avg": "nope", "n": 999}})
        with urllib.request.urlopen(base + "guide", context=ctx, timeout=5) as resp:
            g2 = json.loads(resp.read().decode("utf-8"))
        check(
            g2.get("opt") == {"nav": False},
            f"set_options updates guide.opt with nav=False and drops invalid gps ({g2.get('opt')})",
        )

        # the ping reply announces export manifests (xm:1) next to the older capability flags
        with urllib.request.urlopen(base + "ping", context=ctx, timeout=5) as resp:
            pong = json.loads(resp.read().decode("utf-8"))
        check(pong.get("xm") == 1 and pong.get("wk") == 1 and pong.get("ok") is True,
              f"the ping reply carries xm:1 and keeps wk:1 ({pong})")

        # LAN routes return 404 when vendor/zxing files are absent
        for route in ("scan.js", "zxing_reader.wasm"):
            zpath = os.path.join(ROOT, "app", "plugins", "biruni", "field_photos", "vendor", "zxing", route)
            if not os.path.exists(zpath):
                code = None
                try:
                    urllib.request.urlopen(base + route, context=ctx, timeout=5)
                except urllib.error.HTTPError as e:
                    code = e.code
                check(code == 404, f"LAN route /{route} returns 404 when file is absent (got {code})")
            else:
                check(True, f"LAN route /{route} skipped 404 check because vendor file already exists")
    finally:
        srv.stop()
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
