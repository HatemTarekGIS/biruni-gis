r"""The live phone preview core (field_photos/phone_preview.py + phone_preview_host.py).

A helper process renders the real phone page offscreen and answers with PNG frames. Checked here:
  - the helper starts and reports ready; frames are real pictures (not flat), the frame protocol parses
  - an Arabic draft gives dir=rtl; form labels and counts match the draft; the checklist and the item sheet match a
    built-in template; applying the same state twice gives the same digest; light and dark differ
  - an invalid draft keeps the last frame (panel); the debounce sends one apply for a burst of edits
  - no "Content Security Policy" line on the helper's stderr in normal use
  - every page symbol the driver uses is declared in the page (source and live)
  - with a TCP listener on 127.0.0.1: page-side fetch / XHR / WebSocket / sendBeacon / img / navigation / window.open
    all fail and the listener sees 0 connections - with the CSP, and also without it (interceptor + navigation lock)
  - the encoded page is under 1.5 MB; size / click / wheel commands; idle shutdown and restart
  - a killed helper makes the panel show its one line of text; BIRUNI_NO_PREVIEW=1 never starts it

Run:  engine\bin\python-qgis.bat tests\test_phone_preview.py
"""
import io
import json
import os
import re
import socket
import struct
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("BIRUNI_NO_PREVIEW", None)

from qgis.PyQt.QtGui import QImage  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])

from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_templates as ctpl  # noqa: E402
from biruni.field_photos import phone_preview as pp  # noqa: E402
from biruni.field_photos.server import clean_form  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def csp_lines(host):
    return [ln for ln in host.log if "Content Security Policy" in ln]


def decode(png):
    img = QImage()
    img.loadFromData(png, "PNG")
    return img


def apply(host, state, timeout=15):
    r = host.request({"cmd": "apply", "state": state}, timeout=timeout)
    return r


def digest_of(r):
    return ((r[0].get("meta") or {}).get("digest") or {}) if r and r[0].get("ev") == "frame" else {}


def ev(host, expr, timeout=8):
    r = host.request({"cmd": "eval", "js": expr, "timeout": timeout}, timeout=timeout + 3)
    return (r[0].get("meta") or {}).get("value") if r else None


def tree_labels(nodes, out=None):
    """Labels of the nodes a phone shows from the start: not below a repeated node that may have none."""
    out = [] if out is None else out
    for n in nodes:
        rep = n.get("repeat")
        out.append(n["label"])
        if rep and rep.get("min", 0) < 1:
            continue
        tree_labels(n.get("nodes") or [], out)
    return out


# ---- the page --------------------------------------------------------------------------------------------
html = pp.preview_html()
size = len(html.encode("utf-8"))
check(size < 1_500_000, f"the encoded preview page is under 1.5 MB ({size} bytes)")
check(pp.preview_html() is html, "preview_html() is built once and kept")
m = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)"', html)
policy = m.group(1) if m else ""
check(bool(policy) and "connect-src" not in policy and "img-src blob:" in policy and "default-src 'none'" in policy,
      "the CSP has no connect-src, img-src is blob: and the default is none")
check(not re.search(r"<link[^>]*rel=\"(?:manifest|icon|apple-touch-icon)\"", html)
      and not re.search(r"<img[^>]+src=", html),
      "the page has no manifest / icon links or image sources to fetch")
check("location.hash" in html and "#k=" not in html.split("<script>")[0],
      "there is no connection key (the page reads #k from its address, and the address has none)")
check(html.count("<script>") == 1 and html.count("<style>") == 1, "the page keeps one script and one style")

# ---- the driver's symbols exist in the page --------------------------------------------------------------
def declared(name):
    if re.search(rf"\bfunction\s+{re.escape(name)}\s*\(", html):
        return True
    return bool(re.search(rf"\b(?:let|var|const)\b[^\n]*?(?<![\w$.]){re.escape(name)}\s*(?:=|,|;)", html))


