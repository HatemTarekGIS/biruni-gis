"""The data behind the vehicle panel, without a widget: the twins of the vehicles, today's distance, the alerts, the
counts and the filters. What the field photos service receives is fed in with feed(); a restart rebuilds the day with
rebuild() from the track files, so nothing is lost.

Pure Python (no Qt), so it is easy to test with a thousand vehicles.
"""
import datetime as dt
import math
import time

from . import alerts, places as places_mod, trips
from .twin import FleetTwin
from .vehicle_types import clean_type, default_color

ALERT_DAYS = 2                  # UTC days of alerts the panel lists and counts as open
LIST_MAX = 500
DAY_ALERTS_MAX = 50_000         # alerts of one day read for a report (200 a day per vehicle is the engine's own cap)
STATUS_FILTERS = {"moving": ("moving",), "stopped": ("stopped", "parked"), "silent": ("silent",)}


def _hop_motion(item, prev):
    """The track files keep no speed or course: a moving position replayed after a restart gets both from the hop since
    the position before it (when that one is close in time), else the top speed since the last item."""
    if item.get("st") != "m" or item.get("speed") is not None:
        return
    lat, lon = item.get("lat"), item.get("lon")
    if prev is not None and isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
        secs = (item["t"] - prev["t"]) / 1000.0
        if 1.0 <= secs <= 120.0:
            d = trips.metres(prev["lat"], prev["lon"], lat, lon)
            if d >= 3.0:
                p0, p1 = math.radians(prev["lat"]), math.radians(lat)
                dl = math.radians(lon - prev["lon"])
                y = math.sin(dl) * math.cos(p1)
                x = math.cos(p0) * math.sin(p1) - math.sin(p0) * math.cos(p1) * math.cos(dl)
                item["speed"] = min(d / secs, trips.MAX_SPEED_MS)
                item["cog"] = (math.degrees(math.atan2(y, x)) + 360.0) % 360.0
                return
    vm = item.get("vm")
    if isinstance(vm, (int, float)) and not isinstance(vm, bool) and 0 <= vm <= trips.MAX_SPEED_MS:
        item["speed"] = float(vm)


