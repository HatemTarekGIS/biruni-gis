"""The vehicles' Excel workbook (openpyxl): a summary per vehicle, then trips, stops, alerts and gaps of one day.

Right-to-left when the interface language is. Every text goes through the formula guard of the field photo archive
(a name or id that starts with = + - @ is stored as text), the file is written beside its final place and moved over it
in one step, and a file that Excel holds open gives a PermissionError the caller can explain.
"""
import datetime as dt
import os

from ..field_photos.archive_xlsx import append_safe_row
from ..i18n import is_rtl, tr
from .alerts import plain

ACCENT = "0E7C74"
KIND_TEXT = {"speed": "Speed limit exceeded", "stop": "Long stop", "silent": "Phone silent", "area_out": "Left the allowed area",
             "area_in": "Back in the allowed area", "place_in": "Arrived at a place", "place_out": "Left a place",
             "off_hours": "Moving outside working hours"}
WHY_TEXT = {"park": "Parked", "gap": "Silent for long", "break": "Shift paused or ended", "data": "End of data"}


def hms(seconds):
    s = int(max(0, seconds or 0))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def clock(t_ms, tz=None):
    if not isinstance(t_ms, (int, float)):
        return ""
    return dt.datetime.fromtimestamp(t_ms / 1000, tz or dt.datetime.now().astimezone().tzinfo).strftime("%Y-%m-%d %H:%M:%S")


def write_workbook(path, day, summary, alerts=(), tz=None):
    """summary: {dev: {"label", "trips", "stops", "gaps", "totals"}} as FleetModel.day_summary makes it; alerts: the
    alerts of the day (FleetModel.alert_list items). Returns the path. PermissionError when the file is held open."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    rtl = is_rtl()
    wb = Workbook()
    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor=ACCENT)
    first = [True]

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

    n_alerts = {}
    for a in alerts:
        n_alerts[a["dev"]] = n_alerts.get(a["dev"], 0) + 1
    people = sorted(summary.items(), key=lambda kv: (str(kv[1].get("label", "")).lower(), kv[0]))
    rows = []
    for dev, r in people:
        t = r["totals"]
        rows.append((plain(r.get("label"), 80), dev, t["trips"], t["dist_km"], hms(t["drive_s"]), t["top_kmh"] if t["top_kmh"] is not None else "",
                     t["stops"], hms(t["stop_s"]), t["gaps"], hms(t["gap_s"]), n_alerts.get(dev, 0),
                     tr("Yes") if t["partial"] else tr("No")))
    sheet(tr("Summary"), [tr("Vehicle"), tr("Device"), tr("Trips"), tr("Distance (km)"), tr("Driving time"), tr("Top speed (km/h)"),
                          tr("Stops"), tr("Stop time"), tr("Gaps"), tr("Gap time"), tr("Alerts"), tr("Distance incomplete")],
          rows, [22, 20, 8, 13, 13, 13, 8, 12, 8, 12, 8, 13])
    rows = []
    for dev, r in people:
        for t in r["trips"]:
            rows.append((plain(r.get("label"), 80), clock(t["t0"], tz), clock(t["t1"], tz), hms(t["dur_s"]), t["dist_km"],
                         t["top_kmh"] if t["top_kmh"] is not None else "", t["avg_kmh"] if t["avg_kmh"] is not None else "",
                         len(t["stops"]), hms(t["stop_s"]), hms(t["unknown_s"]),
                         tr("Still going") if t["open"] else tr(WHY_TEXT.get(t["why"], "Parked")),
                         round(t["lat0"], 6), round(t["lon0"], 6), round(t["lat1"], 6), round(t["lon1"], 6)))
    sheet(tr("Trips"), [tr("Vehicle"), tr("Trip start"), tr("Trip end"), tr("Duration"), tr("Distance (km)"), tr("Top speed (km/h)"),
                        tr("Average speed (km/h)"), tr("Stops"), tr("Stop time"), tr("Unknown time"), tr("Ended by"),
                        tr("Start latitude"), tr("Start longitude"), tr("End latitude"), tr("End longitude")],
          rows, [22, 19, 19, 11, 12, 13, 14, 8, 11, 12, 20, 12, 12, 12, 12])
    rows = []
    for dev, r in people:
        for s in r["stops"]:
            rows.append((plain(r.get("label"), 80), clock(s["t0"], tz), clock(s["t1"], tz), hms(s["dur_s"]),
                         round(s["lat"], 6), round(s["lon"], 6)))
        for t in r["trips"]:
            for s in t["stops"]:
                rows.append((plain(r.get("label"), 80), clock(s["t0"], tz), clock(s["t1"], tz), hms(s["dur_s"]),
                             round(s["lat"], 6), round(s["lon"], 6)))
    rows.sort(key=lambda x: (x[0].lower(), x[1]))
    sheet(tr("Stops"), [tr("Vehicle"), tr("From"), tr("To"), tr("Duration"), tr("Latitude"), tr("Longitude")], rows,
          [22, 19, 19, 11, 12, 12])
    rows = [(plain(a.get("name"), 80) or a["dev"][:8], clock(a["t"], tz), tr(KIND_TEXT.get(a["kind"], a["kind"])),
             round(a["val"], 1) if isinstance(a.get("val"), (int, float)) else "",
             tr("Late") if a.get("late") else "", tr("Yes") if a.get("seen") else tr("No"),
             round(a["lat"], 6) if a.get("lat") is not None else "", round(a["lon"], 6) if a.get("lon") is not None else "")
            for a in sorted(alerts, key=lambda a: a["t"])]
    sheet(tr("Alerts"), [tr("Vehicle"), tr("Time"), tr("Alert"), tr("Value"), tr("Arrived late"), tr("Seen"), tr("Latitude"),
                         tr("Longitude")], rows, [22, 19, 26, 9, 12, 8, 12, 12])
    rows = []
    for dev, r in people:
        for g in r["gaps"]:
            rows.append((plain(r.get("label"), 80), clock(g["t0"], tz), clock(g["t1"], tz), hms(g["dur_s"]),
                         tr("During a trip") if g.get("in_trip") else tr("While parked")))
    sheet(tr("Gaps"), [tr("Vehicle"), tr("From"), tr("To"), tr("Duration"), tr("Where")], rows, [22, 19, 19, 11, 16])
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
