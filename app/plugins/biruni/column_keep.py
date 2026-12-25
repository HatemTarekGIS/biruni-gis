"""A safety copy of a field's values, made just before the field is deleted from a file.

Deleting a field is saved at once and cannot be undone: the engine has no way back. Right before a save that deletes
fields, the values of those fields are copied to a small file in the profile, so the field can be brought back later
(or opened as a table) for a month. A copy never blocks, delays past its limits or changes the save: if it cannot be
made, the person is told and the save goes on.

A shapefile row has no number of its own, only its place. A copy of such a layer is put back in place only while the
rows are exactly where the save left them; a few shapes are read before the save and compared with the layer later.
When in doubt it refuses and the copy can be opened as a table: no value is ever put on another row.
"""
import hashlib
import json
import os
import re
import sqlite3
import time
from bisect import bisect_left

from qgis.core import (Qgis, QgsApplication, QgsFeature, QgsFeatureRequest, QgsField, QgsMessageLog, QgsProject,
                       QgsProviderRegistry, QgsSettings, QgsVectorLayer)
from qgis.PyQt.QtCore import QByteArray, QDate, QDateTime, QMetaType, QObject, Qt, QTime
from qgis.PyQt.QtWidgets import QApplication, QPushButton

from .edit_journal import _field_dict, _field_from
from .i18n import tr
from .safe_files import sqlite_uri
from .version import APP_NAME
from .safe_text import bar_text

SETTING = "biruni/column-keep/on"
VERSION = 1
KEEP_DAYS = 30
MAX_COPIES = 20
MAX_TOTAL = 500 * 1024 * 1024
MAX_BYTES = 200 * 1024 * 1024      # one copy; a bigger table is not copied
MAX_SECONDS = 30
CHUNK = 20000
WAIT_ROWS = 50000                  # a wait cursor above this many rows
MAX_COLS = 64
MAX_ROWS = 100_000_000
MAX_META = 8 * 1024 * 1024
SAMPLE = 40                        # rows of a positional layer that are read before the save and again at restore
PART_AGE = 3600
PROVIDERS = ("ogr", "spatialite")
STABLE = ("gpkg", "geopackage", "sqlite", "spatialite", "filegdb", "openfilegdb", "esri filegdb")
_FSI, _PDI = "\u2068", "\u2069"
_T = QMetaType.Type
_JSON_TYPES = (_T.QVariantList, _T.QStringList, _T.QVariantMap)
_PLAIN = (str, int, float)


class _TooBig(Exception):
    pass


class Kept:
    """What was made for one deletion: the file ("" when none), the names, or why there is no file."""

    def __init__(self):
        self.path = ""
        self.names = []
        self.failed = ""           # "", "big" or "write"
        self.confirmed = False     # the fields are really gone from the data


class Copy:
    """A copy on the disk: its meta (checked) and where it is."""

    def __init__(self, path, meta, size):
        self.path, self.meta, self.size = path, meta, size

    names = property(lambda self: [d["name"] for d in self.meta["fields"]])
    layer = property(lambda self: self.meta["layer"])
    source = property(lambda self: self.meta["source"])
    stable = property(lambda self: self.meta["stable"])
    rows = property(lambda self: self.meta["rows"])
    time = property(lambda self: self.meta["time"])


class Report:
    def __init__(self, names):
        self.names = names         # the names the fields have now
        self.restored = 0          # values written
        self.rows = 0              # rows that got their values
        self.missing = 0           # rows of the copy that no longer exist
        self.empty = 0             # rows that were not there when the copy was made: left empty
        self.unconverted = 0       # values that did not fit the type: left empty


# ---- settings and places --------------------------------------------------------------------------------------------
def enabled():
    return QgsSettings().value(SETTING, True, type=bool)


def set_enabled(on):
    QgsSettings().setValue(SETTING, bool(on))


def copies_dir():
    return os.path.join(QgsApplication.qgisSettingsDirPath(), "biruni", "column_copies")


def _log(text):
    QgsMessageLog.logMessage(text, APP_NAME, Qgis.MessageLevel.Critical)


def _iso(text):
    return _FSI + str(text) + _PDI


def _storage(lyr):
    try:
        return (lyr.dataProvider().storageType() or "").lower()
    except Exception:  # noqa: BLE001
        return ""


