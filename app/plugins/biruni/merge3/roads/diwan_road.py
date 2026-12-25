"""Diwan copies: export with a ticket, plan the return, apply it (plan 3.2 to 3.11).

None of the three is for the window thread: each reads or writes a whole table. ``plan_return`` writes nothing to
the main file or its log. A copy made by an earlier version has no ticket: when the table is as it was at export
the main file is the base ("feature"), else every difference is a question ("two-sided", 3.9)."""
import base64
import functools
import json
import logging
import os
import sqlite3
import time

from .. import Refused, apply, columns, intake, journal, model, record, ticket, values, waiting
from ..model import State
from . import copies, xlsx

_log = logging.getLogger("biruni.merge3")
DRIVER_BY_EXT = {e: d for d, exts in intake.DRIVERS.items() for e in exts}


def _osr(wkt):
    from osgeo import osr

    if not wkt:
        return None
    s = osr.SpatialReference()
    s.ImportFromWkt(wkt)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def _same_crs(a, b):
    return bool(a.IsSame(b, ["IGNORE_DATA_AXIS_TO_SRS_AXIS_MAPPING=YES"]))


# ---- the conversion Biruni makes itself (KML is written in WGS 84) ------------------------------------------------
def _qgs_transform(main_wkt, pipeline):
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCoordinateTransformContext

    src = QgsCoordinateReferenceSystem.fromWkt(main_wkt)
    dst = QgsCoordinateReferenceSystem("EPSG:4326")
    context = QgsCoordinateTransformContext()
    context.addCoordinateOperation(src, dst, pipeline)
    return QgsCoordinateTransform(src, dst, context)


