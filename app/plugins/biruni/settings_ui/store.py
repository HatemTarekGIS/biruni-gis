"""Where a row's value lives, and the only code of the window that reads and writes it.

Rules: reading never writes and never raises. A write is validated first, and happens only when the value differs from
what is in force. Writing the default removes the user's value where that gives the same result. A settings-tree entry
this engine does not have makes the row unavailable, never an error.

What was measured on engine 4.2.3 (both engine copies, one process to write and another to read back):

* Settings tree (``tree``). ``exists()`` is true only for a value in the profile, never for a line of the global
  file, which the engine ignores for these entries. After ``remove()`` it is false and the coded default is read.
  The engine refuses nothing: ``setVariantValue`` returns True for an unknown enum text or a number out of range and
  stores it. So this module validates, and a stored value it does not understand is flagged, not rewritten.
  Values read back from the file are texts ("5", "false") and are converted by the entry's type.
* Plain keys (``plain``). For a key only in the global file ``QgsSettings.contains()`` is true, ``origin()`` says
  global, and the profile's own file does not hold it. So "own" is asked of the profile's file, never of QgsSettings.
  ``QgsSettings.setValue`` does not store a value equal to the one in force, and when the profile already holds a value
  equal to the global one, writing it again removes it; it does store the global value over a different one. The
  default of a plain row is therefore the global file's line when there is one, else the default given here.
* "Changed" = the profile holds a value of its own and that value differs from ``default()``. A value Biruni stores
  at first start equals the default given here, so it does not count.
* Remove or store? The user's value is removed only when the value is both the default and what is read without a user
  value. Where Biruni's default differs from the engine's (snapping on), or the office's from the program's, the default
  is stored: removing it would give the other value.
* Memory copies. ``setNullRepresentation`` and ``setTimeout`` change memory and file together.
  ``QgsApplication.setMaxThreads`` changes memory only: the drawing-cores row also writes ``qgis/max_threads``.

Row kinds and the value's form: BOOL bool; INT int; FLOAT float; CHOICE one of the choices' values; TEXT str (80 at
most); CRS "AUTH:CODE"; CRS_LIST [codes]; COLOUR "#rrggbb" or "#aarrggbb"; SCALES ["1:500"]; FONT a family name
("" = the engine's choice); FOLDER a path ("" = none). A store knows its row because ``model.Row`` binds it.
"""
import math
import re
import unicodedata
from typing import Any, NamedTuple

from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsMessageLog, QgsSettings, QgsSettingsTree
from qgis.PyQt.QtCore import QSettings
from qgis.PyQt.QtGui import QColor, QFontDatabase

from ..i18n import tr
from . import model

TEXT_MAX = 80
FAVOURITES_MAX = 200
SCALES_MAX = 30
CRS_CODE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,20}:[A-Za-z0-9._\-]{1,40}")
COLOUR_CODE = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})")
SCALE = re.compile(r"1:[1-9][0-9]{0,8}")
_STORED_SCALE = re.compile(r"1:[0-9][0-9.,]*")        # what the engine's own window may have stored
# direction marks, embeddings, overrides, isolates and line separators (not the joiners Persian needs)
_DIRECTION = "\u061c\u200e\u200f\u2028\u2029\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
_NONE = object()


class Value(NamedTuple):
    ok: bool        # False: the stored value is not understood (or could not be read); ``value`` is then the default
    value: Any      # the value in force, in the row's form
    raw: Any        # what the profile (or the project) holds; None when it holds nothing
    own: bool       # the profile holds a value of its own


def mapping(table):
    """{our word: the engine's value} -> the ``to``/``back`` pair of ``tree`` and ``plain``:
    ``store.tree("crs", "unknown-crs-behavior", **store.mapping({"ask": "PromptUserForCrs", ...}))``."""
    reverse = {v: k for k, v in table.items()}
    return {"to": table.__getitem__, "back": reverse.__getitem__}


def log(what, exc):
    QgsMessageLog.logMessage(f"{what}: {type(exc).__name__}: {exc}", "Biruni", Qgis.MessageLevel.Warning)


# ---- validation ---------------------------------------------------------------------------------------------------
def _bad_characters(text):
    return any(unicodedata.category(c) in ("Cc", "Cs") or c in _DIRECTION for c in text)


