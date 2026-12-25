"""The page «المكتب وبياناته», id "office" (lane C)."""
import os

from qgis.core import QgsSettings

from ..i18n import tr
from . import model, page_common as common, store

COUNTRY_KEY = "biruni/region"                 # regions.detect.SETTING
TEAM_NAME_KEY = "biruni/team/name"            # team.session.NAME_KEY
SEAL_OFFICE_KEY = "biruni/seal/office"        # seal.core
PROJECTS_KEY = "biruni/projects-location"     # project.LOCATION_KEY
PAGE = "office"


def _office():
    from ..seal import core

    return core.office()


def _set_office(name):
    from ..seal import core

    core.set_office(name)


def _country():
    return str(QgsSettings().value(COUNTRY_KEY, "") or "").upper()


def _set_country(code):
    from .. import regions

    regions.set_country(code)


def _countries():
    from .. import regions

    return (("", tr("Automatic (from the project's data)")),) + tuple(regions.countries())


def _favourites():
    from ..crs import favourites

    return favourites.load()


def _set_favourites(codes):
    from ..crs import favourites

    favourites._save(list(codes))


def _team_name():
    return str(QgsSettings().value(TEAM_NAME_KEY, "") or "")


def _set_team_name(name):
    from ..team import session

    session.set_my_name(name)


def _workspaces():
    from .. import workbench

    return tuple((key, tr(w.title)) for key, w in workbench.WORKBENCHES.items())


def _workspace():
    from .. import workbench

    return workbench.current()


def _set_workspace(name):
    common.plugin().choose_workbench(name)


def _default_projects():
    return os.path.join(os.path.expanduser("~"), "Documents", "Biruni GIS Projects")


def _folder_to_store(value):
    if not value:
        raise ValueError("new projects need a folder")
    return value


def _identity(_plugin, parent):
    from ..field_photos.brand_dialog import BrandDialog

    BrandDialog(parent=parent).exec()


def _backup(plug, parent):
    from ..backup import dialog

    common.leave_then(parent, lambda: dialog.open_dialog(plug))


def _sharing_buttons():
    from .. import sharing_ui

    return sharing_ui.ribbon_mode()


def _set_sharing_buttons(mode):
    from .. import sharing_ui

    sharing_ui.set_ribbon_mode(mode)
    rebuild = getattr(common.plugin(), "rebuild_sharing_ribbon", None)
    if rebuild is not None:
        rebuild()


def _safety(plug, parent):
    from .. import health

    common.leave_then(parent, lambda: health.open_dialog(plug))


def _export(plug, parent):
    from . import office_ui

    office_ui.export_dialog(parent, plug)


def _import(plug, parent):
    from . import office_ui

    office_ui.import_dialog(parent, plug)


def _notes(_project):
    from . import office_file

    info = office_file.office_info()
    if info is None:
        return []
    name, date = info
    text = tr("Office settings in force: {name}, imported file made on {date}.").format(
        name="\u2068" + (name or tr("(no name)")) + "\u2069", date="\u2066" + date + "\u2069")
    return [model.Note("info", text)]


_GROUP = tr("The office")
_DATA = tr("Your work on this computer")
_WINDOWS = tr("Office windows")
_FILE = tr("Office settings file")

PAGES = (model.Page(PAGE, tr("The office and its data"), "briefcase", rows=(
    model.Row("office.name", PAGE, _GROUP, model.PC, model.TEXT, tr("Office name"),
              tr("Written on the seals of the files you send."), words=tr("company; organisation; seal"),
              store=store.own(_office, _set_office, "", key=SEAL_OFFICE_KEY), portable=True),
    model.Row("office.country", PAGE, _GROUP, model.PC, model.CHOICE, tr("Country"),
              tr("Chooses the units, such as feddan and qirat, in Biruni's own panels."),
              words=tr("feddan; qirat; units; region"), choices=_countries,
              store=store.own(_country, _set_country, "", key=COUNTRY_KEY), portable=True),
    model.Row("office.favourites", PAGE, _GROUP, model.PC, model.CRS_LIST, tr("Favourite coordinate systems"),
              tr("They come first in the window that chooses a system."),
              words=tr("EPSG; projection; coordinate system"),
              store=store.own(_favourites, _set_favourites, [], key="biruni/crs/favourites"), portable=True),
    model.Row("office.team_name", PAGE, _DATA, model.PC, model.TEXT, tr("Your name in the team"),
              tr("What others see in a team room. Empty: your Windows name."), words=tr("team; member"),
              store=store.own(_team_name, _set_team_name, "", key=TEAM_NAME_KEY)),
    model.Row("office.workspace", PAGE, _DATA, model.PC, model.CHOICE, tr("Workspace"),
              tr("A shorter ribbon for your kind of work. Every command stays in the search."),
              words=tr("ribbon; surveyor; student; GIS analyst"), choices=_workspaces,
              store=store.own(_workspace, _set_workspace, "all", key="biruni/workbench"),
              available=lambda: common.plugin() is not None),
    model.Row("office.sharing_buttons", PAGE, _DATA, model.PC, model.CHOICE, tr("Sharing buttons"),
              tr("Three doors by who receives, or one button for each tool as before."),
              words=tr("share; ribbon; doors; old buttons; client; colleagues; phone"),
              choices=(("doors", tr("Doors")), ("classic", tr("The old buttons"))),
              store=store.own(_sharing_buttons, _set_sharing_buttons, "doors", key="biruni/sharing/ribbon")),
    model.Row("office.projects_folder", PAGE, _DATA, model.PC, model.FOLDER, tr("Folder for new projects"),
              tr("Where Biruni offers to make the next project."), words=tr("location; projects"),
              store=store.plain(PROJECTS_KEY, model.FOLDER, _default_projects, to=_folder_to_store),
              effect=model.NEXT_PROJECT),
    common.door("office.identity", PAGE, _WINDOWS, tr("Company name and logo"),
                tr("Shown on the phone page and in reports."), _identity, words=tr("logo; identity; phone")),
    common.door("office.backup", PAGE, _WINDOWS, tr("Second copy and backup"),
                tr("Keep a second copy of the work on another disk or cloud folder."), _backup,
                words=tr("backup; restore; copy")),
    common.door("office.safety", PAGE, _WINDOWS, tr("Office safety check"),
                tr("What would be lost if this computer stopped working."), _safety,
                words=tr("health; risk; keys")),
    common.door("office.export", PAGE, _FILE, tr("Export the office settings"),
                tr("One file that gives the other computers the same settings. No keys, no names of people, no "
                   "folders."), _export, words=tr("share settings; office file")),
    common.door("office.import", PAGE, _FILE, tr("Import office settings"),
                tr("Shows what a file would change, and changes only what you tick."), _import,
                words=tr("load settings; office file")),
), notes=_notes),)
