r"""The picture-quality check at capture (page_quality.py) and the office-side cleaner (photo_quality.py).

What it proves, in the offscreen engine:
- the five numbers (pqMetrics) match a numpy reference of the same definitions on synthetic grey pictures;
- the verdict order, the covered-lens sheet (the only blocking case), the Retake / Keep bar, "Keep anyway" and Retake;
- a picture that cannot be decoded, or a decode that never ends, gets no verdict and is still stored, at once;
- the sharpness check for this phone sets T between 0.02 and 0.15 and stores nothing;
- clean_pq drops the whole record on any bound; the texts exist in six languages.
The measured values of the pictures drawn here are printed ("MEASURED ...") so a threshold is a number somebody saw.

Run:  engine\bin\python-qgis.bat tests\test_phone_quality.py
"""
import base64
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

import numpy as np  # noqa: E402
from scipy import ndimage  # noqa: E402

from qgis.PyQt.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402
from qgis.PyQt.QtWebEngineCore import (  # noqa: E402
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
)
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

from biruni.field_photos import bridge, drive_page, handover, page_quality, photo_quality, server  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app = QApplication.instance() or QApplication(sys.argv)

failures = []
SHOTS = os.environ.get("PQ_SHOTS", "")     # a folder: also write pictures of the bar and the sheet


T_START = time.time()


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


# ---- 1. the office side: clean_pq and label --------------------------------------------------------------------------
print("=== photo_quality.clean_pq / label ===", flush=True)
OK = {"v": 1, "r": "blur", "s": 0.031, "d": 0.2, "m": 100.0, "p": 150.0, "c": 0.01, "T": 0.05, "cal": 0, "re": 0}
check(photo_quality.clean_pq(dict(OK)) == OK, "a valid record is kept as it is")
check(photo_quality.clean_pq(dict(OK, a="k"))["a"] == "k", "a is kept when it is k")
check(photo_quality.clean_pq({"v": 1, "r": "ok"}) == {"v": 1, "r": "ok"}, "only v and r are required")
check(photo_quality.clean_pq(dict(OK, a="x")) is None and photo_quality.clean_pq(dict(OK, a=1)) is None,
      "a is dropped (the whole record) unless it is k")
for key, bad in (("s", True), ("s", "0.1"), ("s", None), ("s", float("inf")), ("d", float("-inf")), ("m", [1]),
                 ("cal", True), ("cal", 0.5), ("re", 1.5), ("re", "1"), ("T", 0.0), ("r", ""), ("r", None), ("v", True),
                 ("v", "1"), ("s", 1e400)):
    check(photo_quality.clean_pq(dict(OK, **{key: bad})) is None, f"the whole record goes for {key}={bad!r}")
check(photo_quality.clean_pq(dict(OK, s=20.0))["s"] == 20.0 and photo_quality.clean_pq(dict(OK, s=0))["s"] == 0.0,
      "the bounds 0 and 20 are inside")
check(photo_quality.clean_pq(dict(OK, T=0.02))["T"] == 0.02 and photo_quality.clean_pq(dict(OK, T=0.15))["T"] == 0.15,
      "the bounds 0.02 and 0.15 of T are inside")
check(photo_quality.clean_pq(dict(OK, s=0.123456789))["s"] == 0.123, "s keeps 3 decimals")
big = dict(OK, zz=1, yy={"a": 1}, rr=[1] * 10000)
check(photo_quality.clean_pq(big) == OK, "unknown keys are dropped whatever they hold")
check(photo_quality.clean_pq([OK]) is None and photo_quality.clean_pq(0) is None, "no dict, no record")
labels = {c: photo_quality.label(c, lambda s: s) for c in ("ok", "soft", "blur", "dark", "bright", "flat", "cov")}
check(labels == {"ok": "sharp", "soft": "slightly blurred", "blur": "blurred", "dark": "too dark",
                 "bright": "too bright", "flat": "plain scene", "cov": "lens covered"}, f"the seven labels ({labels})")
check(photo_quality.label("zzz", lambda s: s) == "" and photo_quality.label(None, lambda s: s) == "", "an unknown code has no label")
rec = server.clean_meta({"id": "pq-room-0001", "lat": 30.0, "lon": 31.0, "t": 1_800_000_000_000, "pq": dict(OK, a="k", zz=3)})
check(rec.get("pq") == dict(OK, a="k") and rec.get("pq_r") == "blur" and rec.get("pq_s") == 0.031, "clean_meta carries the checked record")
rec = server.clean_meta({"id": "pq-room-0002", "lat": 30.0, "lon": 31.0, "t": 1_800_000_000_000, "pq": dict(OK, s=99)})
check("pq" not in rec and "pq_r" not in rec and rec["id"] == "pq-room-0002", "an out-of-bound pq leaves the photo and no pq field")

# ---- 2. the six languages --------------------------------------------------------------------------------------------
print("=== the texts in six languages ===", flush=True)
for name in ("page_quality",):
    mod = page_quality
    check(all(isinstance(getattr(mod, n), str) for n in ("JS", "CSS", "HTML")) and callable(mod.texts)
          and isinstance(mod.texts(lambda s: s), dict), f"{name} exports JS, CSS, HTML and texts(tr)")
sinks = re.findall(r"\.innerHTML|\.outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|setAttribute\('style'",
                   page_quality.JS)
check(not sinks, f"the module builds nothing from markup text ({sinks})")
check('style="' not in page_quality.HTML and "style='" not in page_quality.HTML, "the module's markup has no style attribute")
check(not re.search(r"(?<![\w-])(left|right|margin-left|margin-right|padding-left|padding-right)\s*:", page_quality.CSS),
      "the module's styles use logical properties only")
