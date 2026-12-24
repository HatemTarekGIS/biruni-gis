r"""An old engine is said once a week, with a Download button, never at the first start (review C-1, A2).

Run:  engine\bin\python-qgis.bat tests\test_engine_notice.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-engine-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication, QgsSettings  # noqa: E402
from qgis.gui import QgsMessageBar  # noqa: E402
from qgis.PyQt.QtWidgets import QPushButton  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni import support  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


class Iface:
    bar = QgsMessageBar()

    def messageBar(self):  # noqa: N802
        return self.bar


class Notice:
    iface = Iface()
    engine_notice = support.Support.engine_notice


def texts():
    return [i.text() for i in Notice.iface.bar.items()]


check(support.old_engine("6.11.1", "13.0.0") and support.old_engine("6.11.3", "12.3.0"), "older Qt or Pillow is old")
check(not support.old_engine("6.11.3", "13.0.0") and not support.old_engine("6.12.0", "14.1"), "the new ones are not")
s = QgsSettings()
current = {"old": True}
support.old_engine = lambda *a: current["old"]
now = 1_000_000_000.0
check(not Notice().engine_notice(now) and not texts(), "nothing at the first start")
s.setValue("biruni/first-run-done", True)
check(Notice().engine_notice(now) and len(texts()) == 1 and "old engine" in texts()[0]
      and "sandbox" not in texts()[0], "then one notice")
check([b.text() for b in Notice.iface.bar.items()[0].findChildren(QPushButton)][:1] == ["Download"],
      "with a Download button")
check(not Notice().engine_notice(now + 6 * 86400) and len(texts()) == 1, "not again within a week")
check(Notice().engine_notice(now + 8 * 86400), "again after a week")
Notice.iface.bar.clearWidgets()
current["old"] = False
check(not Notice().engine_notice(now + 30 * 86400) and not texts(), "a current engine: nothing")
s.setValue(support.UNSANDBOXED_KEY, True)
check(Notice().engine_notice(now + 30 * 86400) and "sandbox" in texts()[0] and "old engine" not in texts()[0],
      "a browser that started without its sandbox is said")

print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.stdout.flush()
os._exit(1 if failures else 0)
