"""Project doctor: broken data paths, "where is this data used?", renaming a project folder safely, and a
health summary of the open project.

Pure functions here (testable without the interface); the dialog is in project_doctor_dialog.py.
"""
import os
import re
import shutil
import tempfile
import time
import xml.etree.ElementTree as ET
from xml.sax import saxutils
import zipfile

from qgis.core import (Qgis, QgsApplication, QgsLayoutItemLabel, QgsLayoutItemLegend, QgsLayoutItemPicture,
                       QgsLayoutItemScaleBar, QgsProject, QgsProviderRegistry, QgsRenderContext,
                       QgsRuleBasedLabeling, QgsSettings, QgsVectorLayer, QgsVectorLayerSimpleLabeling)

from . import safe_files
from .dead_places import real
from .i18n import tr

SKIP_DIRS = {".history", "$recycle.bin", "system volume information", "node_modules", ".git", "__pycache__",
             "appdata", "windows", "program files", "program files (x86)", "programdata"}
MAX_INDEX = 400_000          # files indexed per search
BIG_FEATURES = 500_000
BIG_RASTER_PIXELS = 100_000_000
DATASET_DIRS = (".gdb",)     # folders that are datasets in their own right


class RenameError(Exception):
    pass


# ---- layer sources ----------------------------------------------------------------------------------
def source_parts(layer):
    try:
        return QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source())
    except Exception:  # noqa: BLE001
        return {}


def source_path(layer):
    return source_parts(layer).get("path") or ""


def is_broken(layer):
    path = source_path(layer)
    if path and not os.path.exists(path):
        return True
    return not layer.isValid() and bool(path)


def broken_layers(project=None):
    project = project or QgsProject.instance()
    out = []
    for lyr in project.mapLayers().values():
        if is_broken(lyr):
            out.append({"layer": lyr, "id": lyr.id(), "name": lyr.name(), "path": real(source_path(lyr)),
                        "provider": lyr.providerType()})
    return sorted(out, key=lambda b: b["name"].lower())


def with_path(layer, new_path):
    """The layer's source with its file replaced by ``new_path`` (keeps |layername=, options …)."""
    reg = QgsProviderRegistry.instance()
    parts = dict(source_parts(layer))
    parts["path"] = new_path
    return reg.encodeUri(layer.providerType(), parts)


def fix_layer(layer, new_path):
    """Point a layer to its data at ``new_path``; the style and settings are kept. True when it loads."""
    layer.setDataSource(with_path(layer, new_path), layer.name(), layer.providerType())
    if layer.isValid():
        layer.triggerRepaint()
    return layer.isValid()


# ---- searching for moved files -----------------------------------------------------------------------
def _norm(p):
    return os.path.normcase(os.path.abspath(p))


def build_index(folders, max_files=MAX_INDEX, should_stop=None):
    """file name (lower case) -> paths, for every file and .gdb folder under ``folders``."""
    index, n = {}, 0
    for top in folders:
        if not top or not os.path.isdir(top):
            continue
        stack = [top]
        while stack:
            d = stack.pop()
            if should_stop and should_stop():
                return index
            try:
                entries = list(os.scandir(d))
            except OSError:
                continue
            for e in entries:
                name = e.name.lower()
                try:
                    if e.is_dir(follow_symlinks=False):
                        if name.endswith(DATASET_DIRS):
                            index.setdefault(name, []).append(e.path)
                        elif name not in SKIP_DIRS and not name.startswith("."):
                            stack.append(e.path)
                        continue
                except OSError:
                    continue
                index.setdefault(name, []).append(e.path)
                n += 1
                if n >= max_files:
                    return index
    return index


def _tail_score(old, cand):
    """How many trailing path parts two paths share (data/roads/x.shp vs …/data/roads/x.shp = 3)."""
    a = [p.lower() for p in re.split(r"[\\/]+", old) if p]
    b = [p.lower() for p in re.split(r"[\\/]+", cand) if p]
    k = 0
    while k < min(len(a), len(b)) and a[-1 - k] == b[-1 - k]:
        k += 1
    return k


def candidates(old_path, index, moved_dirs=None):
    """Possible new places of a missing file, best first."""
    name = os.path.basename(old_path.rstrip("\\/")).lower()
    found = [p for p in index.get(name, []) if _norm(p) != _norm(old_path)]
    moved_dirs = moved_dirs or {}
    old_dir = _norm(os.path.dirname(old_path))

    def key(p):
        in_moved = 1 if old_dir in moved_dirs and _norm(os.path.dirname(p)) == moved_dirs[old_dir] else 0
        return (-in_moved, -_tail_score(old_path, p), len(p))

    return sorted(found, key=key)


