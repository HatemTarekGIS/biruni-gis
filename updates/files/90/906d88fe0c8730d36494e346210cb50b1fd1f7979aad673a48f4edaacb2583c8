"""Project folders.

A Biruni project is a folder that holds everything the project needs:

    <Name>/
        <Name>.qgz      the project
        <Name>.gpkg     project database - new and temporary layers are saved here
        data/           files copied into the project
        outputs/        tool results
        exports/        maps, PDFs, images and exported data

A *temporary* project lives only in memory until the user saves it, at which
point it becomes a project folder too.
"""
import os
import re
import shutil
import zipfile

from qgis.core import (Qgis, QgsFeature, QgsProject, QgsSettings, QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtCore import QObject, Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QApplication, QDialog, QFileDialog, QPushButton

from . import project_package as pkg
from .i18n import tr
from .project_package import (copy_vector_into_gpkg, inside as _inside, layer_file as _layer_file,  # noqa: F401
                              _unique_table)
from .rules import make_number_boxes_safe
from .ui_kit.dialogs import run_dialog
from .version import APP_NAME, VERSION
from .safe_text import bar_text

SUBFOLDERS = ("data", "outputs", "exports")
LOCATION_KEY = "biruni/projects-location"


def default_location():
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    return QgsSettings().value(LOCATION_KEY, os.path.join(docs, "Biruni GIS Projects"))


_RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$", re.IGNORECASE)   # names Windows keeps for itself


def safe_name(text):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "", text).strip(" .")
    return "" if _RESERVED.match(s) else s


def free_name(location, name):
    """``name``, or "name 2", "name 3" … when the folder already exists there."""
    k, out = 1, name
    while os.path.exists(os.path.join(location, out)):
        k += 1
        out = f"{name} {k}"
    return out


def project_folder(prj=None):
    """The folder of the current project if it is a Biruni project folder."""
    prj = prj or QgsProject.instance()
    path = prj.fileName()
    if not path:
        return None
    folder = os.path.dirname(path)
    base = os.path.splitext(os.path.basename(path))[0]
    return folder if os.path.exists(os.path.join(folder, base + ".gpkg")) else None


def project_gpkg(prj=None):
    prj = prj or QgsProject.instance()
    folder = project_folder(prj)
    if not folder:
        return None
    return os.path.join(folder, os.path.splitext(os.path.basename(prj.fileName()))[0] + ".gpkg")


def create_folder_structure(parent, name):
    root = os.path.join(parent, name)
    if os.path.exists(root) and os.listdir(root):
        raise FileExistsError(root)
    for sub in ("",) + SUBFOLDERS:
        os.makedirs(os.path.join(root, sub), exist_ok=True)
    gpkg = os.path.join(root, name + ".gpkg")
    # A GeoPackage needs at least one table to be opened everywhere; start it
    # with a small project-information table, written by QGIS itself.
    info = QgsVectorLayer("None?field=key:string&field=value:string", "biruni_project", "memory")
    feats = []
    for k, v in (("name", name), ("created_by", f"{APP_NAME} {VERSION}")):
        f = QgsFeature(info.fields())
        f.setAttributes([k, v])
        feats.append(f)
    info.dataProvider().addFeatures(feats)
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GPKG"
    opts.layerName = "biruni_project"
    err, msg, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(info, gpkg, QgsProject.instance().transformContext(),
                                                            opts)
    if err != QgsVectorFileWriter.WriterError.NoError:
        raise RuntimeError(msg)
    return root, os.path.join(root, name + ".qgz"), gpkg


def drop_volatile_layers(prj=None):
    """A panel's live layer (the Vehicles layer) is marked `biruni/volatile`. QGIS keeps writing such a layer into a saved
    project (as an empty memory layer), so one that comes back from a file is removed again; the panel makes a new one."""
    prj = prj or QgsProject.instance()
    gone = [lid for lid, lyr in prj.mapLayers().items() if lyr.customProperty("biruni/volatile")]
    if gone:
        prj.removeMapLayers(gone)
    return len(gone)


def _entries(folder):
    try:
        return os.listdir(folder)
    except OSError:      # a folder we may not read: not a place for a project
        return ["?"]


