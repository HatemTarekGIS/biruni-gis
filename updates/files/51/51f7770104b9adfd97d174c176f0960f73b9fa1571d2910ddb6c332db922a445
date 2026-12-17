"""The hidden receiver of the Biruni bridge, in its own process (see bridge.py).

It loads the receiver page from this PC's photo server (https://127.0.0.1, its own
certificate) in an invisible Chromium page and keeps it running; if the page's renderer
dies it loads it again. Biruni ends this process when the photos stop or Biruni ends.

Run by Biruni only:  python.exe -I bridge_host.py   (address in BIRUNI_BRIDGE_URL)
"""
import os
import sys

from PyQt6.QtCore import QCoreApplication, Qt, QTimer, QUrl

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings  # noqa: E402
from PyQt6.QtGui import QGuiApplication  # noqa: E402

URL = QUrl(os.environ.get("BIRUNI_BRIDGE_URL", ""))
if URL.host() != "127.0.0.1":
    sys.exit(2)  # only ever this PC's own photo server

app = QGuiApplication(sys.argv[:1])
profile = QWebEngineProfile()  # nothing kept on disk


ORIGIN = ("https", "127.0.0.1", URL.port())


class Page(QWebEnginePage):
    def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802
        print(f"js: {message} ({line})", file=sys.stderr, flush=True)

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):  # noqa: N802
        # this page only ever lives on this PC's own server; a link, a redirect or a script that leads elsewhere ends here
        if (url.scheme().lower(), url.host(), url.port()) == ORIGIN:
            return True
        print(f"blocked navigation: {url.scheme()}://{url.host()}", file=sys.stderr, flush=True)
        return False

    def createWindow(self, _kind):  # noqa: N802
        return None

    def chooseFiles(self, _mode, _old, _types):  # noqa: N802
        return []


page = Page(profile)
# Nothing a page of this PC's server needs beyond scripts and its own requests: no WebGL, no plug-ins, no pop-up windows,
# no clipboard, no full screen, no file or insecure content. (getattr: a setting this Qt does not have is skipped.)
for _name in ("WebGLEnabled", "Accelerated2dCanvasEnabled", "PluginsEnabled", "JavascriptCanOpenWindows",
              "JavascriptCanAccessClipboard", "LocalContentCanAccessRemoteUrls", "LocalContentCanAccessFileUrls",
              "AllowRunningInsecureContent", "FullScreenSupportEnabled"):
    _attr = getattr(QWebEngineSettings.WebAttribute, _name, None)
    if _attr is not None:
        page.settings().setAttribute(_attr, False)
# every permission (location, camera, notifications ...) is refused, as are full screen and protocol handlers
if hasattr(page, "permissionRequested"):
    page.permissionRequested.connect(lambda perm: perm.deny())
if hasattr(page, "featurePermissionRequested"):
    page.featurePermissionRequested.connect(
        lambda url, feat: page.setFeaturePermission(url, feat, QWebEnginePage.PermissionPolicy.PermissionDeniedByUser))
page.fullScreenRequested.connect(lambda req: req.reject())
page.registerProtocolHandlerRequested.connect(lambda req: req.reject())


def accept(err):
    # the photo server's own certificate - and only on this PC
    if err.url().host() == "127.0.0.1" and err.url().port() == URL.port():
        err.acceptCertificate()
    else:
        err.rejectCertificate()


page.certificateError.connect(accept)
page.renderProcessTerminated.connect(lambda *_a: QTimer.singleShot(2000, lambda: page.load(URL)))
page.loadFinished.connect(lambda ok: ok or QTimer.singleShot(5000, lambda: page.load(URL)))
page.load(URL)
sys.exit(app.exec())
