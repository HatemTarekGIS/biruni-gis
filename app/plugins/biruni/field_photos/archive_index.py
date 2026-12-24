"""The archive index (`فهرس الأرشيف.xlsx`): one row per job, in a workbook that belongs to the office.

People open the index in Excel, sort it, add their own columns and sheets, and keep it on Google Drive. So:

* A missing index and one that cannot be read are different things. Only a missing one is made anew.
* The sheet is found by its "Job ID" heading and each column by its own heading (in any of Biruni's languages, also the
  older wordings), wherever the user moved them. A job's row is changed in place; nothing else in the file is touched.
* An index that is open in Excel, damaged or laid out in another way stays as it is. The row goes to a second file
  beside it (`SIDE_NAME`), the search reads both, and the rows move into the index once it can be written again.
* What the library cannot keep (shapes, slicers) is never dropped silently: the old file is copied beside it first.
"""
import contextlib
import json
import os
import re
import shutil
import time
import unicodedata
import warnings
import zipfile

from ..i18n import LANGUAGE_INFO, is_rtl, load_strings, tr
from ..safe_write import read_marker

FIELDS = ("code", "title", "client", "ref_no", "district", "dates", "surveyors", "percent", "status", "folder",
          "job_id")
HEADINGS = {"code": "Job number", "title": "Job title:", "client": "Client / owner", "ref_no": "Reference no.",
            "district": "District", "dates": "Dates", "surveyors": "Field member", "percent": "Completion",
            "status": "Status", "folder": "Folder", "job_id": "Job ID"}
# headings that earlier versions wrote and the translations no longer have
OLD_HEADINGS = {"job_id": ("معرّف المعاملة", "شناسه پرونده"), "code": ("رقم المعاملة", "شمارهٔ پرونده"),
                "title": ("عنوان المعاملة:", "عنوان پرونده:"), "surveyors": ("Surveyor", "المهندس المساح")}
WIDTHS = (18, 30, 26, 18, 22, 28, 24, 14, 16, 36, 16)
HEAD_ROWS, HEAD_COLS = 12, 80          # where a heading is looked for: the user may have put a title above it
MIN_HEADINGS = 4                       # another sheet of the user's may have a "Job ID" column too

JOB_MARKER = ".biruni-job.json"        # in every job folder: whose it is, and its row of the index
SIDE_NAME = "فهرس الأرشيف - صفوف جديدة"
SIDE_TAG = "biruni-archive-index-pending"
SIDES = 9

OK, MISSING, DAMAGED, LAYOUT, LOCKED = "ok", "missing", "damaged", "layout", "locked"

_names = {}


def _plain(text):
    """A heading without marks, case, colon or spacing, to compare it."""
    s = unicodedata.normalize("NFKD", str(text if text is not None else ""))
    s = "".join(c for c in s if unicodedata.category(c) not in ("Mn", "Cf", "Cc"))
    return " ".join(s.replace("ى", "ي").split()).strip(" :*").casefold()


def heading_names(field):
    """Every wording of a heading Biruni has written, in any language."""
    if not _names:
        tables = [load_strings(lng.code) for lng in LANGUAGE_INFO]
        for f, english in HEADINGS.items():
            words = [english, tr(english), *(t.get(english, english) for t in tables), *OLD_HEADINGS.get(f, ())]
            _names[f] = {_plain(w) for w in words}
    return _names[field]


def _find_table(wb):
    """(sheet, heading row, {field: column}) of the index in a workbook, or None."""
    best = None
    for ws in wb.worksheets:
        for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, HEAD_ROWS), max_col=min(ws.max_column, HEAD_COLS)):
            words = {c.column: _plain(c.value) for c in row if c.value not in (None, "")}
            ids = [col for col, w in words.items() if w in heading_names("job_id")]
            if not ids:
                continue
            cols = {"job_id": ids[0]}
            for i, f in enumerate(FIELDS[:-1]):
                # two columns with one name: the one nearer to where Biruni had put it is ours
                near = ids[0] - (len(FIELDS) - 1 - i)
                hits = [col for col, w in words.items() if w in heading_names(f)]
                if hits:
                    cols[f] = min(hits, key=lambda col: abs(col - near))
            for i, f in enumerate(FIELDS[1:-1], 1):
                # a heading that was reworded: still ours when it stands between its two neighbours
                at = ids[0] - (len(FIELDS) - 1 - i)
                if f not in cols and at in words and at not in cols.values() and (
                        cols.get(FIELDS[i - 1]) == at - 1 and cols.get(FIELDS[i + 1]) == at + 1):
                    cols[f] = at
            if len(cols) >= MIN_HEADINGS and (best is None or len(cols) > len(best[2])):
                best = (ws, row[0].row, cols)
    return best


