"""QField packages: a ticket when a package is made, the plan of what came back, and the write into the layers'
edit sessions (plan 3.2 to 3.11).

All three read or write layers of the project, so they run where the project lives (the window thread);
``plan_return`` takes about as long as today's comparison and writes nothing. A package made by an earlier version
has no ticket: what each side changed is known per feature from its two fingerprints (3.9).

Names come from the office's ticket, not from the package: of the returned manifest only the ticket's id is read
(G1). Without a ticket every field of the manifest is checked before it is used."""
import hashlib
import json
import logging
import os
import shutil
import time
import uuid

from qgis.core import QgsProject

from .. import Refused, apply, attach, identity, intake, journal, model, record, ticket, values, waiting
from ..model import State
from . import copies, diwan_road

_log = logging.getLogger("biruni.merge3")
ID_COLUMN = "biruni_src"
MOST_LAYERS, MOST_NAME = 1000, 200


# ---- send -----------------------------------------------------------------------------------------------------------
def after_package(project, folder, manifest, to=""):
    """-> ticket id ("" when none could be made: the package then comes back the way an older one does). Call it
    after the manifest is written and before the folder is zipped. Adds the key "ticket" to ``manifest`` and to the
    manifest file."""
    from ...safe_write import write_small
    from ...share import qfield

    try:
        gpkg = os.path.join(folder, manifest["gpkg"])
        specs = []
        for lid, entry in manifest["layers"].items():
            layer = project.mapLayer(lid)
            if layer is None:
                continue
            main = apply.LayerTable(layer)
            sent = [n for n in entry["fields"] if n in main.names]
            fids = sorted(int(k) for k in entry["features"])

            def rows(main=main, fids=fids):
                for at in range(0, len(fids), 2000):
                    for fid, state in sorted(main.get(fids[at:at + 2000]).items()):
                        yield str(fid), fid, state

            specs.append({
                "name": lid, "layer_name": entry["name"], "copy_table": entry["table"], "driver": "GPKG",
                "id_column": ID_COLUMN, "cmap": {n: n for n in sent}, "sent": sent, "names": main.names,
                "extra": [], "crs": main.schema.crs, "seq": 0, "stable": qfield._stable_ids(layer), "rows": rows()})
        if not specs:
            return ""
        made = ticket.make(project.fileName(), "qfield", specs, gpkg, to=to)
        manifest["ticket"] = made.id
        made.shut()
        write_small(os.path.join(folder, qfield.MANIFEST), json.dumps(manifest, ensure_ascii=False, indent=1))
        ticket.prune(project.fileName())
        return made.id
    except Exception:  # noqa: BLE001 - the package itself succeeded
        _log.exception("merge3: no ticket for the field copy %s", folder)
        return ""


# ---- what came back --------------------------------------------------------------------------------------------------
def _name(text, bare=False):
    ok = isinstance(text, str) and 0 < len(text) <= MOST_NAME and "|" not in text and "\x00" not in text
    if ok and bare:
        ok = os.path.basename(text) == text and "\\" not in text and "/" not in text and text not in (".", "..")
    if not ok:
        raise Refused("The list inside the field copy names something that is not allowed. Nothing was changed.")
    return text


def _old_layers(manifest):
    """The layers of a manifest without a ticket, every field checked."""
    layers = manifest.get("layers")
    if not isinstance(layers, dict) or len(layers) > MOST_LAYERS:
        raise Refused("The list inside the field copy cannot be read. Nothing was changed.")
    out = []
    for lid, entry in layers.items():
        try:
            table, fields, features = _name(entry["table"]), entry["fields"], entry["features"]
            if len(fields) > intake.LIMITS["columns"] or not all(isinstance(n, str) for n in fields):
                raise ValueError
            known = {str(int(k)): (str(v[0]), str(v[1])) for k, v in features.items()}
            out.append({"name": _name(lid), "layer_name": str(entry.get("name", ""))[:MOST_NAME], "table": table,
                        "fields": fields, "features": known})
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            raise Refused("The list inside the field copy cannot be read. Nothing was changed.") from None
    return out


class Plans(list):
    """[(layer id, plan.Plan)]; ``missing``: names of layers that are not in the project any more; ``folder``: the
    returned package (read only). ``close`` closes every plan and removes what was unpacked."""

    def __init__(self):
        super().__init__()
        self.missing, self.folder, self.temp = [], "", ""

    def close(self):
        for _lid, plan in self:
            plan.close()
        if self.temp:
            shutil.rmtree(self.temp, ignore_errors=True)
            self.temp = ""


