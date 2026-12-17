"""Which runs of Biruni are alive right now.

Two windows of Biruni may be open at once (a wanted feature). What a crashed run leaves behind - the recovery copy of
a temporary map, the edit journal, work folders in the temporary folder - must never be taken for the leftovers of a
dead run while the run that wrote it is still working.

Each run claims a small file ``%APPDATA%/Biruni GIS/autosave/instances/<session>.alive`` and keeps it open for as
long as it lives. Windows refuses to delete a file another process holds open, so another run finds out whether a
marker is alive by trying to delete it: it goes (the run is dead, and the marker was only litter) or it is refused
(the run is alive). A crash leaves a marker nobody holds, which the next run that looks removes.

Nothing here raises: a folder that cannot be written means the run claims nothing, and the other runs then behave as
they always did.
"""
import glob
import os

SUFFIX = ".alive"
_held = {}      # marker path -> the open file


def _session():
    from .edit_journal import SESSION

    return SESSION


def _base(temp_dir=None):
    if temp_dir:
        return temp_dir
    from .autosave import temporary_dir

    return temporary_dir()


def folder(temp_dir=None):
    return os.path.join(_base(temp_dir), "instances")


def marker(session=None, temp_dir=None):
    return os.path.join(folder(temp_dir), (session or _session()) + SUFFIX)


def claim(temp_dir=None, session=None):
    """Mark this run as alive (kept until the process ends or ``release``). True when the marker is held."""
    path = marker(session, temp_dir)
    if path in _held:
        return True
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _held[path] = open(path, "wb")   # not shared for delete: no other process can remove it while this is open
    except OSError:
        return False
    return True


def release(temp_dir=None, session=None):
    """Give the marker up (a clean exit, and tests). It is removed."""
    path = marker(session, temp_dir)
    handle = _held.pop(path, None)
    if handle is not None:
        try:
            handle.close()
        except OSError:
            pass
    try:
        os.remove(path)
    except OSError:
        pass


def _is_alive(path):
    """True when another process holds the marker. A marker nobody holds is removed."""
    if path in _held:
        return True
    try:
        os.remove(path)
    except FileNotFoundError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True     # not sure: assume alive, because keeping too much is the safe side
    return False


def alive(session, temp_dir=None):
    """Whether the run with this session (or the start of its id, as file names carry only 12 characters) is alive."""
    if not session:
        return False
    found = glob.glob(os.path.join(glob.escape(folder(temp_dir)), glob.escape(session) + "*" + SUFFIX))
    return any(_is_alive(p) for p in found)


def others_alive(temp_dir=None):
    """Whether any run of Biruni other than this one is alive."""
    ours = os.path.normcase(marker(None, temp_dir))
    for p in glob.glob(os.path.join(glob.escape(folder(temp_dir)), "*" + SUFFIX)):
        if os.path.normcase(p) != ours and _is_alive(p):
            return True
    return False
