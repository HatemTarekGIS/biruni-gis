"""Writing a plan.Patch (plan 3.11): all or nothing, and no other way once writing began.

``OgrTable`` and ``LayerTable`` are the main file as the roads read it. The writers read it the same way just
before they write, so "it changed since it was compared" is found feature by feature. Only the columns a
Patch.sets item lists are written."""
import datetime as dt
import logging
import os
import re
import shutil
import uuid
from dataclasses import dataclass, field

from . import Cancelled, identity, intake, model, shape, values
from .model import Field, Stamp, State

_log = logging.getLogger("biruni.merge3")

SLICE = 2000
_BUSY = set()                     # one merge per target at a time in this program


class Stale(Exception):
    """The main file changed since the comparison (or cannot be written). Nothing was written."""

    def __init__(self, text, **vals):
        super().__init__(text.format(**vals) if vals else text)
        self.text, self.values = text, vals


@dataclass
class Applied:
    counts: dict = field(default_factory=dict)
    backup: str = ""
    born: dict = field(default_factory=dict)        # {key: fid}
    run_id: str = ""
    uids: dict = field(default_factory=dict)        # {key: uid} of the added rows of a Diwan file
    warnings: list = field(default_factory=list)
    waiting: object = None                          # what the ticket has to learn (merge3.waiting.finish)
    stored: dict = field(default_factory=dict)      # {key: State} as the rows are stored after writing


def tell(text):
    """A failure nobody is waiting for (a save the user made) is said in the window of the program."""
    try:
        from qgis.utils import iface

        if iface is not None:
            iface.messageBar().pushWarning("Biruni", text)
    except Exception:  # noqa: BLE001
        _log.warning("merge3: a warning could not be shown", exc_info=True)


def digest(state, names):
    return values.digest(state, names)


# ---- the main table through GDAL (Diwan) ---------------------------------------------------------------------------
def _geometry_kind(flat):
    from osgeo import ogr

    if flat in (ogr.wkbPoint, ogr.wkbMultiPoint):
        return model.POINT
    if flat in (ogr.wkbLineString, ogr.wkbMultiLineString, ogr.wkbCircularString, ogr.wkbCompoundCurve,
                ogr.wkbCurve, ogr.wkbMultiCurve):
        return model.LINE
    return model.POLYGON


class OgrTable:
    """A table of a GeoPackage, read only."""

    def __init__(self, path, table):
        from osgeo import gdal, ogr

        gdal.UseExceptions()
        self.ds = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_READONLY, allowed_drivers=["GPKG"])
        self.lyr = self.ds.GetLayerByName(table)
        if self.lyr is None:
            raise Stale("No layer {layer} in the file.", layer=table)
        defn = self.lyr.GetLayerDefn()
        self.names = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
        fields = []
        for i, name in enumerate(self.names):
            f = defn.GetFieldDefn(i)
            kind = intake.kind_of(f)
            allowed = None
            domain = self.ds.GetFieldDomain(f.GetDomainName()) if f.GetDomainName() else None
            if domain is not None and domain.GetDomainType() == ogr.OFDT_CODED:
                codes = [values.convert(k, Field(name, kind)) for k in domain.GetEnumeration()]
                allowed = tuple(v for ok, v in codes if ok)
            fields.append(Field(name, kind, f.GetWidth() if kind == model.TEXT else 0, not f.IsNullable(), allowed))
        srs = self.lyr.GetSpatialRef()
        self.srs = None if srs is None else srs.Clone()
        if not defn.GetGeomFieldCount():
            self.schema = model.Schema(fields)
            return
        gtype = defn.GetGeomFieldDefn(0).GetType()
        flat = ogr.GT_Flatten(gtype)
        z, m = bool(ogr.GT_HasZ(gtype)), bool(ogr.GT_HasM(gtype))
        multi = flat in (ogr.wkbUnknown, ogr.wkbMultiPoint, ogr.wkbMultiLineString, ogr.wkbMultiPolygon,
                         ogr.wkbMultiCurve, ogr.wkbMultiSurface, ogr.wkbGeometryCollection)
        kind = _geometry_kind(flat)
        if flat == ogr.wkbUnknown:
            self.lyr.ResetReading()
            for feat in self.lyr:
                g = feat.GetGeometryRef()
                if g is not None:
                    kind = _geometry_kind(ogr.GT_Flatten(g.GetGeometryType()))
                    z, m = bool(g.Is3D()), bool(g.IsMeasured())
                    break
        wkt = "" if self.srs is None else self.srs.ExportToWkt(["FORMAT=WKT2_2019"])
        self.schema = model.Schema(fields, kind, z, m, wkt, multi)

    def state(self, feat):
        return State(intake.ogr_wkb(feat), {n: intake.ogr_value(feat, i) for i, n in enumerate(self.names)})

    def rows(self):
        self.lyr.ResetReading()
        for feat in self.lyr:
            yield feat.GetFID(), self.state(feat)

    def get(self, fids):
        out = {}
        for fid in fids:
            feat = self.lyr.GetFeature(fid)
            if feat is not None:
                out[fid] = self.state(feat)
        return out

    def close(self):
        self.lyr = self.ds = None