def plan_return(project, returned, spool_dir, feedback=None):
    """-> [(layer id, plan.Plan)] (a ``Plans`` list). Writes nothing."""
    from ...share import qfield

    intake.refuse_address(returned)
    try:
        folder, man, temp = qfield._resolve(returned)
    except ValueError as e:
        raise Refused("{why}", why=str(e)) from None
    out = Plans()
    out.folder, out.temp = folder, temp
    try:
        manifest = intake.read_json(man)
        copy_id = "" if manifest.get("ticket") else "old:" + str(manifest.get("created"))[:100]
        made = ticket.find(project.fileName(), manifest.get("ticket"))
        gpkg = returned if os.path.isfile(returned) and returned.lower().endswith(".gpkg") else None
        if made is not None:
            gpkg = gpkg or os.path.join(folder, made.meta["copy"])
            layers = [{"name": name, "layer_name": info.get("layer_name", ""), "table": info["copy_table"], "n": n,
                       "info": info} for n, name, info in made.tables]
        else:
            gpkg = gpkg or os.path.join(folder, _name(manifest.get("gpkg"), bare=True))
            layers = _old_layers(manifest)
        targets = {}
        for item in layers:
            target = project.mapLayer(item["name"])
            if target is None:
                same = project.mapLayersByName(item["layer_name"])
                target = same[0] if len(same) == 1 else None
            if target is None:
                out.missing.append(item["layer_name"] or item["name"])
            else:
                targets[item["name"]] = target
        repaired = []
        for item in layers:
            target = targets.get(item["name"])
            if target is None:
                continue
            _refuse_unsaved(target.id(), [made.id if made is not None else copy_id])
            repaired += repair(project, target)
        if repaired and made is not None:                  # what was just repaired is read
            made.shut()
            made = ticket.find(project.fileName(), made.id)
        links = _links(project, layers, targets, gpkg)
        for item in layers:
            target = targets.get(item["name"])
            if target is None:
                continue
            if target.readOnly():
                raise Refused("The layer {layer} is read only. Nothing was changed.", layer=target.name())
            taken = record.taken(project.fileName(), copy_id)
            plan = _plan_layer(target, item, made, gpkg, spool_dir, feedback, links.get(item["name"], []), taken)
            plan.copy_id = copy_id
            if target.id() in repaired:
                plan.notes.append(("The record of an earlier return could not be written then; it is written now.", {}))
            plan.folder, plan.project_folder = folder, os.path.dirname(project.fileName())
            out.append((target.id(), plan))
        return out
    except BaseException:
        out.close()
        raise


def _refuse_unsaved(layer_id, keys):
    if apply.waiting_for(layer_id, keys):
        raise Refused("The changes of this copy are still waiting in the layer. Save the edits or discard them, then "
                      "bring it back again. Nothing was changed.")


def repair(project, layer):
    """Finish the record and the ticket of returns into ``layer`` whose notes could not be written after the save
    (merge3.journal). -> the layer's id in a list when something was repaired, else []. Raises Refused while it
    cannot: without them the same features would be added again."""
    path, done = project.fileName(), []
    for job in journal.waiting(path, "qfield", layer.id()):
        try:
            if job["stage"] == "planned":
                if not _look_up(layer, job):
                    if time.time() - job["at"] > journal.ABANDONED:
                        journal.remove(path, job["run_id"])
                    continue
                journal.write(path, job)
            journal.finish(path, job)
            done = [layer.id()]
        except Exception:  # noqa: BLE001
            _log.exception("merge3: the notes of an earlier return could not be written")
            raise Refused("The record of an earlier return could not be written yet. Close other programs that use "
                          "the project folder, check the disk space and try again. Nothing was changed.") from None
    return done