missing = [s for s in pp.PAGE_SYMBOLS if not declared(s)]
check(not missing, "every page symbol the driver uses is declared in the page source " + str(missing))
unused = [s for s in pp.PAGE_SYMBOLS if not re.search(rf"(?<![\w$.]){re.escape(s)}\b", pp.DRIVER_JS)]
check(not unused, "every name in PAGE_SYMBOLS is used by the driver " + str(unused))
driver_code = re.sub(r"/\*.*?\*/", "", pp.DRIVER_JS, flags=re.S)
js_keywords = {"if", "for", "while", "switch", "catch", "function", "return", "typeof", "new"}
builtins = {"String", "Array", "Number", "Boolean", "Date", "Object", "JSON", "Math", "CSSStyleSheet", "isFinite",
            "RegExp"}
local = set(re.findall(r"function\s+(\w+)", driver_code)) | set(re.findall(r"(?:const|let|var)\s+(\w+)\s*=", driver_code))
called = set(re.findall(r"(?<![\w$.])([A-Za-z_]\w*)\s*\(", driver_code)) - js_keywords - builtins - local
# arrow-function parameters and the like that are called by name
called -= set(re.findall(r"(\w+)\s*=>", driver_code))
extra = called - set(pp.PAGE_SYMBOLS) - {"brApply"}
check(not extra, "the driver calls nothing but its own helpers and the listed page functions " + str(sorted(extra)))

# ---- the frame protocol ----------------------------------------------------------------------------------
head = json.dumps({"ev": "frame", "id": 7, "w": 1, "h": 2, "meta": {"a": 1}}).encode()
raw = b"BPV1" + struct.pack(">I", len(head)) + head + struct.pack(">I", 3) + b"abc"
got = pp.read_frame(io.BytesIO(raw))
check(got[0]["id"] == 7 and got[1] == b"abc", "a BPV1 frame parses (header length, JSON, body length, body)")
try:
    pp.read_frame(io.BytesIO(b"XXXX" + raw[4:]))
    check(False, "a frame with a wrong magic is refused")
except ValueError:
    check(True, "a frame with a wrong magic is refused")

# ---- the helper ------------------------------------------------------------------------------------------
host = pp.PreviewHost(test=True)
t0 = time.monotonic()
ok = host.ensure()
check(ok and host.status() == "ready", f"the helper starts and reports ready ({time.monotonic() - t0:.1f} s)")
check(host.wait_event("hello", timeout=1) is not None, "the helper says hello before the page")
check(host.wait_event("ready", timeout=1) is not None, "the ready message is the page's, after the driver started")

draft = [{"label": "رقم العمود", "type": "text", "req": True},
         {"label": "الحالة", "type": "choice", "req": True, "choices": ["جيد", "يحتاج صيانة", "كسر"]},
         {"label": "Height (m)", "type": "number", "min": 0, "max": 40},
         {"label": "Safe to reach?", "type": "yesno"},
         {"label": "Problems", "type": "multi", "choices": ["Rust", "Leaning"]}]
form = clean_form(draft)
kinds = ["عمود", "كشاف", "مصباح"]
r = apply(host, {"lang": "ar", "mode": "form", "form": form, "kinds": kinds, "theme": "light"})
d = digest_of(r)
check(bool(r) and r[0]["ev"] == "frame" and r[0]["w"] == 390 and r[0]["h"] == 844, "an apply answers with a 390 x 844 frame")
img = decode(r[1]) if r else QImage()
check(not img.isNull() and img.width() == 390 and img.height() == 844 and r[1][:8] == b"\x89PNG\r\n\x1a\n",
      "the frame body is a real PNG")