def default_pipeline(main_wkt, x, y):
    """The operation this PC takes to WGS 84 at (x, y), as PROJ text ("" when there is none)."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsProject

    src = QgsCoordinateReferenceSystem.fromWkt(main_wkt)
    ct = QgsCoordinateTransform(src, QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance())
    ct.transform(x, y)
    return ct.instantiatedCoordinateOperationDetails().proj


def converter(main_wkt, pipeline, back):
    """A list of (x, y) from the main system to WGS 84 (``back``: the exact inverse)."""
    from qgis.core import Qgis, QgsPointXY

    ct = _qgs_transform(main_wkt, pipeline)
    way = Qgis.TransformDirection.Reverse if back else Qgis.TransformDirection.Forward

    def run(pts):
        out = []
        for x, y in pts:
            p = ct.transform(QgsPointXY(x, y), way)
            out.append((p.x(), p.y()))
        return out

    return run


def _move(data, fn):
    """``data`` (WKB) with every (x, y) through ``fn``; heights and measures as they are."""
    from .. import wkb

    g = wkb.read(data)

    def pts(seq):
        if not seq:
            return seq
        done = fn([(p[0], p[1]) for p in seq])
        return [(x, y) + tuple(p[2:]) for (x, y), p in zip(done, seq)]

    def walk(x):
        x.pts, x.rings = pts(x.pts), [pts(r) for r in x.rings]
        for k in x.kids:
            walk(k)

    walk(g)
    return wkb.write(g)


# ---- export -----------------------------------------------------------------------------------------------------
def export(path, table, out_path, driver=None, leave_out=(), to="", by="", feedback=None):
    """Diwan.export, then the ticket. -> features written. A ticket that cannot be made never fails the export: the
    copy then comes back the way an older one does."""
    from ...diwan.store import SIDE, UID_FIELD, Diwan, DiwanError, now
    from ...safe_write import refuse_same, safe_output, write_small

    ext = os.path.splitext(out_path)[1].lower()
    driver = driver or DRIVER_BY_EXT.get(ext)
    if driver is None:
        raise DiwanError("Unknown format for {file}.", file=out_path)
    pipeline = ""
    with Diwan(path) as d:
        d.reconcile(table, "", "external")          # every row has an identity, and the log number means "now"
        seq = d.con.execute("SELECT COALESCE(MAX(seq), 0) FROM diwan_log").fetchone()[0]
        main = apply.OgrTable(path, table)
        try:
            kept = [n for n in main.names if n.lower() not in {x.lower() for x in leave_out}]
            side = {"diwan": "0.1", "file_id": d.meta("file_id"), "table": table, "exported_at": now(),
                    "driver": driver, "fields": {}}
            if driver == "XLSX":
                ids = d.ids(table)
                refuse_same([out_path], [path])
                binary = {f.name for f in main.schema.fields if f.kind == model.BLOB}
                kept = [n for n in kept if n not in binary]
                with safe_output(out_path) as out:
                    uids = xlsx.write(out.tmp, kept, ((ids.get(fid), s.a) for fid, s in main.rows()))
                side.update(uids=[u for u in uids if u], state=d.token(table))
                write_small(out_path + SIDE, json.dumps(side, ensure_ascii=False))
                count = len(uids)
            elif driver == "KML" and main.schema.geom != model.NONE and main.srs is not None:
                pipeline, count = _export_kml(d, main, table, out_path, path, leave_out, side)
            else:
                count = d.export(table, out_path, driver, leave_out, feedback)
                with open(out_path + SIDE, encoding="utf-8") as fh:
                    side = json.load(fh)
            try:
                made = _ticket(path, table, out_path, driver, main, d, side, kept, seq, pipeline, to, by, UID_FIELD)
                side.update(ticket=made.id, seq=seq)
                made.shut()
                write_small(out_path + SIDE, json.dumps(side, ensure_ascii=False))
                ticket.prune(path)
            except Exception:  # noqa: BLE001 - the export itself succeeded
                _log.exception("merge3: no ticket for %s", out_path)
        finally:
            main.close()
    return count


def _export_kml(d, main, table, out_path, path, leave_out, side):
    """KML is in WGS 84. Biruni converts itself, with one operation it keeps in the ticket, so that the way back
    is its exact inverse."""
    from osgeo import gdal, ogr, osr

    from ...diwan.store import SIDE
    from ...safe_write import refuse_same, safe_output, write_small

    src = gdal.OpenEx(path, gdal.OF_VECTOR, allowed_drivers=["GPKG"])
    slyr = src.GetLayerByName(table)
    wgs = osr.SpatialReference()
    wgs.ImportFromEPSG(4326)
    wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    box = slyr.GetExtent(can_return_null=True) or (0, 0, 0, 0)
    pipeline = default_pipeline(main.schema.crs, (box[0] + box[1]) / 2, (box[2] + box[3]) / 2)
    mem = ogr.GetDriverByName("Memory").CreateDataSource("m")
    mlyr = mem.CreateLayer(table, wgs, slyr.GetGeomType())
    defn = slyr.GetLayerDefn()
    for i in range(defn.GetFieldCount()):
        mlyr.CreateField(defn.GetFieldDefn(i))
    forward = converter(main.schema.crs, pipeline, False)
    slyr.ResetReading()
    for f in slyr:
        out = ogr.Feature(mlyr.GetLayerDefn())
        out.SetFrom(f)
        out.SetFID(f.GetFID())
        data = intake.ogr_wkb(f)
        out.SetGeometry(None if data is None else ogr.CreateGeometryFromWkb(_move(data, forward)))
        mlyr.CreateFeature(out)
    refuse_same([out_path], [path])
    with safe_output(out_path) as out:
        fields, uids = d._write_copy(table, mlyr, "KML", out.tmp, leave_out)
    side.update(uids=uids, state=d.token(table), fields=fields)
    write_small(out_path + SIDE, json.dumps(side, ensure_ascii=False))
    return pipeline, len(uids)


def _column_map(copy_fields, names, side_fields, id_column):
    """{column of the copy: column of the table}: the name the export gave it, the same name, else a shapefile's
    shortened one."""
    cmap, taken = {}, set()
    given = side_fields if isinstance(side_fields, dict) else {}
    for f in copy_fields:
        if f.name.lower() == id_column.lower():
            continue
        wanted = given.get(f.name, f.name)
        col = next((c for c in names if c == wanted and c not in taken), None)
        if col is None:
            col = next((c for c in names if c.lower() == str(wanted).lower() and c not in taken), None)
        if col is None and len(str(wanted)) >= 5:
            col = next((c for c in names if c.encode("utf-8")[:10].decode("utf-8", "ignore").lower()
                        == str(wanted).lower() and c not in taken), None)
        if col is not None:
            cmap[f.name] = col
            taken.add(col)
    return cmap


def _ticket(path, table, out_path, driver, main, d, side, kept, seq, pipeline, to, by, id_column):
    reader = intake.open_copy(out_path, driver, [{"name": table, "rows": 10 ** 9}])
    try:
        copy_fields = reader.fields(table)
    finally:
        reader.close()
    cmap = _column_map(copy_fields, kept, side.get("fields"), id_column)
    ids = d.ids(table)
    spec = {
        "name": table, "copy_table": table, "driver": driver, "id_column": id_column, "cmap": cmap,
        "sent": [n for n in kept if n in cmap.values()], "names": main.names,
        "extra": [f.name for f in copy_fields if f.name not in cmap and f.name.lower() != id_column.lower()],
        "crs": main.schema.crs, "seq": seq,
        "rows": ((ids[fid], fid, state) for fid, state in main.rows() if fid in ids),
    }
    return ticket.make(path, "diwan", [spec], out_path, to=to, pipeline=pipeline, by=by, file_id=d.meta("file_id"))


# ---- what the main file and its log say ----------------------------------------------------------------------------
def _mapping(d, table):
    """{uid: fid now}, seeing renumbered rows as ``reconcile`` would, without writing anything."""
    from ...diwan.store import state_hash

    ids, current = d.ids(table), d.current(table)          # fid -> uid ; uid -> (seq, op, state)
    states = {fid: state_hash(g, a) for fid, g, a in d.rows(table)}
    out, lost = {}, {}
    for fid, uid in ids.items():
        _seq, op, state = current.get(uid, (None, "delete", None))
        if states.get(fid) == state:
            out[uid] = fid
        elif op != "delete":
            lost.setdefault(state, []).append((uid, fid))
    taken = set(out.values())
    free = {}
    for fid, state in states.items():
        if fid not in taken:
            free.setdefault(state, []).append(fid)
    for state, items in lost.items():
        for uid, fid in items:
            if free.get(state):
                out[uid] = free[state].pop()
                taken.add(out[uid])
    for items in lost.values():
        for uid, fid in items:
            if uid not in out and fid in states and fid not in taken:
                out[uid] = fid                                  # changed where it was
    return out


def _from_log(attrs, schema):
    a = {}
    for f in schema.fields:
        if f.name in attrs:
            v = attrs[f.name]
            if isinstance(v, dict) and "base64" in v:
                v = base64.b64decode(v["base64"])
            ok, out = values.convert(v, f)
            a[f.name] = out if ok else v
    return a


def shift_of(made, n, info, cmap, copy_fields, main, ids, extra, usable):
    """columns.resolve from the ticket and the main table. ``ids``: {fid: uid}."""
    entries = made.entries(n, info["names"])
    fids = {u: f for f, u in ids.items()}
    ignored = set(extra) | copies.NOT_SENT_BY_US
    fields = {f.name: f for f in main.schema.fields}

    def pairs(name):
        chosen = [u for u in entries if u in fids][:2000]
        now = main.get([fids[u] for u in chosen])
        out = []
        for u in chosen:
            image, row = made.image(n, u), now.get(fids[u])
            if image is not None and row is not None and name in image.a:
                out.append((image.a[name], row.a))
        return out

    return columns.resolve(info["names"], info["sent"], cmap, copy_fields, fields, made.columns(n), pairs, usable,
                           ignored)


def refused_values(made, n, shift):
    """{column: {uid: the value refused before}} of the copy's columns that were refused."""
    if not shift.refused:
        return {}
    out = {name: {} for name in shift.refused}
    for uid, row in made.values_of(n, shift.refused).items():
        for name, v in row.items():
            out[name][uid] = v
    return out


