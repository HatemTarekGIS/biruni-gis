"""The ways of door "client" (lane C): the published map, the live map, dashboards and the delivery tools."""
import os

from qgis.core import QgsProject
from qgis.PyQt.QtWidgets import QDialog, QInputDialog, QVBoxLayout, QWidget

from ...i18n import tr
from .. import note, registry
from . import (CodeBlock, Commands, PressButton, done, failures, follow, heard, no, remember, run_command, run_way,
               wait_closed, watched, window)

WAYS = ("pub_drive", "pub_file", "web_file", "live_view", "dash_publish", "dash_live", "dash_make",
        "sales_page", "delivery_list",)

DRIVE = "Google Drive"          # what the publishing windows write to the log instead of a path


def _for_whom(kind, title, who, ref):
    """"For whom?" of something that stays online: one line that points at the owner's own record, never at the
    link."""
    if not (who and ref):
        return ""
    from ..ledger import Ledger

    ledger = Ledger()
    for line in ledger.lines():
        if line["kind"] == kind and line["ref"] == ref:
            ledger.forget(line["id"])
    return note(kind, title, who=who, ref=ref, who_can="link")


def _publish_reason(codes, told):
    if codes:
        return failures.reason_of(codes[-1])
    if told:
        return failures.reason_of(told[-1])
    return "cancelled"


def _publish_map(plugin, parent, plan, who):
    from ...pubmap import dialog as pubmap

    codes, told = [], []
    with heard(plugin) as got, watched(pubmap, "_why", codes):
        dialog = pubmap.open_dialog(plugin)
        with watched(dialog, "_tell", told):
            wait_closed(dialog)
    sent = [(t, p) for a, t, p in got if a == "publish_map" and p]
    online = [t for t, p in sent if p == DRIVE]
    if online:
        state = dialog.map.get("state")
        if state == "live":
            return done("pub_drive", ledger_id=_for_whom("pubmap", online[-1], who, dialog.map.get("id")))
        return no("pub_drive", "paused" if state == "paused" else "cancelled")
    files = [(t, p) for t, p in sent if os.path.isabs(p)]
    if files:
        title, path = files[-1]
        return done("pub_file", ledger_id=remember("pubmap_file", path, who, title))
    return no(plan.way, _publish_reason(codes, told))


def _file_dialog(command, action, kind):
    """A way that is one old window which writes one file."""
    def run(plugin, parent, plan, who):
        with heard(plugin) as got:
            run_command(plugin, command)
        sent = [(t, p) for a, t, p in got if a == action and p]
        if not sent:
            return no(plan.way, "cancelled")
        title, path = sent[-1]
        return done(plan.way, ledger_id=remember(kind, path, who, title))

    return run


def _live_block(dock):
    block = CodeBlock(dock.qr.pixmap(), ((tr("Copy link"), dock, "_copy"),))
    share = dock.share
    block.over = lambda: "" if dock.share is share else tr("Stopped. This link does not open the map now.")
    return block


def _live_done(way, dock):
    outcome = done(way, _live_block(dock))
    outcome.watch = follow(dock.state, lambda: dock.share is not None)
    return outcome


def _live(plugin, parent, plan, who):
    from ...live_share import dock as live
    from ...live_share.gate import APPROVE

    dock = live.open_dock(plugin)
    if dock.share is not None:                  # running as the user set it: shown, nothing changed
        return _live_done(plan.way, dock)
    # the door always begins with "only the people I let in" for one day; the panel's saved choice stays as it was
    for box, value in ((dock.entry, APPROVE), (dock.time, live.DAY)):
        box.blockSignals(True)
        box.setCurrentIndex(box.findData(value))
        box.blockSignals(False)
    dock.start()
    if dock.share is None:
        reason = failures.reason_of(dock.state.text())
        return no(plan.way, "connect" if reason == "unknown" else reason)
    return _live_done(plan.way, dock)


