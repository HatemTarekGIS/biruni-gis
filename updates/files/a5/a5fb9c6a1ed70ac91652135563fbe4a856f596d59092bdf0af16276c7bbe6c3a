"""The hidden renderer of the live phone preview, in its own process (see phone_preview.py).

It loads the phone page (given by Biruni, with a strict CSP and no connection key) in an invisible 390 x 844
Chromium page and answers commands with PNG pictures of it. The page can reach nothing: an off-the-record profile,
a request interceptor that refuses everything except data: and blob:, a page that refuses every navigation after
its first load, and every permission denied. Biruni ends this process when the preview is idle or Biruni ends.

Run by Biruni only:  python.exe -I phone_preview_host.py

Commands, one JSON object per line on stdin (each with an "id" that comes back with the answer):
  {"cmd":"load","html":..,"base":..,"driver":..}   the page once, then the driver script that defines __pv
  {"cmd":"apply","state":{..}}                      __pv.apply(state), then a picture (a newer apply replaces an older one)
  {"cmd":"size","w":390,"h":844}                    the size of the phone; then a picture
  {"cmd":"click","x":..,"y":..}  {"cmd":"wheel","x":..,"y":..,"dy":..}   a tap / a scroll at a point; then a picture
  {"cmd":"eval","js":..}                            only with BIRUNI_PREVIEW_TEST=1 (the tests)
  {"cmd":"quit"}

Answers on stdout, binary frames:  b"BPV1" + 4-byte header length + JSON {ev,id,w,h,meta} + 4-byte body length + body
(big-endian lengths). ev is hello | ready | frame | error | skip | eval. A frame's body is the PNG. Logs go to stderr.
"""
import json
import os
import struct
import sys
import threading
import time

if sys.platform == "win32":
    import msvcrt

    msvcrt.setmode(0, os.O_BINARY)
    _fd = os.dup(1)  # the frame channel; not inherited by Chromium's own processes
    msvcrt.setmode(_fd, os.O_BINARY)
else:
    _fd = os.dup(1)
OUT = os.fdopen(_fd, "wb")
os.dup2(2, 1)  # anything that prints to stdout from here on lands in the log, never in the frames
IN = sys.stdin.buffer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import (QBuffer, QCoreApplication, QIODevice, QObject, Qt, QTimer, QUrl,  # noqa: E402
                          pyqtSignal)

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
from PyQt6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineSettings,  # noqa: E402
                                   QWebEngineUrlRequestInterceptor)
from PyQt6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

# the one request the phone page makes by itself at start-up with no connection (probeSkew); the CSP refuses it
BOOT_NOISE = "preview.invalid/p/sw.js"
TEST_MODE = os.environ.get("BIRUNI_PREVIEW_TEST") == "1"
OUT_LOCK = threading.Lock()


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def send(ev, rid=None, w=0, h=0, meta=None, body=b""):
    head = json.dumps({"ev": ev, "id": rid, "w": w, "h": h, "meta": meta or {}},
                      ensure_ascii=True, separators=(",", ":")).encode("ascii")
    with OUT_LOCK:
        try:
            OUT.write(b"BPV1" + struct.pack(">I", len(head)) + head + struct.pack(">I", len(body)) + body)
            OUT.flush()
        except OSError:
            os._exit(0)  # Biruni is gone


class Blocker(QWebEngineUrlRequestInterceptor):
    """Nothing leaves this page: only data: and blob: are served."""

    def __init__(self):
        super().__init__()
        self.blocked = 0

    def interceptRequest(self, info):  # noqa: N802
        scheme = info.requestUrl().scheme().lower()
        if scheme not in ("data", "blob"):
            self.blocked += 1
            info.block(True)
            log("blocked request:", scheme + "://" + info.requestUrl().host())


