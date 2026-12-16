"""The computer's Google sign-in page in a real browser: it asks for the right thing, sends the answer to this PC only,
says what went wrong, and works in every language.

Run:  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen engine/bin/python-qgis.bat tests/test_pubmap_signin.py
Pictures: set BIRUNI_SHOTS=<folder>"""
import http.server
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
failed = []


def check(ok, what):
    print("PASS" if ok else "FAIL", what)
    if not ok:
        failed.append(what)


FAKE_GSI = b"""window.asked=[];window.google={accounts:{oauth2:{
 hasGrantedAllScopes:(r,s)=>(r.scope||'').split(' ').includes(s),
 initTokenClient:c=>({requestAccessToken:o=>{asked.push([c.client_id,c.scope,o]);const m=window.mode||'ok';
  setTimeout(()=>{if(m==='closed')c.error_callback({type:'popup_closed'});
   else if(m==='blocked')c.error_callback({type:'popup_failed_to_open'});
   else if(m==='deny')c.callback({error:'access_denied'});
   else c.callback({access_token:'ya29.good-token_1',expires_in:3599,scope:m==='noscope'?'openid':c.scope})},30)}})}}};"""


class Site(http.server.BaseHTTPRequestHandler):
    html = b""

    def do_GET(self):
        data = FAKE_GSI if self.path == "/gsi/client" else self.html
        self.send_response(200)
        self.send_header("Content-Type", "text/javascript" if data is FAKE_GSI else "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_a):
        pass


site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
threading.Thread(target=site.serve_forever, daemon=True).start()
ROOT = f"http://127.0.0.1:{site.server_port}"
os.environ["BIRUNI_PUBMAP_GSI"] = ROOT + "/gsi/client"
os.environ["BIRUNI_PUBMAP_SIGNIN"] = ROOT + "/desktop/"
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")

from PyQt6.QtCore import QEventLoop, QTimer, QUrl  # noqa: E402
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings  # noqa: E402
from PyQt6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
from biruni.pubmap import gdrive, signin_page  # noqa: E402

Site.html = signin_page.page().encode()
logs = []


class Page(QWebEnginePage):
    def javaScriptConsoleMessage(self, _level, message, _line, _source):  # noqa: N802
        logs.append(message)


view = QWebEngineView()
pg = Page(view)
view.setPage(pg)
pg.settings().setAttribute(QWebEngineSettings.WebAttribute.ShowScrollBars, False)
view.resize(900, 620)
view.show()


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def js(code):
    box = []
    pg.runJavaScript(code, box.append)
    end = time.time() + 10
    while not box and time.time() < end:
        spin(20)
    return box[0] if box else None


def sign_in(mode="ok", lang="ar", url=None):
    """Open the page and press its button. -> (the answer that arrived on this PC, or the error's code; the page's words)"""
    s = gdrive.SignIn("", lang)
    got = []

    def run():
        try:
            got.append(s.wait(lambda: False, 8 if mode in ("ok", "deny", "noscope") else 2))
        except gdrive.DriveError as e:
            got.append(e.code)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    pg.setUrl(QUrl("about:blank"))
    spin(100)
    pg.setUrl(QUrl(url or s.url))
    for _ in range(100):
        spin(40)
        if js("!!document.getElementById('go')&&!document.getElementById('go').disabled"):
            break
    href = js("location.href")
    js(f"window.mode='{mode}';document.getElementById('go').click()")
    spin(500)
    words = js("(document.getElementById('m')||{}).textContent") or ""
    asked = js("window.asked") or []
    while t.is_alive():
        spin(40)
    return got[0], words, href, asked


TX = signin_page.texts()
en = TX["en"]
check(len(TX) == 7 and all(set(t) == set(en) and all(t.values()) for t in TX.values())
      and all(t[k] != en[k] for c, t in TX.items() if c != "en" for k in en), "every text in seven languages")

r, _w, href, _a = sign_in()
check(isinstance(r, dict) and r["access"] == "ya29.good-token_1" and 3000 < r["until"] - time.time() < 3600,
      f"the permission arrives in Biruni ({r if not isinstance(r, dict) else 'ok'})")
check(href == ROOT + "/desktop/", "nothing of the sign-in stays in the page's address")
check("/?" not in (js("location.href") or ""), "the permission is never part of an address")
check(sign_in("deny")[0] == "denied", "refused at Google: Biruni is told")
check(sign_in("noscope")[0] == "scope", "the box was not ticked: Biruni is told")
r, w, _h, a = sign_in("closed", "en")
check(r == "cancelled" and w == en["closed"], "Google's window closed: the page says so and waits")
check(a == [[signin_page.CLIENT_ID, signin_page.SCOPE, {"prompt": ""}]], "only Biruni's own files are asked for")
check(sign_in("blocked", "fr")[1] == TX["fr"]["blocked"], "a blocked window: says what to allow, in the reader's language")
for bad in ("", "#port=80&state=" + "a" * 32, "#port=50000&state=xyz", "#port=50000.5&state=" + "a" * 32):
    pg.setUrl(QUrl("about:blank"))
    spin(80)
    pg.setUrl(QUrl(ROOT + "/desktop/" + bad))
    spin(500)
    check(js("document.getElementById('go').hidden&&document.getElementById('w').textContent") == en["alone"],
          f"opened without Biruni: no button ({bad[:24] or 'plain'})")
check(not logs, f"nothing blocked by the page's policy ({logs[:2]})")

SHOTS = os.environ.get("BIRUNI_SHOTS")
if SHOTS:
    for lang in ("ar", "en"):
        s = gdrive.SignIn("", lang)
        pg.setUrl(QUrl("about:blank"))
        spin(80)
        pg.setUrl(QUrl(s.url))
        spin(900)
        view.grab().save(os.path.join(SHOTS, f"signin_{lang}.png"))
        s.server.server_close()

print("ALL PASS" if not failed else f"{len(failed)} FAILED")
sys.stdout.flush()
os._exit(bool(failed))
