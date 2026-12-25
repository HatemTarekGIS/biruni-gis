"""The only code that opens a returned file (plan section 6): read-only, with the ticket's driver, within limits.
Raises merge3.Refused, which never falls back.

Nothing here writes into the returned folder, runs SQL through GDAL, or uses a value of the file as a name or a
path. A GeoPackage or SQLite file is looked at with ``sqlite3`` (read only) before GDAL sees it. A value over a
limit does not stop the file: it is listed in ``Copy.bad`` and left out of the row, and the road asks about it."""
import json
import os
import re
import sqlite3
import time
import zipfile

from . import Refused, model, values, wkb
from .model import Field, Stamp, State

LIMITS = {
    "bytes": 2 * 1024 ** 3, "rows_factor": 10, "rows_extra": 100_000, "columns": 1000, "text": 1024 ** 2,
    "vertices": 2_000_000, "shape_bytes": 64 * 1024 ** 2, "sidecar": 16 * 1024 ** 2,
}

# driver -> the extensions a copy of it may have (the list of diwan\store.py, plus Excel)
DRIVERS = {"ESRI Shapefile": (".shp",), "GeoJSON": (".geojson", ".json"), "GPKG": (".gpkg",), "KML": (".kml",),
           "CSV": (".csv",), "GML": (".gml",), "FlatGeobuf": (".fgb",), "OpenFileGDB": (".gdb",),
           "MapInfo File": (".tab",), "SQLite": (".sqlite",), "XLSX": (".xlsx",)}
_SIDE_FILES = (".shx", ".dbf", ".prj", ".cpg", ".qix", ".sbn", ".sbx", ".shp.xml", ".csvt", ".xsd", ".gfs", ".map",
               ".dat", ".id", ".ind", "-wal", "-journal")
_MODULES = {"rtree", "virtualspatialindex", "virtualelementary", "virtualknn", "virtualknn2"}
_LOOK_SECONDS = 30


def driver_of(path):
    """The driver an extension stands for, or None."""
    ext = os.path.splitext(path.rstrip("\\/"))[1].lower()
    return next((d for d, exts in DRIVERS.items() if ext in exts), None)


def refuse_address(path):
    """Only a local path of an existing file or folder: no /vsi, no address, no device path."""
    p = str(path)
    low = p.replace("\\", "/").lower()
    if (not p or "\x00" in p or "|" in p or low.startswith(("/vsi", "//./", "//?/")) or "/vsi" in low[:8]
            or re.match(r"^[a-z][a-z0-9+.-]+:(?!$)", low) and not re.match(r"^[a-z]:", low)):
        raise Refused("This is not a file on this computer. Nothing was changed.")
    if not os.path.exists(p):
        raise Refused("The file is not there. Nothing was changed.")


def _size(path):
    if os.path.isdir(path):
        total, count = 0, 0
        for root, _dirs, files in os.walk(path):
            for f in files:
                count += 1
                total += os.path.getsize(os.path.join(root, f))
                if count > 20000:
                    raise Refused("The copy holds too many files. Nothing was changed.")
        return total
    stem = os.path.splitext(path)[0]
    total = os.path.getsize(path)
    for ext in _SIDE_FILES:
        for p in (stem + ext, path + ext):
            if os.path.isfile(p) and os.path.normcase(p) != os.path.normcase(path):
                total += os.path.getsize(p)
    return total


def read_json(path, limit=LIMITS["sidecar"]):
    """A sidecar or manifest as a dict; Refused when it is too large or not a JSON object."""
    if os.path.getsize(path) > limit:
        raise Refused("The list beside the copy is too large. Nothing was changed.")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, RecursionError):
        raise Refused("The list beside the copy cannot be read. Nothing was changed.") from None
    if not isinstance(data, dict):
        raise Refused("The list beside the copy cannot be read. Nothing was changed.")
    return data


