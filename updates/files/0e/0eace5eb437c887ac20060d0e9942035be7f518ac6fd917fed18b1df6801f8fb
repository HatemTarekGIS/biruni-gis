"""Draw vehicle trips on the roads: the part of the Vehicles panel that owns the switch, the seventh column of the Trips table,
the note under it, the drawing of a matched trip, the matching jobs, and the road paths the Replay tab uses.

The user only switches on "Draw trips on the roads". The road data is fetched from OpenStreetMap by itself, read into the memory
of a roadfetch.RoadStore, used for matching and never shown, never added to the project and never written to disk; it is
cleared when the panel closes. Only our own derived line (roadcache) is kept, next to the vehicle's tracks.

The workers (match_trips, match_paths) are plain functions without any widget, so they run in a background task and in tests.

Part is the shape every package of the panel has: Part(dock), build(), retext(), restyle(), refresh(views, now_ms), shutdown().
"""
import time

from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsGeometry, QgsPointXY, QgsSettings
from qgis.gui import QgsRubberBand
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QCheckBox, QHeaderView, QLabel, QTableWidgetItem

from ..i18n import is_rtl, tr
from ..ui_kit.jobs import JobRunner
from . import roadcache, roadfetch, roadgraph, roadmatch
from . import trips as trips_mod

WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")
SETTING_ON = "biruni/fleet/on_roads"
SETTING_NOTICE = "biruni/fleet/roads_notice"
COL = 6                                 # the seventh column of the Trips table
MAX_MATCHES = 2000                      # matched trips kept in memory
MAX_POINTS_DRAWN = 3000
REPLAY_MAX_POINTS = 20_000              # a replay of more points than this needs one vehicle to follow the roads
RETRY_AFTER_S = 60                      # after a failure the same trip is not asked for again for this long
ATTRIBUTION = "© OpenStreetMap contributors"
BLUE = "#2B7FFF"
ERROR_KINDS = ("busy", "timeout", "offline", "too_big", "bad", "area")


def _ltr(text):
    return "⁦" + text + "⁩" if is_rtl() else text


def load_on():
    v = QgsSettings().value(SETTING_ON, False)
    return v if isinstance(v, bool) else str(v).lower() in ("true", "1")


def notice_seen():
    v = QgsSettings().value(SETTING_NOTICE, False)
    return v if isinstance(v, bool) else str(v).lower() in ("true", "1")


def notice_text():
    return tr("To draw trips on the roads, the rectangle around the trip's area, enlarged and rounded, is sent to an "
              "OpenStreetMap server. The track itself is never sent. The road data is used in memory and is not kept.")


# ---- the workers: no widget in here
def _trip_box(trips_):
    pts = [c for t in trips_ for s in t.get("segments") or () if isinstance(s, dict) and s.get("kind") == "rec" for c in s.get("coords") or ()]
    bbox = roadfetch.box_of_points(pts)
    return roadfetch.request_box(bbox) if bbox else None


