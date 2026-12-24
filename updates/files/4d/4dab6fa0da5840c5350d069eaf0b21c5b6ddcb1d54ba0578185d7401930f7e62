"""Office archive builder for Biruni capture jobs (Phase P7).

Creates and updates the local office archive for a job on job close or via the "Build archive" button:
  - Archive root: dock setting `biruni/field-photos/archive-root`, defaulting to `<photo folder>\\أرشيف بيروني`.
  - Job folder: `<job no> - <title>` (Windows-safe, trimmed, paths under 240 chars).
  - Section subfolders in tree order: `01 <section>\\`, with repeat instance subfolders using their title answer,
    e.g. `05 الطابق\\الطابق الأرضي\\شقة 101\\` (or `03 الطابق الأرضي\\شقة 101\\`).
  - Photos are COPIED as `<job code>_<item path short>_NN.jpg` (originals stay where they are),
    re-hashed from disk, verified against the original SHA-256, and then marked `archive` in CopyLedger.
  - Extra photos go in `99 صور إضافية`.
  - Rebuilds are idempotent: unchanged files are not recopied, and newly arrived photos are added.
  - A job folder belongs to one job (`.biruni-job.json` says which). Another job of the same number and title gets its
    own folder with the job id after the name. Folders from before the marker stay in place: see `_folder_owner`.
  - `.biruni-files.json` remembers which file is which photo. A file Biruni has no record of is never overwritten.
  - The sealed PDF report (`capture_report`) and `<job no>.xlsx` + `فهرس الأرشيف.xlsx` (`archive_xlsx`) are written.
"""
import hashlib
import json
import os
import re
import time

from qgis.core import QgsSettings

from ..i18n import tr
from ..safe_write import read_marker, write_small
from .archive_index import DAMAGED, JOB_MARKER, LAYOUT, LOCKED, marker_job_id, read_rows, workbook_job_id, write_row
from .archive_xlsx import DIR_QUALITY_KEYS, dir_quality_fields, index_entry
from .capture import clean_cap, clean_schema, schema_key, tree
from .copies import CopyLedger, different_volume, sha256_file

ARCHIVE_SETTING_KEY = "biruni/field-photos/archive-root"
DEFAULT_ARCHIVE_DIRNAME = "أرشيف بيروني"
EXTRA_PHOTOS_DIRNAME = "99 صور إضافية"
INDEX_FILENAME = "فهرس الأرشيف.xlsx"
MAX_ARCHIVE_PATH = 235
BASIS_EXT = ".basis.json"
FILES_MARKER = ".biruni-files.json"
SYSTEM_FILES = {"desktop.ini", "thumbs.db", ".ds_store"}

_WIN_UNSAFE_RE = re.compile("[<>:\"/\\\\|?*\\x00-\\x1f\\ud800-\\udfff]+")
_WS_RE = re.compile(r"\s+")
_WIN_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}


def safe_win_name(text, fallback="بند", max_len=64):
    """Strip Windows-unsafe characters (`<>:\"/\\|?*` and controls), collapse spaces, trim dots/spaces."""
    s = _WIN_UNSAFE_RE.sub(" ", str(text or ""))
    s = _WS_RE.sub(" ", s).strip().strip(". ")
    if not s:
        s = fallback
    stem = s.split(".")[0].upper()
    if stem in _WIN_RESERVED:
        s = f"_{s}"
    if max_len and len(s) > max_len:
        s = s[:max_len].rstrip(". ")
    return s or fallback


def safe_code_token(text, fallback="item", max_len=36):
    """Compact Windows-safe token for `<job code>_<item path short>_NN.jpg` filenames."""
    s = safe_win_name(text, fallback=fallback, max_len=max_len * 2)
    s = re.sub(r"[\s\-–—›/\\]+", "-", s).strip("-._ ")
    if not s:
        s = fallback
    if max_len and len(s) > max_len:
        s = s[:max_len].rstrip("-._ ")
    return s or fallback


def default_archive_root(photo_folder):
    """Default archive root `<photo folder>\\أرشيف بيروني`."""
    base = str(photo_folder or "").strip()
    return os.path.join(base, DEFAULT_ARCHIVE_DIRNAME) if base else DEFAULT_ARCHIVE_DIRNAME


def get_archive_root(photo_folder=""):
    """Return the configured archive root from QgsSettings, or `<photo folder>\\أرشيف بيروني` when unset."""
    configured = str(QgsSettings().value(ARCHIVE_SETTING_KEY, "") or "").strip()
    if configured:
        return configured
    return default_archive_root(photo_folder)


def set_archive_root(path):
    """Save the archive root in QgsSettings (empty string resets to default)."""
    p = str(path or "").strip()
    QgsSettings().setValue(ARCHIVE_SETTING_KEY, p)
    return p


