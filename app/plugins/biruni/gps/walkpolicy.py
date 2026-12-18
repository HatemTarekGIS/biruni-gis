"""The walk traverse rules: when the GPS runs, what is recorded between fixes, and what is queued for sending.

Pure Python, no Qt. The Android app carries the same rules in Kotlin; the shared vectors in
tests/vectors/walkpolicy.json keep the two alike, so a change here needs new vectors and a new app.

A walking surveyor's phone keeps only the steps (one heading byte and one interval byte each) and asks the GPS for a fix
when the error budget of the path since the last fix says it is time. Each stretch between two fixes is a "segment",
sent in chunks (items "seg"); the office adjusts the chain of segments of one run onto all its fixes (walkadjust.py).
Standing is GPS off with beats and check fixes. No fix is rejected for being far from the steps: it is accepted and, when
farther than the counted steps explain, counted in `warned`. Only a movement without steps (a ride) is held back, and is
accepted only on the second agreeing fix, judged by the fix's own speed. Nothing is learned from earlier stretches: the
phone keeps the anchors of the current run (the last WIN_MAX of them) for its live estimate, and drops them whenever the
heading reference can change or a segment closes with a reason.

States: q = acquire (no position yet), w = walking, h = here (standing), r = riding.
Every number below is a starting value written down before any real walk; scripts/walk_eval.py is what resets them.
"""
import math

try:
    from . import walkfit as wf
except ImportError:                      # loaded by file path (the scripts and the tests): the sibling file
    import importlib.util as _u
    import os as _o
    _spec = _u.spec_from_file_location("walkfit", _o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "walkfit.py"))
    wf = _u.module_from_spec(_spec)
    _spec.loader.exec_module(wf)

ACQUIRE, WALKING, HERE, RIDING = "q", "w", "h", "r"

P = dict(wf.P)
P.update({
    # fix timing
    "FIX_MIN_GAP_MS": 20000, "FIX_MAX_GAP_MS": 120000, "FIX_TIMEOUT_MS": 30000, "ACC_GOOD_M": 15, "ACC_OK_M": 50,
    "POOR_RETRY_MS": 60000, "POOR_RETRY_MAX_MS": 300000, "GPS_FAST_MS": 1000, "WALK_WAKE_MS": 15000,
    # the error budget: L * sqrt(s^2 + sin^2(theta)), s by calibrated (WIN_CAL anchors in the run) or not, theta = 5 deg +
    # 0.05 * turn, at most 30 deg, L = STEP_DEF_M
    "BOUND_M": 8, "BUDGET_S_LEARNED": 0.05, "BUDGET_S_NEW": 0.20,
    "BUDGET_THETA0_DEG": 5, "BUDGET_THETA_K": 0.05, "BUDGET_THETA_MAX_DEG": 30,
    # standing
    "STILL_AFTER_MS": 45000, "STILL_BEAT_MS": 300000, "STILL_CHECK_MS": 900000, "CHECK_NOSENSOR_MS": 60000,
    "RESUME_STEPS": 4, "RESUME_WIN_MS": 10000,
    # rides (the jump bound, JUMP_K and JUMP_SLACK_M, is in walkfit: it only raises a warning)
    "RIDE_MS": 3.0, "RIDE_FIXES": 2, "RIDE_FIX_MS": 60000, "RIDE_GPS_MS": 20000,
    # carry change
    "CARRY_DEG": 35, "CARRY_FOR_MS": 2000,
    # segments and sending
    "LOST_MAX": 0.10, "FLUSH_MS": 120000, "FLUSH_WATCHED_MS": 5000, "FLUSH_ITEMS": 40, "BAT_STEPS_MAX": 200000,
})


def r7(x):
    return wf.rnd(x * 1e7) / 1e7


def r1(x):
    return wf.rnd(x * 10.0) / 10.0


