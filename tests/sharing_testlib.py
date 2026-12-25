"""Start of the sharing tests (R5): an application with its own profile under TEMP, check() and finish()."""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication  # noqa: E402

WORK = tempfile.mkdtemp(prefix="sharing_")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.path.join(WORK, "profile")
os.environ["USERPROFILE"] = os.path.join(WORK, "home")    # never the real Documents (the common photo folder)
os.makedirs(os.environ["USERPROFILE"])
app = QgsApplication([], True)
app.initQgis()

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def finish():
    shutil.rmtree(WORK, ignore_errors=True)
    print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
    os._exit(1 if failures else 0)


class Settings:
    """value / setValue of a settings object, in memory."""

    def __init__(self):
        self.data = {}

    def value(self, key, default=None):
        return self.data.get(key, default)

    def setValue(self, key, value):   # noqa: N802
        self.data[key] = value
