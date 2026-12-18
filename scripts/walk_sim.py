"""Synthetic walks for the walk traverse: the truth path, and a recorder file in the format the phone's recorder writes.

    python scripts/walk_sim.py --preset drift --seed 3 --out walk.txt [--truth truth.json]
    python scripts/walk_sim.py --list

It makes up what a walking surveyor's phone would have recorded: steps with a step-length error, a heading offset, slow
drift and pocket swing, missed steps, GPS noise and jumps, a poor-sky stretch, standing and a ride in a vehicle. The truth
is exact (one point a second), so a test can ask what the fit gets back. Nothing here is a measurement of a real phone:
the numbers of a preset are what the preset's author chose. Real figures come from scripts/walk_eval.py on a real walk.

Recorder file (text), the format of android/.../WalkRecorder.kt: line 1 "#biruni-walkrec 1", line 2 "#sensors
kind|name|vendor|wake|fifoReserved|fifoMax|mA;kind|name|..." ("kind|none" for a missing sensor), then rows
    G,ns,wall,lat,lon,acc,speed,speedAcc,bearing,alt,gt      a GPS fix, every second
    S,ns                                                       a step detector event
    C,ns,count                                                 the step counter's reading
    R,ns,x,y,z,w                                               the game rotation vector, 10 Hz (device to world)
    B,ns,uah,level                                             battery
    M,ns                                                       the motion trigger fired
ns is the elapsed-realtime clock in nanoseconds; wall is the clock time in milliseconds. In the files made here gt is the
GPS time in milliseconds (the same as wall); the evaluator ignores it. A value the phone did not give is an empty field.
"""
import argparse
import json
import math
import os
import random
import sys

LAT0, LON0 = 24.7, 46.7
M_DEG = 111320.0
WALL0 = 1_766_000_000_000       # an arbitrary wall clock origin (ms)
NS0 = 5_000_000_000             # an arbitrary elapsed clock origin (ns)

DEFAULT = dict(step_len=0.70, step_sd=0.0, offset_deg=0.0, drift_deg_min=0.0, swing_deg=0.0, hnoise_deg=0.0,
               miss=0.0, lose=0.0, cadence=1.8, gps_sigma=0.0, gps_corr=0.9, jump_per_h=0.0, jump_m=(80.0, 200.0),
               poor=None, empty_every=0, random_turns=True, pocket=True, motion_events=True, start_deg=35.0,
               acc_understate=1.0, displace_share=0.0, displace_m=(40.0, 80.0))
# acc_understate: the declared accuracy is the usual one divided by this (a phone that is too sure of itself).
# displace_share / displace_m: this share of the fixes is moved sideways by 40..80 m (one fix at a time, no jump flag).
# With the defaults the output is identical to what it was before these two options existed.
PRESETS = {
    "const": dict(step_len=0.62, offset_deg=40.0),                       # only a constant scale and a constant offset
    "clean": dict(step_len=0.74, offset_deg=17.0),
    "drift": dict(step_len=0.68, step_sd=0.05, offset_deg=25.0, drift_deg_min=2.0, swing_deg=8.0, hnoise_deg=2.0,
                  miss=0.02, lose=0.02, gps_sigma=3.0),
    "rough": dict(step_len=0.66, step_sd=0.06, offset_deg=-30.0, drift_deg_min=3.0, swing_deg=10.0, hnoise_deg=3.0,
                  miss=0.03, lose=0.03, gps_sigma=4.0, jump_per_h=20.0, poor=(500.0, 640.0)),
}
LEGS = {
    "walk": [("walk", 900)],
    "mixed": [("walk", 360), ("stand", 120), ("walk", 300), ("ride", 120), ("stand", 60), ("walk", 300)],
    "loop": [("walk", 120), ("turn", 90), ("walk", 120), ("turn", 90), ("walk", 120), ("turn", 90), ("walk", 120), ("turn", 90)],
}


def ll(x, y):
    return LAT0 + y / M_DEG, LON0 + x / (M_DEG * math.cos(math.radians(LAT0)))


def qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def quat(yaw, pocket):
    """The device-to-world quaternion of a phone whose body has turned by yaw about the vertical. In a pocket the
    phone stands upright (a quarter turn about x), so the device axis that points up is horizontal."""
    qz = (0.0, 0.0, math.sin(yaw / 2), math.cos(yaw / 2))
    q0 = (math.sin(math.pi / 4), 0.0, 0.0, math.cos(math.pi / 4)) if pocket else (0.0, 0.0, 0.0, 1.0)
    return qmul(qz, q0)