def _safe(fn):
    """Hostile input must never raise out of the policy: a failure is counted in pol.errors (the tests demand zero for
    every sane input) and the call answers with nothing."""
    def wrapped(self, *a, **k):
        try:
            return fn(self, *a, **k)
        except Exception:
            self.errors += 1
            return []
    wrapped.__name__, wrapped.__doc__ = fn.__name__, fn.__doc__
    return wrapped


def _num(v):
    return not isinstance(v, bool) and wf.finite(v)


class CarryWatch:
    """Tells when the phone has been taken from the pocket into the hand, or the other way: the direction of 'up' in the
    phone's own frame (from the game rotation vector) stays more than CARRY_DEG away from the reference for CARRY_FOR_MS.
    The reference then moves to the new carry. feed() returns True once per change."""

    def __init__(self):
        self.ref, self.since = None, None

    @staticmethod
    def up(q):
        try:
            x, y, z, w = (float(v) for v in q)
        except (TypeError, ValueError):
            return None
        if not wf.finite(x, y, z, w):
            return None
        n = math.sqrt(x * x + y * y + z * z + w * w)
        if n < 1e-9:
            return None
        x, y, z, w = x / n, y / n, z / n, w / n
        return (2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y))

    def feed(self, t, q):
        u = self.up(q)
        if u is None or not _num(t):
            return False
        if self.ref is None:
            self.ref = u
            return False
        c = max(-1.0, min(1.0, sum(a * b for a, b in zip(u, self.ref))))
        if math.degrees(math.acos(c)) <= P["CARRY_DEG"]:
            self.since = None
            return False
        if self.since is None:
            self.since = t
            return False
        if t - self.since >= P["CARRY_FOR_MS"]:
            self.ref, self.since = u, None
            return True
        return False


