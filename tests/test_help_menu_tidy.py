r"""Classic menus: the engine's Help menu stops speaking for QGIS (donate, sponsors, QGIS version check,
QGIS bug tracker, QGIS About) and carries Biruni's own Help entries; unload restores it. The donate entry
for Biruni appears only when version.SPONSOR_URL is set.

Run:  engine\bin\python-qgis.bat tests\test_help_menu_tidy.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from qgis.PyQt.QtGui import QAction  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow, QMenu  # noqa: E402

from biruni import shell as sh  # noqa: E402
from biruni import version  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


ENGINE = [("mActionHelpContents", "Help Contents"), ("mActionHelpAPI", "C++ API Documentation"),
          ("mActionHelpPyQgisAPI", "PyQGIS API Documentation"), ("mActionReportaBug", "Report a Bug"),
          ("mActionDonate", "Donate to QGIS"), ("mActionGetInvolved", "Get Involved"),
          ("mActionNeedSupport", "Need commercial support?"), ("mActionSponsors", "QGIS Sustaining Members"),
          ("mActionQgisHomePage", "QGIS Home Page"), ("mActionCheckQgisVersion", "Check QGIS Version"),
          ("mActionAbout", "About")]

mw = QMainWindow()
menu = mw.menuBar().addMenu("Help")
menu.setObjectName("mHelpMenu")
acts = {}
for name, text in ENGINE:
    a = QAction(text, mw)
    a.setObjectName(name)
    menu.addAction(a)
    acts[name] = a


class FakePlugin:
    class iface:  # noqa: N801
        @staticmethod
        def mainWindow():
            return mw

    def fill_help_menu(self, m):
        m.addAction("Report a problem")
        m.addAction("Check for updates")
        m.addSeparator()
        if version.SPONSOR_URL:
            m.addAction("Support Biruni (donate)…")
        m.addAction("About Biruni GIS")
        m.addAction("Full Reference Manual (online)")
        m.addAction("Keyboard Shortcuts")


s = sh.Shell(FakePlugin())
s._tidy_help_menu()
vis = [a.text() for a in menu.actions() if a.isVisible() and not a.isSeparator()]
hidden = [n for n in sh.HIDDEN_HELP_ACTIONS if n in acts and not acts[n].isVisible()]
check(sorted(hidden) == sorted(n for n in sh.HIDDEN_HELP_ACTIONS if n in acts), f"every QGIS-only entry is hidden ({hidden})")
check(not any(t in vis for t in ("Donate to QGIS", "QGIS Sustaining Members", "Check QGIS Version", "Report a Bug", "About",
                                 "Need commercial support?", "QGIS Home Page", "Get Involved")),
      f"none of them is visible ({vis})")
check(vis[:3] == ["Report a problem", "Check for updates", "About Biruni GIS"], f"Biruni's own entries come first ({vis[:3]})")
check("Support Biruni (donate)…" not in vis, "no donate entry while SPONSOR_URL is empty")
check(vis.count("Full Reference Manual (online)") == 0 and vis.count("Keyboard Shortcuts") == 0,
      "Biruni's links to engine manuals are not duplicated")
check(not any(t in vis for t in ("Help Contents", "C++ API Documentation", "PyQGIS API Documentation")),
      "the pages of the engine's project are hidden (there are none of ours behind them)")
s._untidy_help_menu()
vis2 = [a.text() for a in menu.actions() if a.isVisible() and not a.isSeparator()]
check(vis2 == [t for _, t in ENGINE], f"unload restores the engine menu exactly ({vis2})")

version.SPONSOR_URL = "https://github.com/sponsors/example"
s._tidy_help_menu()
vis3 = [a.text() for a in menu.actions() if a.isVisible() and not a.isSeparator()]
check("Support Biruni (donate)…" in vis3, "with a sponsor page set, the donate entry appears")
s._untidy_help_menu()

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