def _log_reader(path, table, seq, main, names, shift):
    from ...diwan.store import wkb_of

    old = model.Schema([model.Field(shift.renames.get(f.name, f.name), f.kind, f.length) for f in main.schema.fields])

    def base_of(uid, entry):
        con = sqlite3.connect(path, timeout=30)
        try:
            row = con.execute("SELECT op, geom, attrs FROM diwan_log WHERE table_name=? AND uid=? AND seq<=? "
                              "ORDER BY seq DESC LIMIT 1", (table, uid, seq)).fetchone()
        finally:
            con.close()
        if row is None or row[0] == "delete":
            return None
        state = State(wkb_of(row[1]) or None, _from_log(json.loads(row[2] or "{}"), old))
        return state if values.digest(state, names) == entry.main_hash else None

    return base_of


def _who_reader(path, table, seq=None, since=None):
    """(who, when, hint) from the log: what changed a feature here after the copy was made."""
    def who(uid):
        con = sqlite3.connect(path, timeout=30)
        try:
            if seq is not None:
                row = con.execute("SELECT who, at FROM diwan_log WHERE table_name=? AND uid=? AND seq>? "
                                  "ORDER BY seq DESC LIMIT 1", (table, uid, seq)).fetchone()
            else:
                row = con.execute("SELECT who, at FROM diwan_log WHERE table_name=? AND uid=? AND at>? "
                                  "ORDER BY seq DESC LIMIT 1", (table, uid, since or "")).fetchone()
        finally:
            con.close()
        hint = "" if seq is not None else ("changed-here" if row else "unchanged-here")
        return (row[0] or "", row[1], hint) if row else ("", "", hint)

    return who


