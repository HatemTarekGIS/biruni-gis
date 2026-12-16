"""quick_start: each Processing setting is read once while the program opens, and MetaSearch is switched off once."""
import os
import sys

from qgis.core import QgsApplication, QgsSettings

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path[:0] = [os.path.join(ROOT, "app", "plugins"), os.path.join(ROOT, "engine", "apps", "qgis", "python", "plugins")]
import tempfile

from qgis.PyQt.QtCore import QCoreApplication, QSettings

QCoreApplication.setOrganizationName("BiruniTest")
QCoreApplication.setApplicationName("quick_start")
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, tempfile.mkdtemp(prefix="biruni_qs_"))
app = QgsApplication([], True)
app.initQgis()
from processing.core.ProcessingConfig import ProcessingConfig, Setting  # noqa: E402

from biruni import quick_start  # noqa: E402

bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print("PASS" if ok else "FAIL", what)


class Counted(Setting):
    reads = 0

    def read(self, qsettings=None):
        Counted.reads += 1
        super().read(qsettings)


s = QgsSettings()
s.remove(quick_start.DONE)
s.setValue(quick_start.METASEARCH, True)
original = ProcessingConfig.readSettings
once = quick_start.install()
check(s.value(quick_start.METASEARCH, True, type=bool) is False, "MetaSearch is off after the first start")
s.setValue(quick_start.METASEARCH, True)
quick_start.metasearch_off_once()
check(s.value(quick_start.METASEARCH, False, type=bool) is True, "switched on again by the user, it stays on")

a = Counted("Test", "ONE", "one", "default")
s.setValue(a.qname, "stored")
ProcessingConfig.settings["ONE"] = a
for _ in range(5):
    ProcessingConfig.readSettings()
check(Counted.reads == 1 and a.value == "stored", f"five calls read a setting once ({Counted.reads}) and with its value")
b = Counted("Test", "TWO", "two", "default")
s.setValue(b.qname, "second")
ProcessingConfig.settings["TWO"] = b
ProcessingConfig.readSettings()
check(Counted.reads == 2 and b.value == "second", "a setting that a later provider adds is read too")
once.stop()
once.stop()
check(ProcessingConfig.readSettings is original, "afterwards the engine's own function is back")
ProcessingConfig.readSettings()
check(Counted.reads == 4, "and it reads everything again")
print("FAILED" if bad else "ALL PASS", bad or "")
sys.stdout.flush()
os._exit(1 if bad else 0)
