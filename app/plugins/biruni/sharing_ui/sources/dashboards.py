"""The live dashboard and its cards (lane B).

The dashboard module's own readers make their tables when they read; listing reads the project and its GeoPackage
read only instead."""
import json
import logging
import os
import sqlite3
import time

from qgis.core import QgsProject, QgsSettings

from ...i18n import tr
from ...safe_files import sqlite_uri
from ..model import Item, StopResult
from .base import Source, ask, loaded, unreadable
from .files import lines_of

_log = logging.getLogger("biruni.sharing")

SCOPE = "biruni"                                  # dashboard.model.SCOPE and its names
CARDS, REVOKED = "biruni_dashboard_cards", "biruni_dashboard_revoked"
CARD_ENTRY, REVOKED_ENTRY = "dashboard_cards", "dashboard_revoked"
REVOKED_KEY = "biruni/dashboard/revoked"          # dashboard.cards.REVOKED_KEY
_WAIT = 0.5


def _entries(project, name):
    raw, ok = project.readEntry(SCOPE, name, "")
    try:
        v = json.loads(raw) if ok and raw else {}
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def gpkg_of(project):
    name = project.fileName()
    if not name:
        return ""
    path = os.path.splitext(os.path.abspath(name))[0] + ".gpkg"      # project.project_gpkg
    return path if os.path.isfile(path) else ""


def read_gpkg(path, table, column):
    """The values of one column, read only and making nothing. [] without the table. sqlite3.Error: unreadable."""
    uri = sqlite_uri(path, mode="ro")
    with open(path, "rb") as f:
        head = f.read(20)
    if len(head) == 20 and head[18] == 2 and not os.path.exists(path + "-wal"):
        uri += "&immutable=1"      # a closed database in WAL mode: a plain open would make -wal and -shm files
    con = sqlite3.connect(uri, uri=True, timeout=_WAIT)
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            return []
        return [r[0] for r in con.execute(f"SELECT {column} FROM {table}")]
    finally:
        con.close()


def cards(project):
    """[payload] of the cards issued for the project."""
    rows, gpkg = [], gpkg_of(project)
    if gpkg:
        for raw in read_gpkg(gpkg, CARDS, "payload"):
            try:
                rows.append(json.loads(raw))
            except (TypeError, ValueError):
                pass
    have = {r.get("id") for r in rows if isinstance(r, dict)}
    rows += [r for r in _entries(project, CARD_ENTRY).values() if isinstance(r, dict) and r.get("id") not in have]
    return [r for r in rows if isinstance(r, dict) and r.get("id")]


def remembered():
    try:
        v = json.loads(QgsSettings().value(REVOKED_KEY, "") or "{}")
        return {str(k) for k in v}
    except (ValueError, TypeError):
        return set()


def revoked(project):
    """(ids, whole): whole False when a list could not be read (the card is then refused by its owner anyway)."""
    ids, whole = remembered() | set(_entries(project, REVOKED_ENTRY)), True
    gpkg = gpkg_of(project)
    if gpkg:
        try:
            ids |= set(read_gpkg(gpkg, REVOKED, "id"))
        except (sqlite3.Error, OSError):
            whole = False
    return ids, whole


def _dock():
    mod = loaded("dashboard.dock")
    return mod._DOCK[0] if mod is not None else None


def _builder_share():
    mod = loaded("dashboard.builder")
    return mod._OWN[0] if mod is not None else None


def _running(sharing):
    return sharing is not None and bool(sharing.running())


def _any_running():
    return _running(getattr(_dock(), "sharing", None)) or _running(_builder_share())


