"""The vehicles' Excel workbook (openpyxl): a summary per vehicle, then trips, stops, (place visits,) alerts and gaps of one day.

Right-to-left when the interface language is. Every text goes through the formula guard of the field photo archive
(a name or id that starts with = + - @ is stored as text), the file is written beside its final place and moved over it
in one step, and a file that Excel holds open gives a PermissionError the caller can explain.

Optional, both keyword-only: types ({dev: type of vehicle_types.TYPES}) adds the vehicle's type to the summary, and
visits ({dev: [visit]} as visits.visits() makes them) adds the "Place visits" sheet, the number of places visited in the
summary and a Place column to the Stops and Alerts sheets. Without visits (no places set up) the workbook has no place
columns at all.

Optional, keyword-only: roads ({(dev, trip start): summary} as roadmatch.summary makes them, from roads_part.Part.report_data)
adds "On the roads (km, estimated)" after the distance of the Summary and Trips sheets, "Share on the roads (%)" to the Trips
sheet, and a last sheet "Notes" that explains both lengths and carries the OpenStreetMap attribution. Without roads (the switch
is off) none of this appears.
"""
import bisect
import datetime as dt
import os

from ..field_photos.archive_xlsx import append_safe_row
from ..i18n import is_rtl, tr
from .alerts import plain
from .vehicle_types import LABELS

ACCENT = "0E7C74"
KIND_TEXT = {"speed": "Speed limit exceeded", "stop": "Long stop", "silent": "Phone silent", "area_out": "Left the allowed area",
             "area_in": "Back in the allowed area", "place_in": "Arrived at a place", "place_out": "Left a place",
             "off_hours": "Moving outside working hours"}
KIND_ORDER = tuple(KIND_TEXT)
WHY_TEXT = {"park": "Parked", "gap": "Silent for long", "break": "Shift paused or ended", "data": "End of data"}


def hms(seconds):
    s = int(max(0, seconds or 0))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def clock(t_ms, tz=None):
    if not isinstance(t_ms, (int, float)):
        return ""
    return dt.datetime.fromtimestamp(t_ms / 1000, tz or dt.datetime.now().astimezone().tzinfo).strftime("%Y-%m-%d %H:%M:%S")


def type_text(type_):
    """The type's name in the interface language; empty when the type is not set or not one of the known ones."""
    return tr(LABELS[type_]) if isinstance(type_, str) and type_ and type_ in LABELS else ""


class _Visits:
    """The visits of one vehicle, sorted by arrival: which place held a moment or a stretch of time."""

    def __init__(self, items):
        self.items = sorted((v for v in (items if isinstance(items, (list, tuple)) else ()) if isinstance(v, dict) and isinstance(v.get("t0"), (int, float))
                             and isinstance(v.get("t1"), (int, float))), key=lambda v: v["t0"])
        self._t0 = [v["t0"] for v in self.items]

    def place_at(self, t0, t1=None):
        """The place of a stretch (its middle moment) or a moment, when a visit covers it."""
        t = t0 if t1 is None else (t0 + t1) / 2
        k = bisect.bisect_right(self._t0, t)
        for v in reversed(self.items[max(0, k - 8):k]):         # visits may overlap only through damaged data
            if v["t0"] <= t <= v["t1"]:
                return plain(v.get("place"), 60)
        return ""

    def distinct(self):
        return len({plain(v.get("place"), 60) for v in self.items if plain(v.get("place"), 60)})


NOTES = ("Distance (km) is the sum of the straight lines between the measured positions. It is a lower bound.",
         "On the roads (km, estimated) follows the roads wherever a trip could be placed on them with confidence, and the straight "
         "line everywhere else, over the same parts of the trip. It is an estimate. It is empty for a trip that was not matched.",
         "Share on the roads (%) is the part of the trip's distance that could be placed on the roads.",
         "Road data © OpenStreetMap contributors, Open Database License, openstreetmap.org/copyright")


