"""Excel workbook writer for job archives (`<job no>.xlsx`) and the global index (`فهرس الأرشيف.xlsx`).

Uses bundled `openpyxl` (same styling pattern as `activity_report.py:99`), with RTL sheets when the UI
language is Arabic/RTL.

Formula-injection guard (SECURITY):
  Every string cell starting with ``=``, ``+``, ``-``, ``@``, tab (``\\t``), carriage return (``\\r``),
  or leading whitespace followed by ``=``/``+``/``-``/``@`` is written with explicit OOXML string
  typing (``cell.data_type = "s"``, which emits ``t="inlineStr"`` with no ``<f>`` formula node),
  Excel's native quote-prefix style flag (``cell.quotePrefix = True`` -> ``quotePrefix="1"`` in
  ``xl/styles.xml``), and the Text number format (``"@"`` / ``numFmtId="49"``). This prevents Excel,
  LibreOffice Calc, and Google Sheets from executing field data as formulas on open or re-edit while
  keeping visible text unchanged (no spurious extra apostrophe) and allowing lossless round-trips in
  ``read_global_index()``. Real numeric values (``int``/``float``, excluding ``bool``) bypass the
  string guard so negative numbers such as ``-5`` or southern/western coordinates remain numeric.
"""
import re
import math
import os

from ..i18n import is_rtl, tr
from . import photo_quality

ACCENT = "0E7C74"
ACCENT_SOFT = "DDF0EE"

_FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r", "\n")
_FORMULA_LEAD_CHARS = ("=", "+", "-", "@")
_BIDI_ISOLATES = ("\u2066", "\u2069")


def strip_bidi_isolate(value):
    """Remove Unicode LRI/PDI isolate markers (U+2066/U+2069) used in PDF RTL rendering."""
    if not isinstance(value, str):
        return value
    if "\u2066" not in value and "\u2069" not in value:
        return value
    return value.replace("\u2066", "").replace("\u2069", "")


def is_formula_trigger(value):
    """Return True if a string cell could be interpreted as a spreadsheet formula."""
    if not isinstance(value, str) or not value:
        return False
    if value[0] in _FORMULA_TRIGGERS:
        return True
    stripped = value.lstrip(" \t\r\n")
    return bool(stripped) and stripped[0] in _FORMULA_LEAD_CHARS


def guard_csv_text(value):
    """Guard plain-text/CSV output by prefixing a single quote when `value` starts with a formula trigger."""
    if is_formula_trigger(value):
        return "'" + value
    return value


_PLAIN_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?")


def guard_csv_cell(value):
    """CSV cell guard: strings are guarded like `guard_csv_text`, except plain numbers such as "-0.12"
    (a spreadsheet reads them as numbers, never as a formula); other types pass through."""
    if not isinstance(value, str) or _PLAIN_NUMBER.fullmatch(value):
        return value
    return guard_csv_text(value)


def set_safe_cell(cell, value):
    """Write `value` into an openpyxl cell without allowing string data to become a formula.

    Numeric values (int/float, not bool) stay numeric (`data_type == "n"`).
    Trigger strings are stored as explicit string cells (`data_type = "s"`) with OOXML
    `quotePrefix = True` and Text number format `"@"`, keeping visible text intact.
    """
    if isinstance(value, str):
        value = strip_bidi_isolate(value)
        if is_formula_trigger(value):
            cell.value = value
            cell.data_type = "s"
            cell.quotePrefix = True
            cell.number_format = "@"
            return cell
    cell.value = value
    return cell


def append_safe_row(ws, values):
    """Append a row to `ws` using `set_safe_cell` on every cell; returns the 1-based row index."""
    row_idx = (ws.max_row + 1) if ws._cells else 1
    for col_idx, val in enumerate(values, start=1):
        set_safe_cell(ws.cell(row=row_idx, column=col_idx), val)
    return row_idx


def _clean_num(val, as_int=False):
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    if as_int:
        return int(round(f))
    return int(f) if f == int(f) else f