def ident(lyr):
    """What a copy remembers of its layer's data: the file and the table in it, never the filter."""
    parts = QgsProviderRegistry.instance().decodeUri(lyr.providerType(), lyr.source()) or {}
    path = parts.get("path") or ""
    where = os.path.normcase(os.path.normpath(path)) if path else lyr.source().split("|subset=")[0]
    return f"{where}|{parts.get('layerName') or parts.get('layerId') or ''}"


def stable_ids(lyr):
    """Do the rows keep their number when other rows are deleted? (GeoPackage, SQLite, geodatabase.)"""
    return lyr.providerType() == "spatialite" or _storage(lyr).startswith(STABLE)


def is_shapefile(lyr):
    return _storage(lyr).startswith("esri shapefile")


def keepable(lyr):
    if not isinstance(lyr, QgsVectorLayer) or lyr.providerType() not in PROVIDERS or not enabled():
        return False
    path = (QgsProviderRegistry.instance().decodeUri(lyr.providerType(), lyr.source()) or {}).get("path") or ""
    return not path.startswith("/vsi")


# ---- values ----------------------------------------------------------------------------------------------------------
def _pack(v):
    """A value as sqlite keeps it: None, int, float, str or bytes."""
    if v is None or type(v) in _PLAIN:
        if type(v) is int and not -2**63 <= v < 2**63:
            return str(v)
        return None if type(v) is float and v != v else v
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, QDate):
        return v.toString(Qt.DateFormat.ISODate)
    if isinstance(v, (QDateTime, QTime)):
        return v.toString(Qt.DateFormat.ISODateWithMs)
    if isinstance(v, (QByteArray, bytes, bytearray)):
        return bytes(v)
    if isinstance(v, (list, tuple, dict)):
        return json.dumps(v, ensure_ascii=False, default=str)
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return str(v)


def _weight(rows):
    return sum(len(x) if type(x) in (str, bytes) else 8 for r in rows for x in r)


def _kind(field):
    t = field.type()
    if t == _T.QString:
        return "str"
    if t in (_T.Int, _T.LongLong, _T.UInt, _T.ULongLong, _T.Short, _T.UShort):
        return "int"
    if t in (_T.Double, _T.Float):
        return "float"
    if t == _T.Bool:
        return "bool"
    if t in _JSON_TYPES:
        return "json"
    if t == _T.QByteArray:
        return "bytes"
    return "conv"


def _unpack(v, field, kind, report=None):
    if v is None:
        return None
    try:
        if kind == "str":
            return v if type(v) is str else str(v)
        if kind == "int" and type(v) is int:
            return v
        if kind == "float" and type(v) in (int, float):
            return v
        if kind == "bool":
            return bool(int(v))
        if kind == "json":
            return json.loads(v) if isinstance(v, str) else v
        if kind == "bytes":
            return QByteArray(v)
        return field.convertCompatible(v)
    except (ValueError, TypeError):
        if report is not None:
            report.unconverted += 1
        return None


def _prints(pr, fids, geometry, skip=()):
    """{row number: short hash} of the shapes of some rows (their values when the layer has none)."""
    req = QgsFeatureRequest().setFilterFids(list(fids))
    if geometry:
        req.setSubsetOfAttributes([])
    out = {}
    for f in pr.getFeatures(req):
        if geometry:
            g = f.geometry()
            data = bytes(g.asWkb()) if g is not None and not g.isNull() else b""
        else:
            data = repr([v for i, v in enumerate(f.attributes()) if i not in skip]).encode("utf-8")
        out[f.id()] = hashlib.blake2b(data, digest_size=8).hexdigest()
    return out


def _has_shapes(pr):
    return pr.wkbType() != Qgis.WkbType.NoGeometry


# ---- making a copy ---------------------------------------------------------------------------------------------------
def _slug(text):
    return re.sub(r"[^A-Za-z0-9]+", "-", text or "").strip("-")[:24] or "layer"


def _reader(lyr):
    """The provider to read: the layer's own, or one without its filter (the filter hides rows that are deleted
    with the field)."""
    if not lyr.subsetString():
        return lyr.dataProvider(), None
    if lyr.providerType() != "ogr":
        raise ValueError("filter")
    reg = QgsProviderRegistry.instance()
    parts = reg.decodeUri("ogr", lyr.source())
    parts.pop("subset", None)
    tmp = QgsVectorLayer(reg.encodeUri("ogr", parts), "k", "ogr")
    if not tmp.isValid():
        raise ValueError("filter")
    return tmp.dataProvider(), tmp