def job_number_and_title(job, merged_state=None):
    """Extract `(job_no, title)` for a job record."""
    job = job if isinstance(job, dict) else {}
    job_id = str(job.get("id") or (merged_state or {}).get("job") or "JOB").strip()
    data = job.get("data") if isinstance(job.get("data"), dict) else {}
    raw_no = data.get("job_no")
    job_no = str(raw_no).strip() if raw_no not in (None, "") else ""
    title = str(job.get("title") or "").strip()
    if not job_no:
        job_no = title or job_id
    if not title:
        title = str(data.get("client") or job_no or job_id).strip()
    return job_no, title


def job_folder_name(job, merged_state=None, max_len=80):
    """Build Windows-safe `<job no> - <title>` folder name."""
    job_no, title = job_number_and_title(job, merged_state)
    safe_no = safe_win_name(job_no, fallback=str(job.get("id") or "JOB"), max_len=36)
    safe_title = safe_win_name(title, fallback=safe_no, max_len=max_len)
    if safe_title and safe_title != safe_no:
        combined = f"{safe_no} - {safe_title}"
    else:
        combined = safe_no
    return safe_win_name(combined, fallback=safe_no, max_len=max_len)


def _clamp_rel_dir(archive_root, job_dir_name, rel_parts, filename_budget=52):
    """Ensure `os.path.join(archive_root, job_dir_name, *rel_parts, <file>)` stays under 240 characters."""
    root_abs = os.path.abspath(archive_root)
    jname = safe_win_name(job_dir_name, fallback="JOB", max_len=70)
    parts = [safe_win_name(p, fallback="بند", max_len=48) for p in rel_parts if p]

    # Budget available for jname + parts
    avail = MAX_ARCHIVE_PATH - len(root_abs) - filename_budget - (len(parts) + 2)
    if avail < 24:
        avail = 24
    total_cur = len(jname) + sum(len(p) for p in parts)
    if total_cur > avail and parts:
        per_part = max(8, (avail - min(len(jname), 28)) // max(1, len(parts)))
        jname = safe_win_name(jname, fallback="JOB", max_len=max(12, min(len(jname), 32)))
        parts = [safe_win_name(p, fallback="بند", max_len=per_part) for p in parts]
    return jname, parts


def _resolve_original_photo(rec, folder):
    p = rec.get("photo") or ""
    if p and os.path.isabs(p) and os.path.isfile(p):
        return p
    if p and folder:
        cand = os.path.join(folder, p)
        if os.path.isfile(cand):
            return cand
    if p and os.path.isfile(p):
        return os.path.abspath(p)
    rid = rec.get("id") or ""
    if folder and rid:
        for ext in ("jpg", "jpeg", "png", "webp", "heic", "heif"):
            cand = os.path.join(folder, f"{rid}.{ext}")
            if os.path.isfile(cand):
                return cand
    return ""


def _copy_verified(src_path, dst_path, expected_sha="", dst_sha=""):
    """Copy `src_path` to `dst_path` (if needed) and verify what was written against `expected_sha`.

    The copy is written beside `dst_path`, re-hashed from disk, and only then takes its name: a copy that went wrong
    leaves the older file as it was. Idempotent on rebuild: a `dst_path` with the same SHA-256 is not recopied
    (`dst_sha`: its hash when the caller has just read it). Returns `(copied_now: bool, sha_hex: str)`.
    """
    src_sha = expected_sha or sha256_file(src_path)
    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)

    if os.path.isfile(dst_path):
        try:
            if not dst_sha and os.path.getsize(dst_path) == os.path.getsize(src_path):
                dst_sha = sha256_file(dst_path)
            if dst_sha == src_sha:
                return False, src_sha
        except OSError:
            pass

    part = dst_path + ".part"
    try:
        with open(src_path, "rb") as rf, open(part, "wb") as wf:
            while True:
                buf = rf.read(1 << 20)
                if not buf:
                    break
                wf.write(buf)
            wf.flush()
            os.fsync(wf.fileno())
        got = sha256_file(part)
        if got != src_sha:
            raise IOError(f"archive copy hash mismatch for {dst_path}: expected {src_sha}, got {got}")
        os.replace(part, dst_path)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return True, src_sha


# ---- whose folder ----------------------------------------------------------------------------------------------------
def _folder_owner(folder, claims=()):
    """The id of the job a folder belongs to; "" when it is nobody's (missing or empty); None when it has files and
    nothing says whose they are. A folder from before the marker is known by the job id in its own `<job no>.xlsx`
    (the newest one: two jobs may have written there), then by the archive index (`claims`: [(folder, job id)])."""
    if not os.path.isdir(folder):
        return ""
    if not any(n.lower() not in SYSTEM_FILES for _d, _s, names in os.walk(folder) for n in names):
        return ""
    d = read_marker(folder, JOB_MARKER)
    jid = marker_job_id(json.dumps(d)) if d is not None else ""
    if jid:
        return jid
    books = [os.path.join(folder, n) for n in os.listdir(folder) if n.lower().endswith(".xlsx") and n[:2] != "~$"]
    books = [b for b in books if os.path.isfile(b)]
    for b in sorted(books, key=os.path.getmtime, reverse=True):
        jid = workbook_job_id(b)
        if jid:
            return jid
    here = os.path.normcase(os.path.abspath(folder))
    return next((jid for path, jid in claims if jid and os.path.normcase(os.path.abspath(path)) == here), None)