def _crs(value):
    """The code of a system this computer knows, or None."""
    if isinstance(value, QgsCoordinateReferenceSystem):
        value = value.authid()
    if not isinstance(value, str) or not CRS_CODE.fullmatch(value):
        return None
    crs = QgsCoordinateReferenceSystem(value)
    return (crs.authid() or value) if crs.isValid() else None


def _check(row, value, strict, current=()):
    """(ok, value in the row's form, message). ``strict`` is for a value about to be written; a value being read is
    only asked to be understood (a font that is gone or a long list saved by the engine's window is not an error).
    ``current``: the stored list, whose items may stay even when they could not be added today."""
    kind = row.kind
    choose = tr("This value is not one of the choices.")
    if kind == model.BOOL:
        if type(value) is not bool:
            return False, None, tr("This value must be on or off.")
        return True, value, ""
    if kind in (model.INT, model.FLOAT):
        if kind == model.INT:
            if type(value) is not int:
                return False, None, tr("This value must be a whole number.")
        else:
            if type(value) not in (int, float) or not math.isfinite(value):
                return False, None, tr("This value must be a number.")
            value = float(value)
        if row.low is not None and value < row.low:
            return False, None, tr("This value must be at least {n}.").format(n=f"{row.low:g}")
        if row.high is not None and value > row.high:
            return False, None, tr("This value must be at most {n}.").format(n=f"{row.high:g}")
        return True, value, ""
    if kind == model.CHOICE:
        for v, _label in row.choice_list():
            if type(v) is type(value) and v == value:
                return True, v, ""
        return False, None, choose
    if kind == model.TEXT:
        if not isinstance(value, str) or len(value) > TEXT_MAX:
            return False, None, tr("This value must be text of at most {n} characters.").format(n=TEXT_MAX)
        if _bad_characters(value):
            return False, None, tr("This text contains characters that are not allowed.")
        return True, value, ""
    if kind == model.CRS:
        code = _crs(value)
        if code is None:
            return False, None, tr("This coordinate system is not known on this computer.")
        return True, code, ""
    if kind in (model.CRS_LIST, model.SCALES):
        cap = FAVOURITES_MAX if kind == model.CRS_LIST else SCALES_MAX
        if not isinstance(value, (list, tuple)):
            return False, None, tr("This value must be a list of at most {n} items.").format(n=cap)
        items = []
        for item in value:
            if kind == model.CRS_LIST:
                if not isinstance(item, str) or not CRS_CODE.fullmatch(item):
                    return False, None, tr("This coordinate system is not known on this computer.")
                if strict and item not in current:
                    item = _crs(item)
                    if item is None:
                        return False, None, tr("This coordinate system is not known on this computer.")
            else:
                pattern = SCALE if strict else _STORED_SCALE
                if not isinstance(item, str) or not (pattern.fullmatch(item) or item in current):
                    return False, None, tr("This is not a scale of the form 1:500.")
            if item not in items:
                items.append(item)
        if strict and len(items) > max(cap, len(current)):
            return False, None, tr("This value must be a list of at most {n} items.").format(n=cap)
        if strict and kind == model.SCALES and not items:
            return False, None, tr("This setting needs a value.")
        return True, items, ""
    if kind == model.COLOUR:
        if isinstance(value, QColor) and value.isValid():
            value = value.name(QColor.NameFormat.HexArgb if value.alpha() < 255 else QColor.NameFormat.HexRgb)
        if not isinstance(value, str) or not COLOUR_CODE.fullmatch(value):
            return False, None, tr("This is not a colour of the form #rrggbb.")
        return True, value.lower(), ""
    if kind == model.FONT:
        if not isinstance(value, str) or len(value) > TEXT_MAX or _bad_characters(value):
            return False, None, tr("This font is not installed on this computer.")
        if strict and value and value not in QFontDatabase.families():
            return False, None, tr("This font is not installed on this computer.")
        return True, value, ""
    if kind == model.FOLDER:
        if not isinstance(value, str) or len(value) > 1024 or _bad_characters(value):
            return False, None, tr("This folder was not found.")
        if strict and value:
            import os

            if not os.path.isdir(value):
                return False, None, tr("This folder was not found.")
        return True, value, ""
    return False, None, tr("This row has no value to set.")


def validate(row, value):
    """(ok, value in the row's form, message for the user). Writes nothing. Exact types: a truth value is not a
    number and a text is not a number."""
    try:
        return _check(row, value, True)
    except Exception as exc:  # noqa: BLE001 - a hostile value from a file
        log("settings: validate " + str(getattr(row, "id", "")), exc)
        return False, None, tr("This value is not one of the choices.")