def _look_up(layer, job):
    """A save that was interrupted: what of it is in the layer. Fills ``job``; False when nothing is."""
    main = apply.LayerTable(layer)
    columns = [tuple(c) for c in job.get("columns", ())]
    now = {}
    for fid, state in main.rows():
        now.setdefault(identity.like(state, columns), []).append((fid, state))
    used = set()
    job["born"], job["rows"], job["taken"] = [], [], []
    for kind, key, text, before_count in job.get("expect", ()):
        found = now.get(text, [])
        if kind == "del":
            if len(found) < before_count:
                job["taken"].append(key)
            continue
        if len(found) <= (before_count if kind == "add" else 0):
            continue
        fid, state = next(((f, s) for f, s in reversed(found) if f not in used), found[-1])
        used.add(fid)
        job["taken"].append(key)
        job["rows"].append((key, state))
        if kind == "add":
            job["born"].append((key, fid))
    job["uids"] = [(key, _born_uid(job, layer, fid)) for key, fid in job["born"]]
    job["stage"] = "saved"
    return bool(job["taken"])


def _born_uid(job, layer, fid):
    """The ticket's name of an added feature: its row number where numbers stay, else one that can never be a row
    number of the copy."""
    from ...share import qfield

    used = {row[1] for row in job["seen"] if isinstance(row[1], str)}
    if qfield._stable_ids(layer) and str(fid) not in used and not job.get("known", {}).get(str(fid)):
        return str(fid)
    return str(10 ** 15 + uuid.uuid4().int % 10 ** 15)


def _links(project, layers, targets, gpkg):
    """{child table name: [(column, {copy row number of the parent: office number or None})]} for relations of the
    project that link by the parent's row number (G9)."""
    by_id = {targets[i["name"]].id(): i for i in layers if i["name"] in targets}
    out = {}
    for relation in project.relationManager().relations().values():
        parent, child = by_id.get(relation.referencedLayerId()), by_id.get(relation.referencingLayerId())
        if parent is None or child is None:
            continue
        layer = relation.referencedLayer()
        keys = set(layer.dataProvider().pkAttributeIndexes())
        names = [layer.fields()[i].name() for i in relation.referencedFields()]
        columns = [layer.fields().indexOf(n) for n in names]
        if len(names) != 1 or not (columns[0] in keys or names[0].lower() in ("fid", "id", "objectid", "ogc_fid")):
            continue
        column = relation.referencingLayer().fields()[relation.referencingFields()[0]].name()
        reader = intake.open_copy(gpkg, "GPKG", [{"name": parent["table"], "rows": 10 ** 7}])
        try:
            numbers = {}
            for fid, src, _state in reader.rows(parent["table"], ID_COLUMN):
                numbers[fid] = None if src is None or not str(src).isdigit() else int(src)
        finally:
            reader.close()
        out.setdefault(child["name"], []).append((column, numbers))
    return out


def _child_check(links):
    def check(_key, theirs, row):
        from .. import core

        problems = []
        for column, numbers in links:
            v = theirs.a.get(column)
            if v is None or v not in numbers or numbers[v] == v:
                continue
            why = "its parent was made in the field" if numbers[v] is None else "the parent has another number here"
            theirs.a.pop(column, None)
            problems.append(core.Problem(model.CHILD_OF_NEW, column, None, row.a.get(column), (model.OURS,), why))
        return problems

    return check


class QFieldSource(copies.CopySource):
    """A package with a ticket. ``unsure``: sent features that cannot be found with certainty (a layer that
    renumbers): told about, never applied."""

    unsure_uids = frozenset()

    def states(self, keys):
        out = super().states(keys)
        from .. import core, plan as planning

        for key in keys:
            if key in self.unsure_uids:
                base, _ours, theirs, info = out[key]
                theirs = theirs or base
                if theirs is None:
                    continue
                why = "it cannot be found here with certainty"
                out[key] = (None, None, theirs, planning.Info(
                    label=info.label or copies.label_of(theirs, self.names),
                    problems=(core.Problem(model.UNSURE, "", None, why, (model.OURS,), why),)))
        return out

class OldSource(diwan_road.OldSource):
    """A package without a ticket: two fingerprints per feature (the copy and the office, at export)."""

    def __init__(self, known, **spec):
        super().__init__(False, None, False, **spec)          # (``taken`` goes on with the rest)
        self.known = known

    def _office_unchanged(self, key, ours):
        from ...share import qfield

        return ours is not None and _old_hash(ours, self._columns, qfield) == self.known[key][1]

    def _unchanged(self, uid, copy_fid, state):
        from ...share import qfield

        a = {f.name: values.convert(state.a.get(f.name), f)[1] for f in self.sent}
        return copy_fid not in self.bad and _old_hash(State(state.g, a), self._columns, qfield) == self.known[uid][0]

    def _base_old(self, key, ours):
        return ours.copy() if ours is not None and self._office_unchanged(key, ours) else None

    def states(self, keys):
        out = super().states(keys)
        for key in keys:
            if isinstance(key, str) and key not in self.claims:         # gone in the field
                _base, ours, theirs, info = out[key]
                out[key] = (self._base_old(key, ours), ours, theirs, info)
        return out


