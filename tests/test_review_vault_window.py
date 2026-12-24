"""The vault window, the vault pane's groups and layout pictures, and the time machine: each check failed before its
fix.

Run:  engine\\bin\\python-qgis.bat tests\\test_review_vault_window.py
"""
import os
import subprocess
import sys
import tempfile
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="biruni-7f-vault-")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.path.join(TMP, "profile")
os.makedirs(os.environ["QGIS_CUSTOM_CONFIG_PATH"], exist_ok=True)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsLayoutItemLabel, QgsPrintLayout, QgsProject,  # noqa: E402
                       QgsReadWriteContext, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def section(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        check(False, f"{fn.__name__}: {e!r}")


def pump(seconds, until):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until():
            return True
        time.sleep(0.02)
    return until()


# ---- the window never waits for the room -----------------------------------------------------------------------------
def slow_room():
    from biruni.team_vault import core, net, ui

    release = threading.Event()
    calls = []

    class Slow(net.Keeper):
        def refresh(self):
            calls.append(threading.current_thread() is threading.main_thread())
            release.wait(5)
            return {}

    k = Slow(core.Vault(os.path.join(TMP, "v"), os.urandom(32)), lambda: None)
    net._KEEPER[0] = k
    try:
        t0 = time.monotonic()
        d = ui.open_dialog(None, show=False)
        took = time.monotonic() - t0
        check(took < 2 and True not in calls, f"the window opens while the room is slow ({took:.1f} s, {calls})")
        release.set()
        check(pump(5, lambda: d.asking is not None and d.asking.done and not d.asked.isActive()),
              "…and takes the answer when it comes")
        d.close()
    finally:
        release.set()
        net._KEEPER[0] = None


def kit_without_room():
    from qgis.PyQt.QtWidgets import QInputDialog

    from biruni.team_vault import core, net, ui

    net._KEEPER[0] = None
    d = ui.open_dialog(None, show=False)
    seed = os.urandom(32)
    real = QInputDialog.getMultiLineText
    QInputDialog.getMultiLineText = staticmethod(lambda *a, **k: (core.kit_text(seed), True))
    try:
        d.use_kit()
    finally:
        QInputDialog.getMultiLineText = real
    want = core.fingerprint(core._crypto().public_key(seed).hex())
    check(d.kit_fp.text().endswith(want), f"the window shows the kit's key ({d.kit_fp.text()[-20:]!r})")
    d.close()


# ---- layer groups and layout pictures --------------------------------------------------------------------------------
def group_keys():
    from biruni.vault import catalog

    p = QgsProject.instance()
    root = p.layerTreeRoot()
    a = root.addGroup("Roads")
    a.addGroup("Old")
    root.addGroup("Roads")

    def keys():
        out = []
        stack = catalog.tree_entry(p.layerTreeRoot(), p)
        while stack:
            e = stack.pop()
            out.append(e.key)
            stack += e.children or []
        return sorted(out)

    first = keys()
    keep = [root.children() for _ in range(50)]        # other wrappers, other id()s
    check(first == keys() and len(set(first)) == 3, f"a group keeps its key between rebuilds ({first})")
    del keep
    p.clear()


LAYOUT = """
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, sys.argv[1])
from qgis.core import QgsApplication, QgsPrintLayout, QgsProject, QgsReadWriteContext
from qgis.PyQt.QtXml import QDomDocument
app = QgsApplication([], True); app.initQgis()
from biruni.vault import thumbs
lay = QgsPrintLayout(QgsProject.instance())
doc = QDomDocument(); doc.setContent(open(sys.argv[2], encoding="utf-8").read())
lay.readLayoutXml(doc.documentElement(), doc, QgsReadWriteContext())
print("STAMP", thumbs.layout_stamp(lay), flush=True)
os._exit(0)
"""


def layout_pictures():
    from qgis.PyQt.QtXml import QDomDocument

    from biruni.vault import thumbs

    lay = QgsPrintLayout(QgsProject.instance())
    lay.initializeDefaults()
    lay.setName("A")
    label = QgsLayoutItemLabel(lay)
    label.setText("one")
    lay.addLayoutItem(label)
    one = thumbs.layout_stamp(lay)
    check(one == thumbs.layout_stamp(lay), "the same layout has the same picture name")
    doc = QDomDocument()
    doc.appendChild(lay.writeXml(doc, QgsReadWriteContext()))
    xml = os.path.join(TMP, "lay.xml")
    open(xml, "w", encoding="utf-8").write(doc.toString())
    script = os.path.join(TMP, "stamp.py")
    open(script, "w", encoding="utf-8").write(LAYOUT)
    out = []
    for _ in range(2):
        r = subprocess.run([sys.executable, script, os.path.join(HERE, "..", "app", "plugins"), xml],
                           capture_output=True, text=True, timeout=120)
        out += [ln.split()[1] for ln in r.stdout.splitlines() if ln.startswith("STAMP")]
    check(len(out) == 2 and out[0] == out[1], f"…also at another start ({[o[:8] for o in out]})")
    label.setText("two")
    check(one != thumbs.layout_stamp(lay), "editing an item gives a new picture name")


# ---- the time machine ------------------------------------------------------------------------------------------------
def time_machine():
    from biruni.team import timemachine

    class Store:
        _lock = threading.Lock()

        class con:
            @staticmethod
            def execute(*a):
                class R:
                    @staticmethod
                    def fetchall():
                        return [(time.time() - 100,)]
                return R()

        def _rows(self, *a):
            return []

    class Canvas:
        def refresh(self):
            pass

    class Iface:
        def mapCanvas(self):
            return Canvas()

    p = QgsProject.instance()
    lyr = QgsVectorLayer("Point?crs=EPSG:4326&field=n:int", "Shared", "memory")
    p.addMapLayer(lyr)

    class Node:
        layers = {"L1": lyr}
        store = Store()

    tm = timemachine.TimeMachine(None, Node(), Iface())
    tm.set_ts(time.time() - 200)
    ghost = tm.ghost.id()
    path = os.path.join(TMP, "p.qgs")
    p.write(path)
    text = open(path, encoding="utf-8").read()
    check(ghost not in text, "a save while the past is shown leaves the past layer out of the file")
    again = QgsProject()
    again.read(path)
    node = again.layerTreeRoot().findLayer(lyr.id())
    check(node is not None and node.isVisible() and len(again.mapLayers()) == 1,
          "…and the shared layer is saved as shown")
    check(tm.ghost is not None and not p.layerTreeRoot().findLayer(lyr.id()).isVisible(), "the screen stays as it was")
    Node.layers = {}
    p.clear()
    tm.done(0)
    check(tm.hidden is None and tm.ghost is None, "closing it after the map was closed does not fail")


for f in (slow_room, kit_without_room, group_keys, layout_pictures, time_machine):
    if len(sys.argv) < 2 or f.__name__ in sys.argv[1:]:
        section(f)
print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