def look_sqlite(path, tables=()):
    """Before GDAL opens a database: the tables read must be real tables, and no virtual table but a spatial
    index. ``tables``: the names that will be read (empty: every layer of the file)."""
    from ..safe_files import sqlite_uri

    deadline = time.time() + _LOOK_SECONDS
    try:
        con = sqlite3.connect(sqlite_uri(path), uri=True)
        try:
            con.execute("PRAGMA trusted_schema=OFF")
            con.execute("PRAGMA query_only=ON")
            con.set_progress_handler(lambda: time.time() > deadline, 10000)
            kinds = {}
            for kind, name, sql in con.execute("SELECT type, name, sql FROM sqlite_master"):
                if kind in ("table", "view"):
                    kinds[str(name).lower()] = kind
                if sql and re.match(r"\s*CREATE\s+VIRTUAL\s+TABLE", sql, re.I):
                    module = re.search(r"\bUSING\s+([\w]+)", sql, re.I)
                    if module is None or module.group(1).lower() not in _MODULES:
                        raise Refused("The file holds a table that reads from somewhere else. Nothing was changed.")
            named = [str(t).lower() for t in tables if t]
            if not named and kinds.get("gpkg_contents") == "table":
                named = [str(r[0]).lower() for r in con.execute(
                    "SELECT table_name FROM gpkg_contents WHERE data_type IN ('features', 'attributes')")]
            for name in named + ["gpkg_contents", "gpkg_geometry_columns", "gpkg_spatial_ref_sys", "geometry_columns"]:
                if kinds.get(name) == "view":
                    raise Refused("A table of the file is a view, not data. Nothing was changed.")
        finally:
            con.close()
    except sqlite3.Error:
        raise Refused("The file cannot be read as a database. Nothing was changed.") from None


def _look_tab(path):
    with open(path, "rb") as fh:
        head = fh.read(1 << 20).lower()
    if b"isseamless" in head or b"create view" in head or b"open table" in head:
        raise Refused("The MapInfo table points to other files. Nothing was changed.")


def stamp(kind, text):
    """A Stamp in one form, whoever read the date (GDAL and Qt write fractions differently)."""
    ok, v = values.convert(text, Field("x", {"date": model.DATE, "time": model.TIME,
                                             "datetime": model.DATETIME}[kind]))
    return v if ok and v is not None else text


def _zone(tz):
    if tz <= 1:
        return ""
    minutes = (tz - 100) * 15
    sign = "-" if minutes < 0 else "+"
    return f"{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def ogr_value(feat, i):
    """Field ``i`` of an OGR feature as a value of the model."""
    from osgeo import ogr

    if not feat.IsFieldSetAndNotNull(i):
        return None
    defn = feat.GetFieldDefnRef(i)
    kind = defn.GetType()
    if kind == ogr.OFTBinary:
        return bytes(feat.GetFieldAsBinary(i))
    if kind in (ogr.OFTDate, ogr.OFTDateTime, ogr.OFTTime):
        y, mo, d, h, mi, s, tz = feat.GetFieldAsDateTime(i)
        clock = f"{h:02d}:{mi:02d}:{int(s):02d}"
        if int(round((s % 1) * 1000)):
            clock += f".{min(int(round((s % 1) * 1000)), 999):03d}"
        if kind == ogr.OFTDate:
            return stamp("date", f"{y:04d}-{mo:02d}-{d:02d}")
        if kind == ogr.OFTTime:
            return stamp("time", clock)
        return stamp("datetime", f"{y:04d}-{mo:02d}-{d:02d}T{clock}{_zone(tz)}")
    if kind == ogr.OFTInteger and defn.GetSubType() == ogr.OFSTBoolean:
        return bool(feat.GetFieldAsInteger(i))
    if kind in (ogr.OFTInteger, ogr.OFTInteger64):
        return feat.GetFieldAsInteger64(i)
    if kind == ogr.OFTReal:
        return feat.GetFieldAsDouble(i)
    if kind == ogr.OFTString:
        return feat.GetFieldAsString(i)
    return json.dumps(feat.GetField(i), ensure_ascii=False, default=str)     # lists