def suggest_fixes(broken, folders, index=None):
    """For each broken layer: the best new path (or None) and the alternatives. Once one layer of a folder is
    found, the others of the same old folder are looked for in the same new folder first."""
    index = index if index is not None else build_index(folders)
    moved = {}
    out = []
    # layers whose file name is unique in the index first: they teach where folders went
    order = sorted(broken, key=lambda b: len(index.get(os.path.basename(b["path"].rstrip("\\/")).lower(), [])))
    for b in order:
        cands = candidates(b["path"], index, moved)
        best = cands[0] if cands else None
        if best:
            moved.setdefault(_norm(os.path.dirname(b["path"])), _norm(os.path.dirname(best)))
        out.append(dict(b, best=best, alternatives=cands[1:6]))
    return sorted(out, key=lambda f: f["name"].lower())


def fix_all(fixes):
    """Apply the chosen paths; returns (fixed, failed) lists of layer names."""
    fixed, failed = [], []
    for f in fixes:
        target = f.get("choice") or f.get("best")
        if not target:
            continue
        (fixed if fix_layer(f["layer"], target) else failed).append(f["name"])
    return fixed, failed


# ---- where is this data used? -------------------------------------------------------------------------
def project_files(folders, include_history=False, max_files=20000):
    out = []
    for top in folders:
        if not top or not os.path.isdir(top):
            continue
        for root, dirs, files in os.walk(top):
            dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS - ({".history"} if include_history else set())
                       and not d.lower().endswith(".gdb")]
            for f in files:
                fl = f.lower()
                if fl.endswith((".qgz", ".qgs")) and ".autosave." not in fl:
                    out.append(os.path.join(root, f))
                    if len(out) >= max_files:
                        return out
    return out


def read_project_xml(path):
    """The project XML (text) of a .qgs or .qgz file, read-only."""
    if path.lower().endswith(".qgz"):
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".qgs")]
            if not names:
                return ""
            return safe_files.read_member(z, names[0], 512 * 1024 * 1024, ratio=None).decode("utf-8", "replace")
    if os.path.getsize(path) > 512 * 1024 * 1024:
        raise safe_files.UnsafeFile("the project file is larger than 512 MB")
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def resolve(path, project_path):
    """Absolute path of a data source path written in a project (relative ones start with ./ or ../).
    Copies kept in a project's .history are relative to the project folder, not to the copy."""
    path = path.strip()
    if path.startswith(("./", "../", ".\\", "..\\")):
        base = os.path.dirname(project_path)
        if os.path.basename(os.path.dirname(base)).lower() == ".history":
            base = os.path.dirname(os.path.dirname(base))
        return os.path.abspath(os.path.join(base, path))
    return path


def project_layers(project_path):
    """(layer name, provider, data source, file path) of every layer in a project file."""
    try:
        text = read_project_xml(project_path)
        root = safe_files.safe_xml_bytes(text, qgis_doctype=True)
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError, safe_files.UnsafeFile):
        return []
    out = []
    for ml in root.iter("maplayer"):
        src = (ml.findtext("datasource") or "").strip()
        name = (ml.findtext("layername") or "").strip()
        provider = (ml.findtext("provider") or "").strip()
        file_part = src.split("|")[0]
        if provider in ("delimitedtext", "gpx", "spatialite", "virtual") or file_part.startswith("file:"):
            m = re.search(r"(?:file:/{0,3})?([A-Za-z]:[\\/][^?|\"]+|\.{1,2}[\\/][^?|\"]+)", src)
            file_part = m.group(1) if m else file_part
            if provider == "spatialite":
                m = re.search(r"dbname='([^']+)'", src)
                file_part = m.group(1) if m else file_part
        path = resolve(file_part, project_path) if file_part else ""
        out.append({"name": name, "provider": provider, "source": src, "path": path})
    return out


def _same_dataset(path, target):
    a, b = _norm(path), _norm(target)
    if a == b:
        return True
    sa, ea = os.path.splitext(a)
    sb, eb = os.path.splitext(b)
    shp = {".shp", ".shx", ".dbf", ".prj", ".cpg", ".qix", ".crv"}
    return ea in shp and eb in shp and sa == sb


