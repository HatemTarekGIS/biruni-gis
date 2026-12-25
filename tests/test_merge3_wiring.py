r"""The merge engine as the program uses it (WP-I): the Diwan panel's export, bring back, record, undo and forget;
the export in one transaction; a field package without personal columns and the "already applied" mark both ways; the
field writer all or nothing; a member's value replaced through the host's stream; the bounded list of loss records;
the team panel's cards for "newest save wins"; the settings row.

Run:  engine\bin\python-qgis.bat tests\test_merge3_wiring.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import app, check, done, diwan_file, edit_copy, main_rows, section, square_wkt, work  # noqa

import glob  # noqa: E402
import json  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from osgeo import ogr  # noqa: E402
from qgis.core import (QgsCoordinateTransformContext, QgsFeature, QgsFeedback, QgsGeometry, QgsProject,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import QObject, pyqtSignal  # noqa: E402
from qgis.PyQt.QtWidgets import QFileDialog, QInputDialog, QMainWindow, QMessageBox  # noqa: E402

from biruni import merge3  # noqa: E402
from biruni.diwan import dock as ddock, live  # noqa: E402
from biruni.diwan.store import Diwan, DiwanError  # noqa: E402
from biruni.merge3 import doors, record, ticket  # noqa: E402
from biruni.merge3.roads import diwan_road, qfield_road, room  # noqa: E402
from biruni.share import columns, qfield  # noqa: E402


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.02)
    return until() if until is not None else True


class Bar:
    said = []

    def pushSuccess(self, _title, text, *_a):  # noqa: N802
        Bar.said.append(text)

    pushInfo = pushWarning = pushSuccess

    def pushMessage(self, _title, text, *_a, **_k):  # noqa: N802
        Bar.said.append(text)


class Iface(QObject):
    currentLayerChanged = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.mw = QMainWindow()
        self.canvas = QgsMapCanvas(self.mw)
        self.mw.setCentralWidget(self.canvas)
        self.active = None

    def mainWindow(self):  # noqa: N802
        return self.mw

    def mapCanvas(self):  # noqa: N802
        return self.canvas

    def messageBar(self):  # noqa: N802
        return Bar()

    def activeLayer(self):  # noqa: N802
        return self.active


class Plugin:
    def __init__(self):
        from biruni.theme import ThemeManager

        self.iface, self.toolbox = Iface(), None
        self.theme = ThemeManager(self.iface.mw)
        self.theme.set_mode("light")


warnings = []
keep = []       # projects and layers of a part stay alive: the program's own live as long as its window
QMessageBox.warning = staticmethod(lambda _p, _t, text, *a: warnings.append(text))
QMessageBox.information = staticmethod(lambda _p, _t, text, *a: warnings.append(text))

FIELDS = (("owner", ogr.OFTString), ("n", ogr.OFTInteger))


def parcels(name, count=6):
    return diwan_file(name, ogr.wkbPolygon, [(square_wkt(500000 + 20 * i, 2700000), {"owner": f"o{i}", "n": i})
                                             for i in range(count)], FIELDS)


def owners(path, table="t"):
    ds = ogr.Open(path)
    return {f.GetField("n"): f.GetField("owner") for f in ds.GetLayerByName(table)}


def set_owner(n, value):
    def fn(lyr):
        for f in lyr:
            if f.GetField("n") == n:
                f.SetField("owner", value)
                lyr.SetFeature(f)
    return fn


# ---- the Diwan panel ----------------------------------------------------------------------------------------------
def panel_round():
    main = parcels("panel")
    lyr = QgsVectorLayer(main + "|layername=t", "Parcels", "ogr")
    QgsProject.instance().addMapLayer(lyr)
    plugin = Plugin()
    plugin.iface.active = lyr
    panel = ddock.DiwanDock(plugin)
    copy = os.path.join(work, "panel_copy.gpkg")
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (copy, ""))
    QInputDialog.getText = staticmethod(lambda *a, **k: ("Survey team", True))
    Bar.said = []
    panel.export()
    check(pump(30, lambda: Bar.said), f"the export button writes the copy and says so ({Bar.said or warnings})")
    out = ticket.list_out(main)
    check(len(out) == 1 and out[0].to == "Survey team" if out else False, f"one copy is out, for whom: {out}")
    panel.refresh()
    check(len(out) == 1 and not panel.out_copies.isHidden(), "the panel lists the copy that is out")

    edit_copy(copy, set_owner(1, "from the copy"), "t")
    edit_copy(main, set_owner(2, "from the office"), "t")
    with Diwan(main) as d:
        d.reconcile("t", "office", "biruni")
    QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (copy, ""))
    panel.bring_back()
    win = panel.merge_window
    check(pump(30, lambda: win.plans and win.apply_button.isEnabled()), "the window opens and can apply")
    check(win.change_count() == 1 and win.open_questions() == 0, f"one change, no question ({win.change_count()})")
    win.apply_button.click()
    check(pump(30, lambda: win.done_writing), f"applied ({win.banner.text()}) {warnings}")
    got = owners(main)
    check(got[1] == "from the copy" and got[2] == "from the office", f"both sides are kept ({got})")
    check(not win.undo_button.isHidden(), "undo is offered")

    panel.open_returns()
    rec = panel.record_window
    pump(2, lambda: rec is not None and rec.cards)
    check(rec is not None and len(rec.cards) == 1, "What came back lists the run")
    rec.cards[0].button.click()
    undo = rec.child
    check(pump(30, lambda: undo.plans and undo.apply_button.isEnabled()), "the undo opens in the same window")
    undo.apply_button.click()
    check(pump(30, lambda: undo.done_writing), "the undo is applied")
    rec.load()
    pump(1)
    check([c.button is not None for c in rec.cards] == [True, False] and
          [x.is_undo for x in record.runs(main)] == [True, False], "the undo is listed as an undo")
    got = owners(main)
    check(got[1] == "o1" and got[2] == "from the office", f"undo takes back the copy's change only ({got})")

    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    panel.refresh()
    second = os.path.join(work, "panel_copy2.gpkg")
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (second, ""))
    Bar.said = []
    panel.export()
    pump(30, lambda: Bar.said)
    QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (second, ""))
    edit_copy(second, set_owner(3, "again"), "t")
    panel.bring_back()
    held = panel.merge_window
    pump(30, lambda: held.plans and held.apply_button.isEnabled())
    ident = next(i.id for i in ticket.list_out(main) if i.copy == "panel_copy2.gpkg")
    warnings.clear()
    panel.forget_copy(ident)
    check(any("Close that window" in w for w in warnings) and any(i.id == ident for i in ticket.list_out(main)),
          f"a copy open in the window is not forgotten silently ({warnings})")
    held.close()
    pump(1)
    for info in ticket.list_out(main):
        panel.forget_copy(info.id)
    check(ticket.list_out(main) == [] and panel.out_copies.isHidden(), f"Forget removes the copy from the list ({ticket.list_out(main)}, {panel.out_copies.isHidden()}, {warnings})")

    merge3.set_enabled("diwan", False)
    Bar.said = []
    panel.export()
    check(pump(10, lambda: Bar.said) and ticket.list_out(main) == [], "the previous way exports and makes no ticket")
    merge3.set_enabled("diwan", True)
    for w in (win, undo, rec):
        w.close()
    panel.shutdown()
    QgsProject.instance().removeAllMapLayers()


def export_transaction():
    main = parcels("big", 5000)
    out = os.path.join(work, "big_copy.gpkg")
    with Diwan(main) as d:
        check(d.export("t", out) == 5000, "5,000 features exported")
        before = os.path.getmtime(out), os.path.getsize(out)
        stopped = QgsFeedback()
        stopped.cancel()
        try:
            d.export("t", out, feedback=stopped)
            check(False, "a cancelled export raises")
        except DiwanError as e:
            check("Cancelled" in str(e), f"a cancelled export says so ({e})")
    check((os.path.getmtime(out), os.path.getsize(out)) == before and len(main_rows(out)) == 5000,
          "the older copy of that name stays whole")


# ---- field packages ------------------------------------------------------------------------------------------------
def field_project(name, mark=(), layers=1):
    folder = os.path.join(work, name)
    os.makedirs(folder)
    prj = QgsProject()
    made = []
    for i in range(layers):
        mem = QgsVectorLayer("Point?crs=EPSG:32637&field=name:string(20)&field=phone:string(20)", "m", "memory")
        f = QgsFeature(mem.fields())
        f.setAttributes([f"P{i}", "0500000000"])
        f.setGeometry(QgsGeometry.fromWkt(f"POINT({500000 + i} 2700000)"))
        mem.dataProvider().addFeatures([f])
        path = os.path.join(folder, f"l{i}.gpkg")
        o = QgsVectorFileWriter.SaveVectorOptions()
        o.driverName, o.layerName = "GPKG", f"l{i}"
        QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsCoordinateTransformContext(), o)
        lyr = QgsVectorLayer(f"{path}|layername=l{i}", f"l{i}", "ogr")
        columns.set_marks(lyr, {n: True for n in mark})
        prj.addMapLayer(lyr)
        made.append(lyr)
    prj.write(os.path.join(folder, name + ".qgz"))
    keep.append((prj, made))
    out = qfield.package_for_qfield(prj, os.path.join(folder, "out"))
    return prj, made, out


def field_tables(out):
    """{table: [column]} and {table: the layer to edit} of the package's GeoPackage."""
    path = glob.glob(os.path.join(out, "*.gpkg"))[0]
    ds = ogr.Open(path)
    names = [ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount())]
    ds = None
    return path, {n: QgsVectorLayer(f"{path}|layername={n}", n, "ogr") for n in names if n.startswith("l")}


