r"""Barcode reader assets for the phone page (Task 03).

- the vendored zxing-wasm files match VERSION.json;
- the built photos site has p/scan.js and p/zxing_reader.wasm, both signed in release.json;
- the phone pages (photos site and LAN server) carry the wasm's sha256 in SCAN_WASM_SHA;
- the photos site _headers gives p/scan.js its own strict CSP;
- the LAN routes /scan.js and /zxing_reader.wasm answer 200 with the right content types;
- QWebEngine smoke test: the real worker, under its strict CSP, reads a QR code made by segno.

Run: engine\bin\python-qgis.bat tests\test_scan_assets.py
"""
from functools import partial
import hashlib
import io
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from biruni.field_photos import bridge, server  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def sha_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


ZX = bridge.ZXING_DIR
WORKER_CSP = "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'none'"
print("=== Barcode reader assets (Task 03) ===", flush=True)

# ---- 1. vendored files ---------------------------------------------------------------------------------------------
meta = json.load(open(os.path.join(ZX, "VERSION.json"), encoding="utf-8"))
check(meta.get("package") == "zxing-wasm" and meta.get("version") == "3.1.9", "VERSION.json pins zxing-wasm 3.1.9")
for name, info in sorted((meta.get("files") or {}).items()):
    path = os.path.join(ZX, name)
    ok = os.path.isfile(path) and sha_file(path) == info.get("sha256") and os.path.getsize(path) == info.get("bytes")
    check(ok, f"vendored {name} matches VERSION.json (sha256 and size)")
check(set(meta.get("files") or {}) >= {"zxing_reader.wasm", "zxing_reader.iife.js", "LICENSE-zxing-wasm.txt",
                                       "LICENSE-zxing-cpp.txt"}, "VERSION.json lists the wasm, the glue and both licences")
WASM_SHA = sha_file(bridge.scan_wasm_path())
check(bridge.scan_wasm_sha() == WASM_SHA and re.fullmatch(r"[0-9a-f]{64}", WASM_SHA or ""), "bridge.scan_wasm_sha() is the wasm sha256")
worker = bridge.scan_worker_js()
check(open(os.path.join(ZX, "scan.js"), encoding="utf-8", newline="").read() == worker,
      "vendor/zxing/scan.js (LAN route) equals bridge.scan_worker_js()")
glue = open(bridge.scan_glue_path(), encoding="utf-8").read()
check(worker.startswith(glue.replace("\r\n", "\n").rstrip("\n")), "scan.js starts with the unmodified vendored glue")
check("new Function" not in glue and not re.search(r"[^\w.]eval\(", glue), "the glue has no eval / new Function (strict worker CSP is enough)")
check("fetch(" not in bridge.SCAN_WORKER_JS and "importScripts" not in bridge.SCAN_WORKER_JS,
      "the worker loop never fetches or imports anything")
notice = open(os.path.join(ROOT, "NOTICE.txt"), encoding="utf-8").read()
check("zxing-wasm 3.1.9" in notice and "LICENSE-zxing-cpp.txt" in notice, "NOTICE.txt lists zxing-wasm and zxing-cpp for the phone page")