def where_used(target, folders, include_history=False, should_stop=None):
    """Projects under ``folders`` that use the file, or anything inside the folder, ``target``."""
    target = os.path.abspath(target.split("|")[0])
    tnorm = _norm(target)
    is_dir = os.path.isdir(target) or target.lower().endswith(".gdb")
    hits = []
    for proj in project_files(folders, include_history):
        if should_stop and should_stop():
            break
        for lyr in project_layers(proj):
            if not lyr["path"]:
                continue
            p = _norm(lyr["path"])
            if (is_dir and (p == tnorm or p.startswith(tnorm.rstrip("\\/") + os.sep))) or \
                    (not is_dir and _same_dataset(lyr["path"], target)):
                hits.append({"project": proj, "layer": lyr["name"], "source": lyr["source"]})
    return hits


# ---- renaming a project folder ------------------------------------------------------------------------
def _xml(text):
    """``text`` as QGIS writes it in the project file."""
    return saxutils.escape(text, {'"': "&quot;"})


def _spellings(text):
    """The ways ``text`` can stand in the project file."""
    out = [saxutils.escape(text), _xml(text), saxutils.escape(text, {'"': "&quot;", "'": "&apos;"})]
    if "&" not in text and "<" not in text:
        out.append(text)
    return list(dict.fromkeys(out))


def rewrite_project_xml(text, old_root, new_root, old_stem, new_stem):
    """Point the project at its renamed folder and database; also renames the title when it was the name."""
    def repl_root(s, a, b):
        for variant in {a, a.replace("\\", "/"), a.replace("/", "\\")}:
            for written in _spellings(variant):
                s = re.sub(re.escape(written) + r"(?=[\\/\"'|<?]|&(?!amp;)|$)",
                           lambda _m: _xml(b.replace("\\", "/")), s, flags=re.IGNORECASE)
        return s

    if old_root and new_root and _norm(old_root) != _norm(new_root):
        text = repl_root(text, os.path.abspath(old_root), os.path.abspath(new_root))
    if old_stem != new_stem:
        new = _xml(new_stem)
        old = "(?:" + "|".join(re.escape(w) for w in _spellings(old_stem)) + ")"
        gp = old + r"\.gpkg(?=[|\"'<&?]|%7C|$)"
        text = re.sub(r"(\./|\.\\)" + gp, lambda m: m.group(1) + new + ".gpkg", text, flags=re.IGNORECASE)
        if new_root:
            root = os.path.abspath(new_root).replace("\\", "/")
            base = "(?:" + "|".join(re.escape(w) for w in _spellings(root)) + ")/"
            text = re.sub("(" + base + ")" + gp, lambda m: m.group(1) + new + ".gpkg", text, flags=re.IGNORECASE)
        text = re.sub("<title>" + old + "</title>", lambda _m: f"<title>{new}</title>", text)
        text = re.sub('projectname="' + old + '"', lambda _m: f'projectname="{new}"', text)
    return text


def _parses(data):
    try:
        safe_files.safe_xml_bytes(data, qgis_doctype=True)
    except (ET.ParseError, safe_files.UnsafeFile):
        return False
    return True


def rewrite_qgz(path, old_root, new_root, old_stem, new_stem, out_path=None):
    """Rewrite a .qgz (zip) with the new paths; members <old>.qgs/.qgd become <new>.qgs/.qgd."""
    out_path = out_path or path
    fd, tmp = tempfile.mkstemp(suffix=".qgz", dir=os.path.dirname(out_path))
    os.close(fd)
    try:
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                stem, ext = os.path.splitext(item.filename)
                name = (new_stem + ext) if stem == old_stem else item.filename
                if ext.lower() == ".qgs":
                    new = rewrite_project_xml(data.decode("utf-8"), old_root, new_root, old_stem,
                                              new_stem).encode("utf-8")
                    if _parses(data) and not _parses(new):     # never replace a project with one that cannot open
                        raise RenameError(tr("The project file could not be rewritten for the new name."))
                    data = new
                zout.writestr(name, data)
        os.replace(tmp, out_path)
        if os.path.abspath(out_path) != os.path.abspath(path) and os.path.exists(path):
            os.remove(path)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def check_name(name):
    name = (name or "").strip()
    if not name or re.search(r'[\\/:*?"<>|]', name) or name.strip(" .") != name or name.upper() in (
            "CON", "PRN", "AUX", "NUL") or re.fullmatch(r"(COM|LPT)\d", name.upper()):
        raise RenameError(tr("This name cannot be used for a folder: {n}").format(n=name))
    return name


