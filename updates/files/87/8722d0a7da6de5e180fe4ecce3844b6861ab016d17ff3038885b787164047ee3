"""The ways of door "team" (lane C): the room, its files, copies and the review page."""
import contextlib
import os
import time

from qgis.PyQt.QtCore import QCoreApplication

from ...i18n import tr
from . import CodeBlock, copy_text, done, heard, no, remember, run_command, run_way

WAYS = ("room_show", "room_drive", "room_direct", "room_files", "room_join", "copy_ticket", "copy_plain",
        "package_zip", "review_page",)


class _Code:
    """The room code's two actions, both the old ones (drive_ui.show_qr)."""

    def __init__(self, node, parent):
        self.node, self.parent = node, parent

    def copy(self):
        from ...team import session

        copy_text(session.room_code(self.node))

    def picture(self):
        from ...team import drive_ui

        drive_ui.show_qr(self.node, self.parent)


def _code_block(node, parent):
    from ...team import session

    code, shown = _Code(node, parent), session.room_code(node)
    block = CodeBlock(None, ((tr("Copy code"), code, "copy"), (tr("Show the code as a picture"), code, "picture")),
                      text=shown)

    def over():
        from ... import team

        if team.current() is not node:
            return tr("The room is closed on this computer.")
        if session.room_code(node) != shown:
            return tr("The room has a new code. It is in the room panel.")
        return ""

    block.over = over
    return block


def _show_room(plugin, parent, plan, who):
    from ... import team

    run_command(plugin, "team_room")
    return done(plan.way) if team.current() is not None else no(plan.way, "opened")


@contextlib.contextmanager
def _preset(module, way_is_drive):
    """The room window of the next open_room() comes with this way ticked. -> the windows that were made."""
    real = module.OpenDialog
    made = []

    class Preset(real):
        def __init__(self, parent):
            super().__init__(parent)
            (self.way_drive if way_is_drive else self.way_net).setChecked(True)
            made.append(self)

        def accept(self):
            self.chosen = (bool(self.way_drive.isChecked()), bool(self.layers()))
            super().accept()

    module.OpenDialog = Preset
    try:
        yield made
    finally:
        module.OpenDialog = real


def _open_room(plugin, parent, plan, who):
    from ...team import dock as team_dock

    dock = team_dock.open_dock(plugin)
    if dock.node is not None:                      # one room a project: the open one is shown, no second is made
        return done(plan.way, _code_block(dock.node, dock))
    with _preset(team_dock, plan.way == "room_drive") as made:
        dock.open_room()
    chosen = getattr(made[-1], "chosen", None) if made else None
    node = dock.node
    if node is None:
        return no(plan.way, "error" if chosen and chosen[1] else "cancelled")
    if chosen and chosen[0] and not node.store.get("folder_carrier"):
        return no(plan.way, "drive_folder", _code_block(node, dock))
    return done(plan.way, _code_block(node, dock))


def _join(plugin, parent, plan, who):
    from ...team import dock as team_dock
    from ...team import session

    dock = team_dock.open_dock(plugin)
    if dock.node is not None:
        return no(plan.way, "in_room")
    ready = set(dock._ready)
    pending = {p["tag"] for p in session.pending_joins()}
    dock.join_room()
    if dock.node is not None:
        return done(plan.way)
    if set(dock._ready) - ready:
        return no(plan.way, "join_later")
    if {p["tag"] for p in session.pending_joins()} - pending:
        return no(plan.way, "waiting")
    return no(plan.way, "cancelled")


def _files(plugin, parent, plan, who):
    from ... import team

    if team.current() is None:
        run_command(plugin, "team_room")
        return no(plan.way, "need_room")
    run_command(plugin, "team_pigeon")
    return no(plan.way, "opened")


def _written(path, since):
    """The side file of a Diwan copy is written only after the copy itself was."""
    from ...diwan.store import SIDE

    try:
        return os.path.getmtime(path + SIDE) >= since - 2 and os.path.exists(path)
    except OSError:
        return False


@contextlib.contextmanager
def _chosen_path(module):
    """The file name the next "save as" window of this module returns."""
    real = module.QFileDialog
    got = []

    class Chooser(real):
        @staticmethod
        def getSaveFileName(*args, **kwargs):   # noqa: N802
            path, chosen = real.getSaveFileName(*args, **kwargs)
            if path:
                got.append(path if os.path.splitext(path)[1] else path + ".shp")     # as export() does
            return path, chosen

    module.QFileDialog = Chooser
    try:
        yield got
    finally:
        module.QFileDialog = real


def _copy(plugin, parent, plan, who):
    from ... import background
    from ...diwan import dock as diwan_dock
    from ...diwan import live

    dock = diwan_dock.open_dock(plugin)
    layer = dock.layer()
    if layer is None or live.diwan_of(layer) is None:
        return no(plan.way, "no_history")
    start = time.time()
    with _chosen_path(diwan_dock) as got:
        dock.export()
        while got and not _written(got[-1], start) and background.busy():    # the copy may be written beside
            QCoreApplication.processEvents()
            time.sleep(0.02)
    if not got or not _written(got[-1], start):
        return no(plan.way, "cancelled")
    path = got[-1]
    return done(plan.way, ledger_id=remember("copy", path, who))


def _package(plugin, parent, plan, who):
    path = plugin.project.package()                # what the command "package" does; None: nothing was written
    if not path:
        return no(plan.way, "cancelled")
    return done(plan.way, ledger_id=remember("zip", path, who))


def _review(plugin, parent, plan, who):
    with heard(plugin) as got:
        run_command(plugin, "review_send")
    sent = [(t, p) for a, t, p in got if a == "review_send" and p]
    if not sent:
        return no(plan.way, "cancelled")
    title, path = sent[-1]
    return done(plan.way, ledger_id=remember("review_page", path, who, title))


_TABLE = {"room_show": _show_room, "room_drive": _open_room, "room_direct": _open_room, "room_files": _files,
          "room_join": _join, "copy_ticket": _copy, "copy_plain": _copy, "package_zip": _package,
          "review_page": _review}


def run(plugin, parent, plan, who=""):
    """Open or press the old tool of plan.way -> model.Outcome."""
    return run_way(_TABLE, plugin, parent, plan, who)


