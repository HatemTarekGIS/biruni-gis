"""Replacing a file or a folder without ever being left with nothing (review 12-24, D-01, L02-1, L10-01, G1-03).

The rule of every writer in Biruni: the old result goes only when the new one is complete, checked and in place.

* ``safe_output``: write beside the target, then swap. A failure at any moment leaves the old data as it was.
* ``loaded_sources_inside`` / ``refuse_loaded``: data the open map reads is never replaced under it.
* ``same_data`` / ``refuse_same``: an output is never one of its own inputs.
* ``folder_state`` / ``clear_owned``: a folder is Biruni's only when Biruni's own marker file says so, and only the
  files that marker lists are ever removed.
* ``companions``: the files that belong to one dataset, by an explicit list (never "everything with the same name").
* ``write_small``: an index or a sidecar, written whole or not at all.
"""
import contextlib
import json
import os
import shutil
import uuid

from .i18n import tr

# files that make one dataset together; a style (.qml/.sld) is the user's own and is never replaced with the data
SHAPEFILE = (".shp", ".shx", ".dbf", ".prj", ".cpg", ".qpj", ".sbn", ".sbx", ".qix", ".fix", ".fbn", ".fbx", ".ain",
             ".aih", ".atx", ".ixs", ".mxs", ".crv", ".shp.xml")
TIFF = (".tfw", ".tifw", ".tif.aux.xml", ".tiff.aux.xml", ".tif.ovr", ".tiff.ovr", ".tif.msk", ".tiff.msk")
SQLITE = ("-wal", "-shm", "-journal")
SQLITE_EXT = (".gpkg", ".sqlite", ".db", ".mbtiles")


class OutputInUse(OSError):
    """The output cannot be replaced: the open map reads it, or another program holds it."""


class SameData(ValueError):
    """The output of a tool is one of its inputs."""


# ---- names ---------------------------------------------------------------------------------------------------------
def real(path):
    """One spelling for one file: absolute, links followed, no case (Windows)."""
    return os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(path))))


def data_path(source):
    """The file behind a layer source or a tool output: ``C:/a.gpkg|layername=x``, ``ogr:dbname='C:/a.gpkg' table=...``,
    ``file:///C:/a.csv?...`` -> its path ("" for anything that is not a file: memory, services, databases)."""
    s = str(source or "").strip()
    low = s.lower()
    if low.startswith(("ogr:dbname=", "dbname=")) and ("'" in s or '"' in s):
        q = min((s.find(c), c) for c in "'\"" if c in s)[1]
        rest = s[s.index(q) + 1:]
        s = rest[:rest.index(q)] if q in rest else rest
    elif low.startswith("file:"):
        from urllib.parse import unquote, urlsplit

        u = urlsplit(s)
        s = unquote(u.path)
        s = "//" + u.netloc + s if u.netloc else (s[1:] if len(s) > 2 and s[0] == "/" and s[2] == ":" else s)
    s = s.split("|")[0].strip()
    if not s or "://" in s or low.startswith(("memory:", "temporary_output", "postgres", "postgis:", "wfs", "wms")):
        return ""
    return s if os.path.isabs(s) else ""


def layer_path(layer):
    """The file a map layer reads ("" when it reads none)."""
    from qgis.core import QgsProviderRegistry

    try:
        p = (QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source()) or {}).get("path") or ""
    except Exception:  # noqa: BLE001 - a provider that cannot take its address apart
        p = ""
    return p if p and os.path.isabs(p) else data_path(layer.source())


def companions(path):
    """Every existing file of the dataset at ``path`` (itself first)."""
    stem, ext = os.path.splitext(path)
    ext = ext.lower()
    out = [path] if os.path.lexists(path) else []
    if ext == ".shp":
        more = [stem + e for e in SHAPEFILE if e != ".shp"]
    elif ext in (".tif", ".tiff"):
        more = [stem + e for e in TIFF]
    elif ext in SQLITE_EXT:
        more = [path + e for e in SQLITE]
    else:
        more = [path + ".aux.xml"]
    return out + [p for p in more if os.path.isfile(p)]


def is_inside(path, folder):
    """``path`` is ``folder`` or lies below it."""
    a, b = real(path), real(folder)
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