def _belongs(name, stem):
    """True for a file Biruni or QGIS made as part of the project ``stem``: a data file that only shares the name
    (<stem>.shp, <stem>.tif, <stem>.geojson ...) is the user's, and the project points at it by that name."""
    if not name.lower().startswith(stem.lower() + "."):
        return False
    rest = name[len(stem) + 1:].lower()
    return bool(re.fullmatch(r"(qgz~?|qgd|(gpkg|activity\.sqlite)(-wal|-shm|-journal|\.aux\.xml)?"
                             r"|autosave\.(qgz|json|memory(\.[0-9-]+)?\.gpkg(-wal|-shm|-journal)?))", rest))


def rename_project_files(qgz, new_name, check_locks=True, keep_backup=False):
    """Rename a closed project: its folder (when the folder carries the project name), <Name>.qgz,
    <Name>.gpkg and their companions, the copies in the project history, and the paths inside the
    project files. Returns the new .qgz path. Everything done is undone if a step fails."""
    new_name = check_name(new_name)
    qgz = os.path.abspath(qgz)
    if not os.path.exists(qgz):
        raise RenameError(tr("The project file was not found: {p}").format(p=qgz))
    old_root = os.path.dirname(qgz)
    old_stem = os.path.splitext(os.path.basename(qgz))[0]
    if new_name == old_stem:
        return qgz
    folder_project = os.path.basename(old_root) == old_stem
    new_root = os.path.join(os.path.dirname(old_root), new_name) if folder_project else old_root
    if folder_project and os.path.exists(new_root) and _norm(new_root) != _norm(old_root):
        raise RenameError(tr("A folder with this name already exists: {p}").format(p=new_root))
    companions = [f for f in os.listdir(old_root) if _belongs(f, old_stem)]
    if not folder_project and new_name.lower() != old_stem.lower():   # capitals only: the same files
        for f in companions:
            if os.path.exists(os.path.join(old_root, new_name + f[len(old_stem):])):
                raise RenameError(tr("A file with this name already exists: {p}").format(p=new_name + f[len(old_stem):]))
    if check_locks:
        from .file_locks import processes_using

        files = [os.path.join(old_root, f) for f in companions]
        procs = processes_using(files) or []
        if procs:
            names = ", ".join(sorted({p["app"] or p["name"] for p in procs}))
            raise RenameError(tr("The project is still open in: {n}. Close it there first.").format(n=names))

    done = []  # (undo callable)
    try:
        if folder_project:
            os.rename(old_root, new_root)
            done.append(lambda: os.rename(new_root, old_root))
        root = new_root
        for f in sorted(companions):
            src = os.path.join(root, f)
            dst = os.path.join(root, new_name + f[len(old_stem):])
            if os.path.exists(src):
                os.rename(src, dst)
                done.append(lambda s=src, d=dst: os.rename(d, s))
        new_qgz = os.path.join(root, new_name + ".qgz")
        backup = new_qgz + ".rename-backup"
        shutil.copy2(new_qgz, backup)
        done.append(lambda: shutil.copy2(backup, new_qgz))
        rewrite_qgz(new_qgz, old_root, new_root, old_stem, new_name)
        qa = os.path.join(root, new_name + ".autosave.qgz")
        if os.path.exists(qa):
            try:
                rewrite_qgz(qa, old_root, new_root, old_stem, new_name)
            except (OSError, zipfile.BadZipFile, RenameError):
                pass
        recovery = os.path.join(root, ".biruni", "recovery")      # unsaved edits a crash left follow the project
        if os.path.isdir(recovery):
            journal = re.escape(old_stem) + r"(\.[0-9a-f]+\.journal\.sqlite(-wal|-shm|-journal)?)"
            for f in os.listdir(recovery):
                m = re.fullmatch(journal, f, re.IGNORECASE)
                if m:
                    src, dst = os.path.join(recovery, f), os.path.join(recovery, new_name + m.group(1))
                    os.rename(src, dst)
                    done.append(lambda s=src, d=dst: os.rename(d, s))
        hist = os.path.join(root, ".history")
        if os.path.isdir(hist):
            for v in os.listdir(hist):
                vd = os.path.join(hist, v)
                if not os.path.isdir(vd):
                    continue
                for f in os.listdir(vd):
                    if _belongs(f, old_stem):
                        dst = os.path.join(vd, new_name + f[len(old_stem):])
                        os.rename(os.path.join(vd, f), dst)
                        if dst.lower().endswith(".qgz"):
                            try:
                                rewrite_qgz(dst, old_root, new_root, old_stem, new_name)
                            except (OSError, zipfile.BadZipFile, RenameError):
                                pass
        if not keep_backup:
            os.remove(backup)
    except Exception as e:
        for undo in reversed(done):
            try:
                undo()
            except OSError:
                pass
        if isinstance(e, RenameError):
            raise
        raise RenameError(tr("The project could not be renamed: {e}").format(e=e)) from e
    update_recent_projects(qgz, new_qgz)
    return new_qgz