def keep(lyr, ids, confirmed=False):
    """Copy the values of the fields at the provider indexes ``ids``. Never raises: the answer says what happened."""
    kept = Kept()
    part = ""
    cursor = False
    try:
        pr = lyr.dataProvider()
        ids = sorted({i for i in ids if 0 <= i < pr.fields().count()})
        if not ids:
            return kept
        kept.names = _names(lyr, ids)
        if len(ids) > MAX_COLS:
            raise _TooBig()
        folder = copies_dir()
        os.makedirs(folder, exist_ok=True)
        stem = f"{time.time_ns():020d}-{_slug(lyr.name())}"
        part = os.path.join(folder, stem + ".part")
        reader, _hold = _reader(lyr)
        if reader.featureCount() > WAIT_ROWS and QApplication.instance() is not None:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            cursor = True
        _write(lyr, reader, ids, part, confirmed)
        final = os.path.join(folder, stem + ".sqlite")
        os.replace(part, final)
        part = ""
        kept.path, kept.confirmed = final, confirmed
        prune(folder)
    except _TooBig:
        kept.failed = "big"
    except Exception:  # noqa: BLE001
        import traceback

        _log(traceback.format_exc())
        kept.failed = "write"
    finally:
        if cursor:
            QApplication.restoreOverrideCursor()
        if part and os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass
    return kept


def _write(lyr, reader, ids, part, confirmed):
    """Writes the .part file; the meta that went into it."""
    pf = reader.fields()
    fields = [pf.at(i) for i in ids]
    kinds = [_kind(f) for f in fields]
    idset = set(ids)
    buf = lyr.editBuffer()
    over = {}
    if buf is not None and hasattr(buf, "changedAttributeValues"):
        for fid, vals in buf.changedAttributeValues().items():
            sel = {i: v for i, v in vals.items() if i in idset}
            if fid >= 0 and sel:
                over[fid] = sel
    stable = stable_ids(lyr)
    deleted, added, moved = [], 0, set()
    if buf is not None and hasattr(buf, "deletedFeatureIds"):
        deleted = sorted(f for f in buf.deletedFeatureIds() if f >= 0)
        added = len(buf.addedFeatures())
        moved = set(buf.changedGeometries()) if _has_shapes(reader) else set(buf.changedAttributeValues())
    n = len(ids)
    con = sqlite3.connect(part)
    try:
        con.execute("PRAGMA journal_mode=OFF")
        con.execute("PRAGMA synchronous=OFF")
        con.execute("CREATE TABLE meta (k TEXT, v TEXT)")
        con.execute("CREATE TABLE v (fid INTEGER PRIMARY KEY, " + ", ".join(f"c{i}" for i in range(n)) + ")")
        sql = "INSERT INTO v VALUES (" + ",".join("?" * (n + 1)) + ")"
        req = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry).setSubsetOfAttributes(ids)
        started, weight, total, rows, fids = time.monotonic(), 0, 0, [], []
        for feat in reader.getFeatures(req):
            fid = feat.id()
            a = feat.attributes()
            ov = over.get(fid)
            rows.append([fid] + [_pack(ov[i] if ov and i in ov else a[i]) for i in ids])
            if not stable:
                fids.append(fid)
            if len(rows) >= CHUNK:
                con.executemany(sql, rows)
                weight += _weight(rows)
                total += len(rows)
                rows = []
                if weight > MAX_BYTES or os.path.getsize(part) > MAX_BYTES or time.monotonic() - started > MAX_SECONDS:
                    raise _TooBig()
        if rows:
            con.executemany(sql, rows)
            weight += _weight(rows)
            total += len(rows)
            if weight > MAX_BYTES:
                raise _TooBig()
        meta = {"version": VERSION, "source": ident(lyr), "provider": lyr.providerType(), "layer": lyr.name(),
                "storage": _storage(lyr), "stable": stable, "time": int(time.time()), "rows": total,
                "fields": [_field_dict(f) for f in fields], "confirmed": bool(confirmed), "exact": True,
                "count_before": total, "count_expected": total - len(deleted) + added, "deleted": [], "sample": []}
        if not stable:
            _positional(meta, lyr, reader, ids, fids, deleted, added, moved)
        for k, v in meta.items():
            con.execute("INSERT INTO meta VALUES (?, ?)", (k, json.dumps(v, ensure_ascii=False)))
        con.commit()
        return meta
    finally:
        con.close()


