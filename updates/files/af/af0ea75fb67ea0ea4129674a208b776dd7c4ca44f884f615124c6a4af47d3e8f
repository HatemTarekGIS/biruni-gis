"""Names the command-line tools shipped beside the engine cannot take (review 12-24, G1-01).

Python opens any file. Several tools do not: LibreDWG reads its arguments in the Windows code page (Arabic names
become "?????"), PDAL's COPC writer stops on a name that is not ASCII and takes "#" for a template, and none of them
opens a path longer than 260 characters. A tool gets a plain name instead: a hard link or a copy of the input in a
work folder with a plain path, its output written there and moved to its real place by Python.
"""
import ctypes
import os
import shutil
import tempfile

from .i18n import tr

LONG = 248          # a little under Windows' 260: tools add their own endings
_CHUNK = 8 * 1024 * 1024


class Cancelled(Exception):
    pass


def plain(path, bad=""):
    """A tool can be given ``path`` as it is. ``bad``: characters this tool cannot take."""
    full = os.path.abspath(path)
    return full.isascii() and len(full) < LONG and not any(c in full for c in bad)


def _short(path):
    """The 8.3 spelling of an existing folder (``path`` itself where Windows keeps none)."""
    if os.name != "nt":
        return path
    buf = ctypes.create_unicode_buffer(1024)
    n = ctypes.windll.kernel32.GetShortPathNameW(path, buf, len(buf))
    return buf.value if 0 < n < len(buf) else path


def _bases():
    """Where a work folder may go: the user's own temporary folders first (private), shared ones only when the
    user's name leaves no other choice."""
    temp = tempfile.gettempdir()
    yield temp
    if os.path.isdir(temp):
        yield _short(temp)
    for var, sub in (("LOCALAPPDATA", "Temp"), ("ProgramData", ""), ("PUBLIC", "")):
        root = os.environ.get(var)
        if root:
            yield os.path.join(root, sub) if sub else root
    yield os.environ.get("SystemDrive", "C:") + os.sep


def work_dir(prefix, bad=""):
    """A new empty folder with a plain path that can be written. The caller removes it."""
    for base in _bases():
        if not os.path.isdir(base) or not plain(os.path.join(base, prefix + "xxxxxxxx", "output.copc.laz"), bad):
            continue
        try:
            return tempfile.mkdtemp(prefix=prefix, dir=base)     # made = it can be written
        except OSError:
            continue
    raise OSError(tr("No temporary folder with a plain name can be written. Nothing was changed. Free some space on "
                     "drive C and try again."))


def stage_in(path, folder, name, feedback=None):
    """``path`` under the plain name ``name`` in ``folder``: a hard link (no copy, same disk) or a copy that
    Cancel stops. For reading only: a tool must never write to it."""
    out = os.path.join(folder, name)
    try:
        os.link(path, out)
        return out
    except OSError:
        pass
    with open(path, "rb") as src, open(out, "wb") as dst:
        while True:
            if feedback is not None and feedback.isCanceled():
                raise Cancelled()
            block = src.read(_CHUNK)
            if not block:
                return out
            dst.write(block)


def unstage(path):
    """Removes a staged name (never a failure: the folder goes later anyway)."""
    try:
        os.remove(path)
    except OSError:
        pass


def move(src, dst):
    """The tool's result to its real place, also across disks."""
    try:
        os.replace(src, dst)
    except OSError:
        shutil.move(src, dst)