def ogr_wkb(feat):
    g = feat.GetGeometryRef()
    return None if g is None or g.IsEmpty() else bytes(g.ExportToIsoWkb())


def kind_of(defn):
    """The model kind of an OGR field definition."""
    from osgeo import ogr

    t = defn.GetType()
    if t == ogr.OFTInteger and defn.GetSubType() == ogr.OFSTBoolean:
        return model.BOOL
    return {ogr.OFTInteger: model.INT, ogr.OFTInteger64: model.INT, ogr.OFTReal: model.REAL, ogr.OFTDate: model.DATE,
            ogr.OFTTime: model.TIME, ogr.OFTDateTime: model.DATETIME, ogr.OFTBinary: model.BLOB}.get(t, model.TEXT)


def checked(name, value, limits, bad):
    """``value``, or None after listing it in ``bad`` when it is over a limit."""
    if isinstance(value, str) and not value.isascii():
        try:
            value.encode("utf-8")
        except UnicodeError:
            bad.append((name, "not readable"))
            return None
    if isinstance(value, str) and len(value) > limits["text"] // 4 \
            and len(value.encode("utf-8", "replace")) > limits["text"]:
        bad.append((name, "too long"))
        return None
    if isinstance(value, bytes) and len(value) > limits["shape_bytes"]:
        bad.append((name, "too long"))
        return None
    return value


def checked_shape(data, limits, bad):
    if data is None:
        return None
    if len(data) > limits["shape_bytes"]:
        bad.append(("", "too large"))
        return None
    try:
        g = wkb.read(data)
        if len(data) > 16 * limits["vertices"] and sum(1 for _ in g.vertices()) > limits["vertices"]:
            bad.append(("", "too large"))
            return None
    except ValueError:
        bad.append(("", "not a shape Biruni reads"))
        return None
    return data


DAMAGED = "The copy is damaged and cannot be read. Nothing was changed."


def _reads(fn):
    """Anything a damaged or hostile file makes the reader raise is a refusal: it must never look like an error of
    ours, after which the previous way would open the same file."""
    import functools

    @functools.wraps(fn)
    def run(*args):
        try:
            return fn(*args)
        except Refused:
            raise
        except Exception as e:  # noqa: BLE001 - the cause stays chained for the log
            raise Refused(DAMAGED) from e

    return run


def _text(value):
    """``value`` when it is real text (GDAL gives broken bytes as lone surrogates)."""
    value.encode("utf-8")
    return value