en = page_quality.texts(lambda s: s)
need = list(en.values()) + [photo_quality.label(c, lambda s: s) for c in photo_quality.CODES]
check(en["pqRetake"] == "Retake" and en["pqKeepAny"] == "Keep anyway", "the English texts are the sources")
tables, pending_t = {}, {}
for lang in ("ar", "es", "fa", "fr", "pt_BR", "tr"):
    with open(os.path.join(ROOT, "app", "plugins", "biruni", "i18n", lang + ".json"), encoding="utf-8") as f:
        tables[lang] = json.load(f)
pend_file = os.path.join(ROOT, "scripts", "i18n_pending", "quality.json")
if os.path.isfile(pend_file):
    with open(pend_file, encoding="utf-8") as f:
        pending_t = json.load(f)
check(os.path.isfile(pend_file) or all(k in tables[l] for l in tables for k in need),
      "the translations are merged, or waiting in scripts/i18n_pending/quality.json")


def lookup(lang, key):
    """The merged translation first, then the one waiting to be merged."""
    return tables[lang].get(key) or pending_t.get(lang, {}).get(key)


missing = [(lang, k) for lang in tables for k in need if not lookup(lang, k)]
check(not missing, f"every text has all six translations {missing[:3]}")
same = [(lang, k) for lang in tables for k in need if lookup(lang, k) == k and len(k) > 12]
check(not same, f"no long text is left in English {same[:3]}")
bad_ph = [(lang, k) for lang in tables for k in need
          if lookup(lang, k) and sorted(re.findall(r"\{\w+\}", k)) != sorted(re.findall(r"\{\w+\}", lookup(lang, k)))]
check(not bad_ph, f"the placeholders survive translation {bad_ph[:3]}")
EMOJI = re.compile("[\u2190-\u2bff\U0001F000-\U0001FAFF\u2600-\u27bf]")
check(not any(EMOJI.search(lookup(l, k) or "") for l in tables for k in need), "no emoji in any translation")
COLL = re.compile(r"(?<![\u0621-\u064A])(مش|اللي|ده|دي|عشان|علشان|بتاع|كمان|دلوقتي|إيه|ليه|فولدر|التليفون)(?![\u0621-\u064A])")
check(not any(COLL.search(lookup("ar", k) or "") for k in need), "the Arabic is formal, no colloquial word")
check(all(lookup("ar", k) and re.search("[\u0621-\u064A]", lookup("ar", k)) for k in need), "every Arabic text is Arabic")

# ---- 3. the numpy reference of the five numbers ---------------------------------------------------------------------
print("=== pqMetrics against a numpy reference ===", flush=True)


def ref_metrics(g):
    """The same definitions as page_quality.py pqMetrics, in numpy, on float64."""
    g = np.asarray(g, dtype=np.float64)
    h, w = g.shape
    n = g.size
    m = g.mean()
    var = ((g - m) ** 2).sum() / n
    c = float((g >= 253).sum()) / n
    r = np.where(g <= 0, 0, np.where(g >= 255, 255, np.floor(g + 0.5))).astype(int)
    cum = np.cumsum(np.bincount(r.ravel(), minlength=256))
    p = int(np.argmax(cum >= math.ceil(0.99 * n)))
    lap = g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:] - 4 * g[1:-1, 1:-1]
    s = float(lap.var() / var) if var > 1e-9 else 0.0
    a, b, cc = g[:-2, :-2], g[:-2, 1:-1], g[:-2, 2:]
    d, f = g[1:-1, :-2], g[1:-1, 2:]
    e, q, rr = g[2:, :-2], g[2:, 1:-1], g[2:, 2:]
    gx = (cc + 2 * f + rr) - (a + 2 * d + e)
    gy = (e + 2 * q + rr) - (a + 2 * b + cc)
    ax, ay = np.abs(gx), np.abs(gy)
    mag = np.zeros_like(g)
    mag[1:-1, 1:-1] = ax + ay
    sec = np.where(ay <= ax * 0.41421356237, 0, np.where(ay >= ax * 2.41421356237, 1, np.where(gx * gy > 0, 2, 3)))
    dirs = np.zeros(g.shape, dtype=int)
    dirs[1:-1, 1:-1] = sec
    core = np.zeros(g.shape, dtype=bool)
    core[2:-2, 2:-2] = True
    ys, xs = np.nonzero(core)
    off = {0: ((0, -1), (0, 1)), 1: ((-1, 0), (1, 0)), 2: ((-1, -1), (1, 1)), 3: ((-1, 1), (1, -1))}
    keep = np.zeros(g.shape, dtype=bool)
    for t, ((y1, x1), (y2, x2)) in off.items():
        sel = dirs[ys, xs] == t
        yy, xx = ys[sel], xs[sel]
        mg = mag[yy, xx]
        ok = (mg > 50) & (mg > mag[yy + y1, xx + x1]) & (mg >= mag[yy + y2, xx + x2])
        keep[yy[ok], xx[ok]] = True
    strong = keep & (mag > 150)
    lab, _ = ndimage.label(keep, structure=np.ones((3, 3)))
    good = np.unique(lab[strong])
    edges = np.isin(lab, good[good > 0])
    return {"s": s, "d": float(edges.sum()) / n, "m": float(m), "p": p, "c": c}


