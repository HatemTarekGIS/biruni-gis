"""Clean what leaves the office: the leftovers a file carries besides its data.

scrub_file(path) rewrites a file Biruni sends out (GeoPackage, Shapefile set, DXF, KML/KMZ, CSV, XLSX, PDF) without
the things nobody meant to send: user names, folders of this computer, metadata rows, embedded QGIS projects, old
deleted pages, sidecar metadata files - and returns a receipt of what was removed. The data itself (features,
geometry, visible attribute values) is never changed: values that look like local paths are only reported.

Pure Python + sqlite3 + zipfile; no network, no new dependency."""
import getpass
import html
import io
import os
import re
import shutil
import sqlite3
import uuid
import zipfile

from .. import safe_files, safe_write

# something that looks like a folder of a computer; only used to warn, never to change a text
_LOOKS = re.compile(r"(?i)(?:file:/{2,3}|\b[a-z]:[\\/]|\\\\[^\\/\s\"'<>|]+[\\/])[^\"'<>|\r\n\t]*")


# a value that is nothing but a path (one kind of slash): C:\..., D:/..., \\server\share\..., file:///...
_WHOLE = re.compile(r"(?i)\s*(?:file:/{2,3}[^\\\"'<>|\r\n\t]+|[a-z]:\\[^/\"<>|*?\r\n\t]*|[a-z]:/[^\\\"<>|*?\r\n\t]*"
                    r"|\\\\[^\\/\s\"'<>|?*]+\\[^/\"<>|*?\r\n\t]*)\s*")
_SEG = r"[^\\/:*?\"<>|\r\n\t]"
# a path inside a sentence: a drive or a share and at least one folder, one kind of slash. "Block A:\P500" is not one
_INSIDE = re.compile(r"(?i)(?:\bfile:/{2,3})?(?:\b[a-z]:(?P<a>[\\/])|\\\\[^\\/\s\"'<>|]+(?P<b>\\))"
                     r"(?:" + _SEG + r"+?(?(a)(?P=a)|(?P=b)))+"
                     r"(?:" + _SEG + r"*?\.[a-z0-9]{1,8}(?![\w.])|[^\\/:*?\"<>|\s]*)")


def _who():
    names = set()
    for v in (os.environ.get("USERNAME"), os.environ.get("USER")):
        if v and len(v) > 1:
            names.add(v)
    try:
        names.add(getpass.getuser())
    except Exception:  # noqa: BLE001
        pass
    prof = os.environ.get("USERPROFILE") or ""
    if prof:
        names.add(os.path.basename(prof.rstrip("\\/")))
    return {n for n in names if n and len(n) > 1}


def project_author(project=None):
    """The author written in the project, or '' when it is only the account of this computer: the engine fills it in
    by itself for every new project, and what we publish must not carry it unasked."""
    from qgis.core import QgsApplication, QgsProject

    name = (project or QgsProject.instance()).metadata().author().strip()
    own = _who() | {QgsApplication.userLoginName(), QgsApplication.userFullName()}
    return "" if name.casefold() in {n.casefold() for n in own} else name


class Receipt:
    """What was removed from one file: [(kind, count, preview)] and warnings (things seen, not changed)."""

    def __init__(self, path):
        self.path = path
        self.items = []
        self.warnings = []

    def add(self, kind, count=1, preview=""):
        if count:
            self.items.append({"kind": kind, "count": int(count), "preview": ""})

    def warn(self, text, preview=""):
        self.warnings.append({"text": text, "preview": ""})

    @property
    def removed(self):
        return sum(i["count"] for i in self.items)

    def kinds(self):
        return {i["kind"] for i in self.items}

    def as_text(self):
        lines = [os.path.basename(self.path)]
        if not self.items:
            lines.append("  nothing to remove")
        for i in self.items:
            lines.append(f"  - {i['kind']}: {i['count']}" + (f"  ({i['preview']})" if i["preview"] else ""))
        for w in self.warnings:
            lines.append(f"  ! {w['text']}" + (f"  ({w['preview']})" if w["preview"] else ""))
        return "\n".join(lines)


