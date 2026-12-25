"""See My Map (lane B)."""
import datetime as dt
import logging
import time

from qgis.core import QgsProject

from ...i18n import tr
from ..model import Item, StopResult
from .base import Source, loaded
from .files import lines_of

_log = logging.getLogger("biruni.sharing")


def _dock(plugin):
    mod = loaded("live_share.dock")
    return mod._DOCK.get(id(plugin)) if mod is not None else None


class LiveSource(Source):
    name = "live"

    def items(self, plugin, ledger):
        dock = _dock(plugin)
        share = getattr(dock, "share", None)
        if share is None:
            return []
        entry = share.gate.entry
        who = {"approve": "approved", "code": "link_code"}.get(entry, "link")
        since = ""
        if share.started:
            then = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=time.monotonic() - share.started)
            since = then.strftime("%Y-%m-%dT%H:%M:%SZ")
        return [Item(key="live:map", source=self.name, kind="live", title=tr("Live map"), since=since,
                     project=QgsProject.instance().fileName(), who_can=who, reach="open", stop="stop",
                     detail=lines_of(tr("Viewers now: {n}").format(n=share.viewers),
                                     tr("The link stops working when Biruni or the project is closed.")))]

    def check(self, plugin, item):
        return "open" if getattr(_dock(plugin), "share", None) is not None else "stopped"

    def stop(self, plugin, item, parent=None, action=""):
        dock = _dock(plugin)
        share = getattr(dock, "share", None)
        server, host = getattr(share, "server", None), getattr(share, "host", None)
        if share is not None:
            try:
                dock.stop()
            except Exception:  # noqa: BLE001 - what stayed open is found below
                _log.exception("sharing: See My Map did not stop cleanly")
        unknown = False
        try:
            still = getattr(dock, "share", None) is not None
            if server is not None:
                still = still or server.httpd.socket.fileno() != -1
            if host is not None:
                still = still or bool(host.running())
        except Exception:  # noqa: BLE001 - "unknown" is said, never "closed"
            _log.exception("sharing: could not look at what was open")
            unknown, still = True, False
        if still:
            return StopResult(False, "open", tr("Still open: a part of the connection did not close. Press stop again, "
                                                "or close Biruni."))
        if unknown:
            return StopResult(False, "unknown", tr("It was asked to stop, but Biruni could not check that it did."))
        return StopResult(True, "stopped", tr("Stopped. Checked: the link no longer opens the map."))

    def show(self, plugin, item):
        from ...live_share.dock import open_dock

        open_dock(plugin)


SOURCE = LiveSource