def _set_field(feat, i, v):
    if v is None:
        feat.SetFieldNull(i)
    elif isinstance(v, bytes):
        feat.SetFieldBinaryFromHexString(i, v.hex())
    elif isinstance(v, Stamp):
        feat.SetField(i, v.text)
    elif isinstance(v, bool):
        feat.SetField(i, int(v))
    else:
        feat.SetField(i, v)


def _ogr_geometry(data, flat):
    from osgeo import ogr

    if data is None:
        return None
    g = ogr.CreateGeometryFromWkb(data)
    force = {ogr.wkbMultiPolygon: ogr.ForceToMultiPolygon, ogr.wkbMultiLineString: ogr.ForceToMultiLineString,
             ogr.wkbMultiPoint: ogr.ForceToMultiPoint}.get(flat)
    return force(g) if force is not None and ogr.GT_Flatten(g.GetGeometryType()) != flat else g


def _prune_backups(path, keep, newest=""):
    """The newest ``keep`` of this file's "before return" copies stay; ``newest``, just made, always does.

    Within one second a name freed by an earlier pruning is used again, so the order there is the files' own time."""
    folder, base = os.path.split(os.path.abspath(path))
    pattern = re.compile(re.escape(os.path.splitext(base)[0]) + r"\.before-return-(\d{8}-\d{6})(?:-\d+)?\.gpkg$")
    found = []
    for name in os.listdir(folder):
        hit = pattern.match(name)
        if hit:
            old = os.path.join(folder, name)
            try:
                found.append((old == newest, hit.group(1), os.stat(old).st_mtime_ns, old))
            except OSError:
                pass
    for *_order, old in sorted(found, reverse=True)[max(keep, 1):]:
        try:
            os.remove(old)
        except OSError:
            pass


def _check(feedback, done=0, total=0):
    if feedback is not None:
        if feedback.isCanceled():
            raise Cancelled("cancelled")
        if total:
            feedback.setProgress(100.0 * done / total)


