r"""Package R, the panel part: the "Draw trips on the roads" switch of the Trips tab (notice once, remembered), the seventh column,
the note with both lengths and the OpenStreetMap attribution, the drawing, a failure that leaves the trip straight, the cache that
answers a second opening with zero requests, the memory that is emptied when the panel closes, no layer in the project, no file
outside fleet/roadmatch, the retention, the Excel columns and Notes sheet, and the replay along the roads. Arabic, right to left,
light and dark. The network is never used: the transport is a fake made of synthetic streets.

Run:  engine\bin\python-qgis.bat tests\test_fleet_roads_ui.py [folder for pictures]
"""
import json
import os
import shutil
import sys
import tempfile
import time

from fleet_a_harness import FakeFP, check, finish, make_plugin, settle

import roads_synth as S  # noqa: E402

from qgis.core import QgsProject, QgsSettings  # noqa: E402
from qgis.PyQt.QtCore import QDate, Qt  # noqa: E402

from biruni import i18n  # noqa: E402
from biruni.field_photos.shift_tracks import TrackStore  # noqa: E402
from biruni.fleet import dock as D  # noqa: E402
from biruni.fleet import roadcache as RC  # noqa: E402
from biruni.fleet import roadfetch as RF  # noqa: E402
from biruni.fleet import roads_part as RP  # noqa: E402
from biruni.fleet import trips as T  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else None
FRAG = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "roads", "strings_roads.json"))
if os.path.exists(FRAG):
    with open(FRAG, encoding="utf-8") as fh:
        i18n._strings.update(json.load(fh)["ar"])
tr = i18n.tr
HERE = os.path.dirname(os.path.abspath(__file__))
ARABIC = os.path.exists(FRAG)


def pick(table, row):
    """Select a whole row the way a click does."""
    from qgis.PyQt.QtCore import QItemSelectionModel as QSM

    table.selectionModel().select(table.model().index(row, 0), QSM.SelectionFlag.ClearAndSelect | QSM.SelectionFlag.Rows)


def wait(cond, timeout=25.0):
    end = time.time() + timeout
    while time.time() < end:
        settle(0.05)
        if cond():
            return True
    return False


def files_under(root):
    out = set()
    for r, _d, fs in os.walk(root):
        for f in fs:
            out.add(os.path.relpath(os.path.join(r, f), root).replace("\\", "/"))
    return out


# ---- the guard and the fake server
REAL = []


def _guard(*a, **k):
    REAL.append(a)
    raise AssertionError("a REAL network request in a test")


RF.TRANSPORT = _guard
grid = S.Grid(20, 100.0, lat0=30.040, lon0=31.230)
server = S.FakeServer(grid)
RF.GATE = RF.Gate(gap_s=0.0)
RF.TRANSPORT = server

