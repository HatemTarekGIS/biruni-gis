"""The shift tracks drawn on the map: one line layer `field_team_shift` in the field photos GeoPackage.

Recorded parts are solid blue; gaps (the phone could not record: screen off, no GPS, page closed) are dashed amber
and labelled with their length in minutes; parts filled in from the steps of a walker (between two GPS fixes) are dashed
blue, the same colour as the measured line, so they read as estimated and never as measured. A device's day is redrawn as a whole from the track store, so what is
drawn always matches what was received.
"""
import datetime as dt

from qgis.core import (
    Qgis,
    QgsCategorizedSymbolRenderer,
    QgsExpression,
    QgsFeature,
    QgsFeatureRequest,
    QgsGeometry,
    QgsLineSymbol,
    QgsPalLayerSettings,
    QgsPointXY,
    QgsProject,
    QgsRendererCategory,
    QgsTextFormat,
    QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtCore import QMetaType
from qgis.PyQt.QtGui import QColor

from ..i18n import tr
from .shift_tracks import build_segments

SHIFT_LAYER = "field_team_shift"
SHIFT_FIELDS = (("device", QMetaType.Type.QString), ("name", QMetaType.Type.QString),
                ("day", QMetaType.Type.QString), ("shift", QMetaType.Type.QString),
                ("kind", QMetaType.Type.QString), ("why", QMetaType.Type.QString),
                ("start", QMetaType.Type.QString), ("end", QMetaType.Type.QString),
                ("minutes", QMetaType.Type.Double), ("length_m", QMetaType.Type.Double),
                ("photos", QMetaType.Type.Int), ("source", QMetaType.Type.QString),
                ("radius_m", QMetaType.Type.Double))      # a walk part: the largest printed error radius along it
REC_COLOR = "#2B7FFF"
GAP_COLOR = "#E8A33D"
WALK_COLOR = "#2B7FFF"
KIND_EXPR = "CASE WHEN \"kind\" IN ('walk', 'walk_open') THEN 'walk' ELSE \"kind\" END"   # one legend entry for both


def _iso(t_ms):
    return dt.datetime.fromtimestamp(t_ms / 1000, dt.timezone.utc).isoformat(timespec="seconds")


def _walk_symbol():
    """Dashed blue: the steps' own line, drawn lighter than the measured one so the eye reads it as an estimate."""
    return QgsLineSymbol.createSimple({"color": WALK_COLOR, "width": "0.8", "capstyle": "flat", "joinstyle": "round",
                                       "use_custom_dash": "1", "customdash": "2.2;1.4", "customdash_unit": "MM"})


def _renderer():
    rec = QgsLineSymbol.createSimple({"color": REC_COLOR, "width": "0.8", "capstyle": "round", "joinstyle": "round"})
    gap = QgsLineSymbol.createSimple({"color": GAP_COLOR, "width": "0.7", "line_style": "dash"})
    return QgsCategorizedSymbolRenderer(KIND_EXPR, [
        QgsRendererCategory("rec", rec, tr("Recorded")),
        QgsRendererCategory("gap", gap, tr("Reconstructed (gap)")),
        QgsRendererCategory("walk", _walk_symbol(), tr("Filled in by steps (estimated)")),
    ])


def ensure_walk_style(lyr):
    """A layer made before the walk traverse gets the new category (and the one-entry class expression) once; what the
    user changed in the style is left alone. Returns True when it changed the layer."""
    r = lyr.renderer()
    if not isinstance(r, QgsCategorizedSymbolRenderer):
        return False
    if any(str(c.value()) == "walk" for c in r.categories()):
        return False
    if r.classAttribute() not in ("kind", KIND_EXPR):
        return False
    r.setClassAttribute(KIND_EXPR)
    r.addCategory(QgsRendererCategory("walk", _walk_symbol(), tr("Filled in by steps (estimated)")))
    lyr.triggerRepaint()
    return True


def _label_expr(with_bound=True):
    unit = tr("{m} min").replace("'", "''")
    gap = "WHEN \"kind\" = 'gap' THEN replace('" + unit + "', '{m}', to_string(round(\"minutes\")))"
    if not with_bound:
        return "CASE " + gap + " END"
    # a walk part whose closing fix the counted steps do not explain says so, and so does the dashed part that joins
    # such a part to its fix (first in the CASE: that dashed part is a gap with no minutes of its own)
    return ("CASE WHEN \"why\" = 'bound' THEN '"
            + tr("This fix is farther from the previous one than the counted steps explain").replace("'", "''") + "' " + gap + " END")


def _labels():
    pal = QgsPalLayerSettings()
    pal.fieldName = _label_expr()
    pal.isExpression = True
    pal.placement = Qgis.LabelPlacement.Line
    fmt = QgsTextFormat()
    fmt.setColor(QColor("#7A4E00"))
    fmt.setSize(8)
    buf = fmt.buffer()
    buf.setEnabled(True)
    buf.setColor(QColor("white"))
    buf.setSize(1)
    fmt.setBuffer(buf)
    pal.setFormat(fmt)
    return QgsVectorLayerSimpleLabeling(pal)


def shift_layer(gpkg_path, make_layer):
    """The shift line layer (made and styled when missing). make_layer = dock._gpkg_layer."""
    lyr, new = make_layer(gpkg_path, SHIFT_LAYER, SHIFT_FIELDS, tr("Field team - shift tracks"),
                          wkb=Qgis.WkbType.LineString)
    if new:
        lyr.setRenderer(_renderer())
        lyr.setLabeling(_labels())
        lyr.setLabelsEnabled(True)
        QgsProject.instance().addMapLayer(lyr)
    else:
        ensure_walk_style(lyr)
        ensure_bound_label(lyr)
    i = lyr.fields().indexOf("radius_m")
    if i >= 0:
        lyr.setFieldAlias(i, tr("Error radius (m)"))
    return lyr


def ensure_bound_label(lyr):
    """A layer made before the warning label gets it, but only when its labels are still exactly the ones made here (a
    label the user changed is left alone). Returns True when it changed the layer."""
    lab = lyr.labeling()
    if not isinstance(lab, QgsVectorLayerSimpleLabeling):
        return False
    pal = lab.settings()
    if pal.fieldName != _label_expr(False):
        return False
    pal.fieldName = _label_expr()
    lyr.setLabeling(QgsVectorLayerSimpleLabeling(pal))
    lyr.triggerRepaint()
    return True


def local_days(day):
    """The local calendar days a UTC day of the track files falls in (two, away from Greenwich)."""
    start = dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc)
    ends = (start, start + dt.timedelta(days=1, microseconds=-1))
    return sorted({t.astimezone().strftime("%Y-%m-%d") for t in ends})