def apply_ogr(path, table, patch, run, feedback=None, keep=3, run_id="", before_commit=None):
    """One OGR transaction after a file copy (the newest ``keep`` are kept). -> Applied. Meant for a background
    job; its time grows with the patch. Raises Stale or Cancelled with the file as it was.

    The added rows get their uids inside the transaction (``Applied.uids``). ``run_id``: kept in the file by the
    same transaction, so that it can be asked later whether it happened (``committed``).
    ``before_commit(born {key: fid}, uids {key: uid})`` may raise: nothing is written then."""
    from osgeo import gdal, ogr

    from ..diwan.store import Diwan

    gdal.UseExceptions()
    key = os.path.normcase(os.path.abspath(path))
    if key in _BUSY:
        raise Stale("Another return is being written into this file. Nothing was changed.")
    _BUSY.add(key)
    try:
        counts = {"add": 0, "change": 0, "delete": 0}
        applied = Applied(counts)
        if not (patch.sets or patch.adds or patch.dels or patch.columns):
            return applied
        if not os.access(path, os.W_OK):
            raise Stale("The file is read only. Nothing was changed.")
        if shutil.disk_usage(os.path.dirname(os.path.abspath(path))).free < 2 * os.path.getsize(path) + 50 * 1024 ** 2:
            raise Stale("There is not enough free disk space. Nothing was changed.")
        with Diwan(path) as d:
            d.reconcile(table, "", "external")     # edits of other programs are in the history before anything
            _fresh(path, table, patch, d)
            _check(feedback)
            applied.backup = d._backup()
            ds = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_UPDATE, allowed_drivers=["GPKG"])
            if ds is None:
                raise Stale("The file is in use. Nothing was changed.")
            lyr = ds.GetLayerByName(table)
            touched, added = [], []
            wanted = getattr(patch, "fids", None) or {}
            ds.StartTransaction()
            try:
                for column in patch.columns:
                    lyr.CreateField(_field_defn(column))
                defn = lyr.GetLayerDefn()
                flat = ogr.GT_Flatten(lyr.GetGeomType())
                total = len(patch.sets) + len(patch.adds) + len(patch.dels)
                done = 0
                for _key, fid, before, after, columns in patch.sets:
                    feat = lyr.GetFeature(fid)
                    if after.g != before.g:
                        feat.SetGeometry(_ogr_geometry(after.g, flat))
                    for name in columns:
                        _set_field(feat, _index(defn, name), after.a[name])
                    lyr.SetFeature(feat)
                    touched.append(fid)
                    done += 1
                    if not done % 500:
                        _check(feedback, done, total)
                for new_key, after in patch.adds:
                    feat = ogr.Feature(defn)
                    if after.g is not None:
                        feat.SetGeometry(_ogr_geometry(after.g, flat))
                    for name, v in after.a.items():
                        if v is not None:
                            _set_field(feat, _index(defn, name), v)
                    old = wanted.get(new_key)
                    if old is not None and lyr.GetFeature(old) is None:     # an undo: the row number it had
                        feat.SetFID(old)
                    lyr.CreateFeature(feat)
                    added.append((new_key, feat.GetFID()))
                    touched.append(feat.GetFID())
                    done += 1
                    if not done % 500:
                        _check(feedback, done, total)
                for _key, fid, _before in patch.dels:
                    lyr.DeleteFeature(fid)
                    touched.append(fid)
                    done += 1
                    if not done % 500:
                        _check(feedback, done, total)
                born = dict(added)
                # an undo puts a feature back under its own identity
                uids = {k: k if isinstance(k, str) else patch.uids.get(k) or str(uuid.uuid4())
                        for k, _f in added}
                _identify(ds, table, born, uids, run_id)
                if before_commit is not None:
                    before_commit(born, uids)
                _check(feedback)
                ds.CommitTransaction()
            except BaseException as e:
                ds.RollbackTransaction()
                feat = lyr = ds = None   # noqa: F841
                _remove(applied.backup)     # of a file that was not changed: it would push out a real one
                if isinstance(e, RuntimeError):
                    _log.warning("merge3: writing failed", exc_info=True)
                    raise Stale("The file is in use by another program or cannot be written. Nothing was changed.") \
                        from None
                raise
            finally:
                feat = lyr = ds = None   # noqa: F841
            counts.update(add=len(patch.adds), change=len(patch.sets), delete=len(patch.dels))
            applied.born, applied.uids = born, uids
            try:                        # the data is written: what follows must not call it a failure
                d.reconcile(table, run.by, f"import:{run.fmt}", fids=touched)
            except Exception as e:      # noqa: BLE001
                _log.exception("merge3: the history of a return failed")
                applied.warnings.append(f"history: {e}")
            try:
                main = OgrTable(path, table)
                try:
                    keys = {fid: k for k, fid, *_ in patch.sets}
                    keys.update({fid: k for k, fid in born.items()})
                    applied.stored = {keys[fid]: s for fid, s in main.get(list(keys)).items()}
                finally:
                    main.close()
            except Exception:           # noqa: BLE001 - the record then says what was to be written
                _log.warning("merge3: the written rows could not be read back", exc_info=True)
        _prune_backups(path, keep, applied.backup)
        return applied
    finally:
        _BUSY.discard(key)


def _remove(path):
    try:
        if path:
            os.remove(path)
    except OSError:
        pass


def _identify(ds, table, born, uids, run_id):
    """The uids of the added rows and the mark of the run, in the transaction of the data itself."""
    def text(v):
        return "'" + str(v).replace("'", "''") + "'"

    for key, fid in born.items():
        ds.ExecuteSQL(f"DELETE FROM diwan_ids WHERE table_name={text(table)} AND (fid={int(fid)} OR "
                      f"uid={text(uids[key])})")
        ds.ExecuteSQL(f"INSERT INTO diwan_ids VALUES ({text(table)}, {int(fid)}, {text(uids[key])})")
    if run_id:
        ds.ExecuteSQL("CREATE TABLE IF NOT EXISTS diwan_merge_done (run_id TEXT PRIMARY KEY)")
        ds.ExecuteSQL(f"INSERT INTO diwan_merge_done VALUES ({text(run_id)})")


