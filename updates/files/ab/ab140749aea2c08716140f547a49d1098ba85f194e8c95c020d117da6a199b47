"""A record is what one identified thing becomes: plain text, numbers and bytes, never an engine object. The result
objects of the identify call are read here once, at the moment of the click, and dropped when the function returns;
the card, the pager and the actions work from records and look a layer up by its id when they need it.

Types in a record: str, int, float, bool, bytes, tuple, list, dict and the two small dataclasses of this package."""
import re
from dataclasses import dataclass, field

from qgis.core import Qgis, QgsFeatureRequest, QgsProject, QgsVectorLayer, QgsVectorLayerUtils

from ..i18n import tr
from ..ui_kit import fmt
from . import htmlclean, measures, photos, values
from .values import Row, clean

MAX_PREPARED = 50
WKB_KEEP = 512 * 1024
SHAPES = {Qgis.GeometryType.Point: "point", Qgis.GeometryType.Line: "line", Qgis.GeometryType.Polygon: "polygon"}
BAND_RE = re.compile(r"^Band (\d+)$")
NATURAL_RE = re.compile(r"(\d+)")


@dataclass
class Record:
    kind: str = "vector"                  # vector, raster, mesh, tiles, service, other
    layer_id: str = ""
    layer_name: str = ""
    shape: str = ""                       # point, line, polygon, or "" when there is no shape
    fid: int = -1                         # -1: there is no feature to zoom to, select or edit
    title: str = ""
    rows: list = field(default_factory=list)       # [values.Row]
    empty: list = field(default_factory=list)      # [label] of the fields that have no value
    photos: list = field(default_factory=list)     # [path] at most six
    measures: dict = field(default_factory=dict)   # area, perimeter, length (metres), lonlat
    wkb: bytes = b""                      # the shape in the layer's CRS, simplified when it is large
    crs: str = ""                         # authid or WKT of the layer's CRS
    click: tuple = ()                     # (x, y) in the map's CRS
    click_crs: str = ""
    html: str = ""                        # a service's answer, already made safe
    note: str = ""


def _natural(text):
    return [int(p) if p.isdigit() else p.lower() for p in NATURAL_RE.split(text)]


def crs_key(crs):
    return crs.authid() or crs.toWkt()


def shape_of(layer):
    return SHAPES.get(layer.geometryType(), "")


def _geometry_view(geom, limit=WKB_KEEP):
    """WKB of the shape for drawing: simplified when it has many vertices, empty when still too large."""
    if geom is None or geom.isNull() or geom.isEmpty():
        return b""
    view = geom
    if geom.constGet().nCoordinates() > 4000:
        bb = geom.boundingBox()
        light = geom.simplify(max(bb.width(), bb.height()) / 800)
        view = geom if light.isNull() else light
    wkb = bytes(view.asWkb())
    return wkb if len(wkb) <= limit else b""


def display_title(layer, feature):
    try:
        text = clean(QgsVectorLayerUtils.getFeatureDisplayString(layer, feature), 300).strip()
    except Exception:  # noqa: BLE001
        text = ""
    if not text or text in ("NULL", "None"):
        text = f"{clean(layer.name(), 100)} {feature.id()}" if feature.id() >= 0 else clean(layer.name(), 100)
    return text


def vector_record(layer, feature, click=(), click_crs=""):
    """The record of one feature of a vector layer. Reads the layer, so it runs on the main thread."""
    rec = Record(kind="vector", layer_id=layer.id(), layer_name=clean(layer.name(), 200), shape=shape_of(layer),
                 fid=int(feature.id()), click=tuple(click), click_crs=click_crs)
    rec.title = display_title(layer, feature)
    rec.photos, photo_fields = photos.collect(layer, feature)
    base = photos._base_dirs(layer)
    fields = layer.fields()
    for idx in range(fields.count()):
        name = fields.at(idx).name()
        if layer.editorWidgetSetup(idx).type() == "Hidden":
            continue
        if name in photo_fields:
            continue
        row = values.layer_row(layer, idx, feature.attribute(idx), base)
        if row is not None:
            rec.rows.append(row)
        else:
            rec.empty.append(values.label_of(layer.attributeDisplayName(idx), name))
    geom = feature.geometry()
    rec.crs = crs_key(layer.crs())
    rec.wkb = _geometry_view(geom)
    rec.measures = measures.of_geometry(geom, rec.crs)
    return rec


def feature_record(layer_id, layer_name, kind, feature, click=(), click_crs=""):
    """The record of a feature that has no vector layer behind it (vector tiles, the features a map service returns)."""
    rec = Record(kind=kind, layer_id=layer_id, layer_name=clean(layer_name, 200), click=tuple(click),
                 click_crs=click_crs)
    base = photos._base_dirs()
    for idx, fld in enumerate(feature.fields()):
        row = values.feature_row(fld, feature.attribute(idx), base)
        if row is not None:
            rec.rows.append(row)
        else:
            rec.empty.append(values.label_of(fld.displayName(), fld.name()))
    geom = feature.geometry()
    if geom is not None and not geom.isNull():
        rec.shape = SHAPES.get(geom.type(), "")
        rec.wkb = _geometry_view(geom)
        rec.measures = measures.of_geometry(geom, click_crs or "EPSG:4326")
    rec.title = (rec.rows[0].text if rec.rows else "") or rec.layer_name
    return rec