check(not (r[0].get("meta") or {}).get("flat", True), "the first frame is not a flat picture")
check(d.get("dir") == "rtl" and d.get("lang") == "ar", "an Arabic draft gives dir=rtl")
check(d.get("labels") == [f["label"] for f in form], "the form labels match the draft " + str(d.get("labels")))
check(d.get("kinds") == kinds, "the photo kinds match the draft")
check((d.get("counts") or {}).get("fields") == len(form) and (d.get("counts") or {}).get("kinds") == len(kinds),
      "the form counts match the draft")
check(d.get("form") is True and d.get("cap") is False and d.get("intro") is False and d.get("started") is True,
      "form mode shows the form on the working screen")

r2 = apply(host, {"lang": "ar", "mode": "form", "form": form, "kinds": kinds, "theme": "light"})
d2 = digest_of(r2)
check(d2 == d, "applying the same state twice gives the same digest (idempotent)")

r_en = apply(host, {"lang": "en", "mode": "form", "form": form[:2], "kinds": [], "theme": "light"})
d_en = digest_of(r_en)
check(d_en.get("dir") == "ltr" and d_en.get("labels") == [f["label"] for f in form[:2]] and d_en["counts"]["kinds"] == 0,
      "English is ltr and a shorter draft shows fewer questions and no kinds")
r_intro = apply(host, {"lang": "en", "mode": "intro", "form": form, "kinds": kinds})
d_intro = digest_of(r_intro)
check(d_intro.get("intro") is True and d_intro.get("started") is False, "intro mode shows the welcome screen")

# light and dark
r_l = apply(host, {"lang": "en", "mode": "form", "form": form, "theme": "light"})
r_d = apply(host, {"lang": "en", "mode": "form", "form": form, "theme": "dark"})
px_l, px_d = decode(r_l[1]).pixelColor(4, 4).lightness(), decode(r_d[1]).pixelColor(4, 4).lightness()
check(px_l > 200 and px_d < 60, f"light and dark themes are forced (corner lightness {px_l} / {px_d})")

# the checklist and the item sheet
shop = cap.clean_schema(ctpl.template_by_id("shop"))
payload = cap.cap_payload([cap.new_job(shop, job_id="PREVIEW1")])
r = apply(host, {"lang": "en", "mode": "cap", "cap": payload})
d = digest_of(r)
check(d.get("cap") is True and d.get("form") is False, "cap mode shows the checklist and hides the old form")
check(d.get("labels") == [n["label"] for n in shop["nodes"]], "the checklist rows match the shop template " + str(d.get("labels")))
check(d["counts"]["rows"] == len(shop["nodes"]) and d["counts"]["ok"] + d["counts"]["no"] + d["counts"]["sk"] == len(shop["nodes"]),
      "the checklist counts match the template")
check(d.get("sheet") is None, "no item sheet until an item is asked for")

audit = cap.clean_schema(ctpl.template_by_id("asset_audit"))
payload_a = cap.cap_payload([cap.new_job(audit, job_id="PREVIEW1")])
r = apply(host, {"lang": "en", "mode": "cap", "cap": payload_a})
d = digest_of(r)
check(all(lbl in d.get("labels", []) for lbl in tree_labels(audit["nodes"][0]["nodes"])) and d["counts"]["rows"] >= 3,
      "a repeated node shows an instance with its child rows " + str(d.get("labels")))
r = apply(host, {"lang": "en", "mode": "cap", "cap": payload_a, "node": "assets"})
d = digest_of(r)
check(bool(d.get("sheet")) and d["sheet"]["labels"] == [q["label"] for q in audit["nodes"][0]["q"]],
      "the item sheet matches the questions of the node " + str((d.get("sheet") or {}).get("labels")))
r = apply(host, {"lang": "en", "mode": "cap", "cap": payload_a, "node": "tag_photo"})
check(bool(digest_of(r).get("sheet")) and "Asset tag label" in digest_of(r)["sheet"]["path"],
      "the item sheet of a child node names its path")
r = apply(host, {"lang": "en", "mode": "cap", "cap": payload_a})
check(digest_of(r).get("sheet") is None, "applying without a node closes the sheet")