def step_k(rec):
    """The fixes behind the position of a photo the phone placed by steps: the office's count (est_k) once the run of
    segments placed it, else the phone's own (ws.k), else None (a record from before either existed)."""
    ws = rec.get("ws") if isinstance(rec.get("ws"), dict) else {}
    for v in (rec.get("est_k"), ws.get("k")):
        if type(v) is int and 0 <= v <= 99:
            return v
    return None


def step_basis(rec):
    """How the position of a step-placed photo is worded, and its radius: ("radius", r) with four fixes or more,
    ("rough", r) with three, ("interp", None) with two or no radius, ("nocal", None) for an older record that has neither
    a count nor a radius (its phone's step length was not calibrated)."""
    r = _clean_num(rec.get("est_r"))
    if r is not None and r < 0:
        r = None
    k = step_k(rec)
    if k is None:
        return ("radius", r) if r is not None else ("nocal", None)
    if r is None or k < 3:
        return ("interp", None)
    return ("radius", r) if k >= 4 else ("rough", r)


# ---- camera direction and picture quality of a photo (optional record fields az_* and pq_*) -----------------------------
# Shared by the Excel sheet, the archive rows and the PDF report. Every value is checked here, whatever wrote the record:
# a number must be a finite real inside its bounds, a word must be one of ours, so a bad value is left out, never shown.

DIR_METHODS = ("camera", "edge", "top")
_DQ_RANGES = {"az_mag": (0, 360), "az_decl": (-180, 180), "az_true": (0, 360), "az_acc": (0, 180), "az_lag": (0, 3600),
              "pq_s": (0, 20)}
DIR_QUALITY_KEYS = ("az_mag", "az_decl", "az_true", "az_method", "az_acc", "az_lag", "pq_r", "pq_s", "pq_kept")


def _bounded(val, lo, hi):
    """A finite real number in [lo, hi] as a float (a flag, a string or NaN is none), or None."""
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return f if math.isfinite(f) and lo <= f <= hi else None


def dir_quality_fields(rec, fallback=None):
    """The direction and quality fields a photo record has (`fallback` fills the missing ones), checked, and only those
    that are set: a photo without them gives {} so nothing changes for it. `pq_kept` is true when the surveyor kept a
    flagged picture (the record's `pq.a` is "k")."""
    out = {}
    for src in (rec, fallback):
        if not isinstance(src, dict):
            continue
        for key in DIR_QUALITY_KEYS:
            if key in out or src.get(key) is None:
                continue
            v = src[key]
            if key in _DQ_RANGES:
                v = _bounded(v, *_DQ_RANGES[key])
            elif key == "az_method":
                v = v if isinstance(v, str) and v in DIR_METHODS else None
            elif key == "pq_r":
                v = v if isinstance(v, str) and 0 < len(v) <= 16 else None
            else:
                v = True if v is True else None
            if v is not None:
                out[key] = v
    pq = rec.get("pq") if isinstance(rec, dict) else None
    if "pq_kept" not in out and isinstance(pq, dict) and pq.get("a") == "k":
        out["pq_kept"] = True
    return out


def direction_of(rec):
    """The checked direction of a photo as {mag, true, decl, acc, method, lag} (None for what is missing or out of
    bounds), or None when the photo has no direction at all. Accepts a log record or an archive row."""
    f = dir_quality_fields(rec)
    if f.get("az_mag") is None and f.get("az_true") is None:
        return None
    lag = f.get("az_lag")
    return {"mag": f.get("az_mag"), "true": f.get("az_true"), "decl": f.get("az_decl"), "acc": f.get("az_acc"),
            "method": f.get("az_method"), "lag": int(round(lag)) if lag is not None else None}


def direction_method_word(method, tr):
    """The words for how the direction was taken ("" for a method that is not known)."""
    if method == "camera":
        return tr("camera axis")
    if method == "edge":
        return tr("upper edge of the picture")
    if method == "top":
        return tr("top of phone")
    return ""