class ProjectManager(QObject):
    def __init__(self, plugin):
        super().__init__()
        self.plugin = plugin
        self.iface = plugin.iface
        self._offered = set()

    def install(self):
        from .external_tools import sweep_stale_temp_later

        sweep_stale_temp_later()   # work folders of tools that were stopped in the middle (older than a day)
        prj = QgsProject.instance()
        prj.readProject.connect(self._on_project_changed)
        prj.readProject.connect(self._on_project_read)
        prj.projectSaved.connect(self._on_project_changed)
        prj.layersAdded.connect(self._on_layers_added)

    def unload(self):
        prj = QgsProject.instance()
        for sig, slot in ((prj.readProject, self._on_project_changed), (prj.projectSaved, self._on_project_changed),
                          (prj.readProject, self._on_project_read), (prj.layersAdded, self._on_layers_added)):
            try:
                sig.disconnect(slot)
            except TypeError:
                pass

    # ---- creating / saving --------------------------------------------
    def new_project(self, template="blank"):
        from .project_ui.new_project import ProjectDialog

        dlg = ProjectDialog(self.iface.mainWindow(), save_mode=False, template=template, plugin=self.plugin)
        if run_dialog(dlg) != QDialog.DialogCode.Accepted:
            return False
        # read everything now: the "save the current project?" question below runs its own event loop
        location, name, kind = dlg.location(), dlg.name(), dlg.template()
        made = self._make_folder(location, name)   # first: a folder that cannot be made costs nothing
        if made is None:
            return False
        if not self.iface.newProject(True):  # asks to save the current one first
            shutil.rmtree(made[0], ignore_errors=True)   # the empty folder made a moment ago
            return False
        if kind == "world":
            self.plugin.add_basemap("osm", zoom_world=True)
        return self._write_into(made, location, name)

    def start_temporary(self):
        self.plugin.start.hide_page()
        self.iface.messageBar().pushInfo(
            APP_NAME, tr("This is a temporary map. Use Save to keep it as a project folder."))

    def save(self):
        """Save; a temporary project becomes a project folder first."""
        prj = QgsProject.instance()
        if prj.fileName():
            self.plugin.runner.qaction("mActionSaveProject").trigger()
            return not prj.isDirty()   # still changed: the save failed or was cancelled
        return self.save_as_folder()

    def save_as_folder(self):
        from .project_ui.new_project import ProjectDialog

        dlg = ProjectDialog(self.iface.mainWindow(), save_mode=True, plugin=self.plugin)
        if run_dialog(dlg) != QDialog.DialogCode.Accepted:
            return False
        location, name = dlg.location(), dlg.name()
        return self._write_new(location, name, keep_temporary=True)

    def _make_folder(self, location, name):
        """(folder, project file, database) of a new project, or None after telling why not."""
        from .project_ui import ask
        from .project_ui.base import path_text

        try:
            return create_folder_structure(location, name)
        except FileExistsError as e:
            msg = tr("The folder already exists and is not empty:\n{p}").format(p=path_text(str(e)))
        except (OSError, RuntimeError) as e:   # no right to write there, the disk is full, the path is too long
            msg = tr("The project folder could not be made in {p}: {e}").format(p=path_text(location), e=e)
        ask.notify(self.iface.mainWindow(), "warning", msg, plugin=self.plugin)
        return None

    def _write_new(self, location, name, keep_temporary=False):
        made = self._make_folder(location, name)
        return made is not None and self._write_into(made, location, name, keep_temporary)

    def _write_into(self, made, location, name, keep_temporary=False):
        root, qgz, gpkg = made
        QgsSettings().setValue(LOCATION_KEY, location)
        prj = QgsProject.instance()
        self.plugin.activity.log("project", "created", name, "", 1, root)
        if keep_temporary:
            self.store_temporary_layers(gpkg, quiet=True)
        if not prj.title():
            prj.setTitle(name)
        prj.writeEntry("Biruni", "/folder-project", True)
        if not prj.write(qgz):
            from .project_ui import ask

            ask.notify(self.iface.mainWindow(), "danger", prj.error() or tr("The project could not be saved."),
                       plugin=self.plugin)
            return False
        self.plugin.start.hide_page()
        self.iface.messageBar().pushSuccess(APP_NAME, bar_text(tr("Project saved in {p}").format(p=root)))
        return True

    # ---- defaults while a project folder is open ------------------------
    def _on_project_read(self, *args):
        QTimer.singleShot(0, drop_volatile_layers)       # readProject comes before the layers are loaded

    def _on_project_changed(self, *args):
        folder = project_folder()
        if not folder:
            return
        s = QgsSettings()
        s.setValue("UI/lastProjectDir", folder)
        s.setValue("UI/lastSaveAsImageDir", os.path.join(folder, "exports"))
        s.setValue("UI/lastVectorFileFilterDir", os.path.join(folder, "data"))
        s.setValue("UI/lastRasterFileFilterDir", os.path.join(folder, "data"))
        try:
            from processing.core.ProcessingConfig import ProcessingConfig

            ProcessingConfig.setSettingValue(ProcessingConfig.OUTPUT_FOLDER, os.path.join(folder, "outputs"))
        except Exception:  # processing not loaded yet
            pass

    def _on_layers_added(self, layers):
        make_number_boxes_safe(layers)
        folder = project_folder()
        if not folder:
            return
        outside = [lyr for lyr in layers if lyr.id() not in self._offered and _layer_file(lyr)
                   and not _inside(_layer_file(lyr), folder)]
        if not outside:
            return
        for lyr in outside:
            self._offered.add(lyr.id())
        bar = self.iface.messageBar()
        names = ", ".join(lyr.name() for lyr in outside[:3]) + ("…" if len(outside) > 3 else "")
        item = bar.createMessage(APP_NAME, bar_text(tr("{n} is stored outside the project folder.").format(n=names)))
        item.layout().addWidget(_OfferButton(self, [lyr.id() for lyr in outside], bar, item))
        bar.pushWidget(item, Qgis.MessageLevel.Info, 12)

    # ---- project tools ---------------------------------------------------
    def _require_folder(self):
        folder = project_folder()
        if folder:
            return folder
        from .project_ui import ask

        if ask.confirm(self.iface.mainWindow(), tr("This tool needs a project folder. Save the current map as a "
                                                   "project now?"), "", tr("Save project"), kind="info",
                       plugin=self.plugin) and self.save_as_folder():
            return project_folder()
        return None

    def store_temporary_layers(self, gpkg=None, quiet=False):
        """Move every temporary (memory) layer into the project database."""
        gpkg = gpkg or (self._require_folder() and project_gpkg())
        if not gpkg:
            return 0
        results = pkg.store_memory_layers([lyr for lyr in QgsProject.instance().mapLayers().values()
                                           if not lyr.customProperty("biruni/volatile")], gpkg)
        done = sum(r.status == "copied" for r in results)
        for r in results:
            if r.status == "failed":
                self.iface.messageBar().pushWarning(
                    APP_NAME, bar_text(tr("{name} could not be saved into the project database: {why}").format(
                        name=r.name, why=r.detail)))
        if not quiet:
            msg = (tr("{n} temporary layers were saved into the project database.").format(n=done) if done
                   else tr("There are no temporary layers."))
            self.iface.messageBar().pushSuccess(APP_NAME, bar_text(msg))
        return done

    def consolidate(self, layer_ids=None):
        """Copy data stored outside the project folder into it and repoint the layers."""
        folder = self._require_folder()
        if not folder:
            return 0
        gpkg = project_gpkg()
        data_dir = os.path.join(folder, "data")
        os.makedirs(data_dir, exist_ok=True)
        layers = [lyr for lid, lyr in QgsProject.instance().mapLayers().items()
                  if layer_ids is None or lid in layer_ids]
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            results = pkg.consolidate_layers(layers, folder, gpkg, data_dir)
        finally:
            QApplication.restoreOverrideCursor()
        self.last_results = results
        QgsProject.instance().setDirty(True)
        done = sum(r.status in ("copied", "reused") for r in results)
        failed = [r for r in results if r.status == "failed"]
        external = [r.name for r in results if r.status == "external"]
        live = [r.name for r in results if r.status == "live"]
        bar = self.iface.messageBar()
        msg = tr("{n} layers were copied into the project folder.").format(n=done)
        if external:
            msg += " " + tr("Not copied: {names}").format(names=", ".join(external))
        if live:
            msg += " " + tr("Kept where they are, because the program keeps writing to them: {names}").format(
                names=", ".join(live))
        if failed:
            bar.pushWarning(APP_NAME, bar_text(tr("These layers could not be copied and were left as they were: {names}").format(
                names="; ".join(f"{r.name} ({r.detail})" for r in failed))))
        (bar.pushInfo if failed else bar.pushSuccess)(APP_NAME, bar_text(msg))
        return done

    @staticmethod
    def _copy_with_sidecars(path, dest_dir):
        """Copy a raster with its own files (.tfw, .aux.xml, .ovr, .prj …); returns the path of the copy. A
        different raster with the same name gets a numbered name instead of being mistaken for it."""
        return pkg.copy_with_sidecars(path, dest_dir)[0]

    def package(self, zip_path=None, include_field=None, confirm=True):
        """Make a ZIP of the project for sharing. The ZIP is made from a temporary copy: the project that is open
        is not changed. Asks for the ZIP first, then shows what will be in it."""
        folder = self._require_folder()
        if not folder:
            return None
        win = self.iface.mainWindow()
        if not zip_path:
            default = os.path.join(os.path.dirname(folder), os.path.basename(folder) + ".zip")
            zip_path, _ = QFileDialog.getSaveFileName(win, tr("Package project"), default, "ZIP (*.zip)")
            if not zip_path:
                return None
        prj = QgsProject.instance()
        project_file = prj.fileName()
        layers = list(prj.mapLayers().values())
        sc = pkg.scan(folder, zip_path)
        save_first = False
        if confirm:
            from .project_ui.package import PackageDialog

            dlg = PackageDialog(win, sc, layers, folder, prj.isDirty(),
                                sum(1 for lyr in layers if getattr(lyr, "isEditable", lambda: False)()),
                                plugin=self.plugin)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            include_field, save_first = dlg.include_photos(), dlg.save_first()
        from .project_ui import ask
        from .project_ui.package import ProgressWindow

        if save_first and not prj.write():
            ask.notify(win, "danger", prj.error() or tr("The project could not be saved."), plugin=self.plugin)
            return None
        progress = ProgressWindow(win, self.plugin)
        QApplication.processEvents()
        try:
            res = pkg.build_package(folder, zip_path, project_file, layers, bool(include_field), progress, sc)
        except pkg.PackageCancelled:
            self.iface.messageBar().pushInfo(APP_NAME, tr("Packaging was cancelled. No file was written."))
            return None
        except (pkg.PackageError, OSError, zipfile.BadZipFile, RuntimeError) as e:
            ask.notify(win, "danger", tr("The project could not be packaged: {e}").format(e=e), plugin=self.plugin)
            return None
        finally:
            progress.close()
        self.last_package = res
        msg = tr("Project packaged: {p}").format(p=zip_path)
        if res["dropped"]:
            msg += " " + tr("Left out, because their data is not in the package: {names}").format(
                names=", ".join(res["dropped"]))
        if res["external"] or res["live"]:
            msg += " " + tr("Stay outside the package: {names}").format(names=", ".join(res["external"] + res["live"]))
        self.iface.messageBar().pushSuccess(APP_NAME, bar_text(msg))
        return zip_path

    def activity_report(self):
        """Export the project's activity log with statistics to Excel."""
        from .activity_report import write_report

        events, sessions, active = self.plugin.activity.snapshot()
        if not events:
            self.iface.messageBar().pushInfo(APP_NAME, tr("No activity has been recorded for this project yet."))
            return None
        prj = QgsProject.instance()
        name = prj.title() or os.path.splitext(os.path.basename(prj.fileName()))[0] or tr("Temporary map")
        folder = project_folder()
        start_dir = os.path.join(folder, "exports") if folder else os.path.expanduser("~")
        default = os.path.join(start_dir, f"{safe_name(name) or 'project'} - {tr('Activity report')}.xlsx")
        path, _ = QFileDialog.getSaveFileName(self.iface.mainWindow(), tr("Activity report"), default,
                                              "Excel (*.xlsx)")
        if not path:
            return None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            write_report(path, name, events, sessions, active)
        except PermissionError:
            from .project_ui import ask

            ask.notify(self.iface.mainWindow(), "warning",
                       tr("The file is open in another program. Close it and try again."), plugin=self.plugin)
            return None
        finally:
            QApplication.restoreOverrideCursor()
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        return path

    def open_phone_gps(self):
        d = self.plugin.tracking
        d.show()
        d.raise_()

    def open_folder(self):
        folder = project_folder() or (os.path.dirname(QgsProject.instance().fileName())
                                      if QgsProject.instance().fileName() else None)
        if folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        else:
            self.iface.messageBar().pushInfo(APP_NAME, tr("The map has not been saved yet."))


class _OfferButton(QPushButton):
    """The button of the bar's offer to copy layers into the project. It holds layer ids, never layers."""

    def __init__(self, manager, layer_ids, bar, item):
        super().__init__(tr("Copy into the project"))
        self._manager, self._ids, self._bar, self._item = manager, layer_ids, bar, item
        self.clicked.connect(self._go)

    def _go(self, _checked=False):
        self._manager.consolidate(self._ids)
        self._bar.popWidget(self._item)


def __getattr__(name):
    """The windows live in project_ui; their old names stay importable from here."""
    if name == "ProjectDialog":
        from .project_ui.new_project import ProjectDialog
        return ProjectDialog
    if name == "PackageDialog":
        from .project_ui.package import PackageDialog
        return PackageDialog
    raise AttributeError(name)