class Copy:
    """A returned copy, open read-only. ``bad``: {copy row number: [(column or "" for the shape, why)]}, filled
    while ``rows`` runs."""

    def __init__(self, path, driver, tables, limits):
        self.path, self.driver, self.limits = path, driver, limits
        self.tables = {t["name"]: t for t in tables}
        self.bad = {}
        self._ds = None
        self._book = None

    def _most(self, table):
        spec = self.tables.get(table) or {}
        return self.limits["rows_factor"] * int(spec.get("rows") or 0) + self.limits["rows_extra"]

    def _layer(self, table):
        lyr = self._ds.GetLayerByName(table) if table else None
        if lyr is None and self._ds.GetLayerCount() == 1:
            lyr = self._ds.GetLayer(0)
        if lyr is None:
            raise Refused("The copy does not hold the table {table}. Nothing was changed.", table=str(table))
        if lyr.GetLayerDefn().GetFieldCount() > self.limits["columns"]:
            raise Refused("The copy holds too many columns. Nothing was changed.")
        return lyr

    @_reads
    def fields(self, table):
        """-> [model.Field]"""
        if self.driver == "XLSX":
            return [Field(n) for n in self._header()]
        defn = self._layer(table).GetLayerDefn()
        return [Field(_text(defn.GetFieldDefn(i).GetName()), kind_of(defn.GetFieldDefn(i)))
                for i in range(defn.GetFieldCount())]

    @_reads
    def has_shapes(self, table):
        return self.driver != "XLSX" and self._layer(table).GetLayerDefn().GetGeomFieldCount() > 0

    @_reads
    def crs(self, table):
        """-> WKT, "" for none."""
        if self.driver == "XLSX":
            return ""
        srs = self._layer(table).GetSpatialRef()
        return "" if srs is None else srs.ExportToWkt(["FORMAT=WKT2_2019"])

    def rows(self, table, id_column="diwan_uid"):
        """-> iterator of (copy_fid, uid or None, model.State), columns under the copy's names."""
        try:
            yield from self._rows(table, id_column)
        except Refused:
            raise
        except Exception as e:  # noqa: BLE001 - see _reads
            raise Refused(DAMAGED) from e

    def _rows(self, table, id_column):
        if self.driver == "XLSX":
            yield from self._sheet_rows(table, id_column)
            return
        lyr = self._layer(table)
        defn = lyr.GetLayerDefn()
        names = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
        most, count = self._most(table), 0
        lyr.ResetReading()
        while True:
            try:
                feat = lyr.GetNextFeature()
            except RuntimeError:
                raise Refused("The copy is damaged and cannot be read to its end. Nothing was changed.") from None
            if feat is None:
                return
            count += 1
            if count > most:
                raise Refused("The copy holds far more rows than were sent. Nothing was changed.")
            bad, a, uid = [], {}, None
            for i, name in enumerate(names):
                try:
                    v = checked(name, ogr_value(feat, i), self.limits, bad)
                except (RuntimeError, ValueError, UnicodeError, SystemError):
                    bad.append((name, "not readable"))
                    v = None
                if name.lower() == id_column.lower():
                    uid = None if v is None or v == "" else str(v)[:100]
                else:
                    a[name] = v
            try:
                g = checked_shape(ogr_wkb(feat), self.limits, bad)
            except RuntimeError:
                bad.append(("", "not a shape Biruni reads"))
                g = None
            fid = feat.GetFID()
            if bad:
                self.bad[fid] = bad
            yield fid, uid, State(g, a)

    # -- Excel: values only --------------------------------------------------------------------------------------
    def _sheet(self):
        ws = self._book.worksheets[0]
        if ws.max_column and ws.max_column > self.limits["columns"]:
            raise Refused("The copy holds too many columns. Nothing was changed.")
        return ws

    def _header(self):
        first = next(self._sheet().iter_rows(max_row=1), ())
        out, seen = [], set()
        for c in first:
            name = "" if c.value is None else str(c.value)
            if name in seen:
                raise Refused("The sheet has two columns with one name. Nothing was changed.")
            seen.add(name)
            out.append(name)
        return [n for n in out if n]

    def _sheet_rows(self, table, id_column):
        import datetime as dt

        ws = self._sheet()
        header = None
        most = self._most(table)
        for number, cells in enumerate(ws.iter_rows(), start=1):
            if header is None:
                self._header()
                header = ["" if c.value is None else str(c.value) for c in cells]
                continue
            if number > most + 1:
                raise Refused("The copy holds far more rows than were sent. Nothing was changed.")
            if all(c.value is None for c in cells):
                continue
            bad, a, uid = [], {}, None
            for i, name in enumerate(header):
                if not name:
                    continue
                c = cells[i] if i < len(cells) else None
                v = None if c is None else c.value
                if c is not None and c.data_type == "f":
                    bad.append((name, "a formula"))        # never evaluated, never "empty"
                    v = None
                elif isinstance(v, dt.datetime):
                    v = stamp("date", v.date().isoformat()) if v.time() == dt.time() else \
                        stamp("datetime", v.isoformat())
                elif isinstance(v, dt.date):
                    v = stamp("date", v.isoformat())
                elif isinstance(v, dt.time):
                    v = stamp("time", v.isoformat())
                elif v is not None and not isinstance(v, (bool, int, float, str)):
                    v = str(v)
                v = checked(name, v, self.limits, bad)
                if name.lower() == id_column.lower():
                    uid = None if v is None or v == "" else str(v)[:100]
                else:
                    a[name] = v
            if bad:
                self.bad[number] = bad
            yield number, uid, State(None, a)

    def close(self):
        self._ds = None
        if self._book is not None:
            self._book.close()
            self._book = None


