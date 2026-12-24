"""Opening files somebody else made, without letting them use up the disk or the memory of this computer
(security review 12-14, PC-F16).

* ``safe_extract``: a ZIP written below one folder, refusing absolute or ``..`` names, links, too many files, too
  many bytes (counted while writing - the sizes a ZIP declares can lie) and a compression ratio that only a "zip
  bomb" has.
* ``safe_xml_parse``: an XML file or text parsed only when it has no ``<!DOCTYPE`` / ``<!ENTITY`` (no entity can
  expand into gigabytes) and is not larger than a limit.
* ``image_limits``: Pillow and Qt refuse pictures that would need more memory than a photo ever does.

Everything raises ``UnsafeFile`` (a ``ValueError``) with a short English reason; the callers show their own text.
"""
import json
import os
import re
import stat
import warnings
import xml.etree.ElementTree as ET
import xml.parsers.expat
import zipfile
import zlib
from urllib.parse import quote

MAX_TOTAL = 2 * 1024 ** 3
MAX_FILES = 20000
MAX_RATIO = 200
RATIO_FROM = 1024 * 1024        # a small file can compress a lot without being a bomb: the ratio counts from here
XML_MAX_BYTES = 64 * 1024 * 1024
XML_HEAD = 64 * 1024
PIXEL_LIMIT = 80_000_000
QT_ALLOCATION_MB = 512


class UnsafeFile(ValueError):
    """A file that is not opened because of what it asks for (the reason is in the message)."""


def sqlite_uri(path, mode="ro"):
    """The address for ``sqlite3.connect(..., uri=True)``. A path put into ``file:{path}`` as it is breaks at ``#``,
    ``?`` and ``%``: the database then opens empty or not at all, and a backup made from it is empty (L14-01)."""
    p = os.path.abspath(path).replace("\\", "/")
    # a network path keeps its two slashes after an empty host ("file:////server/share"): SQLite refuses a host name
    return "file://" + ("" if p.startswith("/") else "/") + quote(p, safe="/:") + "?mode=" + mode