def write_workbook(path, day, summary, alerts=(), tz=None, *, types=None, visits=None, roads=None):
    """summary: {dev: {"label", "trips", "stops", "gaps", "totals"}} as FleetModel.day_summary makes it; alerts: the
    alerts of the day (FleetModel.alerts_of_day items; an item may carry "place"). Returns the path. PermissionError
    when the file is held open."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    rtl = is_rtl()
    wb = Workbook()
    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor=ACCENT)
    first = [True]
    types = types if isinstance(types, dict) else {}
    places = visits is not None
    roads_on = roads is not None                    # [roads]
    roads = roads if isinstance(roads, dict) else {}
    vis = {d: _Visits(v) for d, v in visits.items()} if places and isinstance(visits, dict) else {}

    def sheet(title, headers, rows, widths):
        ws = wb.active if first[0] else wb.create_sheet()
        first[0] = False
        ws.title = title[:31]
        ws.sheet_view.rightToLeft = rtl
        ws.append(headers)
        for c in ws[1]:
            c.font, c.fill = head_font, head_fill
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.freeze_panes = "A2"
        for r in rows:
            append_safe_row(ws, r)
        if rows:
            ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        return ws

    def place_of(dev, t0, t1=None):
        v = vis.get(dev)
        return v.place_at(t0, t1) if v is not None else ""

    def road_total(dev, r):
        """[roads] The vehicle's trips along the roads: the road length of the trips that were placed on them and the straight
        length of the others, or empty when no trip of the vehicle was placed on the roads."""
        got = [(roads.get((dev, x["t0"])), x) for x in r["trips"]]
        if not any(isinstance(m, dict) and m.get("grade") in ("road", "partly") for m, _x in got):
            return ""
        km = sum((m["road_m"] if isinstance(m, dict) and m.get("grade") in ("road", "partly") else x["dist_m"]) for m, x in got)
        return round(km / 1000.0, 2)

    n_alerts, by_kind = {}, {}
    for a in alerts:
        n_alerts[a["dev"]] = n_alerts.get(a["dev"], 0) + 1
        k = by_kind.setdefault(a["dev"], {})
        k[a["kind"]] = k.get(a["kind"], 0) + 1
    seen_kinds = {k for d in by_kind.values() for k in d}
    kinds = [k for k in KIND_ORDER if k in seen_kinds] + sorted(seen_kinds - set(KIND_ORDER))
    people = sorted(summary.items(), key=lambda kv: (str(kv[1].get("label", "")).lower(), kv[0]))

    rows = []
    for dev, r in people:
        t = r["totals"]
        moves = [x for x in r["trips"] if isinstance(x.get("t0"), (int, float)) and isinstance(x.get("t1"), (int, float))]
        row = [plain(r.get("label"), 80), dev, type_text(types.get(dev)), t["trips"], t["dist_km"], hms(t["drive_s"]),
               t["top_kmh"] if t["top_kmh"] is not None else "", t["stops"], hms(t["stop_s"]), t["gaps"], hms(t["gap_s"]),
               clock(min(x["t0"] for x in moves), tz) if moves else "", clock(max(x["t1"] for x in moves), tz) if moves else "",
               n_alerts.get(dev, 0)]
        if roads_on:                                # [roads] after the distance
            row.insert(5, road_total(dev, r))
        row += [by_kind.get(dev, {}).get(k, 0) for k in kinds]
        if places:
            row.append(vis[dev].distinct() if dev in vis else 0)
        row.append(tr("Yes") if t["partial"] else tr("No"))
        rows.append(tuple(row))
    heads = [tr("Vehicle"), tr("Device"), tr("Type"), tr("Trips"), tr("Distance (km)"), tr("Driving time"), tr("Top speed (km/h)"),
             tr("Stops"), tr("Stop time"), tr("Gaps"), tr("Gap time"), tr("First movement"), tr("Last movement"), tr("Alerts")]
    widths = [22, 20, 16, 8, 13, 13, 13, 8, 12, 8, 12, 19, 19, 8]
    if roads_on:                                    # [roads]
        heads.insert(5, tr("On the roads (km, estimated)"))
        widths.insert(5, 15)
    heads += [tr(KIND_TEXT.get(k, k)) for k in kinds]
    widths += [14] * len(kinds)
    if places:
        heads.append(tr("Places visited"))
        widths.append(11)
    heads.append(tr("Distance incomplete"))
    widths.append(13)
    sheet(tr("Summary"), heads, rows, widths)

    rows = []
    for dev, r in people:
        for t in r["trips"]:
            row = [plain(r.get("label"), 80), clock(t["t0"], tz), clock(t["t1"], tz), hms(t["dur_s"]), t["dist_km"],
                   t["top_kmh"] if t["top_kmh"] is not None else "", t["avg_kmh"] if t["avg_kmh"] is not None else "",
                   len(t["stops"]), hms(t["stop_s"]), hms(t["unknown_s"]),
                   tr("Still going") if t["open"] else tr(WHY_TEXT.get(t["why"], "Parked")),
                   round(t["lat0"], 6), round(t["lon0"], 6), round(t["lat1"], 6), round(t["lon1"], 6)]
            if roads_on:                            # [roads] after the distance
                m = roads.get((dev, t["t0"]))
                ok = isinstance(m, dict) and m.get("grade") in ("road", "partly")
                row[5:5] = [round(m["road_m"] / 1000.0, 2) if ok else "", round(m["share"] * 100) if ok else ""]
            rows.append(tuple(row))
    heads = [tr("Vehicle"), tr("Trip start"), tr("Trip end"), tr("Duration"), tr("Distance (km)"), tr("Top speed (km/h)"),
             tr("Average speed (km/h)"), tr("Stops"), tr("Stop time"), tr("Unknown time"), tr("Ended by"),
             tr("Start latitude"), tr("Start longitude"), tr("End latitude"), tr("End longitude")]
    widths = [22, 19, 19, 11, 12, 13, 14, 8, 11, 12, 20, 12, 12, 12, 12]
    if roads_on:                                    # [roads]
        heads[5:5] = [tr("On the roads (km, estimated)"), tr("Share on the roads (%)")]
        widths[5:5] = [15, 12]
    sheet(tr("Trips"), heads, rows, widths)

    rows = []
    for dev, r in people:
        label = plain(r.get("label"), 80)
        for s in list(r["stops"]) + [s for t in r["trips"] for s in t["stops"]]:
            row = [label, clock(s["t0"], tz), clock(s["t1"], tz), hms(s["dur_s"]), round(s["lat"], 6), round(s["lon"], 6)]
            if places:
                row.append(place_of(dev, s["t0"], s["t1"]))
            rows.append(tuple(row))
    rows.sort(key=lambda x: (x[0].lower(), x[1]))
    heads, widths = [tr("Vehicle"), tr("From"), tr("To"), tr("Duration"), tr("Latitude"), tr("Longitude")], [22, 19, 19, 11, 12, 12]
    if places:
        heads.append(tr("Place"))
        widths.append(22)
    sheet(tr("Stops"), heads, rows, widths)

    if places:
        rows = []
        for dev, r in people:
            if dev not in vis:
                continue
            for v in vis[dev].items:
                rows.append((plain(r.get("label"), 80), plain(v.get("place"), 60), clock(v["t0"], tz),
                             tr("Still there") if v.get("open") else clock(v["t1"], tz), hms(v.get("dur_s", (v["t1"] - v["t0"]) / 1000.0)),
                             round(v["lat"], 6) if isinstance(v.get("lat"), (int, float)) else "",
                             round(v["lon"], 6) if isinstance(v.get("lon"), (int, float)) else ""))
        rows.sort(key=lambda x: (x[0].lower(), x[2]))
        sheet(tr("Place visits"), [tr("Vehicle"), tr("Place"), tr("Arrived"), tr("Left"), tr("Duration"), tr("Latitude"),
                                   tr("Longitude")], rows, [22, 24, 19, 19, 11, 12, 12])

    rows = []
    for a in sorted(alerts, key=lambda a: a["t"]):
        row = [plain(a.get("name"), 80) or a["dev"][:8], clock(a["t"], tz), tr(KIND_TEXT.get(a["kind"], a["kind"])),
               round(a["val"], 1) if isinstance(a.get("val"), (int, float)) else "",
               tr("Late") if a.get("late") else "", tr("Yes") if a.get("seen") else tr("No"),
               round(a["lat"], 6) if a.get("lat") is not None else "", round(a["lon"], 6) if a.get("lon") is not None else ""]
        if places:
            row.append(plain(a.get("place"), 60) or place_of(a["dev"], a["t"]))
        rows.append(tuple(row))
    heads, widths = [tr("Vehicle"), tr("Time"), tr("Alert"), tr("Value"), tr("Arrived late"), tr("Seen"), tr("Latitude"),
                     tr("Longitude")], [22, 19, 26, 9, 12, 8, 12, 12]
    if places:
        heads.append(tr("Place"))
        widths.append(22)
    sheet(tr("Alerts"), heads, rows, widths)

    rows = []
    for dev, r in people:
        for g in r["gaps"]:
            rows.append((plain(r.get("label"), 80), clock(g["t0"], tz), clock(g["t1"], tz), hms(g["dur_s"]),
                         tr("During a trip") if g.get("in_trip") else tr("While parked")))
    sheet(tr("Gaps"), [tr("Vehicle"), tr("From"), tr("To"), tr("Duration"), tr("Where")], rows, [22, 19, 19, 11, 16])
    if roads_on:                                    # [roads] the last sheet
        sheet(tr("Notes"), [tr("Note")], [(tr(x),) for x in NOTES], [120])
    wb.properties.title = f"{tr('Vehicles')} {day}"
    tmp = f"{path}.{os.getpid()}.part"
    try:
        wb.save(tmp)
        os.replace(tmp, path)               # PermissionError here: the file is open in Excel
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return path