building = cap.clean_schema(ctpl.template_by_id("building"))
payload_b = cap.cap_payload([cap.new_job(building, job_id="PREVIEW1")])
apts = next(n for n in building["nodes"] if n["id"] == "floors")["nodes"][0]
r = apply(host, {"lang": "ar", "mode": "cap", "cap": payload_b, "node": "apts"})
d = digest_of(r)
check(d.get("dir") == "rtl" and bool(d.get("sheet")) and len(d["sheet"]["labels"]) == len(apts["q"]),
      "the sheet of a repeated node with no instance yet (minimum 0) is still shown")
r = apply(host, {"lang": "en", "mode": "cap", "cap": payload, "node": "no_such_node"})
check(r and r[0]["ev"] == "frame" and any("not found" in w for w in digest_of(r).get("warn", [])),
      "an unknown node id is reported as a warning, not a failure")

# the page's state after switching back is clean
r = apply(host, {"lang": "en", "mode": "form", "form": form[:1]})
d = digest_of(r)
check(d.get("labels") == [form[0]["label"]] and d.get("cap") is False and d.get("sheet") is None,
      "going back from a checklist to a form leaves nothing of the checklist")

# size, click, wheel
r = host.request({"cmd": "size", "w": 320, "h": 640})
check(bool(r) and r[0]["ev"] == "frame" and (r[0]["w"], r[0]["h"]) == (320, 640), "the size command gives a frame of the new size")
host.request({"cmd": "size", "w": 390, "h": 844})
apply(host, {"lang": "en", "mode": "cap", "cap": payload})
box = ev(host, "(()=>{const b=document.querySelector('#capTree .cbtn');b.scrollIntoView({block:'center'});"
               "const r=b.getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]})()")
r = host.request({"cmd": "click", "x": box[0], "y": box[1]}) if box else None
check(bool(r) and bool(digest_of(r).get("sheet")), "a click on a checklist row opens its item sheet")
ev(host, "(()=>{capCloseSheet();window.scrollTo(0,0);return 1})()")
r = host.request({"cmd": "wheel", "x": 200, "y": 400, "dy": 300})
y = ev(host, "window.scrollY")
check(bool(r) and r[0]["ev"] == "frame" and isinstance(y, (int, float)) and y > 100, f"a wheel command scrolls the page (scrollY {y})")

# no CSP complaint in normal use
check(not csp_lines(host), "no 'Content Security Policy' line on the helper's stderr in normal use " + str(csp_lines(host)[:2]))

# the page symbols, live
live = ev(host, "[%s]" % ",".join(f"typeof {s}" for s in pp.PAGE_SYMBOLS))
check(isinstance(live, list) and len(live) == len(pp.PAGE_SYMBOLS) and "undefined" not in live,
      "every page symbol the driver uses exists in the running page " + str(live))
check(ev(host, "typeof brApply") == "function", "brApply is available to the preview driver")

# an error inside the page is reported, and the next apply still works
r = apply(host, {"lang": "en", "mode": "form", "form": [None]})
check(bool(r) and r[0]["ev"] == "error" and bool(r[0]["meta"].get("error")), "a draft the page cannot draw is an error, not a frame")
r = apply(host, {"lang": "en", "mode": "form", "form": form[:1]})
check(bool(r) and r[0]["ev"] == "frame", "the helper carries on after an error")

# ---- nothing leaves the page ----------------------------------------------------------------------------
class Listener:
    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.count = 0
        self.stop = False
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while not self.stop:
            try:
                c, _ = self.sock.accept()
                self.count += 1
                c.close()
            except (socket.timeout, OSError):
                pass

    def close(self):
        self.stop = True
        self.sock.close()