def _short(s, n=40):
    s = str(s or "").replace("\r", " ").replace("\n", " ")
    return s if len(s) <= n else s[:n - 1] + "…"


def _strip_path(s, names=()):
    """A local path -> its file name only (the folders of this computer go; a user's name goes too)."""
    base = re.split(r"[\\/]", s.strip().rstrip("\\/"))[-1]
    return "-" if base.casefold() in {n.casefold() for n in names or ()} else base


def clean_text(text, rc=None, kind="paths of this computer", names=None):
    """A description: a path in it becomes its file name. Ordinary words are never touched, also when one of them
    is the name of this account. -> new text"""
    n = [0]

    def sub(m):
        n[0] += 1
        return _strip_path(m.group(0), names)

    if _WHOLE.fullmatch(text):
        n[0], out = 1, _strip_path(text, names)
    else:
        out = _INSIDE.sub(sub, text)
    if rc is not None:
        rc.add(kind, n[0], "")
    return out


def _value(v, names):
    """A value that is nothing but a path -> its file name; anything else as it is."""
    return _strip_path(v, names) if _WHOLE.fullmatch(v) else v


def _save(path, data):
    """Whole or not at all; in place only when the engine still holds the file it has just written."""
    try:
        safe_write.write_small(path, data)
    except PermissionError:
        with open(path, "wb") as fh:
            fh.write(data.encode("utf-8") if isinstance(data, str) else data)


# ---- XML (styles, KML): the tags are never touched, only the values that hold a path or an author -----------------
_TOKEN = re.compile(r"<!\[CDATA\[.*?\]\]>|<!--.*?-->|<\?.*?\?>|<![^>]*>|<(?:[^<>\"']|\"[^\"]*\"|'[^']*')*>|[^<]+|<", re.S)
_ATTR = re.compile(r"""([\w:.\-]+)(\s*=\s*)(?:"([^"]*)"|'([^']*)')""")
_AUTHOR_KEYS = {"author", "owner", "user", "username", "lastsavedby"}
_LINKS = {"href", "sourcehref", "targethref", "styleurl", "src"}
_EMBEDDED = re.compile(r"""(?i)((?:src|href)\s*=\s*(?:"|'|&quot;|&apos;))((?:file:|[a-z]:[\\/]|\\\\)[^"'<>&\r\n]+)""")


def _local(name):
    return name.rsplit(":", 1)[-1].lower()


def _xml(text, names, data=False):
    """-> (new text, values changed). With ``data`` (KML) the placemarks are the user's data: only links, and the
    pictures a description shows, are cleaned."""
    count = [0]
    open_tags = []

    def changed(old, new):
        count[0] += new != old
        return new

    def attribute(m):
        name, eq, q = m.group(1), m.group(2), '"' if m.group(3) is not None else "'"
        v = m.group(3) if m.group(3) is not None else m.group(4)
        if data and _local(name) not in _LINKS:
            return m.group(0)
        if _local(name) in _AUTHOR_KEYS and v:
            return name + eq + q + changed(v, "") + q
        return name + eq + q + changed(v, _value(v, names)) + q

    out = []
    for m in _TOKEN.finditer(text):
        t = m.group(0)
        if t.startswith(("<!", "<?")) or t == "<":
            if t.startswith("<![CDATA["):
                body = t[9:-3]
                if data:
                    body = _EMBEDDED.sub(lambda e: e.group(1) + changed(e.group(2), _strip_path(e.group(2), names)), body)
                else:
                    body = changed(body, _value(body, names))
                t = "<![CDATA[" + body + "]]>"
        elif t.startswith("</"):
            if open_tags:
                open_tags.pop()
        elif t.startswith("<"):
            tag = re.match(r"<\s*([^\s/>]+)", t)
            t = _ATTR.sub(attribute, t)
            if tag and not t.endswith("/>"):
                open_tags.append(_local(tag.group(1)))
        elif t.strip():
            here = open_tags[-1] if open_tags else ""
            if not data:
                t = changed(t, "" if here in _AUTHOR_KEYS else _value(t, names))
            elif here in _LINKS:
                t = changed(t, _value(t, names))
            elif here == "description":
                t = _EMBEDDED.sub(lambda e: e.group(1) + changed(e.group(2), _strip_path(e.group(2), names)), t)
        out.append(t)
    return "".join(out), count[0]