def _coerce(row, raw):
    """A value as a settings file gives it (texts) in the row's type; anything else is left for ``_check`` to refuse."""
    kind = row.kind if row is not None else None
    text = raw.strip() if isinstance(raw, str) else None
    if kind == model.BOOL:
        if text is not None and text.lower() in ("true", "false", "1", "0"):
            return text.lower() in ("true", "1")
        if type(raw) is int and raw in (0, 1):
            return bool(raw)
    elif kind == model.INT:
        if text is not None and re.fullmatch(r"-?[0-9]{1,18}", text):
            return int(text)
        if type(raw) is float and raw.is_integer():
            return int(raw)
    elif kind == model.FLOAT and text is not None:
        try:
            return float(text)
        except ValueError:
            pass
    elif kind == model.CHOICE and raw is not None:
        choices = [v for v, _label in row.choice_list()]
        if any(type(v) is type(raw) and v == raw for v in choices):
            return raw
        for v in choices:
            if str(v).lower() == str(raw).lower():
                return v
    elif kind in (model.CRS_LIST, model.SCALES):
        if raw is None or raw == "":
            return []
        if isinstance(raw, str):
            return raw.split(";") if kind == model.CRS_LIST else [raw]
    elif kind in (model.TEXT, model.FONT, model.FOLDER):
        if raw is None:
            return ""
        if type(raw) in (int, float):
            return str(raw)
    elif kind == model.COLOUR and isinstance(raw, QColor):
        return _check(row, raw, False)[1]
    return raw


def same(a, b):
    """Equal values of one form: True is not 1."""
    if type(a) is bool or type(b) is bool:
        return type(a) is type(b) and a == b
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


# ---- the profile's own file ---------------------------------------------------------------------------------------
def _profile():
    """The profile's file alone: QgsSettings would also answer from the global file."""
    return QSettings(QgsSettings().fileName(), QSettings.Format.IniFormat)


def _global(key):
    path = QgsSettings.globalSettingsPath()
    if not path:
        return _NONE
    q = QSettings(path, QSettings.Format.IniFormat)
    return q.value(key) if q.contains(key) else _NONE