def update_recent_projects(old, new):
    """Point the recent-projects list of the start page at the renamed project."""
    s = QgsSettings()
    s.beginGroup("UI/recentProjects")
    try:
        for g in s.childGroups():
            p = s.value(f"{g}/path", "")
            if p and _norm(p) == _norm(old):
                s.setValue(f"{g}/path", new.replace("\\", "/"))
                title = s.value(f"{g}/title", "")
                if title == os.path.splitext(os.path.basename(old))[0]:
                    s.setValue(f"{g}/title", os.path.splitext(os.path.basename(new))[0])
    finally:
        s.endGroup()


def recent_project_paths():
    s = QgsSettings()
    s.beginGroup("UI/recentProjects")
    try:
        return [s.value(f"{g}/path", "") for g in s.childGroups() if s.value(f"{g}/path", "")]
    finally:
        s.endGroup()


def pending_edits(project=None):
    project = project or QgsProject.instance()
    return [lyr for lyr in project.mapLayers().values()
            if lyr.type() == Qgis.LayerType.Vector and lyr.isEditable() and lyr.isModified()]


def rename_open_project(iface, new_name, wait=2.0):
    """Rename the project that is open now: save, close, rename, reopen. Returns the new path."""
    prj = QgsProject.instance()
    path = prj.fileName()
    if not path:
        raise RenameError(tr("Save the map as a project first."))
    if pending_edits(prj):
        raise RenameError(tr("Some layers have edits that are not saved. Save or discard them first."))
    from .open_project import temporary_with_features

    names = temporary_with_features(prj)
    if names:   # the project closes and opens again: what is only in memory would be gone
        raise RenameError(tr("These temporary layers are not saved and would be lost: {names}. Save them to the "
                             "project first.").format(names=", ".join(names[:5])))
    check_name(new_name)
    if prj.isDirty() and not prj.write():
        raise RenameError(prj.error())
    from qgis.PyQt.QtWidgets import QApplication

    iface.newProject(False)
    QApplication.processEvents()
    deadline = time.time() + wait
    while True:
        try:
            new = rename_project_files(path, new_name, check_locks=False, keep_backup=True)
            break
        except RenameError:
            if time.time() > deadline:
                iface.addProject(path)
                raise
            QApplication.processEvents()
            time.sleep(0.25)
    if iface.addProject(new) is False:
        raise RenameError(tr("The renamed project could not be opened. Its copy from before the rename is {path}.")
                          .format(path=new + ".rename-backup"))
    if os.path.exists(new + ".rename-backup"):
        os.remove(new + ".rename-backup")
    return new


# ---- projects that carry code (security review 12-14, PC-F4) ------------------------------------------
# QGIS 4.2 keeps this setting in the "core" part of the settings tree (checked in the engine: QgsSettingsTree, entry
# "code-execution-behavior-undetermined-projects", values of Qgis.EmbeddedScriptMode written as text: Never, Ask,
# NeverAsk, Always). It decides what happens to a project whose trust is not known yet (not in the trusted or the
# untrusted list of folders). QGIS' own default is Ask; Biruni ships Never. Biruni never calls
# QgsApplication.setTemporarilyTrustedProjectsFolders and offers no "trust this folder" of its own.
TRUST_NODE = "core"
TRUST_NAME = "code-execution-behavior-undetermined-projects"
TRUST_KEY = f"{TRUST_NODE}/{TRUST_NAME}"
TRUST_DEFAULT = "Never"


def _trust_entry():
    """QGIS' settings entry for the key above, or None. The entry (not QgsSettings.value) is what QGIS itself reads, and
    it does not read a default from the global settings file: only a value in the user's profile counts for it."""
    try:
        from qgis.core import QgsSettingsTree

        return QgsSettingsTree.node(TRUST_NODE).childSetting(TRUST_NAME)
    except Exception:  # noqa: BLE001 - another engine version
        return None


