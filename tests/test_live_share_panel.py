r"""The See My Map panel in Arabic, light and dark: who asks, who watches, the code, the sign in the status bar.

Run:  engine\bin\python-qgis.bat tests\test_live_share_panel.py [folder for pictures]
"""
import os
import queue
import sys
import tempfile
import time
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

from qgis.core import QgsApplication, QgsProject  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
from qgis.gui import QgsMapCanvas, QgsMessageBar  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtGui import QFont  # noqa: E402
from qgis.PyQt.QtWidgets import QLabel, QMainWindow, QPushButton  # noqa: E402

from biruni import i18n  # noqa: E402

i18n.init("ar")
app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
app.setFont(QFont("Segoe UI", 9))
from biruni.field_photos import bridge  # noqa: E402
from biruni.live_share import dock as D  # noqa: E402
from biruni.live_share import server as S  # noqa: E402
from biruni.secure import door  # noqa: E402
from biruni.theme import ThemeManager  # noqa: E402

S.SHARE_PORT = 10914
door.door_ok = lambda *_a, **_k: True
shots = sys.argv[1] if len(sys.argv) > 1 else None
fails = 0


def check(ok, what):
    global fails
    fails += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + what, flush=True)


def settle(s=0.6):
    end = time.time() + s
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


class FakeHost:
    def __init__(self, _url):
        self.events, self.log, self.alive = queue.Queue(), [], True

    def running(self):
        return self.alive

    def stop(self):
        self.alive = False


bridge.BridgeHost = FakeHost


class Iface:
    def __init__(self):
        self.mw = QMainWindow()
        self.canvas = QgsMapCanvas()
        self.mw.setCentralWidget(self.canvas)
        self.bar = QgsMessageBar(self.mw)

    def mainWindow(self):  # noqa: N802
        return self.mw

    def mapCanvas(self):  # noqa: N802
        return self.canvas

    def messageBar(self):  # noqa: N802
        return self.bar


iface = Iface()
plugin = types.SimpleNamespace(iface=iface, theme=ThemeManager(iface.mw), toolbox=None,
                               activity=types.SimpleNamespace(log=lambda *a: None))
plugin.theme.set_mode("light")
iface.mw.resize(1300, 1000)
iface.mw.show()
d = D.open_dock(plugin)
plugin.theme.on_change(d.refresh_theme)
check(d.entry.currentData() == "approve" and d.time.currentData() == 86400, "to begin with: only those let in, for a day")
d.start()
d.share.stop = (lambda real: lambda *a: real(0.1))(d.share.stop)
gate = d.share.gate
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605"
gate.join("v1", did="1", ua=UA, name="<b>سارة</b> أحمد", pv=2)
gate.join("v2", did="2", ua="Mozilla/5.0 (Windows NT 10.0; Win64; x64)", pv=2)
gate.join("v3", did="3", ua="Mozilla/5.0 (Linux; Android 15)", name="Omar", pv=2)
gate.approve("v3")
settle()
rows = [lab.text() for lab in d.people.findChildren(QLabel) if lab.isVisibleTo(d.people)]
check("<b>سارة</b> أحمد - iPhone" in rows and "Windows" in rows and "Omar - Android" in rows, f"who asks and who watches: {rows}")
check(all(lab.textFormat() == Qt.TextFormat.PlainText for lab in d.people.findChildren(QLabel) if "سارة" in lab.text()),
      "a viewer's name is never read as markup")
check(d._bar is not None and "2" in d._bar_text.text(), "the status bar says that two ask: " + d._bar_text.text())


def picture(name):
    if shots:
        os.makedirs(shots, exist_ok=True)
        d.setFloating(True)
        d.resize(430, 1000)
        settle(0.3)
        d.grab().save(os.path.join(shots, name + ".png"))
        d._bar.grab().save(os.path.join(shots, name + "_sign.png"))


for mode in ("light", "dark"):
    plugin.theme.set_mode(mode)
    d.entry.setCurrentIndex(0)
    settle(0.3)
    picture("share_ask_" + mode)
S_ = Qt.AlignmentFlag
wrong = [lab.text()[:40] for lab in d.findChildren(QLabel) if lab.text() and lab.isRightToLeft()
         and not lab.alignment() & (S_.AlignHCenter | S_.AlignRight)]
check(not wrong, f"labels start at the right {wrong[:5]}")


def press(text, at=0):
    b = [b for b in d.people.findChildren(QPushButton) if b.text() == text and b.isVisibleTo(d.people)]
    b[at].click()
    settle()


press(i18n.tr("Let in"))
check(gate.watching() == 2, "Let in lets one in")
press(i18n.tr("Refuse"))
check(len([p for p in gate.snapshot() if p["state"] == "ask"]) == 0, "Refuse turns one away")
d.hide()
gate.join("v4", did="4", ua=UA, pv=2)
settle()
check(d._item is not None and iface.bar.currentItem() is d._item, "with the panel closed, the map says that someone asks")
D.open_dock(plugin)
settle()
gate.refuse("v4")
settle()
check(d._item is None, "and stops saying it when it was answered")
d.entry.setCurrentIndex(1)
settle()
check(gate.entry == "code" and d.code_row.isVisibleTo(d) and d.code.text().replace(" ", "") == gate.code,
      "with a code: the code is shown")
plugin.theme.set_mode("dark")
picture("share_code_dark")
old = gate.code
press(i18n.tr("Remove"))
check(gate.watching() == 1 and gate.code != old and d.code.text().replace(" ", "") == gate.code, "Remove: and the code is new")
d.entry.setCurrentIndex(2)
settle()
press(i18n.tr("Remove"))
check(gate.entry == "approve" and d.entry.currentIndex() == 0, "removing one from an open share closes the door, and the panel shows it")
key = d.share.key
import biruni.live_share.dock as dock_mod  # noqa: E402

asked = []


class Box(dock_mod.QMessageBox):
    @staticmethod
    def question(*a):
        asked.append(a[2])
        return dock_mod.QMessageBox.StandardButton.Yes


keep_box, dock_mod.QMessageBox = dock_mod.QMessageBox, Box
d._new_link()
dock_mod.QMessageBox = keep_box
assert len(asked) == 1, "a new link is asked about first"
d.share.stop = (lambda real: lambda *a: real(0.1))(d.share.stop)
check(d.share.key != key and key not in d.link, "a new link has a new key")
d.time.setCurrentIndex(2)
check(d.share.server.ends is None and not d.until.isVisibleTo(d), "until stopped: no end is shown")
QgsProject.instance().clear()
settle()
check(d.share is None and d._bar is None and d.qr_card.isHidden() and d.people.isHidden(),
      "closing the project ends everything: " + d.state.text())
d.start()
d.share.stop = (lambda real: lambda *a: real(0.1))(d.share.stop)
d.share.set_lifetime(0.2)
settle(1.2)
check(d.share is None, "so does the end of its time: " + d.state.text())
D.close_dock(plugin)
print("ALL PASS" if not fails else f"FAILED: {fails}", flush=True)
os._exit(1 if fails else 0)