# ---- the open map ----------------------------------------------------------------------------------------------------
def loaded_sources_inside(path, project=None):
    """The names of the open map's layers that read ``path`` (or a file below it, for a folder or a .gdb)."""
    from qgis.core import QgsProject

    mine = {real(p) for p in companions(path)} | {real(path)}
    names = []
    for layer in (project or QgsProject.instance()).mapLayers().values():
        p = layer_path(layer)
        if p and (real(p) in mine or is_inside(p, path)):
            names.append(layer.name())
    return names


def refuse_loaded(path, project=None):
    """OutputInUse, in the user's words, when the open map reads ``path``."""
    names = loaded_sources_inside(path, project)
    if names:
        raise OutputInUse(tr("{file} is open in this map ({layers}). Choose another name, or remove the layer first. "
                             "Nothing was changed.").format(file=os.path.basename(os.path.normpath(path)),
                                                            layers=", ".join(names[:5])))


# ---- output is not an input --------------------------------------------------------------------------------------------
def _table(source):
    """The table part of an address, or "" for a whole file."""
    s = str(source or "")
    for part in s.split("|")[1:]:
        k, _eq, v = part.partition("=")
        if k.strip().lower() == "layername":
            return v.strip().lower()
    if "table=" in s:
        t = s.split("table=", 1)[1].strip()
        return (t[1:].split('"', 1)[0] if t[:1] == '"' else t.split(" ", 1)[0]).lower()
    return ""


def same_data(output, source):
    """Writing ``output`` would destroy ``source``. A new table beside the source inside one GeoPackage is not that."""
    a, b = data_path(output), data_path(source)
    if not a or not b:
        return False
    if real(a) != real(b) and real(b) not in {real(p) for p in companions(a)} and not (
            os.path.isdir(a) and is_inside(b, a)):
        return False
    ta, tb = _table(output), _table(source)
    return not (ta and tb and ta != tb)


def refuse_same(outputs, inputs):
    """SameData when any output is one of the inputs (addresses or paths)."""
    for o in outputs:
        for i in inputs:
            if same_data(o, i):
                raise SameData(tr("The output {file} is also an input. Choose another name for the output. "
                                  "Nothing was changed.").format(file=os.path.basename(data_path(o))))


# ---- write beside, then swap -------------------------------------------------------------------------------------------
class Output:
    """What ``safe_output`` hands out. ``tmp``: write here. ``path``: where the result is (set after the swap; a
    different name only when the old one was held by another program). ``previous``: the old copy that was kept."""

    def __init__(self, target, tmp):
        self.target, self.tmp = target, tmp
        self.path, self.previous, self.renamed = "", "", False


def _remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.remove(path)


def _swap(pairs, aside):
    """Every (new, final) into place; whatever stood there goes to ``aside``. All or nothing: an error puts it all
    back and is raised again."""
    moved, placed = [], []
    try:
        for old in aside:
            to = aside[old]
            os.rename(old, to)
            moved.append((to, old))
        for new, final in pairs:
            os.rename(new, final)
            placed.append((final, new))
    except OSError:
        for final, new in reversed(placed):
            with contextlib.suppress(OSError):
                os.rename(final, new)
        for to, old in reversed(moved):
            os.rename(to, old)          # an error here must be seen: the old data is in the ``aside`` folder
        raise


def _named(stem, i):
    return stem if i < 2 else f"{stem}_{i}"


def _place(folder, base, parts, i):
    """Final paths of ``parts`` when the dataset's stem gets number ``i``."""
    stem = os.path.splitext(base)[0]
    return [(p, os.path.join(folder, _named(stem, i) + os.path.basename(p)[len(stem):])) for p in parts]


def _keep_previous(folder, base, held):
    """The old parts in ``held`` become "<name> (previous)<ext>", in place of the previous one before."""
    stem = os.path.splitext(base)[0]
    olds = [os.path.join(held, n) for n in os.listdir(held)]
    for i in ("", " 2", " 3", " 4"):
        final = [(p, os.path.join(folder, f"{stem} (previous{i})" + os.path.basename(p)[len(stem):])) for p in olds]
        main = os.path.join(folder, f"{stem} (previous{i})" + os.path.splitext(base)[1])
        try:
            if loaded_sources_inside(main):
                continue
            for p in companions(main):
                _remove(p)
            for p, to in final:
                os.rename(p, to)
            return main
        except OSError:
            continue
    return ""