def apply_trust_default():
    """Once, at start: when the user's profile holds no choice for projects of unknown trust, store "Never" (the
    scripts embedded in a project do not run). A choice that exists - made in Settings > Options > Project trust - is
    left alone. -> True when it wrote the default."""
    entry = _trust_entry()
    if entry is not None:
        if entry.exists():
            return False
        entry.setVariantValue(TRUST_DEFAULT)
        return True
    s = QgsSettings()
    if s.contains(TRUST_KEY):
        return False
    s.setValue(TRUST_KEY, TRUST_DEFAULT)
    return True


def trust_setting():
    """The value in force for projects of unknown trust (text); "Ask" is QGIS' own default."""
    entry = _trust_entry()
    if entry is not None:
        return str(entry.valueAsVariant())
    value = QgsSettings().value(TRUST_KEY, None)
    return str(value) if value not in (None, "") else "Ask"


def _entry_code(root, group):
    """The text of ``<properties name=group><properties name="pythonCode">`` of a project's XML (the project's own
    macros and expression functions), "" when there is none."""
    texts = []
    for el in root.iter("properties"):
        if el.get("name") == group:
            for sub in el.iter("properties"):
                if sub.get("name") == "pythonCode" and (sub.text or "").strip():
                    texts.append(sub.text.strip())
    return "\n".join(texts)


def embedded_code(root):
    """What a project's XML (``root``, read with safe_files.safe_xml_bytes) carries that QGIS would run: a list of
    {"kind": "macro" | "expression" | "action" | "form", "where": layer name or ""}. Reading only: nothing runs."""
    out = []
    if _entry_code(root, "Macros"):
        out.append({"kind": "macro", "where": ""})
    if _entry_code(root, "ExpressionFunctions"):
        out.append({"kind": "expression", "where": ""})
    for ml in root.iter("maplayer"):
        name = (ml.findtext("layername") or "").strip()
        for act in ml.iter("actionsetting"):
            if (act.get("action") or "").strip():
                out.append({"kind": "action", "where": name})
                break
        form_src = (ml.findtext("editforminitcodesource") or "0").strip()
        if form_src == "2" and (ml.findtext("editforminitcode") or "").strip():
            out.append({"kind": "form", "where": name})
        elif form_src in ("1", "3") and ((ml.findtext("editforminitfilepath") or "").strip()
                                         or (ml.findtext("editforminit") or "").strip()):
            out.append({"kind": "form", "where": name})
    return out


def project_code(project_path):
    """``embedded_code`` of a project file (.qgz / .qgs); [] when it cannot be read."""
    try:
        root = safe_files.safe_xml_bytes(read_project_xml(project_path), qgis_doctype=True)
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError, safe_files.UnsafeFile):
        return []
    return embedded_code(root)


def code_summary(found):
    """One line for the doctor's report (English; the dialog translates the pieces)."""
    names = {"macro": tr("macros"), "expression": tr("expression functions"), "action": tr("layer actions"),
             "form": tr("form code")}
    kinds = []
    for item in found:
        if item["kind"] not in kinds:
            kinds.append(item["kind"])
    return ", ".join(names[k] for k in kinds)


# ---- health ------------------------------------------------------------------------------------------
def raster_has_overviews(layer):
    try:
        return bool(layer.dataProvider().hasPyramids())
    except Exception:  # noqa: BLE001
        return True


_WEB_PROVIDERS = frozenset({
    "wms", "wmts", "wfs", "wcs", "xyz", "arcgisfeatureserver", "arcgismapserver", "vectortile",
    "postgres", "mssql", "oracle", "hana", "oapif", "sensorthings", "afs", "ams",
})

# Standard fonts shipped on Windows (unlikely to be missing on another Windows machine)
STANDARD_FONTS = frozenset({
    "", "arial", "tahoma", "segoe ui", "calibri", "cambria", "times new roman", "courier new", "verdana",
    "georgia", "trebuchet ms", "consolas", "microsoft sans serif", "ms shell dlg 2", "simplified arabic",
    "traditional arabic", "arabic typesetting", "sakkal majalla", "sans-serif", "serif", "monospace",
})


def _is_inside_dir(path, folder):
    if not path or not folder:
        return False
    try:
        return os.path.commonpath([_norm(path), _norm(folder)]) == _norm(folder)
    except ValueError:
        return False