def simulate(seed=1, preset="drift", legs="mixed", **over):
    """Returns {"cfg", "truth": {"t": [s], "x": [], "y": [], "steps": [...]}, "rows": [lines]}."""
    cfg = dict(DEFAULT)
    cfg.update(PRESETS.get(preset, {}))
    if legs == "loop":
        cfg["random_turns"] = False           # a square with rounded corners, so that it closes
    cfg.update(over)
    rng = random.Random(seed)
    plan = LEGS[legs] if isinstance(legs, str) else legs
    total = sum(s for _, s in plan)
    off, drift = math.radians(cfg["offset_deg"]), math.radians(cfg["drift_deg_min"]) / 60.0
    swing, hn = math.radians(cfg["swing_deg"]), math.radians(cfg["hnoise_deg"])
    x = y = 0.0
    heading, turn_left, turn_rate, next_turn = math.radians(cfg["start_deg"]), 0, 0.0, 30.0
    tx, ty, tsteps = [x], [y], []
    kind_at, speed_at, hdg_at, motion = [], [], [], []
    step_t, count, counter, counter_at = 0.0, 0, 0, [0]
    detected = []                 # (t_s, true step index) the detector reported
    kinds = []
    for kind, secs in plan:
        kinds += [kind] * secs
    ride_v = rng.uniform(8.0, 14.0)
    for s in range(total):
        kind = kinds[s]
        if s and kinds[s - 1] != kind and kind in ("ride", "walk"):
            if cfg["motion_events"]:
                motion.append(s + rng.uniform(0.5, 4.0))
        if kind == "turn":
            heading += math.radians(90.0) / 90.0
        speed = 0.0
        if kind in ("walk", "turn"):
            if s >= next_turn and kind == "walk" and cfg["random_turns"]:
                turn_left, turn_rate = 3, math.radians(rng.choice((-1, 1)) * rng.uniform(30, 100)) / 3.0
                next_turn = s + rng.uniform(25, 60)
            if turn_left:
                heading += turn_rate
                turn_left -= 1
            step_t = max(step_t, float(s))
            while step_t < s + 1:
                ln = cfg["step_len"] * (1.0 + rng.gauss(0.0, cfg["step_sd"]))
                x, y = x + ln * math.cos(heading), y + ln * math.sin(heading)
                count += 1
                if rng.random() >= cfg["miss"]:               # the counter and the detector both count it
                    counter += 1
                    if rng.random() >= cfg["lose"]:           # the detector's event is not lost
                        detected.append((step_t, heading))
                tsteps.append({"t": round(step_t, 3), "x": x, "y": y, "h": heading})
                step_t += (1.0 / cfg["cadence"]) * (1.0 + rng.gauss(0.0, 0.05))
            speed = cfg["step_len"] * cfg["cadence"]
        elif kind == "ride":
            heading += math.radians(rng.gauss(0.0, 1.5))
            x, y = x + ride_v * math.cos(heading), y + ride_v * math.sin(heading)
            speed = ride_v
        tx.append(x)
        ty.append(y)
        counter_at.append(counter)
        speed_at.append(speed)
        hdg_at.append(heading)
        kind_at.append(kind)

    def psi(t):
        """The phone's own yaw: the body's heading with the offset, the drift and the swing of the leg."""
        i = min(len(hdg_at) - 1, max(0, int(t)))
        return hdg_at[i] + off + drift * t + swing * math.sin(2 * math.pi * 0.9 * t) + hn * math.sin(7.3 * t + 1.1)

    rows = ["#biruni-walkrec 1",
            "#sensors step_detector|SimStep|sim|0|0|300|0.1;step_counter|SimCounter|sim|0|0|0|0.1;"
            "game_rotation_vector|SimGame|sim|0|0|200|0.5;significant_motion|SimMotion|sim|1|0|0|0.1;"
            "accelerometer|none"]
    ns = lambda t: NS0 + int(round(t * 1e9))
    errx = erry = 0.0
    poor = cfg["poor"]
    jump_p = cfg["jump_per_h"] / 3600.0
    jump_left = 0
    jx = jy = 0.0
    ev = []
    for s in range(total + 1):
        sx, sy = tx[s], ty[s]
        sig = cfg["gps_sigma"]
        acc = max(2.0, 1.6 * sig)
        if poor and poor[0] <= s < poor[1]:
            sig, acc = 25.0, rng.uniform(60.0, 120.0)
        acc /= cfg["acc_understate"]
        c = cfg["gps_corr"]
        errx = c * errx + math.sqrt(1 - c * c) * rng.gauss(0.0, sig)
        erry = c * erry + math.sqrt(1 - c * c) * rng.gauss(0.0, sig)
        if jump_left == 0 and rng.random() < jump_p:
            jump_left, ang, d = 1, rng.uniform(0, 2 * math.pi), rng.uniform(*cfg["jump_m"])
            jx, jy = d * math.cos(ang), d * math.sin(ang)
        gx, gy = sx + errx + (jx if jump_left else 0.0), sy + erry + (jy if jump_left else 0.0)
        jump_left = 0
        if cfg["displace_share"] > 0.0 and rng.random() < cfg["displace_share"]:
            ang, d = rng.uniform(0, 2 * math.pi), rng.uniform(*cfg["displace_m"])
            gx, gy = gx + d * math.cos(ang), gy + d * math.sin(ang)
        la, lo = ll(gx, gy)
        sp = speed_at[min(s, total - 1)]
        bearing = math.degrees(hdg_at[min(s, total - 1)]) % 360.0
        wall = WALL0 + s * 1000
        if cfg["empty_every"] and s % cfg["empty_every"] == cfg["empty_every"] - 1:     # the phone gave no accuracy, speed, ...
            ev.append((s, 0, "G,%d,%d,%.7f,%.7f,,,,,,%d" % (ns(s), wall, la, lo, wall)))
        else:
            ev.append((s, 0, "G,%d,%d,%.7f,%.7f,%.1f,%.2f,%.2f,%.1f,%.1f,%d" % (ns(s), wall, la, lo, acc, sp, 0.5, bearing, 600.0, wall)))
        if s % 60 == 0:
            ev.append((s, 5, "B,%d,%d,%d" % (ns(s), 4_000_000 - s * 300, max(1, 100 - s // 600))))
        ev.append((s, 4, "C,%d,%d" % (ns(s), counter_at[s])))
    for k in range(int(total * 10)):
        t = k / 10.0
        q = quat(psi(t), cfg["pocket"])
        ev.append((t, 3, "R,%d,%.5f,%.5f,%.5f,%.5f" % (ns(t), q[0], q[1], q[2], q[3])))
    for t, _ in detected:
        ev.append((t, 1, "S,%d" % ns(t)))
    for t in motion:
        ev.append((t, 2, "M,%d" % ns(t)))
    ev.sort(key=lambda e: (e[0], e[1]))
    rows += [e[2] for e in ev]
    truth = {"lat0": LAT0, "lon0": LON0, "t": list(range(total + 1)), "x": tx, "y": ty, "steps": tsteps,
             "kinds": kind_at, "step_len": cfg["step_len"], "offset_deg": cfg["offset_deg"]}
    return {"cfg": cfg, "truth": truth, "rows": rows}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--preset", default="drift")
    ap.add_argument("--legs", default="mixed", help="one of %s" % ", ".join(LEGS))
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", help="the recorder file to write (default: stdout)")
    ap.add_argument("--truth", help="write the exact truth as JSON")
    ap.add_argument("--list", action="store_true", help="list the presets and the leg plans")
    ap.add_argument("--understate", type=float, default=1.0, help="divide the declared accuracy by this factor")
    ap.add_argument("--displace", type=float, default=0.0, help="share of the fixes moved sideways by 40..80 m (0..1)")
    a = ap.parse_args(argv)
    if a.list:
        print("presets:", ", ".join(PRESETS), "\nlegs:", ", ".join(LEGS))
        return 0
    if a.preset not in PRESETS or a.legs not in LEGS:
        print("unknown preset or legs", file=sys.stderr)
        return 2
    r = simulate(a.seed, a.preset, a.legs, acc_understate=a.understate, displace_share=a.displace)
    text = "\n".join(r["rows"]) + "\n"
    if a.out:
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    if a.truth:
        with open(a.truth, "w", encoding="utf-8", newline="\n") as f:
            json.dump(r["truth"], f, separators=(",", ":"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