def committed(path, run_id):
    """True when the transaction of ``run_id`` happened."""
    import sqlite3

    con = sqlite3.connect(path, timeout=30)
    try:
        return con.execute("SELECT 1 FROM diwan_merge_done WHERE run_id=?", (run_id,)).fetchone() is not None
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return False
        raise
    finally:
        con.close()


def _index(defn, name):
    i = defn.GetFieldIndex(name)
    if i < 0:
        raise Stale("The layer has no column {column} any more. Nothing was changed.", column=name)
    return i


def _field_defn(column):
    from osgeo import ogr

    kind = {model.INT: ogr.OFTInteger64, model.REAL: ogr.OFTReal, model.DATE: ogr.OFTDate, model.TIME: ogr.OFTTime,
            model.DATETIME: ogr.OFTDateTime, model.BLOB: ogr.OFTBinary}.get(column.kind, ogr.OFTString)
    if column.kind == model.BOOL:
        out = ogr.FieldDefn(column.name, ogr.OFTInteger)
        out.SetSubType(ogr.OFSTBoolean)
        return out
    return ogr.FieldDefn(column.name, kind)


def _fresh(path, table, patch, d):
    """Every row the patch touches is still what it was when it was compared."""
    main = OgrTable(path, table)
    try:
        items = [(k, fid, before) for k, fid, before, _a, _c in patch.sets] + list(patch.dels)
        now = main.get([fid for _k, fid, _b in items])
        for key, fid, before in items:
            state = now.get(fid)
            if (state is None or digest(state, main.names) != digest(before, main.names)
                    or (isinstance(key, str) and d.uid_of(table, fid) != key)):
                raise Stale("The layer changed while the copy was being looked at. Nothing was changed. Bring the "
                            "copy back again.")
        have = {n.lower() for n in main.names}
        if any(c.name.lower() in have for c in patch.columns):
            raise Stale("The layer changed while the copy was being looked at. Nothing was changed. Bring the copy "
                        "back again.")
    finally:
        main.close()


# ---- a layer of the project (QField, rooms) ------------------------------------------------------------------------
def qt_value(v):
    """A value of the model as QGIS takes it."""
    from qgis.PyQt.QtCore import QByteArray, QDate, QDateTime, Qt, QTime

    if isinstance(v, Stamp):
        cls = {"date": QDate, "time": QTime, "datetime": QDateTime}[v.kind]
        return cls.fromString(v.text, Qt.DateFormat.ISODateWithMs)
    if isinstance(v, bytes):
        return QByteArray(v)
    return v


def model_value(v):
    """A QGIS attribute as a value of the model."""
    from qgis.PyQt.QtCore import QByteArray, QDate, QDateTime, Qt, QTime

    if v is None:
        return None
    if isinstance(v, (bool, int, float, str)):
        return v
    for cls, kind in ((QDateTime, "datetime"), (QDate, "date"), (QTime, "time")):
        if isinstance(v, cls):
            if not v.isValid():
                return None
            return intake.stamp(kind, v.toString(Qt.DateFormat.ISODateWithMs))
    if isinstance(v, (QByteArray, bytes, bytearray)):
        return bytes(v)
    if type(v).__name__ == "QVariant":
        return None if v.isNull() else model_value(v.value())
    if isinstance(v, (list, tuple)):
        import json

        return json.dumps(list(v), ensure_ascii=False, default=str)
    return str(v)


