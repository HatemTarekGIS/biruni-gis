"""The office is guided to Google Drive (field_photos/drive_guide.py): one step at a time in the Field Photos panel, a
quiet line after "Not now" or when ready, a line in the Phone panel, and what the phones are told (server.drive_on).
Nothing opens by itself and nothing asks Google.

Run: engine/bin/python-qgis.bat tests/test_drive_guide.py [folder for pictures]"""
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
    print(("PASS " if ok else "FAIL ") + what, flush=True)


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


from biruni.field_photos import bridge, dock as fd, drive, drive_guide as dg  # noqa: E402

# ---- the steps, one by one
full = dict(desktop=True, on=True, roots=True, office=True, shared=True, bridge=True)
check(dg.next_step(full) is None, "everything done: no step")
for i, k in enumerate(("desktop", "on", "roots", "office", "shared", "bridge"), 1):
    check(dg.next_step(dict(full, **{k: False})) == (i, 6, k), f"{k} missing: step {i}")
check(dg.next_step({}) == (1, 6, "desktop"), "nothing done: the first step")

work = tempfile.mkdtemp()
real = drive.suggest_roots
drive.suggest_roots = lambda *a, **k: []
check(not drive.desktop_found() and not drive.desktop_found(["Z:/gone"]) and drive.desktop_found([work]),
      "Google Drive for desktop: a folder that is there counts, one that is gone does not")
check(real([("G:\\", "Local Disk")], home=work) == [], "an ordinary disk is not Google Drive")

opened = []
dg.QDesktopServices = types.SimpleNamespace(openUrl=lambda u: opened.append(u.toString()))
QgsSettings().setValue(fd.KEY + "folder", os.path.join(work, "photos"))
QgsSettings().setValue(fd.KEY + "mode", "local")
d = fd.open_dock(plugin)
g = d.drive_guide
d._confirm_drive = lambda: True
d._nudge_backup = lambda: None
mw.resize(1200, 900)
mw.show()


def shown():
    g.refresh()
    return g._step, not g.later.isHidden(), not g.go.isHidden()


def pictures(name):
    if not shots:
        return
    for what in ("light", "dark"):
        plugin.theme.set_mode(what)
        d.refresh_theme()
        d.setFloating(True)
        d.resize(430, 620)
        d.show()
        app.processEvents()
        d.widget().grab().save(os.path.join(shots, f"d_{name}_{what}.png"))


# ---- the panel walks through them
check(shown() == ("desktop", True, True), f"a computer without Google Drive starts at the download ({shown()})")
g.go.click()
check(opened == ["https://www.google.com/drive/download/"], f"the button opens Google's own page ({opened})")
pictures("step1")
root = os.path.join(work, "My Drive")
os.makedirs(root)
drive.suggest_roots = lambda *a, **k: [root]
check(shown()[0] == "on" and d.server is None, "installed: turn it on for the project")
pictures("step2")
made = []
d._confirm_drive = lambda: made.append(1) or False
g.go.click()
check(made == [1] and not d.drive_enabled() and shown()[0] == "on", "turning on still asks the project's question first; No keeps it off")
d._confirm_drive = lambda: True
g.go.click()
check(d.drive_enabled() and d._drive_roots() == [root], "Turn on: the folder is found by itself")
if d._office_path is None:
    check(shown()[0] == "office", "no office folder yet: create it")
    g.go.click()
check(d._office_path and os.path.isdir(d._office_path), "the office folder is there")
check(shown()[0] == "shared" and not g.done.isHidden(), f"then share it ({shown()})")
pictures("step5")
g.done.click()
check(shown()[0] == "bridge" and g.done.isHidden(), "It is shared: the next step")
g.go.click()
check(d.mode.currentData() == "bridge" and shown() == (None, False, False), f"the bridge chosen: ready, one line, no buttons ({shown()})")
pictures("ready")

# ---- a phone that wrote into the folder proves it is shared
QgsSettings().remove(dg.SHARED)
check(shown()[0] == "shared", "not marked as shared: asked")
os.makedirs(os.path.join(d._office_path, "p-DEV1"))
check(shown()[0] is None, "a phone's own folder in it: shared, nothing to ask")

# ---- not now
os.rmdir(os.path.join(d._office_path, "p-DEV1"))
g.refresh()
g.later.click()
check(g.later.isHidden() and g.title.isHidden() and not g.go.isHidden() and g.later_set(), "Not now: one line with Set up")
pictures("line")
g2 = dg.DriveGuide(d._guide_state, {}, lambda: None)
check(g2.later.isHidden(), "and it stays folded in a new panel")
g.go.click()
check(not g.later_set() and not g.later.isHidden(), "Set up opens it again")

# ---- what the phones are told
d.server = types.SimpleNamespace(drive_on=None)
d._tell_drive()
check(d.server.drive_on is True, "on, with a folder: phones are told yes")
d.drive_enabled = lambda: False
d._tell_drive()
check(d.server.drive_on is False, "off: phones are told no")
del d.drive_enabled
d._drive_roots = lambda: []
d._tell_drive()
check(d.server.drive_on is False, "on but no folder to read: phones are not sent there")
del d._drive_roots
d.server = None

# ---- the Phone panel
from biruni.phone_hub import dock as hub  # noqa: E402

h = hub.open_dock(plugin) or hub._DOCK.get(id(plugin))
h.refresh()
check(h.drive_row.isHidden(), "the Phone panel: no line while the project uses Google Drive")
d.drive_box.setChecked(False)
h.refresh()
check(not h.drive_row.isHidden(), "off: one line with Set up")
QgsSettings().setValue(dg.LATER, True)
h.drive_btn.click()
g.refresh()
check(not g.later_set() and not g.later.isHidden(), "its button opens the guide in full in Field Photos")
if shots:
    for what in ("light", "dark"):
        plugin.theme.set_mode(what)
        h.refresh_theme()
        h.setFloating(True)
        h.resize(430, 620)
        h.show()
        app.processEvents()
        h.widget().grab().save(os.path.join(shots, f"d_hub_{what}.png"))

print("FAILED" if fails else "ALL PASSED", flush=True)
os._exit(1 if fails else 0)
