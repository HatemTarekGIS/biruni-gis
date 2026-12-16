"""One attribute as something a person reads: the field's human name, its value as plain text in the user's format,
and what kind of thing it is (text, number, date, yes or no, a link, a file). Everything that comes out of a layer
is untrusted: it is cleaned of control and bidi marks here and is only ever shown as plain text, never as rich text."""
import json
import re
from dataclasses import dataclass

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QByteArray, QDate, QDateTime, QTime, QVariant

from ..i18n import tr
from ..ui_kit import fmt, sources
from . import links

LONG = 400                      # a value longer than this is folded behind "Show all"
LIMIT = 20000                   # characters kept of any one value
CTRL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f‪-‮⁦-⁩﻿]")
NUMBER_RE = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")
CODE_NAME_RE = re.compile(r"(?:^|_)(?:id|fid|oid|gid|objectid|code|no|num|number|zip|phone|tel|mobile|ref|serial)$"
                          r"|^(?:id|fid|oid|gid)(?:_|$)|id$", re.IGNORECASE)
FORMATTED_WIDGETS = ("ValueMap", "ValueRelation", "RelationReference", "Enumeration", "List", "KeyValue")
PHOTO_NAMES = ("photo", "photos", "image", "images", "picture", "pictures", "img", "foto", "thumbnail", "attachment")


@dataclass
class Row:
    name: str                   # the field name
    label: str                  # what a person calls it
    text: str                   # plain text, already in the user's format
    kind: str = "text"          # text, number, date, bool, link, path
    target: str = ""            # the address of a link, the file of a path


CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def humanize(name):
    """A field name a person can read: ``owner_id`` becomes "Owner ID", ``landUse`` "Land use". A name that already has
    spaces is left as it is; aliases are used as they are (this is only for a field that has none)."""
    text = str(name).strip()
    if not text or " " in text:
        return text or str(name)
    words = re.sub(r"\s+", " ", CAMEL_RE.sub(" ", text.replace("_", " ").replace("-", " "))).strip().split(" ")
    whole_upper = text.isupper() and len(text) > 3
    out = []
    for w in words:
        if w.lower() == "id":
            out.append("ID")
        elif w.isupper() and len(w) > 1 and not whole_upper:
            out.append(w)                                   # an acronym inside a longer name: GPS, UTM
        else:
            out.append(w.lower() if w.isalpha() else w)
    out[0] = out[0][:1].upper() + out[0][1:]
    return " ".join(out)


def label_of(display_name, field_name):
    """The label of a field: its alias when it has one, else its humanized name."""
    shown = clean(display_name, 200).strip()
    return humanize(field_name) if not shown or shown == field_name else shown


def clean(text, limit=LIMIT):
    """Plain text safe to show: no control or bidi-override characters, lines kept, tabs as spaces."""
    s = str(text).replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    return CTRL_RE.sub("", s)[:limit]


def is_null(value):
    if value is None:
        return True
    if isinstance(value, QVariant):
        return value.isNull()
    return False


def _decimals_of(v):
    text = repr(float(v))
    if "e" in text or "E" in text:
        return 6
    return min(6, len(text.split(".")[1].rstrip("0"))) if "." in text else 0


def number_text(v, kind="float", precision=0, name=""):
    """1,250.5 for a number; a whole number has no decimals; an identifier or a code has no thousands marks."""
    if isinstance(v, bool):
        return tr("Yes") if v else tr("No")
    if kind == "int" or (isinstance(v, int) and kind != "float"):
        if CODE_NAME_RE.search(name or ""):
            return str(int(v))
        return fmt.count(int(v))
    f = float(v)
    if f != f or f in (float("inf"), float("-inf")):
        return str(v)
    if CODE_NAME_RE.search(name or "") and f == int(f):
        return str(int(f))
    decimals = _decimals_of(f)
    if precision in (1, 2):                      # money and the like keep their usual decimals, other fields their own
        decimals = max(decimals, precision)
    return fmt.number(f, decimals)