@contextlib.contextmanager
def safe_output(target, check=None, keep_previous=False, numbered=False, project=None, loaded_ok=False):
    """``with safe_output("D:/x/export.gdb") as out: write(out.tmp)`` -> the result is at ``out.path``.

    The new data is written into a hidden folder beside the target (same disk: the swap is a rename), under the
    target's own file name. ``check(tmp)`` may raise to refuse it. ``keep_previous``: the replaced data stays as
    "<name> (previous)" - for tools that choose the name themselves and never asked. ``numbered``: when another
    program holds the old data, the result gets a numbered name (``out.renamed``) instead of an error.
    Anything wrong: the old data is untouched and nothing new is left behind."""
    target = os.path.abspath(target)
    folder, base = os.path.split(target)
    if not loaded_ok:
        refuse_loaded(target, project)
    os.makedirs(folder, exist_ok=True)
    work = os.path.join(folder, f".biruni_tmp_{uuid.uuid4().hex[:8]}")
    fresh, held = os.path.join(work, "new"), os.path.join(work, "old")
    os.makedirs(fresh)
    os.makedirs(held)
    out = Output(target, os.path.join(fresh, base))
    keep_work = False
    try:
        yield out
        if not os.path.exists(out.tmp):
            raise OSError(tr("{file} was not written.").format(file=base))
        if check is not None:
            check(out.tmp)
        parts = [os.path.join(fresh, n) for n in sorted(os.listdir(fresh))]
        old = companions(target)
        try:
            _swap(_place(folder, base, parts, 1), {p: os.path.join(held, os.path.basename(p)) for p in old})
            out.path = target
        except OSError as e:
            if os.listdir(held):         # the old data could not be put back: never delete it
                keep_work = True
                raise OutputInUse(tr("The old copy of {file} is in {folder}.").format(file=base, folder=held)) from e
            if not numbered:
                raise OutputInUse(tr("{file} is open in another program. Close it and try again. Nothing was "
                                     "changed.").format(file=base)) from e
            stem, ext = os.path.splitext(base)
            i = 2
            while companions(os.path.join(folder, _named(stem, i) + ext)):
                i += 1
            _swap(_place(folder, base, parts, i), {})
            out.path, out.renamed = os.path.join(folder, _named(stem, i) + ext), True
        if keep_previous and os.listdir(held):
            out.previous = _keep_previous(folder, base, held)
            keep_work = bool(os.listdir(held))
    finally:
        if not keep_work:
            shutil.rmtree(work, ignore_errors=True)


def write_small(path, data):
    """``data`` (bytes or text) at ``path``, whole or not at all."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    tmp = f"{path}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


# ---- folders Biruni publishes into ------------------------------------------------------------------------------------
def read_marker(folder, marker):
    """The JSON object in ``folder/marker``, or None."""
    try:
        with open(os.path.join(folder, marker), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError, RecursionError):
        return None


def folder_state(folder, marker, ours):
    """"new" (missing or empty), "ours" (``ours(marker's JSON)`` is true) or "foreign" (somebody's files)."""
    try:
        if not os.listdir(folder):
            return "new"
    except FileNotFoundError:
        return "new"
    d = read_marker(folder, marker)
    try:
        return "ours" if d is not None and ours(d) else "foreign"
    except (KeyError, TypeError, AttributeError, ValueError):
        return "foreign"


def clear_owned(folder, names):
    """Deletes the files ``names`` (relative, from Biruni's own old list) and the folders that became empty. A name
    that leaves the folder is ignored. -> the names that could not be deleted."""
    top, left, dirs = real(folder), [], set()
    for name in names:
        p = os.path.join(folder, *str(name).replace("\\", "/").split("/"))
        if real(p) == top or not is_inside(p, folder) or not os.path.isfile(p):
            continue
        try:
            os.remove(p)
        except OSError:
            left.append(name)
        d = os.path.dirname(p)
        while real(d) != top and is_inside(d, folder):
            dirs.add(d)
            d = os.path.dirname(d)
    for d in sorted(dirs, key=len, reverse=True):
        with contextlib.suppress(OSError):
            os.rmdir(d)                  # only an empty folder goes
    return left