def change_field(out, value):
    for lyr in field_tables(out)[1].values():
        lyr.startEditing()
        for f in lyr.getFeatures():
            lyr.changeAttributeValue(f.id(), lyr.fields().indexOf("name"), value)
        assert lyr.commitChanges(), lyr.commitErrors()


def personal():
    prj, layers, out = field_project("personal", mark=("phone",))
    path, tables = field_tables(out)
    check(all("phone" not in t.fields().names() and "name" in t.fields().names() for t in tables.values()),
          f"a column marked personal does not go to the field ({[t.fields().names() for t in tables.values()]})")
    with open(path, "rb") as fh:
        check(b"0500000000" not in fh.read(), "and its values are nowhere in the file")
    with open(os.path.join(out, qfield.MANIFEST), encoding="utf-8") as fh:
        check('"phone"' not in fh.read(), "the manifest does not name it")
    change_field(out, "field")
    plans = qfield_road.plan_return(prj, out, os.path.join(work, "p_spool_" + str(len(os.listdir(work)))))
    qfield_road.apply_return(prj, list(plans))
    f = next(layers[0].getFeatures())
    check(f["name"] == "field" and f["phone"] == "0500000000", "bringing it back leaves the personal value")
    plans.close()


def marks_both_ways():
    prj, layers, out = field_project("marks")
    change_field(out, "field")
    diff = qfield.compare_field_copy(prj, out)
    check(not diff.already_applied(), "not applied yet")
    plugin = Plugin()
    totals = []
    win = doors.qfield_return(plugin, prj, out, totals.append)
    check(pump(20, lambda: win.apply_button.isEnabled()), "the window of a field copy can apply")
    win.apply_button.click()
    check(pump(20, lambda: win.done_writing) and totals, f"applied into the layers ({win.banner.text()})")
    again = qfield.compare_field_copy(prj, out)
    check(again.digest == diff.digest and again.already_applied(),
          "the previous way knows this copy was applied by the new one")
    win.close()
    layers[0].rollBack()


