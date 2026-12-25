"""Photos, vehicles, one code per surveyor, the phone as GPS, the phone page on this network (lane B).

Field Photos' own ``stop()`` keeps the wish to receive again with the project: a stop from here also forgets the wish
(through its own ``toggle()`` and ``resume.remember``). After every stop the objects that were open are looked at."""
import json
import logging
import os
import threading
import time

from qgis.core import QgsProject, QgsSettings

from ...i18n import tr
from ..model import Item, StopResult
from .base import Source, ask, loaded, unreadable
from .files import current_project, lines_of, project_id, project_line, short_id

_log = logging.getLogger("biruni.sharing")

WISHED = "field-photos/receiving"              # field_photos.resume.KEY (read here: listing imports no owner)
MODE_KEY = "biruni/field-photos/mode"
MADE_KEY = "biruni/field-photos/bridge-key-made"
SURVEYORS = "surveyor_keys.json"               # field_photos.server.SURVEYOR_KEYS_NAME
GPS_MODES = ("browser", "bridge", "listen")    # the ways in which something of this computer waits for a phone
_FOLDER_WAIT = 1.0             # a photo folder on a drive that does not answer never holds the window
_PARTS = ("server", "bridge", "tunnel", "_bridge_tunnel", "drive", "mailbox", "_downloading")


def _dock(plugin):
    mod = loaded("field_photos.dock")
    return mod._DOCK.get(id(plugin)) if mod is not None else None


def _alive(dock):
    return dock is not None and any(getattr(dock, n, None) is not None for n in _PARTS)


def _receiving(dock):
    return dock is not None and (getattr(dock, "server", None) is not None
                                 or getattr(dock, "_downloading", None) is not None)


def _wished():
    """The project files left receiving."""
    try:
        v = json.loads(QgsSettings().value(WISHED, "[]") or "[]")
    except (TypeError, ValueError):
        return []
    return [x for x in v if isinstance(x, str) and x] if isinstance(v, list) else []


def _wished_for(path):
    key = project_id(path)
    return bool(key) and any(project_id(x) == key for x in _wished())


def _forget(path):
    """Take one project (not necessarily the open one) off the list of those left receiving."""
    key = project_id(path)
    if key:
        QgsSettings().setValue(WISHED, json.dumps([x for x in _wished() if project_id(x) != key]))


def _started_for(dock):
    """The project file receiving was started for. It goes on when another project is opened."""
    path = getattr(dock, "started_for", None)
    return path if isinstance(path, str) else QgsProject.instance().fileName()


def _running_project(dock):
    """The project of what is running now, else the open one."""
    return _started_for(dock) if _alive(dock) else QgsProject.instance().fileName()


def _other_line(path):
    if not path or project_id(path) == current_project():
        return ""
    return lines_of(project_line(path), tr("Started for that project; it keeps receiving while another one is open."))


def _flag_on(dock):
    from ...field_photos import policy       # loaded with the panel

    return bool(policy.load(dock._cert_folder()).get("veh"))


def _folder(dock):
    if dock is not None:
        return dock._active_folder()
    from ...field_photos import folders       # only settings and the project: it opens and writes nothing

    return folders.folder_for()


def _surveyors(folder):
    """(qr_mode, {id: entry}) of the folder's file. The secrets in it are never opened. OSError/ValueError: unreadable."""
    path = os.path.join(folder, SURVEYORS)
    if not os.path.isfile(path):
        return "shared", {}
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    survs = d.get("surveyors") if isinstance(d, dict) else None
    if not isinstance(survs, dict):
        raise ValueError("not a list of surveyors")
    return ("per_surveyor" if d.get("qr_mode") == "per_surveyor" else "shared",
            {str(k): v for k, v in survs.items() if isinstance(v, dict)})


def _within(seconds, fn):
    """fn() in a thread of its own; TimeoutError when the disk does not answer in time."""
    box = {}

    def go():
        try:
            box["value"] = fn()
        except Exception as e:  # noqa: BLE001 - raised to the caller
            box["error"] = e

    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(seconds)
    if "error" in box:
        raise box["error"]
    if "value" not in box:
        raise TimeoutError("the folder did not answer")
    return box["value"]