class LayerTable:
    """A layer of the project: every stored row, without the layer's filter."""

    def __init__(self, layer, skip=("biruni_src",)):
        from qgis.core import QgsFieldConstraints, QgsWkbTypes
        from qgis.PyQt.QtCore import QMetaType

        self.layer = layer
        pk = set(layer.dataProvider().pkAttributeIndexes()) if layer.providerType() == "ogr" else set()
        kinds = {QMetaType.Type.Bool: model.BOOL, QMetaType.Type.Int: model.INT, QMetaType.Type.UInt: model.INT,
                 QMetaType.Type.LongLong: model.INT, QMetaType.Type.ULongLong: model.INT,
                 QMetaType.Type.Double: model.REAL, QMetaType.Type.QDate: model.DATE,
                 QMetaType.Type.QTime: model.TIME, QMetaType.Type.QDateTime: model.DATETIME,
                 QMetaType.Type.QByteArray: model.BLOB}
        fields, self.index = [], {}
        for i, f in enumerate(layer.fields()):
            origin = layer.fields().fieldOrigin(i).name.replace("Origin", "")    # joins and formulas are not ours
            if i in pk or f.name().lower() in skip or origin not in ("Provider", "Edit"):
                continue
            kind = kinds.get(QMetaType.Type(f.type()), model.TEXT)
            allowed = None
            setup = layer.editorWidgetSetup(i)
            if setup.type() == "ValueMap":
                raw = setup.config().get("map") or {}
                items = raw if isinstance(raw, list) else [raw]
                codes = [values.convert(v, Field(f.name(), kind)) for d in items for v in d.values()
                         if v != "{2839923C-8B7D-419E-B84B-CA2FE9B80EC7}"]     # QGIS's own word for NULL
                allowed = tuple(v for ok, v in codes if ok) or None
            not_null = bool(f.constraints().constraints() & QgsFieldConstraints.Constraint.ConstraintNotNull)
            fields.append(Field(f.name(), kind, f.length() if kind == model.TEXT else 0, not_null, allowed))
            self.index[f.name()] = i
        self.names = [f.name for f in fields]
        self.pk = pk
        wkb = layer.wkbType()
        if not layer.isSpatial():
            self.schema = model.Schema(fields)
        else:
            kind = {0: model.POINT, 1: model.LINE, 2: model.POLYGON}.get(int(layer.geometryType().value), model.POLYGON)
            self.schema = model.Schema(fields, kind, QgsWkbTypes.hasZ(wkb), QgsWkbTypes.hasM(wkb),
                                       layer.crs().toWkt(), QgsWkbTypes.isMultiType(wkb))

    def state(self, feat):
        g = feat.geometry()
        data = None if g is None or g.isNull() or g.isEmpty() else bytes(g.asWkb())
        if data is not None:
            data = shape_iso(data)
        # By name: while a save is still running, the rows of the file do not have a column that the save adds.
        at = feat.fieldNameIndex
        return State(data, {n: model_value(feat.attribute(j)) if (j := at(n)) >= 0 else None for n in self.index})

    def _read(self, request=None):
        from qgis.core import QgsFeatureRequest

        from ..stored_layer import unfiltered

        with unfiltered(self.layer) as source:
            for f in source.getFeatures(request or QgsFeatureRequest()):
                yield f.id(), self.state(f)

    def rows(self):
        return self._read()

    def get(self, fids):
        from qgis.core import QgsFeatureRequest

        return dict(self._read(QgsFeatureRequest().setFilterFids(list(fids)))) if fids else {}


def shape_iso(data):
    """QGIS writes the old 2.5D codes for some shapes: the model wants ISO WKB."""
    from .wkb import read, write

    try:
        g = read(data)
    except ValueError:
        return data
    return write(g) if _has_old(g) else data


def _has_old(g):
    return g.old25d or any(_has_old(k) for k in g.kids)


def _qgs_geometry(data):
    from qgis.core import QgsGeometry

    g = QgsGeometry()
    if data is not None:
        g.fromWkb(data)
    return g


def _same_written(state, after, columns):
    return state.g == after.g and all(values.same(state.a.get(n), after.a.get(n), model.TEXT, 1e-12)
                                      for n in columns)


def _same_new(state, after):
    """An added feature as it was stored: what the copy gave is there."""
    g = state.g
    if (g is None) != (after.g is None):
        return False
    if g is not None and not shape.same(g, after.g, 1e-7):
        return False
    return all(values.same(state.a.get(n), v, model.TEXT, 1e-9) for n, v in after.a.items() if v is not None)


