r"""Receiving photos goes on by itself: after the project is opened again, and after the hidden receiver died.

Run:  engine\bin\python-qgis.bat tests\test_receive_resume.py
"""
import http.client
import json
import os
import shutil
import ssl
import sys
import tempfile
import time
import urllib.parse

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["BIRUNI_BRIDGE_RELAYS"] = "ws://127.0.0.1:9"
os.environ["BIRUNI_BRIDGE_NTFY"] = "https://127.0.0.1:9/"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication, QgsProject, QgsSettings  # noqa: E402

SETTINGS_DIR = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = SETTINGS_DIR
app = QgsApplication([], True)
app.initQgis()
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow  # noqa: E402

from biruni.field_photos import dock as fd, server as _fs  # noqa: E402
import socket as _sock  # noqa: E402

with _sock.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    _fs.PHOTO_PORT = PHOTO_PORT = _s.getsockname()[1]

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


class Bar:
    """The message bar: notices are kept so the test can read them."""
    notices = []

    def pushWarning(self, *a):
        Bar.notices.append(a[-1] if a else "")

    def pushSuccess(self, title, text):
        Bar.notices.append(text)

    def createMessage(self, title, text):
        from qgis.PyQt.QtWidgets import QHBoxLayout, QWidget

        w = QWidget()
        QHBoxLayout(w)
        w.text = text
        return w

    def pushWidget(self, item, level, duration=0):
        Bar.notices.append(item.text)


class Iface:
    def __init__(self):
        self.mw = QMainWindow()
        self.canvas = QgsMapCanvas(self.mw)
        self.mw.setCentralWidget(self.canvas)

    def mainWindow(self):
        return self.mw

    def mapCanvas(self):
        return self.canvas

    def messageBar(self):
        return Bar()


class Theme:
    def tokens(self):
        return {k: "#888888" for k in ("text", "text_dim", "accent", "panel", "border", "accent_text",
                                       "accent_hover", "mid", "icon")}


class Activity:
    def __init__(self):
        self.logged = []

    def log(self, *a):
        self.logged.append(a)


class Plugin:
    def __init__(self):
        self.iface = Iface()
        self.theme = Theme()
        self.activity = Activity()
        self.toolbox = None


from biruni.field_photos import bridge, resume  # noqa: E402

work = tempfile.mkdtemp()


def wait(cond, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


class Host:
    """Stands in for the hidden receiver process."""
    made = []

    def __init__(self, url):
        import queue

        self.url, self.events, self.log, self.alive, self.sandboxed = url, queue.Queue(), [], True, True
        Host.made.append(self)

    def running(self):
        return self.alive

    def stop(self):
        self.alive = False

    def die(self):
        self.alive = False
        self.events.put(("ended", 3))


bridge.BridgeHost = Host
bridge.TUNNEL = ""
resume.DELAY_MS = 50
fd.FieldPhotosDock.BRIDGE_WAIT_MS = 20
proj = QgsProject.instance()


def saved(name):
    proj.clear()
    p = os.path.join(work, name)
    proj.write(p)
    return p


a, b = saved("a.qgz"), saved("b.qgz")
proj.read(a)
s = QgsSettings()
s.setValue(fd.KEY + "folder", os.path.join(work, "photos"))
s.setValue(fd.KEY + "mode", "bridge")
plugin = Plugin()
check(not resume.after_open(plugin) and not resume.wanted(), "nothing starts in a project where it was never on")
d = fd.open_dock(plugin)
d.toggle()
check(d.server is not None and resume.wanted(), f"Start is remembered for this project ({d.status.text() if hasattr(d, 'status') else ''})")

# the hidden receiver dies: started again by itself, with the same address and code
n, url = len(Host.made), d.bridge.url
qr = d._qr_url
d.bridge.die()
check(wait(lambda: len(Host.made) == n + 1 and d.bridge.running(), 10) and d.bridge.url == url and d._qr_url == qr and qr,
      "a receiver that died is started again, the QR code stays")
for _ in range(d.BRIDGE_TRIES + 2):
    if d.bridge.running():
        k = len(Host.made)
        d.bridge.die()
        wait(lambda: len(Host.made) > k, 12 if len(d._bridge_falls) < d.BRIDGE_TRIES else 2)
check(len(d._bridge_falls) == d.BRIDGE_TRIES + 1 and not d._qr_url, "one that dies again and again is reported, not started for ever")

# the program closes: nothing is forgotten; it opens again on the same project
fd.close_dock(plugin)
check(resume.wanted(), "closing Biruni is not a Stop")
proj.read(b)
check(not resume.after_open(plugin), "another project does not start it")
proj.read(a)
Bar.notices.clear()
check(resume.after_open(plugin), "the project is opened again")
check(wait(lambda: fd._DOCK.get(id(plugin)) is not None and fd._DOCK[id(plugin)].server is not None, 20)
      and any("started again" in str(x) for x in Bar.notices), f"and it receives again, and says so ({Bar.notices})")
d = fd._DOCK[id(plugin)]
check(not fd.resume_receiving(plugin), "already receiving: not started twice")

# the user's own Stop is kept
d.toggle()
check(d.server is None and not resume.wanted() and not resume.after_open(plugin), "after Stop it stays off")
# left for another project before the delay ended
d.toggle()
fd.close_dock(plugin)
resume.after_open(plugin)
proj.read(b)
wait(lambda: False, 0.4)
check(id(plugin) not in fd._DOCK, "a project left at once starts nothing")
proj.clear()
resume.remember(True)
check(not resume.wanted(), "an unsaved project is not remembered")
s.setValue(resume.KEY, "not json")
proj.read(a)
check(not resume.wanted(), "a damaged setting is just empty")

shutil.rmtree(work, ignore_errors=True)
print("\nALL PASS" if not failures else f"\n{len(failures)} FAILED: " + "; ".join(failures), flush=True)
os._exit(1 if failures else 0)