def _old_hash(state, names, qfield):
    """The fingerprint of share/qfield.py from values of the model."""
    from qgis.core import QgsGeometry

    h = hashlib.sha1()
    if state.g is not None:
        g = QgsGeometry()
        g.fromWkb(state.g)
        h.update(bytes(g.asWkb()))
    h.update(b"|")
    out = []
    for n in names:
        v = state.a.get(n)
        if isinstance(v, model.Stamp):
            v = v.text.replace("T", " ")[:19] if v.kind == "datetime" else v.text[:8] if v.kind == "time" else v.text
        elif isinstance(v, bytes):
            v = None
        out.append(v)
    h.update(json.dumps(out, ensure_ascii=False, default=str).encode("utf-8"))
    return h.hexdigest()


def _plan_layer(target, item, made, gpkg, spool_dir, feedback, links, taken=None):
    from ...share import qfield
    from .. import plan as planning
    from ..ticket import Entry

    main = apply.LayerTable(target)
    table, info = item["table"], item.get("info")
    notes = []
    stable = info.get("stable", True) if info else qfield._stable_ids(target)
    hash_names = info["names"] if info else main.names
    if made is not None:
        entries = made.entries(item["n"], hash_names)
        most = info["count"]
    else:
        entries = {u: Entry(u, int(u), None, None, None, False) for u in item["features"]}
        most = len(entries)
    reader = intake.open_copy(gpkg, "GPKG", [{"name": table, "rows": most}])
    try:
        copy_fields = reader.fields(table)
        copy_names = {f.name for f in copy_fields}
        others = [g.name() for g in target.fields() if g.name() not in main.names]     # joined, formulas, the key

        def usable(name):
            return not copies.column_refused(name, others + ["fid", "geom", "geometry"])

        shift = None
        if info:
            shift = diwan_road.shift_of(made, item["n"], info, info["cmap"], copy_fields, main,
                                        {e.main_fid: u for u, e in entries.items() if e.main_fid is not None
                                         and not u.startswith("~")}, {ID_COLUMN, "fid"}, usable)
            notes += shift.notes
            sent_names = [n for n in shift.sent + list(shift.added) if n in shift.cmap.values() or n in shift.sent]
            cmap = shift.cmap
            new_names = set(shift.new)
        else:
            sent_names = [n for n in item["fields"] if n in main.names]
            cmap = {n: n for n in sent_names}
            new_names = {f.name for f in copy_fields
                         if f.name not in sent_names and f.name.lower() not in (ID_COLUMN, "fid")
                         and f.name.lower() not in copies.NOT_SENT_BY_US
                         and not copies.column_refused(f.name, main.names + others)}
        sent = [main.schema.field(n) for n in sent_names]
        held_by = {now: c for c, now in cmap.items()}
        for n in sent_names:
            if held_by.get(n, n) not in copy_names:
                notes.append(("The copy lost the column {column}.", {"column": n}))
        new_columns = [model.Field(f.name, f.kind) for f in copy_fields if f.name in new_names]

        # the office features
        hashes, office_old, like_row = {}, {}, {}
        # where row numbers prove nothing, a row is known by what it was stored with
        idn = tuple(n for n in (info.get("idnames", main.names) if info else main.names) if n in main.names)
        stored = {} if stable else {u: (tuple(n for n in idn if n in e.row.a), e) for u, e in entries.items()
                                    if e.row is not None}
        for fid, state in main.rows():
            hashes[fid] = values.digest(state if shift is None else shift.orig(state), hash_names)
            for names in {names for names, _e in stored.values()}:
                like_row.setdefault((names, values.digest(state, names)), []).append(fid)
            if made is None:
                office_old[fid] = _old_hash(state, sent_names, qfield)
        real = {u: e for u, e in entries.items() if not u.startswith("~")}
        born_here = {u for u, e in real.items() if e.born}
        if made is not None:
            # (a database keeps the numbers: a feature born here is then simply at its own)
            found, _spare = qfield._match({u: (None, e.main_hash) for u, e in real.items()
                                           if u not in stored and not (stable and u in born_here)}, hashes, stable)
        else:
            found, _spare = qfield._match({u: (None, item["features"][u][1]) for u in real}, office_old, stable)
        by_number = stable and all(fid == int(u) for u, fid in found.items() if u not in born_here)
        used = set(found.values())
        unsure = set()
        for u, (names, e) in stored.items():
            rows = like_row.get((names, values.digest(e.row, names)), [])
            free = [fid for fid in rows if fid not in used]
            if free:
                found[u] = e.main_fid if e.main_fid in free else free[0]
                used.add(found[u])
        if not stable:
            _sure_only(found, unsure, real, stored, hashes, like_row)
            used = set(found.values())
        for u, e in real.items():
            if u in found or u in unsure:
                continue
            number = e.main_fid if u in born_here else int(u)
            if stable and (by_number or u in born_here) and number not in used:
                if number in hashes:
                    found[u] = number
            elif u in born_here and number in hashes and stable:
                found[u] = number
            elif not stable:
                unsure.add(u)

        # the copy's rows
        sent_wkt = info["sent_crs"] if info else main.schema.crs
        shapes = main.schema.geom != model.NONE and reader.has_shapes(table)
        how, pre = "same", None
        if shapes:
            how, pre = diwan_road._copy_system(reader.crs(table), sent_wkt or main.schema.crs,
                                               diwan_road._box_of(reader, table), None)
        geographic = shapes and target.crs().isGeographic()
        tol = model.Tol((5e-8 if geographic else 0.005) if how == "projection" else (1e-9 if geographic else 1e-6))
        if how == "datum":
            notes.append(("The copy came back in another datum. Values are merged; shapes are not. Use Match Two "
                          "Layers for the shapes.", {}))
        wanted = {f.name for f in new_columns}
        scratch = _Rows(spool_dir)
        for copy_fid, uid, state in reader.rows(table, ID_COLUMN):
            if uid is not None:
                uid = uid if uid.isdigit() else None
            g = state.g if pre is None or state.g is None else diwan_road._move(state.g, pre)
            a = {cmap[k]: v for k, v in state.a.items() if k in cmap}
            a.update({k: v for k, v in state.a.items() if k in wanted})
            scratch.add(copy_fid, uid, State(g, a))
        bad = reader.bad
    finally:
        reader.close()

    label = (made.meta.get("to") or made.meta.get("copy")) if made is not None else os.path.basename(gpkg)
    check = _child_check(links) if links else None
    spec = dict(
        schema=main.schema, sent=sent, names=main.names, tol=tol, to_main=None, main=main, found=found,
        hashes=hashes, entries=entries, rows=scratch.rows(), bad=bad, folder=spool_dir, new_columns=new_columns,
        shapes=shapes, other_datum=how == "datum", notes=notes, valid=diwan_road.valid_polygon, stable_copy=True,
        check=check, label=label, partial=ID_COLUMN not in copy_names)
    if made is not None:
        spec.update(mode="ticket", image=lambda uid, n=item["n"]: made.image(n, uid), shift=shift,
                    hash_names=hash_names, orig_sent=[shift.renames.get(n, n) for n in sent_names
                                                      if n not in shift.added],
                    refused=diwan_road.refused_values(made, item["n"], shift))
        source = QFieldSource(**spec)
        source.unsure_uids = frozenset(unsure)
    else:
        spec.update(mode="feature", image=None)
        for u, e in entries.items():
            fid = found.get(u)
            e.main_hash = hashes.get(fid) if fid is not None and office_old.get(fid) == item["features"][u][1] else b""
        source = OldSource(item["features"], taken=taken, **spec)
    try:
        out = planning.build(source, spool_dir, feedback)
    except BaseException:
        source.close()
        scratch.close()
        raise
    scratch.close()
    out.notes = source.notes
    out.road, out.target, out.table, out.undo_of = "qfield", "", target.id(), ""
    out.ticket, out.table_n, out.ticket_id = made, item.get("n"), made.id if made is not None else ""
    out.copy_path, out.driver = gpkg, "GPKG"
    close = out.close

    def close_all():
        close()
        source.close()

    out.close = close_all
    return out


