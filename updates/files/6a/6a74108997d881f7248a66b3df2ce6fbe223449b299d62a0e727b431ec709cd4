"""Diwan: a GeoPackage that remembers (SPEC.md beside this file).

A library on its own - Python's sqlite3 and GDAL's osgeo only, no Qt, no Biruni - so any program can read and
write Diwan files. The feature tables themselves are written only through GDAL: a GeoPackage keeps its spatial
index up to date with triggers that call GDAL's own SQL functions, which a plain SQLite connection does not have.
The Diwan tables have no triggers and are written with sqlite3.
"""
import base64
import datetime as dt
import hashlib
import json
import os
import sqlite3
import struct
import uuid

EXT = "biruni_diwan"
VERSION = "0.1"
SIDE = ".diwan.json"          # the sidecar written beside an export
UID_FIELD = "diwan_uid"       # the field an export carries (fits a shapefile's 10 characters)

SCHEMA = """
CREATE TABLE IF NOT EXISTS diwan_meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS diwan_tables (table_name TEXT PRIMARY KEY, enabled_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS diwan_ids (
  table_name TEXT NOT NULL, fid INTEGER NOT NULL, uid TEXT NOT NULL,
  PRIMARY KEY (table_name, fid), UNIQUE (table_name, uid));
CREATE TABLE IF NOT EXISTS diwan_log (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, table_name TEXT NOT NULL, uid TEXT NOT NULL,
  op TEXT NOT NULL CHECK (op IN ('add', 'change', 'delete')), at TEXT NOT NULL, who TEXT, how TEXT,
  geom BLOB, attrs TEXT, state TEXT, prev INTEGER);
CREATE INDEX IF NOT EXISTS diwan_log_uid ON diwan_log (table_name, uid, seq);
CREATE VIEW IF NOT EXISTS diwan_history AS
  SELECT seq AS fid, table_name AS layer, uid, op AS change, at, who, how FROM diwan_log;
"""
HISTORY = "diwan_history"     # the one table other programs list: the history, readable everywhere


class DiwanError(Exception):
    """Something the user can act on (the message says what). ``text`` and ``values`` let a window translate it."""

    def __init__(self, text, **values):
        super().__init__(text.format(**values) if values else text)
        self.text, self.values = text, values