class FleetModel:
    def __init__(self, folder=None, max_vehicles=5000):
        self.folder = folder or ""
        self.twin = FleetTwin(max_vehicles)
        self.meters = {}                    # dev -> trips.DayMeter
        self.log = alerts.AlertLog(self.folder) if self.folder else None
        self.engine = alerts.AlertEngine(self.log, alerts.load_rules(self.folder) if self.folder else None)
        self.engine.set_rules(self.engine.rules)
        self.places = places_mod.PlaceIndex(places_mod.load_places(self.folder) if self.folder else ())      # fleet-B
        self.engine.set_places(self.places)                                                                  # fleet-B
        self.alert_list = []                # newest first, each with "seen"
        self.dirty = True                   # something arrived since the last views()
        self.names = {}
        self.bats = {}                      # dev -> (battery 0..1, charging, time of the item that told it)
        self.veh_flag = False               # the office says every phone of this room is a vehicle (policy `veh`)
        self.vehicles = {}                  # [fleet look] dev -> {"type", "color"} set by the panel (appearance.Part)
        self.trail = None                   # [fleet look] a trail.TrailBook set by the panel; feed() gives it the positions

    # ---- intake
    def feed(self, item, arrival_ms=None, replay=False):
        """One cleaned item from the service (a position, or a gap, shift event or beat). Returns the new alerts."""
        if not isinstance(item, dict):
            return []
        arrival = time.time() * 1000 if arrival_ms is None else arrival_ms
        dev = item.get("id")
        if not (self.veh_flag or dev in self.twin.twins or item.get("st") in ("m", "s", "p")
                or item.get("k") in ("beat", "b") or item.get("g") == 3):
            return []                       # a walking surveyor's position is not a vehicle's
        name = alerts.plain(item.get("name"))
        item = dict(item, name=name) if "name" in item else item
        if not self.twin.feed(item, arrival):
            return []
        self.dirty = True
        if self.trail is not None:          # [fleet look]
            self.trail.feed(item, arrival)
        bat, t = item.get("bat"), item.get("t")
        if isinstance(bat, (int, float)) and not isinstance(bat, bool) and 0 <= bat <= 1 and isinstance(t, (int, float)):
            if dev not in self.bats or t >= self.bats[dev][2]:      # a moving phone's position carries it, the twin keeps only a beat's
                self.bats[dev] = (float(bat), item.get("chg") is True, t)
        if name and dev not in self.names:
            self.names[dev] = name
        m = self.meters.get(dev)
        if m is None:
            m = self.meters[dev] = trips.DayMeter()
        m.feed(item)
        new = self.engine.feed(item, replay=replay)
        self._take(new)
        return new

    def _take(self, new):
        if new:
            self.alert_list = (list(reversed([dict(a, seen=False) for a in new])) + self.alert_list)[:LIST_MAX]
            self.alert_list.sort(key=lambda a: -a["t"])

    def set_rules(self, rules):
        self.engine.set_rules(rules)

    def set_places(self, plist):    # fleet-B: the list as places.py keeps it; the engine judges against it from now on
        self.places = places_mod.PlaceIndex(plist)
        self.engine.set_places(self.places)

    def set_types(self, types):     # fleet-B: {dev: type} for the per-type speed limits
        self.engine.set_types(types)

    def tick(self, views, now_ms):
        new = self.engine.tick(views, now_ms)
        self._take(new)
        return new

    # ---- rebuild after a restart
    def rebuild(self, store, names=None, tz=None, now_ms=None):
        """Replay the stored records of today (the local day, from the UTC day files around it) so each twin, today's
        distance and the alert states are what they were. Alerts found now that were never logged are logged with their
        own time and never pop up."""
        names = names or {}
        now_ms = time.time() * 1000 if now_ms is None else now_ms
        day = trips.local_day(now_ms, tz)
        lo, _hi = trips.day_bounds(day, tz)
        fresh = FleetTwin(self.twin.max)
        self.twin, self.meters, self.bats = fresh, {}, {}
        devs, days = set(), trips.utc_days_between(lo - 3 * 3600_000, now_ms)
        for d in days:
            devs.update(store.devices(d))
        for dev in sorted(devs):
            recs = []
            for d in days:
                recs.extend(store.read(dev, d))
            recs = [r for r in recs if isinstance(r.get("t"), (int, float)) and r["t"] >= lo - 2 * 3600_000]
            recs.sort(key=lambda r: r["t"])
            if not (self.veh_flag or any(r.get("st") in ("m", "s", "p") or r.get("k") == "b" for r in recs)):
                continue
            nm = alerts.plain(names.get(dev, ""))
            if nm:
                self.names[dev] = nm
            prev = None
            for r in recs:
                if r["t"] > now_ms + 60_000:
                    continue
                item = dict(r, id=dev, name=nm) if r.get("k") in ("p", "g", "e", "b") else None
                if item is None:
                    continue
                if item["k"] == "p":
                    _hop_motion(item, prev)
                    prev = item
                self.feed(item, arrival_ms=min(r["t"], now_ms), replay=True)
            m = self.meters.get(dev)
            if m is not None:               # today's distance only: the records of the evening before are context
                m2 = trips.DayMeter()
                for r in recs:
                    if r["t"] >= lo and r["t"] <= now_ms + 60_000:
                        m2.feed(r)
                self.meters[dev] = m2
        self.load_alerts()
        self.dirty = True
        return len(devs)

    def load_alerts(self, now_ms=None):
        if self.log is None:
            return
        now_ms = time.time() * 1000 if now_ms is None else now_ms
        days = [alerts.utc_day(now_ms - i * 86_400_000) for i in range(ALERT_DAYS)]
        self.alert_list = self.log.read(days, LIST_MAX)

    # >>> package C: the alerts of any local day, read from the log (alert_list holds only the last two UTC days)
    def alerts_of_day(self, day, tz=None, limit=DAY_ALERTS_MAX):
        """Every alert of a local day "YYYY-MM-DD", newest first, each with "seen". Read from the alert log, so a day of
        last week and a big fleet are as right as today; without a log, from the panel's list."""
        lo, hi = trips.day_bounds(day, tz)
        if self.log is None:
            return [a for a in self.alert_list if lo <= a["t"] < hi][:limit]
        got = self.log.read(trips.utc_days_between(lo, hi - 1), DAY_ALERTS_MAX)
        return [a for a in got if lo <= a["t"] < hi][:limit]
    # <<< package C

    def mark_seen(self, alert_id):
        for a in self.alert_list:
            if a["id"] == alert_id:
                if self.log is not None and not self.log.mark_seen(alert_id, alerts.utc_day(a["t"])):
                    return False
                a["seen"] = True
                return True
        return False

    def mark_all_seen(self):
        return all([self.mark_seen(a["id"]) for a in list(self.alert_list) if not a["seen"]])

    def open_alerts(self):
        return [a for a in self.alert_list if not a["seen"]]

    # ---- output
    def views(self, now_ms):
        """One dict per vehicle for this moment: the twin's view plus label, kmh, dist_m and open (unseen alerts)."""
        open_by = {}
        for a in self.alert_list:
            if not a["seen"]:
                open_by[a["dev"]] = open_by.get(a["dev"], 0) + 1
        out = []
        for dev, tw in self.twin.twins.items():
            v = tw.view(now_ms)
            v["label"] = alerts.plain(tw.name) or self.names.get(dev) or dev[:8]
            v["kmh"] = v["speed"] * 3.6 if v["speed"] is not None and v["status"] == "moving" else None
            m = self.meters.get(dev)
            b = self.bats.get(dev)
            if b is not None:
                v["bat"], v["chg"] = b[0], b[1]
            v["dist_m"] = m.m if m is not None else 0.0
            v["open"] = open_by.get(dev, 0)
            look = self.vehicles.get(dev) or {}             # [fleet look]
            v["vtype"] = clean_type(look.get("type"))
            v["color"] = look.get("color") or default_color(dev)
            out.append(v)
        self.dirty = False
        return out

    @staticmethod
    def counts(views, n_open):
        c = {"moving": 0, "stopped": 0, "silent": 0, "alerts": n_open, "all": len(views)}
        for v in views:
            s = v["status"]
            if s == "moving":
                c["moving"] += 1
            elif s in ("stopped", "parked"):
                c["stopped"] += 1
            elif s == "silent":
                c["silent"] += 1
        return c

    @staticmethod
    def matches(v, flt="", text=""):
        """Does a vehicle's view pass the count filter (moving, stopped, silent, alerts, or none) and the search text?"""
        if flt == "alerts":
            if not v["open"]:
                return False
        elif flt and v["status"] not in STATUS_FILTERS.get(flt, ()):
            return False
        text = (text or "").strip().lower()
        return not text or text in v["label"].lower() or text in v["dev"].lower()

    # ---- trips of a day
    def trips_of(self, store, dev, day, tz=None):
        return trips.for_device(store, dev, day, tz)

    def day_summary(self, store, day, tz=None, max_devices=3000):
        """{dev: build_day result} for every vehicle with records around this local day, with its label."""
        devs = set()
        for d in trips.utc_days_around(day, tz):
            devs.update(store.devices(d))
        out = {}
        for dev in sorted(devs)[:max_devices]:
            r = trips.for_device(store, dev, day, tz)
            r["label"] = self.names.get(dev) or (alerts.plain(self.twin.twins[dev].name) if dev in self.twin.twins else "") or dev[:8]
            out[dev] = r
        return out

    @staticmethod
    def today(tz=None):
        return dt.datetime.now(tz or dt.datetime.now().astimezone().tzinfo).strftime("%Y-%m-%d")