def _sure_only(found, unsure, real, stored, hashes, like_row):
    """A layer whose rows move: equal rows are told apart by nothing, so a feature is found only when as many rows
    look like it as features of the copy do; otherwise every one of them goes to ``unsure``."""
    rows_with, wanted = {}, {}
    for fid, h in hashes.items():
        rows_with[h] = rows_with.get(h, 0) + 1
    for u, e in real.items():
        key = (stored[u][0], values.digest(e.row, stored[u][0])) if u in stored else e.main_hash
        wanted.setdefault(key, []).append(u)
    for key, uids in wanted.items():
        there = len(like_row.get(key, ())) if isinstance(key, tuple) else rows_with.get(key, 0)
        if 0 < there != len(uids):
            for u in uids:
                found.pop(u, None)
                unsure.add(u)


class _Rows:
    """The copy's rows of one table, on disk, so that the returned file is closed before the comparison."""

    def __init__(self, folder):
        import sqlite3
        import uuid

        from .. import spool

        os.makedirs(folder, exist_ok=True)
        self.spool = spool
        self.path = os.path.join(folder, f"rows-{uuid.uuid4().hex}.sqlite")
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=OFF")
        self.db.execute("PRAGMA synchronous=OFF")
        self.db.execute("CREATE TABLE r (n INTEGER PRIMARY KEY, fid INTEGER, uid TEXT, g BLOB, a TEXT)")

    def add(self, fid, uid, state):
        self.db.execute("INSERT INTO r (fid, uid, g, a) VALUES (?,?,?,?)",
                        (fid, uid, state.g, self.spool.dumps(state.a)))

    def rows(self):
        for fid, uid, g, a in self.db.execute("SELECT fid, uid, g, a FROM r ORDER BY n"):
            yield fid, uid, State(g, self.spool.loads(a))

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None
            try:
                os.remove(self.path)
            except OSError:
                pass