# ---- the stores ---------------------------------------------------------------------------------------------------
class Store:
    """``read()``, ``write(value)``, ``default()``, ``reset()``, ``changed()``; also ``available()``, ``key`` (the
    settings key, for ``registry.check`` only) and ``type`` ("tree", "plain", "own", "project")."""
    type = ""

    def __init__(self, default=None, after=None, key=""):
        self.key = key
        self.row = None
        self.rebound = False
        self._default = default
        self._after = after

    def bind(self, row):
        if self.row is not None and self.row is not row and self.row.id != row.id:
            self.rebound = True                 # registry.check reports it
        self.row = row

    # -- what each kind of store gives ----------------------------------
    def available(self):
        return True

    def _read(self):
        raise NotImplementedError

    def _put(self, value):
        raise NotImplementedError

    def _own_default(self):
        """The default without an office file."""
        return self._given()

    def _base(self):
        """What is read when the profile holds nothing; ``_NONE`` when a value cannot be removed."""
        return _NONE

    def _remove(self):
        raise NotImplementedError

    # -- shared ----------------------------------------------------------
    def _given(self):
        value = self._default() if callable(self._default) else self._default
        if value is None or self.row is None:
            return value
        ok, checked, _m = _check(self.row, _coerce(self.row, value), False)
        return checked if ok else value

    def _office(self):
        """The office file's value for this row, when one is in force and valid here."""
        if self.row is None or not self.row.portable or self.row.scope != model.PC:
            return _NONE
        try:
            from . import office_file

            value = office_file.office_value(self.row.id)
            if value is None:
                return _NONE
            ok, checked, _m = _check(self.row, value, True)
            return checked if ok else _NONE
        except Exception as exc:  # noqa: BLE001 - a damaged office record gives the program's default
            log("settings: office value of " + self.row.id, exc)
            return _NONE

    def default(self):
        try:
            office = self._office()
            return self._own_default() if office is _NONE else office
        except Exception as exc:  # noqa: BLE001
            log("settings: default of " + self.key, exc)
            return None

    def read(self):
        try:
            if self.available():
                return self._read()
        except Exception as exc:  # noqa: BLE001 - shown as "not understood", never an error
            log("settings: read " + (self.key or getattr(self.row, "id", "")), exc)
            try:
                own = bool(self.key) and self.type != "project" and _profile().contains(self.key)
            except Exception:  # noqa: BLE001
                own = False
            return Value(False, self.default(), None, own)
        return Value(False, None, None, False)

    def _lax(self, raw, value, own):
        """A read answer for ``value``: flagged, with the default in its place, when it is not understood."""
        if self.row is None:
            return Value(True, value, raw, own)
        ok, checked, _m = _check(self.row, _coerce(self.row, value), False)
        return Value(True, checked, raw, own) if ok else Value(False, self.default(), raw, own)

    def write(self, value):
        """True: the setting was changed. False: nothing was written (refused, unavailable, already in force, or the
        write failed)."""
        try:
            if not self.available():
                return False
            current = self.read()
            if self.row is not None:
                stored = current.value if current.ok and isinstance(current.value, list) else ()
                ok, value, _message = _check(self.row, value, True, stored)
                if not ok:
                    return False
            if current.ok and same(current.value, value):
                return False
            self._store(value)
        except Exception as exc:  # noqa: BLE001
            log("settings: write " + (self.key or getattr(self.row, "id", "")), exc)
            return False
        self._done(value)
        return True

    def _store(self, value):
        base = self._base()
        if base is not _NONE and same(value, base) and same(value, self.default()):
            self._remove()
        else:
            self._put(value)

    def _done(self, value):
        if self._after is not None:
            try:
                self._after(value)
            except Exception as exc:  # noqa: BLE001 - the value is written; only the live follow-up failed
                log("settings: after " + self.key, exc)

    def reset(self):
        """Back to ``default()``: the user's value is removed where that gives the default, else the default is
        written. True when something changed."""
        try:
            if not self.available():
                return False
            default, base = self.default(), self._base()
            if base is not _NONE and (default is None or same(default, base)):
                if not self.read().own:
                    return False
                self._remove()
                self._done(default)
                return True
            return False if default is None else self.write(default)
        except Exception as exc:  # noqa: BLE001
            log("settings: reset " + self.key, exc)
            return False

    def changed(self):
        value = self.read()
        if not value.own or not self.available():
            return False
        return not value.ok or not same(value.value, self.default())


class _Mapped(Store):
    """tree and plain: a stored value with its own form (``to`` from the row's value, ``back`` to it)."""

    def __init__(self, to, back, default, after, key):
        super().__init__(default, after, key)
        self._to = to or (lambda v: v)
        self._back = back

    def _from_engine(self, value):
        """The row's form of an engine value, or _NONE."""
        try:
            value = value if self._back is None else self._back(value)
            if value is None and self.row is not None and self.row.kind not in (model.TEXT, model.FONT, model.FOLDER):
                return _NONE
            if self.row is None:
                return value
            ok, checked, _m = _check(self.row, _coerce(self.row, value), False)
            return checked if ok else _NONE
        except Exception:  # noqa: BLE001 - a text ``back`` does not know
            return _NONE


class TreeStore(_Mapped):
    type = "tree"

    def __init__(self, path, name, to=None, back=None, default=None, after=None):
        super().__init__(to, back, default, after, f"{path}/{name}")
        self.path, self.name = path, name

    def _entry(self):
        node = QgsSettingsTree.treeRoot()
        for part in self.path.split("/"):
            node = node.childNode(part) if node is not None else None
        return node.childSetting(self.name) if node is not None else None

    def available(self):
        try:
            return self._entry() is not None
        except Exception:  # noqa: BLE001 - another engine
            return False

    @staticmethod
    def _typed(entry, raw):
        """The engine's value of the entry's own type; a text it cannot be raises ValueError."""
        kind = type(entry).__name__
        if kind == "QgsSettingsEntryBool":
            if isinstance(raw, str):
                if raw.lower() not in ("true", "false", "1", "0"):
                    raise ValueError("not a truth value")
                return raw.lower() in ("true", "1")
            return bool(raw)
        if kind == "QgsSettingsEntryInteger":
            return int(raw)
        if kind == "QgsSettingsEntryDouble":
            return float(raw)
        if kind == "QgsSettingsEntryStringList":
            if raw is None or raw == "":
                return []
            return [raw] if isinstance(raw, str) else [str(v) for v in raw]
        if kind == "QgsSettingsEntryColor":
            return raw.name() if isinstance(raw, QColor) else str(raw)
        return "" if raw is None else str(raw)

    def _base(self):
        entry = self._entry()
        coded = entry.defaultValueAsVariant()
        value = _NONE
        if coded is not None:
            value = self._from_engine(self._typed(entry, coded))
        if value is _NONE:                  # no coded default: nothing stored means the default given here
            given = self._given()
            value = _NONE if given is None else given
        return value

    def _own_default(self):
        given = self._given()
        if given is not None:
            return given
        base = self._base()
        return None if base is _NONE else base

    def _read(self):
        entry = self._entry()
        if not entry.exists():
            base = self._base()
            return Value(True, self.default() if base is _NONE else base, None, False)
        raw = entry.valueAsVariant()
        try:
            value = self._from_engine(self._typed(entry, raw))
        except (TypeError, ValueError):
            value = _NONE
        if value is _NONE:
            return Value(False, self.default(), raw, True)
        return Value(True, value, raw, True)

    def _put(self, value):
        engine = self._to(value)
        if not self._entry().setVariantValue(engine):
            raise ValueError("the engine refused the value")

    def _remove(self):
        self._entry().remove()


