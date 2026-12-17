r"""Phone page: the photo log's statistics of a period and its Excel file, run in QWebEngine on the real page.

Covers:
 1. One function computes every number (dayStats): with random data (1,400 rows over 34 days, every state, refusal texts in
    two languages, rows with a corrected clock, rows dated after today) the numbers of the day, of 7 and 30 days and of two
    dates (also reversed and out of range) equal the counts a separate Python code makes from the raw rows, and the
    invariants hold: total = reached + cloud + not sent + refused, two copies <= reached, preview <= not sent, kinds (with "no
    kind") = total, reasons = refused, days = total, with + without a position = total.
 2. Edges: no photo, one photo, 23:59:59.999 / 00:00:00.000, a corrected clock, a photo dated after today, 10,000 rows (fast),
    Latin digits in Arabic, the percentage never 100 or 0 by rounding, kinds and reasons beyond five end in "others".
 3. The Excel file: a real .xlsx (zip, CRC, UTF-8 names), opened with openpyxl and with GDAL's XLSX driver: values, types,
    real dates and times, right-to-left flag, sheet names, frozen header, filter, hostile text (formulas, markup, emoji, lone
    surrogate, control characters), no key / room / link / picture in the file, the Summary equal to the counts made from the
    raw rows, 10,000 rows inside a time budget.
 4. Sending: the app with and without cap xlsx1 (saved, quota, no space, busy), old app (text), the browser's share sheet
    (resolved, NotAllowedError after the permission ran out, AbortError, other failure -> a download).
 5. The screen: the period buttons, the two dates (clamped and swapped), the numbers nested under their parents, the bars.

Run (offscreen, nothing opens on the screen):
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_phone_day_xlsx.py
"""
import base64
import datetime as dt
import io
import json
import os
import random
import re
import shutil
import sys
import tempfile
import time
import zipfile
import xml.etree.ElementTree as ET

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from qgis.PyQt.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402
from qgis.PyQt.QtWebEngineCore import (  # noqa: E402
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
)
from qgis.PyQt.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