# ---- ZIP -----------------------------------------------------------------------------------------------------------
def _clean_parts(name):
    """The parts of a ZIP entry name, or None when the name leaves the folder (absolute, a drive, ``..``, a UNC path)."""
    if not name or "\x00" in name:
        return None
    flat = name.replace("\\", "/")
    if flat.startswith("/") or ":" in flat.split("/")[0] or flat.startswith("//"):
        return None
    parts = [p for p in flat.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    return parts


def safe_extract(zip_path, dest, max_total=MAX_TOTAL, max_files=MAX_FILES, max_ratio=MAX_RATIO):
    """Extracts the ZIP at ``zip_path`` into the folder ``dest`` (made when missing); -> the list of relative names
    written. UnsafeFile for a name that leaves ``dest``, a link, more than ``max_files`` entries, more than ``max_total``
    bytes in all, or an entry (a whole archive) that expands more than ``max_ratio`` times. Nothing is left behind
    from a refused archive that was caught by its listing; one caught while writing leaves what was written (the
    callers extract into a folder of their own and remove it)."""
    dest = os.path.abspath(dest)
    try:
        z = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as e:
        raise UnsafeFile("not a ZIP file") from e
    with z:
        infos = z.infolist()
        if len(infos) > max_files:
            raise UnsafeFile(f"more than {max_files} entries")
        plan, seen, declared, packed = [], set(), 0, 0
        for info in infos:
            parts = _clean_parts(info.filename)
            if parts is None:
                raise UnsafeFile(f"a name that leaves the folder: {info.filename!r}")
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise UnsafeFile(f"a link inside the archive: {info.filename!r}")
            key = "/".join(parts).lower()
            if key in seen and not info.is_dir():
                raise UnsafeFile(f"the same name twice: {info.filename!r}")
            seen.add(key)
            if info.is_dir():
                plan.append((parts, info, True))
                continue
            declared += info.file_size
            packed += info.compress_size
            if info.file_size > RATIO_FROM and info.file_size > max_ratio * max(1, info.compress_size):
                raise UnsafeFile(f"{info.filename!r} expands more than {max_ratio} times")
            plan.append((parts, info, False))
        if declared > max_total:
            raise UnsafeFile("it would need more than %d MB" % (max_total // (1024 * 1024)))
        if declared > RATIO_FROM and declared > max_ratio * max(1, packed):
            raise UnsafeFile(f"it expands more than {max_ratio} times")
        os.makedirs(dest, exist_ok=True)
        written, total, names = 0, 0, []
        for parts, info, is_dir in plan:
            target = os.path.abspath(os.path.join(dest, *parts))
            if os.path.commonpath([dest, target]) != dest or target == dest:
                raise UnsafeFile(f"a name that leaves the folder: {info.filename!r}")
            if is_dir:
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            size = 0
            try:
                with z.open(info) as src, open(target, "wb") as out:
                    while True:
                        chunk = src.read(1 << 20)
                        if not chunk:
                            break
                        size += len(chunk)
                        total += len(chunk)
                        if size > info.file_size + 1 or total > max_total:     # the archive lied about its sizes
                            raise UnsafeFile("it is larger than it says")
                        out.write(chunk)
            except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError) as e:
                # a damaged entry, a method this program cannot read, or a password: not an archive to open
                raise UnsafeFile(f"{info.filename!r} is damaged or cannot be read ({e})") from e
            written += 1
            names.append("/".join(parts))
    return names


def read_member(z, name, limit, ratio=MAX_RATIO):
    """Reads one ZIP member after checking its declared size (<= ``limit``) and, when ``ratio`` is set, its
    compression ratio above ``RATIO_FROM``. Raises ``UnsafeFile`` before inflating when over either cap."""
    info = name if isinstance(name, zipfile.ZipInfo) else z.getinfo(name)
    if info.file_size > limit:
        cap = f"{limit // (1024 * 1024)} MB" if limit >= 1024 * 1024 else f"{limit} bytes"
        raise UnsafeFile(f"{info.filename!r} is larger than {cap}")
    if ratio and info.file_size > RATIO_FROM and info.file_size > ratio * max(1, info.compress_size):
        raise UnsafeFile(f"{info.filename!r} expands more than {ratio} times")
    return z.read(info)


# ---- XML ------------------------------------------------------------------------------------------------------------
def _check_xml_head(head):
    """UnsafeFile when the start of an XML document has a DOCTYPE or an ENTITY (in any of the usual encodings)."""
    variants = [head]
    for enc in ("utf-16", "utf-16-le", "utf-16-be", "utf-32"):
        try:
            variants.append(head.decode(enc, "ignore").encode("utf-8"))
        except (UnicodeError, LookupError):
            pass
    for v in variants:
        low = v.lower()
        if b"<!doctype" in low or b"<!entity" in low:
            raise UnsafeFile("it declares entities (<!DOCTYPE)")


class _RootReached(Exception):
    pass


def _check_prolog(data):
    """UnsafeFile for a DOCTYPE or an ENTITY anywhere before the root element, however far (a long comment pushed it
    past the part the text search looks at, L12-18). Only that part is parsed."""
    def declared(*_):
        raise UnsafeFile("it declares entities (<!DOCTYPE)")

    def root(*_):
        raise _RootReached

    parser = xml.parsers.expat.ParserCreate()
    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = declared
    parser.StartElementHandler = root
    try:
        parser.Parse(data, True)
    except (_RootReached, xml.parsers.expat.ExpatError):     # a broken file: the real parse says what is wrong
        pass


# the one declaration every QGIS project file starts with (it has no entities in it)
QGIS_DOCTYPE = re.compile(rb"<!DOCTYPE\s+qgis\s+PUBLIC\s+'http://mrcc\.com/qgis\.dtd'\s+'SYSTEM'\s*>")


def safe_xml_bytes(data, max_bytes=XML_MAX_BYTES, qgis_doctype=False):
    """The root element of the XML ``data`` (bytes or text), refused when it has a DOCTYPE/ENTITY or is too large.
    ``qgis_doctype=True`` lets through the one DOCTYPE line a QGIS project file always has (and nothing else)."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    if len(data) > max_bytes:
        raise UnsafeFile("the XML is larger than %d MB" % (max_bytes // (1024 * 1024)))
    if qgis_doctype:
        data = QGIS_DOCTYPE.sub(b"", data, count=1) if QGIS_DOCTYPE.search(data[:XML_HEAD]) else data
    _check_xml_head(data[:XML_HEAD])
    _check_prolog(data)
    return ET.fromstring(data)


def safe_xml_parse(path, max_bytes=XML_MAX_BYTES, qgis_doctype=False):
    """The root element of the XML file at ``path``; UnsafeFile when it has a DOCTYPE/ENTITY or is
    larger than ``max_bytes``; ET.ParseError for XML that is not well formed."""
    size = os.path.getsize(path)
    if size > max_bytes:
        raise UnsafeFile("the XML file is larger than %d MB" % (max_bytes // (1024 * 1024)))
    with open(path, "rb") as f:
        data = f.read(max_bytes + 1)
    return safe_xml_bytes(data, max_bytes, qgis_doctype)


# ---- pictures --------------------------------------------------------------------------------------------------------
_LIMITS = []


def image_limits():
    """Sets once per process: Pillow's pixel limit (a bigger picture is an error, not a warning) and Qt's allocation
    limit for readers (megabytes). Callers still catch ``DecompressionBombError`` (``bomb_errors()``)."""
    if _LIMITS:
        return
    _LIMITS.append(True)
    try:
        from PIL import Image

        Image.MAX_IMAGE_PIXELS = PIXEL_LIMIT
        warnings.filterwarnings("error", category=Image.DecompressionBombWarning)
    except ImportError:
        pass
    try:
        from qgis.PyQt.QtGui import QImageReader

        QImageReader.setAllocationLimit(QT_ALLOCATION_MB)
    except Exception:  # noqa: BLE001 - a Qt build without it
        pass


def bomb_errors():
    """The exceptions that mean "this picture is too large": (DecompressionBombError, DecompressionBombWarning)."""
    try:
        from PIL import Image

        return (Image.DecompressionBombError, Image.DecompressionBombWarning)
    except ImportError:
        return ()


IMAGE_FORMATS = ("JPEG", "MPO", "PNG", "TIFF", "WEBP", "BMP", "GIF")
_GS_DISABLED = []


def open_image(src):
    """Opens a raster image with Pillow, limited to common photo formats (never EPS/Ghostscript)."""
    image_limits()
    from PIL import Image

    if not _GS_DISABLED:
        _GS_DISABLED.append(True)
        Image.init()
        try:
            from PIL import EpsImagePlugin

            EpsImagePlugin.gs_binary = False
        except ImportError:
            pass
    allowed = tuple(f for f in IMAGE_FORMATS if f in Image.OPEN)
    return Image.open(src, formats=allowed)


def json_for_script(obj, **kw):
    """JSON safe to embed inside an HTML ``<script>`` block (escapes ``<`` so ``</script>`` and ``<!--<script>`` never appear)."""
    kw.setdefault("ensure_ascii", False)
    return json.dumps(obj, **kw).replace("<", "\\u003c")
