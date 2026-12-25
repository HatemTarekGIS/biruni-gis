"""Who was given this copy: a mark in the coordinates themselves.

Every coordinate of a copy is put a quarter of a fingerprint step (a fortieth of a millimetre on a projected map)
to one side or the other of where the fingerprint reads it, the side chosen by a secret kept for that recipient.
The fingerprint takes coordinates to the step, so the marked copy is the certified data, the same certificate
checks it; but its coordinates, read past the step, tell whose copy it is. It is found again from the copy alone
(no original needed), from any part of it (a few hundred coordinates are enough), whatever file it was saved in.
It does not survive coordinates rounded to the millimetre, or a change of coordinate system.

The secrets stay on this computer (the register of the copies given), never in a copy.
"""
import datetime as dt
import hashlib
import hmac
import json
import math
import os
import secrets

from osgeo import gdal
from qgis.core import (QgsAbstractGeometryTransformer, QgsApplication, QgsCoordinateTransformContext, QgsFeature,
                       QgsFeatureRequest, QgsFields, QgsGeometry, QgsVectorFileWriter, QgsWkbTypes)

from .. import row_count, safe_write
from ..fingerprint import core as fp

SIDE = 0.25          # how far from the step a mark puts a coordinate, in steps
BAND = (0.15, 0.35)  # a coordinate this far from the step (either side) carries a mark; else it says nothing
LIMIT = 60000        # coordinates read to find a mark


class WatermarkError(Exception):
    pass


def register_path():
    return os.path.join(QgsApplication.qgisSettingsDirPath(), "biruni", "watermarks.json")


def _save(path, copies):
    from ..field_photos.tunnel import protect
    from ..secure.crypto import atomic_write
    text = json.dumps(copies, ensure_ascii=False)
    import sys
    if sys.platform != "win32":
        raise WatermarkError(_error())
    sealed = protect(text)
    if not sealed:
        raise WatermarkError(_error())
    atomic_write(path, json.dumps({"format": 2, "protected": sealed}).encode())


def _error():
    from ..i18n import tr
    return tr("The watermark keys could not be read or protected. The existing file was kept.")


def register(path=None):
    from ..field_photos.tunnel import unprotect
    path = path or register_path()
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        raise WatermarkError(_error()) from e
    try:
        if doc["format"] == 2:
            copies = json.loads(unprotect(doc["protected"]))
        elif doc["format"] == 1:
            copies = doc["copies"]
        else:
            raise ValueError
        if not isinstance(copies, list) or any(len(bytes.fromhex(c["key"])) != 32 for c in copies):
            raise ValueError
        if doc["format"] == 1:
            _save(path, copies)
        return copies
    except (OSError, TypeError, KeyError, ValueError) as e:
        raise WatermarkError(_error()) from e


def _remember(entry, path=None):
    path = path or register_path()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    _save(path, register(path) + [entry])


def _bits(key, qx, qy):
    d = hmac.new(key, f"{qx},{qy}".encode("ascii"), hashlib.sha256).digest()
    return d[0] & 1, d[1] & 1


class _Mark(QgsAbstractGeometryTransformer):
    def __init__(self, key, step):
        super().__init__()
        self.key, self.step = key, step

    def transformPoint(self, x, y, z, m):
        s = self.step
        qx, qy = math.floor(x / s + 0.5), math.floor(y / s + 0.5)
        bx, by = _bits(self.key, qx, qy)
        return True, (qx + (SIDE if bx else -SIDE)) * s, (qy + (SIDE if by else -SIDE)) * s, z, m


def mark_geometry(g, key, step):
    """The shape with its coordinates marked (a curve is left as it is: its box would move with its points)."""
    if g is None or g.isNull() or g.isEmpty() or QgsWkbTypes.isCurvedType(g.wkbType()):
        return g
    a = g.constGet().clone()
    a.transform(_Mark(key, step))
    return QgsGeometry(a)


def mark(layer, recipient, path, note="", fids=None, reg=None):
    """A marked copy of ``layer`` for ``recipient``, saved as a GeoPackage at ``path``; the secret is kept in the
    register. Returns the register entry."""
    recipient = (recipient or "").strip()
    if not recipient:
        raise WatermarkError("recipient")
    _cell, step = fp.grid_for(layer)
    register(reg)  # refuse before writing a copy if its key cannot be recorded
    key = secrets.token_bytes(32)
    safe_write.refuse_same([path], [layer.source()])
    with safe_write.safe_output(path) as out:     # the file that was there goes only when the copy is whole
        n, curved = _write(layer, out.tmp, key, step, fids)
        entry = {"recipient": recipient, "note": note, "layer": layer.name(), "features": n, "file": out.target,
                 "made": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                 "crs": layer.crs().authid(), "step": step, "key": key.hex()}
        _check_traceable(out.tmp, entry, curved)
        _remember(entry, reg)     # before the swap: a copy is never left without its key
    return dict(entry, unmarked=curved)