def now():
    """UTC with milliseconds, the form GeoPackage asks for (2026-11-03T10:42:07.123Z)."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# ---- the state of a row ---------------------------------------------------------------------------------
def wkb_of(blob):
    """The ISO WKB inside a GeoPackage geometry blob (b"" for none)."""
    if not blob:
        return b""
    blob = bytes(blob)
    if blob[:2] != b"GP":
        return blob                                   # already WKB
    flags = blob[3]
    env = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}.get((flags >> 1) & 7, 0)
    return blob[8 + env:]


def norm(v):
    """A value as it goes into the JSON of a state: integral floats as integers, blobs as base64."""
    if isinstance(v, (bytes, bytearray, memoryview)):
        return {"base64": base64.b64encode(bytes(v)).decode("ascii")}
    if isinstance(v, float) and v.is_integer() and abs(v) < 2 ** 53:
        return int(v)
    return v


def attrs_json(attrs):
    return json.dumps({k: norm(v) for k, v in attrs.items()}, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def _quoted(name):
    """A table or column name as SQL takes it: a double quote inside it is written twice."""
    return '"' + str(name).replace('"', '""') + '"'


def state_hash(geom, attrs):
    return hashlib.sha256(wkb_of(geom) + b"\x00" + attrs_json(attrs).encode("utf-8")).hexdigest()


# ---- comparing an edited copy with the table ---------------------------------------------------------------------
def _leaves(g, ring=False):
    """The vertex runs of a geometry: points, lines and the rings of polygons."""
    from osgeo import ogr

    if g.GetGeometryCount():
        area = ogr.GT_Flatten(g.GetGeometryType()) in (ogr.wkbPolygon, ogr.wkbCurvePolygon, ogr.wkbTriangle)
        for i in range(g.GetGeometryCount()):
            yield from _leaves(g.GetGeometryRef(i), area)
    else:
        yield ring, g


def _paths(g):
    """[(is a ring, kind, [(x, y, z, m)])]; a ring without its closing vertex."""
    from osgeo import ogr

    out = []
    for ring, leaf in _leaves(g):
        pts = [(leaf.GetX(i), leaf.GetY(i), leaf.GetZ(i), leaf.GetM(i)) for i in range(leaf.GetPointCount())]
        if ring and len(pts) > 1 and pts[0][:2] == pts[-1][:2]:
            pts.pop()
        kind = ogr.GT_Flatten(leaf.GetGeometryType())
        out.append((ring, ogr.wkbLineString if ring and kind == ogr.wkbLinearRing else kind, pts))
    return out


def _same_path(a, b, close):
    ring, kind, pa = a
    n = len(pa)
    if ring != b[0] or kind != b[1] or n != len(b[2]):
        return False
    pb = b[2]
    if not ring:
        return all(map(close, pa, pb))
    # a ring may start anywhere and run either way (a shapefile writes rings its own way)
    for start in range(n):
        if close(pa[0], pb[start]):
            for step in (1, -1):
                if all(close(pa[k], pb[(start + step * k) % n]) for k in range(1, n)):
                    return True
    return n == 0


def _same_geometry(a, b, tol, table_z, table_m):
    """True when the OGR geometry ``b`` of the copy is ``a`` of the table, vertex by vertex within ``tol`` on X, Y,
    Z and M. A height or measure the copy does not carry is not a change (some formats have none)."""
    if a.ExportToIsoWkb() == b.ExportToIsoWkb():
        return True
    if a.HasCurveGeometry() and not b.HasCurveGeometry():
        a = a.GetLinearGeometry()   # the format of the copy has no arcs
    z = b.Is3D() and (a.Is3D() or table_z)
    m = b.IsMeasured() and (a.IsMeasured() or table_m)

    def close(p, q):
        return (abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol and (not z or abs(p[2] - q[2]) <= tol)
                and (not m or abs(p[3] - q[3]) <= tol))

    pa, pb = _paths(a), _paths(b)
    if len(pa) != len(pb):
        return False
    left = list(range(len(pb)))
    for i, path in enumerate(pa):
        hit = i if i in left and _same_path(path, pb[i], close) else \
            next((j for j in left if _same_path(path, pb[j], close)), None)   # parts in another order
        if hit is None:
            return False
        left.remove(hit)
    return True


def _keep_heights(old, new):
    """A copy without heights or measures keeps the old ones at the vertices that did not move."""
    z, m = old.Is3D() and not new.Is3D(), old.IsMeasured() and not new.IsMeasured()
    if not (z or m):
        return new
    had = {(round(x, 3), round(y, 3)): (h, v) for _r, _k, pts in _paths(old) for x, y, h, v in pts}
    if z:
        new.Set3D(True)
    if m:
        new.SetMeasured(True)
    for _ring, leaf in _leaves(new):
        for i in range(leaf.GetPointCount()):
            x, y = leaf.GetX(i), leaf.GetY(i)
            h, v = had.get((round(x, 3), round(y, 3)), (0.0, 0.0))
            h, v = h if z else leaf.GetZ(i), v if m else leaf.GetM(i)
            if new.Is3D() and new.IsMeasured():
                leaf.SetPointZM(i, x, y, h, v)
            elif new.IsMeasured():
                leaf.SetPointM(i, x, y, v)
            else:
                leaf.SetPoint(i, x, y, h)
    return new


def _value(feat, i):
    """A field of an OGR feature as plain Python (None, bytes for binary)."""
    from osgeo import ogr

    if not feat.IsFieldSetAndNotNull(i):
        return None
    if feat.GetFieldDefnRef(i).GetType() == ogr.OFTBinary:
        return bytes(feat.GetFieldAsBinary(i))
    return feat.GetField(i)


def _shp_name(name, taken):
    """A shapefile keeps 10 bytes of a name. Cut between letters (GDAL may cut an Arabic one in half) and keep
    the names apart."""
    base = name.encode("utf-8")[:10].decode("utf-8", "ignore")
    out, i = base, 1
    while out.lower() in taken:
        out = base.encode("utf-8")[:10 - len(f"_{i}")].decode("utf-8", "ignore") + f"_{i}"
        i += 1
    taken.add(out.lower())
    return out


def _set_value(feat, i, v):
    if v is None:
        feat.SetFieldNull(i)
    elif isinstance(v, bytes):
        feat.SetFieldBinaryFromHexString(i, v.hex())
    else:
        feat.SetField(i, v)


_SKIP = object()   # the copy cannot say what this column holds: the table's value stays


def _as_column(v, src_type, scratch, i):
    """The copy's value ``v`` in the type of column ``i`` of the table."""
    from osgeo import ogr

    kind = scratch.GetFieldDefnRef(i).GetType()
    if kind == ogr.OFTBinary:   # an empty one is a format (or an old export) that did not carry it
        return v if v is not None and src_type == ogr.OFTBinary else _SKIP
    if v is None:
        return None
    if kind in (ogr.OFTInteger, ogr.OFTInteger64, ogr.OFTReal) and isinstance(v, str):
        if not v.strip():
            return None
        try:
            float(v)
        except ValueError:
            return _SKIP
        v = v.strip()
    try:
        scratch.SetField(i, v)
        out = _value(scratch, i)
    except (RuntimeError, TypeError, ValueError):
        return _SKIP
    scratch.UnsetField(i)
    return _SKIP if out is None and v != "" else out


def _same_value(old, new, shapefile):
    if old is None or old == "":
        return new is None or new == ""
    if isinstance(old, (int, float)) and isinstance(new, (int, float)):
        return abs(old - new) <= 1e-9 * max(1.0, abs(old))
    if shapefile and isinstance(old, str) and isinstance(new, str):   # it trims spaces and cuts at 254 bytes
        return old.rstrip() == new.rstrip() or (len(new.encode("utf-8")) >= 253 and old.startswith(new))
    return old == new


def _usable(srs):
    return srs is not None and not srs.IsLocal() and "undefined" not in (srs.GetName() or "").lower()


def _degrees(box):
    return box[0] >= -360 and box[1] <= 360 and box[2] >= -90.001 and box[3] <= 90.001


def _far(table_box, copy_box, table_srs):
    """Two extents (minx, maxx, miny, maxy) that cannot be the same place in the same system."""
    geographic = _usable(table_srs) and table_srs.IsGeographic()
    if geographic and not _degrees(copy_box):
        return True
    if _usable(table_srs) and not geographic and _degrees(copy_box) and not _degrees(table_box):
        return True
    gap = max(table_box[0] - copy_box[1], copy_box[0] - table_box[1],
              table_box[2] - copy_box[3], copy_box[2] - table_box[3], 0)
    span = max(table_box[1] - table_box[0], table_box[3] - table_box[2], copy_box[1] - copy_box[0],
               copy_box[3] - copy_box[2], 0.01 if geographic else 1000.0)
    return gap > 10 * span