# ---- apply ----------------------------------------------------------------------------------------------------------
def apply_return(project, plans, feedback=None, patches=None, who=None):
    """-> {"added", "modified", "deleted", "files", "left", "warnings"}. Window thread: it writes into the edit
    sessions, one edit command per layer, and leaves the layers in edit mode (review, then Save or Undo). The record
    and the ticket are written when a layer is saved. ``patches``: {layer id: Patch} already made off the window
    thread."""
    from ...i18n import tr

    if who is None:
        from ...diwan.live import who as my_name

        who = my_name()
    totals = {"added": 0, "modified": 0, "deleted": 0, "files": 0, "left": [], "warnings": []}
    for lid, plan in plans:                    # before anything is written: two windows may have compared
        if project.mapLayer(lid) is not None:
            _refuse_unsaved(lid, [_copy_key(plan)])
    for lid, plan in plans:
        layer = project.mapLayer(lid)
        if layer is None:
            continue
        patch = (patches or {}).get(lid) or plan.patch()
        if getattr(plan, "undo_of", ""):
            run = record.Run(who, "undo", plan.ticket_id, "qfield", lid, title=tr("Undo of a return"),
                             undo_of=plan.undo_of)
            patch.fids = plan.restore_fids
        else:
            run = record.Run(who, plan.copy_path, plan.ticket_id or getattr(plan, "copy_id", ""), "qfield", lid,
                             title=tr("Changes from the field"))
        after = _after_save(project, lid, plan, patch, run)
        run.saved = after
        applied = apply.apply_layer(layer, patch, run, feedback)
        if not (patch.sets or patch.adds or patch.dels):
            try:                                        # nothing waits for a Save: record the decisions now
                after({"born": {}, "stored": {}, "taken": set(), "vanished": [], "mine": {}, "meta": {}})
            except Exception as e:  # noqa: BLE001
                _log.exception("merge3: the record of a return failed")
                totals["warnings"].append(f"record: {e}")
        totals["added"] += applied.counts["add"]
        totals["modified"] += applied.counts["change"]
        totals["deleted"] += applied.counts["delete"]
        if getattr(plan, "folder", ""):
            taken = [after_.a.get(n) for _k, _f, _b, after_, cols in patch.sets for n in cols]
            taken += [v for _k, s in patch.adds for v in s.a.values()]
            taken += waiting.values_waiting(plan)     # a photo of a waiting value is needed when it is answered
            copied, left = attach.bring(taken, plan.folder, plan.project_folder)
            totals["files"] += copied
            totals["left"] += left
    return totals