def _hub(plugin):
    mod = loaded("phone_hub.dock")
    return mod._DOCK.get(id(plugin)) if mod is not None else None


def _gps(plugin):
    dock = getattr(plugin, "tracking", None)
    return dock, getattr(dock, "source", None)


def _closed(obj, probe):
    """True when the object that was open is closed now, False when it is not, None when that cannot be seen."""
    if obj is None:
        return True
    try:
        return bool(probe(obj))
    except Exception:  # noqa: BLE001 - "unknown" is said, never "closed"
        _log.exception("sharing: could not look at what was open")
        return None


def _socket_closed(server):
    return server.httpd.socket.fileno() == -1


def _process_gone(host):
    return not host.running()


def _link_gone(link):
    return link._stop.is_set() and link._tunnel is None


def _verdict(results):
    if False in results:
        return "open"
    return "unknown" if None in results else "stopped"


class PhonesSource(Source):
    name = "phones"

    # ---- the list ------------------------------------------------------------------------------------------------
    def items(self, plugin, ledger):
        out = []
        for part in (self._photos, self._waiting, self._codes, self._gps_row, self._hub_row):
            try:
                out += part(plugin)
            except Exception:  # noqa: BLE001 - a broken file of codes never hides that photos are being received
                _log.exception("sharing: a part of the phones could not be read")
                out.append(unreadable(self))
        return out[:1] if out and all(i.kind == "unreadable" for i in out) else out

    def _photos(self, plugin):
        dock = _dock(plugin)
        if not _alive(dock):
            return []
        mode = str(dock.mode.currentData() or "")
        project = _started_for(dock)
        feed = loaded("statusbar.feed")
        n = int((feed.current.get("phones") or {}).get("count", 0)) if feed is not None else 0
        age = ""
        if mode in ("bridge", "own"):
            made = int(QgsSettings().value(MADE_KEY, 0) or 0)
            if made > 0:
                age = tr("The code is {n} days old.").format(n=max(0, int((time.time() - made) // 86400)))
        drive = tr("Google Drive is used too.") if dock.drive_enabled() else ""
        where = tr("From any network.") if mode in ("bridge", "own") else tr("On the same Wi-Fi only.")
        out = [Item(key="phones:photos", source=self.name, kind="photos", title=tr("Receiving from the field"),
                    project=project, who_can="code", reach="open", stop="stop",
                    detail=lines_of(_other_line(project), where, tr("Phones connected now: {n}").format(n=n), age,
                                    drive),
                    # the own address and the same Wi-Fi do not use the code this button replaces
                    more=(("new_code", tr("Stop and replace the code")),) if mode == "bridge" else ())]
        try:
            veh = dock.server is not None and _flag_on(dock)
        except Exception:  # noqa: BLE001 - the receiving row stays
            _log.exception("sharing: the vehicle setting could not be read")
            out.append(unreadable(self))
            veh = False
        if veh:
            out.append(Item(key="phones:vehicles", source=self.name, kind="vehicles", title=tr("Following vehicles"),
                            project=project, who_can="code", reach="open", stop="stop",
                            detail=lines_of(project_line(project),
                                            tr("The drivers' phones are asked to send where they are."))))
        return out

    def _waiting(self, plugin):
        """Projects left receiving where nothing runs for them now: they start again when opened."""
        dock = _dock(plugin)
        running = _receiving(dock)
        busy = project_id(_started_for(dock)) if running else None
        out = []
        for path in _wished():
            mine = project_id(path) == current_project()
            if running and project_id(path) == busy:
                continue                  # it is being received now: the row of receiving stands for it
            said = tr("Not receiving for this project now. It starts again when the project is opened.") if running \
                else tr("Not receiving in this window. It starts again when the project is opened.")
            out.append(Item(key=f"phones:wish:{short_id(project_id(path))}", source=self.name, kind="photos_waiting",
                            title=tr("Field Photos will start again"), project=path, who_can="code", reach="paused",
                            stop="stop" if mine else "none", here=mine,
                            detail=lines_of(said, project_line(path), "" if mine else tr("Open that project to stop it."))))
        return out

    def _codes(self, plugin):
        dock = _dock(plugin)
        folder = _folder(dock)
        _mode, survs = _within(_FOLDER_WAIT, lambda: _surveyors(folder))
        running = dock is not None and dock.server is not None
        out = []
        for sid, e in survs.items():
            if e.get("revoked"):
                continue
            name = str(e.get("name") or "")[:40]
            out.append(Item(key=f"phones:code:{sid}", source=self.name, kind="surveyor_code", title=name or sid,
                            who=name, since=str(e.get("at") or ""), project=_running_project(dock),
                            who_can="code", reach="open" if running else "paused", stop="revoke",
                            detail=tr("A surveyor's own code.") if running else
                            tr("A surveyor's own code. It works while receiving is on.")))
        return out

    def _gps_row(self, plugin):
        _d, source = _gps(plugin)
        if source is None or not source.is_active() or source.mode not in GPS_MODES:
            return []
        return [Item(key="phones:gps", source=self.name, kind="gps", title=tr("Phone as GPS"), who_can="code",
                     reach="open", stop="stop", detail=tr("This computer is waiting for the phone's position."))]

    def _hub_row(self, plugin):
        if getattr(_hub(plugin), "server", None) is None:
            return []
        return [Item(key="phones:hub", source=self.name, kind="phone_page", title=tr("Phone page on this network"),
                     who_can="code", reach="open", stop="stop",
                     detail=tr("A page with the phone tools, on the same Wi-Fi only. The tools have their own lines."))]

    # ---- what is true now ---------------------------------------------------------------------------------------
    def check(self, plugin, item):
        dock = _dock(plugin)
        if item.kind == "photos":
            return "open" if _alive(dock) else "paused" if _wished_for(item.project) else "stopped"
        if item.kind == "vehicles":
            if dock is None or dock.server is None:
                return "stopped"
            return "open" if _flag_on(dock) else "stopped"
        if item.kind == "photos_waiting":
            waiting = any(f"phones:wish:{short_id(project_id(p))}" == item.key for p in _wished())
            return "paused" if waiting else "stopped"
        if item.kind == "surveyor_code":
            mode, survs = _surveyors(_folder(dock))
            e = survs.get(item.key.split(":", 2)[2])
            if e is None:
                return "unknown"
            running = dock is not None and dock.server is not None
            if not e.get("revoked"):
                return "open" if running else "paused"
            if mode == "per_surveyor":
                return "stopped"
            return "open" if running else "paused"       # the shared code inside the same link still lets phones in
        if item.kind == "phone_page":
            return "open" if getattr(_hub(plugin), "server", None) is not None else "stopped"
        if item.kind == "gps":
            _d, source = _gps(plugin)
            return "open" if source is not None and source.is_active() else "stopped"
        return "unknown"

    # ---- stopping -------------------------------------------------------------------------------------------------
    def stop(self, plugin, item, parent=None, action=""):
        if item.kind == "photos":
            result = self._stop_photos(plugin)
            if action == "new_code" and result.ok:
                return self._new_code(plugin, result)
            return result
        handler = {"vehicles": self._stop_vehicles, "photos_waiting": self._stop_waiting,
                   "surveyor_code": self._revoke, "gps": self._stop_gps,
                   "phone_page": self._stop_hub}.get(item.kind)
        if handler is None:
            return StopResult(False, "unknown", "")
        if item.kind == "surveyor_code" and not ask(parent, self._cancel_question(plugin, item)):
            return StopResult(False, self.check(plugin, item), "", cancelled=True)
        return handler(plugin, item)

    def _new_code(self, plugin, stopped):
        """The panel's own window asks and names what replacing does; then say what it did."""
        from ...field_photos import bridge

        before = bridge.load_key(QgsSettings())
        try:
            _dock(plugin)._new_code()
        except Exception:  # noqa: BLE001 - the key is looked at next
            _log.exception("sharing: the code was not replaced")
        said = tr("A new code is made: phones linked before scan it once.") if bridge.load_key(QgsSettings()) != before \
            else tr("The code was not replaced: the old one works again when receiving starts.")
        return StopResult(True, stopped.reach, lines_of(said, stopped.message))

    def _cancel_question(self, plugin, item):
        from ..ui.door_page import clean

        name = "\u2068" + clean(item.title, 40) + "\u2069"
        try:
            mode = _surveyors(_folder(_dock(plugin)))[0]
        except Exception:  # noqa: BLE001 - the plain question
            mode = "per_surveyor"
        if mode == "shared":
            return tr("Cancel the personal code of {name}? Their link also holds the shared code, so it keeps working "
                      "until you replace the code for everyone.").format(name=name)
        return tr("Cancel the personal code of {name}? Their phone can no longer send with it.").format(name=name)

    def _forget_wish(self):
        from ...field_photos import resume

        try:
            resume.remember(False)
        except Exception:  # noqa: BLE001 - checked right after
            _log.exception("sharing: the wish to receive again was not forgotten")

    def _stop_photos(self, plugin):
        dock = _dock(plugin)
        was = {"server": getattr(dock, "server", None), "bridge": getattr(dock, "bridge", None),
               "tunnel": getattr(dock, "tunnel", None), "link": getattr(dock, "_bridge_tunnel", None)}
        started = _started_for(dock)
        other = bool(started) and project_id(started) != current_project()
        drive = dock is not None and (getattr(dock, "drive", None) is not None or dock.drive_enabled())
        if _receiving(dock) and not other:
            try:
                dock.toggle()                        # stops, and forgets the wish to resume
            except Exception:  # noqa: BLE001 - what stayed open is found below
                _log.exception("sharing: Field Photos did not stop cleanly")
        elif _alive(dock):
            try:
                dock.stop()                          # not the button: that would forget the open project's wish
            except Exception:  # noqa: BLE001
                _log.exception("sharing: Field Photos did not stop cleanly")
        if _wished_for(started):
            if other:
                _forget(started)
            else:
                self._forget_wish()
        state = _verdict([_closed(was["server"], _socket_closed), _closed(was["bridge"], _process_gone),
                          _closed(was["tunnel"], _process_gone), _closed(was["link"], _link_gone)])
        if _alive(dock):
            state = "open"
        if state == "open":
            return StopResult(False, "open", tr("Still open: a part of the connection did not close. Press stop again, "
                                                "or close Biruni."))
        if state == "unknown":
            return StopResult(False, "unknown", tr("It was asked to stop, but Biruni could not check that it did."))
        if _wished_for(started):
            return StopResult(False, "paused", tr("Stopped, but it would start again with this project. Press stop again."))
        shared = ""
        if drive:
            shared = tr("The folder you shared in Google Drive stays shared, and phones can still put items in it. "
                        "Only you can unshare it, in Google Drive.")
        elif other:
            shared = tr("If that project shares a folder in Google Drive, the folder stays shared; only you can unshare "
                        "it, in Google Drive.")
        return StopResult(True, "stopped", lines_of(
            tr("Stopped. Checked: Field Photos no longer receives from phones."),
            tr("Phones keep what they could not send until receiving starts again."), shared))

    def _stop_vehicles(self, plugin, item):
        from ...fleet import start

        dock = _dock(plugin)
        if dock is None:
            return StopResult(False, "unknown", tr("It was asked to stop, but Biruni could not check that it did."))
        try:
            start.set_flag(dock, False)
        except (OSError, ValueError):
            _log.exception("sharing: the vehicle setting was not changed")
        try:
            on = _flag_on(dock)
        except Exception:  # noqa: BLE001
            _log.exception("sharing: the vehicle setting could not be read")
            return StopResult(False, "unknown", tr("It was asked to stop, but Biruni could not check that it did."))
        if on:
            return StopResult(False, "open", tr("Still open: vehicle tracking could not be switched off."))
        if _alive(dock):
            return StopResult(True, "open", tr("Vehicle tracking is off; phones learn it when they next connect. The "
                                               "connection to the phones stays open: stop it on its own line."))
        return StopResult(True, "stopped", tr("Vehicle tracking is off."))

    def _stop_waiting(self, plugin, item):
        if not item.here or project_id(item.project) != current_project():
            return StopResult(False, "paused", tr("Open that project to stop it."))
        self._forget_wish()
        if self.check(plugin, item) != "stopped":
            return StopResult(False, "paused", tr("Stopped, but it would start again with this project. Press stop again."))
        # another window has the same settings and cannot be looked at: nothing is claimed about it
        return StopResult(True, "paused", tr("It will not start again with this project. Another window of Biruni may "
                                             "still be receiving."))

    def _revoke(self, plugin, item):
        sid = item.key.split(":", 2)[2]
        dock = _dock(plugin)
        try:
            if dock is None:
                from ...field_photos.dock import open_dock

                dock = open_dock(plugin)
            dock.revoke_surveyor_qr({"device_id": sid, "name": item.who}, reason="")
        except Exception:  # noqa: BLE001 - checked right after
            _log.exception("sharing: a surveyor's code was not cancelled")
        try:
            mode, survs = _surveyors(_folder(dock))
            gone = bool(survs[sid].get("revoked"))
        except Exception:  # noqa: BLE001
            _log.exception("sharing: the codes could not be read")
            return StopResult(False, "unknown", tr("It was asked to stop, but Biruni could not check that it did."))
        state = self.check(plugin, item)
        if not gone:
            return StopResult(False, state, tr("Still open: the code could not be cancelled."))
        if mode == "shared":
            return StopResult(False, state, tr("This personal code is cancelled, but its link also holds the shared "
                                               "code, which still lets phones in. To end access, replace the code for "
                                               "everyone."))
        return StopResult(True, "stopped", tr("This code is cancelled. The others keep working."))

    def _stop_gps(self, plugin, item):
        dock, source = _gps(plugin)
        if source is None:
            return StopResult(False, "unknown", tr("It was asked to stop, but Biruni could not check that it did."))
        was = {n: getattr(source, n, None) for n in ("browser", "bridge_server", "bridge", "tunnel", "_server")}
        try:
            dock.disconnect_source()
        except Exception:  # noqa: BLE001
            _log.exception("sharing: the phone GPS did not stop cleanly")
        state = _verdict([_closed(was["browser"], _socket_closed), _closed(was["bridge_server"], _socket_closed),
                          _closed(was["bridge"], _process_gone), _closed(was["tunnel"], _process_gone),
                          _closed(was["_server"], _listener_closed)])
        if source.is_active():
            state = "open"
        if state == "open":
            return StopResult(False, "open", tr("Still open: a part of the connection did not close. Press stop again, "
                                                "or close Biruni."))
        if state == "unknown":
            return StopResult(False, "unknown", tr("It was asked to stop, but Biruni could not check that it did."))
        return StopResult(True, "stopped", tr("Stopped. Checked: the phone can no longer send its position to this computer."))

    def _stop_hub(self, plugin, item):
        dock = _hub(plugin)
        server = getattr(dock, "server", None)
        if server is not None:
            try:
                dock.stop()
            except Exception:  # noqa: BLE001 - what stayed open is found below
                _log.exception("sharing: the phone page did not stop cleanly")
        state = _verdict([_closed(server, _socket_closed)])
        if getattr(dock, "server", None) is not None:
            state = "open"
        if state == "open":
            return StopResult(False, "open", tr("Still open: a part of the connection did not close. Press stop again, "
                                                "or close Biruni."))
        if state == "unknown":
            return StopResult(False, "unknown", tr("It was asked to stop, but Biruni could not check that it did."))
        return StopResult(True, "stopped", tr("Stopped. Checked: the phone page no longer opens. The tools keep running "
                                              "until you stop them."))

    def show(self, plugin, item):
        if item.kind == "phone_page":
            from ...phone_hub.dock import open_dock

            open_dock(plugin)
        elif item.kind == "gps":
            dock = plugin.tracking
            dock.show()
            dock.raise_()
        elif item.kind == "vehicles":
            from ...fleet.dock import open_dock

            open_dock(plugin)
        else:
            from ...field_photos.dock import open_dock

            open_dock(plugin)


def _listener_closed(server):
    try:
        return not server.isListening()
    except RuntimeError:          # Qt has already deleted it
        return True


SOURCE = PhonesSource