def project_fonts(project=None):
    """Fonts used in layer labels and print layouts -> [{'font', 'where', 'standard'}]."""
    project = project or QgsProject.instance()
    used = {}  # lower family -> {"font": original, "where": set()}

    def record(family, where):
        fam = (family or "").strip()
        if not fam:
            return
        entry = used.setdefault(fam.lower(), {"font": fam, "where": []})
        if where not in entry["where"]:
            entry["where"].append(where)

    for lyr in project.mapLayers().values():
        if not isinstance(lyr, QgsVectorLayer) or not lyr.labelsEnabled():
            continue
        lab = lyr.labeling()
        if isinstance(lab, QgsVectorLayerSimpleLabeling):
            record(lab.settings().format().font().family(), lyr.name())
        elif isinstance(lab, QgsRuleBasedLabeling):
            root = lab.rootRule()
            stack = [root] if root is not None else []
            while stack:
                rule = stack.pop()
                if rule.settings() is not None:
                    record(rule.settings().format().font().family(), lyr.name())
                stack.extend(rule.children())

    mgr = project.layoutManager()
    if mgr is not None:
        for layout in mgr.layouts():
            lname = layout.name()
            for item in layout.items():
                if isinstance(item, QgsLayoutItemLabel):
                    record(item.textFormat().font().family(), lname)
                elif isinstance(item, QgsLayoutItemScaleBar):
                    record(item.textFormat().font().family(), lname)
                elif isinstance(item, QgsLayoutItemLegend):
                    try:
                        from qgis.core import QgsLegendStyle

                        for st in (QgsLegendStyle.Style.Title, QgsLegendStyle.Style.Group,
                                   QgsLegendStyle.Style.Subgroup, QgsLegendStyle.Style.SymbolLabel):
                            record(item.style(st).textFormat().font().family(), lname)
                    except Exception:  # noqa: BLE001
                        pass

    out = []
    for low, info in sorted(used.items()):
        out.append({"font": info["font"], "where": info["where"], "standard": low in STANDARD_FONTS})
    return out


def _builtin_svg_dirs():
    dirs = []
    try:
        dirs.extend(QgsApplication.svgPaths() or [])
    except Exception:  # noqa: BLE001
        pass
    try:
        pkg_svg = os.path.join(QgsApplication.pkgDataPath(), "svg")
        if os.path.isdir(pkg_svg):
            dirs.append(pkg_svg)
    except Exception:  # noqa: BLE001
        pass
    return [os.path.abspath(d) for d in dirs if d and os.path.isdir(d)]


def _symbol_svgs(symbol):
    """Extract SVG file paths referenced by a QgsSymbol and any nested sub-symbols."""
    out = []
    if symbol is None:
        return out
    for i in range(symbol.symbolLayerCount()):
        sl = symbol.symbolLayer(i)
        if sl is None:
            continue
        for attr in ("path", "svgFilePath"):
            fn = getattr(sl, attr, None)
            if callable(fn):
                val = (fn() or "").strip()
                if val and val.lower().endswith(".svg") and not val.lower().startswith("base64:"):
                    out.append(val)
        props = sl.properties() if hasattr(sl, "properties") else {}
        for k in ("name", "svgFile"):
            val = (props.get(k) or "").strip() if isinstance(props, dict) else ""
            if val and val.lower().endswith(".svg") and not val.lower().startswith("base64:") and val not in out:
                out.append(val)
        sub = sl.subSymbol() if hasattr(sl, "subSymbol") else None
        if sub is not None:
            out.extend(_symbol_svgs(sub))
    return out


def project_svgs(project=None, project_folder=None):
    """External SVG files referenced by layer symbols or layout pictures that will not travel automatically.

    Skips embedded base64 SVGs, QGIS built-in SVGs, and SVGs already inside ``project_folder``.
    Returns [{'path', 'where', 'missing'}].
    """
    project = project or QgsProject.instance()
    builtin = _builtin_svg_dirs()
    seen = {}  # (norm_path, where) -> dict

    def check_svg(raw_path, where):
        p = (raw_path or "").strip()
        if not p or p.lower().startswith("base64:"):
            return
        if not p.lower().endswith(".svg"):
            return
        # Resolve relative SVG paths against project folder if present
        resolved = p
        if not os.path.isabs(p):
            if project_folder and os.path.exists(os.path.join(project_folder, p)):
                return   # inside project folder: travels with the folder
            for bd in builtin:
                if os.path.exists(os.path.join(bd, p)):
                    return  # QGIS built-in SVG: available on every install
            resolved = os.path.join(project_folder, p) if project_folder else p
        else:
            if project_folder and _is_inside_dir(p, project_folder):
                return
            if any(_is_inside_dir(p, bd) for bd in builtin):
                return
        key = (_norm(resolved) if os.path.isabs(resolved) else resolved.lower(), where)
        if key not in seen:
            seen[key] = {"path": p, "where": where, "missing": not os.path.exists(resolved)}

    ctx = QgsRenderContext()
    for lyr in project.mapLayers().values():
        if not isinstance(lyr, QgsVectorLayer):
            continue
        rend = lyr.renderer()
        if rend is None:
            continue
        try:
            syms = rend.symbols(ctx)
        except Exception:  # noqa: BLE001
            syms = []
        for sym in syms:
            for sp in _symbol_svgs(sym):
                check_svg(sp, lyr.name())

    mgr = project.layoutManager()
    if mgr is not None:
        for layout in mgr.layouts():
            lname = layout.name()
            for item in layout.items():
                if isinstance(item, QgsLayoutItemPicture):
                    check_svg(item.picturePath(), lname)

    return sorted(seen.values(), key=lambda d: (d["where"].lower(), d["path"].lower()))