def all_or_nothing():
    prj, layers, out = field_project("atomic", layers=2)
    change_field(out, "field")
    plans = qfield_road.plan_return(prj, out, os.path.join(work, "a_spool"))
    check(len(plans) == 2, f"two layers ({len(plans)})")
    plugin = Plugin()
    write = doors.qfield_writer(plugin, prj)
    real, calls = qfield_road.apply_return, []

    def fails_after_first(project, pairs, feedback=None, **kw):
        real(project, pairs[:1], feedback, **kw)
        calls.append(1)
        raise OSError("disk")

    qfield_road.apply_return = fails_after_first
    try:
        write([(lid, lid, plan) for lid, plan in plans], QgsFeedback())
        check(False, "the failure is passed on")
    except OSError:
        check(True, "the failure is passed on")
    finally:
        qfield_road.apply_return = real
    names = [next(l.getFeatures())["name"] for l in layers]
    check(calls and names == ["P0", "P1"] and not any(l.isEditable() and l.isModified() for l in layers),
          f"nothing of the return is left in the layers ({names})")


# ---- the settings row ----------------------------------------------------------------------------------------------
def setting():
    from biruni.settings_ui import pages_advanced as page

    check(page._previous_return() is False, "off by default")
    page._set_previous_return(True)
    check(page._previous_return() and not any(merge3.enabled(r) for r in merge3.ROADS), "on: every road as before")
    page._set_previous_return(False)
    check(all(merge3.enabled(r) for r in merge3.ROADS), "off again")
    check(any(r.id == "advanced.return_previous" for r in page.PAGES[0].rows), "the row is on the advanced page")


# ---- loss records stay bounded -------------------------------------------------------------------------------------
def bounded():
    from biruni.team.store import Store

    st = Store(os.path.join(work, "trim.sqlite"))
    keep, room.KEEP = room.KEEP, 5
    try:
        for i in range(12):
            st.add_conflict({"uid": f"u{i}{room.LOST}", "layer": "L1", "fid": i, "mode": "lww", "items": []})
            if i < 3:
                st.con.execute("UPDATE conflicts SET resolved=1 WHERE uid=?", (f"u{i}{room.LOST}",))
            room._trim(st)
    finally:
        room.KEEP = keep
    left = st.con.execute("SELECT uid, resolved FROM conflicts ORDER BY id").fetchall()
    check(len(left) == 5 and not any(r for _u, r in left), f"five stay, the answered ones went first ({len(left)})")
    check(st.get("lww_dropped", 0) == 4, f"unanswered ones removed are counted ({st.get('lww_dropped', 0)})")
    st.close()


section(panel_round)
section(export_transaction)
section(personal)
section(marks_both_ways)
section(all_or_nothing)
section(setting)
section(bounded)
done()