def _stamp(path):
    st = os.stat(path)
    return st.st_mtime_ns, st.st_size


class _Book:
    """An index file as it is now: `state`, and when it is OK the workbook, the sheet and where the columns are."""

    def __init__(self, path):
        from openpyxl import load_workbook

        self.path, self.wb, self.ws, self.lossy = path, None, None, False
        if not os.path.lexists(path):
            self.state = MISSING
            return
        try:
            self.stamp = _stamp(path)
            with warnings.catch_warnings(record=True) as said:
                warnings.simplefilter("always")
                self.wb = load_workbook(path, rich_text=True)
            self.lossy = any("will be removed" in str(w.message) for w in said)
        except OSError:                 # held by another program, or a cloud file that is not on this computer now
            self.state = LOCKED
            return
        except Exception:  # noqa: BLE001 - half synced, cut short, or not a workbook at all
            self.state = DAMAGED
            return
        found = _find_table(self.wb)
        if found is None:
            self.close()
            self.state = LAYOUT
            return
        self.ws, self.head, self.cols = found
        self.state = OK

    def close(self):
        if self.wb is not None:
            with contextlib.suppress(Exception):
                self.wb.close()

    @property
    def pending(self):
        """This is a side file Biruni made, not a file of the user's with a similar name."""
        return self.state == OK and (self.wb.properties.category or "") == SIDE_TAG

    @property
    def plain(self):
        """Nothing in it but Biruni's own columns."""
        return len(self.wb.sheetnames) == 1 and self.ws.max_column <= len(FIELDS) and len(self.cols) == len(FIELDS)

    def rows(self):
        """[(row number, entry)]"""
        out = []
        for n, cells in enumerate(self.ws.iter_rows(min_row=self.head + 1), start=self.head + 1):
            got = {f: cells[col - 1] for f, col in self.cols.items() if col <= len(cells)}
            code, jid = (str(got[f].value if f in got and got[f].value is not None else "").strip()
                         for f in ("code", "job_id"))
            if not code and not jid:
                continue
            entry = {f: "" for f in FIELDS}
            for f, c in got.items():
                entry[f] = c.value if f == "percent" else str(c.value if c.value is not None else "").strip()
            link = got["folder"].hyperlink if "folder" in got else None
            if link is not None and link.target:
                entry["folder"] = str(link.target)
            entry["code"], entry["job_id"], entry["has_id"] = code or jid, jid or code, bool(jid)
            out.append((n, entry))
        return out

    def put(self, entries):
        """Each entry into its job's row (found by the job id; by the number only when the row has no id), or below."""
        from openpyxl.styles import Font
        from openpyxl.utils import get_column_letter, range_boundaries

        from .archive_xlsx import set_safe_cell

        old = self.rows()
        by_id, by_code = {}, {}
        for n, e in old:
            if e["has_id"]:
                by_id.setdefault(e["job_id"], n)
            else:
                by_code.setdefault(e["code"], n)
        last = self.ws.max_row
        while last > self.head and all(c.value in (None, "") for c in self.ws[last]):
            last -= 1
        first_new = last + 1
        for entry in entries:
            n = by_id.get(entry["job_id"]) or by_code.pop(entry["code"], None)
            new = n is None
            if new:
                last += 1
                n = last
            by_id[entry["job_id"]] = n
            for f, col in self.cols.items():
                cell = self.ws.cell(row=n, column=col)
                v = entry.get(f)
                set_safe_cell(cell, v if v is not None else "")
                if f == "folder":
                    cell.hyperlink = v.replace("\\", "/") if v else None
                    if new and v:
                        cell.font = Font(color="0563C1", underline="single")
        if last >= first_new:            # the user's filter, or a table of Excel's, goes on to the new rows
            for holder in [self.ws.auto_filter, *self.ws.tables.values()]:
                if not holder.ref:
                    continue
                c1, r1, c2, r2 = range_boundaries(holder.ref)
                if r1 == self.head and r2 <= last and (r2 == first_new - 1 or holder is self.ws.auto_filter):
                    ref = f"{get_column_letter(c1)}{r1}:{get_column_letter(c2)}{last}"
                    holder.ref = ref
                    if getattr(holder, "autoFilter", None) is not None:
                        holder.autoFilter.ref = ref

    def save(self):
        """Whole or not at all; PermissionError when another program holds the file."""
        tmp = f"{self.path}.{os.getpid()}.tmp.xlsx"
        try:
            self.wb.save(tmp)
            if self.state == OK:
                if _stamp(self.path) != self.stamp:
                    raise _Changed
                if self.lossy or _parts_lost(self.path, tmp):
                    _keep_copy(self.path)
            _replace(tmp, self.path)
        finally:
            with contextlib.suppress(OSError):
                os.remove(tmp)