def qfield_stable(layer):
    from ...share import qfield

    return qfield._stable_ids(layer)


def _copy_key(plan):
    """What tells one return from another while it waits for a Save."""
    if getattr(plan, "undo_of", ""):
        return "undo:" + plan.undo_of
    return plan.ticket_id or getattr(plan, "copy_id", "")


class _after_save:
    """What is written once the user saves: taken from the plan now, because the plan is closed long before. It is
    kept as a merge3.journal job from before the save until the record and the ticket have it."""

    def __init__(self, project, lid, plan, patch, run):
        self.project, self.lid = project.fileName(), lid
        self.layer = project.mapLayer(lid)
        self.key = _copy_key(plan)
        self.undo = plan if run.undo_of else None
        seen, known, marks, ids = [], {}, {}, []
        cols, hold, renames = [], [], {}
        ticketed = getattr(plan, "ticket", None)
        if not run.undo_of and ticketed is not None:
            born = {k: (None, None) for k, _s in patch.adds}
            holds = waiting.holds_of(plan)
            seen = plan.source.seen(plan.table_n, born, {}, holds)
            cols, hold = diwan_road.column_records(plan, patch), diwan_road.held_columns(holds)
            renames = dict(plan.source.shift.renames)
            known = {u: 1 for u in plan.source.entries}
            if not qfield_stable(self.layer):
                at = {row[2]: row[1] for row in seen if isinstance(row[1], str) and row[2] is not None}
                now = plan.source.main.get(list(at))
                ids = [(at[fid], state) for fid, state in now.items()]
        elif not run.undo_of:                           # an older copy: which of its new rows were taken
            marks = {k: plan.source.mark(k) for k, _s in patch.adds}
        self.job = journal.new(run, record.Kept(plan), patch, plan.ticket_id, getattr(plan, "table_n", None), seen,
                               cols, hold, renames)
        self.job["known"], self.job["ids"] = known, ids
        self.marks = marks
        if run.undo_of:                                 # the rows that are back with no write
            self.undo = (plan.undo_items, plan.undo_now)

    def planned(self, columns, expect):
        self.job["columns"], self.job["expect"] = columns, expect
        journal.write(self.project, self.job)

    def discarded(self):
        journal.remove(self.project, self.job["run_id"])

    def __call__(self, got):
        job = self.job
        born = got["born"]
        layer = QgsProject.instance().mapLayer(self.lid)
        if layer is not None:                   # a column taken back before the save is offered again
            have = {f.name() for f in layer.fields()}
            job["cols"] = [c for c in job["cols"] if not c[3] or c[3] in have]
        job["born"] = list(born.items())
        uids = {k: _born_uid(job, self.layer, f) for k, f in born.items()}
        job["uids"] = list(uids.items())
        job["rows"] = list(got["stored"].items())
        job["taken"] = list(got["taken"])
        job["vanished"] = [(k,) for k in got["vanished"]]
        job["kept_values"] = list(got["mine"].items())
        meta = {k: dict(v) for k, v in got["meta"].items()}
        for k, mark in self.marks.items():
            if k in born and mark:
                meta.setdefault(k, {})["cd"] = mark
        # the record's items of added features are under their uids
        meta = [(uids.get(k, k), v) for k, v in meta.items()]
        nothing = not got["taken"] and (job["sets"] or job["adds"] or job["dels"])
        if self.undo is not None:
            items, now = self.undo
            state = {k: got["stored"].get(k) for k in got["taken"]}
            for k, (kind, before, after) in items.items():
                if k not in state:
                    state[k] = now.get(k)
            back = [k for k, (kind, before, after) in items.items()
                    if identity.is_back(kind, before, after, state[k])]
            job["back"] = back
            meta.append(("#back", {"keys": back}))
            nothing = not back and not got["taken"]
        job["meta"], job["stage"] = meta, "saved"
        if nothing:                                     # every change was taken back before the save
            journal.remove(self.project, job["run_id"])
            return
        try:
            journal.write(self.project, job)
        except OSError:
            _log.exception("merge3: the journal of a return could not be written")
        journal.finish(self.project, job)
