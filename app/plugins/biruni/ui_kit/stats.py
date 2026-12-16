"""Workers for JobRunner that read the values of a layer's fields: ``work(args, feedback) -> plain data``.

``args`` is a dict with ``snap`` (a sources.Snap) and the keys named in each function. Every worker stops at its
limit of features or seconds and says so with ``partial``; each checks the feedback every 1,000 features."""
import math
import time
from array import array
from collections import Counter

from qgis.core import NULL, Qgis, QgsFeatureRequest

CHECK = 1000
BINS = 24


class _Scan:
    """The features of a snapshot, attributes only, with the limits and the cancel check built in."""

    def __init__(self, args, names, feedback, max_features, max_seconds):
        snap = args["snap"]
        fields = snap.source.fields()
        self.idx = [fields.lookupField(n) for n in names]
        req = QgsFeatureRequest()
        req.setFlags(QgsFeatureRequest.Flag.NoGeometry if hasattr(QgsFeatureRequest, "Flag") else Qgis.FeatureRequestFlag.NoGeometry)
        req.setSubsetOfAttributes([i for i in self.idx if i >= 0])
        if args.get("expression"):
            req.setFilterExpression(args["expression"])
        self._it = snap.source.getFeatures(req)
        self._fb = feedback
        self._max = max_features
        self._until = time.monotonic() + max_seconds
        self.n = 0
        self.partial = False

    def rows(self):
        idx = self.idx
        for f in self._it:
            self.n += 1
            if self.n % CHECK == 0:
                if self._fb.isCanceled():
                    self.partial = True
                    return
                if time.monotonic() > self._until:
                    self.partial = True
                    return
            if self.n > self._max:
                self.partial = True
                return
            a = f.attributes()
            yield [a[i] if 0 <= i < len(a) else None for i in idx]


def is_null(v):
    return v is None or v == NULL


def text_of(v):
    if isinstance(v, str):
        return v
    if hasattr(v, "toString"):
        return v.toString("yyyy-MM-dd") if v.__class__.__name__ == "QDate" else v.toString("yyyy-MM-dd HH:mm:ss")
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def distinct_counts(args, feedback):
    """args: snap, field, limit=200, max_features=2,000,000, max_seconds=2.0, expression=""
    -> {"values": [(text, count)] most frequent first, "partial", "nulls", "distinct", "scanned"}"""
    scan = _Scan(args, [args["field"]], feedback, args.get("max_features", 2_000_000), args.get("max_seconds", 2.0))
    counts, nulls = Counter(), 0
    for (v,) in scan.rows():
        if is_null(v):
            nulls += 1
        else:
            counts[text_of(v)] += 1
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:args.get("limit", 200)]
    return {"values": top, "partial": scan.partial, "nulls": nulls, "distinct": len(counts), "scanned": scan.n}


def number_summary(args, feedback):
    """args: snap, field, max_features=2,000,000, max_seconds=2.0, expression=""
    -> {"min", "max", "mean", "bins": [24 ints], "partial", "count", "nulls"}"""
    scan = _Scan(args, [args["field"]], feedback, args.get("max_features", 2_000_000), args.get("max_seconds", 2.0))
    values, nulls = array("d"), 0
    for (v,) in scan.rows():
        if is_null(v):
            nulls += 1
            continue
        try:
            x = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(x):
            values.append(x)
    out = {"min": None, "max": None, "mean": None, "bins": [0] * BINS, "partial": scan.partial,
           "count": len(values), "nulls": nulls}
    if not values:
        return out
    lo, hi = min(values), max(values)
    out.update(min=lo, max=hi, mean=sum(values) / len(values))
    if hi == lo:
        out["bins"][0] = len(values)
        return out
    try:
        import numpy as np

        out["bins"] = [int(c) for c in np.histogram(np.frombuffer(values, dtype="d"), bins=BINS, range=(lo, hi))[0]]
    except ImportError:
        width = (hi - lo) / BINS
        for x in values:
            out["bins"][min(BINS - 1, int((x - lo) / width))] += 1
    return out


def field_profile(args, feedback):
    """args: snap, fields=None (all), max_features=20,000, max_seconds=1.5, distinct_cap=5,000
    -> {field: {"distinct", "unique", "numeric", "nulls", "capped"}}"""
    snap = args["snap"]
    names = args.get("fields") or snap.field_names()
    cap = args.get("distinct_cap", 5000)
    scan = _Scan(args, names, feedback, args.get("max_features", 20_000), args.get("max_seconds", 1.5))
    seen = [set() for _ in names]
    nulls = [0] * len(names)
    dup = [False] * len(names)
    for row in scan.rows():
        for i, v in enumerate(row):
            if is_null(v):
                nulls[i] += 1
                continue
            s = seen[i]
            key = text_of(v)
            if key in s:
                dup[i] = True
            elif len(s) < cap:
                s.add(key)
    return {n: {"distinct": len(seen[i]), "unique": not dup[i] and len(seen[i]) > 1,
                "numeric": snap.kind(n) in ("int", "float"), "nulls": nulls[i], "capped": len(seen[i]) >= cap}
            for i, n in enumerate(names)}