def _write(layer, path, key, step, fids):
    """Every feature of ``layer`` (or of ``fids``), marked, into a new GeoPackage. -> (written, left unmarked)."""
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GPKG"
    opts.layerName = layer.name()
    opts.fileEncoding = "UTF-8"
    keys = set(layer.primaryKeyAttributes())
    fields = QgsFields()
    idx = []
    for i, f in enumerate(layer.fields()):
        if i not in keys or f.name().lower() not in ("fid", "ogc_fid"):     # only the file's own numbering goes
            fields.append(f)
            idx.append(i)
    # the copy's own numbering must not take the name of a field: a "fid" that repeats would lose features
    taken = {f.name().lower() for f in fields} | {"geom"}
    fid, k = "fid", 1
    while fid in taken:
        fid, k = f"fid_{k}", k + 1
    opts.layerOptions = [f"FID={fid}"]
    w = QgsVectorFileWriter.create(path, fields, layer.wkbType(), layer.crs(), QgsCoordinateTransformContext(), opts)
    if w.hasError() != QgsVectorFileWriter.WriterError.NoError:
        raise WatermarkError(w.errorMessage())
    req = QgsFeatureRequest()
    if fids is not None:
        req.setFilterFids(list(fids))
    n = curved = failed = 0
    why = ""
    for f in layer.getFeatures(req):
        nf = QgsFeature(fields)
        if f.hasGeometry():
            g = QgsGeometry(f.geometry())
            curved += QgsWkbTypes.isCurvedType(g.wkbType())
            nf.setGeometry(mark_geometry(g, key, step))
        nf.setAttributes([f.attribute(i) for i in idx])
        if w.addFeature(nf):
            n += 1
        else:
            failed, why = failed + 1, why or w.errorMessage()
    flushed = w.flushBuffer()
    del w
    expected = len(fids) if fids is not None else row_count.count(layer)
    ds = gdal.OpenEx(path, gdal.OF_VECTOR)
    stored = ds.GetLayer(0).GetFeatureCount() if ds is not None else -1
    ds = None
    if failed or not flushed or stored != n or (expected >= 0 and n != expected):
        from ..i18n import tr
        total = max(expected, n + failed)
        raise WatermarkError(tr("Only {n} of {m} features could be written, so no copy was made. Nothing was "
                                "changed.").format(n=max(stored, 0), m=total) + (f" ({why})" if why else ""))
    return n, curved


def _check_traceable(path, entry, curved):
    """The copy is read back: a mark that cannot be found again is not a mark, and is not reported as one."""
    ds = gdal.OpenEx(path, gdal.OF_VECTOR)     # GDAL itself: the engine's pool would hold the file open

    def shapes():
        for f in ds.GetLayer(0):
            g = f.GetGeometryRef()
            q = QgsGeometry()
            if g is not None:
                q.fromWkb(bytes(g.ExportToIsoWkb()))
            yield q

    marks, _seen = _marks(shapes(), entry["step"])
    ds = None
    if _sure(_findings(marks, copies=[entry])[0]):
        return
    from ..i18n import tr
    if curved:
        raise WatermarkError(tr("The layer's shapes are curves, which cannot carry the mark, so no copy was made. "
                                "Nothing was changed. Turn the curves into straight segments first."))
    raise WatermarkError(tr("The layer has too few corner points to carry a mark that can be found again, so no "
                            "copy was made. Nothing was changed."))


def read_marks(layer, limit=LIMIT):
    """The coordinates of ``layer`` that carry a mark: {(qx, qy): (side x or None, side y or None)}."""
    _cell, step = fp.grid_for(layer)
    return _marks((f.geometry() for f in layer.getFeatures(QgsFeatureRequest().setNoAttributes())), step, limit)


def _marks(geometries, step, limit=LIMIT):
    lo, hi = BAND
    out = {}
    seen = 0
    for g in geometries:
        if g is None or g.isNull():
            continue
        for p in g.constGet().vertices():
            seen += 1
            ux, uy = p.x() / step, p.y() / step
            qx, qy = math.floor(ux + 0.5), math.floor(uy + 0.5)
            ox, oy = ux - qx, uy - qy
            sx = (1 if ox > 0 else 0) if lo <= abs(ox) <= hi else None
            sy = (1 if oy > 0 else 0) if lo <= abs(oy) <= hi else None
            if sx is not None or sy is not None:
                out[(qx, qy)] = (sx, sy)
            if len(out) >= limit:
                return out, seen
    return out, seen


class Finding:
    def __init__(self, entry, agree, total):
        self.entry, self.agree, self.total = entry, agree, total

    @property
    def rate(self):
        return self.agree / self.total if self.total else 0.0

    @property
    def z(self):
        """How far from chance (half) the agreement is, in standard deviations."""
        return (self.agree - self.total / 2.0) / math.sqrt(self.total / 4.0) if self.total else 0.0


def find(layer, reg=None, copies=None):
    """[Finding] of every copy in the register, the likeliest first; the first is the one when its rate is high
    and its z far from chance (see who())."""
    marks, _seen = read_marks(layer)
    return _findings(marks, reg, copies), len(marks)


def _findings(marks, reg=None, copies=None):
    out = []
    for e in (copies if copies is not None else register(reg)):
        key = bytes.fromhex(e["key"])
        agree = total = 0
        for (qx, qy), (sx, sy) in marks.items():
            bx, by = _bits(key, qx, qy)
            if sx is not None:
                total += 1
                agree += sx == bx
            if sy is not None:
                total += 1
                agree += sy == by
        out.append(Finding(e, agree, total))
    out.sort(key=lambda f: -f.z)
    return out


def who(layer, reg=None, copies=None):
    """The Finding of the copy this layer is, or None when no copy of the register is in it."""
    found, _n = find(layer, reg, copies)
    return found[0] if found and _sure(found[0]) else None


def _sure(f):
    return f.total >= 24 and f.rate >= 0.9 and f.z >= 4.5     # chance: < 1 in 250,000
