"""Class breaks from the 24-bin summary a background job returns (so nothing scans the layer on the main thread).

Equal interval is exact, quantile follows the cumulative counts, natural breaks (Jenks) are fitted over the bins. The
method is chosen with ``map_studio.thematic.method_for`` from the skewness the bins give; the bounds are rounded with
``thematic.nice_breaks``."""
import math

from ..map_studio import thematic

DEFAULT_CLASSES = 5


def _edges(summary):
    lo, hi = float(summary["min"]), float(summary["max"])
    n = len(summary["bins"])
    return [lo + (hi - lo) * i / n for i in range(n + 1)]


def skew_from_bins(summary):
    bins, total = summary["bins"], sum(summary["bins"])
    if not total or summary["max"] == summary["min"]:
        return 0.0
    edges = _edges(summary)
    mids = [(edges[i] + edges[i + 1]) / 2 for i in range(len(bins))]
    mean = sum(m * c for m, c in zip(mids, bins)) / total
    var = sum(c * (m - mean) ** 2 for m, c in zip(mids, bins)) / total
    if var <= 0:
        return 0.0
    return sum(c * ((m - mean) / math.sqrt(var)) ** 3 for m, c in zip(mids, bins)) / total


def choose(summary):
    """(method id, reason) for these values: "equal", "jenks" or "quantile"."""
    return thematic.method_for(skew_from_bins(summary))


def equal_breaks(lo, hi, n):
    return [lo + (hi - lo) * i / n for i in range(n + 1)]


def quantile_breaks(summary, n):
    bins, total = summary["bins"], float(sum(summary["bins"]))
    edges = _edges(summary)
    out = [edges[0]]
    cum, i = 0.0, 0
    for q in range(1, n):
        target = total * q / n
        while i < len(bins) - 1 and cum + bins[i] < target:
            cum += bins[i]
            i += 1
        inside = (target - cum) / bins[i] if bins[i] else 0.0
        out.append(edges[i] + (edges[i + 1] - edges[i]) * min(1.0, max(0.0, inside)))
    out.append(edges[-1])
    return out


def jenks_breaks(summary, n):
    """Fisher's natural breaks over the bins, each bin a point of weight = its count at its middle."""
    bins = summary["bins"]
    edges = _edges(summary)
    live = [i for i, c in enumerate(bins) if c > 0]
    if len(live) <= n:
        return equal_breaks(edges[0], edges[-1], n)
    pts = [((edges[i] + edges[i + 1]) / 2, float(bins[i])) for i in live]
    k = len(pts)
    w = [0.0] * (k + 1)
    s = [0.0] * (k + 1)
    q = [0.0] * (k + 1)
    for i, (x, c) in enumerate(pts, start=1):
        w[i], s[i], q[i] = w[i - 1] + c, s[i - 1] + c * x, q[i - 1] + c * x * x

    def cost(a, b):         # points a..b inclusive (1-based)
        ww = w[b] - w[a - 1]
        ss = s[b] - s[a - 1]
        return (q[b] - q[a - 1]) - ss * ss / ww if ww else 0.0

    inf = float("inf")
    best = [[inf] * (k + 1) for _ in range(n + 1)]
    cut = [[0] * (k + 1) for _ in range(n + 1)]
    best[0][0] = 0.0
    for j in range(1, n + 1):
        for b in range(j, k + 1):
            for a in range(j, b + 1):
                v = best[j - 1][a - 1] + cost(a, b)
                if v < best[j][b]:
                    best[j][b], cut[j][b] = v, a
    out, b = [], k
    for j in range(n, 1, -1):
        a = cut[j][b]
        out.append((live[a - 2], live[a - 1]))     # the last live bin of the class below and the first of this one
        b = a - 1
    out.reverse()
    mids = [(edges[lo + 1] + edges[hi]) / 2 for lo, hi in out]      # between the two: a gap edge
    return [edges[0]] + mids + [edges[-1]]


def breaks(summary, n, method):
    lo, hi = float(summary["min"]), float(summary["max"])
    if hi <= lo or n < 2:
        return [lo, hi]
    if method == "quantile":
        raw = quantile_breaks(summary, n)
    elif method == "jenks":
        raw = jenks_breaks(summary, n)
    else:
        raw = equal_breaks(lo, hi, n)
    return raw


def classify(summary, n=DEFAULT_CLASSES, method=None):
    """(rounded bounds [n+1 at most], decimals, method id): the classes a graduated card shows."""
    lo, hi = float(summary["min"]), float(summary["max"])
    if method is None:
        method = choose(summary)[0]
    raw = breaks(summary, n, method)
    bounds, unit = thematic.nice_breaks(raw, lo, hi)
    clean = [bounds[0]]
    for b in bounds[1:]:
        if b > clean[-1]:
            clean.append(b)
    if len(clean) < 2:
        clean = [lo, hi if hi > lo else lo + 1]
    return clean, _decimals(unit), method


def _decimals(unit):
    if unit <= 0 or unit >= 1:
        return 0
    return min(6, math.ceil(-math.log10(unit) - 1e-9))


def bound_text(value, decimals):
    from ..i18n import format_number

    return format_number(value, decimals)


def label(lower, upper, decimals):
    """"1,000 - 2,500" (a plain hyphen with spaces, no long dash)."""
    return f"{bound_text(lower, decimals)} - {bound_text(upper, decimals)}"
