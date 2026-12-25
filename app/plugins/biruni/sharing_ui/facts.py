"""The facts a way is chosen by.

``quick`` reads settings, the project, local files and the panels that are already there: no network, no panel or
server module imported, nothing written. ``reach`` asks the network and runs only inside a JobRunner, after the user
pressed a button."""
import importlib.util
import json
import logging
import os
import sys
import time

from qgis.core import QgsProject, QgsSettings

from .model import Facts

_ROOT = __package__.rsplit(".", 1)[0]
_log = logging.getLogger("biruni.sharing")
_SLOW = {}                 # name -> (when, value): local looks that cost a few milliseconds each
_SLOW_S = 30.0


def _loaded(module):
    return sys.modules.get(f"{_ROOT}.{module}")


def _cached(name, read):
    at, value = _SLOW.get(name, (0.0, None))
    if not at or time.monotonic() - at > _SLOW_S:
        value = read()
        _SLOW[name] = (time.monotonic(), value)
    return value


def forget_cache():
    _SLOW.clear()


def _has_network():
    from qgis.PyQt.QtNetwork import QAbstractSocket, QNetworkInterface

    return any(a.protocol() == QAbstractSocket.NetworkLayerProtocol.IPv4Protocol and not a.isLoopback()
               and not a.toString().startswith("169.254.") for a in QNetworkInterface.allAddresses())


def _drive_desktop():
    from ..field_photos import drive        # the module team.drive_ui.drive_here asks, without its windows

    try:
        return bool(drive.suggest_roots())
    except OSError:
        return False


def _photo_folder(dock):
    if dock is not None:
        return dock._active_folder()
    from ..field_photos import folders

    return folders.folder_for()


def _phones_linked(dock):
    if dock is not None:
        return bool(dock._get_presence().rows())
    path = os.path.join(_photo_folder(None), "team_seen.json")     # field_photos/presence.py FILE
    try:
        if os.path.getsize(path) > 2 * 1024 * 1024:
            return True
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError, RecursionError):
        return False
    return bool(doc.get("rows") if isinstance(doc, dict) else doc)


def _office_in_use():
    from ..health import checks
    from ..health.dialog import make_ctx

    return bool(checks.office_in_use(make_ctx()))


def _photo_lock():
    """(photos are sent unlocked, how many others can open them): the office's own list. A new office that has not
    started receiving yet gets normal pictures at its first start (the panel's _default_seal_choice)."""
    from qgis.core import QgsApplication

    from ..field_photos import recipients

    d = recipients.load(os.path.join(QgsApplication.qgisSettingsDirPath(), "biruni"))
    plain = d.get("plain") is True
    if not d["seq"] and not plain:
        plain = not _cached("office", _office_in_use)
    return plain, sum(1 for e in d["r"] if "photo" in e["scope"])


def _fp(plugin):
    mod = _loaded("field_photos.dock")
    dock = getattr(mod, "_DOCK", {}).get(id(plugin)) if mod is not None else None
    return dock


def _room():
    mod = _loaded("team")
    node = mod.current() if mod is not None else None
    if node is None:
        return False, ""
    return True, "drive" if node.store.get("folder_carrier") else "direct"


def has_dashboard(project=None):
    """Read only. (dashboard.model.load_all makes its tables in the project's GeoPackage when it reads: not here.)"""
    import sqlite3

    from ..dashboard import model as dm
    from ..safe_files import sqlite_uri

    project = project or QgsProject.instance()
    if dm._entries(project, dm.ENTRY):
        return True
    gpkg = dm._gpkg(project)
    if not gpkg:
        return False
    con = None
    try:
        con = sqlite3.connect(sqlite_uri(gpkg, mode="ro"), uri=True, timeout=0.2)
        if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (dm.TABLE,)).fetchone():
            return False
        return con.execute(f"SELECT 1 FROM {dm.TABLE} LIMIT 1").fetchone() is not None
    except sqlite3.Error:
        return False
    finally:
        if con is not None:
            con.close()


