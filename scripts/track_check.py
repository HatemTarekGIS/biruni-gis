"""Read-only detector for shift track lines whose time is probably wrong (a clock correction that did not belong).

    python scripts/track_check.py <tracks folder>      (or the folder that contains `tracks`)

It reads tracks/<day>/<device>.jsonl and prints, per device and shift, counts and time ranges - never coordinates.
Nothing is written or repaired. Three checks:

  order    inside one shift the lines carry the phone's own sequence number (`seq`), which grows with time. A line whose
           time is more than 10 minutes EARLIER than a line with a lower seq (or more than 10 minutes LATER than one
           with a higher seq) is out of order. The blocks are reported with the usual size of the shift.
  overlap  two shifts of one device cannot run at the same time: their first-to-last stamps must not overlap by more
           than a minute.
  start    the start event of a shift stamped later than the shift's first position by seq.

Lines without `seq` (stored before the clock fix) take no part in `order` and `start`. Times are shown on this
computer's clock. Exit code 0 even when something is found; 2 when the folder cannot be read.
"""
import json
import os
import statistics
import sys
import time

TOL_MS = 10 * 60_000            # out of order by more than this is reported
OVERLAP_MS = 60_000             # two shifts may touch by this much
MAX_LINES = 3_000_000           # a hostile or huge folder is read up to here
MAX_FILE = 200 * 1024 * 1024
MAX_LINE = 4096


def _fmt(t):
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t / 1000))
    except (OverflowError, OSError, ValueError):
        return "?"


def _dur(ms):
    ms = abs(int(ms))
    return f"{ms // 3_600_000}h{(ms // 60_000) % 60:02d}m{(ms // 1000) % 60:02d}s"


def read_folder(folder):
    """{device: {shift: [record, ...]}} in file order. A record is a dict with at least k, t, sh."""
    root = folder
    if os.path.isdir(os.path.join(folder, "tracks")):
        root = os.path.join(folder, "tracks")
    out, n = {}, 0
    for day in sorted(os.listdir(root)):
        dpath = os.path.join(root, day)
        if not os.path.isdir(dpath):
            continue
        for name in sorted(os.listdir(dpath)):
            if not name.endswith(".jsonl"):
                continue
            path = os.path.join(dpath, name)
            try:
                if os.path.getsize(path) > MAX_FILE:
                    continue
                f = open(path, encoding="utf-8", errors="replace")
            except OSError:
                continue
            dev = name[:-6]
            with f:
                for line in f:
                    n += 1
                    if n > MAX_LINES:
                        return out
                    if len(line) > MAX_LINE:
                        continue
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(r, dict) or r.get("k") not in ("p", "g", "e", "b"):
                        continue
                    t = r.get("t")
                    if type(t) not in (int, float) or t <= 0:
                        continue
                    sh = r.get("sh") if isinstance(r.get("sh"), str) else ""
                    out.setdefault(dev, {}).setdefault(sh, []).append(r)
    return out


def _keep_set(seqd):
    """Indexes of the longest run of lines whose times never go back while seq grows (the lines that agree with each
    other); everything else is measured against it."""
    import bisect
    tails, tail_idx, prev = [], [], [-1] * len(seqd)
    for i, r in enumerate(seqd):
        j = bisect.bisect_right(tails, r["t"])
        if j == len(tails):
            tails.append(r["t"])
            tail_idx.append(i)
        else:
            tails[j] = r["t"]
            tail_idx[j] = i
        prev[i] = tail_idx[j - 1] if j > 0 else -1
    keep, i = set(), tail_idx[-1] if tail_idx else -1
    while i >= 0:
        keep.add(i)
        i = prev[i]
    return keep


