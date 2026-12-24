r"""Members and what the office is told (review 12-24). Removing one reminds to end sharing of the Drive folder (A3),
and an office that encrypts sees when a photo came without encryption (A7).

Run:  engine\bin\python-qgis.bat tests\test_office_members.py
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
sys.path.insert(0, HERE)

from qgis.core import QgsApplication, QgsProject, QgsSettings  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni.vendor import ensure_vendor  # noqa: E402

ensure_vendor()
from biruni.field_photos import bridge, drive, handover, plain, recipients  # noqa: E402
from biruni.field_photos import dock as fd  # noqa: E402
from biruni.field_photos import server as fs  # noqa: E402
from office_panel import map_dock  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp(prefix="biruni-members-")
cert = os.path.join(work, "cert")
store = fs.PhotoStore(os.path.join(work, "photos"))

# ---- the phones are told when the office lets one in again ----
office = fs.PhotoStore(os.path.join(work, "let-in"))
check(office.let_in == 0, "nobody was let in again yet: nothing is said")
steps = []
k1 = office.issue_surveyor_key("Ali")
steps.append(office.let_in)
office.issue_surveyor_key("Ali")
check(office.let_in == steps[-1], "showing the same code again says nothing")
office.block_device("dev-1", "x")
check(office.let_in == steps[-1], "blocking says nothing")
office.unblock_device("dev-1")
steps.append(office.let_in)
office.revoke_surveyor_key(k1["id"])
check(office.let_in == steps[-1], "cancelling a code says nothing")
office.issue_surveyor_key("Ali", rotate=True)
steps.append(office.let_in)
office.set_qr_mode("per_surveyor")
check(office.let_in == steps[-1], "asking for personal codes says nothing")
office.set_qr_mode("shared")
steps.append(office.let_in)
check(steps == sorted(set(steps)) and steps[0] > 0, f"a code, an unblocking, a new code, the shared code: each says so {steps}")
check(fs.PhotoStore(office.folder).let_in == steps[-1], "it is known after a restart")
d = map_dock(type("S", (), {"store": store, "stop": lambda self: None})())
d._cert_folder = lambda: cert
bars, said = [], []


class Bar:
    def createMessage(self, _title, text):
        from qgis.gui import QgsMessageBarItem

        bars.append(text)
        return QgsMessageBarItem(text)

    def pushWidget(self, item, *_a):
        bars.append(item)

    def __getattr__(self, _n):
        return lambda *a, **k: None


d.iface.messageBar = Bar
k = bridge.load_key(QgsSettings())
root = os.path.join(work, "My Drive")
os.makedirs(os.path.join(root, drive.folder_name(k)))
d._drive_roots = lambda: [root]


def reminders():
    out = [t for t in bars if isinstance(t, str) and "sharing" in t]
    bars.clear()
    return out


# ---- A3
key = store.issue_surveyor_key("Ziad")
d.revoke_surveyor_qr(key["id"])
check(reminders() == [], "without Google Drive there is nothing to unshare")
QgsProject.instance().writeEntry(fd.P_SCOPE, fd.P_DRIVE, True)
key = store.issue_surveyor_key("Sara")
d.revoke_surveyor_qr(key["id"])
got = reminders()
check(len(got) == 1 and got[0].count("Sara") == 2, f"revoking a member's code names whom to unshare ({got})")
d.block_device("devAAAA1", name="Omar")
from qgis.PyQt.QtWidgets import QPushButton  # noqa: E402

buttons = [b.text() for x in bars if not isinstance(x, str) for b in x.findChildren(QPushButton)]
got = reminders()
check(len(got) == 1 and "Omar" in got[0] and "Open folder" in buttons,
      f"blocking a phone too, with the folder one press away ({got} {buttons})")
d.block_device("devAAAA2", name="Unknown")
got = reminders()
check(len(got) == 1 and "Unknown" not in got[0], f"nobody is called Unknown ({got})")

# ---- A7
hk = handover.HandoverKey(cert)
hk.plain_auths = lambda: plain.remember(cert, k)
JPG = b"\xff\xd8\xff\xe0" + b"x" * 900


def meta(i, **more):
    return {"id": f"photo-{i:05d}", "t": 1763370000000 + i, "lat": 24.7, "lon": 46.7, "surveyor": "Ali",
            "device_id": "devAAAA9",
            **more}


m, data = hk.open(plain.wrap(JPG, meta(1), plain.auth(k)))
bare, _new = store.save(m, data)
m, data = hk.open(handover.seal(hk.public, meta(2, _plain=True), JPG))
sealed, _new = store.save(m, data)
check(bare.get("plain") == 1 and "plain" not in sealed,
      "the record says which photo came as a normal picture, whatever the phone says")
check({r["id"]: r.get("plain") for r in fs.read_log(store.folder)} == {"photo-00001": 1, "photo-00002": None},
      "and the log keeps it")
d.layer = fd.open_layer(store.folder)
d._say = lambda text, *_a: said.append(text)
recipients.set_plain(cert, True)
d._on_photos([bare])
check(not said and "not encrypted" not in d.last_info.text(), "an office with normal pictures is told nothing")
recipients.set_plain(cert, False)
d._on_photos([sealed])
check(not said and "not encrypted" not in d.last_info.text(), "an encrypted photo says nothing")
d._on_photos([bare])
d._on_photos([bare])
check(len([t for t in said if "without encryption" in t and "Ali" in t]) == 1 and "not encrypted" in d.last_info.text(),
      f"an office that encrypts is told once, and the photo is marked ({said})")
d._show_team(include_disk=True)
tip = d.team_list.topLevelItem(0).toolTip(0)
check("encryption: 1" in tip, f"the team list says how many ({tip})")

print("\nFAILED: %d" % len(failures) if failures else "\nALL PASSED", flush=True)
d.server = None
QgsProject.instance().clear()
shutil.rmtree(work, ignore_errors=True)
os._exit(1 if failures else 0)