def names_for_job(name, job_id, max_len=70):
    """`name`, then `name (job id)`: what a job's folder or file is called when another job has the plain name."""
    out = [name]
    for tail in dict.fromkeys((f" ({job_id[:8]})", f" ({job_id})")):
        out.append(name[:max(8, max_len - len(tail))].rstrip(". ") + tail)
    return out + [f"{out[-1]} {n}" for n in range(2, 20)]


def choose_job_folder(root, name, job_id, claims=(), known=None):
    """Where the archive of `job_id` goes inside `root`: the folder that is already its own, else the first name that
    no other job has. Folders are never renamed or moved. `known(folder)`: whether a folder that nothing identifies
    has photos of this job."""
    paths = [os.path.join(root, n) for n in names_for_job(name, job_id)]
    for p in paths:
        d = read_marker(p, JOB_MARKER)
        if d is not None and marker_job_id(json.dumps(d)) == job_id:
            return p
    for p in paths:
        owner = _folder_owner(p, claims)
        if owner in ("", job_id) or (owner is None and known is not None and known(p)):
            return p
    raise OSError(tr("No free folder name for this job in {folder}.").format(folder=root))


def _has_photo_of(folder, sources):
    """One of the files of `folder` is one of the photos `sources` (paths), byte for byte."""
    sizes = {}
    for p in sources:
        try:
            sizes.setdefault(os.path.getsize(p), []).append(p)
        except OSError:
            continue
    for d, _s, names in os.walk(folder):
        for n in names:
            full = os.path.join(d, n)
            try:
                same = sizes.get(os.path.getsize(full)) if n.lower().endswith(".jpg") else None
                if same and sha256_file(full) in {sha256_file(p) for p in same}:
                    return True
            except OSError:
                continue
    return False


