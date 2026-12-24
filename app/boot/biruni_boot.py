"""Run by the launcher via --code.

Guarantees the Biruni shell is active even if its plugin was disabled in the
user's profile (e.g. from the plugin manager). QGIS 4 runs --code before it
loads the enabled plugins, so the check waits for initialisation to finish."""
import os
import sys

import qgis.utils
from qgis.PyQt.QtCore import QTimer


def _drop_start_folder():
    """The folder the program was started in (Documents) is on Python's search path: a file received there would be
    loaded in place of a library. The plugin does this again and more (import_guard); this runs before any plugin."""
    here = lambda p: os.path.normcase(os.path.abspath(p))  # noqa: E731
    bad = {here(os.getcwd()), here(os.path.join(os.path.expanduser("~"), "Documents"))}
    engine = os.environ.get("OSGEO4W_ROOT")
    sys.path[:] = [p for p in sys.path if os.path.isabs(p)
                   and (here(p) not in bad or bool(engine and here(p).startswith(here(engine) + os.sep)))]


_drop_start_folder()

_done = False


def _ensure():
    global _done
    if _done:
        return
    _done = True
    if "biruni" not in qgis.utils.active_plugins:
        if qgis.utils.loadPlugin("biruni"):
            qgis.utils.startPlugin("biruni")


qgis.utils.iface.initializationCompleted.connect(lambda: QTimer.singleShot(0, _ensure))
QTimer.singleShot(30000, _ensure)  # fallback if initialisation had already completed
