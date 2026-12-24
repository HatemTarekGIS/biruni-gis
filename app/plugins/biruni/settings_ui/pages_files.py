"""The page «الملفات والحفظ», id "files" (lane C)."""
from qgis.core import Qgis, QgsProject, QgsSettings

from .. import autosave
from ..i18n import tr
from . import model, page_common as common, store

PAGE = "files"
HISTORY_KEY = "biruni/history/enabled"      # history.ENABLED_KEY
ACTIVITY_KEY = "biruni/activity/enabled"    # activity.ENABLED_KEY


def _activity():
    return QgsSettings().value(ACTIVITY_KEY, True, type=bool)


def _set_activity(on):
    from ..activity import ActivityLogger

    ActivityLogger.set_enabled(on)


def _project_paths():
    return "relative" if QgsProject.instance().filePathStorage() == Qgis.FilePathType.Relative else "full"


def _set_project_paths(value):
    kind = Qgis.FilePathType.Relative if value == "relative" else Qgis.FilePathType.Absolute
    QgsProject.instance().setFilePathStorage(kind)


def _backup(plug, parent):
    from ..backup import dialog

    common.leave_then(parent, lambda: dialog.open_dialog(plug))


_PATHS = (("relative", tr("Relative to the project file")), ("full", tr("Full paths")))
_SAVE = tr("Saving")
_PATH_GROUP = tr("Where the project finds its files")

_new_paths = model.Row(
    "files.new_paths", PAGE, _PATH_GROUP, model.PC, model.CHOICE, tr("File paths in new projects"),
    tr("Relative paths keep working when the whole folder is moved."), words=tr("relative; absolute; path"),
    choices=_PATHS,
    store=store.tree("core", "default-project-paths-relative",
                     **store.mapping({"relative": True, "full": False})),
    portable=True, effect=model.NEXT_PROJECT)


def _new_paths_default():
    value = _new_paths.store.read()
    return value.value


PAGES = (model.Page(PAGE, tr("Files and saving"), "device-floppy", rows=(
    model.Row("files.autosave", PAGE, _SAVE, model.PC, model.INT, tr("Automatic save every"),
              tr("A recovery copy beside the project. 0 turns it off."), words=tr("autosave; recovery; crash"),
              low=0, high=10000, unit=tr("minutes"),
              store=store.own(autosave.minutes, autosave.set_minutes, autosave.DEFAULT_MINUTES,
                              key=autosave.MINUTES_KEY), portable=True),
    model.Row("files.history", PAGE, _SAVE, model.PC, model.BOOL, tr("Keep copies of the project's history"),
              tr("Each save keeps a version you can go back to."), words=tr("versions; history; undo"),
              store=store.plain(HISTORY_KEY, model.BOOL, True), portable=True),
    model.Row("files.activity", PAGE, _SAVE, model.PC, model.BOOL, tr("Record the work done on projects"),
              tr("Kept on this computer, for your reports."), words=tr("activity; log; timesheet"),
              store=store.own(_activity, _set_activity, True, key=ACTIVITY_KEY)),
    _new_paths,
    model.Row("files.project_paths", PAGE, _PATH_GROUP, model.PROJECT, model.CHOICE,
              tr("File paths in this project"), tr("Takes effect when the project is next saved."),
              words=tr("relative; absolute; path"), choices=_PATHS,
              store=store.project(_project_paths, _set_project_paths, _new_paths_default),
              twin="files.new_paths", effect=model.NEXT_USE, available=common.project_writable),
    common.door("files.backup", PAGE, tr("Backup"), tr("Second copy and backup"),
                tr("Keep a second copy of the work on another disk or cloud folder."), _backup,
                words=tr("backup; restore; copy")),
), engine=(
    (tr("Data sources"), model.OPTIONS_WINDOW, "mOptionsPageDataSources"),
    (tr("This project: data sources"), model.PROJECT_WINDOW, "mTab_DataSources"),
)),)