def _positional(meta, lyr, reader, ids, fids, deleted, added, moved):
    """Where the rows will be after the save, and a few shapes to check it by."""
    shapefile = is_shapefile(lyr)
    plain = not deleted and not added
    contiguous = bool(fids) and fids[0] == 0 and fids[-1] == len(fids) - 1
    meta["exact"] = bool((shapefile or plain) and contiguous)
    if shapefile:
        meta["deleted"] = deleted
    if not meta["exact"]:
        return
    gone = set(deleted)
    stay = [f for f in fids if f not in gone]
    alive = [f for f in stay if f not in moved]
    if not alive:
        return
    if alive[-1] != stay[-1]:          # the last row changes in this same save: the end cannot be checked later
        meta["exact"] = False
        return
    step = max(1, len(alive) // SAMPLE)
    # the last rows too: one row taken out and another added moves every row after it, down to the end
    picks = sorted({*alive[::step][:SAMPLE], *alive[-3:]})
    shapes = _has_shapes(reader)
    prints = _prints(reader, picks, shapes, skip=set(ids))
    meta["sample"] = [[f - bisect_left(deleted, f), prints[f]] for f in picks if f in prints]


def _names(lyr, ids):
    pf = lyr.dataProvider().fields()
    return [pf.at(i).name() for i in ids if 0 <= i < pf.count()]


def keep_direct(lyr, idxs):
    """For code that deletes fields straight in the data provider, which gives no signal. Never raises."""
    try:
        if not keepable(lyr):
            return None
        kept = keep(lyr, idxs, confirmed=True)
        if _instance is not None:
            _instance.announce(lyr, kept)
        return kept
    except Exception:  # noqa: BLE001
        import traceback

        _log(traceback.format_exc())
        return None


# ---- the store ------------------------------------------------------------------------------------------------------
def _stamp(name):
    try:
        return int(name.split("-")[0]) / 1e9
    except ValueError:
        return 0.0


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def prune(folder=None, now=None):
    """Oldest first: copies of over 30 days, over 20 copies, over 500 MB; leftovers of a copy that never finished."""
    folder = folder or copies_dir()
    now = time.time() if now is None else now
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return
    live = []
    for n in names:
        p = os.path.join(folder, n)
        if n.endswith(".part"):
            if now - _mtime(p) > PART_AGE:
                _remove(p)
        elif n.endswith(".sqlite"):
            stamp = _stamp(n)
            if now - stamp > KEEP_DAYS * 86400 or (now - stamp > PART_AGE and not _confirmed(p)):
                _remove(p)
            else:
                live.append(p)
    live.sort(key=lambda p: os.path.basename(p))
    while len(live) > MAX_COPIES:
        _remove(live.pop(0))
    total = sum(_size(p) for p in live)
    while len(live) > 1 and total > MAX_TOTAL:
        total -= _size(live[0])
        _remove(live.pop(0))


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return 0.0


def _size(p):
    try:
        return os.path.getsize(p)
    except OSError:
        return 0


def _confirmed(path):
    try:
        return bool(load(path).meta["confirmed"])
    except ValueError:
        return False


def _open_ro(path):
    return sqlite3.connect(sqlite_uri(path), uri=True, timeout=5)


def _int_list(v, limit):
    return isinstance(v, list) and len(v) <= limit and all(type(x) is int for x in v)


def load(path):
    """The copy in a file, after it was looked at: exactly our two tables, a few columns, a row count that is true.
    ValueError for anything else."""
    try:
        con = _open_ro(path)
    except (sqlite3.Error, OSError) as e:
        raise ValueError(str(e)) from e
    try:
        objects = {(t, n) for t, n in con.execute("SELECT type, name FROM sqlite_master")}
        if objects != {("table", "meta"), ("table", "v")}:
            raise ValueError("tables")
        cols = [r[1] for r in con.execute("PRAGMA table_info(v)")]
        if not 2 <= len(cols) <= MAX_COLS + 1 or cols != ["fid"] + [f"c{i}" for i in range(len(cols) - 1)]:
            raise ValueError("columns")
        meta = {}
        for k, v in con.execute("SELECT k, substr(v, 1, ?) FROM meta LIMIT 64", (MAX_META,)):
            meta[k] = json.loads(v)
        rows = con.execute("SELECT COUNT(*) FROM v").fetchone()[0]
    except (sqlite3.Error, json.JSONDecodeError, TypeError) as e:
        raise ValueError(str(e)) from e
    finally:
        con.close()
    _check_meta(meta, len(cols) - 1, rows)
    return Copy(path, meta, _size(path))


def _check_meta(meta, ncols, rows):
    text = ("source", "provider", "layer", "storage")
    flags = ("stable", "confirmed", "exact")
    numbers = ("time", "rows", "count_before", "count_expected")
    ok = (meta.get("version") == VERSION and all(isinstance(meta.get(k), str) for k in text)
          and all(isinstance(meta.get(k), bool) for k in flags) and all(type(meta.get(k)) is int for k in numbers))
    fields = meta.get("fields")
    ok = ok and isinstance(fields, list) and len(fields) == ncols and all(
        isinstance(d, dict) and isinstance(d.get("name"), str) and type(d.get("type")) is int for d in fields)
    ok = ok and meta["rows"] == rows <= MAX_ROWS and 0 <= meta["count_before"] <= MAX_ROWS
    ok = ok and meta["count_expected"] >= 0 and _int_list(meta.get("deleted"), MAX_ROWS)
    sample = meta.get("sample")
    ok = ok and isinstance(sample, list) and len(sample) <= 4 * SAMPLE and all(
        isinstance(s, list) and len(s) == 2 and type(s[0]) is int and isinstance(s[1], str) for s in sample)
    if not ok:
        raise ValueError("meta")


def _set_meta(path, **kv):
    con = sqlite3.connect(path, timeout=5)
    try:
        for k, v in kv.items():
            con.execute("DELETE FROM meta WHERE k = ?", (k,))
            con.execute("INSERT INTO meta VALUES (?, ?)", (k, json.dumps(v)))
        con.commit()
    finally:
        con.close()


def list_copies(folder=None):
    """The copies of deleted fields, newest first."""
    folder = folder or copies_dir()
    out = []
    try:
        names = sorted((n for n in os.listdir(folder) if n.endswith(".sqlite")), reverse=True)
    except OSError:
        return out
    for n in names:
        try:
            c = load(os.path.join(folder, n))
        except ValueError:
            continue
        if c.meta["confirmed"]:
            out.append(c)
    return out


def delete_copy(copy):
    _remove(copy.path if isinstance(copy, Copy) else copy)


def delete_all(folder=None):
    for c in list_copies(folder):
        _remove(c.path)


def layer_of(copy, project=None):
    """The layer of the project whose data this copy was made from, or None."""
    for lyr in (project or QgsProject.instance()).mapLayers().values():
        if isinstance(lyr, QgsVectorLayer) and lyr.providerType() in PROVIDERS and ident(lyr) == copy.source:
            return lyr
    return None


# ---- bringing it back -----------------------------------------------------------------------------------------------
def _rows(copy):
    con = _open_ro(copy.path)
    try:
        yield from con.execute("SELECT * FROM v ORDER BY fid")
    finally:
        con.close()


def _fids(pr):
    req = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry).setSubsetOfAttributes([])
    return {f.id() for f in pr.getFeatures(req)}


