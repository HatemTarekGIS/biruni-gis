"""How long a tool took on this computer, to say how long it may take.

Only runs that say something about speed are kept (1,000 features or more, or 5 seconds or more): a tiny run is all
start-up time and would foretell hours for a large job. The last 20 per tool; the estimate takes the median rate."""
import statistics

from qgis.core import QgsSettings

KEY = "biruni/tools/timing/"
KEEP = 20
MIN_FEATURES = 1000
MIN_SECONDS = 5.0


def _key(alg_id):
    return KEY + str(alg_id).replace(":", "_").replace("/", "_")


def _rows(alg_id):
    rows = []
    for text in QgsSettings().value(_key(alg_id), [], type=list) or []:
        try:
            features, seconds = str(text).split(":")
            features, seconds = int(features), float(seconds)
        except ValueError:
            continue
        if features > 0 and seconds > 0:
            rows.append((features, seconds))
    return rows


def note(alg_id, features, seconds):
    if not alg_id or not features or features <= 0 or not seconds or seconds <= 0:
        return
    if features < MIN_FEATURES and seconds < MIN_SECONDS:
        return
    rows = (_rows(alg_id) + [(int(features), float(seconds))])[-KEEP:]
    QgsSettings().setValue(_key(alg_id), [f"{f}:{s:.3f}" for f, s in rows])


def estimate(alg_id, features):
    """-> seconds, or None when nothing is known"""
    if not features or features <= 0:
        return None
    rows = _rows(alg_id)
    if not rows:
        return None
    return statistics.median(s / f for f, s in rows) * features