def valid_polygon(data):
    from osgeo import ogr

    g = ogr.CreateGeometryFromWkb(data)
    return g is not None and g.IsValid()


# ---- an older copy, without a ticket -------------------------------------------------------------------------------
class OldSource(copies.CopySource):
    """No record of what was sent: the copy's row is compared with the main row as the copy would hold it, so that
    what is equal is exactly the same. ``two_sided``: it is not known which side changed (3.9)."""

    def __init__(self, two_sided, from_main, shapefile, taken=None, **spec):
        super().__init__(**spec)
        self.two_sided, self.from_main, self.shapefile = two_sided, from_main, shapefile
        self.taken = dict(taken or {})          # {mark: n} of new rows of this copy that were already taken in

    def _ours(self, uid):
        fid = self.found.get(uid)
        return None if fid is None else self.main.get([fid]).get(fid)

    def image(self, uid, row=None, ours=None):
        ours = ours or self._ours(uid)
        if ours is None:
            return None
        g = ours.g
        if g is not None and self.from_main is not None:
            g = _move(g, self.from_main)
        a = {f.name: ours.a.get(f.name) for f in self.sent}
        if row is None:
            return State(g, a)
        for f in self.sent:
            if f.name in row.a and self._same_value(f, ours.a.get(f.name), row.a[f.name]):
                a[f.name] = row.a[f.name]
        if self.shapes and row.g is not None and g is not None and self._same_shape(g, row.g):
            g = row.g
        return State(g, a)

    def _same_value(self, f, ours, raw):
        ok, v = values.convert(raw, f)
        if not ok:
            return False
        if values.same(ours, v, f.kind, 1e-9):
            return True
        if self.shapefile and isinstance(ours, str) and isinstance(v, str):     # it trims and cuts at 254 bytes
            return ours.rstrip() == v.rstrip() or (len(v.encode("utf-8")) >= 253 and ours.startswith(v))
        return False

    def _same_shape(self, ours, theirs):
        from osgeo import ogr

        from ...diwan.store import _same_geometry

        return _same_geometry(ogr.CreateGeometryFromWkb(ours), ogr.CreateGeometryFromWkb(theirs), self.tol.xy,
                              self.schema.z, self.schema.m)

    def _unchanged(self, uid, copy_fid, state):
        ours = self._ours(uid)
        if ours is None or copy_fid in self.bad or any(not values.empty(state.a.get(f.name))
                                                       for f in self.new_columns):
            return False
        image = self.image(uid, state, ours)
        same_shape = not self.shapes or state.g == image.g or (state.g is None and image.g is None)
        return same_shape and all(n not in state.a or state.a[n] == image.a.get(n) for n in self._columns)

    def _match(self, loose):
        cols = self._columns
        for uid, e in self.entries.items():
            if uid not in self.claims and e.digest is None:
                image = self.image(uid)
                e.digest = None if image is None else values.digest(image, cols)
        born, left = super()._match(loose), []
        for item in born:
            mark = self._mark(item[0])
            if self.taken.get(mark):
                self.taken[mark] -= 1
                self.already += 1
            else:
                left.append(item)
        if self.already:
            self.notes.append(("New features of this copy that were taken in before and are not added again: {n}.",
                               {"n": self.already}))
        return left

    already = 0

    def _mark(self, n):
        return values.digest(self.row(n)[1], self._columns).hex()

    def mark(self, key):
        """What tells this new row of the copy from others, for the record."""
        return self._mark(self.born[key]) if key in self.born else ""

    def _base_old(self, key, ours):
        return None if self.two_sided or ours is None else ours.copy()

    def states(self, keys):
        out = {}
        for key in keys:
            if not isinstance(key, str):
                out[key] = self._states_born(key)
                continue
            ours = self._ours(key)
            theirs, problems, moved = None, [], 0.0
            if key in self.claims:
                n = self.claims[key]
                if ours is None:                       # deleted here: was the copy's row changed? not known
                    copy_fid, row = self.row(n)
                    theirs, problems, moved, _lost = self._lift(key, None, row, None, copy_fid)
                else:
                    if n is None:
                        theirs = ours.copy()
                    else:
                        copy_fid, row = self.row(n)
                        image = self.image(key, row, ours)
                        theirs, problems, moved, _lost = self._lift(key, image, row, ours, copy_fid)
            base = self._base_old(key, ours)
            if ours is None and theirs is not None:
                base = State(None, {})                 # deleted here: asked about, never added back by itself
            who, when, hint = self._who(key) if self._who is not None else ("", "", "")
            out[key] = (base, ours, theirs, copies.plan.Info(
                label=copies.label_of(ours or theirs, self.names), fid=self.found.get(key), who=who, when=when,
                hint=hint if self.two_sided else "", found_by=self.found_by.get(key, ""), problems=tuple(problems),
                tie=self.ties.get(key, ""), moved=moved))
        return out


