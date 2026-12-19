r"""The office's choice about photo encryption in the Field Photos panel: a new office starts with normal pictures, one
that already works keeps encrypting and is told once, switching reaches the signed list at once, the key reminders.

Run:  engine\bin\python-qgis.bat tests\test_plain_choice_dock.py [folder for pictures]
"""
import json
import os
import shutil
import socket
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ["BIRUNI_BRIDGE_RELAYS"] = "ws://127.0.0.1:9"
os.environ["BIRUNI_BRIDGE_NTFY"] = "https://127.0.0.1:9/"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
CONFIG = tempfile.mkdtemp(prefix="biruni_choice_")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = CONFIG

from qgis.core import QgsApplication, QgsSettings  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtWidgets import QHBoxLayout, QMainWindow, QWidget  # noqa: E402

from biruni import i18n  # noqa: E402
from biruni.field_photos import dock as fd, plain, recipients, server as fs  # noqa: E402
from biruni.health import checks  # noqa: E402
from biruni.health.dialog import make_ctx  # noqa: E402

with socket.socket() as s_:
    s_.bind(("127.0.0.1", 0))
    fs.PHOTO_PORT = fd.PHOTO_PORT = s_.getsockname()[1]
shots = sys.argv[1] if len(sys.argv) > 1 else None
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class Bar:
    notices = []

    def pushWarning(self, *a):
        Bar.notices.append(a[-1])

    pushSuccess = pushMessage = pushInfo = pushWarning

    def createMessage(self, _title, text):
        w = QWidget()
        QHBoxLayout(w)
        w.text = text
        return w

    def pushWidget(self, item, *_a):
        Bar.notices.append(item.text)


class Iface:
    def __init__(self):
        self.mw = QMainWindow()
        self.canvas = QgsMapCanvas(self.mw)

    def mainWindow(self):
        return self.mw

    def mapCanvas(self):
        return self.canvas

    def messageBar(self):
        return Bar()


class Theme:
    def tokens(self):
        return {k: "#888888" for k in ("text", "text_dim", "accent", "panel", "border", "accent_text", "accent_hover",
                                       "mid", "icon")}


class Activity:
    def log(self, *a):
        pass


class Plugin:
    def __init__(self):
        self.iface, self.theme, self.activity, self.toolbox = Iface(), Theme(), Activity(), None


def told():
    return [n for n in Bar.notices if n.startswith("New: photos can now")]


try:
    QgsSettings().setValue(fd.KEY + "folder", os.path.join(CONFIG, "photos"))
    QgsSettings().setValue(fd.KEY + "mode", "local")
    plugin = Plugin()
    d = fd.open_dock(plugin)
    cert = d._cert_folder()
    check(not checks.office_in_use(make_ctx()), "nothing was received on this computer yet")
    said = []
    real_box = fd.QMessageBox

    class Box(real_box):
        def exec(self):
            said.append(self.text())
            return 0

    fd.QMessageBox = Box
    d._confirm_drive()
    check("as normal pictures: anyone" in said[0] and "encrypted on the phone" not in said[0],
          "turning on Google Drive before the first start: the question says the photos are not encrypted")
    d.seal_on.setChecked(True)
    d._confirm_drive()
    check("encrypted on the phone" in said[1], "with encryption chosen it says that instead")
    fd.QMessageBox = real_box
    os.remove(os.path.join(cert, recipients.FILE))
    QgsSettings().remove(plain.LAST_SEALED)
    d.start()
    check(d.server is not None and recipients.is_plain(cert) and d.seal_off.isChecked(), "a new office starts with normal pictures")
    check(not checks.office_in_use(make_ctx()), "and the default alone does not count as work to protect")
    check(d.server._plain_now() and not told(), "phones are told; no notice for a new office")
    check(getattr(d, "_keys_nag_box", None) is None, "no reminder about keys when nothing depends on them")
    s0 = recipients.load(cert)["seq"]

    d.seal_on.setChecked(True)
    check(not recipients.is_plain(cert) and recipients.load(cert)["seq"] > s0 and not d.server._plain_now(),
          "encryption on: a newer list, and nearby phones seal at once")
    check("locked on the phone" in d.seal_hint.text() and "not backed up" in d.keys_hint.text(), "the panel says what it means")
    row = checks._check_key_backup(make_ctx())
    check(row["level"] == "bad", "the safety check asks for a key backup")
    d.seal_off.setChecked(True)
    check(recipients.is_plain(cert) and d.server._plain_now(), "back to normal pictures")
    check(checks._check_key_backup(make_ctx())["level"] == "bad", "encrypted photos may still be on their way: the check stays a month")
    QgsSettings().setValue(plain.LAST_SEALED, str(int(time.time()) - 40 * 86400))
    d._show_keys_state()
    check(checks._check_key_backup(make_ctx())["level"] == "na" and checks._check_emergency_key(make_ctx())["level"] == "na"
          if isinstance(checks._check_emergency_key(make_ctx()), dict) else False, "then it rests")
    check("do not depend on the keys" in d.keys_hint.text(), "and the panel says so")
    d.server.handover.last_sealed = time.time()
    d._read_events()
    check(not d._keys_quiet(), "one encrypted photo arrives: the reminders are back")
    d.stop()

    # an office that worked before there was a choice: a list without the word, or only received photos
    QgsSettings().remove(fd.PLAIN_TOLD)
    os.remove(os.path.join(cert, recipients.FILE))
    os.makedirs(os.path.join(CONFIG, "photos"), exist_ok=True)
    with open(os.path.join(CONFIG, "photos", "photos.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"id": "ph-old-0001", "t": 1}) + "\n")
    d._keys_nagged = True
    d.start()
    check(not recipients.is_plain(cert) and not os.path.isfile(os.path.join(cert, recipients.FILE)),
          "an office that already received photos keeps encrypting; nothing is written")
    d._show_seal_choice()
    check(d.seal_on.isChecked() and len(told()) == 1, "it is told once")
    d.stop()
    d.start()
    check(len(told()) == 1, "not a second time")
    d._open_seal_choice()
    check(d.tabs.currentIndex() == fd.TAB_IDS.index("safety"), "the notice's button opens the choice")
    d.stop()

    if shots:
        os.makedirs(shots, exist_ok=True)
        from qgis.PyQt.QtGui import QFont

        from biruni.theme import ThemeManager

        app.setFont(QFont("Segoe UI", 9))

        for name, mode, code in (("ar_light", "light", "ar"), ("ar_dark", "dark", "ar"), ("en_light", "light", "en")):
            i18n.init(code)
            p2 = Plugin()
            p2.theme = ThemeManager(p2.iface.mw)
            p2.theme.set_mode(mode)
            w = fd.FieldPhotosDock(p2)
            p2.iface.mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, w)
            p2.iface.mw.resize(1000, 900)
            w.setMaximumWidth(400)
            p2.iface.mw.show()
            w.show()
            w.show_tab("safety")
            for which, b in (("plain", w.seal_off), ("sealed", w.seal_on)):
                b.setChecked(True)
                for _ in range(10):
                    app.processEvents()
                w.grab().save(os.path.join(shots, f"{name}_{which}.png"))
            p2.iface.mw.close()
finally:
    shutil.rmtree(CONFIG, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.stdout.flush()
os._exit(1 if failures else 0)