# ---- which file is which photo ---------------------------------------------------------------------------------------
class _JobFiles:
    """The photos of one job folder: `{photo id: {"p": path inside the folder, "s": SHA-256}}`, kept in `FILES_MARKER`.
    A photo keeps its file name from build to build, whatever arrives later; a new one gets a free number."""

    def __init__(self, job_dir):
        self.job_dir = job_dir
        d = (read_marker(job_dir, FILES_MARKER) or {}).get("files")
        self.files = {pid: dict(e) for pid, e in (d.items() if isinstance(d, dict) else ())
                      if isinstance(e, dict) and isinstance(e.get("p"), str) and isinstance(e.get("s"), str)
                      and not os.path.isabs(e["p"]) and ".." not in e["p"].split("/")}
        self.saved = json.dumps(self.files, sort_keys=True)
        self.taken, self.next, self.loose, self.recorded = {}, {}, None, {}
        for e in self.files.values():
            folder, _sep, name = e["p"].rpartition("/")
            self.recorded.setdefault(os.path.normcase(folder), set()).add(os.path.normcase(name))

    def save(self):
        now = json.dumps(self.files, sort_keys=True)
        if now != self.saved:
            write_small(os.path.join(self.job_dir, FILES_MARKER), json.dumps(
                {"biruni_files": 1, "files": self.files}, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
            self.saved = now

    def path(self, pid):
        """The file of a photo when it is still there, or ""."""
        e = self.files.get(pid)
        p = os.path.join(self.job_dir, *e["p"].split("/")) if e else ""
        return p if p and os.path.isfile(p) else ""

    def _loose(self):
        """{SHA-256: [paths]} of the pictures in the folder that no photo is recorded for (an archive from before the
        record, or a build that was cut short). Read once, and only when a photo without a record comes."""
        if self.loose is None:
            self.loose = {}
            mine = {os.path.normcase(e["p"].replace("/", os.sep)) for e in self.files.values()}
            for d, _s, names in os.walk(self.job_dir):
                for n in names:
                    full = os.path.join(d, n)
                    if n.lower().endswith(".jpg") and os.path.normcase(os.path.relpath(full, self.job_dir)) not in mine:
                        try:
                            self.loose.setdefault(sha256_file(full), []).append(full)
                        except OSError:
                            continue
        return self.loose

    def good_copy(self, pid, sha):
        """A file of this folder that holds exactly this photo, or ""."""
        p = self.path(pid)
        try:
            if p and sha256_file(p) == sha:
                return p
        except OSError:
            pass
        return next(iter(self._loose().get(sha) or ()), "")

    def _free(self, target_dir, stem, number):
        """A name no file and no photo has, `number` when it can be."""
        key = os.path.normcase(target_dir)
        if key not in self.taken:
            self.taken[key] = {os.path.normcase(n) for n in os.listdir(target_dir)}
            rel = os.path.relpath(target_dir, self.job_dir).replace(os.sep, "/")
            self.taken[key] |= self.recorded.get(os.path.normcase(rel), set())
        taken, at = self.taken[key], (key, stem)
        name = f"{stem}_{number:02d}.jpg"
        while os.path.normcase(name) in taken:
            self.next[at] = self.next.get(at, 0) + 1
            name = f"{stem}_{self.next[at]:02d}.jpg"
        taken.add(os.path.normcase(name))
        return os.path.join(target_dir, name)

    def _drop_empty(self, folder):
        """The folders a moved file leaves empty, up to the job's own (rmdir takes nothing that holds anything)."""
        while os.path.normcase(folder) != os.path.normcase(self.job_dir):
            try:
                os.rmdir(folder)
            except OSError:
                return
            folder = os.path.dirname(folder)

    def put(self, pid, src, sha, target_dir, stem, number):
        """The photo `pid` (the file `src`, whose hash is `sha`) into `target_dir`. -> (path, copied now)"""
        os.makedirs(target_dir, exist_ok=True)
        dst = dst_sha = ""
        e, old = self.files.get(pid), self.path(pid)
        if old and os.path.normcase(os.path.dirname(old)) == os.path.normcase(target_dir):
            dst_sha = sha256_file(old)
            if dst_sha in (sha, e["s"]):         # as we left it (a preview gives way to its original); else not ours
                dst = old
        if not dst:
            here = [p for p in self._loose().get(sha) or ()
                    if os.path.normcase(os.path.dirname(p)) == os.path.normcase(target_dir)]
            if here:
                dst, dst_sha = here[0], sha
                self.loose[sha].remove(dst)
            elif old and sha256_file(old) == sha:      # its section or floor was renamed: the file moves with it
                dst, dst_sha = self._free(target_dir, stem, number), sha
                os.replace(old, dst)
                self._drop_empty(os.path.dirname(old))
            else:
                dst, dst_sha = self._free(target_dir, stem, number), ""
        copied, sha = _copy_verified(src, dst, expected_sha=sha, dst_sha=dst_sha)
        if pid:
            self.files[pid] = {"p": os.path.relpath(dst, self.job_dir).replace(os.sep, "/"), "s": sha}
        return dst, copied


def _report_basis_fingerprint(job, merged_state, model, hashes=None):
    """Return a stable fingerprint of everything that can affect the PDF report. `hashes`: {path: SHA-256} of the
    photos read a moment ago."""
    job_basis = dict(job or {})
    job_basis.pop("st", None)
    photos = []
    report_fields = ("k", "section", "path_label", "taken", "lat", "lon", "acc", "note",
                     "answers", "preview", "extra", "surveyor")
    # fields added later join the fingerprint only when set, so archives sealed before them still match
    optional_fields = ("avg_n", "avg_sd", "avg_best", "avg_dur", "avg_m", "avg_ok", "pos_src", "est_r", "est_k")
    for photo in list(model.get("photos") or ()) + list(model.get("extra_photos") or ()):
        item = {"id": str(photo.get("id") or "")}
        path = str(photo.get("photo_path") or "")
        if path and os.path.isfile(path):
            try:
                item["sha256"] = (hashes or {}).get(path) or sha256_file(path)
            except OSError:
                stat = os.stat(path)
                item["file"] = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
        item["report"] = {key: photo.get(key) for key in report_fields}
        item["report"].update({key: photo.get(key) for key in optional_fields if photo.get(key) is not None})
        # the camera direction and the picture quality join it the same way: a photo without them hashes as before
        item["report"].update({key: photo.get(key) for key in DIR_QUALITY_KEYS if photo.get(key) is not None})
        photos.append(item)
    photos.sort(key=lambda item: (item["id"], json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)))
    basis = {"job": job_basis, "state": merged_state or {}, "photos": photos}
    if (model.get("stats") or {}).get("removed_rows"):
        basis["removed"] = model["stats"]["removed_rows"]
    raw = json.dumps(basis, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8", "surrogatepass")).hexdigest()


def _basis_matches(pdf_path, fingerprint):
    try:
        with open(pdf_path + BASIS_EXT, encoding="utf-8") as f:
            basis = json.load(f)
        return isinstance(basis, dict) and basis.get("fingerprint") == fingerprint
    except (OSError, ValueError):
        return False


def _write_basis(pdf_path, fingerprint):
    path = pdf_path + BASIS_EXT
    part = path + ".part"
    with open(part, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"version": 1, "fingerprint": fingerprint}, ensure_ascii=False, indent=1) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(part, path)


def _find_or_build_sealed_pdf(job_dir, store_folder, job, model, merged_state=None, iface=None,
                              pdf_source_path=None, hashes=None):
    """Copy an existing sealed PDF report for the job into `job_dir`, or generate and seal one there."""
    from ..seal import core as seal_core
    from .capture_report import render_location_map, write_report

    job_no, _title = job_number_and_title(job)
    safe_no = safe_win_name(job_no, fallback=job.get("id") or "report", max_len=40)
    dst_pdf = os.path.join(job_dir, f"{safe_no}.pdf")
    fingerprint = _report_basis_fingerprint(job, merged_state, model, hashes)

    # 1. Check if caller supplied a pre-built sealed PDF or if one exists in jobs/<job_id>/
    cand_pdfs = []
    if pdf_source_path and os.path.isfile(pdf_source_path):
        cand_pdfs.append(pdf_source_path)
    jdir = os.path.join(store_folder, "jobs", str(job.get("id") or ""))
    if os.path.isdir(jdir):
        pdfs = [
            os.path.join(jdir, fn)
            for fn in os.listdir(jdir)
            if fn.lower().endswith(".pdf") and not fn.lower().endswith(seal_core.CERT_EXT)
        ]
        pdfs.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        cand_pdfs.extend(pdfs)

    for src_pdf in cand_pdfs:
        if os.path.isfile(src_pdf + seal_core.SEAL_EXT) and _basis_matches(src_pdf, fingerprint):
            _copy_verified(src_pdf, dst_pdf)
            for ext in (seal_core.SEAL_EXT, seal_core.QR_EXT, seal_core.CERT_EXT):
                if os.path.isfile(src_pdf + ext):
                    _copy_verified(src_pdf + ext, dst_pdf + ext)
            _write_basis(dst_pdf, fingerprint)
            return dst_pdf

    # 2. If dst_pdf already exists and is sealed and unchanged, keep it if no new photos were copied
    if (os.path.isfile(dst_pdf) and os.path.isfile(dst_pdf + seal_core.SEAL_EXT)
            and _basis_matches(dst_pdf, fingerprint)):
        try:
            st, _det = seal_core.check_file(dst_pdf)
            if st == seal_core.UNCHANGED:
                return dst_pdf
        except Exception:  # noqa: BLE001
            pass

    # 3. Generate and seal the PDF directly inside the archive job folder
    map_img = render_location_map(model, iface=iface)
    write_report(dst_pdf, model, map_image=map_img)
    _write_basis(dst_pdf, fingerprint)
    return dst_pdf


def build_job_archive(
    store,
    job_id,
    records=None,
    archive_root=None,
    ledger=None,
    iface=None,
    pdf_source_path=None,
):
    """Build or update the office archive for `job_id`.

    Returns a dictionary summarizing the archive location, copied/skipped photo counts, Excel paths,
    PDF path, and photo rows; `archive_notes` puts what the office must know about it into words.
    """
    from .archive_xlsx import strip_bidi_isolate, write_job_xlsx
    from .capture_jobs import resolve_job_schema
    from .capture_report import report_model
    from .server import read_log

    store_folder = store.folder
    if records is None:
        records = read_log(store_folder)
    else:
        records = list(records)

    if ledger is None:
        ledger = CopyLedger(store_folder)

    if not archive_root:
        archive_root = get_archive_root(store_folder)
    os.makedirs(archive_root, exist_ok=True)

    store.reload()
    job = store.get(job_id)
    merged = store.merged_state(job_id)
    schema, _is_unk = resolve_job_schema(store, job_id, merged, records)
    if job is None:
        job = {
            "id": job_id,
            "title": f"{tr('Unknown job')} ({job_id})",
            "schema": schema,
            "s": schema_key(schema),
            "data": {},
            "st": "open",
        }
    else:
        job = dict(job, schema=clean_schema(schema))

    job_no, title = job_number_and_title(job, merged)
    job_code = safe_code_token(job_no, fallback=job["id"], max_len=24)
    raw_job_dir_name = job_folder_name(job, merged)
    clamped_job_dir_name, _ = _clamp_rel_dir(archive_root, raw_job_dir_name, [])
    index_path = os.path.join(archive_root, INDEX_FILENAME)
    plain_dir = os.path.join(archive_root, clamped_job_dir_name)
    claims = []
    if os.path.isdir(plain_dir) and read_marker(plain_dir, JOB_MARKER) is None:     # an archive from before the marker
        claims = [(os.path.join(archive_root, str(r["folder"])), r["job_id"])
                  for r in reversed(read_rows(index_path)[0]) if r.get("folder")]

    def _known(folder):
        mine = [r for r in records if isinstance(r, dict) and (clean_cap(r.get("cap")) or {}).get("j") == job["id"]]
        return _has_photo_of(folder, [p for p in (_resolve_original_photo(r, store_folder) for r in mine) if p])

    job_dir = choose_job_folder(archive_root, clamped_job_dir_name, job["id"], claims, _known)
    own_folder = os.path.normcase(job_dir) != os.path.normcase(plain_dir) and not os.path.isdir(job_dir)
    clamped_job_dir_name = os.path.basename(job_dir)
    os.makedirs(job_dir, exist_ok=True)
    marker = read_marker(job_dir, JOB_MARKER) or {}
    if marker_job_id(json.dumps(marker)) != job["id"]:       # the folder is this job's from here on, also if we stop
        marker = {"biruni_job": 1, "job": job["id"]}
        write_small(os.path.join(job_dir, JOB_MARKER), json.dumps(marker, ensure_ascii=False))

    st_in = dict(merged) if isinstance(merged, dict) else {}
    if job_id and not st_in.get("job"):
        st_in["job"] = job_id
    t = tree(job["schema"], st_in, records)
    model = report_model(job, st_in, records, folder=store_folder)

    # Index photo entries from report_model by photo_id for rich metadata (answers, coords, local_time)
    model_photo_by_id = {}
    for p in list(model.get("photos") or ()) + list(model.get("extra_photos") or ()):
        if p.get("id"):
            model_photo_by_id[p["id"]] = p

    archived_photos = []
    copied_count = 0
    reused_count = 0
    files = _JobFiles(job_dir)
    apart = "archive_apart" if different_volume(store_folder, job_dir) else "archive_same"
    hashes = {}
    kept_ids, changed_ids, missing_ids = [], [], []

    def _place(rec, target_dir, stem, number):
        """The photo of `rec` into `target_dir`: (path, its SHA-256, the original's path, the original's SHA-256), or
        None when there is no file of it anywhere. The ledger hears of it only when the archived copy is the photo as
        it was received: an original that was damaged since then never replaces a good copy."""
        nonlocal copied_count, reused_count
        pid = rec.get("id") or ""
        src = _resolve_original_photo(rec, store_folder)
        received = "" if rec.get("preview") else str(rec.get("sha") or (ledger.get(pid) or {}).get("sha") or "")
        now = sha256_file(src) if src else ""
        good = now and (not received or now == received)
        want, source = now, src
        if not good:
            old = files.path(pid)
            want = received or (files.files[pid]["s"] if old else "")
            source = files.good_copy(pid, want) if want else ""
            if source:
                good = True
                kept_ids.append(pid)
            elif src:
                changed_ids.append(pid)
                if old:                          # neither is the photo we received: the archive stays as it is
                    reused_count += 1
                    return old, sha256_file(old), src, want
                want, source = now, src
            else:
                missing_ids.append(pid)
                if old:
                    reused_count += 1
                    return old, sha256_file(old), src, want
                return None
        dst, copied_now = files.put(pid, source, want, target_dir, stem, number)
        if copied_now:
            copied_count += 1
        else:
            reused_count += 1
        # Mark CopyLedger 'archive' ONLY after the copy is re-hashed and verified; a preview is not a copy of the photo
        if pid and good and not rec.get("preview"):
            ledger.mark(pid, "archive", sha=want, ssha=str(rec.get("ssha") or ""), places=(apart,))
        if pid in model_photo_by_id and source != src:
            model_photo_by_id[pid]["photo_path"] = dst          # the report shows the good copy
        hashes[dst if source != src else src] = want
        return dst, want, src or dst, received or want

    def _archive_slot_photos(slot_item, sec_folder_name, instance_folders):
        recs = slot_item.get("records") or []
        if not recs:
            return
        rel_parts = [sec_folder_name] + list(instance_folders)
        _jname, safe_parts = _clamp_rel_dir(archive_root, clamped_job_dir_name, rel_parts, filename_budget=54)
        target_dir = os.path.join(job_dir, *safe_parts)
        os.makedirs(target_dir, exist_ok=True)

        path_tokens = [safe_code_token(p, fallback="item", max_len=16) for p in (slot_item.get("path") or ())]
        if len(path_tokens) > 1:
            short_parts = path_tokens[1:]
        else:
            short_parts = path_tokens or [safe_code_token(slot_item.get("id") or "item", max_len=16)]
        item_path_short = safe_code_token("_".join(short_parts), fallback=slot_item.get("id") or "item", max_len=32)

        for idx, rec in enumerate(recs, 1):
            pid = rec.get("id") or ""
            # Ensure filename + path stays well under 240 chars
            base_prefix = f"{job_code}_{item_path_short}"
            max_prefix_len = max(12, MAX_ARCHIVE_PATH - len(os.path.abspath(target_dir)) - 10)
            if len(base_prefix) > max_prefix_len:
                base_prefix = base_prefix[:max_prefix_len].rstrip("_-.")
            placed = _place(rec, target_dir, base_prefix, idx)
            if placed is None:
                continue
            dst_path, verified_sha, src_path, orig_sha = placed
            arch_filename = os.path.basename(dst_path)

            mp = model_photo_by_id.get(pid) or {}
            rel_path = os.path.relpath(dst_path, job_dir)
            archived_photos.append({
                "id": pid,
                "k": slot_item.get("k") or "",
                "section": sec_folder_name,
                "archive_name": arch_filename,
                "archive_rel_path": rel_path.replace("\\", "/"),
                "archive_path": dst_path,
                "original_path": src_path,
                "sha": verified_sha,
                "orig_sha": orig_sha,
                "path_label": slot_item.get("path_label") or mp.get("path_label") or "",
                "lat": rec.get("lat") if rec.get("lat") is not None else mp.get("lat"),
                "lon": rec.get("lon") if rec.get("lon") is not None else mp.get("lon"),
                "acc": rec.get("acc") if rec.get("acc") is not None else mp.get("acc"),
                "time": mp.get("local_time") or str(rec.get("taken") or ""),
                "note": mp.get("note") or rec.get("note") or slot_item.get("note") or "",
                "answers": strip_bidi_isolate(mp.get("answers_text") or ""),
                "surveyor": mp.get("surveyor") or rec.get("surveyor") or rec.get("by") or "",
                "extra": False,
                "avg_n": rec.get("avg_n") if rec.get("avg_n") is not None else mp.get("avg_n"),
                "avg_sd": rec.get("avg_sd") if rec.get("avg_sd") is not None else mp.get("avg_sd"),
                "avg_best": rec.get("avg_best") if rec.get("avg_best") is not None else mp.get("avg_best"),
                "avg_dur": rec.get("avg_dur") if rec.get("avg_dur") is not None else mp.get("avg_dur"),
                "avg_m": rec.get("avg_m") if rec.get("avg_m") is not None else mp.get("avg_m"),
                "avg_ok": rec.get("avg_ok") if isinstance(rec.get("avg_ok"), bool) else mp.get("avg_ok"),
                # placed by steps under a poor sky (an estimate); absent for every other photo
                "pos_src": rec.get("pos_src") if rec.get("pos_src") is not None else mp.get("pos_src"),
                "est_r": rec.get("est_r") if rec.get("est_r") is not None else mp.get("est_r"),
                "est_k": rec.get("est_k") if rec.get("est_k") is not None else mp.get("est_k"),
            })
            # camera direction and picture quality: keys only for a photo that has them
            archived_photos[-1].update(dir_quality_fields(rec, mp))

    def _walk_node(node, sec_folder_name, instance_folders):
        if node["kind"] == "repeat":
            for inst_it in node.get("instances") or ():
                inst_folder = safe_win_name(inst_it.get("label") or f"{node['label']} {inst_it.get('order') or 1}", max_len=40)
                new_inst_folders = list(instance_folders) + [inst_folder]
                _archive_slot_photos(inst_it, sec_folder_name, new_inst_folders)
                for ch in inst_it.get("children") or ():
                    _walk_node(ch, sec_folder_name, new_inst_folders)
        else:
            _archive_slot_photos(node, sec_folder_name, instance_folders)
            for ch in node.get("children") or ():
                _walk_node(ch, sec_folder_name, instance_folders)

    # Walk sections in exact tree order: `01 <section>\`, `02 <section>\`, ...
    for sec_idx, root_node in enumerate(t["roots"], 1):
        sec_title = safe_win_name(root_node["label"], fallback=root_node["id"], max_len=42)
        sec_folder_name = f"{sec_idx:02d} {sec_title}"
        sec_dir = os.path.join(job_dir, sec_folder_name)
        os.makedirs(sec_dir, exist_ok=True)
        _walk_node(root_node, sec_folder_name, [])

    # Extra photos (`cap.k == "*"`) go in `99 صور إضافية`
    extra_recs = t.get("extra_records") or []
    if extra_recs:
        extra_dir = os.path.join(job_dir, EXTRA_PHOTOS_DIRNAME)
        os.makedirs(extra_dir, exist_ok=True)
        removed_photos = t.get("removed_photos") or {}      # taken for an item that was removed later: marked as such
        numbers = {"extra": 0, "removed": 0}
        for rec in extra_recs:
            pid = rec.get("id") or ""
            extra_short = "removed" if pid in removed_photos else "extra"
            numbers[extra_short] += 1
            placed = _place(rec, extra_dir, f"{job_code}_{extra_short}", numbers[extra_short])
            if placed is None:
                continue
            dst_path, verified_sha, src_path, orig_sha = placed
            arch_filename = os.path.basename(dst_path)

            mp = model_photo_by_id.get(pid) or {}
            rel_path = os.path.relpath(dst_path, job_dir)
            archived_photos.append({
                "id": pid,
                "k": "*",
                "section": EXTRA_PHOTOS_DIRNAME,
                "archive_name": arch_filename,
                "archive_rel_path": rel_path.replace("\\", "/"),
                "archive_path": dst_path,
                "original_path": src_path,
                "sha": verified_sha,
                "orig_sha": orig_sha,
                "path_label": mp.get("path_label") or tr("Extra photo for this job"),
                "lat": rec.get("lat") if rec.get("lat") is not None else mp.get("lat"),
                "lon": rec.get("lon") if rec.get("lon") is not None else mp.get("lon"),
                "acc": rec.get("acc") if rec.get("acc") is not None else mp.get("acc"),
                "time": mp.get("local_time") or str(rec.get("taken") or ""),
                "note": mp.get("note") or rec.get("note") or "",
                "answers": "",
                "surveyor": mp.get("surveyor") or rec.get("surveyor") or rec.get("by") or "",
                "extra": True,
                "avg_n": rec.get("avg_n") if rec.get("avg_n") is not None else mp.get("avg_n"),
                "avg_sd": rec.get("avg_sd") if rec.get("avg_sd") is not None else mp.get("avg_sd"),
                "avg_best": rec.get("avg_best") if rec.get("avg_best") is not None else mp.get("avg_best"),
                "avg_dur": rec.get("avg_dur") if rec.get("avg_dur") is not None else mp.get("avg_dur"),
                "avg_m": rec.get("avg_m") if rec.get("avg_m") is not None else mp.get("avg_m"),
                "avg_ok": rec.get("avg_ok") if isinstance(rec.get("avg_ok"), bool) else mp.get("avg_ok"),
                # placed by steps under a poor sky (an estimate); absent for every other photo
                "pos_src": rec.get("pos_src") if rec.get("pos_src") is not None else mp.get("pos_src"),
                "est_r": rec.get("est_r") if rec.get("est_r") is not None else mp.get("est_r"),
                "est_k": rec.get("est_k") if rec.get("est_k") is not None else mp.get("est_k"),
            })
            archived_photos[-1].update(dir_quality_fields(rec, mp))

    files.save()

    # Copy or build the sealed PDF report
    pdf_path = _find_or_build_sealed_pdf(
        job_dir, store_folder, job, model, merged_state=st_in, iface=iface, pdf_source_path=pdf_source_path,
        hashes=hashes,
    )

    # Write `<job no>.xlsx` and atomically update `فهرس الأرشيف.xlsx`
    safe_xlsx_stem = safe_win_name(job_no, fallback=job["id"], max_len=48)
    xlsx_path = os.path.join(job_dir, f"{safe_xlsx_stem}.xlsx")
    write_job_xlsx(xlsx_path, job, model, archived_photos)

    index_row = index_entry(index_path, job, model, job_dir)
    if marker.get("row") != index_row:
        marker["row"] = index_row
        write_small(os.path.join(job_dir, JOB_MARKER), json.dumps(marker, ensure_ascii=False))
    index_result = write_row(index_path, index_row)

    older = []
    with os.scandir(archive_root) as entries:
        for d in entries:
            if d.is_dir() and os.path.normcase(d.path) != os.path.normcase(job_dir):
                m = read_marker(d.path, JOB_MARKER)
                if m is not None and marker_job_id(json.dumps(m)) == job["id"]:
                    older.append(d.name)

    return {
        "older_folders": sorted(older),
        "numbered": bool(str((job.get("data") or {}).get("job_no") or "").strip()),
        "job_id": job["id"],
        "job_no": job_no,
        "title": title,
        "archive_root": archive_root,
        "job_dir": job_dir,
        "xlsx_path": xlsx_path,
        "pdf_path": pdf_path,
        "index_path": index_path,
        "index_row": index_row,
        "index_state": index_result["state"],
        "index_written": index_result["path"],
        "own_folder": own_folder,
        "kept_ids": kept_ids,
        "changed_ids": changed_ids,
        "missing_ids": missing_ids,
        "photos": archived_photos,
        "copied_count": copied_count,
        "reused_count": reused_count,
        "built_at": int(time.time() * 1000),
    }


def archive_notes(res):
    """What the office must know about a finished archive: [(text, it is a warning)]."""
    out = []
    if res.get("own_folder"):
        out.append((tr("Another job has the same number and title, so this one has its own folder: {folder}").format(
            folder=os.path.basename(res["job_dir"])), False))
    if res.get("older_folders"):
        out.append((tr("This job also has a folder under an earlier name, left as it is: {folder}").format(
            folder="، ".join(res["older_folders"][:3])), False))
    name = os.path.basename(res.get("index_written") or "")
    state = res.get("index_state")
    if state in (DAMAGED, LAYOUT, LOCKED) and not name:
        out.append((tr("The archive index could not be written. Close it in Excel, then build the archive of this job "
                       "again."), True))
    elif state == LOCKED:
        out.append((tr("The archive index is open in another program or cannot be reached. It was not changed. The row "
                       "of this job is in {file} and moves into the index next time.").format(file=name), True))
    elif state in (DAMAGED, LAYOUT):
        out.append((tr("The archive index could not be read, so it was left as it is. The row of this job is in "
                       "{file}. Restore the index from a backup, or move it away to have a new one made.").format(
                           file=name), True))
    for key, text in (
            ("kept_ids", tr("{n} photos on this computer are damaged or missing. The archive kept its good copies.")),
            ("changed_ids", tr("{n} photos on this computer changed after they were received and the archive has no "
                               "good copy. They do not count as archived.")),
            ("missing_ids", tr("{n} photos are missing on this computer and are not in the archive as received."))):
        if res.get(key):
            out.append((text.format(n=len(res[key])), True))
    return out
