"""Many files into a folder at once, all or nothing (review 12-24, L10-01, L11-03, L17-02).

For the writers that fill a folder which may hold other files (a map service, a portal copy, a parcel delivery):
everything is written into a hidden folder inside the target first, then moved into place. The caller names the old
files that are Biruni's to take away; no other file is touched."""
import contextlib
import os
import shutil
import uuid

from . import safe_write as sw
from .i18n import tr


@contextlib.contextmanager
def staging(folder):
    """A new empty folder inside ``folder`` (same disk: moving out of it is a rename); gone afterwards."""
    work = os.path.join(folder, f".biruni_tmp_{uuid.uuid4().hex[:8]}")
    stage = os.path.join(work, "new")
    os.makedirs(stage)
    try:
        yield stage
    finally:
        held = os.path.join(work, "old")
        # old files that could not be put back are never deleted
        if not (os.path.isdir(held) and os.listdir(held)):
            shutil.rmtree(work, ignore_errors=True)


def _files(folder):
    return [os.path.relpath(os.path.join(root, n), folder).replace(os.sep, "/")
            for root, _dirs, names in os.walk(folder) for n in names]


def files(folder):
    """The files below ``folder``, as relative names with "/"."""
    return sorted(_files(folder))


def _path(folder, rel):
    return os.path.join(folder, *rel.split("/"))


def swap_in(stage, folder, remove=(), project=None):
    """Every file of ``stage`` to the same place in ``folder``. The files it replaces, and the files ``remove``
    (relative names), go away; folders that became empty go too. A file the open map reads, or one another program
    holds, stops everything and ``folder`` stays as it was."""
    from qgis.core import QgsProject

    new = files(stage)
    old = sorted({r for r in list(remove) + new
                  if os.path.isfile(_path(folder, r)) and sw.is_inside(_path(folder, r), folder)})
    used = {}
    for layer in (project or QgsProject.instance()).mapLayers().values():
        p = sw.layer_path(layer)
        if p:
            used[sw.real(p)] = layer.name()
    names = sorted({used[sw.real(_path(folder, r))] for r in old if sw.real(_path(folder, r)) in used})
    if names:
        raise sw.OutputInUse(tr("{file} is open in this map ({layers}). Choose another name, or remove the layer "
                                "first. Nothing was changed.").format(file=os.path.basename(os.path.normpath(folder)),
                                                                      layers=", ".join(names[:5])))
    held = os.path.join(os.path.dirname(stage), "old")
    os.makedirs(held, exist_ok=True)
    made = []
    for rel in new:
        d = os.path.dirname(_path(folder, rel))
        missing = []
        while d and not os.path.isdir(d):
            missing.append(d)
            d = os.path.dirname(d)
        for m in reversed(missing):
            os.mkdir(m)
            made.append(m)
    try:
        sw._swap([(_path(stage, r), _path(folder, r)) for r in new],
                 {_path(folder, r): os.path.join(held, str(i)) for i, r in enumerate(old)})
    except OSError as e:
        for d in reversed(made):
            with contextlib.suppress(OSError):
                os.rmdir(d)
        if os.listdir(held):
            raise sw.OutputInUse(tr("The old copy of {file} is in {folder}.").format(
                file=os.path.basename(os.path.normpath(folder)), folder=held)) from e
        raise sw.OutputInUse(tr("A file in {folder} is open in another program. Close it and try again. Nothing was "
                                "changed.").format(folder=folder)) from e
    shutil.rmtree(held, ignore_errors=True)
    emptied = set()
    for rel in old:
        parts = rel.split("/")[:-1]
        emptied.update("/".join(parts[:i]) for i in range(1, len(parts) + 1))
    for rel in sorted(emptied, key=len, reverse=True):
        with contextlib.suppress(OSError):
            os.rmdir(_path(folder, rel))         # only an empty folder goes