def quality_of(rec, tr):
    """The checked picture quality of a photo as {label, sharp, kept}, or None when it has no verdict the quality module
    can put into words (then nothing about quality is shown, not even the sharpness). The words come from
    photo_quality.label, so there is one table of them."""
    f = dir_quality_fields(rec)
    code = f.get("pq_r")
    word = photo_quality.label(code, tr) if code else ""
    if not word or not isinstance(word, str):
        return None
    sharp = f.get("pq_s")
    return {"label": word, "sharp": round(sharp, 3) if sharp is not None else None, "kept": bool(f.get("pq_kept"))}


def _extract_job_fields(job, model):
    data = (job.get("data") if isinstance(job, dict) and isinstance(job.get("data"), dict) else {}) or {}
    q_by_name = {q["name"]: q["value"] for q in (model.get("job_questions") or ()) if isinstance(q, dict) and q.get("name")}

    def _pick(*names):
        for n in names:
            v = data.get(n)
            if v not in (None, "", []):
                return str(v)
            v2 = q_by_name.get(n)
            if v2 not in (None, "", "—"):
                return strip_bidi_isolate(str(v2))
        return ""

    job_id = str(model.get("job_id") or job.get("id") or "").strip()
    job_no = _pick("job_no", "number", "code") or str(model.get("job_no") or job.get("title") or job_id)
    title = str(job.get("title") or model.get("title") or job_no or job_id).strip()
    client = _pick("client", "owner") or str(model.get("client") or "")
    _legacy_ref_keys = ("deed_no", "deed", "instrument_no")  # old jobs/archives compatibility
    ref_no = _pick("ref_no", *_legacy_ref_keys)
    district = _pick("district", "neighborhood", "area")

    surveyors_list = list(model.get("surveyors") or ())
    if not surveyors_list and isinstance(job, dict) and job.get("to"):
        surveyors_list = [str(job["to"])]
    sep = "، " if is_rtl() else ", "
    surveyors = sep.join(s for s in surveyors_list if s)

    first_dt = str(model.get("first_photo") or "").strip()
    last_dt = str(model.get("last_photo") or "").strip()
    if first_dt and last_dt and first_dt != last_dt:
        dates = f"{first_dt} → {last_dt}"
    else:
        dates = first_dt or last_dt or ""

    percent = int(model.get("percent") or 0)
    raw_st = str(model.get("status") or (job.get("st") if isinstance(job, dict) else "") or "open")
    status_label = tr("Closed") if raw_st == "closed" else tr("In progress")
    return {
        "job_id": job_id,
        "job_no": job_no,
        "title": title,
        "client": client,
        "ref_no": ref_no,
        "district": district,
        "surveyors": surveyors,
        "first_date": first_dt[:10] if first_dt else "",
        "last_date": (last_dt[:10] if last_dt else (first_dt[:10] if first_dt else "")),
        "dates": dates,
        "percent": percent,
        "status": raw_st,
        "status_label": status_label,
    }