def attempts(h, port):
    u = f"http://127.0.0.1:{port}/x"
    w = f"ws://127.0.0.1:{port}/x"
    probes = {
        "fetch": f"fetch({json.dumps(u)}).then(()=>'OPEN',()=>'blocked')",
        "xhr": "new Promise(r=>{const x=new XMLHttpRequest();x.onload=()=>r('OPEN');x.onerror=()=>r('blocked');"
               f"try{{x.open('GET',{json.dumps(u)});x.send()}}catch(e){{r('blocked')}};setTimeout(()=>r('timeout'),3000)}})",
        "websocket": "new Promise(r=>{try{const s=new WebSocket(%s);s.onopen=()=>r('OPEN');s.onerror=()=>r('blocked');"
                     "s.onclose=()=>r('blocked')}catch(e){r('blocked')};setTimeout(()=>r('timeout'),3000)})" % json.dumps(w),
        "beacon": f"(()=>{{try{{navigator.sendBeacon({json.dumps(u)},'x')}}catch(e){{}};return 'sent'}})()",
        "image": "new Promise(r=>{const i=new Image();i.onload=()=>r('OPEN');i.onerror=()=>r('blocked');"
                 f"i.src={json.dumps(u)};setTimeout(()=>r('timeout'),3000)}})",
        "navigation": "(async()=>{const b=location.href;try{location.href=%s}catch(e){}"
                      "await new Promise(r=>setTimeout(r,1200));return location.href===b?'stayed':'MOVED'})()" % json.dumps(u),
        "window.open": f"(()=>{{const w=window.open({json.dumps(u)});return w?'OPEN':'blocked'}})()",
        "form": "(()=>{const f=document.createElement('form');f.action=%s;f.method='post';document.body.appendChild(f);"
                "try{f.submit()}catch(e){};return 'submitted'})()" % json.dumps(u),
        "iframe": "(()=>{const f=document.createElement('iframe');f.src=%s;document.body.appendChild(f);return 'added'})()" % json.dumps(u),
        "link": "(()=>{const a=document.createElement('a');a.href=%s;document.body.appendChild(a);a.click();return 'clicked'})()" % json.dumps(u),
    }
    return {k: ev(h, v, 6) for k, v in probes.items()}


ls = Listener()
res = attempts(host, ls.port)
pump(1.0)
bad = {k: v for k, v in res.items() if v in ("OPEN", "MOVED", "timeout", None)}
check(not bad, "with the CSP: fetch / XHR / WebSocket / img / navigation / window.open all fail " + str(res))
check(ls.count == 0, f"with the CSP: the local listener saw {ls.count} connections")
check(len(csp_lines(host)) > 0, "the CSP is the layer that refused them (its violations are logged)")
r = apply(host, {"lang": "en", "mode": "form", "form": form[:1]})
check(bool(r) and r[0]["ev"] == "frame" and digest_of(r).get("labels") == [form[0]["label"]],
      "the page still answers after the attempts (no navigation took it away)")
ls.close()

# the same attempts against a page with no CSP: the interceptor, the navigation lock and the dead resolver hold
nocsp = re.sub(r'<meta http-equiv="Content-Security-Policy"[^>]*>', "", html, count=1)
check("Content-Security-Policy" not in nocsp, "(test page without a CSP prepared)")
host2 = pp.PreviewHost(test=True, html=nocsp)
check(host2.ensure(), "a second helper starts with that page")
ls2 = Listener()
res2 = attempts(host2, ls2.port)
pump(1.0)
r = host2.request({"cmd": "size", "w": 390, "h": 844})
blocked = ((r[0].get("meta") or {}).get("blocked") if r else None) or 0
check(res2.get("navigation") == "stayed" and res2.get("window.open") == "blocked",
      "without the CSP: navigations are refused and no window opens " + str(res2))
check(ls2.count == 0, f"without the CSP: the local listener still saw {ls2.count} connections")
check(blocked > 0, f"without the CSP: the request interceptor refused {blocked} requests")
ls2.close()
host2.stop()
check(not host2.alive(), "stop() ends the helper")