def _style(text, rc, names):
    """A style (QML, SLD, form): paths and authors go. A path kept inside an expression is only reported."""
    out, n = _xml(text, names)
    rc.add("paths in styles", n, "")
    if _INSIDE.search(html.unescape(out)):
        rc.warn("a style still mentions a folder of this computer (inside an expression or a text)")
    return out


# ---- GeoPackage ------------------------------------------------------------------------------------------------
_GPKG_DROP = ("qgis_projects", "qgis_projects_attachments")


def _sql(value):
    return value.replace('"', '""')


def _gpkg(path, rc, opt):
    names = opt["names"]
    con = sqlite3.connect(path)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for t in ("gpkg_metadata_reference", "gpkg_metadata"):
            if t in tables:
                n = con.execute(f'SELECT COUNT(*) FROM "{_sql(t)}"').fetchone()[0]
                prev = ""
                if t == "gpkg_metadata" and n:
                    prev = (con.execute("SELECT metadata FROM gpkg_metadata LIMIT 1").fetchone()[0] or "")
                con.execute(f'DELETE FROM "{_sql(t)}"')
                rc.add("metadata rows", n, prev)
        if "gpkg_extensions" in tables:
            con.execute("DELETE FROM gpkg_extensions WHERE table_name IN ('gpkg_metadata','gpkg_metadata_reference') "
                        "OR extension_name='gpkg_metadata'")
        for t in _GPKG_DROP:
            if t in tables:
                n = con.execute(f'SELECT COUNT(*) FROM "{_sql(t)}"').fetchone()[0]
                con.execute(f'DROP TABLE "{_sql(t)}"')
                rc.add("embedded QGIS projects", max(n, 1), t)
        if "layer_styles" in tables:
            cols = [r[1] for r in con.execute("PRAGMA table_info(layer_styles)")]
            rows = con.execute("SELECT rowid, * FROM layer_styles").fetchall()
            sub = Receipt(path)
            for row in rows:
                rec = dict(zip(["rowid"] + cols, row))
                upd = {}
                if rec.get("owner"):
                    upd["owner"] = ""
                    sub.add("user names", 1, "")
                for c in ("styleQML", "styleSLD", "description", "ui"):
                    v = rec.get(c)
                    if isinstance(v, str) and v:
                        nv = clean_text(v, sub, "paths in styles", names) if c == "description" else _style(v, sub, names)
                        if nv != v:
                            upd[c] = nv
                if upd:
                    con.execute("UPDATE layer_styles SET " + ", ".join(f'"{k}"=?' for k in upd) + " WHERE rowid=?",
                                list(upd.values()) + [rec["rowid"]])
            rc.items.extend(sub.items)
        # descriptions of the contents: the folders of this computer go
        if "gpkg_contents" in tables:
            for tn, desc in con.execute("SELECT table_name, description FROM gpkg_contents").fetchall():
                if desc:
                    nd = clean_text(desc, rc, "paths in descriptions", names)
                    if nd != desc:
                        con.execute("UPDATE gpkg_contents SET description=? WHERE table_name=?", (nd, tn))
        for t in (opt.get("drop_tables") or ()):
            if t in tables:
                con.execute(f'DROP TABLE "{_sql(t)}"')
                rc.add("tables not asked for", 1, t)
        _drop_fields_sqlite(con, opt.get("drop_fields") or {}, rc)
        _warn_values_sqlite(con, rc)
        con.commit()
        free = con.execute("PRAGMA freelist_count").fetchone()[0]
        con.execute("VACUUM")
        if free:
            rc.add("deleted pages (old data still inside the file)", free, "")
    finally:
        con.close()


