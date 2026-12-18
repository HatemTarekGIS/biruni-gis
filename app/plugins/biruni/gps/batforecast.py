"""When will the battery run out, said only when the phone's own log can say it.

Pure Python, no Qt. The Android app carries the same rules in Kotlin; the shared vectors in
tests/vectors/batforecast.json keep the two alike, so a change here needs new vectors and a new app.

Input: the text of the app's BatteryLog (one CSV line per state change and every ten minutes while awake) in the old form
with 11 columns
    wall_ms,elapsed_ms,charge_uah,level_pct,charging,state,gps_s,fixes,flushes,wakeups,why
or the new form that appends
    mode,steps,sens_s,wl_s,gps_on,rej,screen
The reader skips what it cannot read. The level in percent is the base: the charge counter means different things on
different makers' phones, so it is not used here.

What it does: it takes pairs of log lines (4 to 30 minutes apart, the same boot, neither charging, the same mode, the
last 21 days) and divides the percent dropped by the hours passed. It speaks only when that mode has at least 3 hours,
12 pairs and 2 different days behind it; otherwise it returns None, and it never fills a gap with an invented figure. After
45 minutes of the present run the run's own rate replaces the history. The result is an estimate and is to be shown as
one: drain depends heavily on the screen.
"""
import math

P = {
    "PAIR_MIN_MS": 240000, "PAIR_MAX_MS": 1800000, "WINDOW_DAYS": 21,
    "MIN_HOURS": 3.0, "MIN_PAIRS": 12, "MIN_DAYS": 2,
    "TODAY_MIN_MS": 2700000, "TODAY_MIN_DROP_PCT": 2, "RUN_BREAK_MS": 10800000,
    "BOOT_SKEW_MS": 60000, "LAST_MAX_AGE_MS": 3600000,
    "REPEAT_MOVE_MS": 1200000, "REPEAT_GAP_MS": 1800000,
    "MAX_CHARS": 4000000, "MAX_LINES": 100000,
}
DAY_MS = 86400000
HOUR_MS = 3600000.0


def _num(s):
    try:
        v = float(s)
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (math.inf, -math.inf) else None


def parse_log(text):
    """The readable lines of a BatteryLog as dicts {"wall", "el", "uah", "lvl", "chg", "mode"}, in file order. A line
    needs at least 5 numeric columns; the mode is "" for the old form."""
    if not isinstance(text, str):
        return []
    rows = []
    for line in text[:P["MAX_CHARS"]].split("\n")[:P["MAX_LINES"]]:
        c = line.strip().split(",")
        if len(c) < 5:
            continue
        wall, el, uah, lvl, chg = (_num(v) for v in c[:5])
        if wall is None or el is None or lvl is None or chg is None or not 0 <= lvl <= 100 or wall < 0 or el < 0:
            continue
        mode = "".join(ch for ch in c[11] if ch.isalnum() or ch in "-_")[:12] if len(c) > 11 else ""
        rows.append({"wall": int(wall), "el": int(el), "uah": -1 if uah is None else int(uah), "lvl": lvl,
                     "chg": chg != 0, "mode": mode})
    return rows


def _same_boot(a, b):
    d = b["el"] - a["el"]
    return d > 0 and abs((b["wall"] - a["wall"]) - d) <= P["BOOT_SKEW_MS"]


def pairs(rows, mode, since_wall=None):
    """Non-overlapping pairs (i, j) for one mode: line j is the first line at least 4 minutes after line i, at most 30
    minutes after it, and every line from i to j is the same boot, not charging and in that mode. Returns dicts
    {"w0", "w1", "dt", "drop", "i", "j"}; pairs where the level rose are left out."""
    out, i, n = [], 0, len(rows)
    while i < n - 1:
        a = rows[i]
        ok, j, dt = (not a["chg"] and a["mode"] == mode), i + 1, 0
        while ok and j < n:
            b = rows[j]
            if b["chg"] or b["mode"] != mode or not _same_boot(rows[j - 1], b):
                ok = False
                break
            dt = b["wall"] - a["wall"]
            if dt >= P["PAIR_MIN_MS"]:
                break
            j += 1
        if ok and j < n and P["PAIR_MIN_MS"] <= dt <= P["PAIR_MAX_MS"]:
            drop = a["lvl"] - rows[j]["lvl"]
            if drop >= 0 and (since_wall is None or rows[j]["wall"] >= since_wall):
                out.append({"w0": a["wall"], "w1": rows[j]["wall"], "dt": dt, "drop": drop, "i": i, "j": j})
            i = j
        else:
            i += 1
    return out