# ---- the panel -------------------------------------------------------------------------------------------
panel_host = pp.PreviewHost(test=True)
panel = pp.PhonePreviewPanel(host=panel_host, lang="en")
check(panel_host.starts == 0, "building the panel starts nothing")
panel.resize(300, 640)
panel.show()
check(panel_host.starts == 1, "the helper starts when the panel is first shown")
check(panel.set_form(draft, kinds) and panel.wait_frame(15) and panel.frames >= 1, "the panel shows a frame for a form")
check(panel.digest and panel.digest.get("labels") == [f["label"] for f in form], "the panel keeps the digest of the frame")
check(panel.pic.pixmap() is not None and not panel.pic.pixmap().isNull(), "the picture is on the label")
n_frames = panel.frames
check(not panel.set_schema({"id": "x"}) and bool(panel.error), "an invalid schema is refused with a reason")
pump(0.5)
check(panel.frames == n_frames and not panel.pic.pixmap().isNull() and panel.state["mode"] == "form",
      "an invalid draft keeps the last frame and the last good state")
check(not panel.set_form("nope") and bool(panel.error), "a form that is not a list is refused too")
panel.state["form"] = [None]
panel._schedule()
check(panel.wait_frame(10) and panel.frames == n_frames and bool(panel.error),
      "a draft the page cannot draw keeps the last frame and shows the reason")
check(panel.line.isVisibleTo(panel) and "Cannot preview" in panel.line.text(), "the reason is shown as one line")
panel.state["form"] = form
check(panel.set_form(form, kinds) and panel.wait_frame(10) and not panel.error and not panel.line.isVisibleTo(panel),
      "a good draft clears the reason")

check(panel.set_schema(audit) and panel.wait_frame(10) and panel.digest["cap"] is True, "set_schema shows the checklist")
panel.show_item("assets")
check(panel.wait_frame(10) and bool(panel.digest.get("sheet")), "show_item opens the item sheet")
panel.show_item(None)
check(panel.wait_frame(10) and panel.digest.get("sheet") is None, "show_item(None) closes it")
panel.set_theme(True)
check(panel.wait_frame(10), "set_theme gives a new frame")
panel.set_brand(None, None)
check(panel.wait_frame(10), "set_brand(None, None) is a safe no-op")
panel.set_brand({"n": "Acme", "ac": "12A594"}, b"\x89PNG\r\n\x1a\nnot really")
check(panel.wait_frame(10) and not panel.fallback, "set_brand with a brand does no harm to a page that has no brand support")
panel.set_brand(None)
panel.set_lang("ar")
check(panel.wait_frame(10) and panel.digest.get("dir") == "rtl", "set_lang gives an Arabic frame")
panel.set_lang("en")
panel.set_theme(False)
check(panel.wait_frame(10), "back to English, light")

# the debounce: a burst of edits is one apply
seq0 = panel.seq
for i in range(6):
    panel.set_form([{"label": f"Question {i}", "type": "text"}], [])
    app.processEvents()
check(panel.wait_frame(10) and panel.seq - seq0 == 1 and panel.digest["labels"] == ["Question 5"],
      f"a burst of 6 edits is one apply of the last one (sent {panel.seq - seq0})")

# idle shutdown, then a transparent restart
panel_host.idle = 0.6
time.sleep(3.5)
check(not panel_host.alive() and panel_host.idle_stopped and panel_host.status() == "off",
      "the helper ends after the idle time")
panel.set_form([{"label": "After idle", "type": "text"}], [])
check(panel.wait_frame(15) and panel.digest["labels"] == ["After idle"] and panel_host.starts == 2,
      "the next edit starts it again and the picture comes")
panel_host.idle = 600

# a killed helper: one line of text instead
panel_host.proc.kill()
end = time.monotonic() + 8
while time.monotonic() < end and not panel.fallback:
    pump(0.1)