class _Changed(Exception):
    """The index was saved by somebody else between our reading and our writing."""


def _replace(tmp, path):
    for wait in (0.2, 0.5, None):       # a sync client or a virus scanner holds a file for a moment only
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def _kinds(path):
    """How many parts of each kind a workbook has, and how many drawn shapes."""
    out = {}
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            kind = name.rsplit("/", 1)[0]
            if name.startswith("xl/") and kind.count("/") == 1 and not name.endswith(".vml") and kind not in (
                    "xl/_rels", "xl/theme", "xl/printerSettings", "xl/worksheets", "xl/persons"):
                out[kind] = out.get(kind, 0) + 1
            if name.startswith("xl/drawings/drawing"):
                with z.open(name) as f:
                    found = re.findall(rb"<xdr:(?:sp|grpSp|cxnSp)[ >]", f.read(8 << 20))
                    out["shapes"] = out.get("shapes", 0) + len(found)
    return out


def _parts_lost(old, new):
    a, b = _kinds(old), _kinds(new)
    return any(n > b.get(kind, 0) for kind, n in a.items())


def _keep_copy(path):
    stem, ext = os.path.splitext(path)
    n = 1
    while True:
        dst = f"{stem} - نسخة {time.strftime('%Y-%m-%d')}{'' if n == 1 else f' ({n})'}{ext}"
        if not os.path.lexists(dst):
            shutil.copy2(path, dst)
            return dst
        n += 1