def _open_book(path, limits):
    from ..safe_files import MAX_RATIO, RATIO_FROM

    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            total = sum(i.file_size for i in infos)
            if len(infos) > 1000 or total > limits["bytes"] // 4 or any(
                    i.file_size > RATIO_FROM and i.file_size > MAX_RATIO * max(1, i.compress_size) for i in infos):
                raise Refused("The Excel file unpacks into far too much. Nothing was changed.")
            for i in infos:
                if i.filename.lower().endswith((".xml", ".rels")):
                    with z.open(i) as fh:
                        if b"<!DOCTYPE" in fh.read(65536):
                            raise Refused("The Excel file holds a part Biruni does not read. Nothing was changed.")
        import openpyxl

        return openpyxl.load_workbook(path, read_only=True, data_only=False, keep_links=False)
    except Refused:
        raise
    except Exception:  # noqa: BLE001 - openpyxl raises many kinds for a damaged file
        raise Refused("This Excel file cannot be read. Nothing was changed.") from None


@_reads
def open_copy(path, driver, tables, limits=LIMITS):
    """-> Copy; raises merge3.Refused. ``driver``: the ticket's (None: from the extension). ``tables``:
    [{"name": the table to read, "rows": rows sent}]."""
    refuse_address(path)
    found = driver_of(path)
    if driver is None:
        driver = found
    if driver not in DRIVERS:
        raise Refused("Biruni does not bring back this kind of file. Nothing was changed.")
    if found != driver:
        raise Refused("This file is not the copy that was sent: it is {found}, the copy was {expected}. Nothing was "
                      "changed.", found=found or os.path.splitext(path)[1] or "?", expected=driver)
    if os.path.isdir(path) != (driver == "OpenFileGDB"):
        raise Refused("Biruni does not bring back this kind of file. Nothing was changed.")
    if _size(path) > limits["bytes"]:
        raise Refused("The copy is too large. Nothing was changed.")
    copy = Copy(path, driver, tables, limits)
    if driver == "XLSX":
        copy._book = _open_book(path, limits)
        return copy
    if driver in ("GPKG", "SQLite"):
        look_sqlite(path, [t.get("name") for t in tables])
    elif driver == "MapInfo File":
        _look_tab(path)

    from osgeo import gdal

    gdal.UseExceptions()
    allowed = [driver]
    options = []
    if driver == "KML":
        # the plain KML driver reads names and descriptions only: LIBKML reads the columns
        allowed = ["LIBKML"] if gdal.GetDriverByName("LIBKML") is not None else ["KML"]
    elif driver == "GML":
        options = ["DOWNLOAD_SCHEMA=NO", "WRITE_GFS=NO"]
    try:
        copy._ds = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_READONLY, allowed_drivers=allowed,
                               open_options=options)
    except RuntimeError:
        copy._ds = None
    if copy._ds is None:
        raise Refused("This file cannot be read as {expected}. Nothing was changed.", expected=driver)
    return copy


__all__ = ["LIMITS", "DRIVERS", "Copy", "open_copy", "driver_of", "refuse_address", "look_sqlite", "read_json",
           "ogr_value", "ogr_wkb", "kind_of", "stamp", "checked", "checked_shape", "Stamp"]