# ---- plan the return ------------------------------------------------------------------------------------------------
def _copy_system(copy_wkt, sent_wkt, box, main_box):
    """(how, pre-conversion or None): how the coordinates that came back stand to those that were sent.
    how: "same" | "projection" | "datum"."""
    from osgeo import osr

    from ...diwan.store import _degrees, _far, _usable

    csrs, ssrs = _osr(copy_wkt), _osr(sent_wkt)
    if box is not None and _usable(csrs) and csrs.IsGeographic() and not _degrees(box):
        csrs = None                                    # the label says degrees, the numbers do not
    if box is None:
        return "same", None
    if not _usable(csrs) or not _usable(ssrs):
        if main_box is not None and _far(main_box, box, ssrs):
            raise Refused("The copy does not say its coordinate system and its shapes are far from the layer. "
                          "Nothing was changed. Save the copy with its coordinate system and bring it back again.")
        return "same", None
    if _same_crs(csrs, ssrs):
        return "same", None
    if not _same_crs(csrs.CloneGeogCS(), ssrs.CloneGeogCS()):
        return "datum", None
    xf = osr.CoordinateTransformation(csrs, ssrs)

    def convert(pts):
        return [(x, y) for x, y, *_ in xf.TransformPoints([(x, y) for x, y in pts])]

    return "projection", convert


def plan_return(path, table, copy_path, spool_dir, feedback=None):
    """-> plan.Plan. Writes nothing to ``path``. Raises merge3.Refused for a file that is not opened."""
    from ...diwan.store import SIDE, UID_FIELD, Diwan

    intake.refuse_address(copy_path)
    repaired = repair(path, table)
    side = intake.read_json(copy_path + SIDE) if os.path.isfile(copy_path + SIDE) else {}
    with Diwan(path) as d:
        file_id = d.meta("file_id")
        if side.get("file_id") not in (None, file_id):
            raise Refused("This copy was exported from another file.")
        if side.get("table") not in (None, table):
            raise Refused("This copy was exported from the layer “{layer}”. Nothing was changed. Choose that layer "
                          "and bring it back again.", layer=str(side["table"])[:100])
        made = ticket.find(path, side.get("ticket"))
        info, n = None, None
        if made is not None:
            n, info = made.table(table)
            if info is None or made.meta.get("file_id") != file_id:
                made.shut()
                made = None
        main = reader = None
        try:
            main = apply.OgrTable(path, table)
            driver = made.meta["driver"] if made is not None else side.get("driver")
            if driver not in intake.DRIVERS:
                driver = None
            copy_table = info["copy_table"] if info else table
            most = info["count"] if info else max(len(side.get("uids") or []), _count(main))
            reader = intake.open_copy(copy_path, driver, [{"name": copy_table, "rows": most}])
            out = _plan(path, table, copy_path, spool_dir, feedback, d, main, reader, side, made, n, info,
                        copy_table, UID_FIELD)
        except BaseException:
            if made is not None:
                made.shut()
            if main is not None:
                main.close()
            raise
        finally:
            if reader is not None:
                reader.close()
    if repaired:
        out.notes.append(("The record of an earlier return could not be written then; it is written now.", {}))
    return out


def repair(path, table):
    """Finish the record and the ticket of returns into this table whose notes could not be written after the data
    (merge3.journal). -> True when something was repaired. Raises Refused while it cannot: without them the same
    features would be added again."""
    done = False
    for job in journal.waiting(path, "diwan", table):
        try:
            if not apply.committed(path, job["run_id"]):
                if time.time() - job["at"] > journal.ABANDONED:
                    journal.remove(path, job["run_id"])
                continue
            journal.finish(path, job)
            done = True
        except Exception:  # noqa: BLE001
            _log.exception("merge3: the notes of an earlier return could not be written")
            raise Refused("The record of an earlier return could not be written yet. Close other programs that use "
                          "the project folder, check the disk space and try again. Nothing was changed.") from None
    return done