def _drop_fields_sqlite(con, drop, rc):
    if not drop:
        return
    tables = [r[0] for r in con.execute("SELECT table_name FROM gpkg_contents "
                                        "WHERE data_type IN ('features','attributes')")]
    for table in tables:
        fields = set(drop.get(table, ())) | set(drop.get("*", ()))
        cols = [r[1] for r in con.execute(f'PRAGMA table_info("{_sql(table)}")')]
        for f in fields:
            if f in cols:
                con.execute(f'ALTER TABLE "{_sql(table)}" DROP COLUMN "{_sql(f)}"')
                rc.add("hidden fields", 1, f)


def _warn_values_sqlite(con, rc):
    feats = [r[0] for r in con.execute("SELECT table_name FROM gpkg_contents WHERE data_type IN ('features','attributes')")]
    n, first = 0, ""
    for t in feats:
        cols = [r[1] for r in con.execute(f'PRAGMA table_info("{_sql(t)}")') if r[2].upper().startswith("TEXT")]
        for c in cols:
            for (v,) in con.execute(f'SELECT "{_sql(c)}" FROM "{_sql(t)}" WHERE "{_sql(c)}" LIKE \'%:\\%\' OR "{_sql(c)}" LIKE \'%:/%\' '
                                    f'OR "{_sql(c)}" LIKE \'\\\\%\' LIMIT 50'):
                if isinstance(v, str) and _LOOKS.search(v):
                    n += 1
                    first = first or v
    if n:
        rc.warn(f"{n} attribute values look like paths of this computer (left as they are: they are data)", first)


# ---- Shapefile set ---------------------------------------------------------------------------------------------
_SHP_KEEP = {".shp", ".shx", ".dbf", ".prj", ".cpg", ".qix", ".sbn", ".sbx"}
_SHP_DROP = {".shp.xml", ".xml", ".qmd", ".aux.xml", ".shp.aux.xml"}


def _shp(path, rc, opt):
    folder, name = os.path.split(path)
    stem = os.path.splitext(name)[0]
    for f in sorted(os.listdir(folder or ".")):
        if not f.lower().startswith(stem.lower() + "."):
            continue
        ext = f[len(stem):].lower()
        full = os.path.join(folder, f)
        if ext in _SHP_KEEP:
            continue
        if ext in _SHP_DROP:
            os.remove(full)
            rc.add("metadata files beside the shapefile", 1, f)
        elif ext in (".qml", ".sld"):
            with open(full, encoding="utf-8", errors="surrogateescape", newline="") as fh:
                t = fh.read()
            nt = _style(t, rc, opt["names"])
            if nt != t:
                _save(full, nt.encode("utf-8", errors="surrogateescape"))
    drop = (opt.get("drop_fields") or {})
    fields = set(drop.get(stem, [])) | set(drop.get("*", []))
    if fields:
        from osgeo import ogr
        ds = ogr.Open(path, 1)
        if ds is None:
            raise OSError(path)
        lyr = ds.GetLayer(0)
        for f in fields:
            i = lyr.GetLayerDefn().GetFieldIndex(f)
            if i >= 0:
                if lyr.DeleteField(i) != 0:
                    raise OSError(path)
                rc.add("hidden fields", 1, f)
        ds = None