def make_fixtures():
    rng = np.random.RandomState(7)
    H, W = 192, 256
    yy, xx = np.mgrid[0:H, 0:W]

    def checker(cell, lo, hi):
        return np.where(((yy // cell) + (xx // cell)) % 2 == 0, lo, hi).astype(np.float64)

    def box(a, k):
        return ndimage.uniform_filter(a, size=k, mode="nearest")

    smooth = ndimage.gaussian_filter(rng.rand(H, W), 6)
    smooth = 40 + 170 * (smooth - smooth.min()) / (smooth.max() - smooth.min())
    scene = smooth.copy()
    scene[40:120, 60:90] = 20
    scene[100:112, 30:200] = 235
    scene[150:190, 180:250] = 80 + 60 * (xx[150:190, 180:250] % 4 > 1)
    fx = {
        "checker8": checker(8, 64, 192),
        "checker8+box3": box(checker(8, 64, 192), 3),
        "checker8+box5": box(checker(8, 64, 192), 5),
        "checker16+box7": box(checker(16, 64, 192), 7),
        "checker16+box9": box(checker(16, 64, 192), 9),
        "checker1 (every pixel)": checker(1, 0, 255),
        "checker8 dim 20/60": checker(8, 20, 60),
        "checker8 bright 200/250": checker(8, 200, 250),
        "flat 16": np.full((H, W), 16.0),
        "flat 240": np.full((H, W), 240.0),
        "flat 128": np.full((H, W), 128.0),
        "all black": np.zeros((H, W)),
        "all white": np.full((H, W), 255.0),
        "gradient 60-180": 60 + 120 * yy / (H - 1.0),
        "dark + noise 8": np.clip(16 + rng.normal(0, 8, (H, W)), 0, 255),
        "noise 128 +- 40": np.clip(128 + rng.normal(0, 40, (H, W)), 0, 255),
        "smooth scene": scene,
        "smooth scene + noise": np.clip(scene + rng.normal(0, 3, (H, W)), 0, 255),
    }
    return {k: v.astype(np.float32) for k, v in fx.items()}


FIX = make_fixtures()
REF = {k: ref_metrics(v.astype(np.float64)) for k, v in FIX.items()}

print("=== The picture-quality check (QWebEngine) ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_phone_quality_")

try:
    key = bridge.new_key()
    sk_b64, pin = bridge.identity(key)
    hk = handover.HandoverKey(os.path.join(work, "cert1"))

    bridge.RELAYS = ()
    bridge.LEGACY_RELAYS = ()
    bridge.MQTT = ()
    bridge.LEGACY_MQTT = ()
    bridge.NTFY = ""
    bridge.OWN = ""

    raw_page = bridge.phone_page(server.all_phone_texts())
    csp_page = bridge.with_csp(raw_page, connect=(drive_page.API,), frames=(drive_page.HELPER,))

    class _OfflineInterceptor(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            host = info.requestUrl().host().lower()
            if host and host not in ("127.0.0.1", "localhost"):
                info.block(True)

    profile = QWebEngineProfile()
    interceptor = _OfflineInterceptor()
    profile.setUrlRequestInterceptor(interceptor)
    if SHOTS:
        from qgis.PyQt.QtWebEngineWidgets import QWebEngineView
        view = QWebEngineView()
        view.resize(390, 844)
    page = QWebEnginePage(profile)
    if SHOTS:
        view.setPage(page)
        view.show()
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
    csp_errors = []

    def _on_console(lv, msg, ln, src):
        print("  js:", msg, ln, flush=True)
        if "Content Security Policy" in msg:
            csp_errors.append(msg)

    page.javaScriptConsoleMessage = _on_console

    full_link = f"https://photos.biruni-gis.com/p/#k={key}&i={pin}&l=ar&d=1&pk={hk.public}"

    def load_page():
        ready = []
        page.loadFinished.connect(ready.append)
        page.setHtml(csp_page, QUrl(full_link))
        ok = wait(lambda: bool(ready), 15)
        try:
            page.loadFinished.disconnect(ready.append)
        except Exception:
            pass
        return ok

    def js(code):
        box = []
        page.runJavaScript(code, box.append)
        wait(lambda: bool(box), 10)
        return box[0] if box else None

    def ajs(expr, timeout=25):
        page.runJavaScript(
            "window.__r=undefined;(async()=>{try{window.__r=JSON.stringify((await (%s))??null)}"
            "catch(e){window.__r=JSON.stringify('error '+(e&&e.stack||e))}})()" % expr
        )
        wait(lambda: js("window.__r!==undefined") is True, timeout)
        v = js("window.__r")
        return json.loads(v) if isinstance(v, str) else None

    check(load_page(), "phone page loaded with strict CSP")
    check(js("typeof pqMetrics==='function'&&typeof pqVerdict==='function'&&typeof pqGate==='function'") is True,
          "the quality module is in the page")

    # ---- 3a. pqMetrics on synthetic grey pictures --------------------------------------------------------------
    js("window.F32=s=>{const b=atob(s),u=new Uint8Array(b.length);for(let i=0;i<b.length;i++)u[i]=b.charCodeAt(i);return new Float32Array(u.buffer)}")
    near = lambda a, b, abs_, rel=0.0: abs(a - b) <= abs_ + rel * abs(b)  # noqa: E731
    for name, arr in FIX.items():
        h, w = arr.shape
        b64 = base64.b64encode(arr.astype("<f4").tobytes()).decode()
        got = ajs("(async()=>pqMetrics(F32('%s'),%d,%d))()" % (b64, w, h))
        ref = REF[name]
        good = (isinstance(got, dict) and near(got["s"], ref["s"], 1e-9, 1e-6) and abs(got["d"] - ref["d"]) <= 0.005
                and near(got["m"], ref["m"], 1e-6, 1e-9) and got["p"] == ref["p"] and abs(got["c"] - ref["c"]) < 1e-12)
        if isinstance(got, dict):
            print("MEASURED %-26s s=%.5f d=%.4f m=%.2f p=%d c=%.4f   (ref s=%.5f d=%.4f)"
                  % (name, got["s"], got["d"], got["m"], got["p"], got["c"], ref["s"], ref["d"]), flush=True)
        check(good, f"pqMetrics matches the numpy reference on {name} ({got if not isinstance(got, dict) else ''})")
    check(REF["checker8"]["s"] > 20 * REF["checker16+box9"]["s"] and REF["checker8"]["s"] > REF["checker8+box3"]["s"] > REF["checker8+box5"]["s"],
          "the reference itself: blurring lowers s step by step")
    check(REF["flat 128"]["s"] == 0 and REF["flat 128"]["d"] == 0 and REF["all black"]["m"] == 0 and REF["all white"]["c"] == 1.0,
          "flat, black and white give the plain numbers")
    check(REF["dark + noise 8"]["s"] > 5, "noise reads as sharp (a known limit, stated in the module)")
    check(js("pqMetrics(new Float32Array(10),2,5)===null && pqMetrics(null,10,10)===null && pqMetrics(new Float32Array(5),10,10)===null") is True,
          "pqMetrics gives null for a picture that is too small or too short")

    print("TIME %.0f s" % (time.time() - T_START), flush=True)
    # ---- 3b. the verdict order ---------------------------------------------------------------------------------
    V = lambda m, s, d, p, c, th=0.05: js("pqVerdict({m:%s,s:%s,d:%s,p:%s,c:%s},%s)" % (m, s, d, p, c, th))  # noqa: E731
    check(V(10, 5, 0.0, 20, 0) == "cov", "black, no edges: cov")
    check(V(10, 5, 0.0, 20, 0.5) == "cov", "cov comes before bright")
    check(V(10, 5, 0.02, 20, 0) == "dark", "dark with some detail is dark, not cov")
    check(V(30, 5, 0.0, 80, 0) == "dark" and V(100, 5, 0.2, 80, 0) == "dark", "m below 45 or p below 90: dark")
    check(V(100, 0.001, 0.0, 200, 0.5) == "bright", "bright comes before flat and blur")
    check(V(100, 0.001, 0.04, 200, 0.2) == "flat", "flat comes before blur")
    check(V(100, 0.01, 0.2, 200, 0) == "blur" and V(100, 0.05, 0.2, 200, 0) == "soft", "s below T: blur; below 2T: soft")
    check(V(100, 0.0999, 0.2, 200, 0) == "soft" and V(100, 0.1, 0.2, 200, 0) == "ok" and V(100, 3, 0.2, 200, 0.3) == "ok",
          "2T is the edge of soft; c = 0.30 is not bright")
    check(V(100, 0.1, 0.2, 200, 0, 0.15) == "blur" or V(100, 0.1, 0.2, 200, 0, 0.15) == "soft", "T is a parameter")
    check(V(100, 0.1, 0.2, 200, 0, 0.15) == "blur" and V(100, 0.1, 0.2, 200, 0, 0.02) == "ok", "a larger T blurs more")
    check(js("pqVerdict(null,0.05)") == "", "no numbers, no verdict")

    print("TIME %.0f s" % (time.time() - T_START), flush=True)
    # ---- 4. pictures drawn in the page, taken through the capture handler -----------------------------------------
    ajs(r"""(async()=>{localStorage.clear();window.TOASTS=[];window.PUTS=[];window.FC=0;
     const t0=toast;toast=s=>{TOASTS.push(s);t0(s)};
     const p0=put;put=async it=>{PUTS.push(JSON.parse(JSON.stringify(it.meta)));return p0(it)};
     $('file').click=function(){FC++};
     fix={lat:24.7,lon:46.7,acc:4,t:Date.now(),heading:null};
     window.lines=['The quick brown fox jumps over the lazy dog 0123456789','Survey benchmark BM-204 north of the pump house, 14.7 m',
      'Level 3 / Room 12 / Column grid C-7 to D-9, slab edge','Inspection record: valve V-31 closed, pressure 4.2 bar'];
     /* the pictures are drawn at 1280 x 960, so the page shrinks them (the resize path); blur = drawn small and drawn back large */
     window.mkImg=async(kind,q)=>{const W=1280,H=960,c=document.createElement('canvas');c.width=W;c.height=H;const g=c.getContext('2d');
      const text=(bg,fg)=>{g.fillStyle=bg;g.fillRect(0,0,W,H);g.fillStyle=fg;g.font='30px Arial, sans-serif';
       for(let y=0;y<24;y++){g.fillText(lines[y%4]+' '+y,30,45+y*38)}};
      const soften=k=>{const s=document.createElement('canvas');s.width=Math.round(W/k);s.height=Math.round(H/k);const x=s.getContext('2d');
       x.imageSmoothingQuality='high';x.drawImage(c,0,0,s.width,s.height);g.imageSmoothingQuality='high';g.drawImage(s,0,0,W,H)};
      if(kind==='text')text('#e8e4d8','#202020');
      else if(kind==='soft'){text('#e8e4d8','#202020');soften(8)}
      else if(kind==='blur'){text('#e8e4d8','#202020');soften(10)}
      else if(kind==='heavy'){text('#e8e4d8','#202020');soften(16)}
      else if(kind==='dark')text('#161616','#4a4a4a');
      else if(kind==='bright')text('#ffffff','#c8c8c8');
      else if(kind==='black'){g.fillStyle='#060606';g.fillRect(0,0,W,H)}
      else if(kind==='flat'){const G=g.createLinearGradient(0,0,0,H);G.addColorStop(0,'#8fc7e8');G.addColorStop(.55,'#e9dcc0');G.addColorStop(1,'#9c8560');
       g.fillStyle=G;g.fillRect(0,0,W,H);g.fillStyle='#555';g.fillRect(600,240,52,520);g.fillRect(500,300,252,28)}
      else if(kind==='night'){g.fillStyle='#050505';g.fillRect(0,0,W,H);g.fillStyle='#e0d090';g.beginPath();g.arc(320,400,14,0,7);g.fill();g.fillRect(880,480,20,20)}
      return await new Promise(r=>c.toBlob(r,'image/jpeg',q||.92))};
     window.ERRS=[];
     window.feed=async(blob,nowait)=>{const dt=new DataTransfer();dt.items.add(new File([blob],'p.jpg',{type:'image/jpeg'}));
      Object.defineProperty($('file'),'files',{value:dt.files,configurable:true});
      requireName=()=>'Ali';pending={fix:{lat:24.7,lon:46.7,acc:4,t:Date.now()},at:Date.now(),compass:null,f:{}};
      const p=$('file').onchange();p.catch(e=>{ERRS.push(String(e&&e.stack||e))});if(nowait){window.PEND=p;return 1}await p;return 1};
     window.last=()=>PUTS[PUTS.length-1]||null;
     window.reset=()=>{PUTS.length=0;TOASTS.length=0;FC=0;pqBarHide();$('pqSheet').classList.add('hide')};return 1})()""")

    def take(kind):
        """Feed one picture through the capture handler; the gate's numbers and the stored record."""
        ajs("(async()=>{reset();const b=await mkImg('%s');await feed(b);return 1})()" % kind)
        return ajs("({n:PUTS.length,pq:(last()||{}).pq||null,bar:!$('pqBar').classList.contains('hide'),"
                   "toast:TOASTS[TOASTS.length-1]||'',sheet:!$('pqSheet').classList.contains('hide'),fc:FC,pend:pending!==null})")

    def measured(kind, r):
        pq = r["pq"] or {}
        print("MEASURED picture %-8s r=%s s=%s d=%s m=%s p=%s c=%s" % (kind, pq.get("r"), pq.get("s"), pq.get("d"), pq.get("m"),
                                                                    pq.get("p"), pq.get("c")), flush=True)

    r_text = take("text")
    measured("text", r_text)
    check(r_text["n"] == 1 and r_text["pq"] and r_text["pq"]["r"] == "ok" and not r_text["bar"] and not r_text["sheet"],
          f"sharp printed text: ok, stored, no bar ({r_text['pq']})")
    check(r_text["pq"]["v"] == 1 and r_text["pq"]["cal"] == 0 and r_text["pq"]["T"] == 0.05 and r_text["pq"]["re"] == 0
          and "a" not in r_text["pq"], "the record has the default T, cal 0 and no retakes")
    check(photo_quality.clean_pq(r_text["pq"]) == r_text["pq"], "what the page sends passes clean_pq unchanged")
    check(r_text["toast"] == ajs("T.kept"), f"sharp: the plain kept toast ({r_text['toast']!r})")

    r_blur = take("blur")
    measured("blur", r_blur)
    check(r_blur["pq"] and r_blur["pq"]["r"] == "blur" and r_blur["n"] == 1, f"blurred text: blur, stored at once ({r_blur['pq']})")
    check(r_blur["bar"] and not r_blur["sheet"], "blur: the bar shows, the sheet does not")
    check(r_blur["pq"]["s"] < 0.05 and r_blur["pq"]["d"] >= 0.05, "blur: s under T with enough edges to be judged")
    txt = ajs("[$('pqMsg').textContent,$('pqRetake').textContent,$('pqKeep').textContent,T.pqBlur,T.pqRetake,T.pqKeep]")
    check(txt and all(txt) and txt[:3] == txt[3:], f"the bar speaks the page language ({txt[:3] if txt else txt})")
    # the bar closes itself after its time (the 8 s are shortened here)
    js("window.__st=setTimeout;setTimeout=(f,ms,...a)=>window.__st(f,ms===8000?150:ms,...a)")
    take("blur")
    check(wait(lambda: js("$('pqBar').classList.contains('hide')") is True, 5), "the bar closes by itself")
    js("setTimeout=window.__st")
    take("blur")
    if SHOTS:
        js("document.querySelectorAll('main>section').forEach(s=>s.classList.toggle('hide',s.id!=='work'));$('bar').classList.remove('hide')")
        for dark in (0, 1):
            js("document.documentElement.style.colorScheme='%s'" % ("dark" if dark else "light"))
            wait(lambda: False, 1.2)
            view.grab().save(os.path.join(SHOTS, "pq_bar_%d.png" % dark))

    # Keep: the picture is already stored; the bar goes away and nothing else changes
    js("$('pqKeep').click()")
    check(js("$('pqBar').classList.contains('hide')") is True and ajs("PUTS.length") == 1, "Keep closes the bar and nothing is added")

    # Retake from the bar: another picture is asked for; the first stays stored; the next picture carries re=1
    take("blur")
    base_n = ajs("(async()=>(await all()).length)()")
    js("$('pqRetake').click()")
    check(ajs("FC") == 1 and ajs("pending!==null") is True and js("$('pqBar').classList.contains('hide')") is True,
          "Retake on the bar opens the camera again for the same shot")
    check(ajs("(async()=>(await all()).length)()") == base_n, "Retake on the bar deletes nothing")
    ajs("(async()=>{PUTS.length=0;await feed(await mkImg('text'));return 1})()")
    check(ajs("last().pq.re") == 1, "the picture after a retake records re=1")
    ajs("(async()=>{PUTS.length=0;await feed(await mkImg('text'));return 1})()")
    check(ajs("last().pq.re") == 0, "and the next one records re=0 again")

    r_soft = take("soft")
    measured("soft", r_soft)
    check(r_soft["pq"] and r_soft["pq"]["r"] == "soft" and not r_soft["bar"] and r_soft["n"] == 1
          and r_soft["toast"] == ajs("T.kept + ' · ' + T.pqSoft"), f"soft: stored, the hint is on the kept toast, no bar ({r_soft['toast']!r})")

    r_dark = take("dark")
    measured("dark", r_dark)
    check(r_dark["pq"] and r_dark["pq"]["r"] == "dark" and r_dark["bar"] and r_dark["n"] == 1 and not r_dark["sheet"],
          f"dark: stored at once and the bar shows ({r_dark['pq']})")
    r_bright = take("bright")
    measured("bright", r_bright)
    check(r_bright["pq"] and r_bright["pq"]["r"] == "bright" and r_bright["bar"] and r_bright["n"] == 1,
          f"bright: stored at once and the bar shows ({r_bright['pq']})")
    r_flat = take("flat")
    measured("flat", r_flat)
    # a plain scene and a heavily blurred picture measure alike, so neither gets a verdict on focus: only a reminder
    check(r_flat["pq"] and r_flat["pq"]["r"] == "flat" and not r_flat["bar"] and r_flat["n"] == 1
          and r_flat["toast"] == ajs("T.kept + ' · ' + T.pqFlat"),
          f"a plain scene is stored at once, with the little-detail reminder on the kept toast and no bar ({r_flat['toast']!r})")
    r_heavy = take("heavy")
    measured("heavy", r_heavy)
    check(r_heavy["n"] == 1 and r_heavy["pq"] is not None and r_heavy["pq"]["r"] in ("blur", "flat") and not r_heavy["sheet"],
          f"a heavily blurred picture is stored (a plain scene or blurred; see the report) ({r_heavy['pq']})")
    # a night scene with two small lights has almost no detail: it reads as a covered lens and the surveyor decides
    ajs("(async()=>{reset();await feed(await mkImg('night'),true);return 1})()")
    check(wait(lambda: js("!$('pqSheet').classList.contains('hide')") is True, 10), "a night scene with two lights opens the covered-lens sheet")
    js("$('pqSheetKeep').click()")
    check(wait(lambda: ajs("PUTS.length") == 1, 10) and ajs("last().pq.r") == "cov" and ajs("last().pq.a") == "k",
          "Keep anyway stores the night picture")
    measured("night", {"pq": ajs("last().pq")})

    # the bar goes after 8 s and a new picture clears the old bar
    take("blur")
    ajs("(async()=>{await feed(await mkImg('text'));return 1})()")
    check(js("$('pqBar').classList.contains('hide')") is True, "a new picture closes the bar of the old one")

    print("TIME %.0f s" % (time.time() - T_START), flush=True)
    # ---- the covered-lens sheet: the only blocking case ------------------------------------------------------
    ajs("(async()=>{reset();await feed(await mkImg('black'),true);return 1})()")
    check(wait(lambda: js("!$('pqSheet').classList.contains('hide')") is True, 10), "black picture: the sheet opens")
    check(ajs("PUTS.length") == 0 and ajs("pending!==null") is True, "while the sheet is open nothing is stored and the shot waits")
    txt = ajs("[$('pqSheetMsg').textContent,$('pqSheetRe').textContent,$('pqSheetKeep').textContent]")
    check(txt and all(txt), f"the sheet has its message and both buttons ({txt})")
    if SHOTS:
        for dark in (0, 1):
            js("document.documentElement.style.colorScheme='%s'" % ("dark" if dark else "light"))
            wait(lambda: False, 1.2)
            view.grab().save(os.path.join(SHOTS, "pq_sheet_%d.png" % dark))
    js("$('pqSheetKeep').click()")
    check(wait(lambda: ajs("PUTS.length") == 1, 10), "Keep anyway stores the picture")
    pq = ajs("last().pq")
    measured("black", {"pq": pq})
    check(pq and pq["r"] == "cov" and pq["a"] == "k" and photo_quality.clean_pq(pq) == pq, f"stored with r=cov and a=k ({pq})")
    check(js("$('pqSheet').classList.contains('hide')") is True and js("$('pqBar').classList.contains('hide')") is True,
          "the sheet is closed after Keep anyway, no bar for a covered picture")
    wait(lambda: ajs("TOASTS.length") >= 1, 10)
    check(ajs("TOASTS[TOASTS.length-1]") == ajs("T.kept"), f"Keep anyway gives the plain kept toast ({ajs('TOASTS')})")

    # Retake on the sheet: nothing is stored, the camera is asked for again, the shot stays for the next picture
    ajs("(async()=>{reset();await feed(await mkImg('black'),true);return 1})()")
    wait(lambda: js("!$('pqSheet').classList.contains('hide')") is True, 10)
    before = ajs("(async()=>(await all()).length)()")
    js("pending.at=1;window.OLDAT=pending.at;$('pqSheetRe').click()")
    check(wait(lambda: ajs("FC") == 1, 10), "Retake on the sheet clicks the camera input again")
    check(ajs("(async()=>{await PEND;return PUTS.length})()") == 0 and ajs("(async()=>(await all()).length)()") == before,
          "Retake on the sheet stores nothing")
    check(ajs("pending!==null&&pending.at>OLDAT") is True, "the shot stays pending with a fresh time for the next picture")
    ajs("(async()=>{await feed(await mkImg('text'));return 1})()")
    check(ajs("PUTS.length") == 1 and ajs("last().pq.re") == 1 and ajs("last().pq.r") == "ok",
          "the picture after the sheet's retake is stored with re=1")

    # a retake that cannot start (no position) keeps the picture: nothing is dropped without a working Retake
    ajs("(async()=>{reset();const f0=shotFix;shotFix=()=>null;window.__f0=f0;await feed(await mkImg('black'),true);return 1})()")
    wait(lambda: js("!$('pqSheet').classList.contains('hide')") is True, 10)
    js("$('pqSheetRe').click()")
    check(wait(lambda: ajs("PUTS.length") == 1, 10) and ajs("last().pq.a") == "k",
          "a Retake that cannot open the camera keeps the picture instead of losing it")
    ajs("(async()=>{shotFix=window.__f0;return 1})()")

    # a page sent to the background while the sheet is open keeps the picture
    ajs("(async()=>{reset();await feed(await mkImg('black'),true);return 1})()")
    wait(lambda: js("!$('pqSheet').classList.contains('hide')") is True, 10)
    js("Object.defineProperty(document,'visibilityState',{get:()=>'hidden',configurable:true});document.dispatchEvent(new Event('visibilitychange'))")
    check(wait(lambda: ajs("PUTS.length") == 1, 10) and ajs("last().pq.a") == "k", "a hidden page keeps the picture")
    js("delete document.visibilityState")

    print("TIME %.0f s" % (time.time() - T_START), flush=True)
    # ---- a picture that cannot be decoded, or a decode that never ends ---------------------------------------
    t0 = time.time()
    ajs("(async()=>{reset();await feed(new Blob([new Uint8Array([255,216,255,224,0,16,74,70,73,70,0,1,1,0,0,1,0,1,0,0,255,217])],{type:'image/jpeg'}));return 1})()")
    dt = time.time() - t0
    check(ajs("PUTS.length") == 1 and ajs("last().pq") is None and dt < 1.8 and ajs("TOASTS[TOASTS.length-1]") == ajs("T.kept"),
          f"an 18-byte JPEG: stored, no pq, no message, no wait ({dt:.2f} s, {ajs('TOASTS')}, {ajs('last()')})")
    ajs("(async()=>{reset();await feed(new Blob([new Uint8Array(1200).fill(7)],{type:'image/jpeg'}));return 1})()")
    check(ajs("PUTS.length") == 1 and ajs("last().pq") is None and not js("!$('pqBar').classList.contains('hide')"),
          "1,200 bytes of nothing: stored, no pq, no bar")
    ajs("(async()=>{reset();const b=atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='),"
        "u=new Uint8Array(b.length);for(let i=0;i<b.length;i++)u[i]=b.charCodeAt(i);await feed(new Blob([u],{type:'image/png'}));return 1})()")
    check(ajs("PUTS.length") == 1 and ajs("last().pq") is None, "a 1 x 1 picture is too small to judge: no verdict, stored")
    js("window.__draw=pqDraw;pqDraw=()=>new Promise(()=>{})")
    t0 = time.time()
    ajs("(async()=>{reset();await feed(await mkImg('blur'));return 1})()", timeout=30)
    dt = time.time() - t0
    check(ajs("PUTS.length") == 1 and ajs("last().pq") is None and 1.8 <= dt < 6.0 and js("$('pqBar').classList.contains('hide')") is True,
          f"a decode that never ends: after the 2 s limit the picture is stored without a verdict ({dt:.2f} s)")
    js("pqDraw=window.__draw")
    t0 = time.time()
    ajs("(async()=>{reset();await feed(await mkImg('text'));return 1})()")
    check(ajs("last().pq.r") == "ok", f"the gate works again after a timeout ({time.time() - t0:.2f} s)")
    # a throwing gate must not stop the capture (the page guards the call)
    js("window.__g=pqGate;pqGate=async()=>{throw new Error('boom')}")
    ajs("(async()=>{reset();await feed(await mkImg('text'));return 1})()")
    check(ajs("PUTS.length") == 1 and ajs("last().pq") is None, "a gate that throws: the picture is stored")
    js("pqGate=window.__g")

    errs = ajs("ERRS")
    check(errs == [], f"no capture handler threw ({errs})")

    print("TIME %.0f s" % (time.time() - T_START), flush=True)
    # ---- the two decode routes: resize at decode (the default) and the plain canvas path -----------------------
    both = {}
    for route in ("resize", "canvas"):
        if route == "canvas":
            js("window.CIB=0;window.__cib=createImageBitmap;createImageBitmap=(b)=>{CIB++;return window.__cib(b)}")   # options ignored: a full decode, drawImage scales
        both[route] = ajs("(async()=>{const o={};for(const k of ['text','soft','blur']){o[k]=await pqMeasure(await mkImg(k))}return o})()")
    check(js("CIB") > 0, f"the plain route really ran without the resize options ({js('CIB')} decodes)")
    js("createImageBitmap=window.__cib")
    for k in ("text", "soft", "blur"):
        a, b = both["resize"][k], both["canvas"][k]
        print("MEASURED route %-5s resize s=%.4f d=%.4f m=%.1f | canvas-scaled s=%.4f d=%.4f m=%.1f"
              % (k, a["s"], a["d"], a["m"], b["s"], b["d"], b["m"]), flush=True)
    check(all(both["resize"][k] and both["canvas"][k] for k in ("text", "soft", "blur")), "both decode routes give numbers")
    check(both["resize"]["text"]["s"] > 2 * 0.05 and both["canvas"]["text"]["s"] > 2 * 0.05
          and both["resize"]["blur"]["s"] < 0.05 and both["canvas"]["blur"]["s"] < 0.05,
          "sharp reads sharp and blurred reads blurred on both routes")

    print("TIME %.0f s" % (time.time() - T_START), flush=True)
    # ---- the sharpness check for this phone ------------------------------------------------------------------
    check(js("!!$('exportCard').querySelector('#pqCalBtn')") is True, "the check sits in the export card")
    n0 = ajs("(async()=>(await all()).length)()")
    ajs("""(async()=>{reset();window.CF=0;$('pqCalFile').click=function(){CF++};
     const oa=pqCalAdd;pqCalAdd=f=>{window.CALP=oa(f);return window.CALP};
     window.CFILE=async k=>{const b=await mkImg(k),dt=new DataTransfer();dt.items.add(new File([b],'c.jpg',{type:'image/jpeg'}));
      Object.defineProperty($('pqCalFile'),'files',{value:dt.files,configurable:true});$('pqCalFile').onchange();await window.CALP;return 1};return 1})()""")
    js("$('pqCalBtn').click()")
    note = js("$('pqCalNote').textContent") or ""
    check(js("CF") == 1 and ajs("T.pqCalHow") in note and ajs("T.pqCalNum.replace('{i}','1')") in note
          and not js("$('pqCalNote').classList.contains('hide')"), f"the first tap asks for the first of five pictures ({note!r})")
    # a picture with nothing to judge is refused and not counted
    ajs("CFILE('flat')")
    note = js("$('pqCalNote').textContent") or ""
    check(ajs("PQ.cals.length") == 0 and ajs("T.pqCalLow") in note and ajs("T.pqCalNum.replace('{i}','1')") in note,
          f"a picture without detail is not counted ({note!r})")
    # five soft pictures: T = 0.35 x the median of the five, kept between 0.02 and 0.15
    s_soft = ajs("(async()=>Math.min(20,(await pqMeasure(await mkImg('soft'))).s))()")
    for i in range(5):
        ajs("CFILE('soft')")
        if i < 4:
            note = js("$('pqCalNote').textContent") or ""
            check(ajs("PQ.cals.length") == i + 1 and ajs("T.pqCalNum.replace('{i}','%d')" % (i + 2)) in note,
                  f"picture {i + 1} is counted and the note says picture {i + 2} is next")
    th = ajs("PQ.th")
    want = min(0.15, max(0.02, 0.35 * s_soft))
    print("MEASURED calibration: soft s=%.4f -> T=%s (expected %.4f)" % (s_soft, th, want), flush=True)
    check(ajs("PQ.cal") == 1 and th is not None and 0.02 <= th <= 0.15 and abs(th - want) < 1e-9,
          f"five pictures set T = clamp(0.35 x median) within 0.02 - 0.15 ({th})")
    saved = ajs("JSON.parse(localStorage.getItem('biruni-pq-cal'))")
    check(saved and abs(saved["T"] - th) < 1e-4 and saved["n"] == 5, f"T is kept in localStorage ({saved})")
    check(ajs("(async()=>(await all()).length)()") == n0 and ajs("PUTS.length") == 0, "the calibration pictures are never stored")
    check(ajs("T.pqCalDone") in (js("$('pqCalNote').textContent") or "") and ajs("PQ.cals") is None, "the note says the check is set")
    ajs("(async()=>{reset();await feed(await mkImg('text'));return 1})()")
    check(ajs("last().pq.cal") == 1 and abs(ajs("last().pq.T") - round(th, 3)) < 1e-9, "later pictures carry cal=1 and the new T")
    # a second run starts fresh; sharp text gives a large s, so T is clamped at 0.15
    s_text = ajs("(async()=>Math.min(20,(await pqMeasure(await mkImg('text'))).s))()")
    js("$('pqCalBtn').click()")
    for i in range(5):
        ajs("CFILE('text')")
    th2 = ajs("PQ.th")
    want2 = min(0.15, max(0.02, 0.35 * s_text))
    print("MEASURED calibration: text s=%.4f -> T=%s (expected %.4f)" % (s_text, th2, want2), flush=True)
    check(th2 is not None and abs(th2 - want2) < 1e-9 and 0.02 <= th2 <= 0.15, f"a second check replaces the first ({th2})")
    # the verdict follows the new T
    ajs("(async()=>{PQ.th=0.15;PQ.cal=1;reset();await feed(await mkImg('soft'));return 1})()")
    check(ajs("last().pq.r") in ("blur", "soft") and ajs("last().pq.T") == 0.15, "pictures are judged against the new T")
    # a stored value outside the range is ignored when the page starts
    js("localStorage.setItem('biruni-pq-cal',JSON.stringify({T:0.9,n:5}))")
    check(load_page() and ajs("PQ.th") == 0.05 and ajs("PQ.cal") == 0, "an out-of-range stored T is ignored: default 0.05, cal 0")
    js("localStorage.setItem('biruni-pq-cal','not json')")
    check(load_page() and ajs("PQ.th") == 0.05 and ajs("PQ.cal") == 0, "a broken stored value is ignored")
    js("localStorage.setItem('biruni-pq-cal',JSON.stringify({T:0.08,n:5}))")
    check(load_page() and ajs("PQ.th") == 0.08 and ajs("PQ.cal") == 1, "a stored T inside the range is used")
    check(not csp_errors, f"no policy violation ({csp_errors[:2]})")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("\nALL PASS" if not failures else f"\n{len(failures)} FAILED", flush=True)
for f in failures:
    print(" -", f)
os._exit(1 if failures else 0)
