r"""R5: the activity log tells the sharing ledger also while recording is off and writes nothing else; the status bar
counts what is shared and hides at zero.

Run:  engine\bin\python-qgis.bat tests\test_wpi_activity_status.py
"""
from types import SimpleNamespace
from unittest import mock

from sharing_testlib import check, finish

from qgis.core import QgsSettings
from qgis.gui import QgsMessageBar
from qgis.PyQt.QtWidgets import QMainWindow, QPushButton

from biruni import activity, sharing_ui
from biruni.sharing_ui import status
from biruni.sharing_ui.model import Item
from biruni.statusbar import feed

# ---- the listeners of the activity log ---------------------------------------------------------------------------------
heard = []


def broken(*_a):
    raise RuntimeError("a listener that fails")


log = activity.ActivityLogger(SimpleNamespace(iface=None))
activity.LISTENERS[:] = [broken, lambda *a: heard.append(a)]
QgsSettings().setValue(activity.ENABLED_KEY, False)


def rows():
    return len(log.pending)


before = rows()
log.log("live_share", "started", "bridge", "bridge", 1)
check(len(heard) == 1 and heard[0][:2] == ("live_share", "started"), "recording off: the listener is still told")
check(rows() == before, "recording off: nothing is written to the log")
QgsSettings().setValue(activity.ENABLED_KEY, True)
log.log("live_share", "started", "bridge", "bridge", 1)
check(len(heard) == 2 and rows() > before, "a listener that fails does not stop the log")
activity.LISTENERS[:] = []


# ---- the count of the status bar ----------------------------------------------------------------------------------------
def item(reach, n):
    return Item(key="k%d" % n, source="x", kind="live", title="t", reach=reach)


published = []
with mock.patch.object(feed, "publish", side_effect=lambda k, v: published.append((k, v))), \
        mock.patch.object(feed, "clear", side_effect=lambda k: published.append((k, None))):
    status.publish([item("open", 1), item("online", 2), item("paused", 3), item("file", 4), item("waiting", 5)])
    check(published[-1:] == [("shared", {"count": 2})], "only what is open or online is counted: %s" % published[-1:])
    status.publish([item("paused", 3), item("file", 4)])
    check(published[-1][0] == "shared" and published[-1][1] is None, "nothing open: the segment is cleared")


# ---- the one-time word about the three doors ------------------------------------------------------------------------------
bar, rebuilt = QgsMessageBar(), []
plugin = SimpleNamespace(mw=QMainWindow(), iface=SimpleNamespace(messageBar=lambda: bar),
                         rebuild_sharing_ribbon=lambda: rebuilt.append(True))
counter = status.Counter(plugin)
counter.offer_old_buttons()
check(not bar.items(), "a fresh profile is told nothing")
QgsSettings().setValue(status.USED, '{"field_photos": 3}')
counter.offer_old_buttons()
check(len(bar.items()) == 1, "who used the ribbon before is told once")
button = bar.items()[0].findChild(QPushButton)
counter.offer_old_buttons()
check(len(bar.items()) == 1, "and only once")
button.click()
check(sharing_ui.ribbon_mode() == "classic" and rebuilt == [True], "its button brings the old buttons back")
counter.close()
finish()