def _local_day(t_ms):
    return dt.datetime.fromtimestamp(t_ms / 1000).astimezone().strftime("%Y-%m-%d")


def local_records(store, device, day):
    """This phone's records of a local calendar day, read from the UTC day files it spans."""
    start = dt.datetime.fromisoformat(day).astimezone()
    ends = (start, start + dt.timedelta(days=1, seconds=-1))
    files = sorted({t.astimezone(dt.timezone.utc).strftime("%Y-%m-%d") for t in ends})
    return [r for d in files for r in store.read(device, d)
            if isinstance(r.get("t"), (int, float)) and _local_day(r["t"]) == day]


def photo_anchors(photo_layer, device, day):
    """Photos of this phone on this day, as anchors for its gaps (build_segments keeps only fresh, accurate ones)."""
    out = []
    if photo_layer is None or photo_layer.fields().indexOf("device_id") < 0:
        return out
    req = QgsFeatureRequest(QgsExpression(f"\"device_id\" = {QgsExpression.quotedValue(device)}"))
    for f in photo_layer.getFeatures(req):
        g = f.geometry()
        if g is None or g.isEmpty():
            continue
        try:
            taken = dt.datetime.fromisoformat(str(f["taken"]).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        if taken.tzinfo is None:
            continue    # a local time without its zone cannot be placed on the track
        if taken.astimezone().strftime("%Y-%m-%d") not in local_days(day):
            continue
        if "pos_source" in f.fields().names() and f["pos_source"] == "steps":
            continue    # a photo placed by steps is an estimate, never a measured point to stand a gap on
        p = g.asPoint()

        def num(name):
            i = f.fields().indexOf(name)
            v = f[name] if i >= 0 else None
            return float(v) if isinstance(v, (int, float)) else None

        out.append({"t": taken.timestamp() * 1000, "lat": p.y(), "lon": p.x(), "acc": num("accuracy_m"),
                    "fix_age": num("fix_age_s")})
    return out


def redraw(lyr, store, device, day, name="", anchors=()):
    """Draw again what the UTC day file `day` holds: the layer's days are local ones, so that a shift is not cut at UTC
    midnight (02:00 or 03:00 here). Returns the segment count."""
    return sum(_redraw_day(lyr, store, device, d, name, anchors) for d in local_days(day))


def _redraw_day(lyr, store, device, day, name, anchors):
    segs = build_segments(local_records(store, device, day), anchors)
    pr = lyr.dataProvider()
    expr = (f"\"device\" = {QgsExpression.quotedValue(device)} AND \"day\" = {QgsExpression.quotedValue(day)}")
    old = [f.id() for f in lyr.getFeatures(QgsFeatureRequest(QgsExpression(expr)).setNoAttributes()
                                          .setFlags(QgsFeatureRequest.Flag.NoGeometry))]
    if old:
        pr.deleteFeatures(old)
    feats = []
    for s in segs:
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(x, y) for x, y in s["coords"]]))
        for k, v in (("device", device), ("name", name or None), ("day", day), ("shift", s["sh"]),
                     ("kind", s["kind"]), ("why", s["why"] or None), ("start", _iso(s["t0"])), ("end", _iso(s["t1"])),
                     ("minutes", round((s["t1"] - s["t0"]) / 60000, 1)), ("length_m", s["len_m"]),
                     ("photos", s["anchors"]), ("source", s["src"] or None),
                     ("radius_m", (s.get("est") or {}).get("r"))):
            if f.fields().indexOf(k) >= 0:
                f[k] = v
        feats.append(f)
    if feats:
        pr.addFeatures(feats)
    lyr.triggerRepaint()
    return len(segs)