def file_id_of(d):
    return d.meta("file_id")


def _count(main):
    return main.lyr.GetFeatureCount()


def _plan(path, table, copy_path, spool_dir, feedback, d, main, reader, side, made, n, info, copy_table, id_column):
    from .. import plan as planning
    from ..ticket import Entry

    driver = reader.driver
    schema = main.schema
    notes = []
    copy_fields = reader.fields(copy_table)
    cmap = info["cmap"] if info else _column_map(copy_fields, main.names, side.get("fields"), id_column)
    present = {f.name for f in copy_fields}
    extra = {e.lower() for e in (info["extra"] if info else ())} | {"gml_id", "ogr_fid", "ogc_fid", id_column.lower()}
    if driver == "CSV":
        extra.add("wkt")
    taken = main.names + ["fid", "geom", "geometry"]
    shift = None
    if info:
        shift = shift_of(made, n, info, cmap, copy_fields, main, d.ids(table), extra,
                         lambda name: not copies.column_refused(name, ["fid", "geom", "geometry"]))
        cmap, sent_names = shift.cmap, shift.sent + list(shift.added)
        notes += shift.notes
    cmap = {c: m for c, m in cmap.items() if c in present and m in main.names}
    if not info:
        sent_names = [m for m in main.names if m in cmap.values()]
        binary = {f.name for f in schema.fields if f.kind == model.BLOB}
        kinds = {f.name: f.kind for f in copy_fields}
        sent_names = [m for m in sent_names
                      if m not in binary or any(cmap[c] == m and kinds.get(c) == model.BLOB for c in cmap)]
    sent = [schema.field(m) for m in sent_names]
    for name in sent_names:
        if name not in cmap.values():
            notes.append(("The copy lost the column {column}.", {"column": name}))

    # columns only the copy has
    new_columns = []
    for f in copy_fields:
        low = f.name.lower()
        if f.name in cmap or low in extra:
            continue
        if low in copies.NOT_SENT_BY_US:
            notes.append(("The column {column} was added by the other program and is left out.", {"column": f.name}))
        elif not copies.column_refused(f.name, taken):
            new_columns.append(model.Field(f.name, f.kind))

    # the coordinate system
    shapes = schema.geom != model.NONE and reader.has_shapes(copy_table)
    pipeline = made.meta.get("pipeline", "") if made is not None else ""
    sent_wkt = info["sent_crs"] if info else schema.crs
    to_main = from_main = pre = None
    how = "same"
    geographic = False
    if shapes:
        main_srs = _osr(schema.crs)
        if pipeline:
            to_main, from_main = converter(schema.crs, pipeline, True), converter(schema.crs, pipeline, False)
        elif not info and driver == "KML" and main_srs is not None:
            sent_wkt = _wgs84()
            found = default_pipeline(schema.crs, *_centre(main))
            if not _same_crs(main_srs, _osr(sent_wkt)):
                to_main, from_main = converter(schema.crs, found, True), converter(schema.crs, found, False)
        box = _box_of(reader, copy_table)
        main_box = None
        if to_main is None:
            main_box = main.lyr.GetExtent(can_return_null=True) if main.lyr.GetFeatureCount() else None
        how, pre = _copy_system(reader.crs(copy_table), sent_wkt or schema.crs, box, main_box)
        ssrs = _osr(sent_wkt or schema.crs)
        geographic = ssrs is not None and bool(ssrs.IsGeographic())
    loose_tol = how == "projection" or (not info and to_main is not None)
    tol = model.Tol((5e-8 if geographic else 0.005) if loose_tol else (1e-9 if geographic else 1e-6))
    if how == "datum":
        notes.append(("The copy came back in another datum. Values are merged; shapes are not. Use Match Two Layers "
                      "for the shapes.", {}))

    seq = info.get("seq") if info else None
    mapping = _mapping(d, table)
    hash_names = info["names"] if info else main.names
    if made is not None:
        entries = made.entries(n, hash_names)
        mode = "ticket"
        image = functools.partial(made.image, n)
        exported = [u for u in entries if not u.startswith("~")]
    else:
        unchanged = bool(side.get("state")) and side["state"] == d.token(table)
        mode = "feature" if unchanged else "two-sided"
        uids = side.get("uids")
        exported = [str(u) for u in uids] if isinstance(uids, list) else list(mapping)
        image = None
    hashes = {}
    wanted = {mapping[u] for u in exported if u in mapping}
    for fid, state in main.rows():
        if fid in wanted:
            hashes[fid] = values.digest(state if shift is None else shift.orig(state), hash_names)
    if made is None:
        entries = {u: Entry(u, mapping.get(u), None, None, hashes.get(mapping.get(u)), False) for u in exported}
        if not side:
            notes.append(("This copy has no list of what was sent: nothing is deleted.", {}))

    def rows():
        for copy_fid, uid, state in reader.rows(copy_table, id_column):
            a = {cmap[k]: v for k, v in state.a.items() if k in cmap}
            a.update({f.name: state.a[f.name] for f in new_columns if f.name in state.a})
            if copy_fid in reader.bad:
                reader.bad[copy_fid] = [(cmap.get(c, c), why) for c, why in reader.bad[copy_fid]]
            g = state.g
            if g is not None and pre is not None:
                g = _move(g, pre)
            yield copy_fid, uid, State(g, a)

    has_id = any(f.name.lower() == id_column.lower() for f in copy_fields)
    spec = dict(
        schema=schema, sent=sent, names=main.names, tol=tol, to_main=to_main, mode=mode, main=main,
        found={u: mapping[u] for u in exported if u in mapping}, hashes=hashes, entries=entries, image=image,
        rows=rows(), bad=reader.bad, folder=spool_dir, new_columns=new_columns, shapes=shapes,
        other_datum=how == "datum", notes=notes, valid=valid_polygon,
        stable_copy=driver in ("GPKG", "SQLite", "OpenFileGDB"),
        partial=not has_id or driver in ("XLSX", "CSV") or (made is None and not side.get("uids")),
        label=(made.meta.get("to") or made.meta.get("copy")) if made is not None else os.path.basename(copy_path))
    if made is not None:
        spec.update(shift=shift, hash_names=hash_names, orig_sent=[m for m in info["sent"]],
                    refused=refused_values(made, n, shift))
        spec["orig_sent"] = [shift.renames.get(m, m) for m in sent_names if m not in shift.added]
        spec["base_of"] = _log_reader(path, table, seq, main, hash_names, shift)
        spec["who"] = _who_reader(path, table, seq=seq)
        source = copies.CopySource(**spec)
    else:
        copy_id = f"old:{file_id_of(d)}:{table}:{side.get('exported_at') or os.path.basename(copy_path)}"
        spec["taken"] = record.taken(path, copy_id)
        spec["who"] = _who_reader(path, table, since=side.get("exported_at"))
        source = OldSource(mode == "two-sided", from_main, driver == "ESRI Shapefile", **spec)
    try:
        out = planning.build(source, spool_dir, feedback)
    except BaseException:
        source.close()
        raise
    out.notes = source.notes
    out.road, out.target, out.table, out.undo_of = "diwan", path, table, ""
    out.ticket, out.table_n, out.ticket_id = made, n, made.id if made is not None else ""
    out.copy_path, out.driver = copy_path, driver
    out.copy_id = "" if made is not None else copy_id
    close = out.close

    def close_all():
        close()
        source.close()
        main.close()
        if made is not None:
            made.shut()

    out.close = close_all
    return out


