"""Writing a plan.Patch (plan 3.11): all or nothing, and no other way once writing began.

``OgrTable`` and ``LayerTable`` are the main file as the roads read it. The writers read it the same way just
before they write, so "it changed since it was compared" is found feature by feature. Only the columns a
Patch.sets item lists are written."""
import datetime as dt
import os
import re
import shutil
from dataclasses import dataclass, field

from . import Cancelled, intake, model, shape, values
from .model import Field, Stamp, State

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


def apply_ogr(path, table, patch, run, feedback=None, keep=3):
    """One OGR transaction after a file copy (the newest ``keep`` are kept). -> Applied. Meant for a background
    job; its time grows with the patch. Raises Stale or Cancelled with the file as it was."""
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
                _check(feedback)
                ds.CommitTransaction()
            except BaseException:
                ds.RollbackTransaction()
                raise
            finally:
                feat = lyr = ds = None   # noqa: F841
            counts.update(add=len(patch.adds), change=len(patch.sets), delete=len(patch.dels))
            applied.born = dict(added)
            try:                        # the data is written: what follows must not call it a failure
                with d.con:
                    for new_key, fid in added:
                        if isinstance(new_key, str):      # an undo puts a feature back under its own identity
                            d.con.execute("DELETE FROM diwan_ids WHERE table_name=? AND (fid=? OR uid=?)",
                                          (table, fid, new_key))
                            d.con.execute("INSERT INTO diwan_ids VALUES (?, ?, ?)", (table, fid, new_key))
                d.reconcile(table, run.by, f"import:{run.fmt}", fids=touched)
                applied.uids = {new_key: d.uid_of(table, fid) for new_key, fid in added}
            except Exception as e:      # noqa: BLE001
                applied.warnings.append(f"history: {e}")
        _prune_backups(path, keep, applied.backup)
        return applied
    finally:
        _BUSY.discard(key)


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
        return State(data, {n: model_value(feat.attribute(i)) for n, i in self.index.items()})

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
    ``feedback``. An error or Cancel undoes the whole command. ``run.saved(written, born)`` is called when the
    user saves the layer, with only what is really in the saved data (an Undo before Save is seen); nothing is
    recorded when the edits are discarded."""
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
            _Pending(layer, patch, run)
        return applied
    except BaseException:
        if started:
            layer.rollBack()
        raise
    finally:
        _BUSY.discard(key)


class _Pending:
    """Waits for the user's Save or Discard of a layer a return was written into."""

    held = set()

    def __init__(self, layer, patch, run):
        self.layer, self.patch, self.run, self.added = layer, patch, run, []
        layer.committedFeaturesAdded.connect(self._added)
        layer.afterCommitChanges.connect(self._saved)
        layer.afterRollBack.connect(self._drop)
        layer.willBeDeleted.connect(self._drop)
        _Pending.held.add(self)

    def _added(self, _layer_id, features):
        self.added += [f.id() for f in features]

    def _drop(self):
        for signal, slot in ((self.layer.committedFeaturesAdded, self._added),
                             (self.layer.afterCommitChanges, self._saved), (self.layer.afterRollBack, self._drop),
                             (self.layer.willBeDeleted, self._drop)):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        _Pending.held.discard(self)

    def _saved(self):
        try:
            main = LayerTable(self.layer)
            fids = [fid for _k, fid, _b, _a, _c in self.patch.sets] + [fid for _k, fid, _b in self.patch.dels]
            now = main.get(fids)
            written, born = set(), {}
            for k, fid, _before, after, columns in self.patch.sets:
                if fid in now and _same_written(now[fid], after, columns):
                    written.add(k)
            written |= {k for k, fid, _b in self.patch.dels if fid not in now}
            new = main.get(self.added)
            for k, after in self.patch.adds:
                fid = next((f for f, s in new.items() if _same_new(s, after)), None)
                if fid is not None:
                    born[k] = fid
                    written.add(k)
                    del new[fid]
            self.run.saved(written, born)
        except Exception:  # noqa: BLE001 - a slot of Qt: the data is saved, only the record failed
            import logging

            logging.getLogger("biruni.merge3").exception("merge3: the record of a saved return failed")
        finally:
            self._drop()


def today():
    return dt.datetime.now().isoformat(timespec="seconds")
