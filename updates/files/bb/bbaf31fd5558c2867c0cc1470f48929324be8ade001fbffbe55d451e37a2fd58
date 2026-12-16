"""The photos of a record: which files they are, and small pictures of them.

``collect`` looks at the text fields of one feature (any value that is the path of an existing image, whatever the
field is called, attachment widgets and the ``photo`` field of Biruni's own photo layers included) and at the child features of the project's relations, and returns at most six existing image files.
``decode_work`` runs in a job: it reads each file with a size limit and returns a QImage of at most 320 px (the
pixmap is made on the main thread). ``Cache`` keeps those small pictures, 32 MB at most."""
import os
from collections import OrderedDict

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QImage, QImageReader

from . import links

MAX_PHOTOS = 6
THUMB = 320                     # longest side of a small picture, in pixels
MAX_FILE = 80 * 1024 * 1024     # a bigger file is not decoded
MAX_PIXELS = 100_000_000        # a picture with more pixels is not decoded
CACHE_BYTES = 32 * 1024 * 1024
RELATION_FEATURES = 20
SPLIT = ("\n", ";", "|")


def _pieces(text):
    parts = [text]
    for sep in SPLIT:
        parts = [q for p in parts for q in p.split(sep)]
    return [p.strip() for p in parts if p.strip()][:MAX_PHOTOS]


def _base_dirs(layer=None):
    dirs = [QgsProject.instance().homePath()]
    try:
        if layer is not None:
            src = layer.source().split("|")[0]
            if os.path.isabs(src):
                dirs.append(os.path.dirname(src))
    except Exception:  # noqa: BLE001
        pass
    return [d for d in dirs if d]


def _from_feature(layer, feature, base):
    """[(field name, [paths])] of the existing image files named in the text fields of one feature."""
    out = []
    fields = layer.fields()
    for idx in range(fields.count()):
        name = fields.at(idx).name()
        value = feature.attribute(idx)
        if value is None or not isinstance(value, str) or not value.strip() or len(value) > 4000:
            continue
        if layer.editorWidgetSetup(idx).type() == "Hidden":
            continue
        found = []
        for piece in _pieces(value):
            if links.safe_url(piece) is not None or not links.is_image(piece):
                continue
            path = links.resolve(piece, base)
            if path and os.path.isfile(path):
                found.append(path)
        if found:
            out.append((name, found))
    return out


def collect(layer, feature):
    """([paths], [names of the fields they came from]) for one feature: its own fields first, then its children."""
    paths, names = [], []
    base = _base_dirs(layer)
    try:
        for name, found in _from_feature(layer, feature, base):
            names.append(name)
            paths += found
        if len(paths) < MAX_PHOTOS:
            for rel in QgsProject.instance().relationManager().referencedRelations(layer):
                child = rel.referencingLayer()
                if child is None:
                    continue
                cbase = _base_dirs(child)
                for n, cf in enumerate(rel.getRelatedFeatures(feature)):
                    if n >= RELATION_FEATURES or len(paths) >= MAX_PHOTOS:
                        break
                    for _name, found in _from_feature(child, cf, cbase):
                        paths += found
                if len(paths) >= MAX_PHOTOS:
                    break
    except Exception:  # noqa: BLE001 - a broken relation means fewer photos, not a broken card
        pass
    seen, unique = set(), []
    for p in paths:
        key = os.path.normcase(p)
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique[:MAX_PHOTOS], names


def key_of(path):
    """A cache key that changes when the file does."""
    try:
        st = os.stat(path)
        return f"{os.path.normcase(path)}|{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        return ""


def decode(path):
    """A QImage of at most THUMB pixels on a side, or a null QImage (too big, unreadable or not a picture)."""
    try:
        if not links.is_image(path) or os.path.getsize(path) > MAX_FILE:
            return QImage()
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid():
            if size.width() * size.height() > MAX_PIXELS:
                return QImage()
            if max(size.width(), size.height()) > THUMB:
                reader.setScaledSize(size.scaled(QSize(THUMB, THUMB), Qt.AspectRatioMode.KeepAspectRatio))
        image = reader.read()
        if image.isNull():
            return QImage()
        if max(image.width(), image.height()) > THUMB:
            image = image.scaled(THUMB, THUMB, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        return image
    except Exception:  # noqa: BLE001 - nothing may raise out of a worker
        return QImage()


def decode_work(args, feedback):
    """Job: args is a list of (key, path); returns [(key, QImage)]. Checks for cancel between files."""
    out = []
    for key, path in args:
        if feedback.isCanceled():
            break
        out.append((key, decode(path)))
    return out


class Cache:
    """Small pictures by key, the least recently used dropped first, ``limit`` bytes at most. Main thread only."""

    def __init__(self, limit=CACHE_BYTES):
        self.limit = limit
        self._items = OrderedDict()
        self._bytes = 0

    def get(self, key):
        image = self._items.get(key)
        if image is not None:
            self._items.move_to_end(key)
        return image

    def put(self, key, image):
        if not key:
            return
        old = self._items.pop(key, None)
        if old is not None:
            self._bytes -= old.sizeInBytes()
        self._items[key] = image
        self._bytes += image.sizeInBytes()
        while self._bytes > self.limit and len(self._items) > 1:
            _k, gone = self._items.popitem(last=False)
            self._bytes -= gone.sizeInBytes()

    def bytes(self):
        return self._bytes

    def __len__(self):
        return len(self._items)

    def clear(self):
        self._items.clear()
        self._bytes = 0