def _pick_dashboard(plugin, parent):
    """-> (dashboard id, "") or (None, reason)."""
    from ...dashboard import model

    boards = model.load_all(QgsProject.instance())
    if not boards:
        return None, "no_dashboard"
    if len(boards) == 1:
        return boards[0]["id"], ""
    names = [str(b.get("title") or b["id"]) for b in boards]
    if len(set(names)) < len(names):
        names = [f"{i}. {n}" for i, n in enumerate(names, 1)]
    name, ok = QInputDialog.getItem(window(plugin, parent), tr("Dashboard"), tr("Which dashboard?"), names, 0, False)
    if not ok:
        return None, "cancelled"
    return boards[names.index(name)]["id"], ""


def _publish_dashboard(plugin, parent, plan, who):
    from ...dashboard import pub_dialog
    from ...ui_kit.dialogs import run_dialog

    dash_id, why = _pick_dashboard(plugin, parent)
    if dash_id is None:
        return no(plan.way, why)
    codes, told = [], []
    box = QDialog(window(plugin, parent))
    box.setWindowTitle(tr("Dashboard"))
    with heard(plugin) as got, watched(pub_dialog, "_why", codes):
        page = pub_dialog.open_page(plugin, dash_id, box)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(page)
        page.closed.connect(box.reject)
        box.resize(940, 640)
        with watched(page, "_tell", told):
            run_dialog(box)
    sent = [(t, p) for a, t, p in got if a == "publish_dashboard" and p]
    online = [t for t, p in sent if p == DRIVE]
    if online:
        state = page.item.get("state")
        if state == "live":
            return done(plan.way, ledger_id=_for_whom("pubdash", online[-1], who, dash_id))
        return no(plan.way, "paused" if state == "paused" else "cancelled")
    files = [(t, p) for t, p in sent if os.path.isabs(p)]
    if files:
        title, path = files[-1]
        return done(plan.way, ledger_id=remember("pubdash_file", path, who, title))
    return no(plan.way, _publish_reason(codes, told))


def _live_dashboard(plugin, parent, plan, who):
    from ...dashboard import dock as dashboards

    dash_id, why = _pick_dashboard(plugin, parent)
    if dash_id is None:
        return no(plan.way, why)
    run_command(plugin, "dashboard")
    dock = dashboards._DOCK[0]
    dock.refresh(select=dash_id)
    was = dock.sharing is not None and bool(dock.sharing.running())
    card = dock.share()                         # the panel's own "Share": turns sharing on, then asks for the card
    if card is not None:
        return done(plan.way) if dock.sharing is not None and dock.sharing.running() else no(plan.way, "connect")
    dialog = getattr(dock, "_card_dlg", None)
    tool = getattr(dialog, "tool", None)
    if tool is not None and plugin.iface.mapCanvas().mapTool() is tool:    # the window hid to draw a zone
        return no(plan.way, "drawing")
    if not was:                                 # no card was made: do not leave sharing on behind the user
        dock.on_lan.setChecked(False)
    return no(plan.way, "cancelled")


def _make_dashboard(plugin, parent, plan, who):
    from ..facts import has_dashboard

    run_command(plugin, "dashboard_builder")
    return done(plan.way) if has_dashboard() else no(plan.way, "cancelled")


def _delivery(plugin, parent, plan, who):
    """The list of the delivery tools: each button runs the old command."""
    from ...commands import CATALOG

    box = QWidget()
    box.setObjectName("BiruniSharingDelivery")
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    commands = Commands(plugin)
    for cid in DELIVERY:
        if cid in CATALOG and cid in registry.commands("client"):
            layout.addWidget(PressButton(tr(CATALOG[cid].label).replace("\n", " "), commands, "press", (cid,)))
    return done(plan.way, box)


DELIVERY = ("copies_certificate", "copies_mark", "copies_share_hidden", "scrub_file", "seal_files", "delivery_check")

_TABLE = {"pub_drive": _publish_map, "pub_file": _publish_map,
          "web_file": _file_dialog("web_map", "web_map", "web_map"),
          "live_view": _live, "dash_publish": _publish_dashboard, "dash_live": _live_dashboard,
          "dash_make": _make_dashboard, "sales_page": _file_dialog("sales_map", "sales_map", "sales_page"),
          "delivery_list": _delivery}


def run(plugin, parent, plan, who=""):
    """Open or press the old tool of plan.way -> model.Outcome."""
    return run_way(_TABLE, plugin, parent, plan, who)
