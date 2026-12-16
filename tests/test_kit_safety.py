r"""The kit's memory rules, by AST and by running them.

* no lambda, functools.partial or nested function reaches connect() or a timer in the new packages;
* the checker itself catches each kind (a checker that finds nothing proves nothing);
* safe.Connections refuses a closure and closes by handle, also when the sender is gone;
* safe.Deferred runs a named method one turn later, merges repeated calls, and stops at teardown.

Run:  engine\bin\python-qgis.bat tests\test_kit_safety.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
PLUGINS = os.path.join(HERE, "..", "app", "plugins")
sys.path.insert(0, PLUGINS)
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.ui_kit import testing  # noqa: E402

app = testing.boot("en")
from qgis.core import QgsProject  # noqa: E402
from qgis.PyQt import sip  # noqa: E402
from qgis.PyQt.QtCore import QObject, pyqtSignal  # noqa: E402

from biruni.ui_kit import safe  # noqa: E402

check, done = testing.checker()

# ---- the scan of the packages --------------------------------------------------------------------------------
PKG = os.path.join(PLUGINS, "biruni")
TARGETS = ("ui_kit", "select_ui", "style_ui", "identify_ui", "statusbar", "tables_ui",
           os.path.join("layers_panel", "rows.py"), os.path.join("field_photos", "new_work.py"),
           os.path.join("field_photos", "folders.py"))
for target in TARGETS:
    path = os.path.join(PKG, target)
    if not os.path.exists(path):
        print(f"SKIP {target} (not built yet)")
        continue
    found = testing.closures_in(path)
    check(not found, f"{target}: no lambda, partial or nested function reaches a signal or a timer"
          + ("" if not found else " -> " + "; ".join(found[:3])))
check(os.path.isdir(os.path.join(PKG, "ui_kit")), "the kit folder is scanned")

# ---- the checker catches each kind ---------------------------------------------------------------------------
BAD = '''
import functools
from qgis.PyQt.QtCore import QTimer

class A:
    def build(self, btn, timer):
        btn.clicked.connect(lambda: self.go())
        btn.clicked.connect(functools.partial(self.go, 1))
        def later():
            pass
        timer.timeout.connect(later)
        QTimer.singleShot(10, lambda: None)
        btn.clicked.connect(self.go)

    def go(self, x=0):
        pass
'''
tmp = tempfile.mkdtemp()
bad_path = os.path.join(tmp, "bad.py")
with open(bad_path, "w", encoding="utf-8") as f:
    f.write(BAD)
hits = testing.closures_in(bad_path)
check(len(hits) == 4, f"the checker finds the lambda, the partial, the nested function and the timer lambda ({len(hits)})")
try:
    testing.assert_no_closures(bad_path)
    check(False, "assert_no_closures raises on bad code")
except AssertionError:
    check(True, "assert_no_closures raises on bad code")
testing.assert_no_closures(os.path.join(PKG, "ui_kit"))
check(True, "assert_no_closures is silent on the kit")

# ---- Connections ---------------------------------------------------------------------------------------------


class Source(QObject):
    ping = pyqtSignal(int)


class Sink(QObject):
    def __init__(self):
        super().__init__()
        self.got = []

    def take(self, v):
        self.got.append(v)

    def take2(self, v):
        self.got.append(-v)


src, sink = Source(), Sink()
conns = safe.Connections()
conns.connect(src.ping, sink.take)
conns.connect(src.ping, sink.take2)
src.ping.emit(1)
check(sink.got == [1, -1] and len(conns) == 2, "Connections: both slots run")
for bad in (lambda v: None,):
    try:
        conns.connect(src.ping, bad)
        check(False, "Connections refuses a lambda")
    except TypeError:
        check(True, "Connections refuses a lambda")
conns.close()
sink.got.clear()
src.ping.emit(2)
check(sink.got == [] and len(conns) == 0, "Connections.close() disconnects by handle")
conns2 = safe.Connections()
conns2.connect(src.ping, sink.take)
src.ping.disconnect(sink.take)   # somebody else disconnected it first
conns2.close()
check(True, "close() after the slot was already disconnected does not raise")
gone = Source()
conns3 = safe.Connections()
conns3.connect(gone.ping, sink.take)
sip.delete(gone)
conns3.close()
check(True, "close() when the sender is already deleted does not raise")

# ---- alive and layer -----------------------------------------------------------------------------------------
tmp_obj = QObject()
check(safe.alive(tmp_obj) and not safe.alive(None), "alive: an object yes, None no")
sip.delete(tmp_obj)
check(not safe.alive(tmp_obj), "alive: a deleted object no")
lyr = testing.make_layer("point", 5)
QgsProject.instance().addMapLayer(lyr)
lid = lyr.id()
check(safe.layer(lid) is not None and safe.layer("nope") is None and safe.layer("") is None, "layer(): found, missing, empty")
QgsProject.instance().removeMapLayer(lid)
check(safe.layer(lid) is None, "layer(): None after removal")

# ---- Deferred ------------------------------------------------------------------------------------------------


class Owner(QObject):
    def __init__(self):
        super().__init__()
        self.log = []
        self.later = safe.Deferred(self)

    def work(self, a=0):
        self.log.append(("work", a))

    def other(self):
        self.log.append(("other",))


o = Owner()
o.later.call("work", 1)
check(o.log == [], "Deferred: nothing runs inside the call")
testing.pump(5)
check(o.log == [("work", 1)], "Deferred: runs one turn later")
o.log.clear()
o.later.call("work", 1)
o.later.call("work", 2)
o.later.call("work", 3)
o.later.call("other")
testing.pump(5)
check(o.log == [("work", 3), ("other",)], f"Deferred: repeated calls merge, last arguments win {o.log}")
o.log.clear()
o.later.call("work", 9, delay_ms=60)
testing.pump(10)
check(o.log == [], "Deferred: waits for its delay")
testing.pump(80)
check(o.log == [("work", 9)], "Deferred: runs after its delay")
o.log.clear()
o.later.call("work", 5)
o.later.teardown()
testing.pump(10)
o.later.call("work", 6)
testing.pump(10)
check(o.log == [], "Deferred: nothing runs after teardown")
sip.delete(o)
testing.pump(10)
check(True, "Deferred: a deleted owner does not crash a pending call")

raise SystemExit(done())
