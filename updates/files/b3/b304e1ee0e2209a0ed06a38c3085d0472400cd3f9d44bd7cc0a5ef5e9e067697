"""The office settings file: the portable rows with their values, by row id, never by settings key (lane C).

The file is built from rows only; nothing here lists what the profile holds. An imported file is untrusted: it is
bounded before it is parsed, every value passes ``store.validate`` of its row, and nothing is applied before the user
confirms (``read`` and ``preview`` write nothing).

``biruni/settings/office`` keeps the imported values (they become the rows' defaults); ``biruni/settings/restore``
keeps what a reset or an import is about to change (one level, ``undo_last``).

Besides the interface of the plan: ``render(name)`` (the exact bytes, for the export window), ``office_info()``,
``keep_restore(rows)`` and ``reset(rows)`` (for the window's reset of several rows).
"""
import datetime
import getpass
import json
import os
import platform
import re
from typing import NamedTuple

from qgis.core import QgsProject, QgsSettings

from ..i18n import tr
from ..version import VERSION
from . import model, store

FORMAT = "biruni-office-settings"
FILE_VERSION = 1
MAX_BYTES = 256 * 1024
MAX_ROWS = 300
MAX_DEPTH = 8
OFFICE_KEY = "biruni/settings/office"
RESTORE_KEY = "biruni/settings/restore"
FAVOURITES_ROW = "office.favourites"
_EMPTY_IS_NOTHING = ("office.name", FAVOURITES_ROW)   # an empty value here would only erase the other computer's
_DRIVE = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class Summary(NamedTuple):
    count: int          # rows in the file
    left_out: list      # [(row name, why)]
    data: bytes         # the exact content


class Offer(NamedTuple):
    kind: str           # "office" or "favourites" (the coordinate window's own list)
    path: str
    name: str           # the office's name as the file gives it
    made: str           # "YYYY-MM-DD" or ""
    biruni: str
    items: list         # [(row id, value)] that can be applied
    skipped: list       # [(row name, why)]
    unknown: int        # rows this version does not know


class Applied(NamedTuple):
    done: list          # row ids changed
    unchanged: list     # row ids already in force
    failed: list        # [(row id, why)]


def _rows():
    from . import registry

    return {r.id: r for r in registry.rows()}


# ---- what may not leave, or come in ----------------------------------------------------------------------------------
def _computer_names():
    home = os.path.expanduser("~")
    names = [os.environ.get("USERNAME", ""), os.environ.get("COMPUTERNAME", ""), platform.node(),
             os.path.basename(home.rstrip("\\/"))]
    try:
        names.append(getpass.getuser())
    except Exception:  # noqa: BLE001 - no login name here
        pass
    return [n.casefold() for n in dict.fromkeys(names) if len(n) >= 2], home


def looks_private(text):
    """True for a text that holds a path or an address."""
    return bool(_DRIVE.search(text)) or "\\\\" in text or "://" in text or "@" in text


def _why_private(text, typed=False):
    """Why a text may not be exported, or "". ``typed``: the office's own name, which the user typed to be read by others
    and sees before saving; a Windows user called "office" must not make "Nile Survey Office" impossible."""
    if looks_private(text):
        return tr("It looks like a folder or an address.")
    if typed:
        return ""
    names, home = _computer_names()
    folded = text.casefold()
    if len(home) > 3 and (home.casefold() in folded or home.replace("\\", "/").casefold() in folded):
        return tr("It contains a folder of this computer.")
    for name in names:
        # a short name is only matched as a whole word: "ali" is not in "Alia"
        found = name in folded if len(name) >= 5 else \
            re.search(rf"(?<![^\W_]){re.escape(name)}(?![^\W_])", folded)
        if found:
            return tr("It contains the name of this computer or of its user.")
    return ""