# ---- 2. build ------------------------------------------------------------------------------------------------------
WORK = tempfile.mkdtemp(prefix="biruni-scan-")
SITE = os.path.join(WORK, "site")
PHOTOS = SITE + "-photos"
try:
    proc = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "build_bridge_page.py"), SITE], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    check(proc.returncode == 0, f"build_bridge_page.py builds the sites (exit {proc.returncode})")
    if proc.returncode:
        print(proc.stdout[-1500:], proc.stderr[-1500:])
    p_js, p_wasm = os.path.join(PHOTOS, "p", "scan.js"), os.path.join(PHOTOS, "p", "zxing_reader.wasm")
    check(os.path.isfile(p_js) and open(p_js, encoding="utf-8", newline="").read() == worker, "photos site has p/scan.js (the built worker)")
    check(os.path.isfile(p_wasm) and sha_file(p_wasm) == WASM_SHA, "photos site has p/zxing_reader.wasm (same bytes)")
    rel = json.load(open(os.path.join(PHOTOS, "release.json"), encoding="utf-8"))
    files = json.dumps(rel)
    check("p/scan.js" in files and "p/zxing_reader.wasm" in files, "release.json signs p/scan.js and p/zxing_reader.wasm")
    page = open(os.path.join(PHOTOS, "p", "index.html"), encoding="utf-8").read()
    check(f"const SCAN_WASM_SHA='{WASM_SHA}'" in page, "photos phone page bakes SCAN_WASM_SHA = wasm sha256")
    check(page.count("const SCAN_WASM_SHA=") == 1 and "__SCAN_WASM_SHA__" not in page, "SCAN_WASM_SHA is defined once, no placeholder left")
    hdr = open(os.path.join(PHOTOS, "_headers"), encoding="utf-8").read()
    check(f"/p/scan.js\n  Content-Security-Policy: {WORKER_CSP}\n  Content-Type: text/javascript\n" in hdr,
          "_headers gives /p/scan.js its own strict CSP and text/javascript")
    m = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)"', page)
    pol = m.group(1) if m else ""
    check("worker-src 'self'" in pol and "wasm-unsafe-eval" not in pol and "unsafe-eval" not in pol,
          "the phone page CSP allows the same-origin worker and stays without any eval")

    # ---- 3. LAN server ---------------------------------------------------------------------------------------------
    lan = server.render_page(server.all_phone_texts()).decode("utf-8")
    check(f"const SCAN_WASM_SHA='{WASM_SHA}'" in lan and "__SCAN_WASM_SHA__" not in lan, "LAN phone page bakes SCAN_WASM_SHA too")
    port = free_port()
    srv = server.PhotoServer(os.path.join(WORK, "srv_photos"), os.path.join(WORK, "certs"), server.all_phone_texts(),
                             port=port, addresses=("127.0.0.1",), bind="127.0.0.1")
    ctx = ssl._create_unverified_context()
    try:
        base = f"https://127.0.0.1:{port}/{srv.token}/"
        for route, ctype, want in (("scan.js", "javascript", worker.encode("utf-8")),
                                   ("zxing_reader.wasm", "application/wasm", None)):
            with urllib.request.urlopen(base + route, context=ctx, timeout=10) as r:
                body, code, ct = r.read(), r.status, r.headers.get("Content-Type", "")
            same = body == want if want is not None else hashlib.sha256(body).hexdigest() == WASM_SHA
            check(code == 200 and ctype in ct and same, f"LAN /{route} answers 200, {ct}, right bytes")
    finally:
        srv.stop()

    # ---- 4. QWebEngine smoke test: the real worker reads a real QR -----------------------------------------------
    import segno
    from qgis.PyQt.QtCore import QEventLoop, QTimer, QUrl
    from qgis.PyQt.QtWidgets import QApplication
    from qgis.PyQt.QtWebEngineCore import QWebEnginePage, QWebEngineProfile

    TEXT = "BIRUNI-SCAN-2026 / pole 42"
    buf = io.BytesIO()
    segno.make(TEXT, error="m").save(buf, kind="png", scale=8, border=4)
    smoke = os.path.join(WORK, "smoke")
    os.makedirs(smoke)
    open(os.path.join(smoke, "qr.png"), "wb").write(buf.getvalue())
    shutil.copy(p_js, os.path.join(smoke, "scan.js"))
    shutil.copy(p_wasm, os.path.join(smoke, "zxing_reader.wasm"))
    open(os.path.join(smoke, "index.html"), "w", encoding="utf-8").write("""<!doctype html><meta charset="utf-8"><script>
window.R={state:'start'};
(async()=>{try{
 R.step='fetch';const wasm=await (await fetch('zxing_reader.wasm')).arrayBuffer();
 R.step='img';const img=await createImageBitmap(await (await fetch('qr.png')).blob());R.step='canvas';
 const c=document.createElement('canvas');c.width=img.width;c.height=img.height;
 const g=c.getContext('2d');g.drawImage(img,0,0);const data=g.getImageData(0,0,c.width,c.height);
 R.step='worker';const w=new Worker('scan.js');
 w.onerror=e=>{R={state:'error',msg:String(e.message||e)}};
 w.onmessage=e=>{if(e.data&&e.data.text){R={state:'done',text:e.data.text,format:e.data.format}}
   else{R.tries=(R.tries||0)+1;if(R.tries<20)setTimeout(()=>w.postMessage({image:data}),150);else R={state:'none'}}};
 w.postMessage({wasm},[wasm]);
 w.postMessage({image:data});
 R.state='posted';
}catch(e){R={state:'error',msg:String(e)}}})();
</script>""")
    seen = {}

    class H(SimpleHTTPRequestHandler):
        def end_headers(self):
            if self.path.split("?")[0].endswith("/scan.js"):
                seen["csp"] = True
                self.send_header("Content-Security-Policy", WORKER_CSP)
            super().end_headers()

        def log_message(self, *a):
            pass

    H.extensions_map = dict(SimpleHTTPRequestHandler.extensions_map, **{".wasm": "application/wasm", ".js": "text/javascript"})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(H, directory=smoke))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    app = QApplication.instance() or QApplication(sys.argv)
    profile = QWebEngineProfile()
    wp = QWebEnginePage(profile)
    msgs = []
    wp.javaScriptConsoleMessage = lambda lvl, m, line, src: msgs.append(m)
    wp.load(QUrl(f"http://127.0.0.1:{httpd.server_address[1]}/index.html"))
    result = {}
    deadline = time.time() + 40
    while time.time() < deadline:
        loop = QEventLoop()
        wp.runJavaScript("JSON.stringify(window.R||null)", lambda v: (result.update(v=v), loop.quit()))
        QTimer.singleShot(400, loop.quit)
        loop.exec()
        r = json.loads(result.get("v") or "null") or {}
        if r.get("state") in ("done", "error", "none"):
            break
        t = QEventLoop()
        QTimer.singleShot(250, t.quit)
        t.exec()
    httpd.shutdown()
    check(seen.get("csp"), "smoke test served scan.js with the strict worker CSP")
    check(r.get("state") == "done" and r.get("text") == TEXT,
          f"the real worker (strict CSP, wasm passed in) reads the segno QR ({r}; console: {msgs[-3:]})")
    check("QR" in str(r.get("format", "")).upper(), f"the worker reports the format ({r.get('format')})")
    del wp, profile
finally:
    shutil.rmtree(WORK, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