def _free_name(name, taken, limit):
    """The name, or the name with _1, _2... when the layer has one like it; short enough for the format."""
    cand, n = name, 0
    while cand.lower() in taken:
        n += 1
        base, tail = name, f"_{n}"
        while limit and base and len((base + tail).encode("utf-8")) > limit:
            base = base[:-1]
        cand = base + tail
    return cand


def _refuse_positional():
    return RuntimeError(tr("This copy cannot be put back by itself: rows were added or removed since, and this kind of "
                           "file has no row numbers of its own. Open it as a table and join it by a field you trust."))


def _where(copy, layer, existing, pr):
    """The row of the layer that each row of the copy belongs to: a function old number -> new number or None.
    Raises when it cannot be known."""
    meta = copy.meta
    if copy.stable:
        return lambda old: old if old in existing else None
    n = meta["count_expected"]
    if not meta["exact"] or len(existing) != n or (n and (not meta["sample"] or min(existing) != 0
                                                          or max(existing) != n - 1)):
        raise _refuse_positional()
    prints = _prints(pr, [pos for pos, _h in meta["sample"]], _has_shapes(pr))
    if any(prints.get(pos) != h for pos, h in meta["sample"]):
        raise _refuse_positional()
    deleted = meta["deleted"]
    gone = set(deleted)
    return lambda old: None if old in gone else old - bisect_left(deleted, old)


