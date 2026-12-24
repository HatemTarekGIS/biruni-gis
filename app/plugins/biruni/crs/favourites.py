"""Favourite coordinate systems of this computer, and the file that carries them to another one."""
import json
import os

from qgis.core import QgsCoordinateReferenceSystem, QgsSettings

from ..i18n import tr

KEY = "biruni/crs/favourites"
FORMAT = "biruni-crs-favourites"
MAX = 200
MAX_BYTES = 200_000


def load():
    """[authority:code], in the order they were added."""
    value = QgsSettings().value(KEY, "")
    return [c for c in str(value or "").split(";") if c]


def _save(codes):
    QgsSettings().setValue(KEY, ";".join(codes[:MAX]))


def is_favourite(code):
    return code in load()


def toggle(code):
    """-> True when it is a favourite now."""
    codes = load()
    if code in codes:
        codes.remove(code)
        _save(codes)
        return False
    codes.append(code)
    _save(codes)
    return True


def export(path):
    """Writes the list to ``path``. -> how many."""
    codes = load()
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"format": FORMAT, "codes": codes}, f, ensure_ascii=False, indent=1)
    return len(codes)


def import_file(path):
    """Adds the systems of a file to the list; nothing is removed. -> how many were added. Raises ValueError for a
    file that is not such a list."""
    bad = tr("This file is not a list of favourite coordinate systems.")
    if os.path.getsize(path) > MAX_BYTES:
        raise ValueError(bad)
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValueError(bad) from e
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("codes"), list):
        raise ValueError(bad)
    codes, added = load(), 0
    for code in data["codes"][:MAX]:
        if not isinstance(code, str) or ":" not in code or ";" in code or code in codes:
            continue
        if QgsCoordinateReferenceSystem(code).isValid():
            codes.append(code)
            added += 1
    _save(codes)
    return added
