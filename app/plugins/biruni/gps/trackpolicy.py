"""Vehicle tracking rules that spare the phone's battery: when the GPS runs, what is sent and when.

Pure Python, no Qt. The Android app carries the same rules in Kotlin; the shared vectors in
tests/vectors/trackpolicy.json keep the two alike, so a change here needs new vectors and a new app.

Three known methods are combined:
- the GPS is off while the vehicle is parked, and the phone's motion sensor wakes it;
- the phone and the office extrapolate the same last sent position, and the phone sends only when the truth
  leaves the stated bound (dead reckoning);
- what is sent goes in batches, because every separate transfer keeps the mobile radio awake for seconds.

What the bound means: at each fix the phone took, the office's model was within "pe" metres of that fix once
everything was delivered. Between two fixes nothing was measured.
"""
import math

ACQUIRE, MOVING, STOPPED, PARKED, VERIFY = "a", "m", "s", "p", "v"

P = {
    "FIX_MS": 5000, "FIX_CHG_MS": 2000, "FIX_FAST_MS": 1000, "FIX_LOW_MS": 300000,
    "ACQUIRE_MAX_MS": 120000, "ACC_OK_M": 50,
    "STOP_MS": 0.5, "STOP_FOR_MS": 20000,          # moving -> stopped
    "GO_MS": 1.5, "GO_FIXES": 2, "GO_M": 25,       # stopped -> moving
    "PARK_AFTER_MS": 120000,                       # stopped -> parked, GPS off
    "VERIFY_MAX_MS": 45000, "VERIFY_MS": 3.0, "VERIFY_FOR_MS": 10000, "VERIFY_M": 150,
    "FALSE_MAX": 3, "FALSE_WINDOW_MS": 600000, "MUTE_MS": 120000,
    "BEAT_PARKED_MS": 900000, "BEAT_MOVING_MS": 60000, "CHECK_MS": 1800000, "CHECK_NOSENSOR_MS": 60000,
    "CHECK_BLIND_MS": 300000, "GAP_MS": 60000, "LOST_MS": 300000,       # no sky: tunnel, garage
    "CHECK_MAX_MS": 45000,
    "BOUND_M": 30, "BOUND_LOW_M": 60, "BOUND_MAX_M": 100, "ACC_K": 2, "TURN_DEG": 25, "HORIZON_MS": 120000,
    "SMOOTH_MS": 20000, "SMOOTH_DEG": 12, "TRAIL_MS": 5000,
    "FLUSH_MS": 60000, "FLUSH_CHG_MS": 15000, "FLUSH_LOW_MS": 120000, "FLUSH_ITEMS": 40, "FLUSH_WATCHED_MS": 5000,
    "BAT_SAVE": 0.30, "BAT_LOW": 0.15,
}
M_DEG = 111320.0


def dist_m(lat0, lon0, lat1, lon1):
    k = max(1e-6, abs(math.cos(math.radians(lat0))))
    return math.hypot((lon1 - lon0) * M_DEG * k, (lat1 - lat0) * M_DEG)


def predict(item, t):
    """Where the office draws the vehicle at t from the last sent position; it freezes at the horizon."""
    v, cog = item.get("speed") or 0.0, item.get("cog")
    if item.get("st") != MOVING or cog is None:
        return item["lat"], item["lon"]
    d = v * max(0, min(t - item["t"], P["HORIZON_MS"])) / 1000.0
    r = math.radians(cog)
    k = max(1e-6, abs(math.cos(math.radians(item["lat"]))))
    return item["lat"] + d * math.cos(r) / M_DEG, item["lon"] + d * math.sin(r) / (M_DEG * k)


