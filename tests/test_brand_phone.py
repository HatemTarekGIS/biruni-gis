r"""Signed BRBR1 company identity on the strict-CSP phone page.

Run: engine\bin\python-qgis.bat tests\test_brand_phone.py
"""
import base64
import hashlib
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request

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

from biruni.field_photos import brand, bridge  # noqa: E402
from biruni.field_photos.recipients import canonical, sign_with  # noqa: E402
from biruni.field_photos.server import PhotoServer, all_phone_texts, render_page  # noqa: E402

failures = []
CSP_ERRORS = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def wait(cond, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


class Page(QWebEnginePage):
    def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802
        if "Content Security Policy" in message:
            CSP_ERRORS.append(message)


result = {}


def js(page, expr):
    result.pop("v", None)
    page.runJavaScript(expr, lambda v: result.update(v=v))
    wait(lambda: "v" in result)
    return result.get("v")


def async_js(page, expr):
    js(page, f"window.__brDone=false;window.__brOut=null;(async()=>{{try{{window.__brOut=await ({expr})}}catch(e){{window.__brOut={{error:String(e&&e.message||e)}}}}finally{{window.__brDone=true}}}})();1")
    wait(lambda: js(page, "window.__brDone") is True)
    return js(page, "window.__brOut")


class FakeSettings:
    def __init__(self):
        self.d = {}

    def value(self, key, default=None):
        return self.d.get(key, default)

    def setValue(self, key, value):  # noqa: N802
        self.d[key] = value


def signed(sk, seq, room, name="Signed Survey", welcome="Welcome signed", accent="2563EB", lg=None):
    doc = {"ac": accent, "lg": lg, "made": int(time.time()), "n": name, "room": room,
           "seq": seq, "v": 1, "w": welcome}
    text = canonical(doc)
    pub, sig = sign_with(sk, text, prefix="BRBR1|")
    return {"l": text, "ip": pub, "is": sig}


work = tempfile.mkdtemp()
texts = all_phone_texts()
raw = bridge.phone_page(texts)
html = bridge.with_csp(raw)
check(html.count("<script>") == 1 and html.count("<style>") == 1, "phone page keeps one script and one style")

node = shutil.which("node") or r"C:\Program Files\nodejs\node.exe"
if os.path.isfile(node):
    script_path = os.path.join(work, "brand-phone.js")
    with open(script_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(html.split("<script>", 1)[1].split("</script>", 1)[0])
    proc = subprocess.run([node, "--check", script_path], capture_output=True, text=True)
    check(proc.returncode == 0, "extracted phone script passes node --check " + proc.stderr[:160])

key = bridge.new_key()
settings = FakeSettings()
sk, pin = bridge.identity(key, settings=settings)
url = QUrl(f"https://phone.invalid/p/#k={key}&i={pin}&l=en&bn=Fragment%20Office&bc=DC2626")
page = Page(profile)
page.setHtml(html, url)
check(wait(lambda: js(page, "typeof brTake") == "function", 20), "strict-CSP page loads the brand block")

# Shared Python/JS validation and integer-colour vectors.
vectors = json.load(open(os.path.join(HERE, "brand_vectors.json"), encoding="utf-8"))
for v in vectors["clean"]:
    payload = json.dumps(v["in"], ensure_ascii=False)
    got = js(page, f"(()=>{{try{{return {{out:brClean({payload})}}}}catch(e){{return {{error:e.message}}}}}})()")
    expected = {"error": v["error"]} if "error" in v else {"out": v["out"]}
    check(got == expected, f"brClean vector {v['id']} equals Python")
for i, v in enumerate(vectors["derive"]):
    ac = json.dumps(v["ac"])
    got = js(page, f"(()=>{{try{{return {{out:brVars({ac})}}}}catch(e){{return {{error:e.message}}}}}})()")
    expected = {"error": v["error"]} if "error" in v else {"out": v["out"]}
    check(got == expected, f"brVars vector {i} equals Python")

# Fragment fallback, refusal cases, signed priority and rollback.
check(js(page, "$('title').textContent") == "Fragment Office", "fragment fallback paints the header title")
check(js(page, "$('brTag').textContent") == "Name from the link: not verified" and js(page, "$('brTag').classList.contains('hide')") is False
      and js(page, "document.documentElement.style.getPropertyValue('--accent')") == "",
      "a name from the link is tagged not verified and does not repaint the colours")
env1 = signed(sk, 101, key[:12])
bad = dict(env1)
bad["is"] = ("A" if env1["is"][0] != "A" else "B") + env1["is"][1:]
check(async_js(page, f"brTake({json.dumps(bad)})") is False, "brTake refuses a bad signature")
check(async_js(page, f"brTake({json.dumps(env1)})") is True
      and js(page, "$('title').textContent") == "Signed Survey", "valid signed brand overrides the fragment")
check(js(page, "$('brTag').textContent").endswith("Verified by your office") and js(page, "$('brTag').classList.contains('ok')") is True
      and js(page, "document.documentElement.style.getPropertyValue('--accent')") != "",
      "the signed brand shows the verified mark and its colours")
check("Signed Survey" in (js(page, "$('toast').textContent") or ""),
      "the office's signed name replacing the link's name is told once (toast)")
# the office sends its signed identity with every greeting: the very same one again is no refused message
n0 = js(page, "SIG.refused||0")
check(async_js(page, f"brTake({json.dumps(env1)})") is True and js(page, "SIG.refused||0") == n0,
      "the same signed brand sent again is taken quietly")
for label, env in (("a lower sequence", signed(sk, 100, key[:12])),
                   ("the same sequence with another text", signed(sk, 101, key[:12], "Other Survey"))):
    check(async_js(page, f"brTake({json.dumps(env)})") is False and js(page, "SIG.refused||0") == n0 + 1
          and js(page, "$('title').textContent") == "Signed Survey", f"brTake refuses {label}, and counts it")
    n0 += 1

other_room = signed(sk, 102, "other-room12")
check(async_js(page, f"brTake({json.dumps(other_room)})") is False, "brTake refuses another room")

no_pin = Page(profile)
no_pin.setHtml(html, QUrl(f"https://nopin.invalid/p/#k={key}&l=en"))
check(wait(lambda: js(no_pin, "typeof brTake") == "function", 20)
      and async_js(no_pin, f"brTake({json.dumps(env1)})") is False, "brTake refuses a missing pin")

png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
logo_b64 = base64.b64encode(png).decode("ascii")
logo_hash = hashlib.sha256(png).hexdigest()
check(async_js(page, f"brLogoTake({'0'*64!r},{logo_b64!r})") is False
      and not js(page, "!!$('brLogo').getAttribute('src')"), "brl with a wrong hash is dropped")

env2 = signed(sk, 102, key[:12], "Cached Office", "Cached welcome", "16A34A",
              {"h": logo_hash, "n": len(png), "px": [1, 1]})
check(async_js(page, f"brTake({json.dumps(env2)})") is True
      and async_js(page, f"brLogoTake({logo_hash!r},{logo_b64!r})") is True, "signed logo hash is accepted")
check(js(page, "$('byline').textContent") == "Biruni GIS", "Biruni GIS byline is always visible")

# Brand text is constrained to the three allowed slots, not trust UI.
js(page, "$('st').textContent='network warning';$('consTitle').textContent='consent';$('consBody').textContent='body';1")
trust_text = js(page, "[$('st').textContent,$('consSheet').textContent,$('iosGate').textContent,$('eodSheet').textContent].join('|')") or ""
check("Cached Office" not in trust_text and "Cached welcome" not in trust_text,
      "brand text never appears in banners, consent, iOS gate or end-of-day sheet")

# Same origin/profile: the verified brand and logo survive a reload.
reload_page = Page(profile)
reload_page.setHtml(html, url)
check(wait(lambda: js(reload_page, "$('title')&&$('title').textContent") == "Cached Office", 20)
      and js(reload_page, "!!$('brLogo').getAttribute('src')") is True, "cached signed brand survives reload")

empty = signed(sk, 103, key[:12], "", "", "", None)
check(async_js(reload_page, f"brTake({json.dumps(empty)})") is True
      and js(reload_page, "$('title').textContent") == "Biruni GIS"
      and js(reload_page, "!!$('brLogo').getAttribute('src')") is False, "empty signed brand resets Biruni's look")

# Local rendering bakes the identity; an unreplaced placeholder stays inert.
baked_doc = {"n": "Baked Office", "w": "Baked welcome", "ac": "7C3AED", "lg": None, "_logo": b""}
baked_html = bridge.with_csp(render_page(texts, brand=baked_doc).decode("utf-8"))
baked_page = Page(profile)
baked_page.setHtml(baked_html, QUrl("https://baked.invalid/local/"))
check(wait(lambda: js(baked_page, "$('title')&&$('title').textContent") == "Baked Office", 20),
      "local page works with a baked brand")
inert_html = html.replace("const DEF='", "const DEF='")  # bridge.phone_page has already blanked __BRAND__
check("__BRAND__" not in inert_html and "BRAND64=''" in inert_html, "hosted phone page blanks the brand placeholder")
raw_page = render_page(texts).decode("utf-8").replace("BRAND64=''", "BRAND64='__BRAND__'")
raw_page = bridge.with_csp(raw_page)
inert_page = Page(profile)
inert_page.setHtml(raw_page, QUrl("https://inert.invalid/local/"))
check(wait(lambda: js(inert_page, "$('title')&&$('title').textContent") == "Biruni GIS", 20),
      "an unreplaced __BRAND__ placeholder is inert")

# Real local route: baked HTML and brand.png bytes.
office = os.path.join(work, "office")
photos = os.path.join(work, "photos")
os.makedirs(office)
os.makedirs(photos)
meta = {"h": logo_hash, "n": len(png), "px": [1, 1]}
brand.save({"seq": 1, "n": "Server Office", "w": "From server", "ac": "2563EB", "lg": meta}, folder=office)
with open(brand.logo_path(office), "wb") as f:
    f.write(png)
with open(brand.logo_src_path(office), "wb") as f:
    f.write(png)
srv = None
try:
    port = free_port()
    srv = PhotoServer(photos, office, texts, port=port, bind="127.0.0.1")
    ctx = ssl._create_unverified_context()
    base = f"https://127.0.0.1:{port}/{srv.token}/"
    served_html = urllib.request.urlopen(base, context=ctx, timeout=10).read().decode("utf-8")
    served_logo = urllib.request.urlopen(base + "brand.png", context=ctx, timeout=10).read()
    check("BRAND64=''" not in served_html and served_logo == png, "local server bakes the brand and serves brand.png")
finally:
    if srv is not None:
        srv.stop()

check(not CSP_ERRORS, "zero CSP violations: " + "; ".join(CSP_ERRORS[:2]))

for p in (page, no_pin, reload_page, baked_page, inert_page):
    p.deleteLater()
shutil.rmtree(work, ignore_errors=True)
if failures:
    print(f"\n{len(failures)} FAILED / {len(failures)}", flush=True)
    raise SystemExit(1)
print("\nALL PASS", flush=True)
