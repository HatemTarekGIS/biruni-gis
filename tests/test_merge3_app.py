r"""The whole program bringing work back (WP-I), from its real buttons, in English and Arabic: a Diwan copy and a
QField field copy are sent out, both the copy and the main file are changed, the copy is brought back, the question
is answered, the changes are applied and undone. Pictures go to the folder in SHOTS, when it is set.

Only the system's file choosers and yes/no boxes are answered by the test (they would wait for a person).

Run:  engine\bin\python-qgis.bat tests\test_merge3_app.py   (a hidden Windows desktop, an empty profile)
"""
import os
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts", "dev"))
from hidden_app import run_biruni  # noqa: E402

INNER = r'''
import glob, json, os, traceback, time, sys
import qgis.utils
from osgeo import ogr
from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry, QgsProject,
                       QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (QAbstractButton, QApplication, QDockWidget, QFileDialog, QInputDialog, QLabel,
                                 QMessageBox)

R = {"errors": [], "steps": [], "messages": [], "boxes": []}
SHOTS = os.environ.get("BG_SHOTS", "")
WORK = os.environ["BG_WORK"]


def hook(kind, value, tb):
    R["errors"].append("".join(traceback.format_exception(kind, value, tb))[-1200:])


def say():
    with open(os.environ["BG_OUT"] + ".tmp", "w", encoding="utf-8") as f:
        json.dump(R, f)
    os.replace(os.environ["BG_OUT"] + ".tmp", os.environ["BG_OUT"])


def spin(seconds):
    end = time.time() + seconds
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.005)


def until(what, label, seconds=40):
    end = time.time() + seconds
    while time.time() < end:
        got = what()
        if got:
            return got
        spin(0.05)
    boxes = [(type(w).__name__, w.windowTitle()) for w in QApplication.topLevelWidgets() if w.isVisible()]
    raise AssertionError(f"waited in vain for {label}; windows {boxes}")


def check(cond, msg):
    R["steps"].append([bool(cond), msg])


def shot(widget, name):
    spin(0.4)
    if SHOTS:
        widget.grab().save(os.path.join(SHOTS, name + ".png"))


def table(name, count=8):
    path = os.path.join(WORK, name + ".gpkg")
    mem = QgsVectorLayer("Polygon?crs=EPSG:32636&field=owner:string(40)&field=n:integer", name, "memory")
    rows = []
    for i in range(count):
        x, y = 330000 + (i % 4) * 60, 3300000 + (i // 4) * 60
        f = QgsFeature(mem.fields())
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({x} {y},{x+50} {y},{x+50} {y+50},{x} {y+50},{x} {y}))"))
        f.setAttributes([f"owner {i}", i])
        rows.append(f)
    mem.dataProvider().addFeatures(rows)
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.layerName = "GPKG", name
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsCoordinateTransformContext(), o)
    return path


def owners(layer):
    return {f["n"]: f["owner"] for f in layer.getFeatures()}


def change(layer, values, save=True):
    """Values of "owner" by parcel number, through the layer's edit session."""
    layer.startEditing()
    at = layer.fields().indexOf("owner")
    for f in list(layer.getFeatures()):
        if f["n"] in values:
            layer.changeAttributeValue(f.id(), at, values[f["n"]])
    if save:
        assert layer.commitChanges(), layer.commitErrors()


def change_file(path, name, values):
    lyr = QgsVectorLayer(f"{path}|layername={name}", "copy", "ogr")
    assert lyr.isValid(), path
    change(lyr, values)


def go():
    try:
        sys.excepthook = hook
        QgsApplication.messageLog().messageReceived.connect(
            lambda m, t, level, *a: int(getattr(level, "value", level)) in (1, 2) and R["messages"].append([t, m[:300]]))
        from biruni.commands import CATALOG
        from biruni.i18n import tr

        plugin = qgis.utils.plugins["biruni"]
        extra = os.environ.get("MERGE3_STRINGS", "")      # new texts not yet merged into i18n
        if extra and tr("Cancel") != "Cancel":
            from biruni import i18n

            with open(extra, encoding="utf-8") as f:
                i18n._strings.update(json.load(f)["ar"])
        iface = qgis.utils.iface
        window = iface.mainWindow()
        window.resize(1600, 900)
        spin(1)

        def note(_parent, title, text, *a):
            R["boxes"].append([title, text[:400]])
            return QMessageBox.StandardButton.Ok

        QMessageBox.warning = staticmethod(note)
        QMessageBox.information = staticmethod(note)
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)

        def button(parent, text):
            found = [b for b in parent.findChildren(QAbstractButton) if b.text().replace("&", "") == text]
            assert found, (f"no button {text!r}", sorted({b.text() for b in parent.findChildren(QAbstractButton)})[:60])
            return found[0]

        def ribbon(cid):
            flat = lambda t: " ".join(t.replace("&", "").split())     # a small button writes its label on one line
            label = flat(tr(CATALOG[cid].label))
            found = [b for b in window.findChildren(QAbstractButton) if flat(b.text()) == label]
            if not found:                  # the old sharing buttons are in the arrow beside their door
                from qgis.PyQt.QtWidgets import QMenu

                from biruni import sharing_ui
                from biruni.sharing_ui import registry

                door = next((d for d in ("field", "team", "client") if cid in registry.commands(d)), "")
                assert door, f"{cid} is neither on the ribbon nor behind a door"
                menu = QMenu(window)
                sharing_ui.old_menu(plugin, door, menu)
                rows, queue = [], [menu]
                while queue:
                    for act in queue.pop().actions():
                        queue.append(act.menu()) if act.menu() else rows.append(act)
                hit = [act for act in rows if flat(act.text()) == label]
                assert hit, (f"{cid} {label!r} is not in the arrow of {door}", [flat(act.text()) for act in rows])
                hit[0].setParent(window)
                return type("Row", (), {"click": staticmethod(hit[0].trigger)})
            assert found, (f"no ribbon button {cid} {label!r}", sorted({flat(b.text()) for b in
                           window.findChildren(QAbstractButton)})[:200])
            return found[0]

        def merge_window(old=None):
            def got():
                w = getattr(plugin, "_merge_window", None)
                return w if w is not None and w is not old and w.isVisible() else None
            w = until(got, "the merge window")
            until(lambda: w.done_writing or w.apply_button.isVisible(), "the comparison")
            spin(1)
            return w

        def answer(w, choice, at=0):
            card = until(lambda: w.questions.cards(), "a question")[at]
            QTest.mouseClick(card, Qt.MouseButton.LeftButton)
            spin(0.5)
            picked = next(b for b in card.buttons if b.choice == choice)
            picked.click()
            spin(0.5)

        def apply(w, name):
            until(lambda: w.apply_button.isEnabled(), "apply enabled")
            w.apply_button.click()
            until(lambda: w.done_writing, "the write; banner " + w.banner.text())
            shot(w, name)

        def said(w):
            return " | ".join(x.text() for x in w.findChildren(QLabel) if x.isVisible() and x.text())

        # ---- road 1: a Diwan copy ------------------------------------------------------------------------------
        main = table("parcels")
        layer = QgsVectorLayer(main + "|layername=parcels", "Parcels", "ogr")
        QgsProject.instance().addMapLayer(layer)
        iface.setActiveLayer(layer)
        iface.mapCanvas().setExtent(layer.extent().buffered(40))
        ribbon("diwan").click()
        panel = until(lambda: window.findChild(QDockWidget, "BiruniDiwan"), "the Diwan panel")
        spin(0.5)
        panel.enable_btn.click()
        until(lambda: not panel.enable_btn.isVisible(), "the Diwan on")
        copy = os.path.join(WORK, "parcels copy.gpkg")
        QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (copy, ""))
        QInputDialog.getText = staticmethod(lambda *a, **k: ("Survey team", True))
        button(panel, tr("Export with identities…")).click()
        until(lambda: os.path.isfile(copy + ".diwan.json") and not panel.out_copies.isHidden(), "the copy")
        shot(panel, "d1_panel_copy_out")
        area = panel.widget()
        area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
        shot(panel, "d1_panel_bottom")
        check(area.widget().width() <= area.viewport().width(),
              f"Diwan panel: nothing is cut at the side ({area.widget().width()} in {area.viewport().width()})")
        area.verticalScrollBar().setValue(0)

        change_file(copy, "parcels", {1: "copy 1", 2: "copy 2"})
        change(layer, {2: "office 2", 3: "office 3"})
        spin(1)
        QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (copy, ""))
        button(panel, tr("Bring back an edited copy…")).click()
        w = merge_window()
        shot(w, "d2_compared")
        shot(window, "d2_window")
        check(w.open_questions() == 1 and w.change_count() == 1, f"Diwan: one change, one question ({said(w)})")
        answer(w, "theirs")
        shot(w, "d3_answered")
        check(w.open_questions() == 0 and w.change_count() == 2, f"Diwan: answered ({w.apply_button.text()})")
        apply(w, "d4_applied")
        layer.reload()
        got = owners(layer)
        check((got[1], got[2], got[3]) == ("copy 1", "copy 2", "office 3"), f"Diwan: applied {got}")
        w.undo_button.click()
        u = merge_window(w)
        shot(u, "d5_undo")
        apply(u, "d6_undone")
        layer.reload()
        got = owners(layer)
        check((got[1], got[2], got[3]) == ("owner 1", "office 2", "office 3"), f"Diwan: undone {got}")
        u.close()
        w.close()
        button(panel, tr("What came back")).click()
        rec = until(lambda: getattr(panel, "record_window", None), "the record")
        shot(rec, "d7_record")
        check(len(rec.cards) >= 1, f"Diwan: the record lists the run ({said(rec)})")
        rec.close()
        plugin.theme.set_mode("dark")
        spin(1)
        panel.refresh()
        shot(panel, "d8_panel_dark")
        button(panel, tr("Bring back an edited copy…")).click()
        w = merge_window(w)
        shot(w, "d9_again_dark")
        w.close()
        plugin.theme.set_mode("light")

        # ---- a question left for later, answered from the panel ----------------------------------------------
        change_file(copy, "parcels", {4: "copy 4"})
        change(layer, {4: "office 4"})
        spin(1)
        button(panel, tr("Bring back an edited copy…")).click()
        w = merge_window(w)
        until(lambda: w.apply_button.isEnabled(), "keep for later enabled")
        w.apply_button.click()
        until(lambda: w.done_writing, "the write")
        w.close()
        spin(0.5)
        spin(0.5)
        check(panel.waiting_button.isVisible(), f"Diwan panel: a question waits ({panel.waiting_button.text()})")
        area.ensureWidgetVisible(panel.waiting_button)
        shot(panel, "d10_panel_waiting")
        panel.waiting_button.click()
        rec = until(lambda: getattr(panel, "record_window", None), "the record")
        until(lambda: getattr(rec, "answer_buttons", None), "the waiting card")
        shot(rec, "d11_record_waiting")
        rec.answer_buttons[0].button.click()
        w = merge_window(w)
        shot(w, "d12_waiting_question")
        asked = len(w.questions.cards())
        for i in range(asked):
            answer(w, "theirs", min(i, len(w.questions.cards()) - 1))
        R["steps"][-1][1] += f" [{asked} asked, {w.open_questions()} left]"
        apply(w, "d13_waiting_applied")
        layer.reload()
        got = owners(layer)
        check(got[4] == "copy 4", f"Diwan: the waiting answer was written ({got})")
        spin(1)
        check(not panel.waiting_button.isVisible(), "Diwan panel: nothing waits any more, without a refresh asked")
        w.close()
        rec.close()
        panel.close()

        # ---- road 3: a QField field copy -----------------------------------------------------------------------
        QgsProject.instance().clear()
        roads = table("sites")
        sites = QgsVectorLayer(roads + "|layername=sites", "Sites", "ogr")
        QgsProject.instance().addMapLayer(sites)
        iface.setActiveLayer(sites)
        iface.mapCanvas().setExtent(sites.extent().buffered(40))
        QgsProject.instance().write(os.path.join(WORK, "sites.qgz"))
        import biruni.share.qfield_dialog as qd

        qd.QDesktopServices = type("NoExplorer", (), {"openUrl": staticmethod(lambda *a: True)})
        out = os.path.join(WORK, "field")

        def in_dialog(cls, work):
            def step():
                d = QApplication.activeModalWidget()
                if not isinstance(d, cls):
                    QTimer.singleShot(200, step)
                    return
                try:
                    work(d)
                except Exception:
                    R["errors"].append(traceback.format_exc()[-1200:])
                    d.reject()
            QTimer.singleShot(400, step)

        def send(d):
            d.out.edit.setText(out)
            shot(d, "q1_send")
            d.ok.click()

        in_dialog(qd.SendToFieldDialog, send)
        ribbon("qfield_send").click()
        until(lambda: glob.glob(os.path.join(out, "*", "*.gpkg")), "the field copy")
        field = os.path.dirname(glob.glob(os.path.join(out, "*", "*.gpkg"))[0])
        gpkg = glob.glob(os.path.join(field, "*.gpkg"))[0]
        ds = ogr.Open(gpkg)
        name = [ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount())
                if ds.GetLayer(i).GetName().lower().startswith("sites")][0]
        ds = None
        change_file(gpkg, name, {1: "field 1", 2: "field 2"})
        change(sites, {2: "office 2", 3: "office 3"})

        def bring(d):
            d.path.setText(field)
            shot(d, "q2_back_dialog")
            button(d, tr("Compare")).click()

        before = getattr(plugin, "_merge_window", None)
        in_dialog(qd.BringBackDialog, bring)
        ribbon("qfield_back").click()
        w = merge_window(before)
        shot(w, "q3_compared")
        shot(window, "q3_window")
        check(w.open_questions() == 1 and w.change_count() == 1, f"QField: one change, one question ({said(w)})")
        answer(w, "theirs")
        apply(w, "q4_applied")
        got = owners(sites)
        check((got[1], got[2], got[3]) == ("field 1", "field 2", "office 3") and sites.isModified(),
              f"QField: applied into the edit session {got}")
        w.close()
        assert sites.commitChanges(), sites.commitErrors()
        iface.setActiveLayer(sites)
        ribbon("returns_record").click()
        rec = until(lambda: getattr(plugin, "_merge_record", None) or next(
            (x for x in QApplication.topLevelWidgets() if type(x).__name__ == "RecordWindow" and x.isVisible()), None),
            "What came back")
        shot(rec, "q5_record")
        check(len(rec.cards) == 1 and rec.cards[0].button is not None, f"QField: the run is listed ({said(rec)})")
        rec.cards[0].button.click()
        u = merge_window(w)
        shot(u, "q6_undo")
        apply(u, "q7_undone")
        got = owners(sites)
        check((got[1], got[2], got[3]) == ("owner 1", "office 2", "office 3"), f"QField: undone {got}")
        u.close()
        rec.close()
        if sites.isEditable():
            sites.commitChanges()
    except Exception:
        R["errors"].append(traceback.format_exc()[-2500:])
        try:
            shot(qgis.utils.iface.mainWindow(), "failed")
        except Exception:
            pass
    for w in QApplication.topLevelWidgets():
        if w.isVisible() and w is not qgis.utils.iface.mainWindow() and hasattr(w, "reject"):
            w.reject()
    for layer in QgsProject.instance().mapLayers().values():
        if isinstance(layer, QgsVectorLayer) and layer.isEditable():
            layer.rollBack()
    QgsProject.instance().clear()
    QgsProject.instance().setDirty(False)
    say()
    QApplication.instance().quit()


qgis.utils.iface.initializationCompleted.connect(lambda: QTimer.singleShot(4000, go))
'''