class Page(QWebEnginePage):
    locked = False

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):  # noqa: N802
        if self.locked:
            log("blocked navigation:", url.scheme() + "://" + url.host())
            return False
        return True

    def createWindow(self, _kind):  # noqa: N802
        return None

    def chooseFiles(self, _mode, _old, _types):  # noqa: N802
        return []

    def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802
        if BOOT_NOISE in message:
            return   # the page's own clock probe at start-up (fetch of sw.js): refused on purpose, nothing to report
        log(f"js: {message} ({line})")

    def javaScriptAlert(self, _url, _msg):  # noqa: N802
        pass

    def javaScriptConfirm(self, _url, _msg):  # noqa: N802
        return False

    def javaScriptPrompt(self, _url, _msg, _default):  # noqa: N802
        return False, ""


def flat(img):
    """True when the picture is one colour (a page that has not painted yet)."""
    w, h = img.width(), img.height()
    if w < 2 or h < 2:
        return True
    first = img.pixel(0, 0)
    for iy in range(1, 24):
        for ix in range(1, 24):
            if img.pixel(ix * (w - 1) // 24, iy * (h - 1) // 24) != first:
                return False
    return True


class Host(QObject):
    got = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.queue, self.busy = [], False
        self.profile = QWebEngineProfile(self)  # no name: off the record, nothing on disk
        self.blocker = Blocker()
        self.profile.setUrlRequestInterceptor(self.blocker)
        for fn in ("setSpellCheckEnabled",):
            try:
                getattr(self.profile, fn)(False)
            except Exception:  # noqa: BLE001
                pass
        self.view = QWebEngineView()
        self.view.setFixedSize(390, 844)
        self.page = Page(self.profile, self.view)
        self.view.setPage(self.page)
        self.view.setZoomFactor(1.0)
        S, A = QWebEngineSettings, QWebEngineSettings.WebAttribute
        for name, on in (("WebGLEnabled", False), ("JavascriptCanOpenWindows", False),
                         ("LocalContentCanAccessRemoteUrls", False),
                         ("LocalContentCanAccessFileUrls", False), ("PluginsEnabled", False),
                         ("ErrorPageEnabled", False), ("DnsPrefetchEnabled", False),
                         ("HyperlinkAuditingEnabled", False), ("ScrollAnimatorEnabled", False),
                         ("WebRTCPublicInterfacesOnly", True), ("AllowRunningInsecureContent", False),
                         ("JavascriptCanAccessClipboard", False), ("FullScreenSupportEnabled", False)):
            attr = getattr(A, name, None)
            if attr is not None:
                self.page.settings().setAttribute(attr, on)
        del S
        # every permission (location, camera, notifications ...) is refused, as are certificates and full screen
        if hasattr(self.page, "permissionRequested"):
            self.page.permissionRequested.connect(lambda perm: perm.deny())
        if hasattr(self.page, "featurePermissionRequested"):
            self.page.featurePermissionRequested.connect(
                lambda url, feat: self.page.setFeaturePermission(
                    url, feat, QWebEnginePage.PermissionPolicy.PermissionDeniedByUser))
        self.page.certificateError.connect(lambda err: err.rejectCertificate())
        self.page.fullScreenRequested.connect(lambda req: req.reject())
        self.page.registerProtocolHandlerRequested.connect(lambda req: req.reject())
        self.page.renderProcessTerminated.connect(self.on_dead)
        self.page.loadFinished.connect(self.on_loaded)
        self.view.show()
        self.got.connect(self.on_cmd)
        self.load_id = None
        self.driver = ""

    # ---- the command queue ------------------------------------------------------------------------------
    def on_cmd(self, c):
        if not isinstance(c, dict):
            return
        if c.get("cmd") == "quit":
            send("hello", c.get("id"), meta={"bye": 1})
            QTimer.singleShot(0, lambda: os._exit(0))
            return
        self.queue.append(c)
        self.pump()

    def pump(self):
        if self.busy or not self.queue:
            return
        c = self.queue.pop(0)
        if c.get("cmd") == "apply":
            while self.queue and self.queue[0].get("cmd") == "apply":  # only the newest draft matters
                send("skip", c.get("id"))
                c = self.queue.pop(0)
        self.busy = True
        fn = getattr(self, "do_" + str(c.get("cmd")), None)
        try:
            if fn is None or (c["cmd"] == "eval" and not TEST_MODE):
                raise ValueError("unknown command")
            fn(c)
        except Exception as e:  # noqa: BLE001 - one bad command must not end the preview
            send("error", c.get("id"), meta={"error": f"{type(e).__name__}: {e}"[:300]})
            self.finish()

    def finish(self):
        self.busy = False
        QTimer.singleShot(0, self.pump)

    # ---- helpers ----------------------------------------------------------------------------------------
    def run_js(self, src, cb):
        self.page.runJavaScript(src, cb)

    def wait_raf(self, then):
        """Two animation frames have run: the page has painted what it was told to."""
        end = time.monotonic() + 1.5
        self.run_js("window.__raf=0;requestAnimationFrame(()=>requestAnimationFrame(()=>{window.__raf=1}));0",
                    lambda _v: poll())

        def poll():
            def got(v):
                if v == 1 or time.monotonic() > end:
                    QTimer.singleShot(30, then)
                else:
                    QTimer.singleShot(25, poll)
            # painted twice, and no finite animation or transition (the sheet fades in) still running
            self.run_js("(window.__raf===1&&document.getAnimations().every(a=>a.playState!=='running'||!a.effect"
                        "||!isFinite(a.effect.getComputedTiming().iterations)))?1:0", got)

    def digest(self, then):
        def got(v):
            try:
                then(json.loads(v) if isinstance(v, str) else None)
            except ValueError:
                then(None)
        self.run_js("(()=>{try{return JSON.stringify(window.__pv?window.__pv.digest():null)}catch(e){return null}})()",
                    got)

    def marked(self, then):
        """The picture of what the page shows now. The view hands out its last composed frame, which on a busy computer
        is an older one: so the page paints a small corner mark in a new colour, and the frame that has it is taken."""
        self.mark = (getattr(self, "mark", 0) + 1) % 200
        want = (20 + self.mark, 255 - self.mark, (self.mark * 37) % 256)
        end = time.monotonic() + 1.5

        def look():
            img = self.view.grab().toImage()
            c = img.pixelColor(1, 1)
            seen = all(abs(x - y) <= 2 for x, y in zip((c.red(), c.green(), c.blue()), want))
            if not seen and time.monotonic() < end:
                QTimer.singleShot(25, look)
                return
            if seen:   # the mark itself is not part of the picture
                for y in range(5):
                    near = img.pixelColor(6, y)
                    for x in range(5):
                        img.setPixelColor(x, y, near)
            self.run_js("{const m=document.getElementById('__pvm');if(m)m.remove()}0", lambda _v: then(img))

        self.run_js("{let m=document.getElementById('__pvm');if(!m){m=document.createElement('i');m.id='__pvm';"
                    "document.documentElement.appendChild(m)}const s=m.style;s.position='fixed';s.left='0';s.top='0';"
                    "s.width='4px';s.height='4px';s.zIndex='2147483647';s.pointerEvents='none';"
                    "s.background='rgb(%d,%d,%d)'}0" % want, lambda _v: look())

    def snap(self, rid, meta, tries=0):
        def painted():
            self.marked(lambda img: ready(img))

        def ready(img):
            if flat(img) and tries < 1:
                QTimer.singleShot(250, lambda: self.snap(rid, meta, tries + 1))
                return
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            img.save(buf, "PNG")
            m = dict(meta, flat=flat(img), blocked=self.blocker.blocked)
            send("frame", rid, img.width(), img.height(), m, bytes(buf.data()))
            self.finish()
        self.wait_raf(painted)

    # ---- commands ---------------------------------------------------------------------------------------
    def do_load(self, c):
        self.page.locked = False
        self.load_id = c.get("id")
        self.driver = str(c.get("driver") or "")
        self.page.setHtml(str(c["html"]), QUrl(str(c.get("base") or "https://preview.invalid/p/")))

    def on_loaded(self, ok):
        self.page.locked = True  # from now on the page may not go anywhere
        if self.load_id is None:
            return
        rid, self.load_id = self.load_id, None
        if not ok:
            send("error", rid, meta={"error": "the page did not load"})
            self.finish()
            return

        def after(v):
            if v == "ok":
                send("ready", rid, 390, 844, {"blocked": self.blocker.blocked})
            else:
                send("error", rid, meta={"error": "the driver did not start"})
            self.finish()
        self.run_js(self.driver + "\n;typeof window.__pv==='object'&&typeof window.__pv.apply==='function'?'ok':'no'", after)

    def do_apply(self, c):
        rid = c.get("id")
        src = "(()=>{try{return JSON.stringify(window.__pv.apply(%s))}catch(e){return JSON.stringify({ok:false,error:String(e)})}})()" % \
            json.dumps(c.get("state") or {}, ensure_ascii=True)

        def got(v):
            try:
                d = json.loads(v) if isinstance(v, str) else None
            except ValueError:
                d = None
            if not isinstance(d, dict) or d.get("ok") is False:
                err = (d or {}).get("error") if isinstance(d, dict) else "no answer from the page"
                send("error", rid, meta={"error": str(err)[:300]})
                self.finish()
                return
            self.snap(rid, {"digest": d})
        self.run_js(src, got)

    def do_size(self, c):
        w = max(200, min(1200, int(c.get("w") or 390)))
        h = max(300, min(2400, int(c.get("h") or 844)))
        self.view.setFixedSize(w, h)
        self.digest(lambda d: self.snap(c.get("id"), {"digest": d}))

    def do_click(self, c):
        x, y = float(c.get("x") or 0), float(c.get("y") or 0)
        src = ("(()=>{const e=document.elementFromPoint(%r,%r);if(!e)return 0;"
               "const t=e.closest('button,a,input,select,textarea,label,summary')||e;"
               "try{if(t.focus)t.focus()}catch(_){}t.click();return 1})()") % (x, y)
        self.run_js(src, lambda _v: self.wait_raf(lambda: self.digest(
            lambda d: self.snap(c.get("id"), {"digest": d}))))

    def do_wheel(self, c):
        x, y, dy = float(c.get("x") or 0), float(c.get("y") or 0), float(c.get("dy") or 0)
        src = ("(()=>{let e=document.elementFromPoint(%r,%r);"
               "while(e&&e!==document.body&&e!==document.documentElement){const o=getComputedStyle(e).overflowY;"
               "if((o==='auto'||o==='scroll')&&e.scrollHeight>e.clientHeight){e.scrollBy(0,%r);return 1}e=e.parentElement}"
               "window.scrollBy(0,%r);return 2})()") % (x, y, dy, dy)
        self.run_js(src, lambda _v: self.wait_raf(lambda: self.digest(
            lambda d: self.snap(c.get("id"), {"digest": d}))))

    def do_eval(self, c):
        """Tests only: an expression (it may be async) and its JSON value."""
        rid = c.get("id")
        self.run_js("window.__r=undefined;(async()=>{try{window.__r=JSON.stringify(await (%s))}"
                    "catch(e){window.__r=JSON.stringify('error '+e)}})();0" % c["js"], lambda _v: poll())
        end = time.monotonic() + float(c.get("timeout") or 8)

        def poll():
            def got(v):
                if isinstance(v, str) or time.monotonic() > end:
                    send("eval", rid, meta={"value": json.loads(v) if isinstance(v, str) else "timeout"})
                    self.finish()
                else:
                    QTimer.singleShot(40, poll)
            self.run_js("window.__r", got)

    def on_dead(self, *_a):
        log("the page's renderer process ended")
        send("error", None, meta={"error": "the page's renderer ended", "fatal": 1})
        QTimer.singleShot(100, lambda: os._exit(3))


def read_commands(host):
    for raw in iter(IN.readline, b""):
        try:
            host.got.emit(json.loads(raw.decode("utf-8")))
        except ValueError:
            log("bad command line")
    host.got.emit({"cmd": "quit"})  # Biruni closed the pipe


def main():
    app = QApplication(sys.argv[:1])
    host = Host()
    threading.Thread(target=read_commands, args=(host,), daemon=True).start()
    send("hello", meta={"pid": os.getpid(), "test": TEST_MODE})
    code = app.exec()
    OUT.flush()
    os._exit(code)


if __name__ == "__main__":
    main()