def apply_layer(layer, patch, run, feedback=None):
    """One edit command on the window thread, in slices of 2,000; the layer stays in edit mode. -> Applied.
    The window stays alive between slices (processEvents), so the caller shows a modal progress whose Cancel is
    ``feedback``. An error or Cancel undoes the whole command. ``run.saved(job)`` is called when the user saves the
    layer, with what is really in the saved data (see _Pending); nothing is recorded when the edits are discarded."""
    from qgis.core import QgsField, QgsVectorLayerUtils
    from qgis.PyQt.QtCore import QCoreApplication, QMetaType

    if layer.readOnly():
        raise Stale("The layer is read only. Nothing was changed.")
    counts = {"add": 0, "change": 0, "delete": 0}
    applied = Applied(counts)
    if not (patch.sets or patch.adds or patch.dels or patch.columns):
        return applied
    key = layer.id()
    if key in _BUSY:
        raise Stale("Another return is being written into this layer. Nothing was changed.")
    _BUSY.add(key)
    started = False
    try:
        main = LayerTable(layer)
        items = [(k, fid, before) for k, fid, before, _a, _c in patch.sets] + list(patch.dels)
        total = 2 * len(items) + len(patch.adds)
        done = 0
        for at in range(0, len(items), SLICE):
            part = items[at:at + SLICE]
            now = main.get([fid for _k, fid, _b in part])
            for _k, fid, before in part:
                if fid not in now or digest(now[fid], main.names) != digest(before, main.names):
                    raise Stale("The layer changed while the copy was being looked at. Nothing was changed. Bring "
                                "the copy back again.")
            done += len(part)
            _check(feedback, done, total)
            QCoreApplication.processEvents()
        if not layer.isEditable():
            if not layer.startEditing():
                raise Stale("The layer cannot be edited. Nothing was changed.")
            started = True
        new_ids = []
        layer.beginEditCommand(run.title)
        try:
            for column in patch.columns:
                kind = {model.INT: QMetaType.Type.LongLong, model.REAL: QMetaType.Type.Double,
                        model.BOOL: QMetaType.Type.Bool, model.DATE: QMetaType.Type.QDate,
                        model.DATETIME: QMetaType.Type.QDateTime}.get(column.kind, QMetaType.Type.QString)
                if not layer.addAttribute(QgsField(column.name, kind)):
                    raise Stale("The column {column} cannot be added. Nothing was changed.", column=column.name)
            index = {f.name(): i for i, f in enumerate(layer.fields())}

            def at_index(name):
                if name not in index:
                    raise Stale("The layer has no column {column} any more. Nothing was changed.", column=name)
                return index[name]

            def pause():
                nonlocal done
                done += 1
                if not done % SLICE:
                    _check(feedback, done, total)
                    QCoreApplication.processEvents()

            for _k, fid, before, after, columns in patch.sets:
                if after.g != before.g and not layer.changeGeometry(fid, _qgs_geometry(after.g)):
                    raise Stale("A shape cannot be written. Nothing was changed.")
                if columns and not layer.changeAttributeValues(
                        fid, {at_index(n): qt_value(after.a[n]) for n in columns}):
                    raise Stale("A value cannot be written. Nothing was changed.")
                pause()
            context = layer.createExpressionContext()
            for new_key, after in patch.adds:
                attrs = {at_index(n): qt_value(v) for n, v in after.a.items() if at_index(n) not in main.pk}
                feat = QgsVectorLayerUtils.createFeature(layer, _qgs_geometry(after.g), attrs, context)
                old = (getattr(patch, "fids", None) or {}).get(new_key)
                if old is not None and len(main.pk) == 1 and not main.get([old]):   # an undo: the number it had
                    feat.setAttribute(next(iter(main.pk)), old)
                if not layer.addFeature(feat):
                    raise Stale("A feature cannot be added. Nothing was changed.")
                new_ids.append((new_key, feat.id()))
                pause()
            for _k, fid, _before in patch.dels:
                if not layer.deleteFeature(fid):
                    raise Stale("A feature cannot be deleted. Nothing was changed.")
                pause()
            _check(feedback)
        except BaseException:
            layer.destroyEditCommand()
            raise
        layer.endEditCommand()
        counts.update(add=len(patch.adds), change=len(patch.sets), delete=len(patch.dels))
        applied.born = dict(new_ids)
        if run.saved is not None:
            _Pending(layer, patch, run, new_ids)
        return applied
    except BaseException:
        if started:
            layer.rollBack()
        raise
    finally:
        _BUSY.discard(key)