class DashboardsSource(Source):
    name = "dashboards"

    def items(self, plugin, ledger):
        out = []
        for part in (self._live, self._cards):
            try:
                out += part()
            except Exception:  # noqa: BLE001 - a GeoPackage that cannot be read never hides a running share
                _log.exception("sharing: a part of the dashboards could not be read")
                out.append(unreadable(self))
        return out

    def _live(self):
        out = []
        project = QgsProject.instance().fileName()
        for key, sharing, title in (("live", getattr(_dock(), "sharing", None), tr("Live dashboard")),
                                    ("preview", _builder_share(), tr("Dashboard preview"))):
            if not _running(sharing):
                continue
            anywhere = sharing.anywhere is not None and sharing.anywhere.running()
            where = tr("From any network.") if anywhere else tr("On the same Wi-Fi only.")
            out.append(Item(key=f"dashboards:{key}", source=self.name, kind="dash_live", title=title, project=project,
                            who_can="link", reach="open", stop="stop",
                            detail=lines_of(where, tr("Viewers now: {n}").format(n=len(sharing.viewers())),
                                            tr("It stops when the dashboard panel or Biruni is closed."))))
        return out

    def _cards(self):
        project = QgsProject.instance()
        rows = cards(project)
        if not rows:
            return []
        gone, _whole = revoked(project)
        now, on = time.time(), _any_running()
        out = []
        for c in rows:
            end = float(c.get("exp") or 0)
            if c["id"] in gone or c.get("parent") in gone or end < now:
                continue
            name = str(c.get("name") or "")[:80]
            until = tr("Valid until {day}.").format(day="\u2066" + time.strftime("%Y-%m-%d", time.localtime(end)) + "\u2069")
            off = "" if on else tr("It opens only while the dashboard is shared from this computer.")
            since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(c.get("iat") or 0))) if c.get("iat") else ""
            out.append(Item(key=f"dashboards:card:{c['id']}", source=self.name, kind="dash_card",
                            title=name or tr("Dashboard card"), who=name, since=since, project=project.fileName(),
                            who_can="link", reach="open" if on else "paused", stop="revoke",
                            detail=lines_of(tr("Dashboard card"), until, off)))
        return out

    def check(self, plugin, item):
        if item.kind == "dash_live":
            sharing = getattr(_dock(), "sharing", None) if item.key.endswith(":live") else _builder_share()
            return "open" if _running(sharing) else "stopped"
        if item.kind == "dash_card":
            cid = item.key.split(":", 2)[2]
            ids, whole = revoked(QgsProject.instance())
            if cid in ids:
                return "stopped"
            if not whole:
                return "unknown"
            return "open" if _any_running() else "paused"
        return "unknown"

    def stop(self, plugin, item, parent=None, action=""):
        if item.kind == "dash_live":
            return self._stop_live(item)
        if item.kind == "dash_card":
            if not ask(parent, tr("Revoke the card «{n}»? Its link stops working at once.").format(n=item.title)):
                return StopResult(False, self.check(plugin, item), "", cancelled=True)
            return self._revoke(item)
        return StopResult(False, "unknown", "")

    def _stop_live(self, item):
        dock = _dock()
        panel = item.key.endswith(":live")
        sharing = getattr(dock, "sharing", None) if panel else _builder_share()
        lan = getattr(sharing, "lan", None)
        host = getattr(getattr(sharing, "anywhere", None), "host", None)
        if sharing is not None:
            try:
                if panel:
                    dock.stop_sharing()
                else:
                    sharing.stop()
            except Exception:  # noqa: BLE001 - what stayed open is found below
                _log.exception("sharing: the dashboard did not stop cleanly")
        if panel and dock is not None:
            try:       # the panel's two switches say what is true
                for box in (dock.on_lan, dock.on_any):
                    box.blockSignals(True)
                    box.setChecked(_running(dock.sharing))
                    box.blockSignals(False)
                dock._tick()
            except Exception:  # noqa: BLE001
                _log.exception("sharing: the dashboard panel was not brought up to date")
        unknown = False
        try:
            still = _running(sharing)
            if lan is not None:
                still = still or lan.httpd.socket.fileno() != -1
            if host is not None:
                still = still or bool(host.running())
        except Exception:  # noqa: BLE001
            _log.exception("sharing: could not look at what was open")
            unknown, still = True, False
        if still:
            return StopResult(False, "open", tr("Still open: a part of the connection did not close. Press stop again, "
                                                "or close Biruni."))
        if unknown:
            return StopResult(False, "unknown", tr("It was asked to stop, but Biruni could not check that it did."))
        return StopResult(True, "stopped", tr("Stopped. Checked: viewers can no longer reach the dashboard."))

    def _revoke(self, item):
        from ...dashboard import cards as owner

        cid = item.key.split(":", 2)[2]
        project = QgsProject.instance()
        dash = next((c.get("dash", "") for c in cards(project) if c["id"] == cid), "")
        try:
            owner.revoke(cid, dash, project)
        except Exception:  # noqa: BLE001 - the user's settings remember it first; checked below
            _log.exception("sharing: a card was not fully cancelled")
        told = True
        for sharing in (getattr(_dock(), "sharing", None), _builder_share()):
            if _running(sharing):
                try:
                    sharing.service.reload()       # the open sessions of the card are told it ended
                except Exception:  # noqa: BLE001
                    _log.exception("sharing: the open viewers were not told")
                    told = False
        state = self.check(None, item)
        if state != "stopped":
            return StopResult(False, state, tr("Still open: the card could not be cancelled."))
        if not told:
            return StopResult(False, "unknown", tr("The card is cancelled, but viewers who have it open now could not be "
                                                   "told. Stop the dashboard sharing too."))
        return StopResult(True, "stopped", tr("Cancelled. Checked: this card is refused from now on."))

    def show(self, plugin, item):
        from ...dashboard.dock import open_ui

        open_ui(plugin)


SOURCE = DashboardsSource
