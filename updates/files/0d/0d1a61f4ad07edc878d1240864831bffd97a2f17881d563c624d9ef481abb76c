"""Published maps and published dashboards (lane B).

Listing reads the two stores of this computer and writes nothing (``maps.load`` writes when a project moved). Pause
and remove are the publish window's own calls to Google Drive, and Drive is then asked what is true: "stopped" is
never taken from the press, nor from "not found" alone (another Google account sees nothing of the file)."""
import base64
import json
import logging
import os
import time

from qgis.core import QgsProject, QgsSettings

from ...i18n import tr
from ..model import Item, StopResult
from .base import Source, ask, loaded, unreadable
from .files import current_project, ledger_of, lines_of, project_id, project_line

_log = logging.getLogger("biruni.sharing")

MAPS_KEY = "biruni/pubmap/maps"          # pubmap.maps.SETTING
DASH_KEY = "biruni/pubdash/items"        # dashboard.pub_store.SETTING
OLD_DAYS = 90
_busy = [False]


def records(store):
    """{slot: record} of one of the two stores."""
    mod = loaded("pubmap.maps" if store == "map" else "dashboard.pub_store")
    if mod is not None:
        return mod._all()
    try:
        d = json.loads(QgsSettings().value(MAPS_KEY if store == "map" else DASH_KEY, "") or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def readable(rec):
    """Can this Windows user open the record's key?"""
    from ...field_photos.tunnel import unprotect

    try:
        return len(base64.b64decode(unprotect(rec["key"]) or "")) == 32
    except (KeyError, TypeError, ValueError):
        return False


def _split(store, slot):
    """(project path, dashboard id)"""
    if store == "map":
        return slot, ""
    path, _sep, dash = slot.rpartition("|")
    return path, dash


def _state(rec):
    return {"live": "online", "paused": "paused"}.get(rec.get("state"), "unknown")


def _find(key):
    """-> (store, slot, record) of an item's key "pubmaps:<store>:<id>", or (store, "", None)."""
    _src, store, mid = key.split(":", 2)
    for slot, rec in records(store).items():
        if isinstance(rec, dict) and rec.get("id") == mid:
            return store, slot, rec
    return store, "", None


class _Window:
    """The publish window's own way of talking to Google (sign-in, a thread, a progress box), without the window."""

    def __new__(cls, parent):
        from qgis.PyQt.QtCore import Qt
        from qgis.PyQt.QtWidgets import QProgressDialog

        from ...pubmap import dialog

        def progress(self, text, cancel=""):
            p = QProgressDialog(text, cancel, 0, 100, parent)
            if not cancel:
                p.setCancelButton(None)
            p.setMinimumDuration(0)
            p.setAutoClose(False)
            p.setAutoReset(False)
            p.setWindowModality(Qt.WindowModality.WindowModal)
            p.setWindowTitle(tr("What is shared now"))
            p.setValue(0)
            return p

        owner = dialog.PublishMapDialog
        runner = type("Runner", (), {"_work": owner._work, "_sign_in": owner._sign_in,
                                     "_open_browser": owner._open_browser, "_progress": progress})
        return runner()


def talk(parent, fn):
    """fn(drive) with a working sign-in, the window staying alive. DriveError."""
    from ...pubmap import gdrive

    win = _Window(parent)
    text = tr("Talking to Google Drive…")
    if not gdrive.Drive.signed_in():
        win._sign_in()
    d = gdrive.Drive()
    try:
        return win._work(lambda _p, _c: fn(d), text)
    except gdrive.DriveError as e:
        if e.code != "signin":
            raise
        win._sign_in()
        return win._work(lambda _p, _c: fn(d), text)


def look(drive, fid):
    """What Drive says of the file now: "online" | "paused" | "missing" (not seen by this account). DriveError."""
    from ...pubmap import gdrive

    try:
        drive._get(drive._file(fid) + "?fields=id")
        return "online" if drive._public(fid) else "paused"
    except gdrive.DriveError as e:
        if e.code == "gone":
            return "missing"
        raise


def _why(e):
    from ...pubmap.dialog import _why as words

    return words(e)


class PubMapsSource(Source):
    name = "pubmaps"

    def items(self, plugin, ledger):
        out = []
        who = {}
        try:            # "for whom": the line that points at the published record
            who = {(r["kind"], r["ref"]): r["who"] for r in ledger_of(ledger).lines() if r["ref"] and r["who"]}
        except Exception:  # noqa: BLE001 - the rows are shown without the names
            _log.exception("sharing: the list of what was shared could not be read")
        for store in ("map", "dash"):
            try:
                out += self._rows(store, who)
            except Exception:  # noqa: BLE001 - one store never hides the other
                _log.exception("sharing: what was published could not be read")
                out.append(unreadable(self))
        return out

    def _rows(self, store, who):
        out = []
        now = time.time()
        for slot, rec in records(store).items():
            if not isinstance(rec, dict) or not rec.get("id"):
                continue
            if rec.get("state") not in ("live", "paused") and not rec.get("file"):
                continue                      # never put online: its file is a line of the files
            path, dash = _split(store, slot)
            mine = project_id(path) == current_project()
            when = rec.get("when") if isinstance(rec.get("when"), (int, float)) else 0
            old = ""
            if rec.get("state") == "live" and when and now - when > OLD_DAYS * 86400:
                old = tr("Published {n} days ago. Still needed?").format(n=int((now - when) // 86400))
            kind = "pubmap" if store == "map" else "pubdash"
            label = tr("Published map") if store == "map" else tr("Published dashboard")
            state, stop, more, why = _state(rec), "none", (), ""
            if not readable(rec):
                why = tr("It cannot be managed from here: only the Windows user who published it can.")
            elif rec.get("file"):
                if state == "paused":
                    stop, more = "remove", (("check_now", tr("Check now")),)
                else:
                    stop = "pause"
                    more = (("remove", tr("Remove from the internet")), ("check_now", tr("Check now")))
            since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when)) if when else ""
            person = who.get((kind, str(rec["id"] if store == "map" else dash)), "")
            out.append(Item(key=f"{self.name}:{store}:{rec['id']}", source=self.name, kind=kind, who=person,
                            title=str(rec.get("title") or "") or label, since=since, project=path, who_can="link",
                            reach=state, stop=stop, more=more, here=mine,
                            detail=lines_of(label, why, old, project_line(path))))
        return out

    def check(self, plugin, item):
        """What this computer's record says (no network: "Check now" asks Google)."""
        _store, _slot, rec = _find(item.key)
        if rec is None or not (rec.get("file") or rec.get("state")):
            return "stopped"
        return _state(rec)

    def stop(self, plugin, item, parent=None, action=""):
        action = action or item.stop
        if action not in ("pause", "remove", "check_now"):
            return StopResult(False, self.check(plugin, item), "")
        if _busy[0]:
            return StopResult(False, "unknown", tr("Google Drive is still being asked. Wait a moment."))
        store, slot, rec = _find(item.key)
        if rec is None or not rec.get("file") or not readable(rec):
            return StopResult(False, "unknown", tr("It cannot be managed from here: only the Windows user who published "
                                                   "it can."))
        if action == "remove":
            question = tr("Remove this map for good? Its link stops working, the file is deleted from your Google Drive, "
                          "and copies on readers' devices are erased when they next open it with internet.") \
                if store == "map" else \
                tr("Remove this dashboard for good? Its link stops working, the file is deleted from your Google Drive, "
                   "and copies on readers' devices are erased when they next open it with internet.")
            if not ask(parent, question):
                return StopResult(False, self.check(plugin, item), "", cancelled=True)
        _busy[0] = True
        try:
            return self._ask_drive(plugin, parent, store, slot, rec, action)
        finally:
            _busy[0] = False

    def _ask_drive(self, plugin, parent, store, slot, rec, action):
        from ...pubmap import gdrive

        fid = rec["file"]

        def go(d):
            if look(d, fid) == "missing":
                return "missing", None, ""
            error = None
            if action != "check_now":
                try:
                    d.pause(fid) if action == "pause" else d.remove(fid)
                except gdrive.DriveError as e:
                    error = e
            try:
                return look(d, fid), error, "seen"
            except gdrive.DriveError as e:
                return "unknown", error or e, "seen"

        try:
            seen, error, first = talk(parent, go)
        except gdrive.DriveError as e:
            return StopResult(False, "unknown", lines_of(
                "" if e.code == "cancelled" else _why(e),
                tr("Biruni could not check. Treat the link as still working, and try again.")))
        if seen == "missing":
            if action == "remove" and error is None and first == "seen":
                seen = "gone"           # this account saw it a moment ago and removed it
            else:
                return StopResult(False, "unknown", tr(
                    "This Google account does not see the file: it was removed already, or it was published with "
                    "another account. Nothing was changed."))
        if seen == "gone":
            self._keep(plugin, store, slot, rec, "removed")
            return StopResult(True, "stopped", tr("Removed. Checked: the link no longer opens. A copy already opened on a "
                                                  "device stays there until that device is online again."))
        if seen in ("online", "paused"):
            self._keep(plugin, store, slot, rec, "live" if seen == "online" else "paused")
        why = _why(error) if error is not None else ""
        if action == "check_now":
            said = {"online": tr("Online: the link opens."), "paused": tr("Paused: the link does not open.")}
            return StopResult(seen != "unknown", seen,
                              said.get(seen) or lines_of(why, tr("Biruni could not check. Treat the link as still "
                                                                 "working, and try again.")))
        if seen == "paused" and action == "pause":
            return StopResult(True, "paused", tr("Paused. Checked: the link does not open."))
        if seen == "online":
            return StopResult(False, "online", lines_of(tr("Still open: the link still works."), why))
        if seen == "paused":
            return StopResult(False, "paused", lines_of(
                tr("The file is still in Google Drive, not open to the link. Try removing it again."), why))
        return StopResult(False, "unknown", lines_of(
            why, tr("Biruni could not check. Treat the link as still working, and try again.")))

    def _keep(self, plugin, store, slot, rec, state):
        """Write what Drive says into the owner's record, with the owner's own save."""
        try:
            path, dash = _split(store, slot)
            if project_id(path) == current_project():
                project = QgsProject.instance()
            else:
                project = QgsProject()          # only names the record; nothing of it is written to disk
                project.setFileName(path)
            if store == "map":
                from ...pubmap import maps as owner

                m = owner.load(project)
                if m["id"] != rec["id"]:
                    return
                if state == "removed":
                    new = owner.new()
                    m.update({k: new[k] for k in ("id", "key", "rev", "file", "state", "pub", "when")})
                else:
                    m["state"] = state
                owner.save(m, project)
                win = getattr(plugin, "_publish_map_dialog", None)
                if win is not None and getattr(win, "map", {}).get("id") == rec["id"]:
                    win.map.update({k: m[k] for k in ("id", "key", "rev", "file", "state", "pub", "when")})
            else:
                from ...dashboard import pub_store as owner

                m = owner.load(dash, project)
                if m["id"] != rec["id"]:
                    return
                if state == "removed":
                    owner.fresh(m)
                else:
                    m["state"] = state
                owner.save(m, dash, project)
        except Exception:  # noqa: BLE001 - what Drive said is told to the user either way
            _log.exception("sharing: the record of a published file was not brought up to date")

    def show(self, plugin, item):
        if item.kind == "pubmap":
            from ...pubmap.dialog import open_dialog

            open_dialog(plugin)
        else:
            from ...dashboard.dock import open_ui

            open_ui(plugin)


SOURCE = PubMapsSource
