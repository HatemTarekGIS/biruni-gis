"""What a value in a layer may open, and when: a link only on a click and only http, https or mailto; a path only when
it is an existing file that is not a program. Nothing here runs by itself; the card calls ``open_url`` and
``open_path`` from a click, and checks again at that moment."""
import os
import re

from qgis.PyQt.QtCore import QUrl

SCHEMES = ("http", "https", "mailto")
URL_RE = re.compile(r"^(?:https?://|mailto:)\S{1,2000}$", re.IGNORECASE)
PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/|file:///)", re.IGNORECASE)
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff")
# file types a click may hand to the system's own viewer; scripts, executables and active HTML/SVG stay out
OPENABLE = frozenset(IMAGE_EXT) | frozenset({
    ".pdf", ".txt", ".csv",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp", ".rtf",
    ".dwg", ".dxf", ".dgn", ".kml", ".kmz", ".gpx", ".geojson", ".gpkg", ".shp",
    ".mp3", ".mp4", ".wav", ".mov", ".avi",
    ".zip", ".7z", ".rar"})
MAX_PATH = 520


def classify(text):
    """("link", url), ("path", text) or ("", "") for a value that is text. A path is only a candidate here."""
    s = (text or "").strip()
    if not s or "\n" in s or " " in s:
        return "", ""
    if URL_RE.match(s):
        return ("link", s) if safe_url(s) is not None else ("", "")
    if len(s) <= MAX_PATH and PATH_RE.match(s):
        return "path", s
    return "", ""


def safe_url(text):
    """A QUrl for text that is a plain http, https or mailto address, else None."""
    s = (text or "").strip()
    if not s or len(s) > 2000 or any(ord(c) < 32 or ord(c) == 127 for c in s):
        return None
    url = QUrl(s, QUrl.ParsingMode.StrictMode)
    if not url.isValid() or url.scheme().lower() not in SCHEMES:
        return None
    if url.scheme().lower() != "mailto" and not url.host():
        return None
    return url


def is_image(path):
    return os.path.splitext(path or "")[1].lower() in IMAGE_EXT


def server_of(path):
    """The computer a network path names ("\\\\office\\maps\\a.jpg" -> "office"), or "" for a path of this computer."""
    p = (path or "").replace("/", "\\")
    return p[2:].split("\\")[0].lower() if p.startswith("\\\\") else ""


def resolve(path, base_dirs=()):
    """The absolute form of a stored path ("file:///" removed, relative names tried under each base folder), or "".

    Looking at a file on another computer makes Windows sign in to it with the user's name and password hash, so a
    network path that a layer brought is followed only on a server the project or the layer itself is on."""
    p = (path or "").strip()
    if p.lower().startswith("file:///"):
        p = QUrl(p).toLocalFile()
    if not p or "\x00" in p or len(p) > MAX_PATH:
        return ""
    server = server_of(p) or server_of(os.path.normpath(p))
    if server and server not in {server_of(b) for b in base_dirs if b}:
        return ""
    if os.path.isabs(p) or server:
        return os.path.normpath(p)
    for base in base_dirs:
        if base:
            cand = os.path.normpath(os.path.join(base, p))
            if os.path.exists(cand):
                return cand
    return ""


def _openable_name(path):
    name = os.path.basename(path or "")
    if not name or name != name.rstrip(". ") or (os.name == "nt" and ":" in name):
        return False
    return os.path.splitext(name)[1].lower() in OPENABLE


def is_runnable(path):
    """True when ``path`` is not on the allowlist of file types Biruni opens directly."""
    if not _openable_name(path):
        return True
    if os.name != "nt":
        try:
            return os.access(path, os.X_OK)
        except OSError:
            return True
    return False


def is_openable_path(path):
    """True for an existing file whose type is on the OPENABLE allowlist."""
    try:
        return bool(path) and len(path) <= MAX_PATH and os.path.isfile(path) and not is_runnable(path)
    except (OSError, ValueError):
        return False


def open_url(text):
    """Opens an http, https or mailto address in the system's program. Only from a click. Returns True when opened."""
    url = safe_url(text)
    if url is None:
        return False
    from qgis.PyQt.QtGui import QDesktopServices

    return bool(QDesktopServices.openUrl(url))


def open_path(path):
    if not is_openable_path(path):
        return False
    from qgis.PyQt.QtGui import QDesktopServices

    return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(path)))
