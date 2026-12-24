"""Python never loads code from a folder somebody else filled: the opened project's folder, the folder the program
was started in, Documents.

The engine appends the project's folder to ``sys.path`` while it opens the project, so a ``.py`` file sent beside a
project ran as soon as a feature looked for a library of that name. Two lines of defence:

* ``sys.path`` becomes a list that does not take those folders, and ``purge`` cleans it at start and on every
  project signal;
* a finder before Python's own refuses to load a module from them, which covers the time between the engine's
  append and the signal, and every handler that runs before ours.

Standard library only: it is imported before the rest of Biruni.
"""
import contextlib
import functools
import os
import sys
import threading
from importlib.machinery import PathFinder

_project = set()      # folders of every project of this session: the engine never takes them out again
_allowed = []         # folders of a script the user chose to run, only while it runs
_start = set()        # the start folder and Documents


@functools.lru_cache(maxsize=1024)            # asked for every entry at every new import
def _key(path):
    path = os.path.abspath(path)
    if not path.startswith("\\\\"):      # short names and links; a share is not asked (it may not answer)
        try:
            path = os.path.realpath(path)
        except OSError:
            pass
    return os.path.normcase(path)


def _documents():
    found = [os.path.join(os.path.expanduser("~"), "Documents")]
    if os.name == "nt":
        import ctypes

        buf = ctypes.create_unicode_buffer(260)
        if not ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf):    # the real one, even in OneDrive
            found.append(buf.value)
    return found


def _ours():
    """Folders that hold the program and the user's own Python: never touched."""
    roots = [sys.prefix, sys.base_prefix, os.environ.get("OSGEO4W_ROOT"),
             os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the plugins folder (or the update copy)
    core = sys.modules.get("qgis.core")
    if core is not None and core.QgsApplication.instance() is not None:
        profile = core.QgsApplication.qgisSettingsDirPath()
        if profile:
            roots.append(os.path.join(profile, "python"))
    return [_key(r) for r in roots if r]


def _note_project():
    """The folders of the project that is open now. Qt objects are read on the main thread only."""
    core = sys.modules.get("qgis.core")
    if core is None or threading.current_thread() is not threading.main_thread() \
            or core.QgsApplication.instance() is None:
        return
    project = core.QgsProject.instance()
    name = project.fileName()
    for folder in (os.path.dirname(name) if name else "", project.absolutePath(), project.homePath()):
        if folder:
            _project.add(_key(folder))


def is_foreign(entry):
    """True when nothing may be imported from this ``sys.path`` entry."""
    if not isinstance(entry, str):
        return False
    if not os.path.isabs(entry):          # "", "." and every relative entry mean the current folder
        return True
    key = _key(entry)
    if key in (_key(a) for a in _allowed):
        return False
    if key not in _project and key not in _start and key != _key(os.getcwd()):
        return False
    return not any(key == root or key.startswith(root.rstrip("\\/") + os.sep) for root in _ours())


def purge(*_):
    """Take every foreign folder out of ``sys.path``. -> what was taken."""
    _note_project()
    if type(sys.path).__name__ != "_SearchPath":       # at start, or after code that assigned a new list
        sys.path = _SearchPath(sys.path)
    gone = [p for p in sys.path if is_foreign(p)]
    if gone:
        sys.path[:] = [p for p in sys.path if p not in gone]
        for p in gone:
            sys.path_importer_cache.pop(p, None)
    return gone


class _SearchPath(list):
    """``sys.path`` that does not take a foreign folder. The engine runs ``sys.path.remove(old);
    sys.path.append(new)`` at each project: the old one we never let in must not raise there."""

    def append(self, entry):
        _note_project()
        if not is_foreign(entry):
            super().append(entry)

    def insert(self, index, entry):
        _note_project()
        if not is_foreign(entry):
            super().insert(index, entry)

    def remove(self, entry):
        if entry in self or not is_foreign(entry):
            super().remove(entry)


class _Finder:
    """Before ``PathFinder``: the same search without the foreign folders."""

    def find_spec(self, name, path=None, target=None):
        if path is not None:              # a submodule is looked for inside its own package
            return None
        _note_project()
        entries = list(sys.path)
        bad = [p for p in entries if is_foreign(p)]
        if not bad:
            return None
        spec = PathFinder.find_spec(name, [p for p in entries if p not in bad], target)
        if spec is None and PathFinder.find_spec(name, bad, target) is not None:
            raise ModuleNotFoundError(f"{name}: not loaded from a project folder or the start folder", name=name)
        return spec

    def invalidate_caches(self):
        pass


@contextlib.contextmanager
def allowed(folder):
    """The folder of a script the user agreed to run: its own helper files load while it runs."""
    _allowed.append(folder)
    try:
        yield
    finally:
        _allowed.remove(folder)


def install():
    """Once per program run: remember the start folders, put the finder in and clean what is already there."""
    _start.update(_key(f) for f in [os.getcwd(), *_documents()] if f)
    if not any(type(f).__name__ == "_Finder" and type(f).__module__ == __name__ for f in sys.meta_path):
        at = sys.meta_path.index(PathFinder) if PathFinder in sys.meta_path else len(sys.meta_path)
        sys.meta_path.insert(at, _Finder())
    return purge()


def watch(project):
    """Clean again at every change of project. -> the function that undoes it."""
    signals = [getattr(project, n) for n in ("readProject", "fileNameChanged", "homePathChanged", "projectSaved",
                                             "cleared")]
    for signal in signals:
        signal.connect(purge)
    purge()

    def undo():                           # the finder stays: the folders are still on the engine's list
        for signal in signals:
            signal.disconnect(purge)

    return undo