def restore(copy, layer):
    """Put the copied fields back in ``layer``: a Report, or RuntimeError with a sentence for the person."""
    try:
        copy = load(copy.path)
    except ValueError as e:
        raise RuntimeError(tr("The copy file is damaged or is not a safety copy.")) from e
    if not isinstance(layer, QgsVectorLayer) or layer.providerType() not in PROVIDERS or ident(layer) != copy.source:
        raise RuntimeError(tr("This copy belongs to another layer."))
    if layer.isEditable() or layer.isModified():
        raise RuntimeError(tr("Save or discard the edits of this layer first."))
    if layer.subsetString():
        raise RuntimeError(tr("Remove the filter of this layer first."))
    pr = layer.dataProvider()
    caps, C = pr.capabilities(), Qgis.VectorProviderCapability
    if not (caps & C.AddAttributes and caps & C.ChangeAttributeValues):
        raise RuntimeError(tr("This kind of data cannot change its fields (read-only or a service)."))
    existing = _fids(pr)
    target = _where(copy, layer, existing, pr)
    limit = 10 if is_shapefile(layer) else 0
    taken = {f.name().lower() for f in pr.fields()}
    final = []
    for d in copy.meta["fields"]:
        final.append(_free_name(d["name"], taken, limit))
        taken.add(final[-1].lower())
    new = []
    for d, name in zip(copy.meta["fields"], final):
        new.append(_field_from(dict(d, name=name)))
    if not pr.addAttributes(new):
        raise RuntimeError(tr("The data refused the new fields: {e}").format(e="; ".join(pr.errors()[-3:])))
    layer.updateFields()
    idx = [pr.fields().indexOf(n) for n in final]
    report = Report(final)
    try:
        if min(idx) < 0:
            raise RuntimeError("; ".join(pr.errors()[-3:]))
        _put(copy, pr, idx, new, target, report)
    except Exception as e:  # noqa: BLE001
        pr.deleteAttributes([i for i in idx if i >= 0])
        layer.updateFields()
        layer.reload()
        raise RuntimeError(tr("The values could not be written: {e}").format(e=e)) from e
    report.empty = max(0, len(existing) - report.rows)
    layer.reload()
    return report


def _put(copy, pr, idx, new, target, report):
    kinds = [_kind(f) for f in new]
    batch = {}
    for row in _rows(copy):
        where = target(row[0])
        if where is None:
            report.missing += 1
            continue
        batch[where] = {i: _unpack(v, f, k, report) for i, v, f, k in zip(idx, row[1:], new, kinds)}
        report.rows += 1
        report.restored += len(idx)
        if len(batch) >= CHUNK:
            _flush(pr, batch)
            batch = {}
    _flush(pr, batch)


def _flush(pr, batch):
    if batch and not pr.changeAttributeValues(batch):
        raise RuntimeError("; ".join(pr.errors()[-3:]) or "changeAttributeValues")


def table_layer(copy):
    """The copy as a table of its own (a temporary layer): the old row number and the values. Not in the project."""
    fields = [_field_from(d) for d in copy.meta["fields"]]
    first, taken = "old_row", {f.name().lower() for f in fields}
    while first in taken:
        first += "_"
    lyr = QgsVectorLayer("None", tr("{l}: deleted fields").format(l=copy.layer), "memory")
    pr = lyr.dataProvider()
    pr.addAttributes([QgsField(first, _T.LongLong)] + fields)
    lyr.updateFields()
    kinds = [_kind(f) for f in fields]
    batch = []
    for row in _rows(copy):
        feat = QgsFeature(lyr.fields())
        feat.setAttributes([row[0]] + [_unpack(v, f, k) for v, f, k in zip(row[1:], fields, kinds)])
        batch.append(feat)
        if len(batch) >= CHUNK:
            pr.addFeatures(batch)
            batch = []
    if batch:
        pr.addFeatures(batch)
    lyr.updateExtents()
    return lyr