def match_trips(store, folder, dev, trips_, feedback=None, transport=None, gate=None):
    """Match trips of one vehicle: the cache first, then the roads (at most one request, for the box of the trips that need it),
    then the matcher. Returns {"results": {t0: entry}, "error": kind or "", "requests": n, "cached": n}; an entry is
    {"t0", "tier", "summary", "parts"}. Never raises."""
    out = {"results": {}, "error": "", "requests": 0, "cached": 0}
    cancel = feedback.isCanceled if feedback is not None else (lambda: False)
    need = []
    try:
        for trip in trips_:
            key, day = roadmatch.trip_key(trip), roadcache.utc_day(trip["t0"])
            hit = roadcache.get(folder, dev, day, key) if folder else None
            if hit is not None:
                out["results"][trip["t0"]] = dict(hit, key=key)
                out["cached"] += 1
            else:
                need.append((trip, key, day))
        if not need:
            return out
        box = _trip_box([n[0] for n in need])
        if box is None:
            out["error"] = "bad"
            return out
        try:
            out["requests"] = store.ensure(box, transport, feedback, gate)
            graph = store.graph(box, cancel)
        except roadfetch.FetchError as e:
            out["error"] = e.kind
            return out
        except roadgraph.Cancelled:
            out["error"] = "cancel"
            return out
        tier = store.tier_of(box)
        for i, (trip, key, day) in enumerate(need):
            if cancel():
                out["error"] = "cancel"
                break
            m = roadmatch.match_trip(graph, trip, cancel=cancel)
            if m["aborted"] and cancel():
                out["error"] = "cancel"
                break
            entry = {"t0": trip["t0"], "tier": tier, "summary": m["summary"], "parts": m["parts"]}
            if not m["aborted"] and folder:
                roadcache.put(folder, dev, day, key, entry)
            out["results"][trip["t0"]] = dict(entry, key=key)     # key: the points it was matched from
            if feedback is not None:
                feedback.setProgress(100.0 * (i + 1) / len(need))
    except Exception as e:  # noqa: BLE001 - a worker must not raise
        out["error"] = out["error"] or "bad"
        out["detail"] = f"{type(e).__name__}: {e}"
    return out


def match_paths(store, folder, track_store, day, devs, feedback=None, transport=None, gate=None, tz=None):
    """The matched trips of several vehicles for the replay: {"paths": {dev: [(trip, entry)]}, "error", "requests"}.
    One request at most, for the box of every trip that is not in the cache."""
    out = {"paths": {}, "error": "", "requests": 0}
    cancel = feedback.isCanceled if feedback is not None else (lambda: False)
    try:
        per, need = {}, []
        for dev in devs:
            if cancel():
                out["error"] = "cancel"
                return out
            for trip in trips_mod.for_device(track_store, dev, day, tz)["trips"]:
                key, d = roadmatch.trip_key(trip), roadcache.utc_day(trip["t0"])
                hit = roadcache.get(folder, dev, d, key) if folder else None
                if hit is not None:
                    per.setdefault(dev, []).append((trip, hit))
                elif sum(len(s.get("coords") or ()) for s in trip["segments"] if s.get("kind") == "rec") >= 2:
                    need.append((dev, trip, key, d))
        if need:
            box = _trip_box([n[1] for n in need])
            if box is None:
                out["error"] = "bad"
            else:
                try:
                    out["requests"] = store.ensure(box, transport, feedback, gate)
                    graph = store.graph(box, cancel)
                except roadfetch.FetchError as e:
                    out["error"] = e.kind
                    graph = None
                except roadgraph.Cancelled:
                    out["error"] = "cancel"
                    graph = None
                if graph is not None:
                    tier = store.tier_of(box)
                    for i, (dev, trip, key, d) in enumerate(need):
                        if cancel():
                            out["error"] = "cancel"
                            break
                        m = roadmatch.match_trip(graph, trip, cancel=cancel)
                        entry = {"t0": trip["t0"], "tier": tier, "summary": m["summary"], "parts": m["parts"]}
                        if not m["aborted"] and folder:
                            roadcache.put(folder, dev, d, key, entry)
                        per.setdefault(dev, []).append((trip, entry))
                        if feedback is not None:
                            feedback.setProgress(100.0 * (i + 1) / len(need))
        out["paths"] = per
    except Exception as e:  # noqa: BLE001
        out["error"] = out["error"] or "bad"
        out["detail"] = f"{type(e).__name__}: {e}"
    return out