class WalkPolicy:
    """Feed it fixes, step batches, carry changes, motion triggers and the clock. Read gps_ms (None = GPS off), sensor
    (motion trigger armed or not) and due (when the phone must wake by itself), and take what each call returns: a list
    of batches, each a list of items to seal and send together."""

    def __init__(self, t, has_sensor=True, battery=1.0, charging=False):
        t = int(t)
        self.has_sensor, self.battery, self.charging, self.watched = has_sensor, battery, charging, False
        self.state, self.now, self.errors = ACQUIRE, t, 0
        self.run = self._empty_run()    # the anchors of the current run of segments (see _run_start)
        self.warned = 0                 # accepted fixes farther from the last one than the counted steps explain
        self.anchor = None             # the last accepted fix: {"t", "lat", "lon", "acc", "speed"}
        self.ref_t, self.act_t = t, t   # since when the position reference stands; the last step or start of walking
        self.seg, self.next_i = None, 0
        self.since_n = 0                # steps since the reference position (also while no segment is open)
        self.det_total, self.ctr_last, self.ctr_first = 0, None, None
        self.want, self.want_why, self.best, self.att_t = None, None, None, None
        self.cands, self.cand_kind = [], None
        self.pending_close = False
        self.retry_ms, self.retry_at = P["POOR_RETRY_MS"], None
        self.beat_t = self.check_t = t
        self.resume = []
        self.fast_t = t
        self.queue, self.queue_t, self.flush_t = [], None, t
        self.rej, self.rejected = 0, []
        self._attempt(t, "start")

    # ---- what the phone should have switched on now
    @property
    def gps_ms(self):
        if self.want is not None:
            return P["GPS_FAST_MS"]
        return P["RIDE_GPS_MS"] if self.state == RIDING else None

    @property
    def sensor(self):
        return self.has_sensor and self.state == HERE

    @property
    def due(self):
        """The next time the phone must wake by itself, or None."""
        c = []
        if self.want is not None:
            c.append(self._limit())
        if self.retry_at is not None:
            c.append(self.retry_at)
        if self.state == WALKING:
            c += [self.now + P["WALK_WAKE_MS"], self.act_t + P["STILL_AFTER_MS"], self.ref_t + P["FIX_MAX_GAP_MS"]]
        elif self.state == HERE:
            c += [self.beat_t + P["STILL_BEAT_MS"], self.check_t + self._every()]
        elif self.state == RIDING:
            c.append(self.fast_t + P["STILL_AFTER_MS"])
        if self.queue:
            c.append(self.flush_t + P["FLUSH_WATCHED_MS"] if self.watched else self.queue_t + P["FLUSH_MS"])
        return max(self.now, min(c)) if c else None

    # ---- inputs
    def _begin(self, t):
        if not _num(t):
            return None
        self.now = max(self.now, int(t))
        self.rejected = []
        return self.now

    @_safe
    def on_fix(self, t, lat, lon, acc=0.0, speed=None):
        """A GPS fix; speed is the fix's own speed in m/s (None when it has none)."""
        t = self._begin(t)
        if t is None or not _num(lat) or not _num(lon) or not _num(acc if acc is not None else 0.0):
            return []
        acc = 0.0 if acc is None else float(acc)
        if not wf.valid_fix([lat, lon, acc]):
            return []
        speed = float(speed) if _num(speed) and 0.0 <= speed <= 200.0 else None
        fix = {"t": t, "lat": float(lat), "lon": float(lon), "acc": acc, "speed": speed}
        if self.state == RIDING:
            return self._ride_fix(t, fix)
        if self.want is None or acc > P["ACC_OK_M"]:
            return self._tick(t)        # a fix nobody asked for, or a poor one: the attempt times out by itself
        if self.anchor is not None and self._fast_without_steps(fix):
            self._jump(t, dict(fix, why="fast"))
            return self._tick(t)
        self._drop_cands()
        if acc <= P["ACC_GOOD_M"]:
            self._accept(t, fix)
        elif self.best is None or acc < self.best["acc"]:
            self.best = fix
        return self._tick(t)

    @_safe
    def on_steps(self, t, steps, counter=None):
        """steps: [[t_ms, heading_byte], ...] in time order since the last call; counter: the step counter's reading at
        the end of the batch (None when there is none). Every step up to the time of a fix comes before that fix."""
        t = self._begin(t)
        if t is None or not isinstance(steps, (list, tuple)):
            return []
        clean = []
        for s in steps[:2000]:
            if isinstance(s, (list, tuple)) and len(s) == 2 and _num(s[0]) and isinstance(s[1], int) \
                    and not isinstance(s[1], bool) and 0 <= s[1] <= 255:
                clean.append((int(s[0]), s[1]))
        clean.sort(key=lambda s: s[0])
        self.det_total += len(clean)
        if _num(counter) and counter >= 0:
            counter = int(counter)
            if self.ctr_last is not None and counter < self.ctr_last:
                self.ctr_first = counter - self.det_total      # the counter restarted
            if self.ctr_first is None:
                self.ctr_first = counter - self.det_total
            self.ctr_last = counter
        if clean:
            self._steps(t, clean)
        return self._tick(t)

    @_safe
    def on_carry(self, t, restart=False):
        """The phone was carried differently (pocket / hand), or the rotation sensor restarted: the heading reference
        is new, so the segment breaks and the run of anchors starts again."""
        t = self._begin(t)
        if t is None:
            return []
        self._run_clear()
        self.resume = []
        if self.seg is not None:
            self._close_seg(t, why="carry")
            self.pending_close = False
        if self.state == WALKING and self.want is None:
            self._attempt(t, "carry")
        return self._tick(t)

    @_safe
    def on_motion(self, t):
        """The phone's motion trigger fired (a standing phone only): look with one fix."""
        t = self._begin(t)
        if t is None:
            return []
        if self.state == HERE and self.want is None and not self.pending_close \
                and (self.att_t is None or t - self.att_t >= P["FIX_MIN_GAP_MS"]):
            self._attempt(t, "motion")
        return self._tick(t)

    @_safe
    def on_battery(self, t, battery, charging):
        t = self._begin(t)
        if t is None:
            return []
        if _num(battery):
            self.battery = max(0.0, min(1.0, float(battery)))
        self.charging = bool(charging)
        return self._tick(t)

    @_safe
    def tick(self, t):
        t = self._begin(t)
        return [] if t is None else self._tick(t)

    @_safe
    def stop(self, t):
        """End of the shift: the open segment is closed without a closing fix and everything waiting goes out."""
        t = self._begin(t)
        if t is None:
            return []
        for c in self.cands:
            self._reject(c["t"], c.get("why", "fast"))
        self.cands, self.cand_kind, self.want, self.best = [], None, None, None
        if self.seg is not None:
            self._close_seg(t, why="end")
        self._run_clear()
        return self._flush(t)

    # ---- the clock
    def _every(self):
        return P["STILL_CHECK_MS"] if self.has_sensor else P["CHECK_NOSENSOR_MS"]

    def _limit(self):
        lim = self.want + P["FIX_TIMEOUT_MS"]
        if self.cands:
            lim = max(lim, self.cands[-1]["t"] + P["RIDE_FIX_MS"])
        return lim

    def _blocked(self, t):
        return self.retry_at is not None and t < self.retry_at

    def _attempt(self, t, why):
        self.want, self.want_why, self.best, self.att_t = t, why, None, t

    def _tick(self, t):
        self._timeout(t)
        self._stand(t)
        self._ask(t)
        if self.state == HERE and t - self.beat_t >= P["STILL_BEAT_MS"]:
            self.beat_t = t
            self._queue({"k": "beat", "t": t, "sc": self._sc(), "bat": wf.rnd(self.battery * 100), "chg": bool(self.charging)})
        return self._flush_due(t)

    def _timeout(self, t):
        if self.want is None or t < self._limit():
            return
        for c in self.cands:
            self._reject(c["t"], c.get("why", "fast"))
        self.cands, self.cand_kind = [], None
        if self.best is not None:
            fix, self.best = self.best, None
            self._accept(t, fix)
            return
        self.want, self.best = None, None
        self.retry_at = t + self.retry_ms
        self.retry_ms = min(P["POOR_RETRY_MAX_MS"], self.retry_ms * 2)
        if self.pending_close:
            self.pending_close = False
            self._close_seg(t, why="pause")

    def _stand(self, t):
        if self.state == WALKING and t - self.act_t >= P["STILL_AFTER_MS"]:
            self.state, self.beat_t, self.check_t, self.resume = HERE, t, t, []
            seg = self.seg
            if seg is not None:
                if self.want is not None:
                    self.pending_close = True
                elif len(seg["st"]) >= P["FIT_MIN_STEPS"] and not self._blocked(t):
                    self._attempt(t, "pause")
                    self.pending_close = True
                else:
                    self._close_seg(t, why="pause")
        elif self.state == RIDING and t - self.fast_t >= P["STILL_AFTER_MS"]:
            self.state, self.beat_t, self.check_t, self.resume = HERE, t, t, []
            self.since_n = 0

    def _ask(self, t):
        """Start a fix attempt when the rules say so."""
        if self.want is not None or self.state == RIDING or self._blocked(t):
            return
        if self.state == ACQUIRE:
            self._attempt(t, "start")
        elif self.state == WALKING:
            gap = t - self.ref_t
            if self.seg is None:
                self._attempt(t, "lost")
            elif gap >= P["FIX_MAX_GAP_MS"]:
                self._attempt(t, "gap")
            elif gap >= P["FIX_MIN_GAP_MS"] and self._budget() >= P["BOUND_M"]:
                self._attempt(t, "budget")
        elif self.state == HERE and not self.pending_close and t - self.check_t >= self._every():
            self.check_t = t
            self._attempt(t, "check")

    def _budget(self):
        """The error budget in metres of the path since the last fix: L * sqrt(s^2 + sin^2(theta)), L = STEP_DEF_M. The
        step scale counts as known (the smaller s) once the run has WIN_CAL anchors."""
        cal = self.run["n"] >= P["WIN_CAL"]
        s = P["BUDGET_S_LEARNED"] if cal else P["BUDGET_S_NEW"]
        turn = self.seg["turn"] if self.seg is not None else 0.0
        th = min(P["BUDGET_THETA_MAX_DEG"], P["BUDGET_THETA0_DEG"] + P["BUDGET_THETA_K"] * turn)
        return (self.since_n + self._lost_now()) * P["STEP_DEF_M"] * math.sqrt(s * s + math.sin(math.radians(th)) ** 2)

    # ---- the run of anchors
    @staticmethod
    def _empty_run():
        """n: anchors in the run; win: the last WIN_MAX of them as (p, x, y, sigma, t, node) with p the nominal path point,
        (x, y) the fix in the plane of the run's first fix (org), node the step index; p: the path point now; steps: steps
        in the run; pc: the path covariance since the last anchor (cxx, cxy, cyy)."""
        return {"n": 0, "win": [], "p": 0j, "steps": 0, "pc": [0.0, 0.0, 0.0], "org": None}

    def _run_clear(self):
        self.run = self._empty_run()

    def _run_start(self, fix):
        self.run = self._empty_run()
        self.run["org"] = (fix["lat"], fix["lon"])
        self._run_anchor(fix)

    def _run_anchor(self, fix):
        """The fix is an anchor at the current end of the run's path."""
        run = self.run
        x, y = wf.to_plane(run["org"][0], run["org"][1], fix["lat"], fix["lon"])
        run["win"].append((run["p"], x, y, wf.anchor_sigma(fix["acc"]), fix["t"], run["steps"]))
        run["win"] = run["win"][-P["WIN_MAX"]:]
        run["n"] += 1
        run["pc"] = [0.0, 0.0, 0.0]

    def _run_step(self, h, sign=1):
        """A step of heading h (radians) joins the run's path (sign 1) or leaves it (sign -1: a step after a fix that was
        counted before the fix was known to come first)."""
        run = self.run
        if run["n"] == 0:
            return
        run["p"] += sign * P["STEP_DEF_M"] * complex(math.cos(h), math.sin(h))
        run["steps"] += sign
        for k, v in enumerate(wf.path_cov([h], 0, 1)):
            run["pc"][k] += sign * v

    def live_fit(self):
        """The window fit of the run's last anchors, or None."""
        return wf.window_fit([(a[0], complex(a[1], a[2]), a[3], a[5]) for a in self.run["win"]])

    def live(self):
        """The live estimate of the walker now: wf.live_estimate over the run, with "lat" and "lon" added (None when the
        run has no anchor). k is the number of anchors behind it, at most WIN_MAX."""
        run = self.run
        if run["n"] == 0:
            return None
        last = run["win"][-1]
        out = wf.live_estimate(self.live_fit(), len(run["win"]), run["p"], tuple(run["pc"]), complex(last[1], last[2]))
        if out is not None:
            out["lat"], out["lon"] = wf.from_plane(run["org"][0], run["org"][1], out["x"], out["y"])
        return out

    # ---- fixes
    def _fast_without_steps(self, fix):
        """The fix's own speed is a vehicle's while the steps since the last fix are far slower (or none)."""
        if fix["speed"] is None or fix["speed"] < P["RIDE_MS"]:
            return False
        dt = (fix["t"] - self.ref_t) / 1000.0
        step_speed = (self.since_n + self._lost_now()) * P["STEP_DEF_M"] / dt if dt > 0 else 0.0
        return step_speed < P["RIDE_MS"] / 2.0

    def _reject(self, t, why):
        self.rej += 1
        self.rejected.append([t, why])

    def _drop_cands(self):
        for c in self.cands:
            self._reject(c["t"], c.get("why", "fast"))
        self.cands, self.cand_kind = [], None

    @staticmethod
    def _agree(a, b):
        """How two fixes that both jumped agree: "ride" (both fast, and their distance is what the speed says) or "stay"
        (both are at the same new place); None when they do not."""
        dt = (b["t"] - a["t"]) / 1000.0
        d = wf.dist_m(a["lat"], a["lon"], b["lat"], b["lon"])
        sa, sb = a["speed"], b["speed"]
        if sa is not None and sb is not None and sa >= P["RIDE_MS"] and sb >= P["RIDE_MS"] and dt > 0:
            v = (sa + sb) / 2.0
            if abs(d - v * dt) <= P["JUMP_SLACK_M"] + 0.5 * v * dt:
                return "ride"
        if d <= P["JUMP_SLACK_M"] + a["acc"] + b["acc"]:
            return "stay"
        return None

    def _jump(self, t, fix):
        ch = self.cands
        kind = None
        if ch and t - ch[-1]["t"] <= P["RIDE_FIX_MS"]:
            kind = self._agree(ch[-1], fix)
        if kind is None or (self.cand_kind is not None and kind != self.cand_kind):
            self._drop_cands()
            self.cands = [fix]
            return
        ch.append(fix)
        self.cand_kind = kind
        if len(ch) >= max(2, P["RIDE_FIXES"]):
            self._confirm(t)

    def _confirm(self, t):
        ch, kind = self.cands, self.cand_kind
        self.cands, self.cand_kind = [], None
        self.want, self.best, self.pending_close = None, None, False
        self.retry_ms, self.retry_at = P["POOR_RETRY_MS"], None
        if self.seg is not None:
            self._close_seg(ch[0]["t"], why="ride" if kind == "ride" else "lost")
        self._run_clear()
        last = ch[-1]
        self.anchor, self.ref_t, self.since_n, self.resume = last, last["t"], 0, []
        if kind == "ride":
            self.state, self.fast_t = RIDING, last["t"]
        for c in ch:
            self._queue_fix(c)
        if self.state == WALKING:
            self.act_t = last["t"]
            self._open_seg(last["t"], last)

    def _accept(self, t, fix):
        """A fix that passed: it closes the open segment and, unless standing, opens the next one."""
        tf = fix["t"]
        pend, was = self.pending_close, self.state
        late = []
        if self.seg is not None:
            seg = self.seg
            cut = max(seg["sent"] + 1, sum(1 for s in seg["st"] if s[0] <= tf))
            late = seg["st"][cut:]
            seg["st"] = seg["st"][:cut]
            for s in late:              # they come after the fix: they leave this run's path and are added again below
                self._run_step(wf.byte_to_heading(s[1]), -1)
        self.want, self.best, self.pending_close = None, None, False
        self.retry_ms, self.retry_at = P["POOR_RETRY_MS"], None
        if was == HERE and not pend:
            return                      # a check or a look: the person is still here, nothing to send
        if self.anchor is not None and wf.bound_exceeded(wf.dist_m(self.anchor["lat"], self.anchor["lon"], fix["lat"], fix["lon"]),
                                                         self.since_n - len(late), self._lost_now(), self.anchor["acc"], fix["acc"]):
            self.warned += 1            # accepted all the same: the bound only warns
        if was == ACQUIRE:
            self.state, self.act_t = WALKING, tf
        if self.seg is not None:
            self._close_seg(tf, b=fix, why="pause" if pend else None)
            if self.run["n"] > 0 and self.state == WALKING:
                self._run_anchor(fix)   # the run goes on: this fix is the next anchor
        self.anchor, self.ref_t, self.since_n = fix, tf, len(late)
        self._queue_fix(fix)
        if self.state == WALKING:
            self._open_seg(tf, fix)
            for s in late:
                self._add_step(s)
            if late:
                self.act_t = max(self.act_t, late[-1][0])

    def _ride_fix(self, t, fix):
        if fix["acc"] <= P["ACC_OK_M"]:
            self.anchor, self.ref_t = fix, t
            if fix["speed"] is not None and fix["speed"] >= P["RIDE_MS"]:
                self.fast_t = t
            self._queue_fix(fix)
        return self._tick(t)

    def _queue_fix(self, f):
        item = {"k": "p", "t": f["t"], "lat": r7(f["lat"]), "lon": r7(f["lon"]), "acc": r1(f["acc"]), "st": self.state}
        if f["speed"] is not None:
            item["sp"] = r1(f["speed"])
        self._queue(item)

    # ---- steps and segments
    def _lost_now(self):
        s = self.seg
        if s is None or s["ctr0"] is None or self.ctr_last is None:
            return 0
        return max(0, (self.ctr_last - s["ctr0"]) - (self.det_total - s["det0"]))

    def _sc(self):
        if self.ctr_last is not None and self.ctr_first is not None:
            n = self.ctr_last - self.ctr_first
        else:
            n = self.det_total
        return max(0, min(P["BAT_STEPS_MAX"], n))

    def _open_seg(self, t0, a):
        self.seg = {"i": self.next_i, "a": [r7(a["lat"]), r7(a["lon"]), r1(a["acc"])], "a_acc": a["acc"], "t0": t0,
                    "start": t0, "st": [], "sent": 0, "c": 0, "turn": 0.0, "blk": [], "bk": None,
                    "ctr0": self.ctr_last, "det0": self.det_total}
        self.next_i = (self.next_i + 1) & 0xFFFF
        if self.run["n"] == 0:
            self._run_start(a)          # no run goes on from before: this segment's opening fix starts one

    def _steps(self, t, clean):
        st = self.state
        if st == WALKING:
            self.since_n += len(clean) if self.seg is None else 0
            if self.seg is not None:
                for s in clean:
                    if self.seg is None:
                        break
                    self._add_step(s)
                    self.since_n += 1
                self.act_t = max(self.act_t, clean[-1][0])
                self._lost_check(t)
            else:
                self.act_t = max(self.act_t, clean[-1][0])
        elif st == HERE and self.seg is not None:          # a stand waiting for its closing fix: the walk goes on
            self.state, self.pending_close = WALKING, False
            self._steps(t, clean)
        elif st in (HERE, RIDING):
            if st == RIDING and self.anchor is not None and self.anchor["speed"] is not None \
                    and self.anchor["speed"] >= P["RIDE_MS"]:
                return                  # steps inside a moving vehicle are the vehicle's shaking
            self.resume = [s for s in self.resume + clean if s[0] >= clean[-1][0] - P["RESUME_WIN_MS"]]
            if len(self.resume) >= P["RESUME_STEPS"]:
                self._resume()

    def _resume(self):
        steps, self.resume = self.resume, []
        came = self.state
        self.state, self.act_t, self.ref_t, self.since_n = WALKING, steps[0][0], steps[0][0], 0
        self._run_clear()               # after a stand the heading reference may have moved: a new run
        self._open_seg(steps[0][0], self.anchor)
        for s in steps:
            self._add_step(s)
            self.since_n += 1
        self.act_t = steps[-1][0]
        if came == RIDING and self.want is None:
            self._attempt(steps[-1][0], "resume")

    def _add_step(self, s):
        seg = self.seg
        if len(seg["st"]) - seg["sent"] >= P["SEG_MAX_STEPS"]:
            if seg["c"] >= P["CHUNKS_MAX"] - 1:
                self._close_seg(s[0], why="cap")
                return
            self._emit(seg, seg["st"][seg["sent"]:seg["sent"] + P["SEG_MAX_STEPS"]], final=False, t_end=seg["st"][-1][0])
        seg["st"].append(s)
        self._run_step(wf.byte_to_heading(s[1]))
        seg["blk"].append(wf.byte_to_heading(s[1]))
        if len(seg["blk"]) >= P["TURN_BLOCK"]:          # the turn is counted between block means, not step to step
            sx = sum(math.cos(h) for h in seg["blk"])
            sy = sum(math.sin(h) for h in seg["blk"])
            m = math.atan2(sy, sx)
            if seg["bk"] is not None:
                seg["turn"] += abs(math.degrees((m - seg["bk"] + math.pi) % wf.TAU - math.pi))
            seg["bk"], seg["blk"] = m, []

    def _lost_check(self, t):
        seg = self.seg
        if seg is None:
            return
        lost, n = self._lost_now(), len(seg["st"])
        if n + lost >= P["FIT_MIN_STEPS"] and lost / (n + lost) > P["LOST_MAX"]:
            self._close_seg(t, why="lost")
            self.pending_close = False

    def _emit(self, seg, steps, final, t_end, b=None, why=None, fit=None, lost=0):
        """Queue one chunk made of steps (a list of (t, heading byte))."""
        prev, sb = seg["start"], []
        for ts, _ in steps:
            sb.append(wf.dt_to_byte(ts - prev))
            prev = max(prev, ts)
        t_end = max(t_end, prev)
        enc = wf.encode_steps([h for _, h in steps], sb)
        item = {"k": "seg", "t": t_end, "d": max(1, min(7200000, t_end - seg["start"])), "i": seg["i"], "c": seg["c"],
                "e": 1 if final else 0, "n": len(steps), "h": enc[0], "s": enc[1],
                "f": fit["f"] if final else 0, "lost": min(600, lost) if final else 0}
        if seg["c"] == 0:
            item["a"] = seg["a"]
        if final and b is not None:
            item["b"] = b
        if final and why:
            item["why"] = why
        if not final:
            item["why"] = "cap"
        self._queue(item)
        seg["start"], seg["c"] = prev, seg["c"] + 1
        seg["sent"] += len(steps)

    def _close_seg(self, t_end, b=None, why=None):
        """Close the open segment: queue its last chunk (nothing when no step is waiting). A closing reason, or no chunk
        to send, ends the run: the office would not chain across it either."""
        lost = self._lost_now()
        seg, self.seg = self.seg, None
        if why or seg is None or len(seg["st"]) <= seg["sent"]:
            self._run_clear()
        if seg is None or len(seg["st"]) <= seg["sent"]:
            return
        hb, sb, prev = [], [], seg["t0"]
        for ts, h in seg["st"]:
            hb.append(h)
            sb.append(wf.dt_to_byte(ts - prev))
            prev = max(prev, ts)
        bw = None if b is None else [r7(b["lat"]), r7(b["lon"]), r1(b["acc"])]
        whole = {"a": seg["a"], "b": bw, "n": len(hb), "h": wf.b64u_encode(bytes(hb)), "s": wf.b64u_encode(bytes(sb)),
                 "t": t_end, "d": max(1, t_end - seg["t0"])}
        fit = wf.fit_segment(whole) if len(hb) <= P["SEG_MAX_STEPS"] * P["CHUNKS_MAX"] else None
        fit = fit or {"f": 0, "z": None}
        self._emit(seg, seg["st"][seg["sent"]:], final=True, t_end=t_end, b=bw, why=why, fit=fit, lost=lost)

    # ---- sending
    def _queue(self, item):
        if not self.queue:
            self.queue_t = self.now
        self.queue.append(item)

    def _flush(self, t):
        if not self.queue:
            return []
        out, self.queue, self.flush_t = self.queue, [], t
        return [out]

    def _flush_due(self, t):
        if not self.queue:
            return []
        if self.watched:
            return self._flush(t) if t - self.flush_t >= P["FLUSH_WATCHED_MS"] else []
        if t - self.queue_t >= P["FLUSH_MS"] or len(self.queue) >= P["FLUSH_ITEMS"]:
            return self._flush(t)
        return []
