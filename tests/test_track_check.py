"""scripts/track_check.py: the read-only detector for stored shift lines whose time is probably wrong.
Synthetic files only; nothing is written to the folder it reads; no coordinates are ever printed."""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("track_check", os.path.join(ROOT, "scripts", "track_check.py"))
tc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tc)

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        FAILS.append(msg)


DEV = "dev-aaaa-1111"
T0 = 1_797_400_000_000          # some day
H = 3_600_000
LAT, LON = 31.123456, 29.654321   # must never show up in the output


def pos(seq, t, sh):
    return {"k": "p", "t": t, "lat": LAT, "lon": LON, "acc": 5, "sh": sh, "src": "app", "seq": seq}


def snapshot(folder):
    out = {}
    for d, _, files in os.walk(folder):
        for f in files:
            p = os.path.join(d, f)
            out[p] = (os.path.getsize(p), os.path.getmtime(p))
    return out


work = tempfile.mkdtemp(prefix="biruni_trackcheck_")
try:
    day = os.path.join(work, "tracks", "2026-12-17")
    os.makedirs(day)
    # shift A: 60 positions 5 s apart by seq; the first 12 (with the start event) stamped 4 h too late
    a = [pos(s, T0 + (s - 1) * 5000 + (4 * H if s <= 12 else 0), "AAAAaaaa") for s in range(1, 61)]
    a.append({"k": "e", "t": T0 + 4 * H - 1000, "ev": "start", "why": "user", "sh": "AAAAaaaa", "src": "app"})
    # shift B: clean, and its stamps overlap A's wrong block
    b = [pos(s, T0 + 4 * H - 30_000 + (s - 100) * 5000, "BBBBbbbb") for s in range(100, 130)]
    # shift C: clean and apart; its start event is stamped 10 minutes after its first position (by seq)
    c = [pos(s, T0 + 9 * H + (s - 200) * 5000, "CCCCcccc") for s in range(200, 220)]
    c.append({"k": "e", "t": T0 + 9 * H + 600_000, "ev": "start", "why": "user", "sh": "CCCCcccc", "src": "app"})
    # shift D: old lines without seq (before the clock fix): nothing can be said about them
    d = [{"k": "p", "t": T0 + 20 * H + i * 5000, "lat": LAT, "lon": LON, "acc": 5, "sh": "DDDDdddd", "src": "web"}
         for i in range(20)]
    with open(os.path.join(day, DEV + ".jsonl"), "w", encoding="utf-8") as f:
        for r in a + b + c + d:
            f.write(json.dumps(r) + "\n")
        f.write("not json at all\n")
        f.write('{"k":"p","t":"bad"}\n')
        f.write("[1,2,3]\n")
        f.write("x" * 5000 + "\n")        # too long a line is skipped
    before = snapshot(work)

    lines, found = tc.analyze(work)
    text = "\n".join(lines)
    print(text)
    check(found > 0, "findings are counted")
    check("too LATE against seq: 12 lines" in text and "seq 1..12" in text, "the 12 late lines of shift A are found by seq")
    check("about 3h59m" in text, "and their offset (about 4 h, less the seq distance) is reported")
    check("shift BBBBbbbb" in text and "shift CCCCcccc" in text and "shift DDDDdddd" in text, "every shift is listed")
    b_line = [l for l in lines if l.startswith("  shift BBBBbbbb")][0]
    d_line = [l for l in lines if l.startswith("  shift DDDDdddd")][0]
    check(b_line.endswith("ok") and d_line.endswith("ok"), "a clean shift and a shift without seq are not flagged")
    check("overlap in time" in text and "AAAAaaaa" in text and "BBBBbbbb" in text, "two shifts of one device overlapping are found")
    check("start event stamped 0h10m00s after the first position by seq" in text, "a start event after the first position by seq is found")
    check("31.1234" not in text and "29.6543" not in text and '"lat"' not in text and "lon" not in text, "no coordinates in the output")

    # the folder that contains `tracks` works too; the script is read-only
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = tc.main(["track_check.py", work])
    check(rc == 0 and "Read-only" in out.getvalue(), "main() on the parent folder runs and exits 0")
    check(snapshot(work) == before, "nothing in the folder changed (sizes and times)")
    with contextlib.redirect_stdout(io.StringIO()):
        check(tc.main(["track_check.py", os.path.join(work, "nope")]) == 2, "a missing folder exits 2")
        check(tc.main(["track_check.py"]) == 2, "no argument exits 2")

    # an empty tracks folder
    empty = os.path.join(work, "empty")
    os.makedirs(os.path.join(empty, "tracks"))
    el, ef = tc.analyze(empty)
    check(ef == 0 and "no track lines found" in "\n".join(el), "an empty folder reports nothing found")

    # a small shift out of order inside the tolerance is not reported
    ok_day = os.path.join(work, "ok", "tracks", "2026-12-18")
    os.makedirs(ok_day)
    with open(os.path.join(ok_day, DEV + ".jsonl"), "w", encoding="utf-8") as f:
        for s in range(1, 30):
            f.write(json.dumps(pos(s, T0 + s * 5000 - (60_000 if s == 15 else 0), "EEEEeeee")) + "\n")
    ol, of = tc.analyze(os.path.join(work, "ok"))
    check(of == 0, f"a line one minute out of place is inside the tolerance ({of})")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