def _wgs84():
    from osgeo import osr

    s = osr.SpatialReference()
    s.ImportFromEPSG(4326)
    return s.ExportToWkt(["FORMAT=WKT2_2019"])


def _centre(main):
    box = main.lyr.GetExtent(can_return_null=True) or (0, 0, 0, 0)
    return (box[0] + box[1]) / 2, (box[2] + box[3]) / 2


def _box_of(reader, table):
    """(minx, maxx, miny, maxy) of the copy's shapes, from the layer's header where there is one."""
    lyr = reader._layer(table)
    try:
        box = lyr.GetExtent(can_return_null=True)
    except RuntimeError:
        return None
    return box


# ---- apply ----------------------------------------------------------------------------------------------------------
def apply_return(path, table, plan, who, feedback=None, patch=None):
    """-> apply.Applied. Writes what the answers amount to, records the run and keeps in the ticket what the copy
    held. A plan made by record.undo_plan is written the same way. Meant for a background job. When the data is
    written and a note about it is not, ``warnings`` says so and the journal completes it at the next return."""
    patch = plan.patch() if patch is None else patch
    undo_of = getattr(plan, "undo_of", "")
    source = getattr(plan, "copy_path", "") or plan.label
    ticket_id = getattr(plan, "ticket_id", "") or getattr(plan, "copy_id", "")
    run = record.Run(who, source, ticket_id, "diwan", table,
                     fmt="undo" if undo_of else (getattr(plan, "driver", "") or "copy"), undo_of=undo_of)
    if undo_of:
        patch.fids = plan.restore_fids
    job = _job(path, table, plan, patch, run)
    writes = bool(patch.sets or patch.adds or patch.dels or patch.columns)

    def before_commit(born, uids):
        job["born"], job["uids"] = list(born.items()), list(uids.items())
        _marked(job, plan, uids)
        journal.write(path, job)

    try:
        applied = apply.apply_ogr(path, table, patch, run, feedback, run_id=job["run_id"],
                                  before_commit=before_commit)
    except BaseException:
        journal.remove(path, job["run_id"])
        raise
    try:
        job["rows"] = list(applied.stored.items())
        job["taken"] = [k for k, *_ in patch.sets + patch.dels] + list(applied.born)
        if undo_of:
            _back(job, plan, applied)
        job["stage"] = "saved"
        if writes:
            journal.write(path, job)
        else:
            _marked(job, plan, {})
        applied.run_id = journal.finish(path, job)
    except Exception as e:  # noqa: BLE001 - the data is written; what failed is the note about it
        _log.exception("merge3: the record of a return failed")
        applied.warnings.append(f"record: {e}")
    finally:
        # the window stays open: nothing of it holds the ticket, so "Forget" works
        made = getattr(plan, "ticket", None)
        if made is not None:
            made.shut()
    return applied