def course(recent):
    """(speed, cog) averaged over the last fixes back to the last sharp turn: one fix alone has too much noise in its
    heading, and at 100 km/h three degrees are 30 m after 20 seconds. (A turn rate was tried in scripts/track_sim.py
    and made more messages, not fewer.)"""
    end = recent[-1]
    if end["cog"] is None:
        return end["speed"], None
    sd = sv = n = 0
    for f in reversed(recent):
        if f["cog"] is None or end["t"] - f["t"] > P["SMOOTH_MS"]:
            break
        d = (f["cog"] - end["cog"] + 180) % 360 - 180
        if abs(d) > P["SMOOTH_DEG"]:
            break
        sd, sv, n = sd + d, sv + f["speed"], n + 1
    v = sv / n
    return v if abs(v - end["speed"]) < 1 else end["speed"], (end["cog"] + sd / n) % 360


class TrackPolicy:
    """Feed it fixes, motion triggers and the clock. Read gps_ms (None = GPS off), sensor (armed or not), and take
    what it returns: a list of batches, each a list of items to seal and send together."""

    def __init__(self, t, has_sensor=True, battery=1.0, charging=False):
        self.has_sensor, self.battery, self.charging, self.watched = has_sensor, battery, charging, False
        self.state, self.since = ACQUIRE, t
        self.last = None                # last sent position, the one the office extrapolates
        self.skipped = None             # last fix that was not sent: sent before a correction, so corners survive
        self.anchor = None              # where the vehicle stopped or parked
        self.vmax = 0.0
        self.recent = []                # the last fixes, for a steady heading
        self.heard, self.good = t, None # the last usable fix: when, and the fix itself
        self.blind = False              # no sky at the last look
        self.still = t                  # since when a stopped vehicle has not moved at all
        self.slow_since = self.fast_since = None
        self.go = 0
        self.beat_t = self.check_t = t  # last beat sent, last check of a parked vehicle
        self.checking = None            # start of the single check fix
        self.woken, self.trail = None, []       # when the sensor fired, and the fixes since
        self.false, self.muted = [], 0
        self.queue, self.queue_t, self.flush_t, self.low_fix = [], None, t, None

    # ---- what the phone should have switched on now
    @property
    def saving(self):
        return not self.charging and self.battery < P["BAT_SAVE"]

    @property
    def low(self):
        return not self.charging and self.battery < P["BAT_LOW"]

    @property
    def gps_ms(self):
        if self.state in (ACQUIRE, VERIFY) or self.checking is not None:
            return P["FIX_FAST_MS"]
        if self.state == PARKED:
            return None
        if self.low:
            return P["FIX_LOW_MS"]
        return P["FIX_CHG_MS"] if self.charging else P["FIX_MS"]

    def sensor(self, t):
        return self.has_sensor and self.state == PARKED and t >= self.muted

    # ---- inputs
    def on_fix(self, t, lat, lon, acc=0.0, speed=None, cog=None):
        speed = max(0.0, speed or 0.0)
        fix = {"k": "p", "t": t, "lat": lat, "lon": lon, "acc": acc, "speed": speed, "cog": cog}
        self.vmax = max(self.vmax, speed)
        self.recent = [f for f in self.recent if t - f["t"] <= P["SMOOTH_MS"]] + [fix]
        if acc and acc > P["ACC_OK_M"] and self.state != MOVING:
            return self.tick(t)
        quiet, self.heard, self.good, self.blind = t - self.heard, t, fix, False
        if self.state in (MOVING, STOPPED) and quiet >= P["GAP_MS"] + self.gps_ms:
            self._gap(t, quiet)         # out of a tunnel
        if self.checking is not None and self.anchor is None:
            self.checking = None
            self._to(ACQUIRE, t)
        if self.checking is not None:
            seen, self.checking, self.check_t = self.check_t, None, t
            if dist_m(self.anchor["lat"], self.anchor["lon"], lat, lon) > P["VERIFY_M"]:
                self._send(dict(self.anchor, t=seen, speed=0.0))    # it still stood here at the last check
                self._to(MOVING, t)             # towed, on a ferry, or the sensor missed the start
                self._send(fix)
                return self._flush(t)
            return self.tick(t)
        if self.state == ACQUIRE:
            self._to(MOVING if speed >= P["GO_MS"] else STOPPED, t)
            self.anchor = fix
            self._send(fix)
            return self._flush(t)
        if self.state == VERIFY:
            return self._verify(t, fix)
        if self.state == STOPPED:
            self.go = self.go + 1 if speed > P["GO_MS"] else 0
            far = dist_m(self.anchor["lat"], self.anchor["lon"], lat, lon) > max(P["GO_M"], P["ACC_K"] * acc)
            if self.go >= P["GO_FIXES"] or far:
                self._to(MOVING, t)
                self._send(fix)
            elif speed >= P["STOP_MS"]:
                self.still = t          # creeping in a jam is not parking
            elif t - self.still >= P["PARK_AFTER_MS"]:
                self._to(PARKED, t)
                self._send(dict(self.anchor, t=t, speed=0.0))
                return self._flush(t)
            if self.state == STOPPED and t - self.last["t"] >= P["BEAT_MOVING_MS"]:
                self._send(fix)         # a long jam: the office hears that the phone is alive
            return self.tick(t)
        if self.state == MOVING:
            self._moving(t, fix)
        return self.tick(t)

    def on_motion(self, t):
        """The motion sensor fired (or the charger was plugged in): look, but do not call it a trip yet."""
        if self.state == PARKED and t >= self.muted:
            self.checking = None
            self._to(VERIFY if self.anchor else ACQUIRE, t)
            self.woken, self.trail = t, []
        return self.tick(t)

    def on_battery(self, t, battery, charging):
        plugged = charging and not self.charging
        self.battery, self.charging = battery, charging
        return self.on_motion(t) if plugged else self.tick(t)

    def tick(self, t):
        """The clock: call it at every fix and every alarm."""
        age = t - self.since
        if self.state in (ACQUIRE, MOVING, STOPPED) and t - self.heard >= self._lost_after():
            # an underground garage, or a long tunnel: the GPS may not search for hours; the sensor and the check wake it
            self._gap(t, t - self.heard)
            self.anchor = self.good
            self._to(PARKED, t)
            self.blind = True
            return self._flush(t)
        elif self.state == VERIFY and age >= P["VERIFY_MAX_MS"]:
            self._false(t)
        elif self.state == PARKED:
            if self.checking is None and t - self.check_t >= self._every():
                self.checking = t
            elif self.checking is not None and t - self.checking >= P["CHECK_MAX_MS"]:
                self.checking, self.check_t, self.blind = None, t, True     # no sky in a garage: try again later
            if t - self.beat_t >= P["BEAT_PARKED_MS"]:
                self.beat_t = t
                self._queue({"k": "b", "t": t, "st": PARKED, "bat": round(self.battery, 2), "chg": self.charging})
                return self._flush(t)
        if not self.queue:
            return []
        if self.watched:
            wait = P["FLUSH_WATCHED_MS"]
            return self._flush(t) if t - self.flush_t >= wait else []
        wait = P["FLUSH_CHG_MS"] if self.charging else P["FLUSH_LOW_MS"] if self.saving else P["FLUSH_MS"]
        if t - self.queue_t >= wait or len(self.queue) >= P["FLUSH_ITEMS"]:
            return self._flush(t)
        return []

    def next_alarm(self, t):
        """When a parked phone must wake by itself (beat, check, end of the mute); None while the GPS runs."""
        if self.state != PARKED or self.checking is not None:
            return None
        due = [self.beat_t + P["BEAT_PARKED_MS"], self.check_t + self._every()]
        if self.muted > t:
            due.append(self.muted)
        return max(t, min(due))

    def stop(self, t):
        """End of the shift: whatever waits goes out."""
        return self._flush(t)

    # ---- inside
    def _every(self):
        return P["CHECK_MS"] if self.has_sensor else P["CHECK_BLIND_MS"] if self.blind else P["CHECK_NOSENSOR_MS"]

    def _lost_after(self):
        return P["ACQUIRE_MAX_MS"] if self.state == ACQUIRE else P["LOST_MS"] + self.gps_ms

    def _gap(self, t, dur):
        if self.skipped:
            self._send(self.skipped)    # the last place seen before the silence
        self._queue({"k": "g", "t": t, "dur": dur, "why": "nofix"})

    def _to(self, state, t):
        if state == ACQUIRE:
            self.heard = t
        self.state, self.since, self.still = state, t, t
        self.slow_since = self.fast_since = None
        self.go = 0
        if state == PARKED:
            self.beat_t = self.check_t = t
            self.checking = None

    def _bound(self, acc):
        low = P["BOUND_LOW_M"] if self.saving else P["BOUND_M"]
        return min(P["BOUND_MAX_M"], max(low, P["ACC_K"] * (acc or 0)))

    def _moving(self, t, fix):
        slow = fix["speed"] < P["STOP_MS"]
        self.slow_since = (self.slow_since if self.slow_since is not None else t) if slow else None
        if slow and t - self.slow_since >= P["STOP_FOR_MS"]:
            self._to(STOPPED, t)
            self.anchor = fix
            self._send(fix)
            return
        last = self.last
        lat, lon = predict(last, t)
        off = dist_m(lat, lon, fix["lat"], fix["lon"]) > self._bound(fix["acc"])
        turn = False
        if fix["cog"] is not None and last["cog"] is not None and fix["speed"] >= P["GO_MS"]:
            turn = abs((fix["cog"] - last["cog"] + 180) % 360 - 180) > P["TURN_DEG"]
        if off or turn:
            if self.skipped and self.skipped["t"] > last["t"]:
                self._send(self.skipped)
            self._send(fix)
        elif t - last["t"] >= P["BEAT_MOVING_MS"]:
            self._send(fix)
        else:
            self.skipped = fix

    def _verify(self, t, fix):
        fast = fix["speed"] >= P["VERIFY_MS"]
        self.fast_since = (self.fast_since if self.fast_since is not None else t) if fast else None
        far = dist_m(self.anchor["lat"], self.anchor["lon"], fix["lat"], fix["lon"]) > P["VERIFY_M"]
        if not self.trail or t - self.trail[-1]["t"] >= P["TRAIL_MS"]:
            self.trail.append(fix)
        if far or (fast and t - self.fast_since >= P["VERIFY_FOR_MS"]):
            woken = self.woken
            self._to(MOVING, t)
            self._send(dict(self.anchor, t=woken, speed=0.0))      # the trip began when the sensor fired
            for f in self.trail:                                    # and its first metres are kept
                if f["t"] < t:
                    self._send(f)
            self._send(fix)
            self.false = []
            return self._flush(t)
        return self.tick(t)

    def _false(self, t):
        """Someone moved the phone in a parked vehicle: the GPS goes off again, the sensor rests after three."""
        beat, check = self.beat_t, self.check_t
        self._to(PARKED, t)
        self.beat_t, self.check_t = beat, check
        self.false = [x for x in self.false if t - x < P["FALSE_WINDOW_MS"]] + [t]
        if len(self.false) >= P["FALSE_MAX"]:
            self.false, self.muted = [], t + P["MUTE_MS"]

    def _send(self, fix):
        item = dict(fix)
        if self.state == MOVING and fix["t"] == self.recent[-1]["t"]:
            item["speed"], item["cog"] = course(self.recent)
        item.update(st=self.state, pe=round(self._bound(fix.get("acc")), 1), vm=round(self.vmax, 1))
        self.vmax, self.skipped, self.last = 0.0, None, item
        self._queue(item)

    def _queue(self, item):
        if not self.queue:
            self.queue_t = item["t"]
        self.queue.append(item)

    def _flush(self, t):
        if not self.queue:
            return []
        out, self.queue, self.flush_t = self.queue, [], t
        return [out]