class Plan:
    """What bringing a copy back would write (nothing is written yet)."""

    def __init__(self, table, fmt, token):
        self.table, self.fmt, self.token = table, fmt, token
        self.sets, self.adds, self.dels = [], [], []   # (fid, geometry, {column: value}), (geometry, values), fid
        self.same = 0
        self.partial = False        # the copy looks like a part of the data: deletions are off unless chosen
        self.main_changed = False   # the file changed since this copy was made

    @property
    def counts(self):
        return {"add": len(self.adds), "change": len(self.sets), "delete": len(self.dels), "moved": 0,
                "same": self.same}


# ---- the file ---------------------------------------------------------------------------------------------
DRIVERS = {".shp": "ESRI Shapefile", ".geojson": "GeoJSON", ".json": "GeoJSON", ".gpkg": "GPKG",
           ".kml": "KML", ".csv": "CSV", ".gml": "GML", ".fgb": "FlatGeobuf",
           ".gdb": "OpenFileGDB", ".tab": "MapInfo File", ".sqlite": "SQLite"}


class Diwan:
    """A GeoPackage opened as a Diwan (``enable`` turns an ordinary GeoPackage into one)."""

    def __init__(self, path):
        if not os.path.exists(path):
            raise DiwanError(f"No such file: {path}")
        self.path = path
        self.con = sqlite3.connect(path, timeout=30)

    def close(self):
        self.con.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    # -- what the file holds --
    @staticmethod
    def is_diwan(path):
        try:
            con = sqlite3.connect(path, timeout=5)
            try:
                return con.execute("SELECT value FROM diwan_meta WHERE key='format'").fetchone() == ("diwan",)
            finally:
                con.close()
        except sqlite3.Error:
            return False

    def meta(self, key):
        r = self.con.execute("SELECT value FROM diwan_meta WHERE key=?", (key,)).fetchone()
        return r[0] if r else None

    def tables(self):
        try:
            return [r[0] for r in self.con.execute("SELECT table_name FROM diwan_tables ORDER BY table_name")]
        except sqlite3.Error:
            return []

    def layer_tables(self):
        """The feature and attribute tables of the GeoPackage (not the history view)."""
        return [r[0] for r in self.con.execute(
            "SELECT table_name FROM gpkg_contents WHERE data_type IN ('features', 'attributes') AND table_name != ? "
            "ORDER BY table_name", (HISTORY,))]

    def _columns(self, table):
        info = self.con.execute(f"PRAGMA table_info({_quoted(table)})").fetchall()
        if not info:
            raise DiwanError(f"No table {table} in the file.")
        pk = next((r[1] for r in info if r[5] == 1), None)
        g = self.con.execute("SELECT column_name FROM gpkg_geometry_columns WHERE table_name=?", (table,)).fetchone()
        geom = g[0] if g else None
        attrs = [r[1] for r in info if r[1] not in (pk, geom)]
        return pk, geom, attrs

    def rows(self, table, fids=None):
        """(fid, geometry blob, {column: value}) of the table's rows (only ``fids`` when given)."""
        pk, geom, attrs = self._columns(table)
        cols = ", ".join(_quoted(c) for c in [pk] + ([geom] if geom else []) + attrs)
        sql = f"SELECT {cols} FROM {_quoted(table)}"
        if fids is not None:
            fids = list(fids)
            out = []
            for i in range(0, len(fids), 500):
                part = fids[i:i + 500]
                out += self.con.execute(sql + f' WHERE {_quoted(pk)} IN ({",".join("?" * len(part))})',
                                        part).fetchall()
            found = out
        else:
            found = self.con.execute(sql)
        n = 2 if geom else 1
        for r in found:
            yield r[0], (r[1] if geom else None), dict(zip(attrs, r[n:]))

    # -- turning it on --
    def enable(self, tables=None, who=""):
        """Make the file a Diwan and give every row of ``tables`` (default: every layer) its identity and first
        version. -> number of features registered."""
        tables = tables or self.layer_tables()
        n = 0
        with self.con:
            self.con.executescript(SCHEMA)
            for k, v in (("format", "diwan"), ("version", VERSION), ("file_id", str(uuid.uuid4())), ("created", now())):
                self.con.execute("INSERT OR IGNORE INTO diwan_meta VALUES (?, ?)", (k, v))
            # the history view is the only Diwan table registered: other programs list it (read-only) and, once
            # an attributes table is registered, GDAL stops listing the unregistered ones as layers. The extension
            # is NOT put in gpkg_extensions: there, an extension a program does not know makes it warn that
            # editing the layer is unsafe - and every program may edit a Diwan file.
            self.con.execute("INSERT OR IGNORE INTO gpkg_contents (table_name, data_type, identifier, description, "
                             "last_change) VALUES (?, 'attributes', 'Diwan history', ?, ?)",
                             (HISTORY, "Every version of every feature: when, who and how (Diwan)", now()))
            for t in tables:
                if self.con.execute("SELECT 1 FROM diwan_tables WHERE table_name=?", (t,)).fetchone():
                    continue
                self._columns(t)
                self.con.execute("INSERT INTO diwan_tables VALUES (?, ?)", (t, now()))
                at = now()
                for fid, g, a in self.rows(t):
                    uid = str(uuid.uuid4())
                    self.con.execute("INSERT INTO diwan_ids VALUES (?, ?, ?)", (t, fid, uid))
                    self._log(t, uid, "add", at, who, "initial", g, a, None)
                    n += 1
        return n

    # -- the log --
    def _log(self, table, uid, op, at, who, how, geom, attrs, prev):
        if op == "delete":
            vals = (table, uid, op, at, who, how, None, None, None, prev)
        else:
            vals = (table, uid, op, at, who, how, geom, attrs_json(attrs), state_hash(geom, attrs), prev)
        cur = self.con.execute("INSERT INTO diwan_log (table_name, uid, op, at, who, how, geom, attrs, state, prev) "
                               "VALUES (?,?,?,?,?,?,?,?,?,?)", vals)
        return cur.lastrowid

    def current(self, table):
        """{uid: (seq, op, state)} - the last version of every uid of the table (deleted ones too)."""
        return {r[0]: (r[1], r[2], r[3]) for r in self.con.execute(
            "SELECT uid, seq, op, state FROM diwan_log WHERE seq IN "
            "(SELECT MAX(seq) FROM diwan_log WHERE table_name=? GROUP BY uid)", (table,))}

    def ids(self, table):
        return {r[0]: r[1] for r in self.con.execute("SELECT fid, uid FROM diwan_ids WHERE table_name=?", (table,))}

    def uid_of(self, table, fid):
        r = self.con.execute("SELECT uid FROM diwan_ids WHERE table_name=? AND fid=?", (table, fid)).fetchone()
        return r[0] if r else None

    def fid_of(self, table, uid):
        r = self.con.execute("SELECT fid FROM diwan_ids WHERE table_name=? AND uid=?", (table, uid)).fetchone()
        return r[0] if r else None

    def history(self, table, uid):
        """The versions of a feature, oldest first: [{seq, op, at, who, how, geom, attrs, state}]."""
        out = []
        for r in self.con.execute("SELECT seq, op, at, who, how, geom, attrs, state FROM diwan_log "
                                  "WHERE table_name=? AND uid=? ORDER BY seq", (table, uid)):
            out.append({"seq": r[0], "op": r[1], "at": r[2], "who": r[3] or "", "how": r[4] or "", "geom": r[5],
                        "attrs": json.loads(r[6]) if r[6] else None, "state": r[7]})
        return out

    def version(self, seq):
        r = self.con.execute("SELECT table_name, uid, op, at, who, how, geom, attrs FROM diwan_log WHERE seq=?",
                             (seq,)).fetchone()
        if r is None:
            return None
        return {"table": r[0], "uid": r[1], "op": r[2], "at": r[3], "who": r[4] or "", "how": r[5] or "",
                "geom": r[6], "attrs": json.loads(r[7]) if r[7] else None}

    def state_at(self, table, when):
        """{uid: {"geom", "attrs", "at"}} of the features that existed at ``when`` (ISO time), as they were."""
        out = {}
        for r in self.con.execute(
                "SELECT uid, op, geom, attrs, at FROM diwan_log WHERE seq IN (SELECT MAX(seq) FROM diwan_log "
                "WHERE table_name=? AND at<=? GROUP BY uid)", (table, when)):
            if r[1] != "delete":
                out[r[0]] = {"geom": r[2], "attrs": json.loads(r[3]) if r[3] else {}, "at": r[4]}
        return out

    def deleted_features(self, table):
        """Features of ``table`` whose latest logged state is a deletion, newest deletion first.

        Returns [{uid, deleted_seq, deleted_at, deleted_who, deleted_how, last_seq, geom, attrs, summary}].
        """
        rows = self.con.execute(
            "SELECT uid, seq, at, who, how FROM diwan_log WHERE op='delete' AND seq IN "
            "(SELECT MAX(seq) FROM diwan_log WHERE table_name=? GROUP BY uid) ORDER BY seq DESC", (table,)).fetchall()
        out = []
        for uid, del_seq, del_at, del_who, del_how in rows:
            prev = self.con.execute(
                "SELECT seq, geom, attrs FROM diwan_log WHERE table_name=? AND uid=? AND seq<? AND op!='delete' "
                "ORDER BY seq DESC LIMIT 1", (table, uid, del_seq)).fetchone()
            if prev is None:
                continue
            attrs = json.loads(prev[2]) if prev[2] else {}
            parts = []
            for k, v in attrs.items():
                if v not in (None, "") and not isinstance(v, dict):
                    parts.append(f"{k}={v}")
                    if len(parts) >= 3:
                        break
            out.append({
                "uid": uid,
                "deleted_seq": del_seq,
                "deleted_at": del_at,
                "deleted_who": del_who or "",
                "deleted_how": del_how or "",
                "last_seq": prev[0],
                "geom": prev[1],
                "attrs": attrs,
                "summary": " · ".join(parts),
            })
        return out

    def changes(self, table=None, since=None, limit=200):
        """The last versions logged, newest first (for a "what happened" list)."""
        sql = "SELECT seq, table_name, uid, op, at, who, how FROM diwan_log WHERE how != 'initial'"
        args = []
        if table:
            sql += " AND table_name=?"
            args.append(table)
        if since:
            sql += " AND at>=?"
            args.append(since)
        sql += " ORDER BY seq DESC LIMIT ?"
        args.append(limit)
        return [dict(zip(("seq", "table", "uid", "op", "at", "who", "how"), r)) for r in self.con.execute(sql, args)]

    # -- reconciling: what changed since the log was last written --
    def reconcile(self, table=None, who="", how="external", fids=None):
        """Log the differences between the tables and their last versions (SPEC.md, Reconciling). With ``fids``
        only those rows are looked at (after a save that changed them). -> {"add", "change", "delete", "moved"}."""
        totals = {"add": 0, "change": 0, "delete": 0, "moved": 0}
        for t in ([table] if table else self.tables()):
            with self.con:
                for k, v in self._reconcile(t, who, how, fids).items():
                    totals[k] += v
        return totals

    def _reconcile(self, t, who, how, fids):
        at = now()
        ids = self.ids(t)                       # fid -> uid
        cur = self.current(t)                   # uid -> (seq, op, state)
        counts = {"add": 0, "change": 0, "delete": 0, "moved": 0}
        seen_fids, new_rows = set(), []
        for fid, g, a in self.rows(t, fids):
            seen_fids.add(fid)
            uid = ids.get(fid)
            if uid is None:
                new_rows.append((fid, g, a))
                continue
            seq, op, state = cur.get(uid, (None, "delete", None))
            if op == "delete" or state != state_hash(g, a):
                self._log(t, uid, "change" if op != "delete" else "add", at, who, how, g, a, seq)
                counts["change"] += 1
        if fids is None:
            gone = [fid for fid in ids if fid not in seen_fids]
        else:
            gone = [fid for fid in fids if fid not in seen_fids and fid in ids]
        lost = {}                               # state -> [uid] of rows that vanished (maybe renumbered)
        for fid in gone:
            uid = ids[fid]
            seq, op, state = cur.get(uid, (None, "delete", None))
            if op != "delete":
                lost.setdefault(state, []).append((fid, uid, seq))
        for fid, g, a in new_rows:
            st = state_hash(g, a)
            if lost.get(st):
                old_fid, uid, _seq = lost[st].pop(0)
                self.con.execute("DELETE FROM diwan_ids WHERE table_name=? AND fid=?", (t, old_fid))
                self.con.execute("DELETE FROM diwan_ids WHERE table_name=? AND fid=?", (t, fid))
                self.con.execute("INSERT INTO diwan_ids VALUES (?, ?, ?)", (t, fid, uid))
                counts["moved"] += 1
                continue
            uid = str(uuid.uuid4())
            self.con.execute("DELETE FROM diwan_ids WHERE table_name=? AND fid=?", (t, fid))
            self.con.execute("INSERT INTO diwan_ids VALUES (?, ?, ?)", (t, fid, uid))
            self._log(t, uid, "add", at, who, how, g, a, None)
            counts["add"] += 1
        for items in lost.values():
            for fid, uid, seq in items:
                self.con.execute("DELETE FROM diwan_ids WHERE table_name=? AND fid=?", (t, fid))
                self._log(t, uid, "delete", at, who, how, None, None, seq)
                counts["delete"] += 1
        return counts

    # -- writing rows (through GDAL) --
    def _ogr(self):
        from osgeo import gdal

        gdal.UseExceptions()
        ds = gdal.OpenEx(self.path, gdal.OF_VECTOR | gdal.OF_UPDATE)
        if ds is None:
            raise DiwanError(f"Cannot open {self.path} for writing.")
        return ds

    @staticmethod
    def _fill(feat, defn, geom_wkb, attrs):
        from osgeo import ogr

        if defn.GetGeomFieldCount():
            feat.SetGeometry(ogr.CreateGeometryFromWkb(bytes(geom_wkb)) if geom_wkb else None)
        for name, v in attrs.items():
            i = defn.GetFieldIndex(name)
            if i < 0:
                continue
            if v is None:
                feat.SetFieldNull(i)
            elif isinstance(v, dict) and "base64" in v:
                feat.SetFieldBinaryFromHexString(i, base64.b64decode(v["base64"]).hex())
            else:
                feat.SetField(i, v)

    def restore(self, seq, who=""):
        """Put a feature back as it was in version ``seq`` (logged how='restore'). -> its fid."""
        v = self.version(seq)
        if v is None or v["op"] == "delete":
            raise DiwanError("That version is a deletion: there is nothing to put back.")
        t, uid = v["table"], v["uid"]
        ds = self._ogr()
        lyr = ds.GetLayerByName(t)
        defn = lyr.GetLayerDefn()
        fid = self.fid_of(t, uid)
        from osgeo import ogr

        feat = lyr.GetFeature(fid) if fid is not None else None
        if feat is None:
            feat = ogr.Feature(defn)
            self._fill(feat, defn, wkb_of(v["geom"]), v["attrs"])
            lyr.CreateFeature(feat)
            fid = feat.GetFID()
        else:
            self._fill(feat, defn, wkb_of(v["geom"]), v["attrs"])
            lyr.SetFeature(feat)
        ds = None   # noqa: F841 - written and closed
        with self.con:
            self.con.execute("DELETE FROM diwan_ids WHERE table_name=? AND (fid=? OR uid=?)", (t, fid, uid))
            self.con.execute("INSERT INTO diwan_ids VALUES (?, ?, ?)", (t, fid, uid))
        self.reconcile(t, who, "restore", fids=[fid])
        return fid

    # -- converting --
    @staticmethod
    def no_room(layer, out_path):
        """The columns of files and pictures (Binary) of a vector layer that the format of ``out_path`` refuses: these
        two formats fail on them, the text formats write them as text."""
        from qgis.PyQt.QtCore import QMetaType

        if os.path.splitext(out_path)[1].lower() not in (".shp", ".tab"):
            return []
        return [f.name() for f in layer.fields() if f.type() == QMetaType.Type.QByteArray]

    def export(self, table, out_path, driver=None, leave_out=(), feedback=None):
        """Write ``table`` to any vector format GDAL writes (by ``driver`` or the file extension), each feature
        with its uid in a ``diwan_uid`` field, plus the sidecar out_path + '.diwan.json'. ``leave_out``: columns that
        are not written (bringing the copy back leaves them as they are). -> features written.
        ``feedback``: cancelling it raises and leaves no half file (an older file of that name stays)."""
        from osgeo import gdal, ogr

        gdal.UseExceptions()
        src = gdal.OpenEx(self.path, gdal.OF_VECTOR)
        slyr = src.GetLayerByName(table)
        if slyr is None:
            raise DiwanError(f"No layer {table}.")
        if driver is None:
            ext = os.path.splitext(out_path)[1].lower()
            driver = DRIVERS.get(ext)
            if driver is None:
                raise DiwanError(f"Unknown format for {out_path}.")
        from ..safe_write import refuse_same, safe_output

        refuse_same([out_path], [self.path])
        with safe_output(out_path) as out:      # a failed export leaves the old file, and no half file
            fields, uids = self._write_copy(table, slyr, driver, out.tmp, leave_out, feedback)
        with open(out_path + SIDE, "w", encoding="utf-8") as fh:
            json.dump({"diwan": VERSION, "file_id": self.meta("file_id"), "table": table, "exported_at": now(),
                       "driver": driver, "uids": uids, "state": self.token(table), "fields": fields},
                      fh, ensure_ascii=False)
        return len(uids)

    def _write_copy(self, table, slyr, driver, path, leave_out, feedback=None):
        """-> ({name in the copy: column of the table}, the identities written)."""
        from osgeo import ogr

        dst = ogr.GetDriverByName(driver).CreateDataSource(path)
        sdefn = slyr.GetLayerDefn()
        options = []
        if driver == "ESRI Shapefile":
            options = ["ENCODING=UTF-8"]           # without it an Arabic field name cannot be made at all
        elif driver == "CSV" and slyr.GetGeomType() != ogr.wkbNone:
            options = ["GEOMETRY=AS_WKT"]           # as text in a WKT column, no side files
        dlyr = dst.CreateLayer(table, slyr.GetSpatialRef(), slyr.GetGeomType(), options=options)
        kept = []      # (column in the table, its name)
        leave_out = {n.lower() for n in leave_out}
        taken = {UID_FIELD.lower()}
        for i in range(sdefn.GetFieldCount()):
            name = sdefn.GetFieldDefn(i).GetName()
            if name.lower() in leave_out:
                continue
            defn = sdefn.GetFieldDefn(i)
            if driver == "ESRI Shapefile":
                defn = ogr.FieldDefn(_shp_name(name, taken), defn.GetType())
                src_defn = sdefn.GetFieldDefn(i)
                defn.SetSubType(src_defn.GetSubType())
                defn.SetWidth(src_defn.GetWidth())
                defn.SetPrecision(src_defn.GetPrecision())
            dlyr.CreateField(defn)
            kept.append((i, name))
        dlyr.CreateField(ogr.FieldDefn(UID_FIELD, ogr.OFTString))
        ddefn = dlyr.GetLayerDefn()
        uid_idx = ddefn.GetFieldIndex(UID_FIELD)
        ids = self.ids(table)
        uids = []
        # by position: a format may shorten or rename a column, and two shortened Arabic names look nothing alike
        names = {ddefn.GetFieldDefn(j).GetName(): n for j, (_i, n) in enumerate(kept)} \
            if driver == "ESRI Shapefile" else {}
        # a database writes each feature in a transaction of its own unless one is open: 100,000 took minutes
        one = driver in ("GPKG", "SQLite")
        if one:
            dst.StartTransaction()   # of the dataset: a layer of these two formats has no transaction of its own
        try:
            self._write_rows(slyr, dlyr, ddefn, driver, kept, uid_idx, ids, uids, feedback)
            if one:
                dst.CommitTransaction()
        except BaseException:
            if one:
                dst.RollbackTransaction()
            # the file is thrown away: closing it after a rollback complains of the table that is gone
            from osgeo import gdal

            with gdal.ExceptionMgr(useExceptions=False), gdal.quiet_errors():
                dlyr = dst = None
            raise
        dlyr = dst = None   # noqa: F841 - written and closed
        return names, uids

    @staticmethod
    def _write_rows(slyr, dlyr, ddefn, driver, kept, uid_idx, ids, uids, feedback):
        from osgeo import ogr

        for n, f in enumerate(slyr):
            if feedback is not None and not n % 1000 and feedback.isCanceled():
                raise DiwanError("Cancelled. Nothing was changed.")
            out = ogr.Feature(ddefn)
            g = f.GetGeometryRef()
            if g is not None:
                out.SetGeometry(g.Clone())
            for k, (i, n) in enumerate(kept):
                j = k if driver == "ESRI Shapefile" else ddefn.GetFieldIndex(n)
                if j >= 0 and not f.IsFieldNull(i):
                    _set_value(out, j, _value(f, i))
            uid = ids.get(f.GetFID())
            if uid and uid_idx >= 0:
                out.SetField(uid_idx, uid)
                uids.append(uid)
            dlyr.CreateFeature(out)

    def token(self, table):
        """A fingerprint of the rows of ``table`` as they are now."""
        h = hashlib.sha256()
        for fid, g, a in sorted(self.rows(table), key=lambda r: r[0]):
            h.update(f"{fid}:{state_hash(g, a)};".encode("ascii"))
        return h.hexdigest()

    def _main_changed(self, table, side):
        if side.get("state"):
            return side["state"] != self.token(table)
        if not side.get("exported_at"):
            return False
        # a copy made by an older version: the log since then, and rows the log does not know
        if self.con.execute("SELECT 1 FROM diwan_log WHERE table_name=? AND at>? LIMIT 1",
                            (table, side["exported_at"])).fetchone():
            return True
        ids, cur, n = self.ids(table), self.current(table), 0
        for fid, g, a in self.rows(table):
            n += 1
            if cur.get(ids.get(fid), (None, None, None))[2] != state_hash(g, a):
                return True
        return n != len(ids)

    def bring_back(self, table, copy_path, who="", layer_name=None, delete=None):
        """Apply an edited copy made with ``export`` (SPEC.md, Converting and bringing back). ``delete``: remove the
        features the copy no longer has (None: yes, unless the copy looks like a part of the data).
        -> {"add", "change", "delete", "moved", "same"} and "backup" when the file was written."""
        return self.apply_bring_back(self.plan_bring_back(table, copy_path, layer_name), who, delete)

    def plan_bring_back(self, table, copy_path, layer_name=None):
        """Read the copy and say what it would change, writing nothing. -> Plan."""
        from osgeo import gdal, ogr, osr

        gdal.UseExceptions()
        side = {}
        if os.path.exists(copy_path + SIDE):
            with open(copy_path + SIDE, encoding="utf-8") as fh:
                side = json.load(fh)
            if side.get("file_id") not in (None, self.meta("file_id")):
                raise DiwanError("This copy was exported from another file.")
            if side.get("table") not in (None, table):
                raise DiwanError("This copy was exported from the layer “{layer}”. Nothing was changed. Choose "
                                 "that layer and bring it back again.", layer=side["table"])
        exported = set(side.get("uids") or [])
        fmt = side.get("driver") or os.path.splitext(copy_path)[1].lstrip(".")
        shapefile = fmt == "ESRI Shapefile" or copy_path.lower().endswith(".shp")
        plan = Plan(table, fmt, self.token(table))
        plan.main_changed = self._main_changed(table, side)

        cp = gdal.OpenEx(copy_path, gdal.OF_VECTOR)
        clyr = (cp.GetLayerByName(layer_name) if layer_name else cp.GetLayerByName(table)) or cp.GetLayer(0)
        cdefn = clyr.GetLayerDefn()
        src = gdal.OpenEx(self.path, gdal.OF_VECTOR)
        tlyr = src.GetLayerByName(table)
        tdefn = tlyr.GetLayerDefn()
        columns = [tdefn.GetFieldDefn(i).GetName() for i in range(tdefn.GetFieldCount())]
        # copy field -> table column: same name, else a shapefile's shortened name
        cmap, taken = {}, set()
        for i in range(cdefn.GetFieldCount()):
            n = cdefn.GetFieldDefn(i).GetName()
            if n == UID_FIELD:
                continue
            n = (side.get("fields") or {}).get(n, n)      # the name the export gave it
            col = next((k for k, c in enumerate(columns) if c == n and k not in taken), None)
            if col is None:
                col = next((k for k, c in enumerate(columns) if c[:10].lower() == n.lower() and k not in taken), None)
            if col is not None:
                cmap[i] = col
                taken.add(col)
        uid_idx = cdefn.GetFieldIndex(UID_FIELD)

        has_geom = bool(cdefn.GetGeomFieldCount() and tdefn.GetGeomFieldCount())
        scratch = ogr.Feature(tdefn)
        rows, box = [], None                      # rows: (uid, geometry or None, {column index: value})
        for f in clyr:
            g = f.GetGeometryRef() if has_geom else None
            g = g.Clone() if g is not None and not g.IsEmpty() else None
            if g is not None:
                x0, x1, y0, y1 = g.GetEnvelope()
                box = (x0, x1, y0, y1) if box is None else (min(box[0], x0), max(box[1], x1),
                                                            min(box[2], y0), max(box[3], y1))
            vals = {}
            for i, col in cmap.items():
                v = _as_column(_value(f, i), cdefn.GetFieldDefn(i).GetType(), scratch, col)
                if v is not _SKIP:
                    vals[col] = v
            uid = f.GetField(uid_idx) if uid_idx >= 0 and f.IsFieldSetAndNotNull(uid_idx) else None
            rows.append((str(uid) if uid else None, g, vals))

        # the coordinate system of the copy -> that of the table
        tsrs = tlyr.GetSpatialRef() if has_geom else None
        csrs = clyr.GetSpatialRef() if has_geom else None
        if box is not None and _usable(csrs) and csrs.IsGeographic() and not _degrees(box):
            csrs = None                           # the label says degrees, the numbers do not
        moved_system = False
        if box is not None and _usable(csrs) and _usable(tsrs):
            for s in (csrs, tsrs):
                s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            if not csrs.IsSame(tsrs, ["IGNORE_DATA_AXIS_TO_SRS_AXIS_MAPPING=YES"]):
                xf = osr.CoordinateTransformation(csrs, tsrs)
                try:
                    for _uid, g, _v in rows:
                        if g is not None:
                            g.Transform(xf)
                except RuntimeError:
                    raise DiwanError("The shapes of the copy cannot be converted to the coordinate system of the "
                                     "layer. Nothing was changed.") from None
                moved_system = True
        elif box is not None and tlyr.GetFeatureCount():
            table_box = tlyr.GetExtent(can_return_null=True)
            if table_box is not None and _far(table_box, box, tsrs):
                raise DiwanError("The copy does not say its coordinate system and its shapes are far from the "
                                 "layer. Nothing was changed. Save the copy with its coordinate system and bring it "
                                 "back again.")
        geographic = _usable(tsrs) and tsrs.IsGeographic()
        if moved_system:   # a conversion there and back is not exact to the last digit
            tol = 5e-8 if geographic else 0.005
        else:
            tol = 1e-9 if geographic else 1e-6
        gtype = tdefn.GetGeomFieldDefn(0).GetType() if tdefn.GetGeomFieldCount() else ogr.wkbNone
        table_z = gtype == ogr.wkbUnknown or bool(ogr.GT_HasZ(gtype))
        table_m = gtype == ogr.wkbUnknown or bool(ogr.GT_HasM(gtype))

        old = {}                                  # fid -> (geometry, [values by column])
        for f in tlyr:
            g = f.GetGeometryRef()
            old[f.GetFID()] = (g.Clone() if g is not None and not g.IsEmpty() else None,
                               [_value(f, k) for k in range(len(columns))])

        def changes(row, fid):
            _uid, g, vals = row
            had, values = old[fid]
            geom = g is not None and (had is None or not _same_geometry(had, g, tol, table_z, table_m))
            attrs = {k: v for k, v in vals.items() if not _same_value(values[k], v, shapefile)}
            return geom, attrs

        ids = self.ids(table)
        by_uid = {u: f for f, u in ids.items() if f in old}
        claims = {}                               # fid -> rows that carry its identity
        loose = []
        for row in rows:
            fid = by_uid.get(row[0]) if row[0] else None
            if fid is None:
                loose.append(row)
            else:
                claims.setdefault(fid, []).append(row)
        matched = []
        for fid, group in claims.items():
            # split or copied: the untouched row, else the first, is the old feature; the others are new ones
            first = next((r for r in group if changes(r, fid) == (False, {})), group[0]) if len(group) > 1 \
                else group[0]
            matched.append((first, fid))
            plan.adds += [(r[1], r[2]) for r in group if r is not first]

        used = set(claims)

        def key(values, wanted, g):
            # the extent too, so features that share their values are not compared one against all
            near = None if g is None else [round(c, 6 if geographic else 1) for c in g.GetEnvelope()]
            return repr(([None if values[k] == "" else values[k] for k in wanted], near))

        indexes = {}
        for row in loose:   # no identity: the same content is the same feature
            wanted, shaped = tuple(sorted(row[2])), row[1] is not None
            index = indexes.get((wanted, shaped))
            if index is None:
                index = indexes[wanted, shaped] = {}
                for fid, (g, values) in old.items():
                    index.setdefault(key(values, wanted, g if shaped else None), []).append(fid)
            found = index.get(key(row[2], wanted, row[1]), []) if wanted or shaped else []
            fid = None
            for n in range(len(found) - 1, -1, -1):   # from the end: taken ones are dropped as they are met
                if found[n] in used:
                    del found[n]
                elif changes(row, found[n]) == (False, {}):
                    fid = found.pop(n)
                    break
            if fid is None:
                plan.adds.append((row[1], row[2]))
            else:
                used.add(fid)
                matched.append((row, fid))

        for row, fid in matched:
            geom, attrs = changes(row, fid)
            if not geom and not attrs:
                plan.same += 1
                continue
            had = old[fid][0]
            shape = None if not geom else row[1] if had is None else _keep_heights(had, row[1])
            plan.sets.append((fid, shape, attrs))
        plan.dels = [fid for fid, uid in ids.items() if uid in exported and fid not in used and fid in old]
        plan.partial = bool(plan.dels) and (uid_idx < 0 or len(plan.dels) > 0.2 * len(exported))
        return plan

    def _backup(self):
        """A copy of the file beside it, taken before a copy is brought back."""
        stem = os.path.splitext(self.path)[0] + ".before-return-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        out, n = stem + ".gpkg", 2
        while os.path.exists(out):
            out, n = f"{stem}-{n}.gpkg", n + 1
        dst = sqlite3.connect(out)
        try:
            self.con.backup(dst)
        finally:
            dst.close()
        return out

    def apply_bring_back(self, plan, who="", delete=None):
        """Write a Plan in one transaction, with a backup of the file first."""
        from osgeo import ogr

        table = plan.table
        if self.token(table) != plan.token:
            raise DiwanError("The layer changed while the copy was being looked at. Nothing was changed. Bring the "
                             "copy back again.")
        delete = not plan.partial if delete is None else delete
        dels = plan.dels if delete else []
        counts = {"add": 0, "change": 0, "delete": 0, "moved": 0, "same": plan.same}
        if not (plan.sets or plan.adds or dels):
            return counts
        self.reconcile(table, "", "external")   # edits of other programs are in the history before they are replaced
        counts["backup"] = self._backup()
        ds = self._ogr()
        lyr = ds.GetLayerByName(table)
        defn = lyr.GetLayerDefn()
        touched = []
        ds.StartTransaction()
        try:
            for fid, shape, attrs in plan.sets:
                feat = lyr.GetFeature(fid)
                if shape is not None:
                    feat.SetGeometry(shape)
                for i, v in attrs.items():
                    _set_value(feat, i, v)
                lyr.SetFeature(feat)
                touched.append(fid)
            for shape, attrs in plan.adds:
                feat = ogr.Feature(defn)
                if shape is not None:
                    feat.SetGeometry(shape)
                for i, v in attrs.items():
                    _set_value(feat, i, v)
                lyr.CreateFeature(feat)
                touched.append(feat.GetFID())
            for fid in dels:
                lyr.DeleteFeature(fid)
                touched.append(fid)
            ds.CommitTransaction()
        except Exception:
            ds.RollbackTransaction()
            raise
        finally:
            ds = None   # noqa: F841
        found = self.reconcile(table, who, f"import:{plan.fmt}", fids=touched)
        for k, v in found.items():
            counts[k] += v
        return counts