def _new_book(path, rtl, side):
    """A new index with its headings and no rows."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    from .archive_xlsx import ACCENT, append_safe_row

    book = _Book.__new__(_Book)
    book.path, book.state, book.lossy = path, MISSING, False
    book.wb = Workbook()
    book.ws = ws = book.wb.active
    book.head, book.cols = 1, {f: i for i, f in enumerate(FIELDS, 1)}
    if side:
        book.wb.properties.category = SIDE_TAG
    ws.title = tr("Archive index")[:31]
    ws.sheet_view.rightToLeft = bool(is_rtl() if rtl is None else rtl)
    append_safe_row(ws, [tr(HEADINGS[f]) for f in FIELDS])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=ACCENT)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"
    for i, w in enumerate(WIDTHS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.auto_filter.ref = f"A1:{get_column_letter(len(FIELDS))}1"
    return book


def _side_paths(index_path):
    folder = os.path.dirname(os.path.abspath(index_path))
    return [os.path.join(folder, SIDE_NAME + ("" if n == 1 else f" {n}") + ".xlsx") for n in range(1, SIDES + 1)]


def _sides(index_path):
    """The side files Biruni made and that can be read."""
    out = []
    for p in _side_paths(index_path):
        if os.path.isfile(p):
            b = _Book(p)
            if b.pending:
                out.append(b)
            else:
                b.close()
    return out


def folder_rows(archive_root):
    """The rows kept in the job folders themselves: what an index is made of when there is none to read."""
    out = []
    try:
        with os.scandir(archive_root) as it:
            names = sorted(e.name for e in it if e.is_dir())
    except OSError:
        return out
    for name in names:
        row = (read_marker(os.path.join(archive_root, name), JOB_MARKER) or {}).get("row")
        if isinstance(row, dict) and isinstance(row.get("job_id"), str) and row["job_id"]:
            entry = {f: row[f] if isinstance(row.get(f), (str, int, float)) else "" for f in FIELDS}
            out.append(dict(entry, folder=name))
    return out


def write_row(index_path, entry, rtl=None):
    """The row of one job into the index. -> {"path": the file that has it ("" when none could be written),
    "state": OK or MISSING (it is in the index), DAMAGED / LAYOUT / LOCKED (the index stayed as it was)}"""
    state = LOCKED
    for _try in range(4):
        book = _Book(index_path)
        state = book.state
        if state not in (OK, MISSING):
            break
        sides = _sides(index_path)
        try:
            if state == MISSING:
                book = _new_book(index_path, rtl, side=False)
                rows = folder_rows(os.path.dirname(os.path.abspath(index_path)))
                here = set()
            else:
                rows, here = [], {e["job_id"] for _n, e in book.rows()}
            for s in sides:              # rows that waited; a side file the user worked in only fills what is missing
                rows += [e for _n, e in s.rows() if s.plain or e["job_id"] not in here]
            try:
                book.put([*rows, entry])
            except (AttributeError, ValueError, TypeError):      # merged cells where the rows should be
                state = LAYOUT
                break
            book.save()
        except _Changed:
            state = LOCKED
            continue
        except OSError:
            state = LOCKED
            break
        finally:
            book.close()
            for s in sides:
                s.close()
        for s in sides:
            if s.plain:                  # every row of it is in the index now
                with contextlib.suppress(OSError):
                    os.remove(s.path)
        return {"path": index_path, "state": state}
    return {"path": _write_beside(index_path, entry, rtl, state), "state": state}


def _write_beside(index_path, entry, rtl, state):
    for p in _side_paths(index_path):
        side = _Book(p)
        try:
            if side.state == MISSING:
                side = _new_book(p, rtl, side=True)
                # an index nobody can read: the second file is a whole one, as far as the job folders can tell
                rows = folder_rows(os.path.dirname(os.path.abspath(p))) if state in (DAMAGED, LAYOUT) else []
                side.put([*rows, entry])
            elif side.pending:
                side.put([entry])
            else:
                continue
            side.save()
            return p
        except (OSError, _Changed, AttributeError, ValueError, TypeError):
            continue
        finally:
            side.close()
    return ""


def read_rows(index_path):
    """(rows, state): every job of the index, the rows waiting beside it, and when the index cannot be read what the
    job folders say about themselves."""
    if not index_path:
        return [], MISSING
    book = _Book(index_path)
    rows = {}
    try:
        for _n, e in (book.rows() if book.state == OK else ()):
            rows.setdefault(e["job_id"], e)
    finally:
        book.close()
    for s in _sides(index_path):
        try:
            newer = s.plain
            for _n, e in s.rows():
                if newer or e["job_id"] not in rows:
                    rows[e["job_id"]] = e
        finally:
            s.close()
    if book.state != OK:
        for e in folder_rows(os.path.dirname(os.path.abspath(index_path))):
            rows.setdefault(e["job_id"], e)
    return [{f: e.get(f) for f in FIELDS} for e in rows.values()], book.state


# ---- whose folder is it ----------------------------------------------------------------------------------------------
def workbook_job_id(source):
    """The job id inside a `<job no>.xlsx` (a path or an open file), "" when it is not one of ours."""
    from openpyxl import load_workbook

    try:
        wb = load_workbook(source, read_only=True)
        try:
            ws = wb.worksheets[0]
            for row in ws.iter_rows(min_row=1, max_row=6, max_col=2, values_only=True):
                if len(row) > 1 and _plain(row[0]) in heading_names("job_id"):
                    return str(row[1] or "").strip()
        finally:
            wb.close()
    except Exception:  # noqa: BLE001 - open, damaged, or a workbook of the user's
        pass
    return ""


def marker_job_id(data):
    """The job id in the bytes of a marker, or ""."""
    try:
        d = json.loads(data)
    except (ValueError, RecursionError):
        return ""
    jid = d.get("job") if isinstance(d, dict) and d.get("biruni_job") == 1 else ""
    return jid if isinstance(jid, str) else ""