check(bool(panel.fallback) and panel.line.isVisibleTo(panel) and not panel.pic.isVisibleTo(panel),
      "a killed helper makes the panel show one line of text instead of the picture")
check(panel_host.status() == "failed" and "ended" in panel_host.error, "the host says why: " + panel_host.error)
check(panel.wait_frame(1) is False, "wait_frame reports that there is no preview")
panel.set_form([{"label": "Still fine", "type": "text"}], [])
pump(0.3)
check(panel.fallback and panel_host.starts == 2, "edits after the failure do not start it again")
panel.close()

# a helper that cannot start (no python for it) does not hang Biruni
slow = pp.PreviewHost(ready_timeout=0.001, html="<html></html>")
slow.start()
time.sleep(0.05)
check(slow.status() == "failed" and bool(slow.error), "a helper that is not ready in time is failed (8 s in real use)")
slow.stop()

# BIRUNI_NO_PREVIEW=1
os.environ["BIRUNI_NO_PREVIEW"] = "1"
off_host = pp.PreviewHost(test=True)
off = pp.PhonePreviewPanel(host=off_host)
off.show()
off.set_form(draft, kinds)
pump(0.5)
check(off_host.starts == 0 and bool(off.fallback) and off.line.isVisibleTo(off), "BIRUNI_NO_PREVIEW=1 never starts the helper")
check(off.wait_frame(0.5) is False, "and wait_frame says so")
off.close()
os.environ.pop("BIRUNI_NO_PREVIEW")

# the shared host is a single one
check(pp.shared_host() is pp.shared_host(), "one shared helper per session")

# ---- the sandbox warning (PC-F8)
check(host.sandboxed in (True, False) and pp.SANDBOX["sandboxed"] is host.sandboxed,
      f"the helper knows whether it runs in the browser sandbox ({host.sandboxed})")
saved_state = dict(pp.SANDBOX)
pp.SANDBOX.update(sandboxed=True, told=False)
check(pp.sandbox_warning() == "", "no warning when the sandbox is on")
pp.SANDBOX.update(sandboxed=False, told=False)
check("without the browser sandbox" in pp.sandbox_warning() and "Reinstall" in pp.sandbox_warning(),
      "the warning says the page runs without the sandbox and to reinstall")
logged = []
from qgis.core import QgsMessageLog as _ML  # noqa: E402

_real_log = _ML.logMessage
_ML.logMessage = staticmethod(lambda m, *a, **k: logged.append(m))
try:
    pp._tell_no_sandbox()
    pp._tell_no_sandbox()
finally:
    _ML.logMessage = _real_log
check(sum("without the browser sandbox" in m for m in logged) == 1, "the warning is given once, not at every start")
from biruni import support as _support  # noqa: E402

check(_support._preview_sandbox() == "OFF - reinstall Biruni", "the problem report says the sandbox is off")
pp.SANDBOX.update(sandboxed=True)
check(_support._preview_sandbox() == "on", "...and on when it is on")
pp.SANDBOX.update(sandboxed=None)
check(_support._preview_sandbox() == "not started", "...and not started before the helper runs")
pp.SANDBOX.update(saved_state)
bat = open(os.path.join(HERE, "..", "scripts", "build.ps1"), encoding="utf-8-sig").read()
check(bat.count("patch_engine.py") >= 1 and "Patch-Engine (Join-Path $Root \"engine\")" in bat
      and bat.index("Patch-Engine (Join-Path $Root \"engine\")") < bat.index("Build-Launcher $exe")
      and bat.index('Patch-Engine (Join-Path $Stage "engine")') < bat.index("Build-Launcher (Join-Path $Stage"),
      "build.ps1 still runs patch_engine.py (the sandbox's libraries) for the dev build and the release")

# clean up
host.stop()
panel_host.stop()
check(not host.alive(), "the helper ends when told to")

print()
print(f"{len(failures)} failed" if failures else "ALL PASSED")
sys.exit(1 if failures else 0)