def _atomic_save_workbook(wb, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    part = f"{path}.{os.getpid()}.tmp.xlsx"
    wb.save(part)
    os.replace(part, path)


def write_job_xlsx(path, job, model, archived_photos, rtl=None):
    """Write `<job no>.xlsx` with 4 sheets (job data, items, photos, stats) and RTL when language is Arabic."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    if rtl is None:
        rtl = is_rtl()

    wb = Workbook()
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor=ACCENT)
    soft_fill = PatternFill("solid", fgColor=ACCENT_SOFT)
    link_font = Font(color="0563C1", underline="single")
    thin = Side(style="thin", color="DDE2E7")
    box = Border(top=thin, bottom=thin, left=thin, right=thin)

    def make_sheet(title, headers=None, widths=None, first=False):
        ws = wb.active if first else wb.create_sheet()
        ws.title = title[:31]
        ws.sheet_view.rightToLeft = bool(rtl)
        if headers:
            append_safe_row(ws, list(headers))
            for c in ws[1]:
                c.font = head_font
                c.fill = head_fill
                c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.freeze_panes = "A2"
        for i, w in enumerate(widths or (), start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        return ws

    info = _extract_job_fields(job, model)

    # ---- Sheet 1: job data ------------------------------------------------
    ws_job = make_sheet(
        tr("Job data"),
        headers=[tr("Field"), tr("Value")],
        widths=[32, 48],
        first=True,
    )
    known_q_names = {"job_no", "client", "ref_no", "district", "deed_no"}
    kv_rows = [
        (tr("Job ID"), info["job_id"]),
        (tr("Job number"), info["job_no"]),
        (tr("Job title:"), info["title"]),
        (tr("Client / owner"), info["client"] or "—"),
        (tr("Reference no."), info["ref_no"] or "—"),
        (tr("District"), info["district"] or "—"),
        (tr("Field member"), info["surveyors"] or "—"),
        (tr("First photo"), model.get("first_photo") or "—"),
        (tr("Last photo"), model.get("last_photo") or "—"),
        (tr("Dates"), info["dates"] or "—"),
        (tr("Completion"), f"{info['percent']}% ({model.get('done_count', 0)}/{model.get('total_count', 0)})"),
        (tr("Status"), info["status_label"]),
        (tr("Template:"), f"{model.get('template_title') or ''} ({model.get('schema_ref') or ''})"),
        (tr("Template revision"), model.get("template_rev") or "—"),
    ]
    for q in model.get("job_questions") or ():
        if q.get("name") not in known_q_names:
            raw_v = q.get("raw_value")
            if isinstance(raw_v, (int, float)) and not isinstance(raw_v, bool):
                val = raw_v
            elif raw_v not in (None, "", []):
                val = strip_bidi_isolate(str(q.get("value") or ""))
            else:
                val = "—"
            kv_rows.append((q.get("label") or q.get("name"), val))

    for idx, (k, v) in enumerate(kv_rows, start=2):
        c1 = set_safe_cell(ws_job.cell(row=idx, column=1), k)
        c2 = set_safe_cell(ws_job.cell(row=idx, column=2), v)
        c1.font = Font(bold=True)
        c1.border = box
        c2.border = box
        if idx % 2 == 0:
            c1.fill = soft_fill
            c2.fill = soft_fill

    # ---- Sheet 2: items ---------------------------------------------------
    # Collect all distinct question columns in schema order across items
    items = model.get("items") or []
    q_cols = []
    q_units = {}
    seen_q = set()
    schema = model.get("schema") or {}

    def _collect_schema_q(nodes):
        for n in nodes or ():
            for q in n.get("q") or ():
                qn = q["name"]
                if qn not in seen_q:
                    seen_q.add(qn)
                    q_cols.append((qn, q.get("label") or qn))
                    if q.get("unit") and q.get("type") in ("number", "integer"):
                        q_units[qn] = str(q["unit"])  # the unit goes into the column header; cells stay numbers
            if n.get("nodes"):
                _collect_schema_q(n["nodes"])

    _collect_schema_q(schema.get("nodes") or ())
    for it in items:
        for lbl, _val in it.get("answers") or ():
            if not any(lbl == qlbl or lbl == qn for qn, qlbl in q_cols):
                q_cols.append((lbl, lbl))

    item_headers = [
        tr("Path"),
        tr("Required"),
        tr("State"),
        tr("Photos"),
        tr("Note"),
    ] + [f"{qlbl} ({q_units[qn]})" if qn in q_units else qlbl for qn, qlbl in q_cols]
    item_widths = [42, 14, 30, 12, 28] + [20] * len(q_cols)
    ws_items = make_sheet(tr("Items"), headers=item_headers, widths=item_widths)

    for it in items:
        req_txt = tr("Yes") if it.get("req", True) else tr("No")
        if it.get("skipped"):
            reason = it.get("skip") or it.get("own_skip") or ""
            st_txt = f"{tr('Skipped')}: {reason}" if reason else tr("Skipped")
        elif it.get("own_done") or it.get("done"):
            st_txt = tr("Done")
        else:
            st_txt = tr("Missing")

        ans_by_label = dict(it.get("answers") or ())
        ans_dict = it.get("answers_dict") or {}
        q_values = []
        for qn, qlbl in q_cols:
            if qn in ans_dict and ans_dict[qn] not in (None, "", []):
                val = ans_dict[qn]
                if val is True:
                    q_values.append(tr("Yes"))
                elif val is False:
                    q_values.append(tr("No"))
                elif isinstance(val, (int, float)):
                    q_values.append(val)
                elif isinstance(val, (list, tuple)):
                    q_values.append(", ".join(str(x) for x in val if x not in (None, "")))
                else:
                    q_values.append(str(val))
            elif qlbl in ans_by_label:
                q_values.append(strip_bidi_isolate(ans_by_label[qlbl]))
            else:
                q_values.append("")

        row = [
            it.get("path_label") or it.get("label") or "",
            req_txt,
            st_txt,
            int(it.get("photo_count") or 0),
            it.get("note") or "",
        ] + q_values
        append_safe_row(ws_items, row)

    if items:
        ws_items.auto_filter.ref = f"A1:{get_column_letter(len(item_headers))}{len(items) + 1}"

    # ---- Sheet 3: photos --------------------------------------------------
    photo_headers = [
        tr("Archive file"),
        tr("Path"),
        tr("Latitude"),
        tr("Longitude"),
        tr("Accuracy (m)"),
        tr("Time"),
        tr("Note"),
        tr("Answers"),
        tr("Original SHA-256"),
        tr("Averaged readings"),
        tr("Spread (m)"),
        tr("Best accuracy (m)"),
        tr("Averaging duration (s)"),
    ]
    photo_widths = [34, 38, 15, 15, 14, 22, 28, 32, 66, 18, 14, 18, 22]
    # two columns, last, only when a photo was placed by steps: an archive without such photos is as it always was
    with_steps = any((ph.get("pos_src") or "") == "steps" for ph in archived_photos or ())
    if with_steps:
        photo_headers += [tr("Position source"), tr("Estimated error radius (m)")]
        photo_widths += [24, 24]
    # camera direction, then picture quality: columns after those above, each block only when some photo has its values
    with_dir = any(direction_of(ph) for ph in archived_photos or ())
    if with_dir:
        photo_headers += [tr("True direction (°)"), tr("Direction method"), tr("Direction accuracy (°)"),
                          tr("Declination (°)"), tr("Magnetic direction (°)"), tr("Direction read before the picture (s)")]
        photo_widths += [18, 26, 20, 16, 20, 30]
    with_quality = any(quality_of(ph, tr) for ph in archived_photos or ())
    if with_quality:
        photo_headers += [tr("Quality"), tr("Sharpness")]
        photo_widths += [30, 14]
    ws_photos = make_sheet(tr("Photos"), headers=photo_headers, widths=photo_widths)

    for r_idx, ph in enumerate(archived_photos or (), start=2):
        rel_link = (ph.get("archive_rel_path") or ph.get("archive_name") or "").replace("\\", "/")
        avg_n = _clean_num(ph.get("avg_n"), as_int=True)
        if avg_n is not None and avg_n <= 0:
            avg_n = None
        avg_sd = _clean_num(ph.get("avg_sd"))
        avg_best = _clean_num(ph.get("avg_best"))
        avg_dur = _clean_num(ph.get("avg_dur"))
        row = [
            ph.get("archive_name") or "",
            ph.get("path_label") or "",
            ph.get("lat") if ph.get("lat") is not None else "",
            ph.get("lon") if ph.get("lon") is not None else "",
            ph.get("acc") if ph.get("acc") is not None else "",
            ph.get("time") or "",
            ph.get("note") or "",
            strip_bidi_isolate(ph.get("answers") or ""),
            ph.get("orig_sha") or ph.get("sha") or "",
            avg_n,
            avg_sd,
            avg_best,
            avg_dur,
        ]
        if with_steps:
            step = (ph.get("pos_src") or "") == "steps"
            kind, est_r = step_basis(ph) if step else ("", None)
            word = {"rough": tr("Steps (rough estimate)"), "interp": tr("Steps (interpolated)")}.get(kind, tr("Steps (estimated)"))
            row += [word if step else "",
                    est_r if est_r is not None else (tr("not calibrated") if kind == "nocal" else "")]
        if with_dir:
            d = direction_of(ph)
            if d is None:
                row += ["", "", None, None, None, None]
            else:
                # true direction first; a photo with no declination worked out has only the magnetic one
                row += [round(d["true"], 1) % 360 if d["true"] is not None else None,
                        direction_method_word(d["method"], tr),
                        round(d["acc"], 1) if d["acc"] is not None else None,
                        round(d["decl"], 2) if d["decl"] is not None else None,
                        round(d["mag"], 1) % 360 if d["mag"] is not None else None,
                        d["lag"]]
        if with_quality:
            q = quality_of(ph, tr)
            if q is None:
                row += ["", None]
            else:
                row += [f"{q['label']} ({tr('kept by the surveyor')})" if q["kept"] else q["label"], q["sharp"]]
        append_safe_row(ws_photos, row)
        cell = ws_photos.cell(row=r_idx, column=1)
        if rel_link:
            cell.hyperlink = rel_link
            cell.font = link_font

    if archived_photos:
        ws_photos.auto_filter.ref = f"A1:{get_column_letter(len(photo_headers))}{len(archived_photos) + 1}"

    # ---- Sheet 4: stats ---------------------------------------------------
    ws_stats = make_sheet(
        tr("Statistics"),
        headers=[tr("Category"), tr("Item"), tr("Value"), tr("Details")],
        widths=[28, 38, 22, 42],
    )
    st = model.get("stats") or {}

    for r in st.get("repeat_rows") or ():
        append_safe_row(ws_stats, [tr("Instances per repeating item"), r["label"], r["count"], r["id"]])

    for r in st.get("choice_rows") or ():
        append_safe_row(ws_stats, [tr("Choice and yes/no tallies"), r["label"], r["summary"], r["key"]])

    for r in st.get("number_rows") or ():
        append_safe_row(ws_stats, [
            tr("Sums and averages"),
            r["label"],
            r["sum"],
            f"{tr('Count')}: {r['count']} · {tr('Average')}: {r['avg']}",
        ])

    for r in st.get("section_photo_rows") or ():
        append_safe_row(ws_stats, [tr("Photos per section"), r["label"], r["count"], ""])
    if st.get("extra_photos"):
        append_safe_row(ws_stats, [tr("Photos per section"), tr("Extra photo for this job"), st["extra_photos"], "*"])
    append_safe_row(ws_stats, [tr("Photos per section"), tr("Total"), st.get("total_photos", 0), ""])

    for r in st.get("missing_and_skipped") or ():
        append_safe_row(ws_stats, [
            tr("Missing and skipped items"),
            r.get("path_label") or "",
            r.get("status_label") or r.get("status") or "",
            r.get("reason") or "",
        ])

    for r in st.get("hidden_answer_rows") or ():
        append_safe_row(ws_stats, [
            tr("Answers to questions hidden by a condition"),
            r.get("path_label") or "",
            strip_bidi_isolate(r.get("value") or ""),
            r.get("label") or "",
        ])

    _atomic_save_workbook(wb, path)
    return path


def read_global_index(index_path):
    """Read existing rows from `فهرس الأرشيف.xlsx` if present."""
    if not index_path or not os.path.isfile(index_path):
        return []
    from openpyxl import load_workbook

    try:
        wb = load_workbook(index_path, data_only=False)
    except Exception:  # noqa: BLE001
        return []
    ws = wb.active
    rows = []
    for row_idx in range(2, ws.max_row + 1):
        code = ws.cell(row=row_idx, column=1).value
        if code in (None, ""):
            continue
        link_cell = ws.cell(row=row_idx, column=10)
        folder_link = ""
        if link_cell.hyperlink and link_cell.hyperlink.target:
            folder_link = str(link_cell.hyperlink.target)
        elif link_cell.value:
            folder_link = str(link_cell.value)
        job_id_val = ws.cell(row=row_idx, column=11).value
        rows.append({
            "code": str(code).strip(),
            "title": str(ws.cell(row=row_idx, column=2).value or "").strip(),
            "client": str(ws.cell(row=row_idx, column=3).value or "").strip(),
            "ref_no": str(ws.cell(row=row_idx, column=4).value or "").strip(),
            "district": str(ws.cell(row=row_idx, column=5).value or "").strip(),
            "dates": str(ws.cell(row=row_idx, column=6).value or "").strip(),
            "surveyors": str(ws.cell(row=row_idx, column=7).value or "").strip(),
            "percent": ws.cell(row=row_idx, column=8).value,
            "status": str(ws.cell(row=row_idx, column=9).value or "").strip(),
            "folder": folder_link,
            "job_id": str(job_id_val or code).strip(),
        })
    wb.close()
    return rows


def update_global_index(index_path, job, model, job_dir, rtl=None):
    """Atomically rewrite `فهرس الأرشيف.xlsx` at the archive root with one row per job."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    if rtl is None:
        rtl = is_rtl()

    info = _extract_job_fields(job, model)
    archive_root = os.path.dirname(os.path.abspath(index_path))
    try:
        rel_folder = os.path.relpath(os.path.abspath(job_dir), archive_root)
    except ValueError:
        rel_folder = os.path.abspath(job_dir)

    new_entry = {
        "code": info["job_no"] or info["job_id"],
        "title": info["title"],
        "client": info["client"],
        "ref_no": info["ref_no"],
        "district": info["district"],
        "dates": info["dates"],
        "surveyors": info["surveyors"],
        "percent": f"{info['percent']}%",
        "status": info["status_label"],
        "folder": rel_folder,
        "job_id": info["job_id"],
    }

    existing = read_global_index(index_path)
    merged_rows = []
    replaced = False
    for r in existing:
        same_job = (
            (r.get("job_id") and info["job_id"] and r["job_id"] == info["job_id"])
            or (r.get("code") == new_entry["code"])
        )
        if same_job:
            if not replaced:
                merged_rows.append(new_entry)
                replaced = True
        else:
            merged_rows.append(r)
    if not replaced:
        merged_rows.append(new_entry)

    wb = Workbook()
    ws = wb.active
    ws.title = tr("Archive index")[:31]
    ws.sheet_view.rightToLeft = bool(rtl)

    headers = [
        tr("Job number"),
        tr("Job title:"),
        tr("Client / owner"),
        tr("Reference no."),
        tr("District"),
        tr("Dates"),
        tr("Field member"),
        tr("Completion"),
        tr("Status"),
        tr("Folder"),
        tr("Job ID"),
    ]
    widths = [18, 30, 26, 18, 22, 28, 24, 14, 16, 36, 16]
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor=ACCENT)
    link_font = Font(color="0563C1", underline="single")

    append_safe_row(ws, headers)
    for c in ws[1]:
        c.font = head_font
        c.fill = head_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"

    for row_idx, r in enumerate(merged_rows, start=2):
        folder_val = r.get("folder") or ""
        append_safe_row(ws, [
            r.get("code") or "",
            r.get("title") or "",
            r.get("client") or "",
            r.get("ref_no") or r.get("deed_no") or "",
            r.get("district") or "",
            r.get("dates") or "",
            r.get("surveyors") or "",
            r.get("percent") if r.get("percent") is not None else "",
            r.get("status") or "",
            folder_val,
            r.get("job_id") or r.get("code") or "",
        ])
        fcell = ws.cell(row=row_idx, column=10)
        if folder_val:
            fcell.hyperlink = folder_val.replace("\\", "/")
            fcell.font = link_font

    if merged_rows:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(merged_rows) + 1}"
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    _atomic_save_workbook(wb, index_path)
    return new_entry
