"""Capture jobs store and office dialog: create jobs from templates, freeze their schema, send to the guide."""
import copy
import json
import os
import re
import threading
import time

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsMessageLog, QgsPointXY,
                       QgsProject)
from qgis.PyQt.QtCore import QDate, Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QKeySequence, QShortcut
from qgis.PyQt.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox,
                                 QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                                 QMessageBox, QProgressDialog, QPushButton, QSpinBox, QStackedWidget, QVBoxLayout,
                                 QWidget)

from ..i18n import is_rtl, tr
from .capture import (DEV_RE, JOB_ID_RE, MAX_CAP, NODE_ID_RE, cap_payload, clean_cap, clean_schema, clean_state,
                      job_extras, merge_states, new_job, schema_key)
from .capture_templates import is_builtin_template
from .capture_ui import MeterBar

ITEM_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")


def _lri(text):
    """Wrap a Latin/ID display run in LRI/PDI when the UI is RTL."""
    return f"\u2066{text}\u2069" if is_rtl() else text


def _schema_label(schema):
    if is_builtin_template(schema):
        return schema["title"]
    ref = _lri(f"({schema['id']}@{schema['rev']})")
    return f"{schema['title']} {ref}"


def resolve_job_schema(store, job_id, merged=None, records=()):
    """Return the frozen schema for a known job, or resolve/synthesize one for an unknown job."""
    from .capture_dialog import load_office_schemas

    job = store.get(job_id) if store is not None else None
    if job and isinstance(job.get("schema"), dict):
        return job["schema"], False
    s_ref = str((merged or {}).get("s") or "")
    office = load_office_schemas()
    if s_ref:
        for s in office:
            if schema_key(s) == s_ref:
                return s, True
        sid = s_ref.split("@", 1)[0]
        for s in office:
            if s["id"] == sid:
                return s, True

    # Synthesize a fallback schema from state instances, answers, photos, skips, and photo records
    nodes_by_id = {}
    parent_of = {}
    root_ids = []

    def _ensure_node(nid, is_repeat=False, has_photos=False):
        if not NODE_ID_RE.fullmatch(str(nid or "")):
            return None
        n = nodes_by_id.get(nid)
        if n is None:
            n = {"id": nid, "label": nid.replace("_", " ").title(), "req": True}
            nodes_by_id[nid] = n
        if is_repeat and "repeat" not in n:
            n["repeat"] = {"min": 1, "max": 200}
        if has_photos and "photos" not in n:
            n["photos"] = [1, 50]
        return n

    inst = (merged or {}).get("inst") or {}
    for iid, info in inst.items():
        if not isinstance(info, dict):
            continue
        nid = info.get("n")
        if not _ensure_node(nid, is_repeat=True):
            continue
        p_iid = info.get("p") or ""
        if p_iid and p_iid in inst:
            p_nid = inst[p_iid].get("n")
            if p_nid and p_nid != nid and nid not in parent_of:
                parent_of[nid] = p_nid
        elif nid not in root_ids:
            root_ids.append(nid)

    for r in records or ():
        cap = clean_cap(r.get("cap") if isinstance(r, dict) else None)
        if not cap or cap["j"] != job_id:
            continue
        prev_nid = None
        for nid, _iid, _ord in cap.get("ch") or ():
            if not _ensure_node(nid, is_repeat=True):
                continue
            if prev_nid and prev_nid != nid and nid not in parent_of:
                parent_of[nid] = prev_nid
            elif not prev_nid and nid not in root_ids:
                root_ids.append(nid)
            prev_nid = nid
        k = cap["k"]
        if k != "*" and ":" in k:
            iid_part, leaf_nid = k.split(":", 1)
            if _ensure_node(leaf_nid, is_repeat=bool(iid_part and not prev_nid), has_photos=True):
                if prev_nid and prev_nid != leaf_nid and leaf_nid not in parent_of:
                    parent_of[leaf_nid] = prev_nid
                elif leaf_nid not in parent_of and leaf_nid not in root_ids:
                    root_ids.append(leaf_nid)

    for mapping_key, has_ph in (("ph", True), ("ans", False), ("skip", False), ("note", False)):
        for k, val in ((merged or {}).get(mapping_key) or {}).items():
            if k == "*" or ":" not in str(k):
                continue
            iid_part, nid = str(k).split(":", 1)
            n = _ensure_node(nid, is_repeat=bool(iid_part and iid_part in inst), has_photos=has_ph)
            if n is None:
                continue
            if iid_part and iid_part in inst:
                p_nid = inst[iid_part].get("n")
                if p_nid and p_nid != nid and nid not in parent_of:
                    parent_of[nid] = p_nid
            if nid not in parent_of and nid not in root_ids:
                root_ids.append(nid)
            if mapping_key == "ans" and isinstance(val, dict):
                existing_q = {q["name"] for q in (n.get("q") or ())}
                q_list = list(n.get("q") or ())
                for qname in val:
                    if qname not in existing_q:
                        q_list.append({"name": qname, "label": qname, "type": "text", "req": False})
                        existing_q.add(qname)
                if q_list:
                    n["q"] = q_list

    for nid, p_nid in list(parent_of.items()):
        p_node = nodes_by_id.get(p_nid)
        c_node = nodes_by_id.get(nid)
        if p_node and c_node and p_nid != nid:
            ch_list = p_node.setdefault("nodes", [])
            if c_node not in ch_list:
                ch_list.append(c_node)

    roots = [nodes_by_id[nid] for nid in root_ids if nid in nodes_by_id and nid not in parent_of]
    for nid, n in nodes_by_id.items():
        if nid not in parent_of and n not in roots:
            roots.append(n)
    if not roots:
        roots = [{"id": "item", "label": tr("Checklist item"), "req": True, "photos": [1, 10]}]

    raw_s = {
        "biruni_capture": 1,
        "id": "unknown",
        "rev": 1,
        "title": tr("Unknown job"),
        "job": [],
        "nodes": roots,
    }
    return clean_schema(raw_s), True


