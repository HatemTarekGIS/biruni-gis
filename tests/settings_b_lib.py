"""Shared set-up of the settings tests of lane B: an empty profile of its own, a real QgsApplication, and a way to run
the next phase of a test in a fresh process on the same profile."""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
failures = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what, flush=True)
    if not cond:
        failures.append(what)


def start(name):
    """-> (app, phase, folder). Call before any other qgis or biruni import."""
    phase = sys.argv[1] if len(sys.argv) > 1 else "write"
    base = sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp(prefix=name + "_")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.path.join(base, "profile")
    from qgis.core import QgsApplication
    from qgis.PyQt.QtCore import QCoreApplication

    app = QgsApplication([], True)
    QCoreApplication.setApplicationName("biruni_" + name)     # one settings file for all the phases
    app.initQgis()
    return app, phase, base


def next_phase(script, phase, base):
    done = subprocess.run([sys.executable, script, phase, base], timeout=240)
    check(done.returncode == 0, f"phase {phase} in a fresh process")


def profile():
    """Every key of the profile's own file, with its value."""
    from qgis.core import QgsSettings
    from qgis.PyQt.QtCore import QSettings

    QgsSettings().sync()
    q = QSettings(QgsSettings().fileName(), QSettings.Format.IniFormat)
    return {k: repr(q.value(k)) for k in q.allKeys()}


def finish():
    print(("FAILED: " + "; ".join(failures)) if failures else "ALL PASS", flush=True)
    sys.stdout.flush()
    os._exit(1 if failures else 0)