for lang in ("en", "ar"):
    with tempfile.TemporaryDirectory(prefix="biruni_back_", ignore_cleanup_errors=True) as base:
        env = {}
        for name in ("APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
            env[name] = os.path.join(base, name.lower())
            os.makedirs(env[name], exist_ok=True)
        env["BG_WORK"] = os.path.join(base, "work")
        os.makedirs(env["BG_WORK"])
        profile = os.path.join(base, "profile")
        ini = os.path.join(profile, "profiles", "default", "QGIS")
        os.makedirs(ini)
        with open(os.path.join(ini, "QGIS4.ini"), "w") as f:
            f.write(f"[locale]\noverrideFlag=true\nuserLocale={lang}\n")
        if os.environ.get("SHOTS"):
            env["BG_SHOTS"] = os.path.join(os.path.abspath(os.environ["SHOTS"]), lang)
            os.makedirs(env["BG_SHOTS"], exist_ok=True)
        R, shown = run_biruni(INNER, timeout=280, env=env, profile=profile)
    print(lang, "exit", R.get("exit_code"), flush=True)
    for ok, msg in R.get("steps", []):
        print(("PASS " if ok else "FAIL ") + msg, flush=True)
    for key in ("boxes", "errors", "error"):
        if R.get(key):
            print(key, R[key], flush=True)
    merge = [m for t, m in R.get("messages", []) if "merge3" in m or "Traceback" in m]
    if merge:
        print("log", merge[:6], flush=True)
    assert not shown, f"windows reached the screen: {shown}"
    assert not R.get("errors") and not R.get("error"), "errors"
    assert len(R["steps"]) == 13 and all(ok for ok, _m in R["steps"]), R["steps"]
print("ALL PASS")
