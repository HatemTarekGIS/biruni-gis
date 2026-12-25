"""Opening a room, joining one, and coming back to one.

* open_room   - the host: the chosen layers become the room's shared layers (copied into a
                GeoPackage when they are another format), a code is made, the server starts.
* join_steps  - a member (in a worker thread): find the host by the code, ask to join, wait for
                the host's approval, download the room's files.
  finish_join - (main thread) build the map in a new folder and start following the room.
* reopen      - opening a map that belongs to a room reconnects by itself.

The room's record lives in <map folder>/.biruni/team/room.sqlite; the code is kept there
encrypted for this Windows user (DPAPI).
"""
import json
import os
import secrets
import time

from qgis.core import (QgsCoordinateReferenceSystem, QgsProject, QgsRectangle, QgsSettings, QgsVectorLayer)

from ..i18n import tr
from ..project_package import commit_edits
from ..safe_write import write_small
from ..secure import crypto
from . import cloudfs, code as codes
from . import features, set_current, wire
from .hub import BLOCK, own_block
from .node import Node, download_snapshot
from .snapshot import load_room_map
from .store import Store

PROP = "biruni/team-layer"
IDENT_KEY = "biruni/team/identity"
NAME_KEY = "biruni/team/name"
PENDING_KEY = "biruni/team/pending-joins"
JOIN_POLL = 15


def _protect(text):
    from ..field_photos.tunnel import protect

    return protect(text)


def _unprotect(text):
    from ..field_photos.tunnel import unprotect

    return unprotect(text)


def identity():
    """This Windows user's member identity: a random id and a signing key (kept encrypted)."""
    s = QgsSettings()
    raw = _unprotect(s.value(IDENT_KEY, "") or "")
    try:
        ident = json.loads(raw)
        assert len(ident["id"]) == 32 and len(ident["seed"]) == 64
    except Exception:  # noqa: BLE001 - the first time
        ident = {"id": secrets.token_hex(16), "seed": secrets.token_hex(32)}
        s.setValue(IDENT_KEY, _protect(json.dumps(ident)))
    ident["name"] = my_name()
    return ident


OWNER_KEY = "biruni-room-owner"


def export_owner_key(path, password):
    """This computer's room identity in a file locked with ``password``: with it a new computer goes on hosting."""
    ident = identity()
    write_small(path, json.dumps({OWNER_KEY: 1, "id": ident["id"],
                                  "key": crypto.protect_seed(bytes.fromhex(ident["seed"]), password)}))


def import_owner_key(path, password):
    """Become the computer that saved ``path``. ValueError (nothing changed) for a wrong password or another file."""
    with open(path, "rb") as f:
        raw = f.read(1 << 16)
    try:
        data = json.loads(raw.decode("utf-8"))
        cid, text = str(data["id"]), str(data["key"])
        assert data[OWNER_KEY] == 1 and len(cid) == 32 and crypto.is_protected_seed(text)
        info = json.loads(text[len(crypto.BKS1):])
        kdf = info["kdf"]
        assert int(kdf.get("n", 0)) <= 2 ** 18       # a file from elsewhere must not fill the memory
        seed = crypto.unseal(crypto.derive(password, kdf), crypto.unb64(info["blob"]), crypto.BKS1.encode("ascii"),
                             max_size=64)
        assert len(seed) == 32
    except Exception as e:  # noqa: BLE001
        raise ValueError("not an owner key, or a wrong password") from e
    s = QgsSettings()
    now = identity()
    if now["id"] != cid:        # the identity this computer had is kept, protected as before: a wrong load is not final
        s.setValue(f"{IDENT_KEY}_before/{now['id']}", s.value(IDENT_KEY, ""))
    s.setValue(IDENT_KEY, _protect(json.dumps({"id": cid, "seed": seed.hex()})))


def fresh_record(folder):
    """A new room starts with an empty record. One left by an earlier room of this map is moved aside and kept: its
    members, its stream position and its unsent changes are not the new room's."""
    path = store_path(folder)
    if not os.path.isfile(path):
        return
    stem = os.path.join(os.path.dirname(path), "room-" + time.strftime("%Y%m%d-%H%M%S"))
    dest, n = stem + ".sqlite", 2
    while os.path.exists(dest):
        dest, n = f"{stem}-{n}.sqlite", n + 1
    moved = []
    try:
        for tail in ("-wal", "-shm", ""):     # the record last: while it stands in place, nothing has changed
            if os.path.exists(path + tail):
                os.replace(path + tail, dest + tail)
                moved.append(tail)
    except OSError as e:
        for tail in moved:
            os.replace(dest + tail, path + tail)
        raise ValueError(tr("The record of the earlier room of this map is in use, so the new room was not opened. "
                            "Close other Biruni windows that have this map open, then try again.")) from e