work = tempfile.mkdtemp(prefix="biruni_roads_ui_")
try:
    plugin = make_plugin()
    iface = plugin.iface
    folder = os.path.join(work, "photos")
    os.makedirs(folder)
    store = TrackStore(folder)
    today = QDate.currentDate().toString("yyyy-MM-dd")
    lo, _hi = T.day_bounds(today)
    base = max(lo + 120_000, min(int(time.time() * 1000) - 30 * 60_000, lo + 12 * 3600 * 1000))      # earlier today, so the model knows the vehicles
    A, B, C = "dev-aaaa-0001", "dev-aaaa-0002", "dev-aaaa-0003"
    names = {A: "شاحنة 12 - محمد", B: "Truck 4", C: "ونش 7"}

    def drive(dev, verts, t0, seed, every_s=6):
        pts = S.walk(verts, 60.0, 5.0, seed)
        for r in S.records(grid, pts, t0=t0, every_s=every_s, acc=6.0):
            r.update(id=dev, src="app")
            store.add_pos(r)
        return len(pts)

    drive(A, [(0, 0), (1000, 0), (1000, 800)], base, 1)                 # an L, on the streets
    drive(B, [(200, 100), (200, 900), (1400, 900)], base, 2)
    drive(C, [(100, 0), (900, 0)], base, 3)               # a third one, for the failure cases
    fp = FakeFP(folder, names)
    d = D.FleetDock(plugin)
    d._fp = lambda: fp
    plugin.theme.on_change(d.refresh_theme)
    iface.mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
    d.resize(560, 820)
    d.show()
    settle()
    d.attach(folder)
    settle()
    asked = []
    answer = [False]
    d._ask = lambda text: (asked.append(text), answer[0])[1]
    layers_before = sorted(QgsProject.instance().mapLayers())
    files_before = files_under(work)

    # ---- the tab, the switch off
    d.date.setDate(QDate.currentDate())
    d.tabs.setCurrentIndex(2)
    d.trip_dev.setCurrentIndex(d.trip_dev.findData(A))
    settle(0.2)
    check(d.trip_table.columnCount() == 7 and d.trip_table.isColumnHidden(6) and not d.roads.enabled(), "the table has a seventh column, hidden while the switch is off")
    check(d.roads.switch.text() == tr("Draw trips on the roads") and not d.roads.note.isVisibleTo(d.widget()), "a switch under the date row; no note while it is off")
    check(d.trip_table.rowCount() == 1, f"the vehicle has one trip ({d.trip_table.rowCount()})")
    pick(d.trip_table, 0)
    settle(0.2)
    n_plain = len(d._shown_trip)
    check(n_plain >= 3 and not server.calls, f"switch off: the trip is drawn straight as before ({n_plain} items) and nothing is asked of the network")

    # ---- the notice
    d.roads.set_enabled(True)
    check(len(asked) == 1 and "OpenStreetMap" in asked[0] and not d.roads.enabled() and QgsSettings().value(RP.SETTING_ON, False) in (False, "false"),
          "the first time the notice is shown; declined, the switch stays off and nothing is remembered")
    check(not server.calls, "declining sends nothing")
    answer[0] = True
    d.roads.set_enabled(True)
    check(len(asked) == 2 and d.roads.enabled() and RP.load_on() and RP.notice_seen(), "accepted: the switch is on and remembered")
    d.roads.set_enabled(False)
    d.roads.set_enabled(True)
    check(len(asked) == 2, "the notice is not shown again")
    check(not d.trip_table.isColumnHidden(6) and d.roads.note.isVisibleTo(d.widget()), "the column and the note appear")

    # ---- the day of the chosen vehicle is matched by itself
    ok = wait(lambda: d.trip_table.item(0, 6) is not None and d.trip_table.item(0, 6).text() not in ("", "…"))
    cell = d.trip_table.item(0, 6).text() if d.trip_table.item(0, 6) else ""
    check(ok and len(server.calls) == 1, f"the day is matched in the background with one request ({cell!r}, {len(server.calls)} requests)")
    pick(d.trip_table, 0)
    settle(0.3)
    e = d.roads.matches.get((A, d._trip_rows[0]["t0"]))
    sm = e["summary"] if e else {}
    check(e is not None and sm["grade"] == "road" and sm["share"] > 0.97, f"the trip is on the roads: {sm}")
    true_len = 1800.0
    check(abs(sm.get("road_m", 0) - true_len) < 0.05 * true_len + 40, f"the road length {sm.get('road_m')} m is near the true {true_len:.0f} m")
    km_cell = float(cell.replace("~", "").strip().replace("⁦", "").replace("⁩", ""))
    check(abs(km_cell - sm["road_m"] / 1000.0) < 0.06, f"column 7 shows the road length ({cell!r})")
    txt = d.roads.note.text()
    check("OpenStreetMap contributors" in txt and txt.strip().endswith("(ODbL)"), f"the note ends with the attribution ({txt[-60:]!r})")
    check(f"{sm['road_m'] / 1000.0:.1f}" in txt and f"{sm['straight_m'] / 1000.0:.1f}" in txt, "and gives both lengths: on the roads and straight")
    if ARABIC:
        check("كم" in txt and "الطرق" in txt, "in Arabic")
    check(len(d._shown_trip) >= n_plain + 1, f"the trip is drawn on the roads: {len(d._shown_trip)} items on the map (the measured points are one of them)")
    rbs = [x for x in d._shown_trip if x.__class__.__name__ == "QgsRubberBand"]
    check(len(rbs) >= 2, f"the road line and the measured points are rubber bands ({len(rbs)})")
    check(d.roads.status == "" and sorted(QgsProject.instance().mapLayers()) == layers_before, "no layer was added to the project, no roads layer in the legend")
    req_box = server.calls[0]["box"]
    check(req_box is not None and all(abs(v * 50 - round(v * 50)) < 1e-6 for v in req_box), "the request was a grid rectangle")
    new_files = files_under(work) - files_before
    check(new_files and all(f.startswith("photos/fleet/roadmatch/") for f in new_files), f"the only new files are in fleet/roadmatch ({sorted(new_files)})")
    blob = ""
    for f in new_files:
        with open(os.path.join(work, f), encoding="utf-8") as fh:
            blob += fh.read()
    check("highway" not in blob and "residential" not in blob and "OpenStreetMap contributors" in blob, "the file holds our line and the attribution, none of the road data")
    check(len(d.roads.store) > 20, f"the road data is in memory ({len(d.roads.store)} ways)")

    # ---- pictures: Arabic, right to left, light and dark
    def pictures(tag):
        if not shots:
            return
        os.makedirs(shots, exist_ok=True)
        for mode in ("light", "dark"):
            plugin.theme.set_mode(mode)
            d.tabs.setCurrentIndex(2)
            pick(d.trip_table, 0)
            settle(0.4)
            d.widget().grab().save(os.path.join(shots, f"trips_{tag}_{mode}.png"))
            iface.canvas.setCanvasColor(Qt.GlobalColor.white if mode == "light" else Qt.GlobalColor.black)
            iface.canvas.refresh()
            settle(0.4)
            iface.canvas.grab().save(os.path.join(shots, f"map_{tag}_{mode}.png"))
        plugin.theme.set_mode("light")
        settle(0.2)

    pictures("on_roads")

    # ---- the same trips again: the cache answers, zero requests
    calls = len(server.calls)
    d.roads.store.clear()
    d.roads.matches.clear()
    d.tabs.setCurrentIndex(0)
    d.tabs.setCurrentIndex(2)
    settle(0.3)
    cell2 = d.trip_table.item(0, 6).text() if d.trip_table.item(0, 6) else ""
    check(cell2 == cell and len(server.calls) == calls and len(d.roads.store) == 0, f"the second time the cache answers: the same figure, zero requests, no road data fetched ({cell2!r})")
    pick(d.trip_table, 0)
    settle(0.3)
    check(len(server.calls) == calls and len(d._shown_trip) >= n_plain + 1, "and the trip is drawn from the cache")

    # ---- a failure leaves the trip straight and says so
    d.trip_dev.setCurrentIndex(d.trip_dev.findData(C))
    server.error = RF.FetchError("offline")
    settle(0.2)
    ok = wait(lambda: d.roads.status == "offline")
    pick(d.trip_table, 0)
    settle(0.3)
    check(ok and RP.error_text("offline") in d.roads.note.text(), f"offline: the note says so ({d.roads.note.text()!r})")
    check(d.trip_table.item(0, 6).text() == "-" and len(d._shown_trip) >= n_plain, "the trip is drawn straight and its cell says so")
    check(d.roads.note.text().strip().endswith("(ODbL)"), "the attribution stays")
    n_calls = len(server.calls)
    d.trip_dev.setCurrentIndex(d.trip_dev.findData(B))
    server.error = None
    server.status, server.raw = 429, b"busy"
    wait(lambda: d.roads.status == "busy")
    check(d.roads.status == "busy" and RP.error_text("busy") in d.roads.note.text(), "busy: the note says OpenStreetMap is busy")
    server.status, server.raw = 200, None
    after_busy = len(server.calls)
    d.trip_dev.setCurrentIndex(d.trip_dev.findData(C))
    d.trip_dev.setCurrentIndex(d.trip_dev.findData(B))
    settle(1.0)
    check(len(server.calls) == after_busy, "after a busy answer nothing more is sent for a while (back-off), and the same trip is not asked again")
    RF.GATE = RF.Gate(gap_s=0.0)
    d.roads.failed.clear()
    d.trip_dev.setCurrentIndex(d.trip_dev.findData(C))
    d.trip_dev.setCurrentIndex(d.trip_dev.findData(B))
    ok = wait(lambda: d.trip_table.item(0, 6) is not None and d.trip_table.item(0, 6).text() not in ("", "…", "-"))
    check(ok and len(server.calls) == after_busy + 1, "once the back-off is over, vehicle B is matched with one request")
    check(sorted(QgsProject.instance().mapLayers()) == layers_before, "still no layer in the project")

    # ---- all vehicles: on selection only, plus what the cache holds
    d.trip_dev.setCurrentIndex(0)
    settle(0.5)
    rows = d.trip_table.rowCount()
    texts = [d.trip_table.item(i, 6).text() if d.trip_table.item(i, 6) else None for i in range(rows)]
    n_req = len(server.calls)
    check(rows == 3 and sum(1 for x in texts if x and x not in ("…", "-")) >= 2 and n_req == after_busy + 1,
          f"all vehicles: the trips the cache holds show a length at once, nothing is requested for the rest ({texts})")
    row_new = [i for i, x in enumerate(texts) if x == "…"][0] if "…" in texts else 0
    pick(d.trip_table, row_new)
    ok = wait(lambda: d.roads.status == "" and d.trip_table.item(row_new, 6).text() not in ("", "…", "-"))
    ok = ok and len(server.calls) <= n_req + 1       # one request at most: the road data already in memory may cover it
    check(ok, "choosing a trip that is not known matches it, with one request at most")

    # ---- the memory is emptied when the panel closes
    check(len(d.roads.store) > 0, "the road data is in memory before the panel closes")
    d.close()
    settle(0.2)
    check(len(d.roads.store) == 0 and not d.roads.matches, "closing the panel empties the road data and the matches")
    d.show()
    settle(0.2)

    # ---- retention
    day_old = "2020-01-01"
    os.makedirs(os.path.join(folder, "fleet", "roadmatch", day_old))
    os.makedirs(os.path.join(folder, "tracks", day_old))
    with open(os.path.join(folder, "tracks", day_old, A + ".jsonl"), "w", encoding="utf-8") as fh:
        fh.write("{}\n")
    with open(os.path.join(folder, "fleet", "roadmatch", day_old, A + ".json"), "w", encoding="utf-8") as fh:
        fh.write("{}")
    TrackStore(folder).purge(30)
    check(not os.path.exists(os.path.join(folder, "fleet", "roadmatch", day_old)), "the tracks' purge takes the matched lines of the same day")
    os.makedirs(os.path.join(folder, "fleet", "roadmatch", day_old))
    RC.purge(folder, 30)
    check(not os.path.exists(os.path.join(folder, "fleet", "roadmatch", day_old)) and os.path.isdir(os.path.join(folder, "fleet", "roadmatch")), "and the cache's own purge honours keep_days")

    # ---- Excel
    from openpyxl import load_workbook

    d.trip_dev.setCurrentIndex(d.trip_dev.findData(A))
    wait(lambda: d.trip_table.item(0, 6) is not None and d.trip_table.item(0, 6).text() not in ("", "…"))
    xl = os.path.join(work, "out", "on.xlsx")
    os.makedirs(os.path.dirname(xl))
    check(d.export_excel(xl) == xl, "the report is written with the switch on")
    wb = load_workbook(xl)
    heads = [c.value for c in wb[wb.sheetnames[0]][1]]
    check(tr("On the roads (km, estimated)") in heads and heads.index(tr("On the roads (km, estimated)")) == heads.index(tr("Distance (km)")) + 1, "Summary: the road length follows the distance")
    ws_t = wb[tr("Trips")]
    th = [c.value for c in ws_t[1]]
    k = th.index(tr("On the roads (km, estimated)"))
    check(th[k + 1] == tr("Share on the roads (%)") and th.index(tr("Distance (km)")) + 1 == k, "Trips: the road length and the share follow the distance")
    rows_ = [[c.value for c in r] for r in ws_t.iter_rows(min_row=2)]
    check(any(isinstance(r[k], (int, float)) and r[k] > 1.5 for r in rows_), f"the trip of the vehicle has its road length in Excel ({[r[k] for r in rows_]})")
    check(wb.sheetnames[-1] == tr("Notes"), f"the last sheet is Notes ({wb.sheetnames})")
    notes = " ".join(str(r[0].value) for r in wb[tr("Notes")].iter_rows(min_row=2))
    check("OpenStreetMap contributors" in notes and "openstreetmap.org/copyright" in notes, "and it carries the attribution and the licence")
    d.roads.set_enabled(False)
    xl2 = os.path.join(work, "out", "off.xlsx")
    d.export_excel(xl2)
    wb2 = load_workbook(xl2)
    check(tr("Notes") not in wb2.sheetnames and tr("On the roads (km, estimated)") not in [c.value for c in wb2[wb2.sheetnames[0]][1]]
          and tr("Share on the roads (%)") not in [c.value for c in wb2[tr("Trips")][1]], "with the switch off the workbook is as it was: no road columns, no Notes sheet")
    d.roads.set_enabled(True)
    settle(0.3)

    # ---- the replay along the roads
    rp = d.replay
    d.tabs.setCurrentIndex(3)
    rp.date.setDate(QDate.currentDate())
    rp.dev.setCurrentIndex(rp.dev.findData(A))
    rp.load()
    ok = wait(lambda: rp.rd is not None and rp.roads_state["used"])
    check(ok and A in rp.rd.paths, f"the replay of one vehicle is matched to the roads ({rp.roads_state})")
    ts = rp.rd.tracks[A].t
    mid = (ts[len(ts) // 2] + ts[len(ts) // 2 + 1]) // 2
    v_road = rp.rd.view_of(A, mid)
    rp.rd.set_paths(A, None)
    v_line = rp.rd.view_of(A, mid)

    def off_street(v):
        x = (v["lon"] - grid.lon0) * grid.kx
        y = (v["lat"] - grid.lat0) * S.KY
        return min(abs(x - 100 * round(x / 100)), abs(y - 100 * round(y / 100)))

    check(off_street(v_road) < 1.0, f"a moment between two fixes is on a street ({off_street(v_road):.2f} m off)")
    check(off_street(v_line) > off_street(v_road), f"the straight estimate is further from the street ({off_street(v_line):.2f} m)")
    rp._load_id += 0
    rp.rd.set_paths(A, __import__("biruni.fleet.roadmatch", fromlist=["x"]).PathSet([(t, e) for t, e in [(d._trip_rows[0], d.roads.matches[(A, d._trip_rows[0]["t0"])])]]))
    banner = rp.banner_lbl.text()
    rp._show_banner()
    check("OpenStreetMap contributors" in rp.banner_lbl.text() and rp.roads_state["used"], f"the banner says the place is estimated along the roads and carries the attribution")
    check(tr("Choose one vehicle to move it along the roads.") not in rp.status.text(), "one vehicle: nothing to choose")
    old_max = RP.REPLAY_MAX_POINTS
    RP.REPLAY_MAX_POINTS = 5
    rp.dev.setCurrentIndex(0)
    n_req = len(server.calls)
    rp.load()
    wait(lambda: rp.rd is not None and len(rp.rd.tracks) == 3 and rp.roads_state["note"] == "choose")
    check(rp.roads_state["note"] == "choose" and tr("Choose one vehicle to move it along the roads.") in rp.status.text() and not rp.rd.paths and len(server.calls) == n_req,
          "all vehicles over the limit: it says to choose one vehicle, and asks nothing")
    RP.REPLAY_MAX_POINTS = old_max
    d.tabs.setCurrentIndex(2)

    # ---- the real transport is never reached
    check(not REAL, "no real network request was made")
    layers_after = sorted(QgsProject.instance().mapLayers())
    check(layers_after == layers_before, "the project has the same layers it had (none for the roads)")
    d.close()
    d.roads.shutdown()
finally:
    shutil.rmtree(work, ignore_errors=True)

finish()
