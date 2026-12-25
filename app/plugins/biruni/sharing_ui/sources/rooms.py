"""Team rooms (lane B): the open room, and joins still waiting for the host."""
import json
import logging

from qgis.core import QgsProject, QgsSettings

from ...i18n import tr
from ..model import Item, StopResult
from .base import Source, loaded, unreadable
from .files import lines_of

_log = logging.getLogger("biruni.sharing")

PENDING_KEY = "biruni/team/pending-joins"       # team.session.PENDING_KEY


def _node():
    team = loaded("team")
    return team.current() if team is not None else None


def _count(node):
    """Members here now, this computer included (as the team panel counts them)."""
    return 1 + sum(1 for m in node.roster if m.get("state") != "out" and m["id"] != node.me_id
                   and (m["id"] in node.presence or (m.get("host") and node.state == "connected")))


def _pending():
    """(room name, when) of joins waiting for the host. The codes are not opened."""
    try:
        items = json.loads(QgsSettings().value(PENDING_KEY, "[]") or "[]")
    except (TypeError, ValueError):
        return []
    return [(str(i.get("room") or ""), i.get("ts") or 0) for i in items if isinstance(i, dict)] \
        if isinstance(items, list) else []


class RoomsSource(Source):
    name = "rooms"

    def items(self, plugin, ledger):
        out = []
        for part in (self._open_room, self._waiting):
            try:
                out += part()
            except Exception:  # noqa: BLE001
                _log.exception("sharing: the room could not be read")
                out.append(unreadable(self))
        return out

    def _open_room(self):
        node = _node()
        if node is None:
            return []
        host = node.role == "host"
        folder = node.store.get("folder_carrier") or ""
        more = []
        if host and node.hub is not None:
            more.append(("change_code", tr("Change the code")))
        if folder:
            more.append(("open_sharing", tr("Open the folder's sharing")))
        who = tr("This computer holds the room.") if host else tr("You are a member of this room.")
        shared = tr("The folder is still shared in Google Drive; only you can unshare it there.") if folder else ""
        return [Item(key="rooms:current", source=self.name, kind="room",
                     title=str(node.store.get("room_name", "") or tr("Team room")),
                     project=QgsProject.instance().fileName(), who_can="members", reach="open", stop="leave",
                     detail=lines_of(who, tr("Members here now: {n}").format(n=_count(node)), shared),
                     more=tuple(more))]

    def _waiting(self):
        return [Item(key=f"rooms:pending:{int(float(ts or 0))}", source=self.name, kind="room_pending",
                     title=name or tr("Team room"), who_can="members", reach="unknown",
                     detail=tr("Waiting for the host to let you in.")) for name, ts in _pending()]

    def check(self, plugin, item):
        if item.kind != "room":
            return "unknown"
        return "open" if _node() is not None else "stopped"

    def stop(self, plugin, item, parent=None, action=""):
        if item.kind != "room":
            return StopResult(False, "unknown", "")
        node = _node()
        if node is None:
            return StopResult(True, "stopped", tr("No room is open now."))
        from ...team.dock import open_dock

        dock = open_dock(plugin)
        if dock.node is not node:
            dock.attach(node)
        if action == "change_code":
            return self._change_code(dock, node)
        if action == "open_sharing":
            return self._open_sharing(dock, node)
        return self._leave(dock, node)

    def _leave(self, dock, node):
        host = node.role == "host"
        folder = node.store.get("folder_carrier") or ""
        hub, direct, tunnel = node.hub, getattr(node, "link", None), getattr(node, "tunnel", None)
        server = getattr(hub, "server", None)
        page = getattr(direct, "host", None)
        key = node.keys.key
        unsent = False
        if not host:
            try:
                unsent = bool(node.store.outbox(1))
            except Exception:  # noqa: BLE001 - only a warning
                _log.exception("sharing: could not look at what was not sent")
        try:
            dock.leave()               # the panel's own question, then its own close
        except Exception:  # noqa: BLE001 - what stayed open is found below
            _log.exception("sharing: the room did not close cleanly")
        if _node() is node and dock.node is node:
            return StopResult(False, "open", tr("Nothing was changed. The room is still open."))
        unknown = False
        try:
            still = _node() is node
            if server is not None:
                still = still or server.socket.fileno() != -1
            if page is not None:
                still = still or bool(page.running())
            if tunnel is not None:
                still = still or tunnel.proc.poll() is None
            link = loaded("team.link")
            if link is not None and not host:
                still = still or link.link_key(key) in link._MEMBERS
            carrier = loaded("team.folder")
            if carrier is not None and carrier.current() is not None:
                still = still or carrier.current().node is node
        except Exception:  # noqa: BLE001 - "unknown" is said, never "closed"
            _log.exception("sharing: could not look at what was open")
            unknown, still = True, False
        if still:
            return StopResult(False, "open", tr("Still open: a part of the room did not close. Press it again, or close "
                                                "Biruni."))
        if unknown:
            return StopResult(False, "unknown", tr("It was asked to stop, but Biruni could not check that it did."))
        shared = tr("The folder is still shared in Google Drive; only you can unshare it there.") if folder else ""
        if host:
            said = lines_of(tr("Closed. Checked: this computer no longer answers for the room. Members keep their "
                               "copies."), tr("It opens again when you open this project."), shared)
        else:
            said = lines_of(tr("You left the room. Your copy stays on this computer."),
                            tr("Some of your changes had not reached the room.") if unsent else "", shared)
        return StopResult(True, "stopped", said)

    def _change_code(self, dock, node):
        before = getattr(node.hub, "rekey", None)
        try:
            dock._change_code()
        except Exception:  # noqa: BLE001
            _log.exception("sharing: the room's code was not changed")
        if getattr(node.hub, "rekey", None) is before:
            return StopResult(False, "open", tr("The code was not changed."))
        return StopResult(True, "open", tr("The room switches to the new code in a few seconds. Members who are not "
                                           "connected now need it from you."))

    def _open_sharing(self, dock, node):
        from ...team import drive_ui

        drive_ui.DriveRoomDialog(node, dock)._open_web()      # Google Drive in the browser, the folder's name copied
        return StopResult(True, "open", tr("Google Drive is opened and the folder's name is copied: unshare it there."))

    def show(self, plugin, item):
        from ...team.dock import open_dock

        open_dock(plugin)


SOURCE = RoomsSource
