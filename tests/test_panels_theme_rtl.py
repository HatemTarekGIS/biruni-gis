r"""The side panels in Arabic, and through a theme switch while they are open.

* a switch to dark reaches every open panel (Field Photos, Phone, Team, Live Share kept white cards under pale text);
* every label of a right-to-left panel sits at the right, also one whose words are Latin ("Google Drive").

Run:  engine\bin\python-qgis.bat tests\test_panels_theme_rtl.py [folder for pictures]
"""
import os
import sys
import tempfile
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

from qgis.core import QgsApplication, QgsSettings  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtGui import QFont  # noqa: E402
from qgis.PyQt.QtWidgets import QCheckBox, QFrame, QLabel, QMainWindow  # noqa: E402

from biruni import i18n  # noqa: E402

i18n.init("ar")
app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
app.setFont(QFont("Segoe UI", 9))
from biruni.plugin import BiruniPlugin  # noqa: E402
from biruni.theme import TOKENS, ThemeManager  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else None
fails = 0


def check(ok, what):
    global fails
    fails += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + what)


class Bar:
    def __getattr__(self, _n):
        return lambda *a, **k: None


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


iface = Iface()
mw = iface.mw
plugin = types.SimpleNamespace(iface=iface, mw=mw, theme=ThemeManager(mw), toolbox=None, tracking=None, start=None,
                               shell=None, docks=[], activity=Bar(), _optional=BiruniPlugin._optional)
QgsSettings().setValue("biruni/fieldphotos/folder", tempfile.mkdtemp())
plugin.theme.on_change(lambda: BiruniPlugin._on_theme_changed(plugin))
plugin.theme.set_mode("light")

panels = {}
for name, module, fn in (("field_photos", "biruni.field_photos.dock", "open_dock"),
                         ("phone_hub", "biruni.phone_hub.dock", "open_dock"),
                         ("live_share", "biruni.live_share.dock", "open_dock"),
                         ("team", "biruni.team.dock", "open_dock")):
    try:
        mod = __import__(module, fromlist=["x"])
        made = getattr(mod, fn)(plugin)
        panels[name] = made if made is not None else mod._DOCK.get(id(plugin))
    except Exception as e:  # noqa: BLE001
        check(False, f"{name} opens ({type(e).__name__}: {e})")
panels = {k: v for k, v in panels.items() if v is not None}
check(len(panels) == 4, f"the four panels are open: {sorted(panels)}")
fp = panels["field_photos"]
fp._set_drive_roots(["G:/My Drive/تجربة بيروني"])
mw.resize(1500, 1300)
mw.show()


def picture(name, d, what):
    if shots:
        os.makedirs(shots, exist_ok=True)
        d.setFloating(True)
        d.resize(720, 1200)
        d.show()
        app.processEvents()
        d.widget().grab().save(os.path.join(shots, f"{name}_{what}.png"))


if hasattr(fp, "tabs"):
    fp.tabs.setCurrentIndex(2)
for what in ("light", "dark", "light"):
    plugin.theme.set_mode(what)
    app.processEvents()
    other = TOKENS["dark" if what == "light" else "light"]["panel"].lower()
    for name, d in panels.items():
        qss = d.widget().styleSheet().lower()
        check(f"background: {other}" not in qss, f"{name}: no card keeps the other theme's background after -> {what}")
        picture(name, d, what)
    cards = [c for c in fp.findChildren(QFrame) if c.objectName() == "GpsCard" and c.isVisibleTo(fp)]
    c = next((c for c in cards if c.width() > 40 and c.height() > 20), None)
    if c is not None:
        got = c.grab().toImage().pixelColor(c.width() // 2, 4).name()
        check(got == TOKENS[what]["panel"].lower(), f"a drawn Field Photos card is {TOKENS[what]['panel']} in {what}: {got}")



def contrast(a, b):
    la, lb = sorted((sum(k * (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
                         for k, v in zip((0.2126, 0.7152, 0.0722), c.getRgbF()[:3])) for c in (a, b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


plugin.theme.set_mode("dark")
box = QCheckBox("x")
box.resize(80, 30)
box.show()
app.processEvents()
img = box.grab().toImage()
ground = img.pixelColor(img.width() // 4, 2)
best = max(contrast(img.pixelColor(x, img.height() // 2), ground) for x in range(img.width() - 18, img.width()))
check(best >= 3, f"an empty check box can be seen in dark (contrast {best:.1f})")
box.close()

S = Qt.AlignmentFlag
for name, d in panels.items():
    wrong = [lab.text()[:40] for lab in d.findChildren(QLabel)
             if lab.isRightToLeft() and lab.text() and not lab.alignment() & (S.AlignHCenter | S.AlignRight)]
    check(not wrong, f"{name}: every label is at the right, whatever its language {wrong[:5]}")
g = next((lab for lab in fp.findChildren(QLabel) if lab.text() == "Google Drive"), None)
check(g is not None and bool(g.alignment() & S.AlignRight) and bool(g.alignment() & S.AlignAbsolute),
      "the title 'Google Drive' is at the right")
check(fp.drive_list.layoutDirection() == Qt.LayoutDirection.LeftToRight and
      bool(fp.drive_list.item(0).textAlignment() & S.AlignRight),
      "a folder path reads from left to right, at the right side")

print("ALL PASS" if not fails else f"FAILED: {fails}")
sys.stdout.flush()
os._exit(1 if fails else 0)