class _Pending:
    """Waits for the user's Save or Discard of a layer a return was written into.

    What is in the data is learnt from the data, never from row numbers or from the values that were meant: the
    features added are followed from their temporary ids to the stored ones, and every row is read back as it was
    stored. ``run.saved`` (an object) may have ``planned(job)``, called before the save writes anything, and is
    called with the job: {"born" {key: fid}, "stored" {key: State}, "taken" set of keys settled in the data,
    "vanished" keys whose row the user deleted, "mine" {key: columns the user corrected}, "meta" {key: dict}}."""

    held = set()

    def __init__(self, layer, patch, run, temps=()):
        self.layer, self.patch, self.run = layer, patch, run
        self.temps = dict(temps)                    # {key: temporary id} of the added features
        self.final = {}                             # {temporary id: id in the data}
        self.removed, self.wrote = set(), False
        self.buffer, self.committing, self._gone = {}, False, None
        self._signals = ((layer.beforeCommitChanges, self._before), (layer.featureDeleted, self._deleted),
                         (layer.featureAdded, self._renamed), (layer.committedFeaturesRemoved, self._removed_ids),
                         (layer.committedFeaturesAdded, self._wrote), (layer.committedAttributeValuesChanges, self._wrote),
                         (layer.committedGeometriesChanges, self._wrote), (layer.afterCommitChanges, self._saved),
                         (layer.afterRollBack, self._rolled_back), (layer.willBeDeleted, self._rolled_back))
        for signal, slot in self._signals:
            signal.connect(slot)
        _Pending.held.add(self)

    def live(self):
        """True while something of this return still waits in the edit buffer (not after an Undo of it)."""
        try:
            edits = self.layer.editBuffer()
            if edits is None:
                return False
            added = edits.addedFeatures()
            if any(t in added for t in self.temps.values()) or self.wrote or self.removed:
                return True
            deleted = set(edits.deletedFeatureIds())
            if any(fid in deleted for _k, fid, _b in self.patch.dels):
                return True
            main = LayerTable(self.layer)
            now = main.get([fid for _k, fid, *_ in self.patch.sets])
            return any(not identity.is_back("set", before, after, now.get(fid))
                       for _k, fid, before, after, _c in self.patch.sets)
        except Exception:  # noqa: BLE001 - when in doubt it waits
            _log.warning("merge3: the edit buffer could not be read", exc_info=True)
            return True

    # -- the signals of one save ------------------------------------------------------------------------------------
    def _columns(self, main):
        """[(name, length, precision)] of identity.like: not the columns a save rewrites."""
        out = []
        for name in main.names:
            i = main.index[name]
            if not self.layer.defaultValueDefinition(i).applyOnUpdate():
                f = self.layer.fields()[i]
                out.append((name, max(f.length(), 0), max(f.precision(), 0)))
        return out

    def _before(self, *_args):
        self.committing = True
        try:
            main = LayerTable(self.layer)
            fids = [fid for _k, fid, *_ in self.patch.sets]
            fids += [self.final.get(t, t) for t in self.temps.values()]
            now = main.get(fids)
            for k, fid, *_ in self.patch.sets:
                if fid in now:
                    self.buffer[k] = now[fid]
            for k, temp in self.temps.items():
                if self.final.get(temp, temp) in now:
                    self.buffer[k] = now[self.final.get(temp, temp)]
            planned = getattr(self.run.saved, "planned", None)
            if planned is not None:
                columns = self._columns(main)
                counted = {}
                for f in self.layer.dataProvider().getFeatures():
                    text = identity.like(main.state(f), columns)
                    counted[text] = counted.get(text, 0) + 1
                expect = []
                for kind, items in (("add", [(k, self.buffer[k]) for k in self.temps if k in self.buffer]),
                                    ("set", [(k, self.buffer[k]) for k, *_ in self.patch.sets if k in self.buffer]),
                                    ("del", [(k, b) for k, _f, b in self.patch.dels])):
                    for key, state in items:
                        text = identity.like(state, columns)
                        expect.append((kind, key, text, counted.get(text, 0)))
                planned(columns, expect)
        except Exception:  # noqa: BLE001 - a slot of Qt: the save goes on
            _log.exception("merge3: what a save is about to write could not be kept")

    def _deleted(self, fid):
        self._gone = fid if self.committing and fid < 0 else None

    def _renamed(self, fid):
        if self.committing and self._gone is not None:
            self.final[self._gone] = fid
        self._gone = None

    def _removed_ids(self, _layer_id, ids):
        self.removed |= set(ids)

    def _wrote(self, *_args):
        self.wrote = True

    def _rolled_back(self):
        if self.wrote or self.removed or self.final:       # part of it was saved before the discard
            self._saved()
            return
        forget = getattr(self.run.saved, "discarded", None)
        if forget is not None:
            forget()
        self._drop()

    def _drop(self):
        for signal, slot in self._signals:
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        _Pending.held.discard(self)

    def _saved(self):
        self.committing = False
        try:
            self.run.saved(self._job())
        except Exception:  # noqa: BLE001 - a slot of Qt: the data is saved, only the record failed
            _log.exception("merge3: the record of a saved return failed")
            from ..i18n import tr

            tell(tr("The changes are saved, but their record could not be written yet. It is completed the next "
                    "time this copy is brought back."))
        finally:
            self._drop()

    def _job(self):
        main = LayerTable(self.layer)
        columns = self._columns(main)
        born = {k: self.final[t] for k, t in self.temps.items() if t in self.final}
        out = {"born": born, "stored": {}, "taken": set(born), "vanished": [], "mine": {}, "meta": {}}
        changed = []                                # (key, row number it had) of the changes that are in the data
        for k, fid, before, after, cols in self.patch.sets:
            if fid in self.removed:
                out["taken"].add(k)
                out["vanished"].append(k)
                continue
            was = self.buffer.get(k)                # as the user saved it
            if was is None or (not any(not values.same(was.a.get(n), before.a.get(n), model.TEXT, 0) for n in cols)
                               and (before.g == after.g or was.g == before.g)):
                continue
            out["taken"].add(k)
            changed.append((k, fid))
        out["taken"] |= {k for k, fid, _b in self.patch.dels if fid in self.removed}
        out["stored"] = self._read_back(main, columns, changed + list(born.items()))
        written = {k: (after, cols, after.g != before.g) for k, _f, before, after, cols in self.patch.sets}
        written.update({k: (after, list(after.a), True) for k, after in self.patch.adds})
        names = {n for n, _l, _p in columns}
        for k, state in self.buffer.items():
            after, cols, moved = written[k]
            mine = [n for n in cols if n in names and n not in main.pk and n in state.a
                    and not values.same(state.a[n], after.a.get(n), model.TEXT, 1e-12)
                    and not (values.empty(after.a.get(n)) and k in born)]
            if moved and state.g != after.g and (state.g is None or after.g is None
                                                 or not shape.same(state.g, after.g, 1e-7)):
                mine.append("")
            if mine:
                out["mine"][k] = mine
        if not _stable(self.layer):
            self._count_twins(main, out)
        return out

    def _read_back(self, main, columns, wanted):
        """{key: the row as it was stored} of ``wanted`` = [(key, row number)]. Where numbers move (a GeoJSON file
        answers by the new ones while the save is still being told about) a row is taken only when it holds what
        was saved."""
        if _stable(self.layer):
            now = main.get([fid for _k, fid in wanted])
            return {k: now[fid] for k, fid in wanted if fid in now}
        rows = list(main.rows())
        texts = {}
        for fid, state in rows:
            texts.setdefault(identity.like(state, columns), []).append((fid, state))
        out, used = {}, set()
        for key, fid in wanted:
            state = self.buffer.get(key)
            if state is None:
                continue
            free = [(f, s) for f, s in texts.get(identity.like(state, columns), ()) if f not in used]
            if free:
                f, s = next(((f, s) for f, s in free if f == fid), free[0])
                used.add(f)
                out[key] = s
        return out

    def _count_twins(self, main, out):
        """How many rows are exactly like each item now: what an undo needs where row numbers prove nothing."""
        wanted = {}
        for k, state in out["stored"].items():
            wanted[k] = ("m", identity.digest(state, main.names))
        for k, _fid, before in self.patch.dels:
            if k in out["taken"]:
                wanted[k] = ("left", identity.digest(before, main.names))
        if not wanted:
            return
        counted = {}
        for _fid, state in main.rows():
            d = identity.digest(state, main.names)
            counted[d] = counted.get(d, 0) + 1
        for k, (name, d) in wanted.items():
            out["meta"][k] = {name: counted.get(d, 0)}


def _stable(layer):
    from ..share import qfield

    return qfield._stable_ids(layer)


def waiting_for(layer_id, keys):
    """True while a return of the same copy (or the same undo) waits unsaved in the layer's edit buffer."""
    for pending in list(_Pending.held):
        try:
            same = pending.layer.id() == layer_id and getattr(pending.run.saved, "key", None) in keys
        except RuntimeError:            # the layer is gone
            _Pending.held.discard(pending)
            continue
        if same:
            if pending.live():
                return True
            pending._drop()             # every change of it was taken back with Undo
    return False


def today():
    return dt.datetime.now().isoformat(timespec="seconds")