# ---- watching the layers --------------------------------------------------------------------------------------------
class _Relay(QObject):
    """One layer's signals: holds the layer's id, never the layer, and lives and dies with it (its parent)."""

    def __init__(self, guard, lid, parent):
        super().__init__(parent)
        self.guard, self.lid = guard, lid

    def before(self, *_stop_editing):
        self.guard.call("_before", self.lid)

    def deleted(self, *_):
        self.guard.call("_deleted", self.lid)

    def after(self, *_):
        self.guard.call("_after", self.lid)

    def rolled_back(self, *_):
        self.guard.call("_rolled_back", self.lid)

    def stopped(self, *_):
        self.guard.call("_stopped", self.lid)

    def back(self, *_checked):
        self.guard.call("bring_back", self.lid)

    def forget(self, *_checked):
        self.guard.call("forget", self.lid)


class ColumnKeep(QObject):
    def __init__(self, iface=None, project=None):
        super().__init__()
        self.iface = iface
        self.project = project or QgsProject.instance()
        self.relays = {}           # layer id -> _Relay
        self.pending = {}          # layer id -> Kept: made before a save, not announced yet
        self.last = {}             # layer id -> the copy file the bar offered
        self.said = []             # (kind, layer id): what was shown, for the tests

    def install(self):
        self.project.layersAdded.connect(self._added)
        self.project.layersRemoved.connect(self._gone)
        self._added(list(self.project.mapLayers().values()))

    def uninstall(self):
        for sig, slot in ((self.project.layersAdded, self._added), (self.project.layersRemoved, self._gone)):
            try:
                sig.disconnect(slot)
            except TypeError:
                pass
        for lid in list(self.relays):
            relay = self.relays.pop(lid)
            try:
                relay.deleteLater()
            except RuntimeError:
                pass
        self.pending.clear()

    def call(self, name, lid):
        """Never lets an error out: a slot that raises takes the whole program down (PyQt aborts)."""
        try:
            lyr = self.project.mapLayer(lid)
            if lyr is not None:
                getattr(self, name)(lyr)
        except Exception:  # noqa: BLE001
            import traceback

            _log(traceback.format_exc())

    def _added(self, layers):
        for lyr in layers:
            if isinstance(lyr, QgsVectorLayer) and lyr.providerType() in PROVIDERS and lyr.id() not in self.relays:
                relay = self.relays[lyr.id()] = _Relay(self, lyr.id(), lyr)
                lyr.beforeCommitChanges.connect(relay.before)
                lyr.committedAttributesDeleted.connect(relay.deleted)
                lyr.afterCommitChanges.connect(relay.after)
                lyr.afterRollBack.connect(relay.rolled_back)
                lyr.editingStopped.connect(relay.stopped)

    def _gone(self, ids):
        for lid in ids:
            self.relays.pop(lid, None)
            self._discard(self.pending.pop(lid, None))

    @staticmethod
    def _discard(kept):
        if kept is not None and kept.path and not kept.confirmed:
            _remove(kept.path)

    # ---- one commit --------------------------------------------------------------------------------------------------
    def _before(self, lyr):
        self._discard(self.pending.pop(lyr.id(), None))
        buf = lyr.editBuffer()
        ids = sorted(buf.deletedAttributeIds()) if buf is not None and hasattr(buf, "deletedAttributeIds") else []
        if not ids or not keepable(lyr):
            return
        try:
            kept = keep(lyr, ids)
        except Exception:  # noqa: BLE001
            import traceback

            _log(traceback.format_exc())
            kept = Kept()
            kept.failed, kept.names = "write", _names(lyr, ids)
        if kept.path or kept.failed:
            self.pending[lyr.id()] = kept

    def _deleted(self, lyr):
        kept = self.pending.get(lyr.id())
        if kept is not None and kept.path and not kept.confirmed:
            self._confirm(kept)

    @staticmethod
    def _confirm(kept):
        kept.confirmed = True
        try:
            _set_meta(kept.path, confirmed=True)
        except (sqlite3.Error, OSError):
            kept.confirmed = False
            _remove(kept.path)
            kept.path, kept.failed = "", "write"

    def _gone_from(self, lyr, kept):
        """Are the fields of this copy really out of the data?"""
        names = {f.name().lower() for f in lyr.dataProvider().fields()}
        return bool(kept.names) and not any(n.lower() in names for n in kept.names)

    def _after(self, lyr):
        kept = self.pending.pop(lyr.id(), None)
        if kept is None:
            return
        if kept.path and not kept.confirmed:
            if self._gone_from(lyr, kept):
                self._confirm(kept)
            else:
                self._discard(kept)
                return
        self.announce(lyr, kept)

    def _rolled_back(self, lyr):
        self._discard(self.pending.pop(lyr.id(), None))

    def _stopped(self, lyr):
        kept = self.pending.get(lyr.id())
        if kept is None or not kept.path or kept.confirmed:
            return
        if self._gone_from(lyr, kept):
            self._confirm(kept)
        else:
            self.pending.pop(lyr.id())
            self._discard(kept)

    # ---- what the person is told and can do -------------------------------------------------------------------------
    def announce(self, lyr, kept):
        if kept is None or not (kept.path or kept.failed):
            return
        names = ", ".join(_iso(n) for n in kept.names)
        if kept.failed:
            why = tr("the table is too large") if kept.failed == "big" else tr("the copy could not be written")
            self._show(lyr, kept.failed, tr("«{f}» was deleted from «{l}» without a safety copy: {why}.").format(
                f=names, l=_iso(lyr.name()), why=why), False, Qgis.MessageLevel.Warning)
            return
        self.last[lyr.id()] = kept.path
        text = tr("«{f}» was deleted from «{l}». Its values are kept on this computer for {d} days, so the field "
                  "can be brought back.").format(f=names, l=_iso(lyr.name()), d=KEEP_DAYS)
        self._show(lyr, "kept", text, True, Qgis.MessageLevel.Info)

    def _show(self, lyr, kind, text, buttons, level):
        self.said.append((kind, lyr.id()))
        if self.iface is None:
            return
        bar = self.iface.messageBar()
        item = bar.createMessage(APP_NAME, bar_text(text))
        relay = self.relays.get(lyr.id())
        if buttons and relay is not None:
            for label, slot in ((tr("Bring it back"), relay.back), (tr("Delete the copy"), relay.forget)):
                b = QPushButton(label)
                b.clicked.connect(slot)
                b.clicked.connect(item.dismiss)
                item.layout().addWidget(b)
        bar.pushWidget(item, level, 30 if buttons else 0)

    def bring_back(self, lyr):
        path = self.last.get(lyr.id())
        try:
            copy = load(path) if path else None
            if copy is None:
                raise RuntimeError(tr("The copy file is damaged or is not a safety copy."))
            if lyr.isEditable() and not lyr.isModified():
                lyr.rollBack()                 # nothing to lose: the session only has to end for the fields to change
            rep = restore(copy, lyr)
        except RuntimeError as e:
            self.said.append(("refused", lyr.id()))
            if self.iface is not None:
                self.iface.messageBar().pushWarning(APP_NAME, bar_text(str(e)))
            return
        self.said.append(("back", lyr.id()))
        if self.iface is not None:
            self.iface.messageBar().pushSuccess(APP_NAME, bar_text(message_back(rep, lyr.name())))

    def forget(self, lyr):
        path = self.last.pop(lyr.id(), None)
        if path:
            _remove(path)


def message_back(rep, layer_name):
    from .ui_kit import fmt

    return tr("«{f}» is back in «{l}»: {n} values restored, {m} rows no longer exist.").format(
        f=", ".join(_iso(n) for n in rep.names), l=_iso(layer_name), n=fmt.count(rep.restored),
        m=fmt.count(rep.missing))


_instance = None


def install(plugin):
    global _instance
    if _instance is None:
        _instance = ColumnKeep(plugin.iface)
        _instance.install()
    return uninstall


def uninstall():
    global _instance
    if _instance is not None:
        _instance.uninstall()
        _instance = None