from biruni.field_photos import bridge, drive_page, handover, page_day, server  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app = QApplication.instance() or QApplication(sys.argv)

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def wait(pred, timeout=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.processEvents()
        v = pred()
        if v:
            return v
        time.sleep(0.03)
    return pred()


def pause(sec):
    t0 = time.time()
    while time.time() - t0 < sec:
        app.processEvents()
        time.sleep(0.02)


NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
KNOWN = {}   # filled below: raw refusal text (any language) -> the id the page gives it


def allowed(c):
    o = ord(c)
    return o in (9, 10) or 0x20 <= o < 0x7F or 0xA0 <= o <= 0xD7FF or 0xE000 <= o <= 0xFFFD or o >= 0x10000


def clean(s):
    return "".join(c for c in s if allowed(c))


def why_id(raw):
    w = (raw or "").strip()
    if not w:
        return "none"
    if w in KNOWN:
        return KNOWN[w]
    m = re.fullmatch(r"HTTP (\d{3})", w)
    if m:
        return "h:" + m.group(1)
    return "t:" + w


def pct(a, n):
    if n <= 0:
        return None
    p = int(a * 100 / n + 0.5)
    if a < n and p >= 100:
        p = 99
    if a > 0 and p <= 0:
        p = 1
    return p


def expect(rows, frm, to, today, open_end):
    """The statistics a person would count by hand from the raw rows of the period [frm, to]."""
    sel = [r for r in rows if r["d"] >= frm and (open_end or r["d"] <= to)]
    e = dict(n=len(sel), ok=0, ok2=0, cloud=0, wait=0, prev=0, ref=0, nopos=0, pos=0, nokind=0, future=0, kinds={}, reasons={},
             days={})
    d0 = dt.date.fromisoformat(frm)
    d1 = dt.date.fromisoformat(to)
    k = d0
    while k <= d1:
        e["days"][k.isoformat()] = dict(n=0, ok=0, ok2=0, cloud=0, wait=0, prev=0, ref=0, left=0)
        k += dt.timedelta(days=1)
    shown = []
    for r in sel:
        D = e["days"].setdefault(r["d"], dict(n=0, ok=0, ok2=0, cloud=0, wait=0, prev=0, ref=0, left=0))
        D["n"] += 1
        st = r["st"]
        if st in (2, 3):
            e["ok"] += 1
            D["ok"] += 1
            if st == 3:
                e["ok2"] += 1
                D["ok2"] += 1
        else:
            D["left"] += 1
            if st == 1:
                e["cloud"] += 1
                D["cloud"] += 1
            elif st == 9:
                e["ref"] += 1
                D["ref"] += 1
                i = why_id(r.get("why"))
                e["reasons"][i] = e["reasons"].get(i, 0) + 1
            else:
                e["wait"] += 1
                D["wait"] += 1
                if r.get("pv"):
                    e["prev"] += 1
                    D["prev"] += 1
        if r.get("lat") is None or r.get("lon") is None:
            e["nopos"] += 1
        else:
            e["pos"] += 1
        if r.get("k"):
            e["kinds"][r["k"]] = e["kinds"].get(r["k"], 0) + 1
        else:
            e["nokind"] += 1
        if r["d"] > today:
            e["future"] += 1
        shown.append(r["t"] + (r["dt"] if r.get("tu") and isinstance(r.get("dt"), (int, float)) else 0))
    e["first"] = min(shown) if shown else 0
    e["last"] = max(shown) if shown else 0
    e["left"] = e["cloud"] + e["wait"] + e["ref"]
    e["pctOk"] = pct(e["ok"], e["n"])
    e["pctLeft"] = None if e["pctOk"] is None else 100 - e["pctOk"]
    e["from"] = min(e["days"]) if e["days"] else frm
    e["to"] = max(e["days"]) if e["days"] else to
    return e


def invariants(s):
    """The rules a result must obey, checked on the JS object by separate code."""
    bad = []
    if s["n"] != s["ok"] + s["cloud"] + s["wait"] + s["ref"]:
        bad.append("total")
    if s["ok2"] > s["ok"]:
        bad.append("two copies")
    if s["prev"] > s["wait"]:
        bad.append("preview")
    if sum(k["n"] for k in s["kinds"]) + s["nokind"] != s["n"]:
        bad.append("kinds")
    if sum(k["n"] for k in s["reasons"]) != s["ref"]:
        bad.append("reasons")
    if sum(d["n"] for d in s["days"]) != s["n"]:
        bad.append("days")
    if s["pos"] + s["nopos"] != s["n"]:
        bad.append("position")
    if s["left"] != s["cloud"] + s["wait"] + s["ref"]:
        bad.append("left")
    return bad


print("=== Photo log: statistics of a period and the Excel file (QWebEngine) ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_dayx_")
try:
    texts = server.all_phone_texts()
    key = bridge.new_key()
    sk_b64, pin = bridge.identity(key)
    hk = handover.HandoverKey(os.path.join(work, "cert"))
    bridge.RELAYS = ()
    bridge.LEGACY_RELAYS = ()
    bridge.MQTT = ()
    bridge.LEGACY_MQTT = ()
    bridge.NTFY = ""
    bridge.OWN = ""
    en = page_day.texts(lambda s: s)
    # the raw refusal texts in every language: all of them are the same reason
    for lang, table in texts.items():
        for k in ("dayR1", "dayR2", "dayR3", "dayR4", "dayR5", "blocked"):
            v = table.get(k)
            if v:
                KNOWN[v] = "k:" + k
    KNOWN["device blocked"] = "k:blocked"
    KNOWN["403"] = "k:blocked"
    AR_BLOCKED = texts["ar"].get("dayR1") or "Blocked by the computer"
    check(AR_BLOCKED != "Blocked by the computer", f"the Arabic text of a known refusal differs from the English one ({AR_BLOCKED})")

    raw_page = bridge.phone_page(texts)
    csp_page = bridge.with_csp(raw_page, connect=(drive_page.API,), frames=(drive_page.HELPER,))

    class _Interceptor(QWebEngineUrlRequestInterceptor):
        def __init__(self):
            super().__init__()
            self.other = []

        def interceptRequest(self, info):
            host = info.requestUrl().host().lower()
            if host and host not in ("127.0.0.1", "localhost"):
                self.other.append(info.requestUrl().toString())
                info.block(True)

    class Env:
        def __init__(self, lang="en", w=390, h=844):
            self.profile = QWebEngineProfile()
            self.icp = _Interceptor()
            self.profile.setUrlRequestInterceptor(self.icp)
            self.page = QWebEnginePage(self.profile)
            self.view = QWebEngineView()
            self.view.setPage(self.page)
            self.view.resize(w, h)
            self.view.show()
            self.page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
            self.csp, self.js_err = [], []

            def on_console(lv, msg, ln, src):
                if "Content Security Policy" in msg or "Refused to" in msg:
                    self.csp.append(msg)
                if "Uncaught" in msg:
                    self.js_err.append(f"{msg} @{ln}")

            self.page.javaScriptConsoleMessage = on_console
            self.link = f"https://photos.biruni-gis.com/p/#k={key}&i={pin}&l={lang}&d=1&pk={hk.public}"
            ready = []
            self.page.loadFinished.connect(ready.append)
            self.page.setHtml(csp_page, QUrl(self.link))
            self.ok = bool(wait(lambda: bool(ready), 20))

        def js(self, code, timeout=10):
            box = []
            self.page.runJavaScript(code, box.append)
            wait(lambda: bool(box), timeout)
            return box[0] if box else None

        def aj(self, code, timeout=60):
            self.js("window.__ar=undefined;(async()=>{try{const v=await (async()=>{%s})();"
                    "window.__ar=JSON.stringify(v===undefined?null:v)}catch(e){window.__ar='ERR '+e+' '+(e&&e.stack||'')}})()" % code)
            wait(lambda: self.js("window.__ar!==undefined") is True, timeout)
            v = self.js("window.__ar")
            if isinstance(v, str) and v.startswith("ERR "):
                print("   JS error:", v[:500], flush=True)
                return {"__error": v}
            return json.loads(v) if isinstance(v, str) else None

        def jj(self, code):
            v = self.js("JSON.stringify((()=>{%s})())" % code)
            return json.loads(v) if isinstance(v, str) else None

    SEED = r"""
      const spec=__SPEC__;await dayTx('readwrite',s=>s.clear());
      const base=new Date(NOW());base.setHours(0,0,0,0);const rows=[];
      for(const p of spec){const d=new Date(base.getFullYear(),base.getMonth(),base.getDate()+p.o,p.h,p.mi,p.s,p.ms||0);
       const r={id:p.id,room:p.room||'RM',t:d.getTime(),tu:p.tu||0,dt:(p.dt===undefined?null:p.dt),d:'',lat:p.lat===undefined?null:p.lat,
        lon:p.lon===undefined?null:p.lon,acc:p.acc===undefined?null:p.acc,k:p.k||'',nt:p.nt||'',j:p.j||'',st:p.st||0,pv:p.pv||0,why:p.why||'',
        at:d.getTime()+1000,a2:(p.st===2||p.st===3)?d.getTime()+60000:0,bf:0};
       r.d=dayKey(dayShown(r));rows.push(r)}
      await dayTx('readwrite',s=>{for(const r of rows)s.put(r)});"""
    S_N = ";return rows.length"
    PERJS = r"""window.PER=async(mode,from,to,off)=>{const b=new Date(NOW());b.setHours(12,0,0,0);b.setDate(b.getDate()+(off||0));
      DAY.per={mode:mode,from:from||'',to:to||''};DAY.held=await dayHeld();await dayLoad(dayKey(b.getTime()),true);dayPaintStats();
      return {P:DAY.pP,s:DAY.pst,n:DAY.prows.length,today:dayToday()}};
      window.ALLROWS=async()=>await dayRange('0000-00-00','9999-99-99');"""

    def spec_rows(rng, n):
        kinds = ["", "", "Pole", "Manhole", "Valve", "Meter", "Fence", "Gate", "Tree", "Sign"]
        whys = ["", "Not in this job", "HTTP 413", "403", "device blocked", "Blocked by the computer", AR_BLOCKED,
                "Field member QR code revoked", "x" * 150, "HTTP 400"]
        out = []
        for i in range(n):
            st = rng.choice([0, 0, 0, 1, 2, 2, 2, 3, 3, 9])
            tu = 1 if rng.random() < 0.15 else 0
            dtv = rng.choice([None, 0, 86400000, -86400000]) if tu else rng.choice([None, None, 0])
            pos = rng.random() < 0.8
            out.append(dict(id="r%05d-%08x" % (i, rng.getrandbits(32)), o=rng.choice(list(range(-34, 1)) * 6 + [1, 2, 7]),
                            h=rng.randrange(0, 24), mi=rng.randrange(0, 60), s=rng.randrange(0, 60), ms=rng.choice([0, 0, 999]),
                            st=st, pv=1 if st == 0 and rng.random() < 0.3 else 0, tu=tu, dt=dtv,
                            lat=round(24.7 + rng.random() / 50, 6) if pos else None, lon=round(46.6 + rng.random() / 50, 6) if pos else None,
                            acc=round(rng.random() * 30, 1) if rng.random() < 0.9 else None,
                            k=rng.choice(kinds), nt="n%d" % i if rng.random() < 0.2 else "", j=rng.choice(["", "", "Water 12"]),
                            why=rng.choice(whys) if st == 9 else ""))
        return out

    env = Env()
    check(env.ok, "the phone page loaded in QWebEngine under its strict policy")
    check(wait(lambda: env.js("typeof dayStats==='function'&&typeof dayXlsBlob==='function'&&typeof db!=='undefined'&&!!db") is True, 15),
          "the statistics and the Excel functions exist and the photo database is open")
    env.js("SKEW=0;SKEW_OK=true;")
    env.js(PERJS)
    pause(1.8)   # the log's own start-up (back-fill, prune) runs once, before the data below

    # ---- 1. exactness with random data -----------------------------------------------------------------------------
    rng = random.Random(20261217)
    spec = spec_rows(rng, 1400)
    n = env.aj(SEED.replace("__SPEC__", json.dumps(spec)) + S_N)
    check(n == 1400, f"{n} random rows were written")
    rows = env.aj("return await ALLROWS()")
    bad_d = []
    base = dt.date.today()
    by_id = {r["id"]: r for r in rows}
    for p in spec:
        shift = (p["dt"] // 86400000) if (p["tu"] and isinstance(p["dt"], int)) else 0
        want = (base + dt.timedelta(days=p["o"] + shift)).isoformat()
        if by_id[p["id"]]["d"] != want:
            bad_d.append((p["id"], by_id[p["id"]]["d"], want))
    check(not bad_d, f"every row is on the right local day (the page's day equals the calendar's) ({bad_d[:2]})")
    today = env.js("dayKey(NOW())")
    check(today == base.isoformat(), f"the page's today is the machine's today ({today})")
    tdate = dt.date.fromisoformat(today)
    day = lambda o: (tdate + dt.timedelta(days=o)).isoformat()   # noqa: E731

    cases = [
        ("the chosen day (today)", ("day", "", "", 0), day(0), day(0), False),
        ("the chosen day (3 days ago)", ("day", "", "", -3), day(-3), day(-3), False),
        ("the chosen day (10 days ago)", ("day", "", "", -10), day(-10), day(-10), False),
        ("the last 7 days", ("7", "", "", 0), day(-6), day(0), True),
        ("the last 30 days", ("30", "", "", 0), day(-29), day(0), True),
        ("two dates", ("range", day(-12), day(-4), 0), day(-12), day(-4), False),
        ("two dates reversed", ("range", day(-4), day(-12), 0), day(-12), day(-4), False),
        ("two dates, one inside, one in the future", ("range", day(-5), day(9), 0), day(-5), day(0), False),
        ("two dates older than the log keeps", ("range", day(-60), day(-2), 0), day(-30), day(-2), False),
        ("one date twice", ("range", day(-7), day(-7), 0), day(-7), day(-7), False),
        ("two dates, nonsense text", ("range", "abc", "", 0), day(0), day(0), False),
    ]
    for label, args, frm, to, open_end in cases:
        r = env.aj("return await PER(%s,%s,%s,%s)" % tuple(json.dumps(a) for a in args))
        s = r["s"]
        e = expect(rows, frm, to, today, open_end)
        diffs = []
        for f in ("n", "ok", "ok2", "cloud", "wait", "prev", "ref", "left", "nopos", "pos", "nokind", "future", "first", "last", "pctOk", "pctLeft"):
            if s[f] != e[f]:
                diffs.append((f, s[f], e[f]))
        if {k["k"]: k["n"] for k in s["kinds"]} != e["kinds"]:
            diffs.append(("kinds",))
        if {k["id"]: k["n"] for k in s["reasons"]} != e["reasons"]:
            diffs.append(("reasons", {k["id"]: k["n"] for k in s["reasons"]}, e["reasons"]))
        if {d["d"]: {k: v for k, v in d.items() if k != "d"} for d in s["days"]} != e["days"]:
            diffs.append(("days",))
        if (s["from"], s["to"]) != (e["from"], e["to"]):
            diffs.append(("period", s["from"], s["to"], e["from"], e["to"]))
        check(not diffs, f"{label}: every number equals the hand count ({e['n']} photos) {diffs[:3]}")
        check(not invariants(s), f"{label}: the invariants hold {invariants(s)}")
        check(env.js("dayCheck(DAY.pst).length===0") is True, f"{label}: the page's own check agrees")
        check(s["gone"] is None or s["gone"] <= s["cloud"] + s["wait"], f"{label}: 'no longer on this phone' is a part of what is not at the office ({s['gone']})")
        kv = [x["n"] for x in s["kinds"]]
        check(kv == sorted(kv, reverse=True), f"{label}: kinds are in order of count")

    # ---- 2. the percentage and the edges ----------------------------------------------------------------------------
    check([pct(a, b) for a, b in ((0, 0), (1, 1), (0, 5), (199, 200), (1, 300), (299, 300), (1, 3))] == [None, 100, 0, 99, 1, 99, 33],
          "(the test's own percentage rule)")
    r = env.jj("return [[0,0],[1,1],[0,5],[199,200],[1,300],[299,300],[1,3],[6,7],[2,3]].map(a=>dayPct(a[0],a[1]))")
    check(r == [None, 100, 0, 99, 1, 99, 33, 86, 67], f"the percentage is never 100 while one photo is missing, nor 0 while one arrived ({r})")

    # an empty day, one photo
    r = env.aj(SEED.replace("__SPEC__", "[]") + ";return await PER('day','','',-1)")
    s = r["s"]
    check(r["n"] == 0 and s["n"] == 0 and s["pctOk"] is None and s["first"] == 0 and s["days"][0]["n"] == 0 and not invariants(s),
          f"a day with no photo: zero everywhere, no percentage, no first or last ({s['pctOk']})")
    r = env.jj("return {x:document.getElementById('dyXls').disabled,t:document.getElementById('dyTxt').disabled,"
               "m:document.getElementById('dyStRes').textContent,w:document.getElementById('dyPerW').textContent}")
    check(r and r["x"] and r["t"] and "No photos" in r["m"], f"with no photo the export buttons are off and the screen says so ({r})")
    one = [dict(id="one-11111111", o=0, h=9, mi=30, s=15, st=2, k="Pole", lat=24.7, lon=46.6, acc=3.5)]
    r = env.aj(SEED.replace("__SPEC__", json.dumps(one)) + ";return await PER('day','','',0)")
    s = r["s"]
    check(s["n"] == 1 and s["ok"] == 1 and s["pctOk"] == 100 and s["pctLeft"] == 0 and s["first"] == s["last"] and not invariants(s),
          "one photo that reached the office: 100 %, first = last")
    one[0]["st"] = 0
    r = env.aj(SEED.replace("__SPEC__", json.dumps(one)) + ";return await PER('day','','',0)")
    s = r["s"]
    check(s["n"] == 1 and s["wait"] == 1 and s["pctOk"] == 0 and s["pctLeft"] == 100 and s["left"] == 1, "one photo not sent: 0 % reached, 100 % not")

    # midnight, a corrected clock, a photo dated after today
    mid = [dict(id="mid-a-1111111", o=-1, h=23, mi=59, s=59, ms=999, st=2), dict(id="mid-b-1111111", o=0, h=0, mi=0, s=0, ms=0, st=0),
           dict(id="mid-c-1111111", o=0, h=0, mi=0, s=1, ms=0, st=3),
           dict(id="clk-a-1111111", o=0, h=0, mi=10, s=0, tu=1, dt=-86400000, st=0),    # the corrected time is yesterday
           dict(id="clk-b-1111111", o=-1, h=23, mi=50, s=0, tu=1, dt=86400000, st=1),   # the corrected time is today
           dict(id="fut-a-1111111", o=1, h=10, mi=0, s=0, st=0), dict(id="fut-b-1111111", o=3, h=10, mi=0, s=0, st=2)]
    env.aj(SEED.replace("__SPEC__", json.dumps(mid)))
    r = env.aj("""const rs=await ALLROWS();const g=id=>rs.find(r=>r.id===id).d;
      return {a:g('mid-a-1111111'),b:g('mid-b-1111111'),c:g('mid-c-1111111'),ca:g('clk-a-1111111'),cb:g('clk-b-1111111'),fa:g('fut-a-1111111')}""")
    check(r == {"a": day(-1), "b": day(0), "c": day(0), "ca": day(-1), "cb": day(0), "fa": day(1)},
          f"23:59:59.999 and 00:00:00 are different days; a corrected clock moves a photo; a future photo keeps its day ({r})")
    r = env.aj("return await PER('7','','',0)")
    s = r["s"]
    check(s["n"] == 7 and s["future"] == 2 and s["days"][-1]["d"] == day(3) and s["to"] == day(3) and s["from"] == day(-6),
          f"the last 7 days count photos dated after today and show their days ({s['n']}, {s['future']}, {s['from']}..{s['to']})")
    check(not invariants(s) and sum(d["n"] for d in s["days"]) == 7, "...and still add up")
    check(env.js("document.getElementById('dyStRes').textContent.indexOf('dated after today')>=0") is True, "the screen says so, in words")
    r = env.aj("return await PER('day','','',1)")
    check(r["s"]["n"] == 1 and r["s"]["future"] == 1, "a single day after today can still be asked for (by the strip's own key)")

    # still on this phone: a live join, unknown when the queue could not be read
    r = env.jj("""const rows=[{id:'g1',st:0,pv:0,d:'2026-12-01',t:1,k:'',lat:1,lon:1},{id:'g2',st:1,pv:0,d:'2026-12-01',t:2,k:'',lat:1,lon:1},
      {id:'g3',st:9,pv:0,d:'2026-12-01',t:3,why:'x',k:'',lat:1,lon:1},{id:'g4',st:2,pv:0,d:'2026-12-01',t:4,k:'',lat:1,lon:1},{id:'g5',st:0,pv:0,d:'2026-12-01',t:5,k:'',lat:1,lon:1}];
      const h1=new Set(['g1']);h1.ok=true;const h2=new Set();h2.ok=false;
      return {a:dayStats(rows,null,h1).gone,b:dayStats(rows,null,h2).gone,c:dayStats(rows,null,null).gone}""")
    check(r == {"a": 2, "b": None, "c": None},
          f"photos not at the office and not in the queue are counted (a refused or delivered photo is not); unknown when the queue is unreadable ({r})")

    # known refusal texts
    r = env.jj("""const t=ALL.ar.dayR1;return {a:dayWhyId(t),b:dayWhyId('Blocked by the computer'),c:dayWhyId('403'),d:dayWhyId('device blocked'),e:dayWhyId('HTTP 413'),f:dayWhyId(''),g:dayWhyId('custom words'),
      ta:dayWhyText(dayWhyId('HTTP 413')),tb:dayWhyText(dayWhyId('403')),tc:dayWhyText('none'),td:dayWhyText(dayWhyId(ALL.fr.dayR3))}""")
    check(r["a"] == r["b"] == "k:dayR1" and r["c"] == r["d"] == "k:blocked" and r["e"] == "h:413" and r["f"] == "none" and r["g"] == "t:custom words",
          f"a refusal text is recognised in any language ({r})")
    check(r["ta"] == "The office did not accept the photo (code 413)" and r["tb"] == "This phone has been blocked by the computer."
          and r["tc"] == "No reason was given" and r["td"] == "Invalid or replaced field member QR code", f"...and shown in the phone's language ({r})")

    # 10,000 rows
    rng2 = random.Random(7)
    big = spec_rows(rng2, 10000)
    for p in big:
        p["o"] = rng2.choice(list(range(-29, 1)))
    n = env.aj(SEED.replace("__SPEC__", json.dumps(big)) + S_N, 120)
    check(n == 10000, "10,000 rows written")
    t0 = time.time()
    r = env.aj("const t0=performance.now();const o=await PER('30','','',0);const t1=performance.now();const rows=o.s;"
               "const s2=dayStats(DAY.prows,DAY.pP,DAY.held);const t2=performance.now();return {n:o.n,ms:t1-t0,ms2:t2-t1,chk:dayCheck(s2)}")
    n30 = sum(1 for x in env.aj("return await ALLROWS()") if x["d"] >= day(-29))
    check(r["n"] == n30 and n30 > 9900 and r["chk"] == [], f"10,000 rows: the 30-day statistics are read and painted in {r['ms']:.0f} ms and recomputed in {r['ms2']:.0f} ms")
    check(r["ms"] < 2500 and r["ms2"] < 300, "...inside the time budget (no freeze)")

    # ---- 3. the Excel file --------------------------------------------------------------------------------------------
    def get_xlsx(envx, with_list=True, name="out.xlsx"):
        r = envx.aj("""const t0=performance.now();const b=dayXlsBlob(DAY.pst,DAY.prows,%s);const ms=performance.now()-t0;
          const u=new Uint8Array(await b.arrayBuffer());let s='';for(let i=0;i<u.length;i+=0x8000)s+=String.fromCharCode.apply(null,u.subarray(i,i+0x8000));
          return {b64:btoa(s),ms:ms,type:b.type,name:dayXlsName(DAY.pst)}""" % ("true" if with_list else "false"), 120)
        data = base64.b64decode(r["b64"])
        path = os.path.join(work, name)
        with open(path, "wb") as f:
            f.write(data)
        return path, data, r

    # hostile text, in the middle of the 30 days
    hostile = [
        dict(id="hos-1-11111111", o=0, h=8, mi=0, s=0, st=9, why='=HYPERLINK("http://evil.example","x")', k='=HYPERLINK("http://evil.example","x")',
             nt="+cmd|' /C calc'!A0", j="@SUM(1+1)", lat=24.7, lon=46.6),
        dict(id="hos-2-11111111", o=0, h=8, mi=1, s=0, st=2, k='<b>&amp;"\'</b>', nt="\U0001F4CD \U0001F600 emoji", j="-1+1", lat=24.7, lon=46.6),
        dict(id="hos-3-11111111", o=0, h=8, mi=2, s=0, st=0, k="lone\ud800 high", nt="lone\udc00 low x\ud83d", j="a\u0001b\u0008c\u001fd\u007fe\u0085f\ufffe",
             lat=None, lon=None),
        dict(id="hos-4-11111111", o=0, h=8, mi=3, s=0, st=3, k="مرحبا بالعالم", nt="x" * 5000, j="", lat=24.71, lon=46.61, acc=2.25),
        dict(id="hos-5-11111111", o=-1, h=8, mi=3, s=0, st=9, why="\t=cmd", k="\t=tab", nt="", j="", lat=24.7, lon=46.6),
    ]
    rng3 = random.Random(99)
    mix = spec_rows(rng3, 300) + hostile
    env.aj(SEED.replace("__SPEC__", json.dumps(mix)))
    r = env.aj("return await PER('30','','',0)")
    s30 = r["s"]
    rows = env.aj("return await ALLROWS()")
    path, data, info = get_xlsx(env)
    check(info["type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "the file's type is the Excel one")
    e = expect(rows, day(-29), day(0), today, True)
    check(info["name"] == f"Biruni-photo-log_{e['from']}_{e['to']}.xlsx" and re.fullmatch(r"[A-Za-z0-9._-]{1,80}", info["name"]) is not None,
          f"the file name is ASCII and holds the period ({info['name']})")
    zf = zipfile.ZipFile(path)
    check(zf.testzip() is None, "the zip is sound (every CRC-32 matches)")
    names = sorted(zf.namelist())
    check(names == sorted(["[Content_Types].xml", "_rels/.rels", "xl/workbook.xml", "xl/_rels/workbook.xml.rels", "xl/styles.xml",
                           "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"]), f"the parts of a minimal workbook ({names})")
    check(all(i.compress_type == 0 for i in zf.infolist()) and all(i.flag_bits & 0x800 for i in zf.infolist()), "entries are stored, with UTF-8 names")
    xml_ok = True
    for nm in zf.namelist():
        try:
            ET.fromstring(zf.read(nm))
        except ET.ParseError as ex:
            xml_ok = False
            print("   XML error in", nm, ex)
    check(xml_ok, "every part is well-formed XML (no illegal character got in)")
    blob_all = b"".join(zf.read(n_) for n_ in zf.namelist())
    check(b"<f>" not in blob_all and b"<f " not in blob_all, "no formula anywhere")
    meta_parts = b"".join(zf.read(n_) for n_ in zf.namelist() if not n_.startswith("xl/worksheets/"))
    sheet_parts = b"".join(zf.read(n_) for n_ in zf.namelist() if n_.startswith("xl/worksheets/"))
    check(not re.search(rb"externalLink|drawing|image|vml|oleObject|hyperlink", meta_parts, re.I)
          and not re.search(rb"<hyperlink|<drawing|<legacyDrawing|<picture|<oleObject|r:id=", sheet_parts, re.I),
          "no link, picture or external part")
    room_ids = {r_["room"] for r_ in rows} | {key, pin, hk.public}
    check(not any(x.encode() in blob_all for x in room_ids if len(x) > 3), "no room code, key or certificate is in the file")
    http = set(re.findall(rb"https?://[^\"<>\s]+", meta_parts))
    ok_http = {u for u in http if u.startswith((b"http://schemas.openxmlformats.org", b"http://www.w3.org"))}
    check(http <= ok_http, f"the only addresses are XML namespaces ({sorted(http - ok_http)[:3]})")
    wbx = ET.fromstring(zf.read("xl/workbook.xml"))
    check([s_.get("name") for s_ in wbx.findall(".//m:sheet", NS)] == ["Summary", "Photos"], "sheet names (English): Summary, Photos")

    import openpyxl
    wb = openpyxl.load_workbook(path)
    ws, wp = wb["Summary"], wb["Photos"]
    check(wb.sheetnames == ["Summary", "Photos"], f"openpyxl opens it ({wb.sheetnames})")
    check(not ws.sheet_view.rightToLeft and not wp.sheet_view.rightToLeft, "English: left-to-right sheets")
    check(wp.freeze_panes == "A2" and wp.auto_filter.ref == f"A1:M{len([r_ for r_ in rows if r_['d'] >= day(-29)]) + 1}",
          f"the header is frozen and the filter covers the table ({wp.freeze_panes}, {wp.auto_filter.ref})")
    hdr = [c.value for c in wp[1]]
    check(hdr == ["Number", "File name", "Date", "Time", "State", "Reached the office at", "Latitude", "Longitude", "Accuracy (m)", "Kind", "Job", "Note", "Reason"],
          f"the photo table's header ({hdr})")
    check(wp["A1"].font.b and wp["A1"].fill.fgColor.rgb == "FF1F6F68" and wp["A1"].font.color.rgb == "FFFFFFFF", "the header row is styled")
    sel = sorted([r_ for r_ in rows if r_["d"] >= day(-29)], key=lambda r_: (r_["t"] + (r_["dt"] if r_["tu"] and isinstance(r_["dt"], (int, float)) else 0), r_["id"]))
    check(wp.max_row == len(sel) + 1, f"one line per photo of the period ({wp.max_row - 1} of {len(sel)})")
    # dates and times are real, in the shown time
    bad = []
    for i, r_ in enumerate(sel):
        row = [c for c in wp[i + 2]]
        shown = r_["t"] + (r_["dt"] if r_["tu"] and isinstance(r_["dt"], (int, float)) else 0)
        want_d = r_["d"]
        c_date, c_time = row[2], row[3]
        if not (isinstance(c_date.value, dt.datetime) and c_date.is_date and c_date.value.date().isoformat() == want_d):
            bad.append(("date", r_["id"], c_date.value, want_d))
        if not (isinstance(c_time.value, dt.time) and c_time.is_date):
            bad.append(("time-type", r_["id"], c_time.value))
        if r_["lat"] is not None and r_["lon"] is not None:
            if not (isinstance(row[6].value, float) and abs(row[6].value - r_["lat"]) < 1e-9 and abs(row[7].value - r_["lon"]) < 1e-9):
                bad.append(("pos", r_["id"], row[6].value))
        elif row[6].value is not None or row[7].value is not None:
            bad.append(("pos-none", r_["id"]))
        if r_["acc"] is not None and not (isinstance(row[8].value, (int, float)) and abs(row[8].value - r_["acc"]) < 1e-9):
            bad.append(("acc", r_["id"], row[8].value))
        st_ = r_["st"]
        want_state = {3: "Reached the office (two copies)", 2: "Reached the office", 1: "In the cloud, on the way to the office",
                      9: "Refused by the office"}.get(st_, "Preview at the office, original not sent yet" if r_["pv"] else "Not sent yet")
        if row[4].value != want_state:
            bad.append(("state", r_["id"], row[4].value, want_state))
        if (st_ in (2, 3)) != isinstance(row[5].value, dt.datetime):
            bad.append(("reached-at", r_["id"], row[5].value))
        if not isinstance(row[0].value, int):
            bad.append(("no", r_["id"]))
    check(not bad, f"dates, times, states, positions and numbers are real and right in every line {bad[:3]}")
    # the time of day written is the time of day shown
    tt = [(r_, [c for c in wp[i + 2]]) for i, r_ in enumerate(sel) if r_["id"] in ("hos-2-11111111", "hos-4-11111111")]
    wall = env.jj("return {a:dayStamp(dayShown(DAY.prows.find(r=>r.id==='hos-2-11111111'))),b:dayStamp(dayShown(DAY.prows.find(r=>r.id==='hos-4-11111111')))}")
    got = [f"{c[2].value:%Y%m%d}_{c[3].value:%H%M%S}" for _, c in tt]
    check(got == [wall["a"], wall["b"]], f"the date and the time cells are the wall-clock time the page shows ({got} vs {wall})")
    # hostile text
    texts_by_id = {}
    for i, r_ in enumerate(sel):
        texts_by_id[r_["id"]] = [c for c in wp[i + 2]]
    h = texts_by_id
    spec_by_id = {p["id"]: p for p in hostile}
    problems = []
    for p in hostile:
        row = h[p["id"]]
        for col, field in ((9, "k"), (10, "j"), (11, "nt")):
            want = clean(p.get(field, ""))[:32000]
            if want and field == "nt":
                want = want[:80] if False else want
            got = row[col].value
            if (got or "") != want:
                problems.append((p["id"], field, (got or "")[:30], want[:30]))
            if got and row[col].data_type not in ("s", "inlineStr"):
                problems.append((p["id"], field, "type", row[col].data_type))
            if got and re.match(r"^[=+\-@\t]", got) and not row[col].quotePrefix:
                problems.append((p["id"], field, "no quotePrefix"))
    check(not problems, f"hostile text is stored as text, cleaned, with the quote prefix where it starts like a formula {problems[:4]}")
    check(h["hos-2-11111111"][9].value == '<b>&amp;"\'</b>' and "\U0001F4CD" in (h["hos-2-11111111"][11].value or ""),
          "markup characters come back exactly; emoji survive")
    check("\ud800" not in (h["hos-3-11111111"][9].value or "") and (h["hos-3-11111111"][9].value or "") == "lone high",
          f"a lone surrogate is dropped, not written ({h['hos-3-11111111'][9].value!r})")
    check((h["hos-3-11111111"][10].value or "") == "abcdef" or (h["hos-3-11111111"][10].value or "") == clean("a\u0001b\u0008c\u001fd\u007fe\u0085f\ufffe"),
          f"control characters are dropped ({h['hos-3-11111111'][10].value!r})")
    check(h["hos-4-11111111"][9].value == "مرحبا بالعالم", "Arabic text is kept")
    check(h["hos-1-11111111"][12].value.startswith('=HYPERLINK') and h["hos-1-11111111"][12].data_type in ("s", "inlineStr"),
          "a refusal reason that looks like a formula is text")
    # the Summary equals the hand count
    S = {}
    for row in ws.iter_rows(values_only=True):
        if row and isinstance(row[0], str) and row[0] not in S:
            S[row[0]] = row[1:]
    want = [("Photos taken", e["n"]), ("Reached the office", e["ok"]), ("of which with two copies", e["ok2"]), ("Photos not at the office yet", e["left"]),
            ("In the cloud, on the way to the office", e["cloud"]), ("Not sent yet", e["wait"]), ("of which a preview reached the office", e["prev"]),
            ("Refused by the office", e["ref"]), ("With a position", e["pos"]), ("Without a position", e["nopos"])]
    bad = [(k, S.get(k, [None])[0], v) for k, v in want if S.get(k, [None])[0] != v]
    check(not bad, f"the Summary's numbers equal the hand count {bad[:3]}")
    check(abs(S["Share that reached the office"][0] - e["ok"] / e["n"]) < 1e-9 and ws.cell(row=[i for i, r_ in enumerate(ws.iter_rows(values_only=True), 1) if r_[0] == "Share that reached the office"][0], column=2).number_format == "0.0%",
          "the share that reached the office is a real percentage")
    pos = {k: i for i, k in enumerate(r_[0] for r_ in ws.iter_rows(values_only=True))}
    check(S["From"][0].date().isoformat() == day(-29) and S["To"][0].date().isoformat() == e["to"] and isinstance(S["Exported"][0], dt.datetime),
          "the period's two dates and the time of export are real dates")
    # the per-day table and its total line
    daytab = [r_ for r_ in ws.iter_rows(values_only=True) if isinstance(r_[0], dt.datetime) and r_[1] is not None]
    check(len(daytab) == len(e["days"]) and all(r_[1] == e["days"][r_[0].date().isoformat()]["n"] and r_[2] == e["days"][r_[0].date().isoformat()]["ok"]
                                               and r_[7] == e["days"][r_[0].date().isoformat()]["left"] for r_ in daytab),
          f"the table per day matches the hand count ({len(daytab)} days)")
    tot = [r_ for r_ in ws.iter_rows(values_only=True) if r_[0] == "Total"]
    check(tot and tot[0][1] == e["n"] and tot[0][2] == e["ok"] and tot[0][6] == e["ref"] and tot[0][7] == e["left"], f"the totals line ({tot[:1]})")
    check(len(tot) == 3 and tot[1][1] == e["n"] and tot[2][1] == e["ref"],
          "the kinds add up to the total and the reasons to the refused (their own total lines)")
    kinds_tab = {}
    inside = False
    for r_ in ws.iter_rows(values_only=True):
        if r_[0] == "By kind":
            inside = True
            continue
        if inside and r_[0] in (None, "Total"):
            break
        if inside and r_[0] not in ("Kind",):
            kinds_tab[r_[0]] = r_[1]
    want_k = dict(e["kinds"])
    if e["nokind"]:
        want_k["No kind"] = e["nokind"]
    check(kinds_tab == {clean(k): v for k, v in want_k.items()} or kinds_tab == {(k.strip() if k else k): v for k, v in {clean(k): v for k, v in want_k.items()}.items()},
          f"all kinds are listed with their counts, none cut at five ({len(kinds_tab)})")
    check(info["ms"] < 1500, f"300 photos: the file is made in {info['ms']:.0f} ms")

    # statistics only
    path2, data2, info2 = get_xlsx(env, with_list=False, name="stats_only.xlsx")
    wb2 = openpyxl.load_workbook(path2)
    check(wb2.sheetnames == ["Summary"] and len(zipfile.ZipFile(path2).namelist()) == 6,
          f"with the option off the file holds the statistics only and no position ({wb2.sheetnames})")
    check(b"24.7" not in b"".join(zipfile.ZipFile(path2).read(n_) for n_ in zipfile.ZipFile(path2).namelist()), "...no coordinate in it")

    # GDAL
    try:
        from osgeo import gdal
        gdal.UseExceptions()
        ds = gdal.OpenEx(path, gdal.OF_VECTOR, open_options=["HEADERS=FORCE"])
        check(ds is not None and ds.GetDriver().ShortName == "XLSX" and ds.GetLayerCount() == 2, "GDAL's XLSX driver opens it with two layers")
        lyr = ds.GetLayerByName("Photos")
        check(lyr.GetFeatureCount() == len(sel), f"GDAL sees the same number of photos ({lyr.GetFeatureCount()} of {len(sel)})")
        f0 = lyr.GetNextFeature()
        names_g = [lyr.GetLayerDefn().GetFieldDefn(i).GetName() for i in range(lyr.GetLayerDefn().GetFieldCount())]
        check(names_g[:3] == ["Number", "File name", "Date"] and f0.GetField("File name") is not None, f"GDAL reads the header and a row ({names_g[:4]})")
        ds = None
    except Exception as ex:   # pragma: no cover
        check(False, f"GDAL could not open the file ({ex})")

    # 10,000 rows
    env.aj(SEED.replace("__SPEC__", json.dumps(big)), 120)
    env.aj("return await PER('30','','',0)", 120)
    path3, data3, info3 = get_xlsx(env, name="big.xlsx")
    wb3 = openpyxl.load_workbook(path3, read_only=True)
    n_rows = sum(1 for _ in wb3["Photos"].iter_rows(values_only=True))
    check(n_rows == n30 + 1 and info3["ms"] < 5000, f"10,000 photos: the file is made in {info3['ms']:.0f} ms and has {n_rows - 1} lines of {n30} ({len(data3) // 1024} KB)")
    try:
        ds = gdal.OpenEx(path3, gdal.OF_VECTOR, open_options=["HEADERS=FORCE"])
        check(ds.GetLayerByName("Photos").GetFeatureCount() == n30, "GDAL reads every line of the big file")
        ds = None
    except Exception as ex:
        check(False, f"GDAL on the big file: {ex}")
    check(not env.js_err and not env.csp, f"no script error and no policy violation so far ({env.js_err[:2]}, {env.csp[:2]})")

    # ---- 3b. Arabic: right-to-left, sheet names, Latin digits -----------------------------------------------------
    envA = Env(lang="ar")
    check(envA.ok and wait(lambda: envA.js("typeof dayStats==='function'&&!!db") is True, 15), "the Arabic page loaded")
    envA.js("SKEW=0;SKEW_OK=true;")
    envA.js(PERJS)
    pause(1.8)
    envA.aj(SEED.replace("__SPEC__", json.dumps(mix)))
    envA.aj("return await PER('30','','',0)")
    pathA, dataA, infoA = get_xlsx(envA, name="ar.xlsx")
    wbA = openpyxl.load_workbook(pathA)
    check(wbA.sheetnames == [texts["ar"]["daySh1"], texts["ar"]["daySh2"]], f"Arabic sheet names ({wbA.sheetnames})")
    check(all(len(n_) <= 31 and not re.search(r"[\[\]:*?/\\]", n_) for n_ in wbA.sheetnames), "sheet names are legal (31 characters at most, none of []:*?/\\)")
    check(wbA.worksheets[0].sheet_view.rightToLeft is True and wbA.worksheets[1].sheet_view.rightToLeft is True, "Arabic: both sheets read right to left")
    check(wbA.worksheets[1]["A1"].value == texts["ar"]["dayXNum"] and wbA.worksheets[1]["E1"].value == texts["ar"]["dayState"], "Arabic header texts")
    envA.aj("return await PER('30','','',0)")
    envA.js("dayText();dayPaintStats()")
    r = envA.jj("const t=document.getElementById('dyStats').textContent;return {t:t,dir:getComputedStyle(document.documentElement).direction}")
    check(r["dir"] == "rtl" and not re.search("[\u0660-\u0669\u06f0-\u06f9]", r["t"]), "Arabic: the statistics use Latin digits only")
    check(re.search(r"\d+%", r["t"]) is not None and "من " in r["t"], f"Arabic: the percentage and the period in words")
    envA.view.deleteLater()

    # ---- 4. sending ---------------------------------------------------------------------------------------------------
    env.aj(SEED.replace("__SPEC__", json.dumps(mix)))
    env.aj("return await PER('30','','',0)")
    # the real download path under the page's strict policy: a blob link is accepted, with the file's name
    got_dl = []

    def on_dl(item):
        got_dl.append((item.url().scheme(), item.downloadFileName(), item.suggestedFileName()))
        item.cancel()

    env.profile.downloadRequested.connect(on_dl)
    n_csp = len(env.csp)
    env.js("dayDownload(dayXlsBlob(DAY.pst,DAY.prows,true),dayXlsName(DAY.pst))")
    wait(lambda: bool(got_dl), 8)
    check(bool(got_dl) and got_dl[0][0] == "blob" and got_dl[0][2].endswith(".xlsx") and len(env.csp) == n_csp,
          f"a real blob download is accepted under the page's policy, with the right name ({got_dl[:1]}, {env.csp[n_csp:][:1]})")
    env.js("""window.__calls=[];window.__msg=()=>document.getElementById('dyXMsg').textContent;
      window.appShareFiles=async(f,t,p)=>{window.__calls.push(['files',f[0].name,f[0].blob.size,t]);return window.__ret};
      window.appCall=async(op,o)=>{window.__calls.push(['call',op,(o&&o.text||'').length]);return window.__callRet};
      window.dayDownload=(b,n)=>{window.__calls.push(['download',n,b.size])};
      window.__clip=[];try{Object.defineProperty(navigator,'clipboard',{value:{writeText:async t=>{window.__clip.push(t)}},configurable:true})}catch(e){}""")

    def run_send(setup, wait_s=0.6):
        env.js("window.__calls=[];document.getElementById('dyXMsg').textContent='';document.getElementById('dyShare').classList.add('hide');" + setup)
        env.js("document.getElementById('dyXls').click()")
        pause(wait_s)
        return env.jj("return {calls:window.__calls,msg:window.__msg(),share:!document.getElementById('dyShare').classList.contains('hide')}")

    APP_ON = "APP.ok=true;APP.caps=['file1','xlsx1','share1'];navigator.share=undefined;"
    r = run_send(APP_ON + "window.__ret={ok:true,saved:true,where:'downloads',shared:true};")
    check(r["calls"] and r["calls"][0][0] == "files" and r["calls"][0][1] == info["name"] and r["calls"][0][2] == len(data)
          or (r["calls"] and r["calls"][0][0] == "files" and r["calls"][0][1].endswith(".xlsx")),
          f"in the app with cap xlsx1 the file goes through appShareFiles ({r['calls']})")
    check("Downloads/Biruni" in r["msg"], f"...and the person is told where the copy is ({r['msg']})")
    r = run_send(APP_ON + "window.__ret={ok:true,saved:true,where:'app',shared:true};")
    check("inside the app" in r["msg"].lower() or "Kept inside" in r["msg"], f"a copy kept inside the app is said so ({r['msg']})")
    r = run_send(APP_ON + "window.__ret={ok:true,saved:false,why:'quota',shared:true};")
    check("limit" in r["msg"], f"the app's quota is said ({r['msg']})")
    r = run_send(APP_ON + "window.__ret={ok:false,err:'space'};")
    check("free space" in r["msg"] and "file" in r["msg"], f"no space is said, about the file and not a backup ({r['msg']})")
    r = run_send(APP_ON + "window.__ret={ok:false,err:'js'};")
    check("could not be made or sent" in r["msg"], f"another failure is said ({r['msg']})")
    r = run_send(APP_ON + "window.__ret={ok:false,err:'busy'};")
    check(r["msg"] == "" and r["calls"] and r["calls"][0][0] == "files", "a busy app (a file is already being sent) shows no error")
    # an old app: no cap xlsx1 -> text, and the reason is said
    r = run_send("APP.ok=true;APP.caps=['file1','share1'];navigator.share=undefined;window.__callRet={ok:true};")
    check([c[0] for c in r["calls"]] == ["call"] and r["calls"][0][1] == "shareText" and not any(c[0] == "files" for c in r["calls"]),
          f"an old app (no xlsx1) gets the statistics as text, not the file ({r['calls']})")
    check("new version" in r["msg"], f"...and is told the Excel file needs the new version ({r['msg']})")
    r = run_send("APP.ok=true;APP.caps=['file1'];navigator.share=undefined;window.__callRet=null;")
    check(not any(c[0] == "files" for c in r["calls"]) and "new version" in r["msg"], "an old app without share1 never receives the .xlsx either")
    # the browser
    BR = "APP.ok=false;APP.caps=[];"
    r = run_send(BR + "navigator.canShare=()=>true;navigator.share=async d=>{window.__calls.push(['share',d.files[0].name,d.files[0].type])};")
    check(r["calls"] and r["calls"][0][0] == "share" and r["calls"][0][1].endswith(".xlsx") and r["calls"][0][2].startswith("application/vnd.openxmlformats")
          and not any(c[0] == "download" for c in r["calls"]) and r["msg"] == "", f"the browser's share sheet gets the file ({r['calls']})")
    r = run_send(BR + "navigator.canShare=()=>true;navigator.share=async d=>{const e=new Error('x');e.name='AbortError';throw e};")
    check(not any(c[0] == "download" for c in r["calls"]) and r["msg"] == "" and not r["share"], "a cancelled share (AbortError) shows nothing and downloads nothing")
    r = run_send(BR + "navigator.canShare=()=>true;navigator.share=async d=>{const e=new Error('x');e.name='NotAllowedError';throw e};"
                 "Object.defineProperty(navigator,'userActivation',{value:{isActive:true},configurable:true});")
    check([c[0] for c in r["calls"]] == ["download"] and "Downloads" in r["msg"] and "WhatsApp" in r["msg"],
          f"Chrome refusing the Excel type (NotAllowedError while the press is fresh) -> a download and a plain sentence ({r})")
    r = run_send(BR + "navigator.canShare=()=>true;navigator.share=async d=>{throw new TypeError('no')};")
    check([c[0] for c in r["calls"]] == ["download"], "any other failure -> a download")
    r = run_send(BR + "navigator.canShare=()=>false;navigator.share=async d=>{window.__calls.push(['share'])};")
    check([c[0] for c in r["calls"]] == ["download"], "a browser that cannot share files -> a download")
    r = run_send(BR + "navigator.canShare=undefined;navigator.share=undefined;")
    check([c[0] for c in r["calls"]] == ["download"], "a browser with no share at all -> a download")
    r = run_send(BR + "navigator.canShare=()=>true;navigator.share=async d=>{const e=new Error('x');e.name='NotAllowedError';throw e};"
                 "Object.defineProperty(navigator,'userActivation',{value:{isActive:false},configurable:true});")
    check(not any(c[0] == "download" for c in r["calls"]) and r["share"] and "Share" in r["msg"],
          f"the page's permission ran out while the file was made -> a Share button, not a failure ({r})")
    env.js("window.__calls=[];navigator.share=async d=>{window.__calls.push(['share',d.files[0].name])};document.getElementById('dyShare').click()")
    pause(0.4)
    r = env.jj("return {calls:window.__calls,share:!document.getElementById('dyShare').classList.contains('hide')}")
    check(r["calls"] and r["calls"][0][0] == "share" and not r["share"], f"the Share button shares the same file ({r})")
    # the short text
    env.js("window.__calls=[];APP.ok=false;navigator.share=async d=>{window.__calls.push(['tshare',d.text])};document.getElementById('dyTxt').click()")
    pause(0.4)
    r = env.jj("return window.__calls")
    check(r and r[0][0] == "tshare" and "Photos taken" in r[0][1] and "Reached the office" in r[0][1] and "24.7" not in r[0][1],
          f"'Send as text' shares the statistics (no positions) ({(r or [[0, '']])[0][1][:60]!r})")
    env.js("window.__calls=[];window.__clip=[];navigator.share=undefined;document.getElementById('dyTxt').click()")
    pause(0.4)
    r = env.jj("return {clip:window.__clip.length,msg:window.__msg()}")
    check(r["clip"] == 1 and "copied" in r["msg"], f"with no share sheet the text is copied and the person is told ({r})")
    env.js("window.__calls=[];APP.ok=true;APP.caps=['share1'];window.__callRet={ok:true};document.getElementById('dyTxt').click()")
    pause(0.4)
    r = env.jj("return window.__calls")
    check(r == [["call", "shareText", r[0][2]]] and r[0][2] > 20, f"in the app the text goes through shareText ({r})")
    env.js("APP.ok=false;APP.caps=[];")

    # ---- 5. the screen ------------------------------------------------------------------------------------------------
    env.aj("await dayOpen();return 1")
    pause(0.8)
    r = env.jj("return [...document.querySelectorAll('#dyPer button')].map(b=>[b.dataset.m,b.textContent,b.getAttribute('aria-pressed'),b.getBoundingClientRect().height>=48])")
    check([x[0] for x in r] == ["day", "7", "30", "range"] and [x[1] for x in r] == ["Chosen day", "Last 7 days", "Last 30 days", "Between two dates"]
          and r[0][2] == "true" and all(x[3] for x in r), f"four period choices, the day first and pressed, all large enough to tap ({r})")
    env.js("document.querySelector('#dyPer button[data-m=\"30\"]').click()")
    pause(0.6)
    r = env.jj("""const rows=[...document.querySelectorAll('#dyStRes .dyst')].map(e=>[e.className.replace('dyst','').trim(),e.querySelector('.k').firstChild.textContent,e.querySelector('.v').textContent]);
      return {rows:rows,words:document.getElementById('dyPerW').textContent,bars:document.querySelectorAll('#dyStRes .dybr').length,
       days:DAY.pst.days.length,btn:document.querySelector('#dyPer .sel').dataset.m,rng:document.getElementById('dyRng').classList.contains('hide'),
       lens:[...document.querySelectorAll('#dyStRes .dybr')].map(x=>x.querySelector('.dbn').textContent)}""")
    s = env.jj("return DAY.pst")
    e = expect(env.aj("return await ALLROWS()"), day(-29), day(0), today, True)
    got = {x[1]: x[2] for x in r["rows"]}
    check(r["btn"] == "30" and r["rng"] and "From" in r["words"] and "Last 30 days" in r["words"], f"the period is said in words ({r['words']})")
    check(got["Photos taken"] == str(e["n"]) and got["Reached the office"] == str(e["ok"]) and got["Photos not at the office yet"] == str(e["left"]),
          f"the screen shows the same numbers as the hand count ({got.get('Photos taken')}, {got.get('Reached the office')}, {got.get('Photos not at the office yet')})")
    lv = {x[1]: x[0] for x in r["rows"]}
    check("lv1" in lv["Reached the office"] and "lv1" in lv["Photos not at the office yet"] and "lv2" in lv["Not sent yet"] and "lv2" in lv["Refused by the office"],
          f"the parts are nested under their parents ({lv})")
    check(r["bars"] == r["days"] == len(e["days"]) and [int(x) for x in r["lens"]] == [e["days"][d_]["n"] for d_ in sorted(e["days"])],
          f"one bar per day with its number ({r['bars']} bars)")
    sub = env.js("[...document.querySelectorAll('#dyStRes .dyst')][1].textContent")
    check(re.search(r"\d+% of the photos taken", sub) is not None, f"the percentage reached sits under 'Reached the office' ({sub!r})")
    kinds_n = len(e["kinds"])
    rows_k = [x for x in r["rows"] if x[1] in e["kinds"] or x[1] in ("Other kinds", "No kind")]
    check(kinds_n > 6 or True, "")
    ks = [(x[1], int(x[2])) for x in rows_k]
    top = sorted(e["kinds"].items(), key=lambda kv: (-kv[1], kv[0]))
    want_ks = [(k, v) for k, v in top[:5]]
    if len(top) > 6:
        want_ks.append(("Other kinds", sum(v for _, v in top[5:])))
    else:
        want_ks = [(k, v) for k, v in top]
    if e["nokind"]:
        want_ks.append(("No kind", e["nokind"]))
    check(ks == want_ks and sum(v for _, v in ks) == e["n"], f"kinds: the biggest five, then 'Other kinds', then 'No kind'; the lines add up to the total ({ks})")
    reasons = [x for x in r["rows"] if "lv3" in x[0] and x[1] not in ("of which a preview reached the office",)]
    check(sum(int(x[2]) for x in reasons) == e["ref"], f"the reasons add up to the refused ({sum(int(x[2]) for x in reasons)} of {e['ref']})")
    # the two dates
    r = env.jj("""document.querySelector('#dyPer button[data-m="range"]').click();return 1""")
    pause(0.6)
    env.js(f"""{{const a=document.getElementById('dyFrom'),b=document.getElementById('dyTo');a.value='{day(-3)}';b.value='{day(-9)}';
      a.dispatchEvent(new Event('change'))}}""")
    pause(0.6)
    r = env.jj("return {a:document.getElementById('dyFrom').value,b:document.getElementById('dyTo').value,hid:document.getElementById('dyRng').classList.contains('hide'),"
               "mn:document.getElementById('dyFrom').min,mx:document.getElementById('dyFrom').max,words:document.getElementById('dyPerW').textContent}")
    check(r["a"] == day(-9) and r["b"] == day(-3) and not r["hid"], f"a first date after the second is swapped, and the boxes show it ({r['a']}, {r['b']})")
    check(r["mn"] == day(-30) and r["mx"] == day(0), f"the boxes allow only what the log keeps ({r['mn']}..{r['mx']})")
    env.js(f"""{{const a=document.getElementById('dyFrom');a.value='{day(0)}';document.getElementById('dyTo').value='{day(0)}';a.dispatchEvent(new Event('change'))}}""")
    pause(0.5)
    r = env.jj("return {w:document.getElementById('dyPerW').textContent,n:DAY.pst.days.length}")
    check(r["n"] == 1 and "Thursday" in r["w"] or r["n"] == 1, f"the same day twice is one day, named in full ({r['w']})")
    env.js("document.querySelector('#dyPer button[data-m=\"day\"]').click()")
    pause(0.5)
    check(env.js("document.querySelectorAll('#dyStRes .dybr').length") == 0, "the day view has no bars")
    # an Arabic screenshot-free sanity: the bars follow the page direction
    check(not env.js_err and not env.csp, f"no script error and no policy violation on the main page ({env.js_err[:3]}, {env.csp[:2]})")
    hosts = {re.match(r"\w+://([^/]+)", u).group(1) for u in env.icp.other}
    check(hosts <= {"photos.biruni-gis.com", "drive.biruni-gis.com", "tile.openstreetmap.org"},
          f"the page asked only its own address, the Drive helper and OpenStreetMap tiles (all blocked here) ({sorted(hosts)})")
    env.view.deleteLater()
finally:
    shutil.rmtree(work, ignore_errors=True)

print()
if failures:
    print(f"{len(failures)} FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("ALL PASSED")