def _strings(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [v for v in value if isinstance(v, str)]
    return []


def _is_user_code(code):
    return isinstance(code, str) and code.upper().startswith("USER:")


# ---- export -----------------------------------------------------------------------------------------------------------
def _collect():
    values, left = {}, []
    for row in _rows().values():
        if not row.portable or row.scope != model.PC or row.kind in (model.DOOR, model.FOLDER):
            continue
        if not row.is_available():
            left.append((row.name, tr("Not available on this computer.")))
            continue
        read = row.store.read()
        if not read.ok or read.value is None:
            left.append((row.name, tr("The saved value is not understood.")))
            continue
        value = read.value
        if row.kind == model.CRS_LIST:
            mine = [c for c in value if _is_user_code(c)]
            if mine:
                left.append((row.name, tr("{n} user-defined systems stay on this computer.").format(n=len(mine))))
            value = [c for c in value if not _is_user_code(c) and store._crs(c) is not None]
        elif row.kind == model.CRS and _is_user_code(value):
            left.append((row.name, tr("A user-defined system means another system on another computer.")))
            continue
        elif row.kind == model.SCALES:
            value = [s for s in value if store.SCALE.fullmatch(s)][:store.SCALES_MAX]
        if row.id in _EMPTY_IS_NOTHING and not value:
            continue
        why = next((w for w in (_why_private(t, row.id == "office.name") for t in _strings(value)) if w), "")
        if why:
            left.append((row.name, why))
            continue
        ok, value, message = store.validate(row, value)
        if not ok:
            left.append((row.name, message))
            continue
        values[row.id] = value
    return values, left


def collect():
    """-> {row id: value in force} of every portable row."""
    return _collect()[0]


def render(name):
    """The whole content of the file, as it will be written. ValueError for a name that may not go into it."""
    name = str(name or "").strip()
    if len(name) > store.TEXT_MAX or store._bad_characters(name):
        raise ValueError(tr("The office name must be at most {n} characters of plain text.").format(n=store.TEXT_MAX))
    why = _why_private(name, True)
    if why:
        raise ValueError(tr("The office name cannot go into the file.") + " " + why)
    values, left = _collect()
    content = {"format": FORMAT, "version": FILE_VERSION, "biruni": VERSION, "office": name,
               "made": datetime.date.today().isoformat(), "rows": values}
    data = (json.dumps(content, ensure_ascii=False, indent=1, allow_nan=False) + "\n").encode("utf-8")
    return Summary(len(values), left, data)


def write(path, name, summary=None):
    """Writes the office file. ``name``: the office's name as typed; ``summary``: what ``render`` returned, to write
    exactly what was shown. -> Summary"""
    summary = summary or render(name)
    part = path + ".part"
    try:
        with open(part, "wb") as f:
            f.write(summary.data)
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return summary


# ---- reading ----------------------------------------------------------------------------------------------------------
def _too_deep(text):
    """Nesting beyond MAX_DEPTH, counted without parsing (brackets inside strings do not count)."""
    depth, inside, escaped = 0, False, False
    for c in text:
        if inside:
            if escaped:
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == '"':
                inside = False
        elif c == '"':
            inside = True
        elif c in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                return True
        elif c in "]}":
            depth -= 1
    return False


def _no_twice(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("a name appears twice")
    return out


def _not_a_number(_text):
    raise ValueError("not a number")


def _load(path):
    bad = tr("This file is not a file of office settings.")
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
    except OSError as exc:
        raise ValueError(tr("The file could not be read.")) from exc
    if len(raw) > MAX_BYTES:
        raise ValueError(tr("This file is too large to be a file of office settings."))
    try:
        text = raw.decode("utf-8-sig")
        if _too_deep(text):
            raise ValueError(bad)
        data = json.loads(text, object_pairs_hook=_no_twice, parse_constant=_not_a_number)
    except (ValueError, RecursionError) as exc:     # UnicodeDecodeError and JSONDecodeError are ValueError
        raise ValueError(bad) from exc
    if not isinstance(data, dict):
        raise ValueError(bad)
    return data


def _shown(value):
    """A short text of the file for the window: plain or nothing."""
    if isinstance(value, str) and len(value) <= store.TEXT_MAX and not store._bad_characters(value) \
            and not looks_private(value):
        return value.strip()
    return ""


def _list_value(row, value, skipped):
    """A system list from a file without the codes this computer does not know. -> the list, or None."""
    if not isinstance(value, list) or len(value) > store.FAVOURITES_MAX or \
            not all(isinstance(c, str) and store.CRS_CODE.fullmatch(c) for c in value):
        skipped.append((row.name, tr("The value is not allowed.")))
        return None
    known = [c for c in value if not _is_user_code(c) and store._crs(c) is not None]
    unknown = [c for c in value if c not in known]
    if unknown:
        skipped.append((row.name, tr("Not known on this computer: {codes}").format(
            codes="\u2066" + ", ".join(unknown[:12]) + ("\u2026" if len(unknown) > 12 else "") + "\u2069")))
    if not value:
        skipped.append((row.name, tr("The list in the file is empty.")))
    return known or None


def _value(row, value, skipped):
    """The row's form of a value from a file, or None (and the reason in ``skipped``)."""
    if row.kind == model.CRS_LIST:
        value = _list_value(row, value, skipped)
        if value is None:
            return None
    elif row.kind == model.CRS and _is_user_code(value):
        skipped.append((row.name, tr("A user-defined system means another system on another computer.")))
        return None
    if any(looks_private(t) for t in _strings(value)):
        skipped.append((row.name, tr("It looks like a folder or an address.")))
        return None
    ok, value, message = store.validate(row, value)
    if not ok:
        skipped.append((row.name, message))
        return None
    if row.kind == model.CRS_LIST:      # this computer's user-defined systems are never in a file, nor lost by one
        value = value + [c for c in row.store.read().value or [] if _is_user_code(c)]
    return value


def read(path):
    """Reads and checks a file without applying anything. -> Offer; ValueError with a message for the user."""
    from ..crs import favourites

    data = _load(path)
    if data.get("format") == favourites.FORMAT:
        return _read_favourites(path, data)
    bad = tr("This file is not a file of office settings.")
    version = data.get("version")
    if data.get("format") != FORMAT or type(version) is not int or version < 1:
        raise ValueError(bad)
    if version > FILE_VERSION:
        raise ValueError(tr("This file was made with a newer version of Biruni."))
    rows = data.get("rows")
    if not isinstance(rows, dict):
        raise ValueError(bad)
    if len(rows) > MAX_ROWS:
        raise ValueError(tr("This file is too large to be a file of office settings."))
    known, items, skipped, unknown = _rows(), [], [], 0
    for row_id, value in rows.items():
        row = known.get(row_id)
        if row is None:
            unknown += 1
        elif not row.portable or row.scope != model.PC or row.kind in (model.DOOR, model.FOLDER):
            skipped.append((row.name, tr("This setting does not travel in an office file.")))
        elif not row.is_available():
            skipped.append((row.name, tr("Not available on this computer.")))
        else:
            value = _value(row, value, skipped)
            if row_id == FAVOURITES_ROW and value is not None:
                now = row.store.read().value or []
                if sorted(now) == sorted(value):
                    value = list(now)          # the same systems in another order is no change
            if value is not None:
                items.append((row_id, value))
    made = data.get("made")
    return Offer("office", path, _shown(data.get("office")),
                 made if isinstance(made, str) and _DATE.fullmatch(made) else "",
                 _shown(data.get("biruni")), items, skipped, unknown)


def _read_favourites(path, data):
    codes = data.get("codes")
    row = _rows().get(FAVOURITES_ROW)
    if not isinstance(codes, list) or row is None or len(codes) > store.FAVOURITES_MAX:
        raise ValueError(tr("This file is not a list of favourite coordinate systems."))
    skipped = []
    have = row.store.read().value or []
    good = [c for c in codes if isinstance(c, str) and store.CRS_CODE.fullmatch(c) and store._crs(c) is not None]
    refused = len(codes) - len(good)
    if refused:
        skipped.append((row.name, tr("{n} entries are not known on this computer.").format(n=refused)))
    new = [c for c in dict.fromkeys(good) if c not in have]
    return Offer("favourites", path, "", "", "", [(FAVOURITES_ROW, list(have) + new)], skipped, 0)


def preview(offer):
    """-> [(row, before, after)]"""
    known = _rows()
    return [(known[i], known[i].store.read().value, value) for i, value in offer.items if i in known]


# ---- the office record ------------------------------------------------------------------------------------------------
def _record():
    """{"name", "date", "values"} of the imported file in force, or None. Reads only, never raises."""
    try:
        raw = QgsSettings().value(OFFICE_KEY, "")
        data = json.loads(raw) if raw else None
        return data if isinstance(data, dict) and isinstance(data.get("values"), dict) else None
    except Exception:  # noqa: BLE001 - a damaged record is no record
        return None


def _set_record(record):
    if record and record.get("values"):
        QgsSettings().setValue(OFFICE_KEY, json.dumps(record, ensure_ascii=False))
    else:
        QgsSettings().remove(OFFICE_KEY)


def office_value(row_id):
    """The value of the office file in force for this row, or None. ``store.default()`` asks it: it reads only,
    never raises and does not ask a store's default."""
    record = _record()
    return None if record is None else record["values"].get(row_id)


def office_info():
    """(name, date of the file) of the imported settings in force, or None."""
    record = _record()
    if record is None:
        return None
    return _shown(record.get("name")), _shown(record.get("date"))


# ---- the restore point ------------------------------------------------------------------------------------------------
def _plain(value):
    return value if isinstance(value, (bool, int, float, str)) or (
        isinstance(value, list) and all(isinstance(v, str) for v in value)) else None


def keep_restore(rows):
    """Remembers what these rows hold now, and the office record, for ``undo_last``. One level."""
    kept = []
    for row in rows:
        if row.store is None or not row.is_available():
            continue
        read = row.store.read()
        kept.append({"id": row.id, "ok": read.ok, "own": read.own, "value": _plain(read.value),
                     "raw": _plain(read.raw)})
    s = QgsSettings()
    s.setValue(RESTORE_KEY, json.dumps({"project": QgsProject.instance().fileName(),
                                        "office": str(s.value(OFFICE_KEY, "") or ""), "rows": kept},
                                       ensure_ascii=False))


def can_undo():
    return bool(QgsSettings().value(RESTORE_KEY, ""))


def _put_back(row, old):
    """-> True when something changed."""
    st = row.store
    now = st.read()
    if now.ok == old["ok"] and now.own == old["own"] and (not now.ok or store.same(now.value, old["value"])):
        return False
    if old["own"] and not old["ok"]:                # it was not understood: put the very text back
        if old["raw"] is None or not st.key or row.scope != model.PC:
            return False
        QgsSettings().setValue(st.key, old["raw"])
        return True
    if old["value"] is not None:
        st.write(old["value"])                      # through the store, so that memory follows
    if row.scope == model.PC:
        if not old["own"]:
            if st.type in ("tree", "plain"):
                st._remove()
            elif st.key:
                QgsSettings().remove(st.key)
            st._done(old["value"])
        elif st.type in ("tree", "plain") and not st.read().own:
            st._put(old["value"])
    return True


def undo_last():
    """Puts back what the last import or reset changed. -> how many rows"""
    s = QgsSettings()
    try:
        data = json.loads(s.value(RESTORE_KEY, "") or "null")
        kept, office, project = data["rows"], data["office"], data["project"]
    except (ValueError, TypeError, KeyError):
        return 0
    if office:
        s.setValue(OFFICE_KEY, office)
    else:
        s.remove(OFFICE_KEY)
    known, count = _rows(), 0
    same_project = project == QgsProject.instance().fileName()
    for old in kept:
        row = known.get(old.get("id"))
        if row is None or row.store is None or (row.scope == model.PROJECT and not same_project):
            continue
        try:
            count += bool(_put_back(row, old))
        except Exception as exc:  # noqa: BLE001 - the others are still put back
            store.log("settings: undo " + row.id, exc)
    s.remove(RESTORE_KEY)
    return count


def reset(rows):
    """Each of these rows back to its default, after a restore point. -> how many changed"""
    rows = [r for r in rows if r.store is not None and r.is_available()]
    keep_restore(rows)
    return sum(bool(r.store.reset()) for r in rows)


# ---- applying ---------------------------------------------------------------------------------------------------------
def apply(offer, ids):
    """Applies the rows with these ids through each row's store. -> Applied"""
    known = _rows()
    chosen = [(known[i], v) for i, v in offer.items if i in ids and i in known]
    done, unchanged, failed = [], [], []
    if not chosen:
        return Applied(done, unchanged, failed)
    keep_restore([row for row, _v in chosen])
    if offer.kind == "favourites":
        from ..crs import favourites

        row = chosen[0][0]
        try:
            (done if favourites.import_file(offer.path) else unchanged).append(row.id)
        except (ValueError, OSError) as exc:
            failed.append((row.id, str(exc)))
        return Applied(done, unchanged, failed)
    record = {"name": offer.name, "date": offer.made, "values": {row.id: v for row, v in chosen}}
    _set_record(record)                  # first: the rows are written against their new defaults
    for row, value in chosen:
        if row.store.write(value):
            done.append(row.id)
            continue
        now = row.store.read()
        if now.ok and store.same(now.value, value):
            unchanged.append(row.id)
        else:
            record["values"].pop(row.id, None)
            failed.append((row.id, store.validate(row, value)[2] or tr("This setting could not be changed.")))
    _set_record(record)
    return Applied(done, unchanged, failed)