class Part:
    def __init__(self, dock):
        self.dock = dock
        self.store = roadfetch.RoadStore()
        self.matches = {}               # (dev, t0) -> entry
        self.failed = {}                # (dev, t0) -> (kind, time)
        self.sel = None                 # (dev, t0) of the trip on the map
        self.status = ""                # "" | "getting" | an error kind
        self._pend = {}                 # "trip" | "day" -> (generation, dev, [t0]) of the job that is running
        self._trip_job = self._day_job = self._replay_job = None
        self._replay_for = None         # (panel, ReplayDay) the running replay job belongs to

    # ---- building
    def build(self):
        dock = self.dock
        self.switch = QCheckBox()
        self.note = QLabel()
        self.note.setObjectName("GpsHint")
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        lay = dock.trip_table.parentWidget().layout()
        lay.insertWidget(lay.indexOf(dock.trip_table), self.switch)
        lay.insertWidget(lay.indexOf(dock.trip_sum) + 1, self.note)
        t = dock.trip_table
        t.setColumnCount(COL + 1)
        t.horizontalHeader().setSectionResizeMode(COL, QHeaderView.ResizeMode.Stretch)
        self._trip_job = JobRunner(dock, 250)
        self._trip_job.done.connect(self._trip_done)
        self._trip_job.failed.connect(self._job_failed)
        self._day_job = JobRunner(dock, 250)
        self._day_job.done.connect(self._trip_done)
        self._day_job.failed.connect(self._job_failed)
        self._runners = {"trip": self._trip_job, "day": self._day_job}
        self._replay_job = JobRunner(dock, 250)
        self._replay_job.done.connect(self._replay_done)
        self._replay_job.failed.connect(self._replay_failed)
        self.switch.setChecked(load_on())
        self.switch.toggled.connect(self._toggled)
        t.setColumnHidden(COL, not self.switch.isChecked())
        self.note.setVisible(self.switch.isChecked())

    def retext(self):
        self.switch.setText(tr("Draw trips on the roads"))
        self.switch.setToolTip(tr("The roads around a trip are fetched from OpenStreetMap and used only in memory. "
                                  "The track itself is never sent."))
        from .dock import two_lines

        item = QTableWidgetItem(two_lines(tr("On the roads (km)")))
        item.setToolTip(tr("Estimated length along the roads. A tilde means that part of the trip is drawn as a straight line."))
        self.dock.trip_table.setHorizontalHeaderItem(COL, item)
        self._refresh_note()

    def restyle(self):
        pass

    def refresh(self, views=None, now_ms=None):
        pass

    # ---- the switch
    def enabled(self):
        return self.switch.isChecked()

    def set_enabled(self, on):
        self.switch.setChecked(bool(on))

    def _toggled(self, on):
        if on and not notice_seen():
            if not self.dock._ask(notice_text()):
                self.switch.blockSignals(True)
                self.switch.setChecked(False)
                self.switch.blockSignals(False)
                return
            QgsSettings().setValue(SETTING_NOTICE, True)
        QgsSettings().setValue(SETTING_ON, bool(on))
        self.dock.trip_table.setColumnHidden(COL, not on)
        self.note.setVisible(bool(on))
        if not on:
            self.cancel()
            self.status = ""
        self.dock._trips_changed()
        self._refresh_note()
        rp = self.dock.replay                   # a day already loaded in the Replay tab follows the switch
        if rp.rd is not None:
            if not on:
                rp.rd.paths.clear()
            self.for_replay(rp, rp.rd, rp.day, rp._store)
            rp.set_roads()

    def cancel(self):
        for j in (self._trip_job, self._day_job, self._replay_job):
            if j is not None:
                j.cancel()
        self._pend.clear()

    def clear_memory(self):
        """The road data and what was matched in this run are forgotten (the cache on disk stays)."""
        self.cancel()
        self.store.clear()
        self.matches.clear()
        self.failed.clear()
        self.sel = None
        self.status = ""

    def shutdown(self):
        self.clear_memory()
        for j in (self._trip_job, self._day_job, self._replay_job):
            if j is not None:
                j.teardown()

    # ---- what is known of a trip
    def _folder(self):
        return self.dock.folder or ""

    def _entry(self, dev, trip):
        """The match of a trip from memory or the cache, or None."""
        key = roadmatch.trip_key(trip)
        e = self.matches.get((dev, trip["t0"]))
        if e is not None:
            if e.get("key") == key:
                return e
            del self.matches[(dev, trip["t0"])]     # the trip has grown since: its road length and line are old
        folder = self._folder()
        if not folder:
            return None
        e = roadcache.get(folder, dev, roadcache.utc_day(trip["t0"]), key)
        if e is not None:
            e = dict(e, key=key)
            self._remember(dev, trip["t0"], e)
        return e

    def _remember(self, dev, t0, entry):
        if len(self.matches) >= MAX_MATCHES:
            for k in list(self.matches)[:MAX_MATCHES // 4]:
                del self.matches[k]
        self.matches[(dev, t0)] = entry

    @staticmethod
    def cell_text(entry):
        sm = entry["summary"]
        if sm["grade"] == "none":
            return "-", tr("This trip could not be placed on the roads and is drawn straight.")
        km = f"{sm['road_m'] / 1000.0:.1f}"
        if sm["grade"] == "partly":
            return km + " ~", tr("{p}% of this trip could not be placed on a road and is drawn straight.").format(p=round((1 - sm["share"]) * 100))
        return km, tr("Drawn on the roads (estimated): {road} km. Straight between measured points: {straight} km.").format(
            road=f"{sm['road_m'] / 1000.0:.1f}", straight=f"{sm['straight_m'] / 1000.0:.1f}")

    # ---- the Trips table
    def after_rows(self, rows, dev_sel):
        """Called when the table has been filled. rows: [(t0, dev, label, trip)] in the table's order; dev_sel: the vehicle the
        tab is set to ("" for all vehicles)."""
        self.sel = None
        self.status = ""
        if not self.enabled():
            self._refresh_note()
            return
        missing = []
        for i, (_t0, dev, _label, trip) in enumerate(rows):
            e = self._entry(dev, trip)
            self._cell(i, e)
            if e is None and dev_sel and dev == dev_sel and self._worth(trip):
                missing.append(trip)
        busy = missing and all(self._running_for(dev_sel, t["t0"]) for t in missing)   # a live trip must not cancel
        if missing and not busy and not self._blocked(dev_sel, missing):               # its own job for ever
            self._start("day", dev_sel, missing)
        self._refresh_note()

    @staticmethod
    def _worth(trip):
        return any(s.get("kind") == "rec" and len(s.get("coords") or ()) >= 2 for s in trip.get("segments") or ())

    def _blocked(self, dev, trips_):
        now = time.monotonic()
        for t in trips_:
            f = self.failed.get((dev, t["t0"]))
            if f is not None and now - f[1] < RETRY_AFTER_S:
                self.status = f[0]
                return True
        return False

    def _cell(self, row, entry, error=""):
        if row >= self.dock.trip_table.rowCount():
            return
        if error:
            text, tip = "-", error_text(error)
        else:
            text, tip = ("…", tr("Getting the roads of the area…")) if entry is None else self.cell_text(entry)
        it = QTableWidgetItem(_ltr(text) if entry is not None else text)
        it.setTextAlignment(int(Qt.AlignmentFlag.AlignCenter))
        it.setToolTip(tip)
        self.dock.trip_table.setItem(row, COL, it)

    def _start(self, name, dev, trips_):
        self.status = "getting"
        gen = self._runners[name].submit(_job_trips, {"store": self.store, "folder": self._folder(), "dev": dev, "trips": list(trips_)})
        self._pend[name] = (gen, dev, [t["t0"] for t in trips_])

    # ---- selecting a trip
    def on_select(self, dev, trip):
        """A row of the Trips table was chosen. Returns the match to draw now, or None (then the trip is drawn straight and a
        background job may redraw it)."""
        self.sel = (dev, trip["t0"])
        if not self.enabled():
            self._refresh_note()
            return None
        e = self._entry(dev, trip)
        if e is None and self._worth(trip):
            if self._blocked(dev, [trip]):
                pass
            elif self._running_for(dev, trip["t0"]):
                self.status = "getting"
            else:
                self._start("trip", dev, [trip])
        elif e is not None:
            self.status = ""
        self._refresh_note()
        return e

    def _running_for(self, dev, t0):
        return any(d == dev and t0 in ids and self._runners[n].busy() for n, (_g, d, ids) in self._pend.items())

    def _take(self, gen):
        """The (dev, t0s) of the job with this generation, which is then no longer pending."""
        for n, (g, d, ids) in list(self._pend.items()):
            if g == gen:
                del self._pend[n]
                return d, ids
        return None, []

    # ---- the results
    def _trip_done(self, gen, res):
        dev, ids = self._take(gen)
        if dev is None or not isinstance(res, dict):
            return
        now = time.monotonic()
        for t0, entry in res["results"].items():
            self._remember(dev, t0, entry)
            self.failed.pop((dev, t0), None)
        err = res.get("error", "")
        if err and err != "cancel":
            for t0 in ids:
                if t0 not in res["results"]:
                    self.failed[(dev, t0)] = (err, now)
        self.status = "" if not err or err == "cancel" else err
        dock = self.dock
        for i, trip in enumerate(dock._trip_rows):
            if i >= len(dock._trip_devs) or dock._trip_devs[i] != dev:
                continue
            if trip["t0"] in res["results"]:
                self._cell(i, res["results"][trip["t0"]])
            elif trip["t0"] in ids and err and err != "cancel":
                self._cell(i, None, err)
        if self.sel is not None and self.sel[0] == dev and self.sel[1] in res["results"]:
            self._redraw_selected()
        self._refresh_note()

    def _job_failed(self, gen, text):
        self._take(gen)
        self.status = "bad" if text != "canceled" else ""
        self._refresh_note()

    def _redraw_selected(self):
        dock = self.dock
        rows = dock.trip_table.selectionModel().selectedRows()
        if rows and 0 <= rows[0].row() < len(dock._trip_rows):
            i = rows[0].row()
            e = self._entry(dock._trip_devs[i], dock._trip_rows[i])
            dock.draw_trip(dock._trip_rows[i], e, zoom=False)

    # ---- the note under the table
    def note_text(self):
        lines = []
        e = self.matches.get(self.sel) if self.sel is not None else None
        if e is not None:
            sm = e["summary"]
            if sm["grade"] == "none":
                lines.append(tr("This trip could not be placed on the roads and is drawn straight."))
            else:
                lines.append(tr("Drawn on the roads (estimated): {road} km. Straight between measured points: {straight} km.").format(
                    road=_ltr(f"{sm['road_m'] / 1000.0:.1f}"), straight=_ltr(f"{sm['straight_m'] / 1000.0:.1f}")))
                if sm["grade"] == "partly":
                    lines.append(tr("{p}% of this trip could not be placed on a road and is drawn straight.").format(p=_ltr(str(round((1 - sm["share"]) * 100)))))
            if e.get("tier") == "main":
                lines.append(tr("Only main roads were used for this area."))
        elif self.status == "getting":
            lines.append(tr("Getting the roads of the area…"))
        elif self.status:
            lines.append(error_text(self.status))
        lines.append(tr("Roads: © OpenStreetMap contributors (ODbL)"))
        return "\n".join(lines)

    def _refresh_note(self):
        if self.note is not None and not sip.isdeleted(self.note):
            self.note.setText(self.note_text())

    # ---- the map
    def items(self, trip, entry, canvas):
        """The canvas items of a matched trip: parts on the roads solid, the others a thin straight line, and the measured points."""
        out = []
        if not isinstance(entry, dict):
            return out
        for want, width, alpha in (("s", 2, 140), ("r", 4, 255)):
            lines = []
            for q in entry["parts"]:
                if q["k"] == want and len(q["c"]) >= 2:
                    lines.append([QgsPointXY(x, y) for x, y in q["c"]])
            if not lines:
                continue
            rb = QgsRubberBand(canvas, Qgis.GeometryType.Line)
            c = QColor(BLUE)
            c.setAlpha(alpha)
            rb.setColor(c)
            rb.setWidth(width)
            rb.setToGeometry(QgsGeometry.fromMultiPolylineXY(lines), WGS84)
            out.append(rb)
        pts = [c for s in trip.get("segments") or () if s.get("kind") == "rec" for c in s.get("coords") or ()]
        if pts:
            step = max(1, len(pts) // MAX_POINTS_DRAWN)
            rb = QgsRubberBand(canvas, Qgis.GeometryType.Point)
            rb.setColor(QColor(BLUE))
            rb.setFillColor(QColor("#FFFFFF"))
            rb.setIcon(QgsRubberBand.IconType.ICON_CIRCLE)
            rb.setIconSize(5)
            rb.setWidth(1)
            rb.setToGeometry(QgsGeometry.fromMultiPointXY([QgsPointXY(x, y) for x, y in pts[::step]]), WGS84)
            out.append(rb)
        return out

    # ---- the Excel report
    def report_data(self, summary, day):
        """{(dev, trip start): summary} of the trips of a day that have a match (memory or cache), or None when the switch is off."""
        if not self.enabled():
            return None
        out = {}
        for dev, r in summary.items():
            for trip in r["trips"]:
                e = self._entry(dev, trip)
                if e is not None:
                    out[(dev, trip["t0"])] = e["summary"]
        return out

    # ---- the replay
    def for_replay(self, panel, rd, day, track_store):
        """Called by the Replay tab when a day is loaded: the vehicles' trips are matched in the background and the replay then
        moves along the roads. One vehicle, or up to REPLAY_MAX_POINTS positions."""
        panel.roads_state = {"used": False, "note": ""}
        self._replay_job.cancel()
        self._replay_for = None
        if not self.enabled():
            return
        devs = rd.devs()
        if len(devs) > 1 and rd.n_points > REPLAY_MAX_POINTS:
            panel.roads_state["note"] = "choose"
            panel.set_roads()
            return
        panel.roads_state["note"] = "getting"
        self._replay_for = (panel, rd, day)
        self._replay_job.submit(_job_paths, {"store": self.store, "folder": self._folder(), "track_store": track_store, "day": day,
                                             "devs": list(devs)})

    def _replay_done(self, gen, res):
        if self._replay_for is None or not isinstance(res, dict):
            return
        panel, rd, _day = self._replay_for
        self._replay_for = None
        if panel.rd is not rd:
            return
        used = False
        for dev, items in res["paths"].items():
            good = [(t, e) for t, e in items if e["summary"]["grade"] != "none"]
            if good and dev in rd.tracks:
                rd.set_paths(dev, roadmatch.PathSet(good))
                used = True
        err = res.get("error", "")
        panel.roads_state = {"used": used, "note": "" if err in ("", "cancel") else err}
        panel.set_roads()

    def _replay_failed(self, gen, text):
        if self._replay_for is not None:
            panel, rd, _day = self._replay_for
            self._replay_for = None
            if panel.rd is rd and text != "canceled":
                panel.roads_state = {"used": False, "note": "bad"}
                panel.set_roads()


def _job_trips(args, feedback):
    return match_trips(args["store"], args["folder"], args["dev"], args["trips"], feedback, roadfetch.TRANSPORT)


def _job_paths(args, feedback):
    return match_paths(args["store"], args["folder"], args["track_store"], args["day"], args["devs"], feedback, roadfetch.TRANSPORT)


def error_text(kind):
    return {"busy": tr("OpenStreetMap is busy. Trips are drawn straight for now."),
            "area": tr("The trip's area is too large to draw on the roads."),
            "offline": tr("No internet connection: trips are drawn straight.")}.get(
        kind, tr("The roads of this area could not be fetched. Trips are drawn straight."))


def replay_lines(state):
    """The lines the Replay tab adds to its status for a roads state {"used", "note"}."""
    out = []
    note = (state or {}).get("note", "")
    if note == "choose":
        out.append(tr("Choose one vehicle to move it along the roads."))
    elif note == "getting":
        out.append(tr("Getting the roads of the area…"))
    elif note:
        out.append(error_text(note))
    return out
