r"""The joins between the parts of the Vehicles panel: the office's types reach the per-type speed limits and the replay,
the newest part of a trail reaches the moving vehicle's icon (and only a copy is changed), and the Excel report carries
the types and the place visits once places are set.

Run:  engine\bin\python-qgis.bat tests\test_fleet_wiring.py
"""
import os
import shutil
import tempfile
import time

from fleet_a_harness import DEVS, FakeFP, check, eight, finish, make_plugin, settle

from qgis.PyQt.QtCore import Qt  # noqa: E402

from biruni.field_photos.shift_tracks import TrackStore  # noqa: E402
from biruni.fleet import appearance as AP  # noqa: E402
from biruni.fleet import dock as D  # noqa: E402
from biruni.fleet import model as M  # noqa: E402
from biruni.fleet import trail as TR  # noqa: E402

work = tempfile.mkdtemp(prefix="biruni_fleet_wiring_")
try:
    # ---- the trail reaches the icon
    book = TR.TrailBook(30)
    t0 = 1_800_000_000_000
    for k in range(6):
        book.feed({"id": "dev-wire-0001", "t": t0 + k * 10_000, "lat": 30.0, "lon": 31.0 + k * 0.001, "st": "m"})
    now = t0 + 60_000
    before = book.buckets("dev-wire-0001", now)
    v = {"dev": "dev-wire-0001", "lat": 30.0, "lon": 31.0062, "status": "moving", "color": "#1F77B4"}
    items = TR.trail_items(book, [v], now)
    newest = items[("dev-wire-0001", 0)][0][-1]
    check(newest[-1] == (31.0062, 30.0), "the newest line ends at the moving vehicle's icon")
    check(book.buckets("dev-wire-0001", now) == before, "the book keeps only what was confirmed")
    far = dict(v, lon=31.5)
    check(TR.trail_items(book, [far], now)[("dev-wire-0001", 0)][0][-1][-1] != (31.5, 30.0), "an icon far away is not joined")
    parked = dict(v, status="parked")
    check(TR.trail_items(book, [parked], now)[("dev-wire-0001", 0)][0][-1][-1] != (31.0062, 30.0), "a parked vehicle is not joined")

    # ---- the panel
    plugin = make_plugin()
    folder = os.path.join(work, "photos")
    os.makedirs(folder)
    store = TrackStore(folder)
    now = time.time() * 1000
    eight(M.FleetModel(folder), now, store=store)
    fp = FakeFP(folder, {dv: nm for dv, nm in DEVS})
    if os.path.exists(AP.store_path()):
        os.remove(AP.store_path())
    d = D.FleetDock(plugin)
    d._fp = lambda: fp
    plugin.iface.mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
    d.show()
    settle()
    d.attach(folder)
    settle()
    d.refresh()
    dev1 = DEVS[0][0]
    d.look.set_look([dev1], "truck", "#D62728")
    check(d.model.engine.types.get(dev1) == "truck", "the type reaches the per-type speed limits")
    check(d.replay.types.get(dev1) == "truck" and d.replay.colors.get(dev1) == "#D62728", "and the replay")
    d.shutdown()
    d2 = D.FleetDock(plugin)
    d2._fp = lambda: fp
    d2.attach(folder)
    check(d2.model.engine.types.get(dev1) == "truck", "after a restart too")

    # ---- the report: types always, visits once there are places
    import openpyxl

    day = M.FleetModel.today()
    d2.date.setDate(d2.date.date())
    p1 = d2.export_excel(os.path.join(work, "a.xlsx"))
    wb = openpyxl.load_workbook(p1)
    check("زيارات الأماكن" not in wb.sheetnames, f"no places: no visits sheet ({wb.sheetnames})")
    heads = [c.value for c in wb.worksheets[0][1]]
    check("النوع" in heads, f"the summary has the type ({heads})")
    v8 = d2.model.views(now)
    lo = min(x["lon"] for x in v8 if x["lon"] is not None) - 0.05
    hi = max(x["lon"] for x in v8 if x["lon"] is not None) + 0.05
    la = min(x["lat"] for x in v8 if x["lat"] is not None) - 0.05
    lb = max(x["lat"] for x in v8 if x["lat"] is not None) + 0.05
    wkt = f"POLYGON(({lo} {la},{hi} {la},{hi} {lb},{lo} {lb},{lo} {la}))"
    d2.set_places([{"id": "p1", "name": "Yard", "wkt": wkt, "r": 0}])
    p2 = d2.export_excel(os.path.join(work, "b.xlsx"))
    wb2 = openpyxl.load_workbook(p2)
    check("زيارات الأماكن" in wb2.sheetnames, f"with a place: the visits sheet ({wb2.sheetnames})")
    d2.shutdown()
finally:
    shutil.rmtree(work, ignore_errors=True)
finish()