def travel_health(project=None, project_folder=None):
    """Everything in the open project that will not travel cleanly in a ZIP package:
    web services, files outside the project folder, broken layers, non-standard fonts, and external SVGs."""
    project = project or QgsProject.instance()
    web_services, files_outside, broken = [], [], []
    for lyr in project.mapLayers().values():
        if is_broken(lyr):
            broken.append({"name": lyr.name(), "path": source_path(lyr)})
            continue
        prov = (lyr.providerType() or "").lower()
        path = source_path(lyr)
        if prov in _WEB_PROVIDERS or (not path and prov not in ("memory", "")):
            web_services.append({"name": lyr.name(), "provider": lyr.providerType()})
            continue
        if project_folder and path and os.path.exists(path) and not _is_inside_dir(path, project_folder):
            copyable = (lyr.type() == Qgis.LayerType.Vector) or (
                lyr.type() == Qgis.LayerType.Raster and prov == "gdal")
            files_outside.append({"name": lyr.name(), "path": path, "will_copy": copyable, "provider": prov})
    all_fonts = project_fonts(project)
    custom_fonts = [f for f in all_fonts if not f["standard"]]
    svgs = project_svgs(project, project_folder)
    return {
        "web_services": sorted(web_services, key=lambda x: x["name"].lower()),
        "files_outside": sorted(files_outside, key=lambda x: x["name"].lower()),
        "broken": sorted(broken, key=lambda x: x["name"].lower()),
        "fonts": custom_fonts,
        "all_fonts": all_fonts,
        "svgs": svgs,
        "has_issues": bool(web_services or files_outside or broken or custom_fonts or svgs),
    }


def health_report(project=None, project_folder=None):
    """What may need attention in the open project."""
    project = project or QgsProject.instance()
    rep = {"broken": [], "no_crs": [], "temporary": [], "big": [], "outside": [],
           "relative": project.filePathStorage() == Qgis.FilePathType.Relative, "code": [],
           "web_services": [], "fonts": [], "svgs": []}
    path = project.fileName()
    if path and os.path.isfile(path):          # the file as it was saved: macros, expression functions, actions, form code
        rep["code"] = project_code(path)
    for lyr in project.mapLayers().values():
        if is_broken(lyr):
            rep["broken"].append(lyr.name())
            continue
        if lyr.type() in (Qgis.LayerType.Vector, Qgis.LayerType.Raster) and lyr.isSpatial() \
                and not lyr.crs().isValid():
            rep["no_crs"].append(lyr.name())
        if lyr.providerType() == "memory":
            rep["temporary"].append(lyr.name())
        if lyr.type() == Qgis.LayerType.Vector and lyr.featureCount() > BIG_FEATURES:
            rep["big"].append(lyr.name())
        elif lyr.type() == Qgis.LayerType.Raster and lyr.width() * lyr.height() > BIG_RASTER_PIXELS \
                and not raster_has_overviews(lyr):
            rep["big"].append(lyr.name())
        path = source_path(lyr)
        if project_folder and path and os.path.exists(path):
            if not _is_inside_dir(path, project_folder):
                rep["outside"].append(lyr.name())
    th = travel_health(project, project_folder)
    rep["web_services"] = [w["name"] for w in th["web_services"]]
    rep["fonts"] = [f["font"] for f in th["fonts"]]
    rep["svgs"] = [os.path.basename(s["path"]) for s in th["svgs"]]
    return rep


def set_relative_paths(relative=True, project=None):
    project = project or QgsProject.instance()
    project.setFilePathStorage(Qgis.FilePathType.Relative if relative else Qgis.FilePathType.Absolute)
    project.setDirty(True)