class JobStore:
    """Stores jobs and per-device state files under `<photo_folder>/jobs/<jobId>/`."""

    def __init__(self, folder):
        self.folder = folder
        self.jobs_dir = os.path.join(folder, "jobs")
        self.lock = threading.Lock()
        self.jobs = {}
        self.last_archive_error = ""
        self.reload()

    def reload(self):
        with self.lock:
            self.jobs = {}
            if not os.path.isdir(self.jobs_dir):
                return
            for jid in sorted(os.listdir(self.jobs_dir)):
                if not JOB_ID_RE.match(jid):
                    continue
                jpath = os.path.join(self.jobs_dir, jid, "job.json")
                if not os.path.isfile(jpath):
                    continue
                try:
                    with open(jpath, encoding="utf-8") as f:
                        d = json.load(f)
                    if isinstance(d, dict) and d.get("id") == jid and isinstance(d.get("schema"), dict):
                        d["schema"] = clean_schema(d["schema"])
                        self.jobs[jid] = d
                except (OSError, ValueError):
                    continue

    def _write_job(self, job):
        jdir = os.path.join(self.jobs_dir, job["id"])
        os.makedirs(jdir, exist_ok=True)
        path = os.path.join(jdir, "job.json")
        part = path + ".part"
        with open(part, "w", encoding="utf-8") as f:
            json.dump(job, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(part, path)

    def create(self, schema, data=None, title="", loc=None, to="", job_id=None, **extras):
        """Create a job with a frozen schema snapshot and write `jobs/<jobId>/job.json`.

        `extras` are the optional job keys of capture.new_job: due, area, team, note, tpl."""
        job = new_job(copy.deepcopy(schema), data=data, title=title, loc=loc, to=to, job_id=job_id, **extras)
        with self.lock:
            self._write_job(job)
            self.jobs[job["id"]] = job
        return copy.deepcopy(job)

    def get(self, job_id):
        with self.lock:
            j = self.jobs.get(job_id)
            return copy.deepcopy(j) if j else None

    def list_jobs(self, status=None):
        with self.lock:
            items = list(self.jobs.values())
        items.sort(key=lambda j: (0 if j.get("st") == "open" else 1, -(j.get("created") or 0), j["id"]))
        if status is not None:
            items = [j for j in items if j.get("st", "open") == status]
        return copy.deepcopy(items)

    def set_status(self, job_id, st):
        st = "closed" if st == "closed" else "open"
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            if st != job.get("st"):
                if st == "closed":
                    job["closed_at"] = int(time.time() * 1000)
                else:
                    job.pop("closed_at", None)
            job["st"] = st
            self._write_job(job)
            return copy.deepcopy(job)

    def update(self, job_id, **changes):
        """Change the office-side fields of a job: title, to, loc, due, area, team, note (the schema stays frozen)."""
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            if "title" in changes and str(changes["title"] or "").strip():
                job["title"] = str(changes["title"]).strip()[:80]
            if "to" in changes:
                job["to"] = str(changes["to"] or "").strip()[:64]
            if "loc" in changes:
                loc = changes["loc"]
                ok = (isinstance(loc, (list, tuple)) and len(loc) == 2
                      and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in loc)
                      and -180 <= loc[0] <= 180 and -90 <= loc[1] <= 90)
                job["loc"] = [round(float(loc[0]), 7), round(float(loc[1]), 7)] if ok else None
            keys = ("due", "area", "team", "note")
            if any(k in changes for k in keys):
                cur = {k: job.get(k) for k in keys}
                cur.update({k: changes[k] for k in keys if k in changes})
                for k in keys:
                    job.pop(k, None)
                extras = job_extras(cur["due"], cur["area"], cur["team"], cur["note"])
                job.update(extras)
                if extras.get("team"):
                    job["to"] = extras["team"][0]["n"][:64]
            self._write_job(job)
            return copy.deepcopy(job)

    def duplicate(self, job_id, title=None):
        """A new open job with the same frozen schema, answers, place, assignees and due date (no photos or progress)."""
        with self.lock:
            src = self.jobs.get(job_id)
            src = copy.deepcopy(src) if src else None
        if src is None:
            raise KeyError(job_id)
        return self.create(src["schema"], data=src.get("data"), title=title or src.get("title") or "",
                           loc=src.get("loc"), to=src.get("to") or "", due=src.get("due"), area=src.get("area"),
                           team=src.get("team"), note=src.get("note") or "", tpl=src.get("tpl"))

    def close_job(self, job_id, build_archive=True, records=None, archive_root=None, ledger=None, iface=None):
        job = self.set_status(job_id, "closed")
        self.last_archive_error = ""
        if build_archive:
            try:
                from .archive import build_job_archive

                res = build_job_archive(
                    self,
                    job_id,
                    records=records,
                    archive_root=archive_root,
                    ledger=ledger,
                    iface=iface,
                )
                from .archive_drive import schedule_after_archive

                schedule_after_archive(self, job_id, res, ledger)
            except Exception as e:  # noqa: BLE001 - the job stays closed; callers show the recorded error
                self.last_archive_error = str(e) or repr(e)
                QgsMessageLog.logMessage(
                    f"field photos: archive for {job_id} could not be built: {e!r}",
                    "Biruni GIS",
                    Qgis.MessageLevel.Warning,
                )
        return job

    def reopen_job(self, job_id):
        return self.set_status(job_id, "open")

    def _safe_job_dir(self, job_id):
        if not isinstance(job_id, str):
            raise ValueError("bad job id")
        jid = job_id.strip()
        if not JOB_ID_RE.fullmatch(jid):
            raise ValueError(f"bad job id: {job_id!r}")
        base = os.path.abspath(self.jobs_dir)
        jdir = os.path.abspath(os.path.join(base, jid))
        if os.path.dirname(jdir) != base:
            raise ValueError("unsafe job path")
        return jid, jdir

    def _safe_state_path(self, job_id, dev):
        jid, jdir = self._safe_job_dir(job_id)
        if not isinstance(dev, str):
            raise ValueError("bad dev id")
        did = dev.strip()
        if not DEV_RE.fullmatch(did):
            raise ValueError(f"bad dev id: {dev!r}")
        spath = os.path.abspath(os.path.join(jdir, f"state-{did}.json"))
        if os.path.dirname(spath) != jdir:
            raise ValueError("unsafe state path")
        return jid, did, jdir, spath

    @staticmethod
    def _atomic_write_json(path, obj):
        part = path + ".part"
        with open(part, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(part, path)

    def take_state(self, job_id, dev, state, item_id=None):
        """Keep the highest rev per (job_id, dev) in `jobs/<jobId>/state-<dev>.json`; ignore older or replayed snapshots."""
        if not isinstance(state, dict):
            raise ValueError("state must be an object")
        jid, did, jdir, spath = self._safe_state_path(job_id, dev)
        if state.get("job") not in (None, "") and str(state.get("job")).strip() != jid:
            raise ValueError("job id mismatch")
        if state.get("dev") not in (None, "") and str(state.get("dev")).strip() != did:
            raise ValueError("dev id mismatch")
        iid = str(item_id or state.get("id") or "").strip()
        if iid and not ITEM_ID_RE.fullmatch(iid):
            iid = ""
        with self.lock:
            job = self.jobs.get(jid)
            schema = job["schema"] if job else None
            raw = dict(state, job=jid, dev=did)
            st = clean_state(raw, schema)
            prev_ids = []
            if os.path.isfile(spath):
                try:
                    with open(spath, encoding="utf-8") as f:
                        old = json.load(f)
                    if isinstance(old, dict):
                        prev_ids = [x for x in (old.get("ids") or ()) if isinstance(x, str)]
                        if isinstance(old.get("id"), str) and old["id"] not in prev_ids:
                            prev_ids.append(old["id"])
                        if int(old.get("rev", -1)) >= st["rev"]:
                            if iid and iid not in prev_ids:
                                old["ids"] = (prev_ids + [iid])[-200:]
                                self._atomic_write_json(spath, old)
                            return old, False
                except (OSError, ValueError):
                    pass
            if iid and iid not in prev_ids:
                prev_ids.append(iid)
            if prev_ids:
                st["ids"] = prev_ids[-200:]
            os.makedirs(jdir, exist_ok=True)
            self._atomic_write_json(spath, st)
            return st, True

    def save_state(self, raw_state):
        """Save a device state snapshot (`state-<dev>.json`) if its rev is newer."""
        if not isinstance(raw_state, dict):
            raise ValueError("state must be an object")
        return self.take_state(raw_state.get("job"), raw_state.get("dev"), raw_state, item_id=raw_state.get("id"))

    def state_ids(self):
        """Return all state item ids recorded across `jobs/*/state-*.json` (for Drive cleanup receipts)."""
        out = set()
        if not os.path.isdir(self.jobs_dir):
            return out
        for jid in os.listdir(self.jobs_dir):
            if not JOB_ID_RE.fullmatch(jid):
                continue
            jdir = os.path.join(self.jobs_dir, jid)
            if not os.path.isdir(jdir):
                continue
            for name in os.listdir(jdir):
                if name.startswith("state-") and name.endswith(".json"):
                    try:
                        with open(os.path.join(jdir, name), encoding="utf-8") as f:
                            d = json.load(f)
                        if isinstance(d, dict):
                            if isinstance(d.get("id"), str) and d["id"]:
                                out.add(d["id"])
                            for x in d.get("ids") or ():
                                if isinstance(x, str) and x:
                                    out.add(x)
                    except (OSError, ValueError):
                        continue
        return out

    def unknown_job_ids(self, records=()):
        """List safe job IDs that have `state-*.json` files or bound photo records but no `job.json`."""
        with self.lock:
            known = set(self.jobs)
        found = set()
        if os.path.isdir(self.jobs_dir):
            for jid in sorted(os.listdir(self.jobs_dir)):
                if not JOB_ID_RE.fullmatch(jid) or jid in known:
                    continue
                jdir = os.path.join(self.jobs_dir, jid)
                if not os.path.isdir(jdir) or os.path.isfile(os.path.join(jdir, "job.json")):
                    continue
                if any(n.startswith("state-") and n.endswith(".json") for n in os.listdir(jdir)):
                    found.add(jid)
        for r in records or ():
            cap = clean_cap(r.get("cap") if isinstance(r, dict) else None)
            if cap and cap["j"] not in known:
                found.add(cap["j"])
        return sorted(found)

    def states(self, job_id):
        try:
            _jid, jdir = self._safe_job_dir(job_id)
        except ValueError:
            return []
        if not os.path.isdir(jdir):
            return []
        out = []
        for name in sorted(os.listdir(jdir)):
            if name.startswith("state-") and name.endswith(".json"):
                try:
                    with open(os.path.join(jdir, name), encoding="utf-8") as f:
                        out.append(json.load(f))
                except (OSError, ValueError):
                    continue
        return out

    def merged_state(self, job_id):
        job = self.get(job_id)
        schema = job["schema"] if job else None
        m = merge_states(self.states(job_id), schema)
        if not m.get("job") and isinstance(job_id, str) and JOB_ID_RE.fullmatch(job_id.strip()):
            m["job"] = job_id.strip()
        return m

    def payload(self, limit=MAX_CAP):
        """Build the `guide.cap` payload for all open jobs."""
        return cap_payload(self.list_jobs(status="open"), limit=limit)


def export_job_report_dialog(store, job_id, records=(), iface=None, parent=None, path=None, open_after=True):
    """Build and write a sealed PDF report for `job_id` with a cancellable QProgressDialog."""
    import datetime as dt
    from .capture_report import render_location_map, report_model, write_report

    if not job_id:
        return None
    store.reload()
    job = store.get(job_id)
    merged = store.merged_state(job_id)
    schema, _ = resolve_job_schema(store, job_id, merged, records)
    if job is None:
        job = {"id": job_id, "title": f"{tr('Unknown job')} ({job_id})", "schema": schema, "s": schema_key(schema),
               "data": {}, "st": "open"}
    else:
        job = dict(job, schema=schema)

    try:
        _jid, default_dir = store._safe_job_dir(job_id)
    except ValueError:
        default_dir = store.folder
    os.makedirs(default_dir, exist_ok=True)
    today = dt.date.today().isoformat()
    default_path = os.path.join(default_dir, f"report-{today}.pdf")

    if path is None:
        path, _ = QFileDialog.getSaveFileName(parent, tr("Save report"), default_path, "PDF (*.pdf)")
    if not path:
        return None

    model = report_model(job, merged, records, folder=store.folder)
    dlg = QProgressDialog(tr("Writing the PDF…"), tr("Cancel"), 0, 100, parent)
    dlg.setWindowTitle(tr("Capture Job Report"))
    dlg.setWindowModality(Qt.WindowModality.WindowModal)
    dlg.setMinimumDuration(0)
    dlg.setValue(0)
    QApplication.processEvents()

    map_img = render_location_map(model, iface=iface)

    def _on_progress(step, total):
        if dlg.wasCanceled():
            return False
        pct = int(round(100.0 * step / max(total, 1)))
        dlg.setValue(min(99, pct))
        QApplication.processEvents()
        return not dlg.wasCanceled()

    try:
        res = write_report(path, model, map_image=map_img, progress=_on_progress)
    finally:
        dlg.setValue(100)
        dlg.close()

    if res.get("cancelled"):
        return res
    if open_after and os.path.isfile(path):
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
    return res


def _canvas_center_wgs84(iface):
    if iface is None or not hasattr(iface, "mapCanvas") or iface.mapCanvas() is None:
        return None
    canvas = iface.mapCanvas()
    ext = canvas.extent()
    if ext.isEmpty():
        return None
    c = ext.center()
    crs = canvas.mapSettings().destinationCrs()
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    if crs.isValid() and crs != wgs84:
        try:
            c = QgsCoordinateTransform(crs, wgs84, QgsProject.instance()).transform(QgsPointXY(c.x(), c.y()))
        except Exception:  # noqa: BLE001
            return None
    if -180 <= c.x() <= 180 and -90 <= c.y() <= 90:
        return [round(c.x(), 7), round(c.y(), 7)]
    return None


class NewJobDialog(QDialog):
    """Dialog to create a new job from a template, fill in job questions, and pick its location."""

    def __init__(self, schemas, iface=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("New job"))
        self.resize(500, 420)
        self.iface = iface
        self.schemas = list(schemas)
        self._q_widgets = {}

        v = QVBoxLayout(self)
        top = QFormLayout()
        self.tpl_combo = QComboBox()
        for s in self.schemas:
            self.tpl_combo.addItem(_schema_label(s), s)
        self.tpl_combo.currentIndexChanged.connect(self._rebuild_questions)
        top.addRow(tr("Template:"), self.tpl_combo)

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText(tr("Optional — defaults to the title question or job ID"))
        top.addRow(tr("Job title:"), self.title_edit)

        self.to_edit = QLineEdit()
        self.to_edit.setPlaceholderText(tr("Any field member"))
        top.addRow(tr("Assigned to:"), self.to_edit)

        lrow = QHBoxLayout()
        self.loc_box = QCheckBox(tr("Include location (lon, lat):"))
        self.lon_spin = QDoubleSpinBox()
        self.lon_spin.setRange(-180.0, 180.0)
        self.lon_spin.setDecimals(6)
        self.lat_spin = QDoubleSpinBox()
        self.lat_spin.setRange(-90.0, 90.0)
        self.lat_spin.setDecimals(6)
        map_btn = QPushButton(tr("From map"))
        map_btn.clicked.connect(self._take_from_map)
        lrow.addWidget(self.loc_box)
        lrow.addWidget(self.lon_spin)
        lrow.addWidget(self.lat_spin)
        lrow.addWidget(map_btn)
        top.addRow(tr("Location:"), lrow)
        v.addLayout(top)

        self.q_container = QWidget()
        self.q_form = QFormLayout(self.q_container)
        v.addWidget(self.q_container, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

        self._take_from_map()
        self._rebuild_questions()

    def _take_from_map(self):
        loc = _canvas_center_wgs84(self.iface)
        if loc:
            self.loc_box.setChecked(True)
            self.lon_spin.setValue(loc[0])
            self.lat_spin.setValue(loc[1])

    def current_schema(self):
        return self.tpl_combo.currentData()

    def _rebuild_questions(self, *_a):
        while self.q_form.rowCount():
            self.q_form.removeRow(0)
        self._q_widgets = {}
        s = self.current_schema() or {}
        for q in s.get("job") or ():
            t = q["type"]
            lbl = q["label"] + (" *" if q.get("req") else "")
            if t == "choice":
                w = QComboBox()
                if not q.get("req"):
                    w.addItem("", "")
                for c in q.get("choices") or ():
                    w.addItem(c, c)
            elif t == "integer":
                w = QSpinBox()
                w.setRange(int(q.get("min") if q.get("min") is not None else -1_000_000),
                           int(q.get("max") if q.get("max") is not None else 1_000_000))
            elif t == "number":
                w = QDoubleSpinBox()
                w.setRange(float(q.get("min") if q.get("min") is not None else -1e9),
                           float(q.get("max") if q.get("max") is not None else 1e9))
                w.setDecimals(2)
            elif t == "yesno":
                w = QCheckBox()
            elif t == "date":
                w = QDateEdit(QDate.currentDate())
                w.setDisplayFormat("yyyy-MM-dd")
                w.setCalendarPopup(True)
            else:
                w = QLineEdit()
            self._q_widgets[q["name"]] = (q, w)
            self.q_form.addRow(lbl, w)

    def values(self):
        out = {}
        for name, (q, w) in self._q_widgets.items():
            t = q["type"]
            if t == "choice":
                v = w.currentData()
            elif t in ("integer", "number"):
                v = w.value()
            elif t == "yesno":
                v = w.isChecked()
            elif t == "date":
                v = w.date().toString("yyyy-MM-dd")
            elif t == "multi":
                v = [x.strip() for x in w.text().replace("،", ",").split(",") if x.strip()]
            else:
                v = w.text().strip()
            if v not in ("", None, []):
                out[name] = v
        return out

    def location(self):
        return [round(self.lon_spin.value(), 7), round(self.lat_spin.value(), 7)] if self.loc_box.isChecked() else None

    def _ok(self):
        vals = self.values()
        s = self.current_schema() or {}
        for q in s.get("job") or ():
            if q.get("req") and vals.get(q["name"]) in (None, "", []):
                QMessageBox.warning(self, self.windowTitle(),
                                    tr("Please fill in \"{q}\".").format(q=q["label"]))
                return
        self.accept()


class JobsDialog(QDialog):
    """The field jobs window: jobs home (cards or list), job detail, templates, and the new-job wizard.

    It stays the shell the dock opens: `JobsDialog(store, server=, iface=, records=, on_changed=, parent=)`, `.exec()` and
    `.set_records()`. The list of jobs is still `self.table`, and the handlers `_export_report`, `_close_selected`,
    `_build_archive_selected`, `_open_archive_search` and `create_job` keep their behaviour."""

    GEOMETRY_KEY = "biruni/capture_jobs/geometry"

    def __init__(self, store, server=None, iface=None, records=(), on_changed=None, parent=None):
        super().__init__(parent)
        from .capture_home import JobDetail, JobsHome, jobs_qss
        from .capture_ui import tokens

        self.setObjectName("CapJobs")
        self.setWindowTitle(tr("Field jobs"))
        self.resize(1120, 720)
        self._restore_geometry()
        self.store = store
        self.server = server
        self.iface = iface
        self.records = list(records)
        self.on_changed = on_changed
        self.last_error = ""
        self.progress_dlg = None
        self._rows = {}
        self.gallery = None

        v = QVBoxLayout(self)
        v.setSpacing(10)
        head = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        self.title_lbl = QLabel(tr("Field jobs"))
        self.title_lbl.setObjectName("DetailTitle")
        intro = QLabel(tr("A template says what to capture. A job sends it to a place and a surveyor."))
        intro.setObjectName("Hint")
        intro.setWordWrap(True)
        title_box.addWidget(self.title_lbl)
        title_box.addWidget(intro)
        head.addLayout(title_box, 1)
        self.tab_jobs = QPushButton(tr("Jobs"))
        self.tab_templates = QPushButton(tr("Templates"))
        self.tab_group = QButtonGroup(self)
        for b in (self.tab_jobs, self.tab_templates):
            b.setObjectName("SegTab")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.tab_group.addButton(b)
            head.addWidget(b)
        self.tab_jobs.setChecked(True)
        self.tab_jobs.clicked.connect(self._show_home)
        self.tab_templates.clicked.connect(self._show_templates)
        head.addSpacing(12)
        self.new_btn = QPushButton(tr("New job"))
        self.new_btn.setObjectName("Primary")
        self.new_btn.setShortcut("Ctrl+N")
        self.new_btn.setToolTip(f"{tr('New job')} (Ctrl+N)")
        self.new_btn.clicked.connect(lambda: self._new_job())
        head.addWidget(self.new_btn)
        v.addLayout(head)

        self.pages = QStackedWidget()
        self.home = JobsHome()
        self.detail = JobDetail(store, iface, self.records)
        self.pages.addWidget(self.home)
        self.pages.addWidget(self.detail)
        self.tpl_page = None
        v.addWidget(self.pages, 1)
        self.table = self.home.table

        self.home.openRequested.connect(self._open_detail)
        self.home.newRequested.connect(lambda: self._new_job())
        self.home.templatesRequested.connect(self._show_templates)
        self.home.actionRequested.connect(self._do_action)
        self.detail.backRequested.connect(self._show_home)
        self.detail.actionRequested.connect(self._do_action)

        foot = QHBoxLayout()
        self.status_lbl = QLabel()
        self.status_lbl.setWordWrap(True)
        foot.addWidget(self.status_lbl, 1)
        self.send_lbl = QLabel()
        self.send_lbl.setObjectName("Hint")
        self.send_meter = MeterBar(0, MAX_CAP)
        self.send_meter.setFixedWidth(140)
        foot.addWidget(self.send_lbl)
        foot.addWidget(self.send_meter)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.accept)
        buttons.accepted.connect(self.accept)
        foot.addWidget(buttons)
        v.addLayout(foot)

        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        self.setStyleSheet(jobs_qss(tokens(self), "CapJobs"))
        self.refresh()

    # -- window state ---------------------------------------------------------------------------------------------
    def _restore_geometry(self):
        try:
            from qgis.core import QgsSettings

            raw = QgsSettings().value(self.GEOMETRY_KEY)
            if raw:
                self.restoreGeometry(raw)
        except Exception:  # noqa: BLE001 - a bad saved geometry must not stop the window
            pass

    def done(self, r):
        try:
            from qgis.core import QgsSettings

            QgsSettings().setValue(self.GEOMETRY_KEY, self.saveGeometry())
        except Exception:  # noqa: BLE001
            pass
        super().done(r)

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() == Qt.Key.Key_Escape and self.pages.currentIndex() != 0:
            self._show_home()
            e.accept()
            return
        super().keyPressEvent(e)

    # -- pages ----------------------------------------------------------------------------------------------------
    def _show_home(self):
        self.pages.setCurrentWidget(self.home)
        self.tab_jobs.setChecked(True)

    def _focus_search(self):
        self._show_home()
        self.home.focus_search()

    def _open_detail(self, jid=None):
        jid = jid if isinstance(jid, str) and jid else self.selected_job_id()
        row = self._rows.get(jid)
        if row is None:
            return None
        self.home.select(jid)
        self.detail.show_job(row, self.records)
        self.pages.setCurrentWidget(self.detail)
        self.tab_jobs.setChecked(True)
        return self.detail

    def _show_templates(self):
        if self.tpl_page is None:
            from .capture_gallery import TemplateGallery

            page = QWidget()
            pv = QVBoxLayout(page)
            pv.setContentsMargins(0, 0, 0, 0)
            bar = QHBoxLayout()
            lab = QLabel(tr("Templates"))
            lab.setObjectName("Title")
            bar.addWidget(lab)
            bar.addStretch(1)
            self.tpl_btn = QPushButton(tr("Template editor…"))
            self.tpl_btn.clicked.connect(self._edit_templates)
            bar.addWidget(self.tpl_btn)
            pv.addLayout(bar)
            self.gallery = TemplateGallery(mode="manage")
            self.gallery.useRequested.connect(lambda sid: self._new_job(template_id=sid))
            self.gallery.editRequested.connect(self._edit_template)
            pv.addWidget(self.gallery, 1)
            self.tpl_page = page
            self.pages.addWidget(page)
        else:
            self.gallery.reload()
        self.pages.setCurrentWidget(self.tpl_page)
        self.tab_templates.setChecked(True)

    # -- data -----------------------------------------------------------------------------------------------------
    def set_records(self, records):
        self.records = list(records or ())
        self.refresh()
        if self.progress_dlg is not None:
            try:
                self.progress_dlg.set_records(self.records)
            except RuntimeError:
                self.progress_dlg = None

    def refresh(self):
        from .capture_home import job_rows

        self.store.reload()
        rows = job_rows(self.store, self.records)
        self._rows = {r["id"]: r for r in rows}
        self.home.set_rows(rows)
        self._update_footer()
        if self.pages.currentWidget() is self.detail:
            row = self._rows.get(self.detail.job_id)
            if row is None:
                self._show_home()
            else:
                self.detail.show_job(row, self.records)

    def _update_footer(self):
        from .capture_home import payload_size, size_text

        open_jobs = self.store.list_jobs(status="open")
        size = payload_size(open_jobs)
        if self.server is None:
            self.send_lbl.setText(tr("Receiving is off: start receiving photos to send jobs to the phones."))
        elif open_jobs:
            self.send_lbl.setText(tr("{n} open jobs sent to the phones").format(n=len(open_jobs)))
        else:
            self.send_lbl.setText(tr("No open jobs."))
        self.send_meter.setValue(size or 0)
        self.send_meter.setToolTip(size_text(size, MAX_CAP) if size is not None else tr("This job cannot be sent to the phones. Check the template."))
        if size:
            self.send_lbl.setText(f"{self.send_lbl.text()}   {size_text(size, MAX_CAP)}")

    def selected_job_id(self):
        if self.pages.currentWidget() is self.detail and self.detail.job_id:
            return self.detail.job_id
        return self.home.selected()

    def _do_action(self, key, jid=None):
        """One entry for every menu: select the job, then call the same handler a button would."""
        if jid:
            self.home.select(jid)
        name = {"open": "_open_detail", "report": "_export_report", "map": "_zoom_to_job",
                "duplicate": "_duplicate_selected", "archive": "_build_archive_selected",
                "close": "_close_selected", "reopen": "_reopen_selected", "search_archive": "_open_archive_search",
                "refresh": "refresh", "folder": "_open_job_folder", "edit": "_edit_job",
                "template": "_view_template"}.get(key)
        if name is None:
            return None
        handler = getattr(self, name)
        return handler()

    # -- actions --------------------------------------------------------------------------------------------------
    def _open_progress(self):
        jid = self.selected_job_id()
        if not jid:
            return None
        from .capture_progress import ProgressDialog

        dlg = ProgressDialog(self.store, jid, self.records, self.iface, parent=self)
        self.progress_dlg = dlg
        dlg.exec()
        self.progress_dlg = None
        return dlg

    def _export_report(self, path=None, open_after=True):
        jid = self.selected_job_id()
        if not jid:
            return None
        res = export_job_report_dialog(self.store, jid, self.records, self.iface, parent=self,
                                       path=path, open_after=open_after)
        if res and not res.get("cancelled"):
            self.status_lbl.setText(tr("Saved: {p}").format(p=res["pdf"]))
        return res

    def publish(self, limit=MAX_CAP):
        """Send open jobs to the server guide; refuse and restore if over the 60 KB limit."""
        try:
            payload = self.store.payload(limit=limit)
        except ValueError:
            self.last_error = tr("Too many open jobs to send to the phones (exceeds {kb} KB). Close finished jobs first.").format(
                kb=limit // 1000
            )
            self.status_lbl.setText(self.last_error)
            return False
        self.last_error = ""
        if self.server is not None:
            self.server.set_capture(payload)
        if self.on_changed is not None:
            self.on_changed(payload)
        n = len(payload["jobs"]) if payload else 0
        self.status_lbl.setText(tr("{n} open jobs ready for the phones.").format(n=n) if n else tr("No open jobs."))
        return True

    def create_job(self, schema, data=None, title="", loc=None, to="", limit=MAX_CAP, **extras):
        """Programmatic job creation that checks the cap payload limit before keeping the job open.

        `extras` are the optional job keys: due, area, team, note, tpl."""
        job = self.store.create(schema, data=data, title=title, loc=loc, to=to, **extras)
        if not self.publish(limit=limit):
            self.store.close_job(job["id"], build_archive=False)
            self.refresh()
            return None
        self.refresh()
        return job

    def _new_job(self, template_id=None):
        from .capture_wizard import NewJobWizard

        dlg = NewJobWizard(self.store, self.iface, self.records, self.parent(), template_id=template_id, parent=self)
        if not dlg.exec():
            return None
        job = self.create_job(**dlg.spec())
        if job is None:
            if self.last_error:
                QMessageBox.warning(self, self.windowTitle(), self.last_error)
            return None
        self._show_home()
        self.home.select(job["id"])
        self.home.show_notice(tr("The job was created and sent to the phones."), job["id"])
        return job

    def _edit_templates(self):
        from .capture_dialog import SchemaDialog, load_office_schemas

        schemas = load_office_schemas()
        dlg = SchemaDialog(schemas[0] if schemas else None, self)
        dlg.exec()
        if self.gallery is not None:
            self.gallery.reload()

    def _edit_template(self, sid):
        from .capture_dialog import SchemaDialog

        e = self.gallery.entry(sid) if self.gallery is not None else None
        if e is None:
            return None
        dlg = SchemaDialog(e["schema"], self)
        dlg.exec()
        self.gallery.reload()
        return dlg

    def _zoom_to_job(self):
        from .capture_home import job_extent, zoom_canvas_to

        jid = self.selected_job_id()
        row = self._rows.get(jid) if jid else None
        if row is None:
            return False
        ok = zoom_canvas_to(self.iface, job_extent(row.get("job")))
        if not ok:
            self.status_lbl.setText(tr("This job has no location"))
        return ok

    def _duplicate_selected(self):
        jid = self.selected_job_id()
        if not jid or jid not in self._rows or self._rows[jid]["unknown"]:
            return None
        job = self.store.duplicate(jid)
        if not self.publish():
            self.store.close_job(job["id"], build_archive=False)
            self.refresh()
            if self.last_error:
                QMessageBox.warning(self, self.windowTitle(), self.last_error)
            return None
        self.refresh()
        self._show_home()
        self.home.select(job["id"])
        self.home.show_notice(tr("The job was duplicated and sent to the phones."), job["id"])
        return job

    def _edit_job(self):
        from .capture_wizard import JobEditDialog

        jid = self.selected_job_id()
        job = self.store.get(jid) if jid else None
        if job is None:
            return None
        dlg = JobEditDialog(self.store, job, self.iface, self)
        if dlg.exec():
            self.store.update(jid, **dlg.changes())
            self.publish()
            self.refresh()
        return dlg

    def _view_template(self):
        from .capture_home import SchemaOutlineDialog

        jid = self.selected_job_id()
        row = self._rows.get(jid) if jid else None
        if row is None:
            return None
        dlg = SchemaOutlineDialog(row["schema"], self)
        dlg.exec()
        return dlg

    def _open_job_folder(self):
        from .capture_home import open_folder

        jid = self.selected_job_id()
        if not jid:
            return False
        try:
            _jid, jdir = self.store._safe_job_dir(jid)
        except ValueError:
            return False
        os.makedirs(jdir, exist_ok=True)
        return open_folder(jdir)

    def _build_archive_selected(self):
        jid = self.selected_job_id()
        if not jid:
            return None
        from .archive import build_job_archive

        ledger = getattr(getattr(self.server, "store", None), "ledger", None)
        res = build_job_archive(self.store, jid, records=self.records, ledger=ledger, iface=self.iface)
        from .archive_drive import schedule_after_archive

        schedule_after_archive(self.store, jid, res, ledger)
        self.status_lbl.setText(tr("Archive built: {p}").format(p=res["job_dir"]))
        return res

    def _open_archive_search(self, modal=True):
        from .archive_search import ArchiveSearchDialog

        dlg = ArchiveSearchDialog(store=self.store, records=self.records, iface=self.iface, parent=self)
        if modal:
            dlg.exec()
        return dlg

    def _close_selected(self):
        jid = self.selected_job_id()
        if not jid:
            return
        ledger = getattr(getattr(self.server, "store", None), "ledger", None)
        self.store.close_job(jid, records=self.records, ledger=ledger, iface=self.iface)
        archive_error = self.store.last_archive_error
        self.publish()
        self.refresh()
        if archive_error:
            message = tr("The job is closed, but its archive could not be built: {error}").format(
                error=archive_error
            ) + f' ({tr("Build archive")})'
            self.status_lbl.setText(message)
            QMessageBox.warning(self, self.windowTitle(), message)

    def _reopen_selected(self):
        jid = self.selected_job_id()
        if not jid:
            return
        self.store.reopen_job(jid)
        if not self.publish():
            self.store.close_job(jid, build_archive=False)
            if self.last_error:
                QMessageBox.warning(self, self.windowTitle(), self.last_error)
        self.refresh()
