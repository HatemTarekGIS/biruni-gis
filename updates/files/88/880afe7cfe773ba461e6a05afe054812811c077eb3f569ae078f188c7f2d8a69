"""File menu. No path probes or provider reads on the popup path."""
from pathlib import PureWindowsPath

from qgis.core import QgsProject

from ...i18n import tr
from ...project_doctor import recent_project_paths
from ..plate import PlateFacts, isolate
from ..spec import MenuSpec, Row, Section


def command(cid, reason=""):
    return Row(cid, cid=cid, reason=reason)


def ranked(has_path, dirty):
    if dirty:
        return ("save", "save_as_folder") if not has_path else ("save", "history_versions")
    return ("project_folder", "history_versions") if has_path else ("new_project", "open")


def file_spec(plugin, height):
    project = QgsProject.instance()
    path = project.fileName() if not project.projectStorage() else ""
    layers = project.mapLayers().values()
    dirty = project.isDirty() or any(layer.isEditable() and layer.isModified() for layer in layers)
    issues = []
    if dirty:
        issues.append(("Unsaved changes", "save_all"))
    if any(not layer.isValid() for layer in layers):
        issues.append(("Missing data sources", "project_doctor"))
    if any(layer.providerType() == "memory" for layer in layers):
        issues.append(("Temporary layers", "store_temporary"))
    saved = project.lastSaveDateTime()
    caption = tr("Last saved {time}").format(time=isolate(saved.toLocalTime().toString("HH:mm"))) \
        if saved.isValid() else tr("Not saved yet")
    title = project.title() or PureWindowsPath(path).stem or tr("Untitled project")
    folder = isolate(str(PureWindowsPath(path).parent)) if path else tr("No project folder")
    header = PlateFacts("folder-open", title, (folder,), caption=caption, problems=tuple(issues))
    sections = [Section(tr(text), (command(cid),), problem=True) for text, cid in issues]
    promoted = ranked(bool(path), dirty)
    sections.append(Section(tr("Next for this project"), tuple(command(cid) for cid in promoted)))
    skip = set(promoted) | {cid for _, cid in issues}
    recent = []
    for i, item in enumerate(recent_project_paths()):
        if item and "://" not in item and not item.startswith("dbname="):
            name = PureWindowsPath(item).name
            if len(name) > 48:
                name = name[:22] + "…" + name[-25:]
            recent.append(Row(f"recent{i}", isolate(name), "clock-hour-4", run="recent", args=(item,),
                              tip=isolate(item)))
        if len(recent) == 5:
            break
    groups = (
        ("Open", "folder-open", (command("new_project"),
          Row("template", tr("New from Template"), "template", submenu="mProjectFromTemplateMenu"),
          command("open"), *recent, Row("recent", tr("Open Recent"), "clock-hour-4", submenu="mRecentProjectsMenu"))),
        ("Save options", "device-floppy", tuple(command(k) for k in ("save", "save_all", "save_as_folder", "save_as", "close"))),
        ("Project care", "folder", (command("project_folder"),
          command("copy_project_path", "" if path else tr("Save the project first.")),
          command("history_versions"), command("backup_sync"), command("store_temporary"),
          command("consolidate"), command("package"),
          Row("record", tr("Record project activity"), run="toggle", args=("record",),
              checked=plugin.activity.enabled()))),
        ("Print and exchange", "transfer", (
          Row("exchange", tr("Import / Export"), "transfer", submenu="menuImport_Export"),
          Row("layouts", tr("Print Layouts"), "layout-board", submenu="mLayoutsMenu"))),
        ("Settings", "settings", tuple(command(k) for k in ("project_props", "options", "plugins", "about"))))
    # Keep recent files in sight. Fold the least frequent sections first.
    remaining = [(name, icon, tuple(r for r in rows if r.key not in skip)) for name, icon, rows in groups]
    need = 96 + 3 * 31 + 28 + 59 * len(issues) + sum(28 + len(rows) * 31 for _, _, rows in remaining)
    folded = set()
    for name, _, rows in reversed(remaining):
        if need <= height - 32:
            break
        folded.add(name)
        need -= 28 + (len(rows) - 1) * 31
    for name, icon, rows in remaining:
        if name == "Open" and name in folded and recent and height >= 720:
            sections.append(Section(tr(name), tuple(r for r in rows if r not in recent), icon, True))
            sections.append(Section(tr("Recent projects"), tuple(recent)))
        else:
            sections.append(Section(tr(name), rows, icon, name in folded))
    sections.append(Section("", (Row("exit", tr("Exit"), "logout", native="mActionExit"),)))
    return MenuSpec(tuple(sections), header)


def plain_file(plugin):
    rows = [command("new_project"), Row("template", tr("New from Template"), "template",
                                         submenu="mProjectFromTemplateMenu"), command("open"),
            Row("recent", tr("Open Recent"), "clock-hour-4", submenu="mRecentProjectsMenu")]
    rows.extend(command(k) for k in ("save", "save_as_folder", "save_as", "close", "project_folder",
                                     "history_versions", "system_health", "backup_sync", "store_temporary",
                                     "consolidate", "package", "activity_report", "timesheet"))
    rows.append(Row("record", tr("Record project activity"), run="toggle", args=("record",),
                    checked=plugin.activity.enabled()))
    rows.extend(command(k) for k in ("project_props", "open_arcgis", "smart_table"))
    rows.extend((Row("exchange", tr("Import / Export"), "transfer", submenu="menuImport_Export"),
                 Row("layouts", tr("Print Layouts"), "layout-board", submenu="mLayoutsMenu")))
    rows.extend(command(k) for k in ("options", "plugins", "about"))
    rows.append(Row("exit", tr("Exit"), "logout", native="mActionExit"))
    return MenuSpec((Section("", tuple(rows)),))