def personal_counts(project=None):
    """(columns, layers) marked personal; the same columns as share.columns.marked, in one pass over the layers."""
    from ..share import columns

    project = project or QgsProject.instance()
    layers = [lyr for lyr in project.mapLayers().values() if hasattr(lyr, "fields")]
    groups = {}
    for lyr in layers:
        mine = {n for n, personal in columns._own_marks(lyr).items() if personal}
        if mine:
            groups.setdefault(columns._data_of(lyr), set()).update(mine)
    n = m = 0
    if groups:
        for lyr in layers:
            here = groups.get(columns._data_of(lyr), set()) & set(lyr.fields().names())
            if here:
                n, m = n + len(here), m + 1
    return n, m


def _safe(out, name, read):
    try:
        out[name] = read()
    except Exception:  # noqa: BLE001 - an unknown fact stays at its default
        _log.exception("sharing: could not read %s", name)


def quick(plugin):
    out = {}
    project = QgsProject.instance()
    settings = QgsSettings()
    fp = _fp(plugin)

    def fp_mode():
        mode = str(settings.value("biruni/field-photos/mode", "") or "")
        return "bridge" if mode == "internet" else mode if mode in ("local", "bridge", "own") else ""

    def gps_running():
        dock = getattr(plugin, "tracking", None)
        src = getattr(dock, "source", None)
        return src is not None and src.is_active()

    def live_running():
        mod = _loaded("live_share.dock")
        dock = mod._DOCK.get(id(plugin)) if mod is not None else None
        return getattr(dock, "share", None) is not None

    def dash_running():
        mod = _loaded("dashboard.dock")
        dock = mod._DOCK[0] if mod is not None else None
        sharing = getattr(dock, "sharing", None)
        return sharing is not None and bool(sharing.running())

    def pub_signed():
        mod = _loaded("pubmap.gdrive")
        return bool(mod is not None and mod.Drive.signed_in())

    _safe(out, "saved", lambda: bool(project.fileName()))
    _safe(out, "layers", lambda: len(project.mapLayers()))
    _safe(out, "fp_mode", fp_mode)
    _safe(out, "fp_own", lambda: bool(settings.value("biruni/field-photos/own-host", "")))
    _safe(out, "fp_running", lambda: getattr(fp, "server", None) is not None)
    _safe(out, "fp_paired", lambda: _phones_linked(fp))
    _safe(out, "gps_running", gps_running)
    _safe(out, "live_running", live_running)
    _safe(out, "dash_running", dash_running)
    _safe(out, "has_dashboard", has_dashboard)
    _safe(out, "drive_desktop", lambda: _cached("drive", _drive_desktop))
    _safe(out, "drive_project", lambda: bool(project.readBoolEntry("Biruni", "/field-photos/drive", False)[0]))
    _safe(out, "lan", lambda: _cached("lan", _has_network))
    _safe(out, "pub_online", lambda: not os.environ.get("BIRUNI_PUBMAP_FILE_ONLY"))     # pubmap.gdrive.ONLINE
    _safe(out, "pub_signed", pub_signed)
    def live_entry():
        mod = _loaded("live_share.dock")
        dock = mod._DOCK.get(id(plugin)) if mod is not None else None
        share = getattr(dock, "share", None)
        return str(share.gate.entry) if share is not None else ""

    _safe(out, "live_entry", live_entry)
    _safe(out, "photos", _photo_lock)
    out["fp_plain"], out["fp_others"] = out.pop("photos", (True, 0))     # unknown: never claim a lock
    _safe(out, "mailbox", lambda: str(settings.value("biruni/mailbox/on", "")).lower() in ("1", "true", "yes", "on")
          and bool(settings.value("biruni/bridge/own-relay", "")))
    _safe(out, "r4", lambda: importlib.util.find_spec(f"{_ROOT}.merge3") is not None)
    try:
        out["room"], out["room_kind"] = _room()
    except Exception:  # noqa: BLE001
        _log.exception("sharing: could not read the room")
    _safe(out, "personal", lambda: personal_counts(project))
    out["personal_columns"], out["personal_layers"] = out.pop("personal", (0, 0))
    return Facts(**out)


def reach(kind, timeout=3.0):
    """True when the outside can be reached. ``kind`` "relay": team.finder's own look (3 s each, together).
    Only inside a JobRunner. An unknown answer counts as reachable: the way itself then says what is wrong."""
    if kind != "relay":
        raise ValueError(f"unknown kind: {kind}")
    from ..team import finder

    return finder.relay_reachable() is not False
