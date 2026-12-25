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

from qgis.core import QgsProject

from .. import Refused, apply, attach, intake, model, record, ticket, values, waiting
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
        links = _links(project, layers, targets, gpkg)
        for item in layers:
            target = targets.get(item["name"])
            if target is None:
                continue
            if target.readOnly():
                raise Refused("The layer {layer} is read only. Nothing was changed.", layer=target.name())
            plan = _plan_layer(target, item, made, gpkg, spool_dir, feedback, links.get(item["name"], []))
            plan.folder, plan.project_folder = folder, os.path.dirname(project.fileName())
            out.append((target.id(), plan))
        return out
    except BaseException:
        out.close()
        raise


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
        super().__init__(False, None, False, **spec)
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


def _plan_layer(target, item, made, gpkg, spool_dir, feedback, links):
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
        hashes, office_old = {}, {}
        for fid, state in main.rows():
            hashes[fid] = values.digest(state if shift is None else shift.orig(state), hash_names)
            if made is None:
                office_old[fid] = _old_hash(state, sent_names, qfield)
        real = {u: e for u, e in entries.items() if not u.startswith("~")}
        born_here = {u for u, e in real.items() if e.born}
        if made is not None:
            found, _spare = qfield._match({u: (None, e.main_hash) for u, e in real.items()}, hashes, stable)
        else:
            found, _spare = qfield._match({u: (None, item["features"][u][1]) for u in real}, office_old, stable)
        by_number = stable and all(fid == int(u) for u, fid in found.items())
        used = set(found.values())
        unsure = set()
        for u, e in real.items():
            if u in found:
                continue
            number = e.main_fid if u in born_here else int(u)
            if stable and by_number and number not in used:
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
        source = OldSource(item["features"], **spec)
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
    """-> {"added", "modified", "deleted", "files", "left"}. Window thread: it writes into the edit sessions, one
    edit command per layer, and leaves the layers in edit mode (review, then Save or Undo). The record and the
    ticket are written when a layer is saved. ``patches``: {layer id: Patch} already made off the window thread."""
    from ...i18n import tr

    if who is None:
        from ...diwan.live import who as my_name

        who = my_name()
    totals = {"added": 0, "modified": 0, "deleted": 0, "files": 0, "left": []}
    for lid, plan in plans:
        layer = project.mapLayer(lid)
        if layer is None:
            continue
        patch = (patches or {}).get(lid) or plan.patch()
        if getattr(plan, "undo_of", ""):
            run = record.Run(who, "undo", plan.ticket_id, "qfield", lid, title=tr("Undo of a return"),
                             undo_of=plan.undo_of)
        else:
            run = record.Run(who, plan.copy_path, plan.ticket_id, "qfield", lid, title=tr("Changes from the field"))
        after = _after_save(project, lid, plan, patch, run)
        run.saved = after
        applied = apply.apply_layer(layer, patch, run, feedback)
        after.applied = applied
        if not (patch.sets or patch.adds or patch.dels):
            after(set(), {})                       # nothing waits for a Save: record the decisions now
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


class _after_save:
    """What is written once the user saves: taken from the plan now, because the plan is closed long before."""

    def __init__(self, project, lid, plan, patch, run):
        self.project, self.lid, self.patch, self.run = project.fileName(), lid, patch, run
        self.kept = record.Kept(plan)
        self.applied = None
        self.ticket_id, self.table_n = plan.ticket_id, getattr(plan, "table_n", None)
        self.seen, self.columns = [], []
        self.returning = not run.undo_of and getattr(plan, "ticket", None) is not None
        if self.returning:
            born = {k: (None, None) for k, _s in patch.adds}
            self.seen = plan.source.seen(plan.table_n, born, {}, waiting.holds_of(plan))
            self.columns = diwan_road.column_records(plan, patch)

    def __call__(self, written, born):
        applied = self.applied or apply.Applied()
        applied.born = born
        applied.uids = {k: str(f) for k, f in born.items()}
        run_id = record.write(self.project, self.run, self.kept, applied, self.patch, written)
        applied.run_id = run_id
        try:
            self._ticket(run_id, written, born)
        finally:
            waiting.finish(self.project, applied.waiting)

    def _ticket(self, run_id, written, born):
        if not self.ticket_id or not (self.run.undo_of or self.returning):
            return
        made = ticket.find(self.project, self.ticket_id)
        if made is None:
            return
        try:
            if self.run.undo_of:
                if written:
                    ticket.reopen(made, self.run.undo_of)
                return
            unwritten = {k for k, *_ in self.patch.sets + self.patch.dels if k not in written}
            rows = []
            for row in self.seen:
                uid = row[1]
                if isinstance(uid, tuple):                    # a row added by this run
                    fid = born.get(uid[1])
                    if fid is None:                           # not saved: it is offered again
                        continue
                    row = (row[0], str(fid), fid) + row[3:]
                elif uid in unwritten:                        # undone before the save
                    continue
                rows.append(row)
            layer = QgsProject.instance().mapLayer(self.lid)
            have = None if layer is None else {f.name() for f in layer.fields()}
            ticket.close(made, run_id, rows, [c for c in self.columns        # a column taken back is offered again
                                              if not c[3] or have is None or c[3] in have])
        finally:
            made.shut()