def _band_label(name):
    m = BAND_RE.match(name.strip())
    return tr("Band {n}").format(n=fmt.count(int(m.group(1)))) if m else clean(name, 200)


def values_record(layer_id, layer_name, kind, attributes, params=None, click=(), click_crs=""):
    """A card of values for a raster, a mesh or a service that answers with values and no feature."""
    rec = Record(kind=kind, layer_id=layer_id, layer_name=clean(layer_name, 200), title=clean(layer_name, 200),
                 click=tuple(click), click_crs=click_crs)
    html_wanted = str((params or {}).get("contentType", "")).lower().startswith("text/html")
    base = photos._base_dirs()
    for key in sorted(attributes, key=lambda k: _natural(str(k))):
        raw = attributes[key]
        text = str(raw) if raw is not None else ""
        if not text.strip():
            continue
        if html_wanted or htmlclean.looks_like_html(text):
            rec.html += htmlclean.sanitize(text)
            continue
        label = _band_label(str(key))
        row = values.plain_row(str(key), label, text, "text", 0, base)
        if row is not None:
            if row.kind == "text" and values.NUMBER_RE.match(text.strip()):
                row = Row(str(key), label, values.number_text(float(text), "float", 0, str(key)), "number")
            rec.rows.append(row)
    if rec.html and not htmlclean.plain_text(rec.html):
        rec.html = ""
    return rec


def _kind_of_layer(layer):
    name = type(layer).__name__
    if "Raster" in name:
        return "raster"
    if "Mesh" in name:
        return "mesh"
    if "VectorTile" in name:
        return "tiles"
    if "PointCloud" in name:
        return "other"
    return "other"


def from_results(results, active_id="", click=(), click_crs="", limit=MAX_PREPARED):
    """Records from the list an identify call returned: ([Record], [(layer id, fid)] not prepared yet, how many).
    The selected layer comes first, then the order of the call (top down). ``results`` is not kept."""
    keyed = []
    for pos, res in enumerate(results):
        layer = res.mLayer
        lid = layer.id() if layer is not None else ""
        keyed.append((0 if (active_id and lid == active_id) else 1, pos, res))
    keyed.sort(key=lambda t: (t[0], t[1]))
    out, refs, total = [], [], 0
    for _rank, _pos, res in keyed:
        layer = res.mLayer
        if layer is None:
            continue
        total += 1
        feature = res.mFeature
        if isinstance(layer, QgsVectorLayer) and feature.isValid():
            if len(out) < limit:
                out.append(vector_record(layer, feature, click, click_crs))
            else:
                refs.append((layer.id(), int(feature.id())))
            continue
        if len(out) >= limit:
            total -= 1
            continue
        kind = _kind_of_layer(layer)
        if feature.isValid() and feature.fields().count() > 0:
            out.append(feature_record(layer.id(), layer.name(), kind, feature, click, click_crs))
        else:
            out.append(values_record(layer.id(), layer.name(), kind, dict(res.mAttributes), dict(res.mParams),
                                     click, click_crs))
    return out, refs, total


def more(refs, click=(), click_crs="", limit=MAX_PREPARED):
    """The next page: ([Record], [refs left]). A feature that is gone is skipped."""
    out = []
    taken = 0
    for lid, fid in refs[:limit]:
        taken += 1
        layer = QgsProject.instance().mapLayer(lid)
        if not isinstance(layer, QgsVectorLayer):
            continue
        feature = next(layer.getFeatures(QgsFeatureRequest(fid)), None)
        if feature is not None:
            out.append(vector_record(layer, feature, click, click_crs))
    return out, list(refs[taken:])


def one(layer_id, fid, click=(), click_crs=""):
    """The record of one feature by layer id and feature id, or None when either is gone."""
    layer = QgsProject.instance().mapLayer(layer_id)
    if not isinstance(layer, QgsVectorLayer):
        return None
    feature = next(layer.getFeatures(QgsFeatureRequest(int(fid))), None)
    return vector_record(layer, feature, click, click_crs) if feature is not None else None


_PLAIN = (str, int, float, bool, bytes, type(None))


def is_plain(obj, depth=0):
    """True when ``obj`` holds only text, numbers, bytes, tuples, lists, dicts and the package's two dataclasses."""
    if depth > 8:
        return False
    if isinstance(obj, _PLAIN):
        return True
    if isinstance(obj, (tuple, list)):
        return all(is_plain(x, depth + 1) for x in obj)
    if isinstance(obj, dict):
        return all(is_plain(k, depth + 1) and is_plain(v, depth + 1) for k, v in obj.items())
    if isinstance(obj, (Record, Row)):
        return all(is_plain(v, depth + 1) for v in vars(obj).values())
    return False