def check_order(recs):
    """Lines out of order against seq. The lines that agree with each other (the longest run whose times never go back
    while seq grows) are taken as right; any other line more than TOL_MS outside the time window its seq neighbours in
    that run give is reported: "late" (stamped after the next right line) or "early" (before the previous one), with
    how far. Which side is the wrong one is a guess when two blocks disagree: the larger block wins."""
    import bisect
    seqd = sorted((r for r in recs if type(r.get("seq")) is int), key=lambda r: (r["seq"], r["t"]))
    keep = _keep_set(seqd)
    kept = [i for i in range(len(seqd)) if i in keep]
    kseq = [seqd[i]["seq"] for i in kept]
    early, late = [], []
    for i, r in enumerate(seqd):
        if i in keep:
            continue
        k = bisect.bisect_left(kseq, r["seq"])
        nxt = seqd[kept[k]]["t"] if k < len(kept) else None
        prv = seqd[kept[k - 1]]["t"] if k > 0 else None
        if nxt is not None and r["t"] - nxt > TOL_MS:
            late.append((r, r["t"] - nxt))
        elif prv is not None and prv - r["t"] > TOL_MS:
            early.append((r, prv - r["t"]))
    return {"early": early, "late": late, "n": len(seqd)}


def check_start(recs):
    """A start event stamped later than the first position by seq (by more than OVERLAP_MS): the gap in ms, or None."""
    pos = [r for r in recs if r.get("k") == "p" and type(r.get("seq")) is int]
    starts = [r for r in recs if r.get("k") == "e" and r.get("ev") == "start"]
    if not pos or not starts:
        return None
    first = min(pos, key=lambda r: r["seq"])
    worst = max(s["t"] - first["t"] for s in starts)
    return worst if worst > OVERLAP_MS else None


def check_overlap(shifts):
    """Pairs of shifts of one device whose stamped ranges overlap by more than OVERLAP_MS: [(a, b, from, to)]."""
    spans = []
    for sh, recs in shifts.items():
        ts = [r["t"] for r in recs if r.get("k") in ("p", "e", "g")]
        if ts:
            spans.append((min(ts), max(ts), sh))
    spans.sort()
    out = []
    for i, a in enumerate(spans):
        for b in spans[i + 1:]:
            lo, hi = max(a[0], b[0]), min(a[1], b[1])
            if hi - lo > OVERLAP_MS:
                out.append((a[2], b[2], lo, hi))
    return out


def _block_line(label, items):
    ts = [r["t"] for r, _ in items]
    offs = [d for _, d in items]
    seqs = [r["seq"] for r, _ in items]
    return (f"    {label}: {len(items)} lines, seq {min(seqs)}..{max(seqs)}, stamped {_fmt(min(ts))} .. {_fmt(max(ts))}, "
            f"off by about {_dur(statistics.median(offs))} (range {_dur(min(offs))} .. {_dur(max(offs))})")


def analyze(folder):
    """The findings as a list of text lines plus the number of findings."""
    data = read_folder(folder)
    lines, found = [], 0
    for dev in sorted(data):
        shifts = data[dev]
        lines.append(f"device {dev}: {len(shifts)} shift(s), {sum(len(v) for v in shifts.values())} lines")
        for sh in sorted(shifts, key=lambda s: min(r["t"] for r in shifts[s])):
            recs = shifts[sh]
            ts = [r["t"] for r in recs]
            head = f"  shift {sh or '(none)'}: {len(recs)} lines, {_fmt(min(ts))} .. {_fmt(max(ts))}"
            body = []
            o = check_order(recs)
            if o["early"]:
                body.append(_block_line("too EARLY against seq", o["early"]))
            if o["late"]:
                body.append(_block_line("too LATE against seq", o["late"]))
            st = check_start(recs)
            if st:
                body.append(f"    start event stamped {_dur(st)} after the first position by seq")
            found += len(o["early"]) + len(o["late"]) + (1 if st else 0)
            lines.append(head + ("  <- CHECK" if body else "  ok"))
            lines.extend(body)
        for a, b, lo, hi in check_overlap(shifts):
            found += 1
            lines.append(f"  shifts {a} and {b} overlap in time: {_fmt(lo)} .. {_fmt(hi)} ({_dur(hi - lo)})")
    if not data:
        lines.append("no track lines found")
    return lines, found


def main(argv):
    if len(argv) != 2 or argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2
    folder = argv[1]
    if not os.path.isdir(folder):
        print("not a folder: " + folder)
        return 2
    try:
        lines, found = analyze(folder)
    except OSError as e:
        print("cannot read: " + str(e))
        return 2
    print("\n".join(lines))
    print(f"-- {found} finding(s). Read-only: nothing was changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
