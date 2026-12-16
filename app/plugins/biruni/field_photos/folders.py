"""Which folder the field photos go to: every project can have its own.

In order: this project's folder as this computer remembers it, the one written in the project (only inside the project's
own folder: a project from somebody else must not send photos anywhere else), the one chosen for all projects (older
versions knew only this), and "Field photos" beside the project."""
import json
import os

from qgis.core import QgsProject, QgsSettings

KEY = "biruni/field-photos/"
GLOBAL, BY_PROJECT, USED = KEY + "folder", KEY + "by-project", KEY + "used"
SCOPE, ENTRY = "Biruni", "/field-photos/folder"
KEEP = 300      # projects remembered


def default_folder(project=None):
    home = (project or QgsProject.instance()).homePath()
    if home and os.path.isdir(home):
        return os.path.join(home, "Field photos")
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.join(docs if os.path.isdir(docs) else os.path.expanduser("~"), "Biruni GIS", "Field photos")


def _id(project):
    path = project.fileName()
    return os.path.normcase(os.path.normpath(path)) if path else ""


def _read(key, kind):
    try:
        d = json.loads(QgsSettings().value(key, "") or "null")
    except (TypeError, ValueError):
        d = None
    return d if isinstance(d, kind) else kind()


def _remembered():
    return _read(BY_PROJECT, dict)


def used_folders():
    """Every photo folder there was on this computer and still is: what a backup must hold."""
    known = [*_read(USED, list), *_remembered().values(), QgsSettings().value(GLOBAL, "")]
    return [p for p in dict.fromkeys(os.path.normpath(p) for p in known if isinstance(p, str) and p) if os.path.isdir(p)]


def _note_used(*paths):
    old = [p for p in _read(USED, list) if p not in paths]
    QgsSettings().setValue(USED, json.dumps((old + [p for p in paths if p])[-KEEP:], ensure_ascii=False))


def _inside(home, rel):
    """The folder `rel` of a project when it really is inside the project's own folder, else ""."""
    if not home or not rel or os.path.isabs(rel) or os.path.splitdrive(rel)[0] or rel[0] in "\\/":
        return ""
    root, full = os.path.realpath(home), os.path.realpath(os.path.join(home, rel))
    try:
        ok = os.path.normcase(os.path.commonpath([root, full])) == os.path.normcase(root)
    except ValueError:
        ok = False
    return os.path.normpath(os.path.join(home, rel)) if ok else ""


def own_folder(project=None):
    """The folder this project has for itself, "" when it uses the common one."""
    project = project or QgsProject.instance()
    mine = _remembered().get(_id(project)) if _id(project) else ""
    if isinstance(mine, str) and mine:
        return mine
    return _inside(project.homePath(), str(project.readEntry(SCOPE, ENTRY, "")[0] or "").strip())


def chosen_folder(project=None):
    """own_folder, or the one chosen for all projects; "" when nobody chose any."""
    return own_folder(project) or str(QgsSettings().value(GLOBAL, "") or "")


def folder_for(project=None):
    return chosen_folder(project) or default_folder(project)


def set_folder(path, project=None):
    """A saved project keeps its own folder; without one the choice is for everything, as it always was."""
    project = project or QgsProject.instance()
    pid, path = _id(project), os.path.normpath(path)
    _note_used(os.path.normpath(folder_for(project)), path)
    if not pid:
        QgsSettings().setValue(GLOBAL, path)
        return
    d = _remembered()
    d.pop(pid, None)
    d[pid] = path
    QgsSettings().setValue(BY_PROJECT, json.dumps(dict(list(d.items())[-KEEP:]), ensure_ascii=False))
    home = project.homePath()
    try:
        rel = os.path.relpath(path, home) if home else ""
    except ValueError:      # another drive
        rel = ""
    if _inside(home, rel):
        project.writeEntry(SCOPE, ENTRY, rel.replace("\\", "/"))
    else:
        project.removeEntry(SCOPE, ENTRY)