# ---- DXF -------------------------------------------------------------------------------------------------------
_DXF_HEADER_BLANK = {"$LASTSAVEDBY", "$PROJECTNAME", "$HYPERLINKBASE", "$STYLESHEET", "$AUTHOR"}
_DXF_HEADER_GUID = {"$FINGERPRINTGUID", "$VERSIONGUID"}
_DXF_TEXT_CODES = set(range(1, 10)) | {300, 301, 302, 303, 304, 305, 306, 307, 308, 309, 1000, 1001}


def _dxf(path, rc, opt):
    with open(path, "rb") as fh:
        raw = fh.read()
    nl = b"\r\n" if b"\r\n" in raw[:4096] else b"\n"
    enc = "cp1256" if re.search(rb"ANSI[_ ]?1256", raw[:65536], re.I) else "utf-8"
    try:
        text = raw.decode(enc)
    except UnicodeDecodeError:
        enc = "cp1256" if enc == "cp1256" else "cp1252"
        text = raw.decode(enc, errors="surrogateescape")
    lines = text.split(nl.decode())
    names = opt["names"]
    own = {n.casefold() for n in names}
    section, record, var = "", "", None
    paths, people = 0, 0
    for i in range(0, len(lines) - 1, 2):
        code_s, val = lines[i].strip(), lines[i + 1]
        try:
            code = int(code_s)
        except ValueError:
            continue
        if code == 0:
            record = val.strip()
            if record == "ENDSEC":
                section = ""
            continue
        if code == 2 and record == "SECTION" and not section:
            section = val.strip()
            continue
        if section == "HEADER" and code == 9:
            var = val.strip()
            continue
        if section == "HEADER" and var in _DXF_HEADER_BLANK and code in (1, 3) and val.strip():
            rc.add("drawing properties (" + var + ")", 1, val)
            lines[i + 1] = ""
            continue
        if section == "HEADER" and var in _DXF_HEADER_GUID and code == 2:
            lines[i + 1] = "{" + str(uuid.uuid4()).upper() + "}"
            rc.add("drawing tracking ids (" + var + ")", 1, "")
            continue
        if code not in _DXF_TEXT_CODES:
            continue
        # the texts and attributes of the drawing are its data; extended data, the tables, the references to
        # other files and the objects behind the drawing are not
        if code >= 1000:
            if val.strip().casefold() in own:
                lines[i + 1] = "-"
                people += 1
                continue
            nv = clean_text(val, names=names)
        elif section in ("HEADER", "TABLES", "OBJECTS") or record == "BLOCK":
            nv = _value(val, names)
        else:
            continue
        if nv != val:
            paths += 1
            lines[i + 1] = nv
    rc.add("paths of this computer", paths, "")
    rc.add("user names", people, "")
    _save(path, nl.decode().join(lines).encode(enc, errors="surrogateescape"))


# ---- KML / KMZ -------------------------------------------------------------------------------------------------
_KML_AUTHOR = re.compile(r"<(atom:author|author)\b[^>]*>.*?</\1>", re.S | re.I)


def _kml_text(t, rc, opt):
    n = len(_KML_AUTHOR.findall(t))
    if n:
        prev = _KML_AUTHOR.search(t).group(0)
        t = _KML_AUTHOR.sub("", t)
        rc.add("author", n, re.sub(r"<[^>]+>", " ", prev).strip())
    t, n = _xml(t, opt["names"], data=True)
    rc.add("paths of this computer", n, "")
    if _INSIDE.search(t):
        rc.warn("some values look like paths of this computer (left as they are: they are data)")
    for f in (opt.get("drop_fields") or {}).get("*", []):
        pat = re.compile(r"<(SimpleData|Data)\s+name=\"" + re.escape(f) + r"\"[^>]*>.*?</\1>", re.S)
        k = len(pat.findall(t))
        if k:
            t = pat.sub("", t)
            t = re.sub(r"<SimpleField\b[^>]*name=\"" + re.escape(f) + r"\"[^>]*>.*?</SimpleField>|"
                       r"<SimpleField\b[^>]*name=\"" + re.escape(f) + r"\"[^>]*/>", "", t, flags=re.S)
            rc.add("hidden fields", 1, f)
    return t