def my_name():
    return QgsSettings().value(NAME_KEY, "") or os.environ.get("USERNAME", "") or "Member"


def set_my_name(name):
    QgsSettings().setValue(NAME_KEY, (name or "").strip()[:60])


def store_path(folder):
    return os.path.join(folder, ".biruni", "team", "room.sqlite")


def shareable(layer):
    """Why a layer cannot be shared, or "" (it can; "convert" when it will be copied into a GeoPackage)."""
    if not isinstance(layer, QgsVectorLayer) or not layer.isValid():
        return "not a vector layer"
    if layer.providerType() == "memory":
        return "convert"
    if layer.providerType() != "ogr":
        return "not a file layer"
    path = layer.source().split("|")[0]
    if not path.lower().endswith(".gpkg"):
        return "convert"
    if not layer.primaryKeyAttributes():
        return "convert"
    return ""


def _gpkg_for(prj):
    from ..project import project_gpkg

    gpkg = project_gpkg(prj)
    if gpkg:
        return gpkg
    stem = os.path.splitext(os.path.basename(prj.fileName()))[0]
    return os.path.join(os.path.dirname(prj.fileName()), stem + "_team.gpkg")


# ---- the host ----------------------------------------------------------------------------------------------
def open_room(layers, name, approve=True, external=False, rights="edit"):
    """Make the current (saved) map a room. Returns the node."""
    prj = QgsProject.instance()
    if not prj.fileName():
        raise ValueError("save")
    from ..project import copy_vector_into_gpkg

    for lyr in layers:
        why = commit_edits(lyr)
        if why:
            raise ValueError(tr("The edits of the layer {name} could not be saved, so the room was not opened. "
                                "{why}").format(name=lyr.name(), why=why))
    for lyr in layers:
        if shareable(lyr) == "convert":
            copy_vector_into_gpkg(lyr, _gpkg_for(prj))
    folder = os.path.dirname(prj.fileName())
    fresh_record(folder)
    st = Store(store_path(folder))
    code = codes.new_code()
    keys = codes.RoomKeys(code)
    shared, top = {}, 0
    for i, lyr in enumerate(layers, 1):
        key = f"L{i}"
        lyr.setCustomProperty(PROP, key)
        shared[key] = {"name": lyr.name(), "table": lyr.source().split("layername=")[-1].split("|")[0],
                       "layer_id": lyr.id()}
        top = max(top, features.max_fid(lyr))
    crs = prj.crs()
    st.put("code", _protect(keys.code))
    st.put("tag", keys.tag)
    st.put("room_name", name)
    st.put("layers", shared)
    st.put("crs", crs.authid() or crs.toWkt())
    try:
        from qgis.utils import iface
        e = iface.mapCanvas().extent()
        st.put("extent", [e.xMinimum(), e.yMinimum(), e.xMaximum(), e.yMaximum()])
    except Exception:  # noqa: BLE001 - no window
        pass
    st.put("approve", bool(approve))
    st.put("default_rights", rights)
    st.put("external", bool(external))
    st.put("next_block", (top // BLOCK + 2) * BLOCK)
    st.put("epoch", 1)
    st.put("rank", 0)
    st.put("created", time.time())
    prj.write()
    node = Node(st, keys, identity())
    node.attach_layers({k: lyr for k, lyr in zip(shared, layers)})
    node.start_host(1)
    set_current(node)
    return node


def room_code(node):
    return _unprotect(node.store.get("code", ""))


def close_room(node, forget=False):
    """Stop following the room on this computer (forget: the map is no longer a room's)."""
    node.shutdown()
    set_current(None)
    if forget:
        for lyr in node.layers.values():
            lyr.removeCustomProperty(PROP)
        node.store.put("closed", True)
    node.store.close()


# ---- a member -------------------------------------------------------------------------------------------
JOIN_FIND_S = 75          # how long a join looks for the host: the network, the relays, and after a minute ntfy


def find_host(keys, sealer, outside=True, finder=None):
    """One round of the search for a room's host (finder.py): the local network first, then - for ``outside`` - the
    room's relays, and ntfy only as the last step. -> [info], the best first."""
    from .finder import Finder, best_hosts

    return best_hosts((finder or Finder(keys, sealer)).find(outside=outside))


def join_steps(code, parent, report, cancelled=lambda: False, address=None):
    """Worker thread: everything a join needs from the network. report(step, a, b) tells the window.
    Returns what finish_join needs."""
    keys = codes.RoomKeys(code)
    sealer = wire.Sealer(keys.key)
    ident = identity()
    report("finding", 0, 0)
    if address:
        infos = [{"address": address}]
    else:
        from .finder import Finder

        infos, finder, end = [], Finder(keys, sealer), time.monotonic() + JOIN_FIND_S
        while not infos and not cancelled() and time.monotonic() < end:
            infos = find_host(keys, sealer, finder=finder)
            if not infos:
                time.sleep(1.5)
    if not infos:
        _stop_scout(keys, None)
        raise wire.WireError("not-found")
    info = infos[0]
    try:
        res = _join_with(keys, sealer, ident, info, parent, report, cancelled)
    except BaseException:
        _stop_scout(keys, None)       # a link made only to look for the host is not kept after a join that failed
        raise
    _stop_scout(keys, res["address"])
    return res


def _stop_scout(keys, address):
    """Close the page that looked for the host over the relays, unless this computer's room goes on through it."""
    if not str(address or "").startswith("link:"):
        from . import link

        link.stop_member(keys.key)


def _join_with(keys, sealer, ident, info, parent, report, cancelled):
    client = wire.Client(sealer, info["address"])
    pub = crypto.public_key(bytes.fromhex(ident["seed"])).hex()
    while True:
        if cancelled():
            raise wire.WireError("cancelled")
        r = wire.say_hello(client, {"id": ident["id"], "name": ident["name"], "pub": pub,
                                    "xpub": wire.box_key(ident["seed"])[1]}, ident["seed"], keys.tag)
        if r.get("status") == "ok":
            break
        if r.get("status") == "refused":
            raise wire.WireError("refused:" + str(r.get("why", "")))
        report("waiting", 0, 0)
        time.sleep(2)
    room = r["room"]
    from ..project import safe_name

    base = safe_name(room.get("name") or "Room") or "Room"
    folder, n = os.path.join(parent, base), 2
    while os.path.exists(folder) and os.listdir(folder):
        folder, n = os.path.join(parent, f"{base} ({n})"), n + 1
    os.makedirs(folder, exist_ok=True)
    snap = download_snapshot(client, r["member"]["token"], folder, lambda d, t: report("downloading", d, t),
                             cancelled)
    return {"code": keys.code, "address": info["address"], "hello": r, "snap": snap, "folder": folder,
            "name": base}


def save_pending_join(code, parent_folder, drive_folder=None, room_name="", offline_ok=False):
    """Remember a folder join waiting for host approval across restarts (code protected via DPAPI)."""
    keys = codes.RoomKeys(code)
    s = QgsSettings()
    try:
        items = json.loads(s.value(PENDING_KEY, "[]") or "[]")
        if not isinstance(items, list):
            items = []
    except ValueError:
        items = []
    items = [it for it in items if isinstance(it, dict) and it.get("tag") != keys.tag]
    items.append({
        "tag": keys.tag,
        "code": _protect(keys.code),
        "folder": parent_folder,
        "drive_folder": drive_folder or "",
        "room": room_name or "",
        "offline_ok": bool(offline_ok),
        "ts": time.time(),
    })
    s.setValue(PENDING_KEY, json.dumps(items))


def pending_joins():
    """Return pending folder joins with decrypted room codes."""
    s = QgsSettings()
    try:
        items = json.loads(s.value(PENDING_KEY, "[]") or "[]")
        if not isinstance(items, list):
            return []
    except ValueError:
        return []
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        code = _unprotect(it.get("code", "") or "")
        if not codes.normalize(code):
            continue
        out.append(dict(it, code=codes.RoomKeys(code).code))
    return out


def remove_pending_join(tag):
    """Remove a pending folder join by room tag."""
    s = QgsSettings()
    try:
        items = json.loads(s.value(PENDING_KEY, "[]") or "[]")
        if not isinstance(items, list):
            return
    except ValueError:
        return
    kept = [it for it in items if isinstance(it, dict) and it.get("tag") != tag]
    if kept:
        s.setValue(PENDING_KEY, json.dumps(kept))
    else:
        s.remove(PENDING_KEY)


def _find_join_drive_folder(keys, drive_folder):
    from ..field_photos import drive
    from . import folder as rf

    candidates = [drive_folder] if drive_folder else cloudfs.find_room(keys.tag, drive.suggest_roots())
    for cand in candidates:
        if not cand:
            continue
        base = os.path.join(cand, "biruni-room-" + keys.tag[:16])
        if os.path.basename(os.path.normpath(cand)) == "biruni-room-" + keys.tag[:16]:
            base = cand
            cand = os.path.dirname(os.path.normpath(cand))
        marker = rf.read_marker(base, keys.key, keys.tag)
        if marker is not None:
            return cand, base, marker
    return None, None, None


def join_from_folder(code, rooms_parent, drive_folder=None, report=lambda *a: None,
                     cancelled=lambda: False, offline_ok=False, poll_once=False):
    """Worker thread: request to join a room through a synced folder and unpack the welcome + base package."""
    from . import folder as rf

    keys = codes.RoomKeys(code)
    ident = identity()
    box_priv, _xpub = wire.box_key(ident["seed"])
    drive_folder, base, marker = _find_join_drive_folder(keys, drive_folder)
    if drive_folder is None or marker is None:
        raise wire.WireError("no-folder")

    save_pending_join(keys.code, rooms_parent, drive_folder=drive_folder,
                      room_name=marker.get("name", ""), offline_ok=offline_ok)
    _req_path, _req_n = rf.write_join_request(base, keys, ident)
    last_write = time.time()
    report("asked", 0, 0)

    while True:
        if cancelled():
            raise wire.WireError("cancelled")
        marker = rf.read_marker(base, keys.key, keys.tag)
        if marker is not None:
            host_dir = os.path.join(base, "d-" + marker["maker"])
            if os.path.isdir(host_dir):
                try:
                    entries = os.listdir(host_dir)
                except OSError:
                    entries = []
                _hn, _fn, hbody, *_ = rf._pick_head(
                    host_dir, entries, keys.key, keys.tag, roster=None,
                    trusted_pub=marker["pub"], check_placeholder=True,
                )
                if hbody is not None:
                    fmap = {str(k): str(v) for k, v in (hbody.get("files") or {}).items()
                            if isinstance(k, str)}
                    prefix = ident["id"][:16]
                    welcomes = []
                    for fname in fmap:
                        m = rf._WELCOME_RE.match(fname)
                        if m and m.group(1) == prefix:
                            welcomes.append((int(m.group(2)), fname))
                    welcomes.sort(key=lambda x: -x[0])
                    for _wn, wname in welcomes:
                        wpath = os.path.join(host_dir, wname)
                        if cloudfs.placeholder(wpath) is True:
                            continue
                        try:
                            if os.path.getsize(wpath) > rf.MAX_READ:
                                continue
                            wblob = rf._read(wpath)
                        except OSError:
                            continue
                        if len(wblob) > rf.MAX_READ or rf._sha(wblob) != fmap[wname]:
                            continue
                        try:
                            wbody = rf.unseal_welcome(wblob, box_priv, ident["id"],
                                                      marker["pub"], marker["maker"], keys.tag)
                        except Exception:  # noqa: BLE001
                            continue
                        if wbody.get("kind") == "refused":
                            remove_pending_join(keys.tag)
                            raise wire.WireError("refused:")
                        if wbody.get("kind") == "welcome" and wbody.get("base"):
                            base_info = wbody["base"]
                            parts = base_info.get("parts") or []
                            parts_ready = True
                            for p in parts:
                                pname = p["name"]
                                ppath = os.path.join(host_dir, pname)
                                if fmap.get(pname) != p["sha"] or cloudfs.placeholder(ppath) is True:
                                    parts_ready = False
                                    break
                                try:
                                    if os.path.getsize(ppath) < int(p.get("size") or 0):
                                        parts_ready = False
                                        break
                                except OSError:
                                    parts_ready = False
                                    break
                            if parts_ready:
                                from ..project import safe_name

                                room = wbody["room_info"]
                                base_name = safe_name(room.get("name") or "Room") or "Room"
                                folder, n = os.path.join(rooms_parent, base_name), 2
                                while os.path.exists(folder) and os.listdir(folder):
                                    folder, n = os.path.join(rooms_parent, f"{base_name} ({n})"), n + 1
                                os.makedirs(folder, exist_ok=True)
                                sub = rf._unique_data_dir(folder)
                                try:
                                    snap = rf.extract_base(host_dir, base_info, sub, report=report)
                                except ValueError as e:
                                    raise wire.WireError(str(e)) from None
                                remove_pending_join(keys.tag)
                                return {
                                    "code": keys.code,
                                    "address": None,
                                    "hello": {"member": wbody["member"], "room": room},
                                    "snap": snap,
                                    "folder": folder,
                                    "name": base_name,
                                    "left_out": base_info.get("left_out") or [],
                                    "drive_folder": drive_folder,
                                    "offline_ok": bool(offline_ok),
                                }
        if poll_once:
            return None
        report("waiting", 0, 0)
        if time.time() - last_write >= rf.REFRESH:
            rf.write_join_request(base, keys, ident)
            last_write = time.time()
        end = time.monotonic() + JOIN_POLL
        while time.monotonic() < end:
            if cancelled():
                raise wire.WireError("cancelled")
            time.sleep(min(0.25, max(0.01, end - time.monotonic())))


def finish_join(res):
    """Main thread: the room's map in its folder, then follow the room."""
    prj = QgsProject.instance()
    prj.clear()
    room, snap, folder = res["hello"]["room"], res["snap"], res["folder"]
    crs = QgsCoordinateReferenceSystem(room.get("crs") or "")
    if crs.isValid():
        prj.setCrs(crs)
    shared = room.get("layers", {})
    layer_files = {v["layer_id"]: snap["layer_files"][k] for k, v in shared.items() if k in snap["layer_files"]}
    tables = {v["layer_id"]: v["table"] for v in shared.values()}
    gone = load_room_map(snap["folder"], layer_files, tables, snap.get("extra", {}))
    layers = {}
    for key, v in shared.items():
        want = os.path.normcase(os.path.normpath(os.path.join(snap["folder"], snap["layer_files"].get(key, ""))))
        for lyr in prj.mapLayers().values():
            if isinstance(lyr, QgsVectorLayer):
                src = lyr.source().split("|")
                if (os.path.normcase(os.path.normpath(src[0])) == want
                        and any(p == "layername=" + v["table"] for p in src[1:])):
                    lyr.setCustomProperty(PROP, key)
                    layers[key] = lyr
    path = os.path.join(folder, res["name"] + ".qgz")
    prj.setFileName(path)
    prj.write()
    st = Store(store_path(folder))
    st.put("code", _protect(res["code"]))
    st.put("tag", codes.RoomKeys(res["code"]).tag)
    st.put("room_name", room.get("name", ""))
    st.put("layers", shared)
    st.put("crs", room.get("crs", ""))
    st.put("epoch", int(room.get("epoch", 1)))
    st.put("sid", room.get("sid"))
    for k, v in (room.get("settings") or {}).items():
        st.put(k, v)
    st.put("since", snap["head"])
    st.put("block", own_block(identity()["id"], 0))   # this computer's own ids (hub.own_block)
    st.put("block_n", 1)
    st.put("roster", room.get("members", []))
    st.set_versions([tuple(v) for v in snap["versions"]])
    st.lww_load(snap.get("lww"))
    st.put("peer_wait", {})
    st.put("peer_refused", [])
    left_out = res.get("left_out") or []
    if left_out:
        st.put("folder_left_out", left_out)
    keys = codes.RoomKeys(res["code"])
    remove_pending_join(keys.tag)
    node = Node(st, keys, identity())
    node.attach_layers(layers)
    if res.get("address") is None:
        from . import folder as rf

        node.role = "member"
        node.member = res["hello"]["member"]
        st.put("role", "member")
        st.put("rank", node.member.get("rank", 99))
        st.put("pigeon_only", True)
        if res.get("offline_ok"):
            st.put("folder_offline_ok", True)
        node.state = "reconnecting"
        node._apply_rights(node.member.get("rights") or {})
        node._tick.start()
        set_current(node)
        rf.use_folder(node, res["drive_folder"])
    else:
        node.start_member(res["address"], res["hello"]["member"])
        node.was_connected = True
        set_current(node)
    try:
        from qgis.utils import iface
        ext = room.get("extent")
        if ext:
            iface.mapCanvas().setExtent(QgsRectangle(*ext))
            iface.mapCanvas().refresh()
    except Exception:  # noqa: BLE001
        pass
    why_map = {"raster": tr("raster"), "too large": tr("too large")}
    by_name = {x["name"]: why_map.get(x["why"], x["why"]) for x in left_out}
    skipped = []
    seen_names = set()
    for g in gone or []:
        seen_names.add(g)
        skipped.append(f"{g} ({by_name[g]})" if g in by_name else g)
    for x in left_out:
        if x["name"] not in seen_names:
            skipped.append(f"{x['name']} ({by_name[x['name']]})")
    return node, skipped


# ---- coming back -----------------------------------------------------------------------------------------
def room_layers(prj=None):
    prj = prj or QgsProject.instance()
    out = {}
    for lyr in prj.mapLayers().values():
        key = lyr.customProperty(PROP, "")
        if key and isinstance(lyr, QgsVectorLayer):
            out[key] = lyr
    return out


class CodeNeeded(Exception):
    """The map belongs to a room, but the code saved for it cannot be read on this computer (it is kept encrypted for
    one Windows user: a map copied to another computer or profile cannot open it). ``name``: the room; ``wrong``: the
    code that was given does not belong to this room."""

    def __init__(self, name="", wrong=False):
        super().__init__(name)
        self.name = name
        self.wrong = wrong


def use_current_files(st, layers, folder):
    """Following a new host gives this computer a fresh copy of the room's files. When the project was then closed
    without saving, it still names the files from before, while the room's stream goes on from the fresh ones: the
    changes between the two were missing from the map for good. A layer that still names a file the room left is pointed
    at the one that took its place; one that was moved to any other file since is left alone."""
    from .node import noted_path

    current = st.get("current_files")
    if current:
        for key, lyr in layers.items():
            note = current.get(key) or {}
            if noted_path(folder, lyr.source().split("|")[0]) not in (note.get("before") or []):
                continue
            path, before = os.path.join(folder, note["now"]), lyr.source()
            table = (st.get("layers", {}).get(key) or {}).get("table", "")
            if os.path.isfile(path):
                lyr.setDataSource(path.replace("\\", "/") + "|layername=" + table, lyr.name(), "ogr")
                if lyr.isValid():
                    continue
                lyr.setDataSource(before, lyr.name(), "ogr")
            if st.get("role") != "host":
                st.put("sid", "copy again")          # no stream has this name: the room is joined in full
        return
    if st.get("role") == "host":
        return
    # a room followed by a version that kept no such note: a copy newer than the one the map shows
    data = os.path.join(folder, "data")
    try:
        copies = sorted(d for d in os.listdir(data) if os.path.isfile(os.path.join(data, d, "versions.json")))
    except OSError:
        return
    if copies:
        newest = os.path.normcase(os.path.realpath(os.path.join(data, copies[-1]))) + os.sep
        if any(not os.path.normcase(os.path.realpath(lyr.source().split("|")[0])).startswith(newest)
               for lyr in layers.values()):
            st.put("sid", "copy again")


def reopen(prj=None, code=None):
    """The current map belongs to a room: follow it again. Returns the node, or None.
    Raises CodeNeeded when the room's saved code cannot be read here (or ``code``, given by the user, is not the room's)."""
    prj = prj or QgsProject.instance()
    layers = room_layers(prj)
    if not layers or not prj.fileName():
        return None
    path = store_path(os.path.dirname(prj.fileName()))
    if not os.path.isfile(path):
        return None
    st = Store(path)
    if st.get("closed"):
        st.close()
        return None
    if code is not None:
        given = codes.normalize(code)
        tag = st.get("tag")
        if given is None or (tag and codes.RoomKeys(given).tag != tag):
            name = st.get("room_name", "")
            st.close()
            raise CodeNeeded(name, wrong=True)
        code = codes.pretty(given)
        st.put("code", _protect(code))      # saved again, readable by this user next time
    else:
        code = _unprotect(st.get("code", ""))
        if not codes.normalize(code):
            name = st.get("room_name", "")
            st.close()
            raise CodeNeeded(name)
    keys = codes.RoomKeys(code)
    if not st.get("tag"):
        st.put("tag", keys.tag)             # so that a code typed later can be checked against the room
    use_current_files(st, layers, os.path.dirname(prj.fileName()))
    node = Node(st, keys, identity())
    node.attach_layers(layers)
    set_current(node)
    if st.get("role") == "host":
        made_by = st.get("owner") or next((m.get("id") for m in node.roster if m.get("host")), None)
        node.foreign_owner = bool(made_by) and made_by != node.me_id
        others = [i for i in wire.find_on_network(node.keys, node.sealer, wait=1.0) if i.get("hid") != node.me_id]
        if others:
            from .finder import best_hosts

            node.rejoin(best_hosts(others)[0])
        else:
            node.start_host()
    else:
        node.role = "member"
        node.member = next((m for m in node.roster if m.get("id") == node.me_id), None)
        node.state = "reconnecting"
        node._lost_since = time.time()
        node._tick.start()
        node._pres_timer.start()
        node.changed.emit()
    return node