def date_text(v):
    if isinstance(v, QDateTime):
        if not v.isValid():
            return ""
        t = v.time()
        day = fmt.date(v)
        if t.hour() == 0 and t.minute() == 0 and t.second() == 0:
            return day
        return f"{day} {fmt.isolate(t.toString('HH:mm'))}"
    if isinstance(v, QTime):
        return fmt.isolate(v.toString("HH:mm:ss"))
    return fmt.date(v)


def _plain_text(value):
    if isinstance(value, (list, tuple)):
        if all(isinstance(x, (str, int, float)) and not isinstance(x, bool) for x in value):
            return ", ".join(str(x) for x in value)
        return json.dumps(value, ensure_ascii=False, default=str)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def plain_row(name, label, value, kind="text", precision=0, base_dirs=()):
    """A Row from a Python value and the kind of its field ("int", "float", "date", "bool", "text", "other").
    Returns None for a value that is null or empty (the card folds those)."""
    if is_null(value):
        return None
    if isinstance(value, (QDate, QDateTime, QTime)):
        text = date_text(value)
        return Row(name, label, text, "date") if text else None
    if isinstance(value, bool) or kind == "bool":
        return Row(name, label, tr("Yes") if value else tr("No"), "bool")
    if isinstance(value, (int, float)):
        return Row(name, label, number_text(value, kind, precision, name), "number")
    if isinstance(value, (QByteArray, bytes, bytearray)):
        return Row(name, label, tr("Binary data"), "text")
    text = clean(_plain_text(value))
    if not text.strip():
        return None
    if kind == "date":
        shown = fmt.date(text.strip())
        if shown != text.strip():
            return Row(name, label, shown, "date")
    tag, target = links.classify(text)
    if tag == "link":
        return Row(name, label, text.strip(), "link", target)
    if tag == "path":
        path = links.resolve(target, base_dirs)
        if links.is_openable_path(path):
            return Row(name, label, clean(path.replace("\\", "/").rsplit("/", 1)[-1]), "path", path)
        return Row(name, label, text, "text")
    if kind in ("int", "float") and NUMBER_RE.match(text.strip()):
        return Row(name, label, number_text(float(text), kind, 0, name), "number")
    return Row(name, label, text, "text")


def layer_row(layer, idx, value, base_dirs=(), cache=None):
    """The Row of field ``idx`` of a vector layer, or None (hidden, null or empty). The field's own widget decides
    first: a value map shows its description, a value relation its text, a check box yes or no."""
    field = layer.fields().at(idx)
    setup = layer.editorWidgetSetup(idx)
    wtype = setup.type()
    if wtype == "Hidden":
        return None
    label = label_of(layer.attributeDisplayName(idx), field.name())
    if is_null(value):
        return None
    if wtype == "CheckBox":
        cfg = setup.config()
        on = str(cfg.get("CheckedState", "1")) if cfg.get("CheckedState", "") != "" else "1"
        return Row(field.name(), label, tr("Yes") if (value is True or str(value) == on) else tr("No"), "bool")
    if wtype in FORMATTED_WIDGETS:
        try:
            formatter = QgsApplication.fieldFormatterRegistry().fieldFormatter(wtype)
            text = clean(formatter.representValue(layer, idx, setup.config(), cache, value))
        except Exception:  # noqa: BLE001 - a broken widget configuration falls back to the stored value
            text = ""
        if text.strip():
            return Row(field.name(), label, text, "text")
    return plain_row(field.name(), label, value, sources.kind_of(field), field.precision(), base_dirs)


def feature_row(field, value, base_dirs=()):
    """The Row of an attribute of a feature that has no layer behind it (vector tiles and the like)."""
    return plain_row(field.name(), label_of(field.displayName(), field.name()), value, sources.kind_of(field),
                     field.precision(), base_dirs)


def photo_name(name):
    n = (name or "").lower()
    return n in PHOTO_NAMES or n.startswith(("photo", "image", "picture"))


def fold(text, limit=LONG):
    """(shown text, folded?) of a long value."""
    if len(text) <= limit:
        return text, False
    cut = text[:limit]
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip() + "…", True