def _kml(path, rc, opt):
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        t = fh.read()
    nt = _kml_text(t, rc, opt)
    if nt != t:
        _save(path, nt)


def _rezip(path, fn):
    """Rewrite a zip member by member: fn(name, bytes) -> bytes or None (drop)."""
    tmp = path + ".scrub.tmp"
    try:
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                data = fn(info.filename, safe_files.read_member(zin, info, 256 * 1024 * 1024, ratio=None))
                if data is None:
                    continue
                zi = zipfile.ZipInfo(info.filename, date_time=(1980, 1, 1, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = info.external_attr
                zout.writestr(zi, data)
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise
    os.replace(tmp, path)


def _kmz(path, rc, opt):
    def fn(name, data):
        if name.lower().endswith(".kml"):
            t = data.decode("utf-8", errors="replace")
            return _kml_text(t, rc, opt).encode("utf-8")
        return data
    _rezip(path, fn)
    rc.add("file dates inside the archive", 1, "")


# ---- XLSX ------------------------------------------------------------------------------------------------------
_XL_TAGS = ("dc:creator", "cp:lastModifiedBy", "Company", "Manager", "cp:lastPrinted")


def _xlsx(path, rc, opt):
    drop = opt.get("drop_fields") or {}
    if drop:
        from openpyxl import load_workbook
        book = load_workbook(path)
        count = 0
        for sheet in book:
            fields = set(drop.get("*", ())) | set(drop.get(sheet.title, ()))
            for cell in reversed(sheet[1]):
                if cell.value in fields:
                    sheet.delete_cols(cell.column)
                    count += 1
        if count:
            tmp = path + ".scrub.xlsx"
            book.save(tmp)
            os.replace(tmp, path)
            rc.add("hidden fields", count)
        book.close()

    def fn(name, data):
        low = name.lower()
        if low == "docprops/custom.xml":
            rc.add("custom document properties", 1, "")
            return (b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/'
                    b'2006/custom-properties"/>')
        if low in ("docprops/core.xml", "docprops/app.xml"):
            t = data.decode("utf-8", errors="replace")
            for tag in _XL_TAGS:
                pat = re.compile(r"<" + tag + r"(\s[^>]*)?>([^<]*)</" + tag + ">")
                m = pat.search(t)
                if m and m.group(2).strip():
                    t = pat.sub("<" + tag + r"\1></" + tag + ">", t)
                    rc.add("document properties (" + tag.split(":")[-1] + ")", 1, m.group(2))
            return t.encode("utf-8")
        if low == "xl/workbook.xml":
            t = data.decode("utf-8", errors="replace")
            pat = re.compile(r"<x15ac:absPath\b[^>]*/>|<mc:AlternateContent\b[^>]*>\s*<mc:Choice[^>]*>\s*"
                             r"<x15ac:absPath\b[^>]*/>\s*</mc:Choice>\s*</mc:AlternateContent>")
            k = len(pat.findall(t))
            if k:
                t = pat.sub("", t)
                rc.add("the folder the workbook was saved in", k, "")
            return t.encode("utf-8")
        return data
    _rezip(path, fn)


# ---- CSV -------------------------------------------------------------------------------------------------------
def _csv(path, rc, opt):
    import csv
    fields = (opt.get("drop_fields") or {}).get("*", [])
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    if not rows:
        return
    head = rows[0]
    kill = [i for i, h in enumerate(head) if h in fields]
    if kill:
        rows = [[v for i, v in enumerate(r) if i not in kill] for r in rows]
        for i in kill:
            rc.add("hidden fields", 1, head[i])
        out = io.StringIO(newline="")
        csv.writer(out).writerows(rows)
        _save(path, out.getvalue())
    n = sum(1 for r in rows[1:] for v in r if _LOOKS.search(v))
    if n:
        rc.warn(f"{n} values look like paths of this computer (left as they are: they are data)", "")


# ---- PDF -------------------------------------------------------------------------------------------------------
_PDF_INFO = (b"/Author", b"/Creator", b"/Producer", b"/Subject", b"/Keywords")
_XMP_TAGS = (b"dc:creator", b"xmp:CreatorTool", b"pdf:Producer", b"xmpMM:DocumentID", b"xmpMM:InstanceID",
             b"pdf:Keywords")


def _pdf(path, rc, opt):
    """The same bytes, same length: the values are blanked in place, so the cross-reference table stays right.
    Compressed (or encrypted) metadata streams cannot be read this way and are reported."""
    with open(path, "rb") as fh:
        b = bytearray(fh.read())
    for key in _PDF_INFO:
        for m in re.finditer(re.escape(key) + rb"\s*\(", bytes(b)):
            start, depth, i = m.end(), 1, m.end()
            while i < len(b) and depth:
                c = b[i]
                if c == 0x5C:
                    i += 2
                    continue
                if c == 0x28:
                    depth += 1
                elif c == 0x29:
                    depth -= 1
                i += 1
            end = i - 1
            if end > start:
                prev = bytes(b[start:end]).decode("latin-1", errors="replace")
                b[start:end] = b" " * (end - start)
                rc.add("document properties (" + key.decode()[1:] + ")", 1, prev)
        for m in re.finditer(re.escape(key) + rb"\s*<([0-9A-Fa-f\s]*)>", bytes(b)):
            hx = m.group(1)
            if len(hx.strip()) > 4:
                s, e = m.start(1), m.end(1)
                fill = (b"FEFF" + b"0020" * ((e - s - 4) // 4) + b"0" * ((e - s - 4) % 4)) if hx[:4].upper() == b"FEFF" \
                    else b"20" * ((e - s) // 2) + b"0" * ((e - s) % 2)
                b[s:e] = fill[: e - s]
                rc.add("document properties (" + key.decode()[1:] + ")", 1, "")
    xmp = 0
    for tag in _XMP_TAGS:
        pat = re.compile(rb"<" + re.escape(tag) + rb"(\s[^>]*)?>(.*?)</" + re.escape(tag) + rb">", re.S)
        for m in pat.finditer(bytes(b)):
            s, e = m.start(2), m.end(2)
            inner = bytes(b[s:e])
            blank = re.sub(rb">[^<]+<", lambda q: b">" + b" " * (len(q.group(0)) - 2) + b"<", inner)
            blank = re.sub(rb"^[^<]+", lambda q: b" " * len(q.group(0)), blank)
            blank = re.sub(rb"[^>]+$", lambda q: b" " * len(q.group(0)), blank)
            if blank != inner:
                b[s:e] = blank
                xmp += 1
    rc.add("XMP metadata values", xmp, "")
    if re.search(rb"/Type\s*/Metadata\s*/Subtype\s*/XML[^>]*/Filter", bytes(b)) or re.search(
            rb"/Filter\s*/FlateDecode[^>]*/Type\s*/Metadata", bytes(b)):
        rc.warn("a compressed XMP metadata stream could not be cleaned", "")
    if b"/Encrypt" in b:
        rc.warn("the PDF is encrypted: its properties could not be cleaned", "")
    for who in opt["names"]:
        word = rb"(?<![A-Za-z0-9])" + re.escape(who.encode("utf-8", errors="ignore")) + rb"(?![A-Za-z0-9])"
        if re.search(word, bytes(b), flags=re.I):
            rc.warn("the user name still appears in the PDF (inside page content or a compressed part)", who[:2] + "…")
    _save(path, bytes(b))


# ---- GeoJSON ---------------------------------------------------------------------------------------------------
def _geojson(path, rc, opt):
    import json
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    fields = (opt.get("drop_fields") or {}).get("*", [])
    k = 0
    for f in d.get("features") or []:
        p = f.get("properties") or {}
        for x in fields:
            if x in p:
                del p[x]
                k += 1
    if k:
        for x in fields:
            rc.add("hidden fields", 1, x)
    if "description" in d and isinstance(d["description"], str):
        d["description"] = clean_text(d["description"], rc, "paths in descriptions", opt["names"])
    _save(path, json.dumps(d, ensure_ascii=False))


HANDLERS = {".gpkg": _gpkg, ".shp": _shp, ".dxf": _dxf, ".kml": _kml, ".kmz": _kmz, ".xlsx": _xlsx, ".csv": _csv,
            ".pdf": _pdf, ".geojson": _geojson, ".json": _geojson}


def supported(path):
    return os.path.splitext(path)[1].lower() in HANDLERS


def scrub_file(path, out_path=None, options=None):
    """Clean one file (in place, or into out_path). options: names (extra user names to remove), drop_fields
    ({layer or file stem or "*": [fields]}), drop_tables ([gpkg tables]). -> Receipt"""
    opt = dict(options or {})
    opt["names"] = sorted(set(opt.get("names") or ()) | _who(), key=len, reverse=True)
    ext = os.path.splitext(path)[1].lower()
    fn = HANDLERS.get(ext)
    rc = Receipt(out_path or path)
    if fn is None:
        rc.warn("this kind of file is not cleaned", ext)
    stem = os.path.splitext(os.path.basename(path))[0]
    drop = opt.get("drop_fields") or {}
    if not out_path or os.path.abspath(out_path) == os.path.abspath(path):
        if fn is not None:
            if stem in drop and ext != ".gpkg":
                opt["drop_fields"] = dict(drop, **{"*": sorted(set(drop.get("*", [])) | set(drop[stem]))})
            fn(path, rc, opt)
        return rc
    # a copy: made and cleaned out of sight, then put in place whole; a failure leaves no half-cleaned file
    safe_write.refuse_same([out_path], [path])
    styles = {}
    with safe_write.safe_output(out_path, keep_previous=True) as out:
        _copy(path, out.tmp)
        ostem = os.path.splitext(os.path.basename(out_path))[0]
        if stem in drop:
            key = ostem if ext in (".shp", ".gpkg") else "*"
            opt["drop_fields"] = dict(drop, **{key: sorted(set(drop.get(key, [])) | set(drop[stem]))})
        if fn is not None:
            fn(out.tmp, rc, opt)
        if ext == ".shp":     # a style is not part of the dataset's swap: put beside it afterwards
            folder = os.path.dirname(out.tmp)
            for f in os.listdir(folder):
                if f.lower().endswith((".qml", ".sld")):
                    with open(os.path.join(folder, f), "rb") as fh:
                        styles[f] = fh.read()
                    os.remove(os.path.join(folder, f))
    for f, data in styles.items():
        _save(os.path.join(os.path.dirname(out.path), f), data)
    if out.previous:
        rc.warn("the earlier clean copy was kept as " + os.path.basename(out.previous))
    return rc


def _copy(path, out):
    """``path`` as it is now, at ``out``: a shapefile with its parts, a GeoPackage with the rows still in its log."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".gpkg":
        source = sqlite3.connect(safe_files.sqlite_uri(path), uri=True)
        try:
            target = sqlite3.connect(out)
            try:
                source.backup(target)
                target.execute("PRAGMA journal_mode=DELETE")
            finally:
                target.close()
        finally:
            source.close()
    elif ext == ".shp":
        stem, ostem = os.path.splitext(path)[0], os.path.splitext(out)[0]
        for e in [e for e in safe_write.SHAPEFILE if e != ".shp.xml"] + [".qml", ".sld"]:
            if os.path.isfile(stem + e):
                shutil.copy2(stem + e, ostem + e)
    else:
        shutil.copy2(path, out)