def _run_start(rows, mode):
    """The wall time at which the present run began: the last line going back that is still the same mode, boot and
    not charging, without a gap of more than three hours."""
    k = len(rows) - 1
    if k < 0 or rows[k]["chg"] or rows[k]["mode"] != mode:
        return None
    while k > 0:
        a, b = rows[k - 1], rows[k]
        if a["chg"] or a["mode"] != mode or not _same_boot(a, b) or b["wall"] - a["wall"] > P["RUN_BREAK_MS"]:
            break
        k -= 1
    return rows[k]["wall"]


def forecast(text, now_ms, shift_end_ms=None, mode=None, level=None, prev=None):
    """None when nothing honest can be said; otherwise
    {"mode", "src": "history" | "today", "rate": percent per hour (2 decimals), "pairs", "hours" (of history),
     "level", "empty_ms": when the battery runs out, "end_ms": the shift end or None, "level_at_end": percent or None,
     "enough": True when it lasts to the shift end (None without a shift end), "say": True when it should be announced}.
    mode and level default to the last line's. prev = {"t", "empty_ms", "enough"} of the last announcement, or None."""
    rows = parse_log(text)
    if not rows or not isinstance(now_ms, (int, float)) or isinstance(now_ms, bool) or now_ms != now_ms:
        return None
    last = rows[-1]
    mode = last["mode"] if mode is None else mode
    if not mode or last["chg"] or last["mode"] != mode:
        return None
    if now_ms - last["wall"] > P["LAST_MAX_AGE_MS"] or last["wall"] - now_ms > P["LAST_MAX_AGE_MS"]:
        return None
    lvl = last["lvl"] if level is None else level
    if isinstance(lvl, bool) or not isinstance(lvl, (int, float)) or lvl != lvl or not 0 <= lvl <= 100:
        return None
    hist = pairs(rows, mode, now_ms - P["WINDOW_DAYS"] * DAY_MS)
    total = sum(p["dt"] for p in hist)
    days = len(set(p["w1"] // DAY_MS for p in hist))
    if total < P["MIN_HOURS"] * HOUR_MS or len(hist) < P["MIN_PAIRS"] or days < P["MIN_DAYS"]:
        return None
    rate, src = sum(p["drop"] for p in hist) / (total / HOUR_MS), "history"
    start = _run_start(rows, mode)
    if start is not None:
        today = [p for p in hist if p["w0"] >= start]
        t_ms, t_drop = sum(p["dt"] for p in today), sum(p["drop"] for p in today)
        if t_ms >= P["TODAY_MIN_MS"] and t_drop >= P["TODAY_MIN_DROP_PCT"]:
            rate, src = t_drop / (t_ms / HOUR_MS), "today"
    if rate <= 0:
        return None
    empty = int(now_ms + lvl / rate * HOUR_MS)
    out = {"mode": mode, "src": src, "rate": round(rate, 2), "pairs": len(hist), "hours": round(total / HOUR_MS, 1),
           "level": lvl, "empty_ms": empty, "end_ms": None, "level_at_end": None, "enough": None}
    if isinstance(shift_end_ms, (int, float)) and not isinstance(shift_end_ms, bool) and shift_end_ms > now_ms:
        out["end_ms"] = int(shift_end_ms)
        out["level_at_end"] = round(max(0.0, lvl - rate * (shift_end_ms - now_ms) / HOUR_MS), 1)
        out["enough"] = empty >= shift_end_ms
    say = True
    if isinstance(prev, dict) and isinstance(prev.get("t"), (int, float)) and isinstance(prev.get("empty_ms"), (int, float)):
        say = (now_ms - prev["t"] >= P["REPEAT_GAP_MS"]
               and (abs(empty - prev["empty_ms"]) >= P["REPEAT_MOVE_MS"] or out["enough"] != prev.get("enough")))
    out["say"] = say
    return out


def mah_per_hour(text, by_mode=True):
    """Milliamp-hours per hour for each mode from the charge counter: {mode: {"mah_h", "hours", "pairs"}}. For the
    evaluator only (the counter's meaning varies by maker); pairs are those of pairs(), lines with a counter < 0 are
    left out."""
    rows = parse_log(text)
    out = {}
    for mode in sorted(set(r["mode"] for r in rows)):
        key = mode or "(old log)"
        dt = drop = 0.0
        cnt = 0
        for p in pairs(rows, mode):
            a, b = rows[p["i"]], rows[p["j"]]
            if a["uah"] >= 0 and b["uah"] >= 0 and a["uah"] >= b["uah"]:
                dt += p["dt"]
                drop += (a["uah"] - b["uah"]) / 1000.0
                cnt += 1
        if cnt:
            out[key] = {"mah_h": round(drop / (dt / HOUR_MS), 1), "hours": round(dt / HOUR_MS, 2), "pairs": cnt}
    return out
