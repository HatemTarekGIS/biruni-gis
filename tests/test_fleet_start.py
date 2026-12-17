r"""One press starts vehicle tracking: the connection, the signed vehicle flag and the code for the drivers.

With the real field photos panel and the real policy; only the hidden receiver process is a stand-in.
Run:  engine\bin\python-qgis.bat tests\test_fleet_start.py [folder for pictures]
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


from biruni import i18n  # noqa: E402
from biruni.field_photos import policy  # noqa: E402
from biruni.fleet import dock as fl, start  # noqa: E402
from biruni.theme import ThemeManager  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtGui import QFont  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else None
Bar.pushInfo = lambda self, title, text: Bar.notices.append(text)
bridge.BridgeHost = Host
bridge.TUNNEL = ""
app.setFont(QFont("Segoe UI", 9))
i18n.init("ar")
app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
proj = QgsProject.instance()
p = os.path.join(work, "cars.qgz")
proj.write(p)
proj.read(p)
s = QgsSettings()
s.setValue(fd.KEY + "folder", os.path.join(work, "photos"))
s.setValue(fd.KEY + "mode", "local")        # what a new installation has
plugin = Plugin()
plugin.theme = ThemeManager(plugin.iface.mw)
plugin.theme.set_mode("light")
plugin.mw = plugin.iface.mw
plugin.mw.resize(1300, 900)
plugin.mw.show()
d = fl.open_dock(plugin)
asked, qr = [], []
d._ask = lambda text: asked.append(text) or answer[0]
answer = [True]
d.show_qr = lambda: qr.append(1)


def shot(name):
    if shots:
        d.setFloating(True)
        d.resize(520, 620)
        for mode in ("light", "dark"):
            plugin.theme.set_mode(mode)
            d.refresh_theme()
            wait(lambda: False, 0.3)
            d.grab().save(os.path.join(shots, f"start_{name}_{mode}.png"))


wait(lambda: False, 0.2)
check(d.start_btn.isVisible() and not d.qr_btn.isVisible() and "صور" in d.strip_hint.text() and "صور" not in d.start_btn.text(),
      f"before: one button, and it says that drivers take no photos ({d.start_btn.text()})")
shot("off")
cert = os.path.join(QgsApplication.qgisSettingsDirPath(), "biruni")
os.makedirs(cert, exist_ok=True)
policy.set_policy(cert, mode="photo", hours=[[0, 480, 1020]], per_ids={"s1": "5"})
d.start_btn.click()
fp = fd._DOCK[id(plugin)]
pol = policy.load(cert)
check(fp.server is not None and fp.mode.currentData() == "bridge", "one press: the connection from anywhere runs")
check(pol["veh"] is True and pol["mode"] == "live" and pol["hours"] == [[0, 480, 1020]] and pol["per"] == {"s1": "5"},
      f"the vehicle flag is in the signed policy, the office's hours and exceptions are kept ({pol})")
check(fp.server.pl is not None and "veh" in str(fp.server.pl), "the running service signs the new policy for the phones")
check(qr == [1] and not asked and fp._qr_url, "the code is shown; nobody linked yet, so nothing is asked")
check(resume.wanted(), "it goes on when the project is opened again")
check(not d.start_btn.isVisible() and d.qr_btn.isVisible() and d.stop_btn.isVisible(), "the panel says that it runs")
check(d.model.veh_flag, "the panel counts every phone as a vehicle")
shot("on")
img, plain = fp._qr_card(vehicles=True), fp._qr_card()
check(img != plain and not img.isNull(), "the picture for the drivers speaks of vehicles, not of photos")
if shots:
    img.save(os.path.join(shots, "start_card.png"))
seq = pol["seq"]
check(start.start(fp, d._ask) == "" and policy.load(cert)["seq"] == seq, "a second press changes nothing")

# running, but the code is not there (own address still connecting): told once, never a loop
url, fp._qr_url = fp._qr_url, ""
del d.show_qr
Bar.notices.clear()
check(d.show_qr() is False and d.start_tracking() is True and "الرمز" in str(Bar.notices), "no code yet: a message, no loop")
fp._qr_url = url
d.show_qr = lambda: qr.append(1)

# stop: the flag goes off, the connection stays for a photo team
answer[0] = False
d.stop_btn.click()
check(start.is_on(fp), "stop, then Cancel: still on")
answer[0] = True
d.stop_btn.click()
check(not policy.load(cert)["veh"] and fp.server is not None and d.start_btn.isVisible() and policy.load(cert)["seq"] > seq,
      "stopped: the flag is off with a newer policy, receiving goes on")

# phones of a photo team are linked to this computer: the user is asked first
asked.clear()
real = start.other_phones
start.other_phones = lambda _fp: 4
answer[0] = False
d.start_btn.click()
check(len(asked) == 1 and "4" in asked[0] and not policy.load(cert)["veh"], "linked phones: asked first, and No changes nothing")
answer[0] = True
d.start_btn.click()
check(policy.load(cert)["veh"] is True, "and Yes starts it")
start.other_phones = real

# the service runs for phones on the office Wi-Fi only
start.set_flag(fp, False)
fp.toggle()
fp.mode.setCurrentIndex(fp.mode.findData("local"))
fp.toggle()
check(fp.server is not None and fp.mode.currentData() == "local", "(receiving on the office Wi-Fi)")
asked.clear()
d.start_btn.click()
check(len(asked) >= 1 and fp.server is not None and fp.mode.currentData() == "bridge" and start.is_on(fp),
      "it is switched to the connection from anywhere, after asking")

# the connection cannot start: a plain reason, and no flag left behind
start.set_flag(fp, False)
fp.toggle()
boom = fd.FieldPhotosDock.start
fd.FieldPhotosDock.start = lambda self: self._status("المنفذ مشغول", problem=True)
Bar.notices.clear()
qr.clear()
check(d.start_tracking() is False and not policy.load(cert)["veh"] and not qr and "المنفذ مشغول" in str(Bar.notices),
      "no connection: the reason is told, nothing else changes")
fd.FieldPhotosDock.start = boom

fl.close_dock(plugin)
fd.close_dock(plugin)
shutil.rmtree(work, ignore_errors=True)
print("\nALL PASS" if not failures else f"\n{len(failures)} FAILED: " + "; ".join(failures), flush=True)
os._exit(1 if failures else 0)
