"""The Photo Strip widget's data (CONTRACT: ``photos``): a few thumbnails of the pictures a layer's features point to.

A thumbnail is a JPEG data URI of at most 320 px a side and 40,000 bytes, made by re-encoding with Qt, so the EXIF and GPS
of the original never leave the computer. Only local picture files are read: a network path or a link is never opened.
"""
import os
import base64

from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt
from qgis.PyQt.QtGui import QImage, QImageReader

MAX_ITEMS = 24
MAX_SIDE = 320
MAX_BYTES = 40_000
MAX_SOURCE = 40_000_000          # a picture file bigger than this is skipped
EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff")
_CACHE = {}
_CACHE_MAX = 96


def _roots(project):
    out = []
    try:
        name = project.fileName()
    except Exception:  # noqa: BLE001
        name = ""
    if name:
        out.append(os.path.dirname(name))
    try:
        from ..field_photos import folders

        got = folders.folder_for(project)
        if got:
            out.append(got)
    except Exception:  # noqa: BLE001 - the Field Photos package may not have it yet
        pass
    return out


def _inside(path, roots):
    real = os.path.normcase(os.path.realpath(path))
    for root in roots:
        base = os.path.normcase(os.path.realpath(root)).rstrip("\\/") + os.sep
        if real.startswith(base):
            return True
    return False


def resolve(value, project, folder=""):
    """The picture file a field value names, or "": not a local picture file, not there, or outside the folders of the
    work (the project's, the field photos', ``folder`` = the layer's). A value typed on a phone or in somebody's data must
    not be able to put any picture of this computer on a page."""
    text = str(value or "").strip().strip('"')
    if not text or len(text) > 600 or "://" in text or text.startswith(("\\\\", "//")):
        return ""
    if not text.lower().endswith(EXTENSIONS):
        return ""
    roots = [r for r in _roots(project) + [folder] if r]
    candidates = [text] if os.path.isabs(text) else [os.path.join(r, text) for r in roots]
    for path in candidates:
        try:
            if _inside(path, roots) and os.path.isfile(path) and os.path.getsize(path) <= MAX_SOURCE:
                return os.path.normpath(path)
        except OSError:
            continue
    return ""


def layer_folder(layer):
    """The folder of a layer's file, "" for a database or a service."""
    try:
        path = layer.source().split("|")[0]
    except AttributeError:
        return ""
    return os.path.dirname(path) if os.path.isfile(path) else ""


def thumbnail(path):
    """A data URI for the picture, or None."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_mtime_ns, st.st_size)
    if key in _CACHE:
        return _CACHE[key]
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > MAX_SIDE:
        k = MAX_SIDE / max(size.width(), size.height())
        reader.setScaledSize(QSize(max(1, round(size.width() * k)), max(1, round(size.height() * k))))
    img = reader.read()
    out = None
    if not img.isNull():
        if max(img.width(), img.height()) > MAX_SIDE:
            img = img.scaled(MAX_SIDE, MAX_SIDE, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        img = img.convertToFormat(QImage.Format.Format_RGB32)
        for quality in (82, 70, 58, 46, 34):
            data = QByteArray()
            buf = QBuffer(data)
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            img.save(buf, "JPEG", quality)
            buf.close()
            if len(data) <= MAX_BYTES:
                out = "data:image/jpeg;base64," + base64.b64encode(bytes(data)).decode("ascii")
                break
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = out
    return out


def compute(comp, w, idx, k, hide):
    """The data of one ``photos`` widget over the row indices ``idx`` of its source."""
    if k:
        return {"hidden": True}
    r = comp.rows(w["source"])
    o = w.get("options") or {}
    field, label = o.get("field"), o.get("label")
    if field not in r.cols or field in hide:
        return {"items": [], "total": 0}
    col = r.cols[field]
    names = r.cols.get(label) if label and label not in hide else None
    limit = max(1, min(int(o.get("limit") or MAX_ITEMS), MAX_ITEMS))
    from .data import clean, is_null

    chosen = [i for i in sorted(idx, key=lambda i: r.fids[i]) if not is_null(col[i]) and str(col[i]).strip()]
    show_pictures = not getattr(comp, "no_thumbs", False)
    folder = layer_folder(comp.project.mapLayer((comp.d.get("sources") or {}).get(w["source"], {}).get("layer")))
    items = []
    for i in chosen[:limit]:
        path = resolve(col[i], comp.project, folder) if show_pictures else ""
        items.append({"fid": r.fids[i], "label": str(clean(names[i]) or "") if names is not None else "",
                      "thumb": thumbnail(path) if path else None})
    return {"items": items, "total": len(chosen)}