class PlainStore(_Mapped):
    type = "plain"

    def __init__(self, key, kind, default, after=None, to=None, back=None):
        super().__init__(to, back, default, after, key)
        self.kind = kind

    def _shipped(self):
        """The global file's line in the row's form, or _NONE."""
        raw = _global(self.key)
        return _NONE if raw is _NONE else self._from_engine(raw)

    def _base(self):
        value = self._shipped()
        if value is _NONE:
            given = self._given()
            value = _NONE if given is None else given
        return value

    def _own_default(self):
        base = self._base()
        return None if base is _NONE else base

    def _read(self):
        profile = _profile()
        if not profile.contains(self.key):
            return Value(True, self.default() if self._base() is _NONE else self._base(), None, False)
        raw = profile.value(self.key)
        value = self._from_engine(raw)
        if value is _NONE:
            return Value(False, self.default(), raw, True)
        return Value(True, value, raw, True)

    def _put(self, value):
        QgsSettings().setValue(self.key, self._to(value))

    def _remove(self):
        QgsSettings().remove(self.key)


class OwnStore(Store):
    type = "own"

    def __init__(self, get, set_, default, key=""):
        super().__init__(default, None, key)
        self._get, self._set = get, set_

    def _read(self):
        value = self._get()
        profile = _profile() if self.key else None
        stored = bool(profile is not None and profile.contains(self.key))
        raw = profile.value(self.key) if stored else None
        answer = self._lax(raw, value, stored)
        if not self.key:
            answer = answer._replace(own=not answer.ok or not same(answer.value, self.default()))
        return answer

    def _put(self, value):
        self._set(value)


class ProjectStore(Store):
    """The project is trusted: what it holds is never flagged, even a system without a code. ``own`` = it differs
    from the default."""
    type = "project"

    def __init__(self, get, set_, default):
        super().__init__(default, None, "")
        self._get, self._set = get, set_

    def _read(self):
        value = self._get()
        if value is None:
            return Value(False, self.default(), None, False)
        default = self.default()
        return Value(True, value, value, default is not None and not same(value, default))

    def _put(self, value):
        self._set(value)


def tree(path, name, to=None, back=None, default=None, after=None):
    """A settings-tree entry. ``to(row value)`` -> the engine's value, ``back(engine value)`` -> the row's value (the
    engine's value already has the entry's type); ``default`` is Biruni's own, None = the engine's coded one.
    ``after(value)`` follows a successful write or reset. Any ``default`` may be a callable."""
    return TreeStore(path, name, to, back, default, after)


def plain(key, kind, default, after=None, to=None, back=None):
    """A plain QgsSettings key. ``kind``: the row's kind. ``to``/``back`` as in ``tree``."""
    return PlainStore(key, kind, default, after, to, back)


def own(get, set_, default, key=""):
    """A setting of a module: ``get()`` -> the row's value, ``set_(value)``. ``key``: what the module stores, so that
    "changed" knows whether the user chose it (and ``registry.check`` can look at it); the key is never written here."""
    return OwnStore(get, set_, default, key)


def project(get, set_, default):
    """A value of the open project, through its calls. ``get`` and ``set_`` look the project up when called."""
    return ProjectStore(get, set_, default)
