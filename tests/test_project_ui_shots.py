r"""Pictures of every window and state of the Project group, and the clipping check at 100% and 150% text size.

Without a folder it only checks; with a folder (the first argument, or the variable PUI_SHOTS) it writes `<window>_<language>_<mode>.png` for
Arabic light, Arabic dark and English light, and `<window>_ar_light150.png` for Arabic light with the text 150% larger.

Run:  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_project_ui_shots.py [pictures folder]
"""
import os
import sys

import project_ui_testlib as lib  # noqa: E402  (runs next to this file)

SHOTS = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("PUI_SHOTS")     # a folder with spaces: use the variable
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()

VARIANTS = (("ar", "light", 9, ""), ("ar", "dark", 9, ""), ("en", "light", 9, ""), ("ar", "light", 13, "150"))


def build(plugin, lang, base):
    """Every window and state, built in the language and theme that are set. -> [(name, widget)]"""
    import datetime as dt

    from qgis.core import QgsProject

    from biruni import file_locks, history, project as bp, project_doctor as doc, project_package as pkg
    from biruni.health import Ctx
    from biruni.i18n import tr
    from biruni.project_ui.when import moment_text
    from biruni.project_ui import ask, doctor, history_ui, locks, new_project, package, rename
    from biruni.project_ui import health_ui

    out = []
    win = plugin.iface.mainWindow()
    root, qgz, gpkg = lib.make_project("Alpha", base)

    # ---- new project
    d = new_project.ProjectDialog(win, plugin=plugin)
    out.append(("new_project", d))
    d2 = new_project.ProjectDialog(win, plugin=plugin)
    d2.loc_edit.setText(base)
    d2.name_edit.setText("Alpha")
    out.append(("new_project_exists", d2))
    d3 = new_project.ProjectDialog(win, save_mode=True, plugin=plugin)
    out.append(("save_as_project", d3))

    # ---- package
    zip_path = os.path.join(base, "Alpha.zip")
    sc = pkg.scan(root, zip_path)
    layers = list(QgsProject.instance().mapLayers().values())
    p = package.PackageDialog(win, sc, layers, root, dirty=True, editing=1, plugin=plugin)
    out.append(("package", p))
    prog = package.ProgressWindow(win, plugin)
    prog.update(40, 100, os.path.join(root, "data", "a very long path", "that goes on", "and on", "layer.gpkg"))
    out.append(("packaging", prog.dlg))

    # ---- history
    hist = history.ProjectHistory(plugin)
    h = history_ui.HistoryDialog(hist)
    h.settle()
    out.append(("history", h))
    h2 = history_ui.HistoryDialog(hist)
    h2.settle()
    first = h2.tree.topLevelItem(0).child(0)
    h2.tree.setCurrentItem(first)
    out.append(("history_selected", h2))
    out.append(("confirm_restore", ask.AskDialog(
        plugin, "info", tr("Go back to the copy of {when}?").format(when=moment_text(dt.datetime.now())),
        tr("What you have now is saved as a new copy first. Then the project closes and opens again as it was at "
           "that moment. You can return to the present from this same list. Layers with edits that are not saved "
           "must be saved or discarded first."), tr("Restore this version"), tr("Cancel"))))
    out.append(("notify", ask.AskDialog(plugin, "danger", tr("The version could not be restored: {e}").format(
        e="disk full"), "", tr("OK"))))

    # ---- rename
    r = rename.RenameDialog(plugin)
    r.panel.new_name.setText("Beta")
    out.append(("rename", r))
    r2 = rename.RenameDialog(plugin)
    r2.panel.new_name.setText("Bad:name")
    out.append(("rename_invalid", r2))

    # ---- doctor
    dd = doctor.ProjectDoctorDialog(plugin, "overview")
    out.append(("doctor_overview", dd))
    db = doctor.ProjectDoctorDialog(plugin, "broken")
    db.br_folders.list.clear()
    db.br_folders.list.addItem(base)
    out.append(("doctor_broken", db))
    db2 = doctor.ProjectDoctorDialog(plugin, "broken")
    db2.br_folders.list.clear()
    db2.br_folders.list.addItem(base)
    db2.search_broken()
    db2.settle()
    out.append(("doctor_broken_found", db2))
    du = doctor.ProjectDoctorDialog(plugin, "used")
    du.used_folders.list.clear()
    du.used_folders.list.addItem(base)
    du.used_target.setText(os.path.join(base, "old place", "roads.shp"))
    du.used_history.setChecked(True)
    du.search_used()
    du.settle()
    out.append(("doctor_used", du))
    out.append(("doctor_rename", doctor.ProjectDoctorDialog(plugin, "rename")))
    health = doc.travel_health(project_folder=root)
    out.append(("package_health", doctor.PackageHealthDialog(plugin, folder=root, parent=win, health=health)))

    # ---- who is using this file
    held = os.path.join(base, "held.csv")
    with open(held, "w", encoding="utf-8") as f:
        f.write("a,b\n1,2\n")
    keep = open(held, "rb")                 # this very program has the file open
    layer = os.path.join(base, "Alpha", "Alpha.gpkg")
    lw = locks.LocksWindow(plugin, held)
    lw.settle()
    out.append(("locks", lw))
    book = os.path.join(base, "book.xlsx")
    open(book, "wb").close()
    with open(os.path.join(base, "~$book.xlsx"), "wb") as f:
        f.write(bytes([5]) + b"Samir" + bytes(60))
    lw2 = locks.LocksWindow(plugin, book)
    lw2.settle()
    out.append(("locks_excel", lw2))
    lw3 = locks.LocksWindow(plugin, os.path.join(base, "nothing.shp"))
    lw3.settle()
    out.append(("locks_missing", lw3))
    lw4 = locks.LocksWindow(plugin, "")
    out.append(("locks_empty", lw4))
    out.append(("_keep", keep))

    # ---- office safety check
    base = os.path.join(base, "office")
    photos = os.path.join(base, "photos")
    os.makedirs(photos, exist_ok=True)
    open(os.path.join(photos, "photos.jsonl"), "a", encoding="utf-8").close()
    ctx = Ctx(get_setting={}.get, cert_folder=os.path.join(base, "cert"), photos_folder=photos)
    hd = health_ui.HealthDialog(plugin, ctx_factory=lambda: ctx)
    hd.settle()
    out.append(("health", hd))
    out.append(("owners", health_ui.OwnersDialog(win, os.path.join(base, "cert"))))
    out.append(("someone_left", health_ui.LeftDialog(win, os.path.join(base, "cert"))))
    out.append(("service_owner", health_ui.ServiceOwnerDialog(win, os.path.join(base, "cert"), "drive", "Google Drive")))
    return out


def run(lang, mode, point, tag):
    lib.boot(lang, point)
    plugin = lib.Plugin(mode)
    windows = build(plugin, lang, os.path.join(lib.WORK, f"{lang}_{mode}{tag}"))
    for name, w in windows:
        if name.startswith("_"):
            continue
        w.show()
        testing.pump(30)
        w.settle() if hasattr(w, "settle") else None
        testing.pump(30)
        bad = lib.clipped(w)
        check(not bad, f"{name} ({lang} {mode}{tag}): no clipped text" + ("" if not bad else " -> " + "; ".join(bad[:3])))
        if SHOTS:
            suffix = f"{lang}_{mode}{tag}" if tag else f"{lang}_{mode}"
            os.makedirs(SHOTS, exist_ok=True)
            w.grab().save(os.path.join(SHOTS, f"{name}_{suffix}.png"))
    for name, w in windows:
        if name == "_keep":
            w.close()
            continue
        if hasattr(w, "release"):
            w.release()
        w.close()
        w.deleteLater()
    testing.pump(0)


for lang, mode, point, tag in VARIANTS:
    run(lang, mode, point, tag)
lib.cleanup()
sys.exit(done())