def column_records(plan, patch):
    """What the ticket keeps about the columns of this return: [(table n, name when made, copy column, name, how)]."""
    shift = getattr(plan.source, "shift", None)
    if shift is None:
        return []
    holds = waiting.holds_of(plan)
    taken = {c.name for c in patch.columns}
    out = [(plan.table_n, *r) for r in shift.records]
    for name in holds.columns:
        out.append((plan.table_n, name, name, name, columns.AFTER) if name in taken
                   else (plan.table_n, name, name, "", columns.REFUSED))
    return out


def held_columns(holds):
    """[(uid, its columns that wait for an answer)] as a journal keeps them."""
    return [(k, sorted(v)) for k, v in holds.keys.items() if isinstance(k, str) and v != waiting.ALL]


def _job(path, table, plan, patch, run):
    """The journal of one run, with what the ticket will be told. Read before anything is written."""
    made = getattr(plan, "ticket", None)
    seen, cols, hold, renames = [], [], [], {}
    if made is not None and not run.undo_of:
        born = {k: (None, None) for k, _s in patch.adds}
        after, main = {}, apply.OgrTable(path, table)
        try:
            from ...diwan.store import Diwan

            with Diwan(path) as d:
                by_uid = {u: f for f, u in d.ids(table).items()}
            wanted = plan.source.came_back_changed()
            now = main.get([by_uid[u] for u in wanted if u in by_uid])
            after = {u: now[by_uid[u]] for u in wanted if u in by_uid and by_uid[u] in now}
        finally:
            main.close()
        holds = waiting.holds_of(plan)
        seen = plan.source.seen(plan.table_n, born, after, holds)
        cols, hold, renames = column_records(plan, patch), held_columns(holds), dict(plan.source.shift.renames)
    return journal.new(run, record.Kept(plan), patch, made.id if made is not None else
                       (plan.ticket_id if run.undo_of else ""), getattr(plan, "table_n", None), seen, cols, hold,
                       renames)


def _marked(job, plan, uids):
    """What the record keeps about the new rows of a copy without a ticket."""
    mark = getattr(getattr(plan, "source", None), "mark", None)
    if mark is None or getattr(plan, "undo_of", ""):
        return
    job["meta"] = [(uid, {"cd": mark(k)}) for k, uid in uids.items() if mark(k)]


def _back(job, plan, applied):
    """Which items of the undone run are as they were before it."""
    written = {k for k, *_ in job["sets"] + job["dels"]} | set(applied.born)
    state = {}
    for k in plan.undo_items:
        state[k] = applied.stored.get(k) if k in written else plan.undo_now.get(k)
    back = record.undo_back(plan, state)
    job["back"] = back
    job["meta"] = [("#back", {"keys": back})]


__all__ = ["export", "plan_return", "apply_return", "OldSource"]
