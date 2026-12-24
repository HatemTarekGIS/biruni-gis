"""Sealed A4 PDF report with statistics for a capture job (Phase E).

Built on the existing Arabic PDF engine in `survey/report_pdf.py` (QPdfWriter + QPainter,
`font_family()`, `_Pen`, `_table`, RTL through `QTextOption`) and sealed with
`seal.core.seal_file(path, certificate=True)`.
"""
import datetime as dt
import functools
import math
import os
import unicodedata

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsMapRendererCustomPainterJob,
                       QgsMapSettings, QgsPointXY, QgsProject, QgsRectangle)
from qgis.PyQt.QtCore import QMarginsF, QPointF, QRectF, QSize, Qt
from qgis.PyQt.QtGui import (QColor, QFont, QImage, QImageReader, QPageSize, QPainter, QPdfWriter, QPen,
                             QPolygonF, QTextLayout, QTextOption)

from .. import i18n
from ..i18n import tr
from ..safe_write import safe_output
from ..seal.core import office as seal_office, seal_file
from ..survey.report_pdf import A4_H, A4_W, ACCENT, GRID, INK, LIGHT, MARGIN, _Pen, font_family
from . import brand as _brand
from .archive_xlsx import dir_quality_fields, direction_method_word, direction_of, quality_of, step_basis, step_k
from .capture import clean_cap, clean_schema, missing, progress_counts, schema_key, stats, tree

LRI = "\u2066"
PDI = "\u2069"
MAX_IMAGE_LONG_SIDE = 1000
PHOTOS_PER_ROW = 2
PHOTOS_PER_COL = 3
PHOTOS_PER_PAGE = PHOTOS_PER_ROW * PHOTOS_PER_COL

MUTED = QColor("#5b6670")
WARN_BG = QColor("#fff7e6")
WARN_INK = QColor("#9a5b00")
MISS_BG = QColor("#fdecec")
MISS_INK = QColor("#b42318")
OK_INK = QColor("#0f7b55")


def _is_builtin(schema):
    """Shipped templates show only their name; office templates keep id@rev for audit."""
    try:
        from .capture_templates import is_builtin_template
        return bool(schema) and is_builtin_template(schema)
    except Exception:  # noqa: BLE001
        return False


def _lri(text):
    """Wrap LTR text (coordinates, ISO dates, IDs) in Unicode LRI/PDI isolation so digits are never reversed in RTL."""
    return f"{LRI}{text}{PDI}"


def _parse_iso_dt(val):
    if not val:
        return None
    if isinstance(val, (int, float)):
        ts = float(val) / 1000.0 if val > 1e11 else float(val)
        return dt.datetime.fromtimestamp(ts, dt.timezone.utc).astimezone()
    s = str(val).strip()
    if not s:
        return None
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d.astimezone() if d.tzinfo else d
    except ValueError:
        return None


def _format_local_time(val):
    d = _parse_iso_dt(val)
    if d is not None:
        return d.strftime("%Y-%m-%d %H:%M:%S")
    return str(val or "").replace("T", " ")[:19]


def _format_coords(lat, lon, acc=None):
    if lat is None or lon is None:
        return ""
    try:
        c_txt = f"{float(lat):.6f}, {float(lon):.6f}"
    except (TypeError, ValueError):
        return ""
    if acc is not None:
        try:
            c_txt += f" (±{float(acc):.1f} m)"
        except (TypeError, ValueError):
            pass
    return _lri(c_txt)


def _format_answer_value(val, q_type=None, unit=""):
    unit = str(unit or "").strip()
    if unit and q_type in ("number", "integer") and val not in (None, "", []) and not isinstance(val, (bool, list, tuple)):
        return f"{_format_answer_value(val, q_type)} {unit}"
    if val is True:
        return tr("Yes")
    if val is False:
        return tr("No")
    if isinstance(val, (list, tuple)):
        return ", ".join(str(x) for x in val if x not in (None, ""))
    if isinstance(val, float) and val == int(val):
        return str(int(val))
    s = str(val)
    if q_type == "barcode" and s:
        return _lri(s)
    return s


def _format_item_answers(q_defs, answers):
    if not answers:
        return []
    out = []
    seen = set()
    for q in q_defs or ():
        qname = q["name"]
        if qname in answers and answers[qname] not in (None, "", []):
            seen.add(qname)
            out.append((q["label"], _format_answer_value(answers[qname], q.get("type"), q.get("unit"))))
    for qname, val in answers.items():
        if qname not in seen and val not in (None, "", []):
            out.append((qname, _format_answer_value(val)))
    return out


def _avg_num(val, lo=None):
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f) or (lo is not None and f < lo):
        return None
    return f


def _extract_avg(rec):
    """Extract optional GPS averaging metadata from a photo record, or None when not averaged."""
    if not isinstance(rec, dict):
        return None
    raw_n = _avg_num(rec.get("avg_n"), 0)
    avg_n = int(round(raw_n)) if raw_n is not None else None
    avg_sd = _avg_num(rec.get("avg_sd"), 0)
    avg_best = _avg_num(rec.get("avg_best"), 0)
    avg_dur = _avg_num(rec.get("avg_dur"), 0)
    raw_raw = _avg_num(rec.get("avg_raw"), 0)
    avg_raw = int(round(raw_raw)) if raw_raw is not None else None
    avg_m = rec.get("avg_m") if rec.get("avg_m") in ("m", "a", "r") else None
    raw_ok = rec.get("avg_ok")
    avg_ok = raw_ok if isinstance(raw_ok, bool) else None

    has_avg = (
        (avg_n is not None and avg_n > 0)
        or (avg_sd is not None)
        or (avg_best is not None)
        or (avg_dur is not None)
        or (avg_m is not None)
    )
    if not has_avg:
        return None
    return {
        "avg_n": avg_n,
        "avg_sd": avg_sd,
        "avg_best": avg_best,
        "avg_dur": avg_dur,
        "avg_raw": avg_raw,
        "avg_m": avg_m,
        "avg_ok": True if avg_ok is None else avg_ok,
    }


def _format_dur_s(val):
    if val is None:
        return "—"
    return str(int(val)) if val == int(val) else f"{val:.1f}"


def _format_avg_caption(avg):
    """Short caption line for averaged positions; spread is repeatability, never accuracy."""
    if not avg:
        return ""
    n_txt = str(avg["avg_n"]) if avg.get("avg_n") is not None else "—"
    s_txt = f"{avg['avg_sd']:.1f}" if avg.get("avg_sd") is not None else "—"
    b_txt = f"{avg['avg_best']:.1f}" if avg.get("avg_best") is not None else "—"
    t_txt = _format_dur_s(avg.get("avg_dur"))
    line = tr("Averaged: {n} readings, spread ±{s} m, best ±{b} m, {t} s").format(
        n=n_txt, s=s_txt, b=b_txt, t=t_txt,
    )
    if avg.get("avg_ok") is False:
        line = f"{line} {tr('(not completed)')}"
    return line


def _format_step_caption(rec):
    """The caption of a photo the phone placed by steps under a poor sky: an estimate, with the radius only when the
    phone gave one (its step length is calibrated), never a made-up figure. Empty for every other photo."""
    if not isinstance(rec, dict) or rec.get("pos_src") != "steps":
        return ""
    # three wordings by the fixes behind the position: four or more give the radius, three say it is a rough estimate,
    # two (or no radius) say it lies between two fixes; an older record with no count keeps the calibration wording
    kind, r = step_basis(rec)
    if kind == "nocal":
        return tr("Position estimated from steps (radius not calibrated)")
    if kind == "interp":
        return tr("Position interpolated between two fixes")
    text = (tr("Position estimated from steps, rough estimate from three fixes, radius about {r} m") if kind == "rough"
            else tr("Position estimated from steps, radius about {r} m"))
    return text.format(r=f"{r:.0f}" if r >= 10 else f"{r:.1f}")


def _format_dir_caption(rec, tr):
    """The caption of the camera direction of a photo. The phone reads the direction when the shutter button is pressed,
    not at the exposure, and the caption says so (and how long before, when the phone knew). With no declination worked
    out the direction is called magnetic, never true. The degree and plus-minus signs stay in one isolated run with their
    number so right-to-left text cannot split them. Empty for a photo without a direction."""
    d = direction_of(rec)
    if d is None:
        return ""
    method = direction_method_word(d["method"], tr)
    if not method:
        return ""
    true = d["true"] is not None
    value = d["true"] if true else d["mag"]
    acc = d["acc"]
    acc_txt = (f"{acc:.0f}" if acc >= 1 else f"{acc:.1f}") if acc is not None else "—"
    text = (tr("Direction {d} true ({a}), {method}, read when the shutter button was pressed") if true
            else tr("Direction {d} magnetic ({a}), {method}, read when the shutter button was pressed"))
    line = text.format(d=_lri(f"{int(round(value)) % 360}°"), a=_lri(f"±{acc_txt}°"), method=method)
    if d["lag"]:
        line = f"{line} ({tr('{s} s before the picture').format(s=_lri(d['lag']))})"
    return line


def _format_quality_caption(rec, tr):
    """The caption of the picture-quality verdict taken on the phone when the picture was made; the words come from
    photo_quality.label. Empty for a photo without a verdict."""
    q = quality_of(rec, tr)
    if q is None:
        return ""
    line = tr("Quality at capture: {q}").format(q=q["label"])
    if q["kept"]:
        line = f"{line} ({tr('kept by the surveyor')})"
    return line


def _caption_h(text):
    """Height in mm of a 6.4 pt caption in a photo cell: one line, two, or three when it is long."""
    return 4.2 if len(text) <= 56 else (6.0 if len(text) <= 112 else 8.0)


def _avg_mode_label(mode_code):
    if mode_code == "m":
        return tr("Chosen by the field member")
    if mode_code == "a":
        return tr("Automatic (phone still)")
    if mode_code == "r":
        return tr("Required before the photo")
    return "—"


def _resolve_photo_path(rec, folder=""):
    p = rec.get("photo") or ""
    if p and os.path.isabs(p):
        return p
    if p and folder:
        cand = os.path.join(folder, p)
        if os.path.exists(cand):
            return cand
    if p:
        return p
    rid = rec.get("id") or ""
    if folder and rid:
        for ext in ("jpg", "jpeg", "png", "webp", "heic", "heif"):
            cand = os.path.join(folder, f"{rid}.{ext}")
            if os.path.exists(cand):
                return cand
    return ""


def decode_report_image(path, max_long_side=MAX_IMAGE_LONG_SIDE):
    """Decode one image from disk with QImageReader, EXIF auto-transform, and scaled to max_long_side.
    Returns (QImage, error_string); QImage is None when missing or undecodable (e.g. HEIC)."""
    if not path or not os.path.isfile(path):
        return None, "missing"
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    sz = reader.size()
    if sz.isValid() and sz.width() > 0 and sz.height() > 0:
        long_side = max(sz.width(), sz.height())
        if long_side > max_long_side:
            scale = max_long_side / float(long_side)
            reader.setScaledSize(QSize(max(1, int(round(sz.width() * scale))),
                                       max(1, int(round(sz.height() * scale)))))
    img = reader.read()
    if img.isNull():
        return None, reader.errorString() or "undecodable"
    if max(img.width(), img.height()) > max_long_side:
        img = img.scaled(max_long_side, max_long_side,
                         Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    return img, ""


def _load_brand_info(brand_folder=None):
    bdoc = _brand.load(brand_folder)
    if not _brand.has_brand(bdoc):
        return None
    ac = bdoc.get("ac") or ""
    print_ac = _brand.derive(ac)["print"] if ac else ""
    logo_png = _brand.load_logo_src(brand_folder) if bdoc.get("lg") else None
    return {
        "name": bdoc.get("n") or "",
        "welcome": bdoc.get("w") or "",
        "accent": ac,
        "print": print_ac,
        "logo_png": logo_png,
    }


def _model_accent(model):
    b = model.get("brand") if isinstance(model, dict) else None
    if isinstance(b, dict):
        pr = b.get("print") or ""
        if pr:
            return QColor(pr)
        ac = b.get("accent") or b.get("ac") or ""
        if ac:
            try:
                return QColor(_brand.derive(ac)["print"])
            except Exception:  # noqa: BLE001
                pass
    return ACCENT


def _brand_name(model):
    b = model.get("brand") if isinstance(model, dict) else None
    if isinstance(b, dict):
        return str(b.get("name") or b.get("n") or "").strip()
    return ""


def _brand_welcome(model):
    b = model.get("brand") if isinstance(model, dict) else None
    if isinstance(b, dict):
        return str(b.get("welcome") or b.get("w") or "").strip()
    return ""


def _brand_logo_image(model):
    b = model.get("brand") if isinstance(model, dict) else None
    raw = (b.get("logo_png") or b.get("logo")) if isinstance(b, dict) else None
    if not raw:
        return None
    img = QImage()
    if img.loadFromData(bytes(raw), "PNG") and not img.isNull():
        return img
    return None


def _draw_logo_in_box(painter, pen, img, x, y, w, h):
    target = pen.r(x, y, w, h)
    scaled = img.scaled(max(1, int(round(target.width()))), max(1, int(round(target.height()))),
                        Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    ox = target.x() + (target.width() - scaled.width()) / 2.0
    oy = target.y() + (target.height() - scaled.height()) / 2.0
    painter.drawImage(QPointF(ox, oy), scaled)


def report_model(job, merged_state, records=(), folder="", brand_folder=None):
    """Build pure-data model for a capture job report: ordered sections/items, captions, stats, missing items."""
    job = job if isinstance(job, dict) else {}
    raw_schema = job.get("schema")
    if isinstance(raw_schema, dict):
        schema = clean_schema(raw_schema) if raw_schema.get("biruni_capture") != 1 else raw_schema
    else:
        from .capture_jobs import resolve_job_schema

        schema, _ = resolve_job_schema(None, job.get("id") or (merged_state or {}).get("job") or "JUNKNOWN",
                                       merged_state, records)

    job_id = str(job.get("id") or (merged_state or {}).get("job") or "").strip()
    st_in = dict(merged_state) if isinstance(merged_state, dict) else {}
    if job_id and not st_in.get("job"):
        st_in["job"] = job_id

    t = tree(schema, st_in, records)
    st_info = stats(t)
    pc = progress_counts(t)
    miss_list = missing(t)

    # Map node definitions and questions for human-readable statistics
    node_map = {}

    def _collect_nodes(nodes):
        for n in nodes or ():
            node_map[n["id"]] = n
            if n.get("nodes"):
                _collect_nodes(n["nodes"])

    _collect_nodes(schema.get("nodes") or ())

    # Job questions (job_no, client, ref_no, district, etc.)
    job_data = job.get("data") if isinstance(job.get("data"), dict) else {}
    job_questions = []
    job_no = ""
    client = ""
    for q in schema.get("job") or ():
        qname = q["name"]
        val = job_data.get(qname)
        sval = _format_answer_value(val, q.get("type")) if val not in (None, "", []) else "—"
        if qname == "job_no" and val not in (None, ""):
            job_no = str(val)
        elif qname == "client" and val not in (None, ""):
            client = str(val)
        job_questions.append({
            "name": qname,
            "label": q["label"],
            "type": q["type"],
            "value": sval,
            "raw_value": val,
        })
    if not job_no:
        job_no = str(job_data.get("job_no") or job.get("title") or job_id)
    if not client and job_data.get("client"):
        client = str(job_data["client"])

    # Walk tree in exact tree order to collect sections, items, photos, and numeric question counts for averages
    sections = []
    ordered_items = []
    ordered_photos = []
    num_values = {}
    surveyors = []
    seen_surveyors = set()
    photo_dts = []
    points = []

    removed_photos = t.get("removed_photos") or {}      # photo id -> the path of the item that was removed

    def _add_surveyor(name):
        nm = str(name or "").strip()
        if nm and nm != tr("Unknown") and nm not in seen_surveyors:
            seen_surveyors.add(nm)
            surveyors.append(nm)

    if job.get("to"):
        _add_surveyor(job.get("to"))
    if isinstance(merged_state, dict) and merged_state.get("by"):
        _add_surveyor(merged_state.get("by"))

    def _make_photo_entry(rec, item_node, section_label, is_extra=False):
        pid = rec.get("id") or ""
        path_lbl = (tr("Extra photo for this job") if is_extra
                    else (item_node.get("path_label") or (rec.get("cap") or {}).get("pl") or ""))
        gone = is_extra and pid in removed_photos
        if gone:
            path_lbl = tr("Removed item: {path}").format(path=removed_photos[pid])
        taken_raw = rec.get("taken") or rec.get("t") or ""
        dt_obj = _parse_iso_dt(taken_raw)
        if dt_obj is not None:
            photo_dts.append(dt_obj)
        local_time = _format_local_time(taken_raw)
        lat = rec.get("lat")
        lon = rec.get("lon")
        acc = rec.get("acc")
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            points.append({"id": pid, "lon": float(lon), "lat": float(lat), "acc": acc,
                           "path_label": path_lbl, "extra": is_extra})
        coords_txt = _format_coords(lat, lon, acc)
        who = rec.get("surveyor") or rec.get("by") or ""
        _add_surveyor(who)

        item_note = "" if is_extra else (item_node.get("note") or "")
        rec_note = rec.get("note") or ""
        if item_note and rec_note and item_note != rec_note:
            note_txt = f"{item_note} — {rec_note}"
        else:
            note_txt = item_note or rec_note

        ans_pairs = [] if is_extra else _format_item_answers(item_node.get("q") or (), item_node.get("answers") or {})
        ans_txt = " · ".join(f"{lbl}: {val}" for lbl, val in ans_pairs)
        is_preview = bool(rec.get("preview"))
        img_path = _resolve_photo_path(rec, folder)
        avg = _extract_avg(rec)
        avg_caption = _format_avg_caption(avg)
        step_caption = _format_step_caption(rec)
        dir_caption = _format_dir_caption(rec, tr)
        quality_caption = _format_quality_caption(rec, tr)

        caption_lines = [path_lbl]
        if is_preview:
            caption_lines[0] = f"{path_lbl} [{tr('Preview')}]"
        meta_parts = [x for x in ( _lri(local_time) if local_time else "", coords_txt) if x]
        if meta_parts:
            caption_lines.append(" · ".join(meta_parts))
        if avg_caption:
            caption_lines.append(avg_caption)
        if step_caption:
            caption_lines.append(step_caption)
        if ans_txt:
            caption_lines.append(ans_txt)
        if note_txt:
            caption_lines.append(f"{tr('Note')}: {note_txt}")
        if dir_caption:
            caption_lines.append(dir_caption)
        if quality_caption:
            caption_lines.append(quality_caption)

        entry = {
            "id": pid,
            "k": "*" if is_extra else (item_node.get("k") or ""),
            "section": section_label,
            "path_label": path_lbl,
            "taken": taken_raw,
            "local_time": local_time,
            "lat": lat,
            "lon": lon,
            "acc": acc,
            "coords_text": coords_txt,
            "avg_n": avg["avg_n"] if avg else None,
            "avg_sd": avg["avg_sd"] if avg else None,
            "avg_best": avg["avg_best"] if avg else None,
            "avg_dur": avg["avg_dur"] if avg else None,
            "avg_raw": avg["avg_raw"] if avg else None,
            "avg_m": avg["avg_m"] if avg else None,
            "avg_ok": avg["avg_ok"] if avg else None,
            "avg_caption": avg_caption,
            "step_caption": step_caption,
            "pos_src": "steps" if step_caption else None,
            "est_r": _avg_num(rec.get("est_r"), 0) if step_caption else None,
            "note": note_txt,
            "answers": ans_pairs,
            "answers_text": ans_txt,
            "preview": is_preview,
            "extra": is_extra,
            "photo_path": img_path,
            "file_name": os.path.basename(img_path) if img_path else (f"{pid}.jpg" if pid else ""),
            "surveyor": who,
            "caption_lines": caption_lines,
            "caption": "\n".join(caption_lines),
        }
        # camera direction and picture quality: keys only for a photo that has them, so any other photo is as it was
        entry.update(dir_quality_fields(rec))
        if rec_note and not is_extra:        # a key only for a photo with its own note
            entry["photo_note"] = rec_note
        if step_caption:     # the count of fixes behind a step photo: a key only for such a photo, any other is as it was
            entry["est_k"] = step_k(rec)
        if dir_caption:
            entry["dir_caption"] = dir_caption
        if quality_caption:
            entry["quality_caption"] = quality_caption
        if gone:
            entry["removed"] = True
        return entry

    hidden_rows = []

    def _walk_slot(item, sec):
        ans_pairs = _format_item_answers(item.get("q") or (), item.get("answers") or {})
        # questions hidden by a condition are left out of the item; an answer given before they were hidden is
        # never dropped silently, it goes to the appendix table (plan 3.2: the office flags, it does not discard)
        hid_pairs = []
        if item.get("hidden_answers"):
            hq = {q["name"]: q for q in (node_map.get(item["id"]) or {}).get("q") or ()}
            for qname, val in item["hidden_answers"].items():
                q = hq.get(qname) or {}
                if val in (None, "", []):
                    continue
                hid_pairs.append((q.get("label") or qname, _format_answer_value(val, q.get("type"), q.get("unit"))))
            hidden_rows.extend({"k": item["k"], "path_label": item["path_label"], "label": lbl, "value": v}
                               for lbl, v in hid_pairs)
        for q in item.get("q") or ():
            qname, qtype = q["name"], q["type"]
            if qtype in ("number", "integer") and qname in (item.get("answers") or {}):
                try:
                    v = float(item["answers"][qname])
                    key = f"{item['id']}.{qname}"
                    num_values.setdefault(key, []).append(v)
                except (TypeError, ValueError):
                    pass

        item_photos = [_make_photo_entry(r, item, sec["label"], is_extra=False) for r in (item.get("records") or ())]
        entry = {
            "kind": item["kind"],
            "id": item["id"],
            "iid": item["iid"],
            "order": item.get("order"),
            "k": item["k"],
            "label": item["label"],
            "path": list(item.get("path") or ()),
            "path_label": item["path_label"],
            "section": sec["label"],
            "req": item["req"],
            "done": item["done"],
            "own_done": item["own_done"],
            "skipped": item["skipped"],
            "skip": item["skip"],
            "own_skip": item["own_skip"],
            "note": item["note"],
            "answers": ans_pairs,
            "hidden_answers": hid_pairs,
            "answers_dict": dict(item.get("answers") or {}),
            "missing_q": list(item.get("missing_q") or ()),
            "photo_count": item["photo_count"],
            "received_count": item["received_count"],
            "pending_count": item["pending_count"],
            "photos_spec": list(item.get("photos") or (0, 0)),
            "photos": item_photos,
        }
        sec["items"].append(entry)
        ordered_items.append(entry)
        sec["photos"].extend(item_photos)
        ordered_photos.extend(item_photos)
        for ch in item.get("children") or ():
            _walk_node(ch, sec)

    def _walk_node(item, sec):
        if item["kind"] == "repeat":
            if item.get("own_skip"):
                ordered_items.append({
                    "kind": "repeat",
                    "id": item["id"],
                    "iid": item["iid"],
                    "order": None,
                    "k": item["k"],
                    "label": item["label"],
                    "path": list(item.get("path") or ()),
                    "path_label": item["path_label"],
                    "section": sec["label"],
                    "req": item["req"],
                    "done": item["done"],
                    "own_done": item["done"],
                    "skipped": item["skipped"],
                    "skip": item["skip"],
                    "own_skip": item["own_skip"],
                    "note": "",
                    "answers": [],
                    "answers_dict": {},
                    "missing_q": [],
                    "photo_count": 0,
                    "received_count": 0,
                    "pending_count": 0,
                    "photos_spec": [0, 0],
                    "photos": [],
                })
            for inst_it in item.get("instances") or ():
                _walk_slot(inst_it, sec)
        else:
            _walk_slot(item, sec)

    for root in t["roots"]:
        sec = {
            "id": root["id"],
            "label": root["label"],
            "items": [],
            "photos": [],
            "photo_count": st_info["section_photos"].get(root["label"], 0),
        }
        _walk_node(root, sec)
        sections.append(sec)

    extra_photos = [
        _make_photo_entry(r, {}, tr("Appendix: Extra photos"), is_extra=True)
        for r in (t.get("extra_records") or ())
    ]

    # what was recorded for items the surveyors removed: kept in the job, shown apart from what the job still has
    removed_rows = []
    for row in t.get("removed") or ():
        base = {"k": row["k"], "path_label": row["path_label"], "photos": len(row["photo_ids"])}
        lines = [(q.get("label") or q["name"], _format_answer_value(v, q.get("type"), q.get("unit")))
                 for q, v in row["answers"]]
        if row["note"]:
            lines.append((tr("Note"), row["note"]))
        removed_rows += [dict(base, label=lbl, value=v) for lbl, v in lines] or [dict(base, label="", value="")]

    # Build rich stats tables
    repeat_rows = []
    for nid, count in st_info["instances"].items():
        n_def = node_map.get(nid) or {}
        repeat_rows.append({
            "id": nid,
            "label": n_def.get("label") or nid,
            "count": count,
        })

    choice_rows = []
    for key, tally in st_info["choices"].items():
        nid, qname = key.split(".", 1) if "." in key else ("", key)
        n_def = node_map.get(nid) or {}
        q_def = next((q for q in (n_def.get("q") or ()) if q["name"] == qname), None) or {}
        q_label = q_def.get("label") or qname
        n_label = n_def.get("label") or nid
        full_label = f"{n_label} — {q_label}" if n_label else q_label
        formatted_buckets = []
        for choice_val, cnt in tally.items():
            disp_val = tr("Yes") if choice_val == "yes" else tr("No") if choice_val == "no" else choice_val
            formatted_buckets.append((disp_val, cnt))
        summary = " / ".join(f"{v}: {c}" for v, c in formatted_buckets)
        choice_rows.append({
            "key": key,
            "node_id": nid,
            "question": qname,
            "label": full_label,
            "tallies": dict(tally),
            "display_tallies": formatted_buckets,
            "summary": summary,
        })

    number_rows = []
    for key, total_val in st_info["sums"].items():
        nid, qname = key.split(".", 1) if "." in key else ("", key)
        n_def = node_map.get(nid) or {}
        q_def = next((q for q in (n_def.get("q") or ()) if q["name"] == qname), None) or {}
        q_label = q_def.get("label") or qname
        n_label = n_def.get("label") or nid
        full_label = f"{n_label} — {q_label}" if n_label else q_label
        vals = num_values.get(key) or [total_val]
        cnt = len(vals)
        avg_val = (sum(vals) / cnt) if cnt else 0.0
        is_int = q_def.get("type") == "integer"
        number_rows.append({
            "key": key,
            "node_id": nid,
            "question": qname,
            "label": full_label,
            "type": q_def.get("type") or "number",
            "count": cnt,
            "sum": int(total_val) if is_int and total_val == int(total_val) else round(total_val, 2),
            "avg": round(avg_val, 2),
        })

    section_photo_rows = [
        {"label": sec_lbl, "count": cnt}
        for sec_lbl, cnt in st_info["section_photos"].items()
    ]
    total_section_photos = sum(st_info["section_photos"].values())
    total_all_photos = total_section_photos + st_info["extra_photos"]

    position_quality_rows = []
    for ph in list(ordered_photos) + list(extra_photos):
        if not ph.get("avg_caption"):
            continue
        ok = ph.get("avg_ok") is not False
        position_quality_rows.append({
            "photo_id": ph["id"],
            "k": ph["k"],
            "item": ph["path_label"] or ph["id"],
            "mode_code": ph["avg_m"],
            "mode": _avg_mode_label(ph["avg_m"]),
            "readings": ph["avg_n"],
            "spread": ph["avg_sd"],
            "best_accuracy": ph["avg_best"],
            "duration": ph["avg_dur"],
            "completed": ok,
            "completed_label": tr("Yes") if ok else tr("No"),
        })

    # Missing & skipped table rows: both skipped items with reasons AND items still missing without a reason
    missing_and_skipped = []
    for sk in st_info["skipped"]:
        missing_and_skipped.append({
            "k": sk["k"],
            "path_label": sk["path_label"],
            "status": "skipped",
            "status_label": tr("Skipped with reason"),
            "reason": sk["reason"],
        })
    for m in miss_list:
        nid = m.get("id") or ""
        n_def = node_map.get(nid) or {}
        q_labels = {q["name"]: q["label"] for q in (n_def.get("q") or ())}
        if m.get("reason") == "repeat_min":
            detail = tr("needs {have}/{min}").format(have=m.get("have", 0), min=m.get("min", 1))
        else:
            parts = []
            if m.get("need_photos", 0) > 0:
                parts.append(tr("needs {n} more photo(s)").format(n=m["need_photos"]))
            if m.get("missing_q"):
                q_names = ", ".join(q_labels.get(qn, qn) for qn in m["missing_q"])
                parts.append(f"{tr('missing required answers')} ({q_names})")
            detail = " · ".join(parts) if parts else tr("Incomplete — no reason given")
        missing_and_skipped.append({
            "k": m["k"],
            "path_label": m["path_label"],
            "status": "missing",
            "status_label": tr("Missing (no reason)"),
            "reason": detail,
        })

    first_dt = min(photo_dts).strftime("%Y-%m-%d %H:%M") if photo_dts else ""
    last_dt = max(photo_dts).strftime("%Y-%m-%d %H:%M") if photo_dts else ""
    if not first_dt and job.get("created"):
        d0 = _parse_iso_dt(job["created"])
        if d0:
            first_dt = d0.strftime("%Y-%m-%d %H:%M")

    if isinstance(job.get("loc"), (list, tuple)) and len(job["loc"]) == 2 and not points:
        try:
            points.append({"id": "job_loc", "lon": float(job["loc"][0]), "lat": float(job["loc"][1]),
                           "acc": None, "path_label": job.get("title") or job_id, "extra": False})
        except (TypeError, ValueError):
            pass

    brand_info = _load_brand_info(brand_folder)

    return {
        "job_id": job_id,
        "title": job.get("title") or job_no or job_id,
        "template_title": schema.get("title") or "",
        "template_rev": schema.get("rev"),
        "schema_ref": job.get("s") or schema_key(schema),
        "builtin_template": _is_builtin(schema),
        "schema": schema,
        "status": job.get("st") or "open",
        "job_no": job_no,
        "client": client,
        "job_questions": job_questions,
        "first_photo": first_dt,
        "last_photo": last_dt,
        "surveyors": surveyors,
        "office": job.get("office") or seal_office() or "",
        "brand": brand_info,
        "percent": pc["percent"],
        "done_count": pc["done"],
        "total_count": pc["total"],
        "complete": st_info["complete"],
        "points": points,
        "job_loc": job.get("loc"),
        "stats": {
            "instances": dict(st_info["instances"]),
            "choices": dict(st_info["choices"]),
            "sums": dict(st_info["sums"]),
            "averages": {r["key"]: r["avg"] for r in number_rows},
            "counts": {r["key"]: r["count"] for r in number_rows},
            "section_photos": dict(st_info["section_photos"]),
            "extra_photos": st_info["extra_photos"],
            "total_photos": total_all_photos,
            "repeat_rows": repeat_rows,
            "choice_rows": choice_rows,
            "number_rows": number_rows,
            "section_photo_rows": section_photo_rows,
            "position_quality_rows": position_quality_rows,
            "skipped": list(st_info["skipped"]),
            "missing": list(miss_list),
            "missing_and_skipped": missing_and_skipped,
            "hidden_answer_rows": hidden_rows,
            "removed_rows": removed_rows,
        },
        "sections": sections,
        "items": ordered_items,
        "photos": ordered_photos,
        "extra_photos": extra_photos,
    }


def render_location_map(model, iface=None, project=None, width_px=1200, height_px=800):
    """Render the project layers at the photo extent + 20% with QgsMapRendererCustomPainterJob and draw the
    photo points on top. Returns None when no project layers are available (so write_report draws the plain frame)."""
    proj = project or QgsProject.instance()
    layers = []
    if iface is not None and hasattr(iface, "mapCanvas") and iface.mapCanvas() is not None:
        layers = [lyr for lyr in iface.mapCanvas().layers() if lyr is not None and lyr.isValid()]
    if not layers and proj is not None:
        layers = [lyr for lyr in proj.mapLayers().values() if lyr is not None and lyr.isValid() and lyr.isSpatial()]
    if not layers:
        return None

    pts = model.get("points") or []
    if not pts:
        return None

    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    dest_crs = proj.crs() if (proj is not None and proj.crs().isValid()) else (layers[0].crs() if layers[0].crs().isValid() else wgs84)
    xf = QgsCoordinateTransform(wgs84, dest_crs, proj) if dest_crs != wgs84 else None

    proj_pts = []
    for p in pts:
        pt = QgsPointXY(p["lon"], p["lat"])
        if xf is not None:
            try:
                pt = xf.transform(pt)
            except Exception:  # noqa: BLE001
                continue
        proj_pts.append((pt, p))
    if not proj_pts:
        return None

    xs = [pt.x() for pt, _ in proj_pts]
    ys = [pt.y() for pt, _ in proj_pts]
    minx, maxx = min(xs), max(xs)
    miny, maxy = min(ys), max(ys)
    dx = maxx - minx
    dy = maxy - miny
    if dx < 1e-5 and dy < 1e-5:
        pad = 0.001 if dest_crs.isGeographic() else 100.0
        rect = QgsRectangle(minx - pad, miny - pad, maxx + pad, maxy + pad)
    else:
        pad_x = max(dx * 0.20, 1e-5 if dest_crs.isGeographic() else 10.0)
        pad_y = max(dy * 0.20, 1e-5 if dest_crs.isGeographic() else 10.0)
        rect = QgsRectangle(minx - pad_x, miny - pad_y, maxx + pad_x, maxy + pad_y)

    img = QImage(width_px, height_px, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor("#f7f9fc"))

    ms = QgsMapSettings()
    ms.setLayers(layers)
    ms.setDestinationCrs(dest_crs)
    ms.setExtent(rect)
    ms.setOutputSize(QSize(width_px, height_px))
    ms.setBackgroundColor(QColor("#f7f9fc"))

    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    try:
        job = QgsMapRendererCustomPainterJob(ms, painter)
        job.start()
        job.waitForFinished()

        m2p = ms.mapToPixel()
        accent = _model_accent(model)
        for idx, (pt, pinfo) in enumerate(proj_pts, 1):
            px_pt = m2p.transform(pt)
            qpt = QPointF(px_pt.x(), px_pt.y())
            painter.setPen(QPen(QColor("#ffffff"), 3.0))
            painter.setBrush(QColor("#d97706") if pinfo.get("extra") else accent)
            painter.drawEllipse(qpt, 8.0, 8.0)
    finally:
        painter.end()
    return img


def _col_layout(x, w, widths, rtl):
    """Column (cx, cw) pairs in logical order: rightmost-first when rtl=True, leftmost-first when rtl=False."""
    xs = []
    if rtl:
        cur = x + w
        for frac in widths:
            cw = w * frac
            cur -= cw
            xs.append((cur, cw))
    else:
        cur = x
        for frac in widths:
            cw = w * frac
            xs.append((cur, cw))
            cur += cw
    return xs


# ---- tables: measured line by line, so a long cell or a long list goes to the next page instead of being cut -------
_HEAD_H = 23.0                                           # what _draw_header_banner takes
_TOP = MARGIN + _HEAD_H
_BOTTOM = A4_H - MARGIN - 7.0                            # the footer starts below
_MEASURE_DPI = 300.0
_RTL_MARKS = ("R", "AL")


@functools.lru_cache(maxsize=1)
def _measure_device():
    img = QImage(1, 1, QImage.Format.Format_RGB32)
    img.setDotsPerMeterX(int(round(_MEASURE_DPI / 0.0254)))
    img.setDotsPerMeterY(int(round(_MEASURE_DPI / 0.0254)))
    return img


def _direction(text, default):
    """Right to left for a paragraph with Arabic in a right-to-left report (or that starts in Arabic in a
    left-to-right one), left to right for a Latin one; isolated runs (dates, numbers) do not count."""
    depth = 0
    latin = False
    for ch in text:
        if ch in (LRI, "\u2067", "\u2068"):
            depth += 1
        elif ch == PDI:
            depth = max(0, depth - 1)
        elif not depth:
            kind = unicodedata.bidirectional(ch)
            if kind in _RTL_MARKS:
                return True
            if kind == "L":
                if not default:
                    return False
                latin = True
    return False if latin else default


@functools.lru_cache(maxsize=8192)
def _wrap(text, w_mm, size, bold=False, rtl=True):
    """The lines ``text`` takes in ``w_mm`` millimetres: ((line, right to left), ...). A word wider than the cell is
    broken inside, never cut off."""
    dev = _measure_device()
    font = QFont(font_family())
    font.setPointSizeF(size)
    font.setBold(bold)
    width = max(w_mm * 0.97, 1.0) * _MEASURE_DPI / 25.4        # a little spare for another resolution's rounding
    opt = QTextOption()
    opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    out = []
    for par in str(text).replace("\r\n", "\n").replace("\r", "\n").replace("\u2028", "\n").split("\n"):
        direction = _direction(par, rtl)
        opt.setTextDirection(Qt.LayoutDirection.RightToLeft if direction else Qt.LayoutDirection.LeftToRight)
        layout = QTextLayout(par, font, dev)
        layout.setTextOption(opt)
        units = par.encode("utf-16-le", "surrogatepass")          # Qt counts in UTF-16
        layout.beginLayout()
        found = []
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(width)
            a, n = line.textStart(), line.textLength()
            found.append((units[2 * a:2 * (a + n)].decode("utf-16-le", "replace").rstrip(), direction))
        layout.endLayout()
        out.extend(found or [("", direction)])
    return tuple(out)


def _line_h(size):
    return size * 0.46                                           # mm per line of ``size`` points


def _table_block(rows, widths, header=None, title="", rtl=True, rtl_cols=None, size=8.0, row_h=6.0,
                 label_cols=(), stripes=True, empty_text=""):
    return {"rows": rows, "widths": widths, "header": header, "title": title, "rtl": rtl,
            "rtl_cols": rtl_cols or [rtl] * len(widths), "size": size, "row_h": row_h, "label_cols": label_cols,
            "stripes": stripes, "empty_text": empty_text}


class _Part(list):
    """The rows of one table that sit on one page: (cell lines, height, stripe)."""

    def __init__(self, block, head_lines=None, title_lines=()):
        super().__init__()
        self.block, self.head_lines, self.title_lines = block, head_lines, title_lines


def _cells(block, values, size, bold_cols=()):
    w = A4_W - 2 * MARGIN
    return [_wrap(str(v), w * frac - 2, size, i in bold_cols, block["rtl_cols"][i])
            for i, (v, frac) in enumerate(zip(values, block["widths"]))]


def _row_height(block, cells):
    return max(block["row_h"], max((len(c) for c in cells), default=1) * _line_h(block["size"]) + 1.6)


def _flow(blocks, first_top=_TOP, top=_TOP, bottom=_BOTTOM):
    """Pages of (kind, _Part). Every row of every block is on exactly one page, or split between two."""
    pages = [[]]
    y = first_top
    size_title = 9.5
    for kind, block in blocks:
        title_lines = _wrap(block["title"], A4_W - 2 * MARGIN, size_title, True, block["rtl"]) if block["title"] else ()
        title_h = len(title_lines) * _line_h(size_title) + 1.8 if title_lines else 0.0
        head = _cells(block, block["header"], block["size"], range(len(block["widths"]))) if block["header"] else None
        head_h = _row_height(block, head) if head else 0.0
        rows = []
        for i, values in enumerate(block["rows"]):
            cells = _cells(block, values, block["size"], block["label_cols"])
            rows.append((cells, _row_height(block, cells), bool(block["stripes"] and i % 2)))
        part = None
        i = 0
        while True:
            if part is None:
                need = title_h + head_h
                if rows:
                    # a title and its header never sit alone at the foot of a page
                    need += min(rows[i][1], 3 * _line_h(block["size"]) + 1.6)
                else:
                    need += 9.0
                if y + need > bottom and (pages[-1] or y > top):
                    pages.append([])
                    y = top
                part = _Part(block, head, title_lines)
                pages[-1].append((kind, part))
                y += title_h + head_h
            if i >= len(rows):
                break
            cells, height, stripe = rows[i]
            room = bottom - y
            if height <= room:
                part.append((cells, height, stripe))
                y += height
                i += 1
                continue
            if height > bottom - top - title_h - head_h:          # taller than a page: split between its lines
                fit = int((room - 1.6) / _line_h(block["size"]))
                if fit >= 1:
                    now = [c[:fit] for c in cells]
                    part.append((now, _row_height(block, now), stripe))
                    rest = [c[fit:] for c in cells]
                    rows[i] = (rest, _row_height(block, rest), stripe)
            pages.append([])
            y = top
            part = None
        y += 9.0 + 4 if not rows else 4
    return pages


def _draw_part(pen, part, y, accent):
    """One table, or the piece of it that is on this page. Returns the y under it."""
    block = part.block
    x0, w = MARGIN, A4_W - 2 * MARGIN
    rtl, size = block["rtl"], block["size"]
    lh = _line_h(size)
    align_side = "right" if rtl else "left"
    xs = _col_layout(x0, w, block["widths"], rtl=rtl)

    def _lines(cx, cw, top_y, height, lines, ink, align, bold, text_size):
        step = _line_h(text_size)
        ty = top_y + (height - len(lines) * step) / 2.0
        for text, direction in lines:
            if text:
                # the direction turns Qt's "right" into the leading edge: name the edge by the line's own direction
                side = align if align == "center" or not direction else {"right": "left", "left": "right"}[align]
                pen.text(cx + 1, ty - 0.6, cw - 2, step + 1.2, text, text_size, bold, side, ink, rtl=direction,
                         wrap=False)
            ty += step

    if part.title_lines:
        step = _line_h(9.5)
        _lines(x0 - 1, w + 2, y, len(part.title_lines) * step, part.title_lines, accent, align_side, True, 9.5)
        y += len(part.title_lines) * step + 1.8
    if part.head_lines:
        head_h = _row_height(block, part.head_lines)
        pen.box(x0, y, w, head_h, fill=accent, color=accent)
        for (cx, cw), lines in zip(xs, part.head_lines):
            _lines(cx, cw, y, head_h, lines, QColor("white"), "center", True, size)
        y += head_h
    if not block["rows"]:
        pen.box(x0, y, w, 8, fill=LIGHT, color=accent, width=0.25)
        pen.text(x0 + 2, y + 1, w - 4, 6, block["empty_text"], 8.5, False,
                 "left", OK_INK, rtl=rtl)        # "left" is the leading edge: the right one in Arabic
        return y + 8 + 4
    for cells, height, stripe in part:
        pen.box(x0, y, w, height, fill=LIGHT if stripe else None)
        for i, ((cx, cw), lines, col_rtl) in enumerate(zip(xs, cells, block["rtl_cols"])):
            label = i in block["label_cols"]
            if label and lines:
                pen.box(cx, y, cw, height, fill=LIGHT)
            align = ("right" if col_rtl else "center") if rtl else ("right" if col_rtl else "left")
            _lines(cx, cw, y, height, lines, INK, align, label, size)
        for cx, _ in (xs[:-1] if rtl else xs[1:]):
            pen.line(cx, y, cx, y + height)
        y += height
    return y + 4


def _draw_header_banner(pen, model, title_txt, subtitle_txt="", rtl=True):
    x0, w = MARGIN, A4_W - 2 * MARGIN
    y = MARGIN
    accent = _model_accent(model)
    logo_img = _brand_logo_image(model)
    company_name = _brand_name(model)
    pen.box(x0, y, w, 20, fill=LIGHT, color=accent, width=0.4)
    align_start = "right" if rtl else "left"
    align_end = "left" if rtl else "right"
    office_txt = company_name or model.get("office") or tr("Office")
    job_badge = f"{tr('Job ID')}: {_lri(model.get('job_id') or '—')}"

    if rtl:
        if logo_img is not None:
            _draw_logo_in_box(pen.p, pen, logo_img, x0 + w - 17, y + 2.5, 15, 15)
            pen.text(x0 + w - 68, y + 2, 49, 8, office_txt, 10, True, "right", accent, rtl=True)
            pen.text(x0 + w - 68, y + 10.5, 49, 7, job_badge, 8, False, "right", INK, rtl=True)
        else:
            pen.text(x0 + w - 68, y + 2, 66, 8, office_txt, 10, True, "right", accent, rtl=True)
            pen.text(x0 + w - 68, y + 10.5, 66, 7, job_badge, 8, False, "right", INK, rtl=True)
        pen.text(x0 + 2, y + 2, 50, 8, _lri(f"{model.get('percent', 0)}%"), 11, True, "left", accent, rtl=False)
        pen.text(x0 + 2, y + 10.5, 50, 7, model.get("template_title") or "", 8, False, "left", MUTED, rtl=True)
        pen.text(x0 + 52, y + 2.5, w - 122, 9, title_txt, 13.5, True, "center", INK, rtl=True)
        if subtitle_txt:
            pen.text(x0 + 52, y + 11.5, w - 122, 7, subtitle_txt, 8.5, False, "center", MUTED, rtl=True)
    else:
        if logo_img is not None:
            _draw_logo_in_box(pen.p, pen, logo_img, x0 + 2, y + 2.5, 15, 15)
            pen.text(x0 + 19, y + 2, 49, 8, office_txt, 10, True, align_start, accent, rtl=False)
            pen.text(x0 + 19, y + 10.5, 49, 7, job_badge, 8, False, align_start, INK, rtl=False)
        else:
            pen.text(x0 + 2, y + 2, 66, 8, office_txt, 10, True, align_start, accent, rtl=False)
            pen.text(x0 + 2, y + 10.5, 66, 7, job_badge, 8, False, align_start, INK, rtl=False)
        pen.text(x0 + w - 52, y + 2, 50, 8, f"{model.get('percent', 0)}%", 11, True, align_end, accent, rtl=False)
        pen.text(x0 + w - 52, y + 10.5, 50, 7, model.get("template_title") or "", 8, False, align_end, MUTED, rtl=False)
        pen.text(x0 + 70, y + 2.5, w - 122, 9, title_txt, 13.5, True, "center", INK, rtl=False)
        if subtitle_txt:
            pen.text(x0 + 70, y + 11.5, w - 122, 7, subtitle_txt, 8.5, False, "center", MUTED, rtl=False)
    return y + 23


def _draw_footer(pen, page_no, total_pages, rtl=True):
    x0, w = MARGIN, A4_W - 2 * MARGIN
    fy = A4_H - MARGIN - 4.5
    pen.line(x0, fy - 0.5, x0 + w, fy - 0.5)
    page_str = _lri(f"{page_no} / {total_pages}")
    made_str = tr("Prepared with Biruni GIS")
    if rtl:
        pen.text(x0, fy, w / 2, 4.5, page_str, 7.5, False, "left", GRID, rtl=False)
        pen.text(x0 + w / 2, fy, w / 2, 4.5, made_str, 7.5, False, "right", GRID, rtl=True)
    else:
        pen.text(x0, fy, w / 2, 4.5, made_str, 7.5, False, "left", GRID, rtl=False)
        pen.text(x0 + w / 2, fy, w / 2, 4.5, page_str, 7.5, False, "right", GRID, rtl=False)


def _cover_template_text(model):
    """Template title and revision for the cover; an office template also keeps its id@rev for audit."""
    title = model.get("template_title") or "—"
    if not (model.get("builtin_template") or not model.get("schema_ref")):
        return f"{title} ({_lri(model.get('schema_ref'))})"
    rev = model.get("template_rev")
    return f"{title} · {tr('Revision {n}').format(n=_lri(rev))}" if rev else title


def _surveyors_text(model, rtl):
    return ("\u060c " if rtl else ", ").join(model.get("surveyors") or ()) or "—"


def _grid_block(pairs, title, rtl, label_w):
    """(label, value) pairs, two per row, the first label on the reading side."""
    w = A4_W - 2 * MARGIN
    frac = label_w / w
    rows = []
    for i in range(0, len(pairs), 2):
        row = [x for pair in pairs[i:i + 2] for x in pair]
        rows.append(row + [""] * (4 - len(row)))
    return _table_block(rows, [frac, 0.5 - frac, frac, 0.5 - frac], title=title, rtl=rtl, size=8.4, row_h=7.2,
                        label_cols=(0, 2), stripes=False)


def _cover_has_brand(model):
    return _brand_logo_image(model) is not None or bool(_brand_name(model))


def _build_cover_pages(model, rtl):
    """The job details, job questions and photos per section: what does not fit the cover continues on more pages."""
    company_name = _brand_name(model)
    pct = model.get("percent", 0)
    meta_pairs = [
        (tr("Job title:"), model.get("title") or "—"),
        (tr("Template:"), _cover_template_text(model)),
        (tr("Job number"), _lri(model.get("job_no") or model.get("job_id") or "—")),
        (tr("Client / owner"), model.get("client") or "—"),
        (tr("First photo"), _lri(model.get("first_photo") or "—")),
        (tr("Last photo"), _lri(model.get("last_photo") or "—")),
        (tr("Field member"), _surveyors_text(model, rtl)),
        (tr("Office"), model.get("office") or company_name or "—"),
        (tr("Status"), tr("Closed") if model.get("status") == "closed" else tr("In progress")),
        (tr("Completion"),
         f"{_lri(str(pct) + '%')} ({_lri(str(model.get('done_count', 0)) + '/' + str(model.get('total_count', 0)))})"),
    ]
    blocks = [("details", _grid_block(meta_pairs, tr("Job details"), rtl, 38.0))]
    job_qs = model.get("job_questions") or []
    if job_qs:
        blocks.append(("job_questions",
                       _grid_block([(q["label"], str(q["value"])) for q in job_qs], tr("Job questions"), rtl, 42.0)))
    sec_rows = [(s["label"], _lri(str(s["count"]))) for s in model["stats"]["section_photo_rows"]]
    if model["stats"]["extra_photos"]:
        sec_rows.append((tr("Extra photo for this job"), _lri(str(model["stats"]["extra_photos"]))))
    sec_rows.append((tr("Total"), _lri(str(model["stats"]["total_photos"]))))
    blocks.append(("cover_sections", _table_block(sec_rows, [0.72, 0.28], [tr("Section"), tr("Photos")],
                                                  tr("Photos per section"), rtl, [rtl, False], 8.5, 6.5)))
    first_top = _TOP + (19.0 if _cover_has_brand(model) else 0.0) + 20.0
    return _flow(blocks, first_top=first_top)


def _draw_cover_page(painter, pen, model, page_no, total_pages, rtl=True, blocks=None):
    x0, w = MARGIN, A4_W - 2 * MARGIN
    accent = _model_accent(model)
    y = _draw_header_banner(
        pen, model,
        tr("Capture Job Report"),
        f"{model.get('title') or model.get('job_id')} — {model.get('template_title')}",
        rtl=rtl,
    )
    align = "right" if rtl else "left"

    logo_img = _brand_logo_image(model)
    company_name = _brand_name(model)
    welcome_txt = _brand_welcome(model)
    if logo_img is not None or company_name:
        pen.box(x0, y, w, 16, fill=QColor("white"), color=accent, width=0.35)
        if logo_img is not None:
            lx = (x0 + w - 15.5) if rtl else (x0 + 2.5)
            _draw_logo_in_box(painter, pen, logo_img, lx, y + 1.5, 13, 13)
            tx = (x0 + 3) if rtl else (x0 + 18)
            tw = w - 21
        else:
            tx = x0 + 3
            tw = w - 6
        heading_txt = company_name or model.get("office") or ""
        if welcome_txt:
            pen.text(tx, y + 1.5, tw, 7.5, heading_txt, 11.5, True, align, accent, rtl=rtl)
            pen.text(tx, y + 9, tw, 6, welcome_txt, 8.5, False, align, MUTED, rtl=rtl)
        else:
            pen.text(tx, y + 2, tw, 12, heading_txt, 11.5, True, align, accent, rtl=rtl)
        y += 19

    # Completion summary banner
    pct = model.get("percent", 0)
    complete = model.get("complete", False)
    miss_n = len((model.get("stats") or {}).get("missing") or ())
    status_word = tr("Complete") if complete else tr("{n} missing").format(n=miss_n)
    pen.box(x0, y, w, 16, fill=LIGHT if complete else WARN_BG, color=accent if complete else WARN_INK, width=0.35)
    pen.text(x0 + 3, y + 1, w - 6, 7,
             f"{tr('Job title:')} {model.get('title') or '—'}",
             11, True, align, INK, rtl=rtl)
    pen.text(x0 + 3, y + 8.5, w - 6, 6,
             f"{tr('Completion')}: {_lri(f'{pct}%')} ({status_word})  ·  "
             f"{tr('Total photos: {n}').format(n=_lri(model['stats']['total_photos']))}",
             9, True, align, OK_INK if complete else WARN_INK, rtl=rtl)
    y += 20

    for _kind, part in (_build_cover_pages(model, rtl)[0] if blocks is None else blocks):
        y = _draw_part(pen, part, y, accent)

    _draw_footer(pen, page_no, total_pages, rtl=rtl)


def _draw_flow_page(pen, model, heading, blocks, page_no, total_pages, rtl=True):
    y = _draw_header_banner(pen, model, heading, model.get("title") or "", rtl=rtl)
    accent = _model_accent(model)
    for _kind, part in blocks:
        y = _draw_part(pen, part, y, accent)
    _draw_footer(pen, page_no, total_pages, rtl=rtl)


def _draw_plain_points_frame(painter, pen, model, x, y, w, h, rtl=True):
    """Fallback location map when no QGIS canvas / project layers are available: draws a clean coordinate grid and points."""
    pen.box(x, y, w, h, fill=QColor("#f7f9fc"), color=INK, width=0.35)
    for frac in (0.25, 0.5, 0.75):
        pen.line(x + w * frac, y, x + w * frac, y + h, color=QColor("#dce4ee"), width=0.2)
        pen.line(x, y + h * frac, x + w, y + h * frac, color=QColor("#dce4ee"), width=0.2)

    pts = model.get("points") or []
    if not pts:
        pen.text(x + 10, y + h / 2 - 5, w - 20, 10, tr("No coordinates recorded for this job"),
                 10, False, "center", MUTED, rtl=rtl)
        return

    lons = [p["lon"] for p in pts]
    lats = [p["lat"] for p in pts]
    min_lon, max_lon = min(lons), max(lons)
    min_lat, max_lat = min(lats), max(lats)
    dx = max(max_lon - min_lon, 1e-5)
    dy = max(max_lat - min_lat, 1e-5)
    pad = 20.0
    sx = (w - 2 * pad) / dx
    sy = (h - 2 * pad) / dy
    s = min(sx, sy)
    cx = x + w / 2.0
    cy = y + h / 2.0
    mid_lon = (min_lon + max_lon) / 2.0
    mid_lat = (min_lat + max_lat) / 2.0

    accent = _model_accent(model)
    for idx, p in enumerate(pts, 1):
        px = cx + (p["lon"] - mid_lon) * s
        py = cy - (p["lat"] - mid_lat) * s
        pen.p.setPen(QPen(QColor("white"), 0.5 * pen.k))
        pen.p.setBrush(QColor("#d97706") if p.get("extra") else accent)
        pen.p.drawEllipse(pen.pt(px, py), 1.8 * pen.k, 1.8 * pen.k)
        pen.p.setBrush(Qt.BrushStyle.NoBrush)
        if len(pts) <= 40:
            pen.text(px - 4, py - 5.5, 8, 4, str(idx), 6.5, True, "center", INK, rtl=False)

    # North arrow
    ax, ay = x + 10, y + 10
    arrow = QPolygonF([pen.pt(ax, ay), pen.pt(ax + 2.5, ay + 8), pen.pt(ax, ay + 6), pen.pt(ax - 2.5, ay + 8)])
    pen.p.setPen(QPen(INK, 0.3 * pen.k))
    pen.p.setBrush(INK)
    pen.p.drawPolygon(arrow)
    pen.p.setBrush(Qt.BrushStyle.NoBrush)
    pen.text(ax - 4, ay + 8.5, 8, 4, "N", 7, True, "center", INK, rtl=False)

    # Extent coordinates caption at bottom of frame
    ext_txt = _lri(f"[{min_lat:.5f}, {min_lon:.5f}] – [{max_lat:.5f}, {max_lon:.5f}]")
    pen.text(x + 3, y + h - 6.5, w - 6, 5, ext_txt, 7.5, False, "left" if rtl else "right", MUTED, rtl=False)


def _draw_map_page(painter, pen, model, map_image, page_no, total_pages, rtl=True):
    x0, w = MARGIN, A4_W - 2 * MARGIN
    accent = _model_accent(model)
    y = _draw_header_banner(pen, model, tr("Location map"), model.get("title") or "", rtl=rtl)
    align = "right" if rtl else "left"
    pts = model.get("points") or []
    pen.text(x0, y, w, 6,
             f"{tr('Photo locations')} ({_lri(str(len(pts)))})",
             10, True, align, accent, rtl=rtl)
    y += 7

    map_h = A4_H - MARGIN - 16 - y
    if isinstance(map_image, QImage) and not map_image.isNull():
        pen.box(x0, y, w, map_h, fill=QColor("#f7f9fc"), color=INK, width=0.35)
        target = pen.r(x0 + 0.5, y + 0.5, w - 1.0, map_h - 1.0)
        scaled = map_image.scaled(int(target.width()), int(target.height()),
                                  Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)
        ox = target.x() + (target.width() - scaled.width()) / 2.0
        oy = target.y() + (target.height() - scaled.height()) / 2.0
        painter.drawImage(QPointF(ox, oy), scaled)
    else:
        _draw_plain_points_frame(painter, pen, model, x0, y, w, map_h, rtl=rtl)

    _draw_footer(pen, page_no, total_pages, rtl=rtl)


def _build_stats_pages(model, rtl=None):
    """The statistics tables, laid out by measured height over as many pages as they need."""
    if rtl is None:
        rtl = i18n.is_rtl()
    st = model["stats"]
    blocks = []

    def _add(kind, title, header, rows, widths, rtl_cols, size=8.0, empty_text=""):
        blocks.append((kind, _table_block(rows, widths, header, title, rtl, rtl_cols, size, 6.0,
                                          empty_text=empty_text)))

    if st["repeat_rows"]:
        _add("repeats", tr("Instances per repeating item"), [tr("Item"), tr("Count")],
             [(r["label"], _lri(str(r["count"]))) for r in st["repeat_rows"]], [0.72, 0.28], [rtl, False], 8.2)
    if st["choice_rows"]:
        _add("choices", tr("Choice and yes/no tallies"), [tr("Question"), tr("Tallies")],
             [(r["label"], r["summary"]) for r in st["choice_rows"]], [0.42, 0.58], [rtl, rtl])
    if st["number_rows"]:
        _add("numbers", tr("Sums and averages"), [tr("Question"), tr("Count"), tr("Sum"), tr("Average")],
             [(r["label"], _lri(str(r["count"])), _lri(str(r["sum"])), _lri(str(r["avg"]))) for r in st["number_rows"]],
             [0.46, 0.18, 0.18, 0.18], [rtl, False, False, False])
    sec_rows = [(r["label"], _lri(str(r["count"]))) for r in st["section_photo_rows"]]
    if st["extra_photos"]:
        sec_rows.append((tr("Extra photo for this job"), _lri(str(st["extra_photos"]))))
    sec_rows.append((tr("Total"), _lri(str(st["total_photos"]))))
    _add("section_photos", tr("Photos per section"), [tr("Section"), tr("Photos")], sec_rows, [0.72, 0.28],
         [rtl, False], 8.2)

    pq_rows = [
        (
            r["item"],
            r["mode"],
            _lri(str(r["readings"])) if r["readings"] is not None else "—",
            _lri(f"±{r['spread']:.1f}") if r["spread"] is not None else "—",
            _lri(f"±{r['best_accuracy']:.1f}") if r["best_accuracy"] is not None else "—",
            _lri(_format_dur_s(r["duration"])) if r["duration"] is not None else "—",
            r["completed_label"],
        )
        for r in st.get("position_quality_rows") or []
    ]
    if pq_rows:
        _add("position_quality", tr("Position quality"),
             [tr("Item"), tr("Averaging mode"), tr("Readings"), tr("Spread (m)"), tr("Best accuracy (m)"),
              tr("Duration (s)"), tr("Completed")],
             pq_rows, [0.28, 0.13, 0.10, 0.13, 0.15, 0.11, 0.10], [rtl, rtl, False, False, False, False, rtl], 7.4)

    hidden = st.get("hidden_answer_rows") or []
    if hidden:
        _add("hidden_answers", tr("Answers to questions hidden by a condition"),
             [tr("Path"), tr("Question"), tr("Answer")],
             [(r["path_label"], r["label"], r["value"]) for r in hidden], [0.40, 0.30, 0.30], [rtl, rtl, rtl], 7.8)
    removed = st.get("removed_rows") or []
    if removed:
        _add("removed", tr("Removed items (their photos are in the appendix)"),
             [tr("Path"), tr("Photos"), tr("Question"), tr("Answer")],
             [(r["path_label"], _lri(str(r["photos"])), r["label"] or "—", r["value"] or "—") for r in removed],
             [0.38, 0.12, 0.25, 0.25], [rtl, False, rtl, rtl], 7.8)
    _add("missing", tr("Missing and skipped items"), [tr("Path"), tr("State"), tr("Reason / details")],
         [(r["path_label"], r["status_label"], r["reason"]) for r in st["missing_and_skipped"]], [0.40, 0.22, 0.38],
         [rtl, rtl, rtl], 7.8, tr("All required items are complete with no skipped items."))
    return _flow(blocks)


def _build_answer_pages(model, rtl=None):
    """Every answer and note of every item, with or without photos: the photo captions have room for the start only."""
    if rtl is None:
        rtl = i18n.is_rtl()

    def _notes(photos):
        return [(f"{tr('Note')} — {_lri(ph.get('local_time') or ph.get('id') or '')}",
                 ph.get("note") if ph.get("extra") else ph.get("photo_note"))
                for ph in photos if (ph.get("note") if ph.get("extra") else ph.get("photo_note"))]

    blocks = []

    def _add(title, rows):
        if rows:
            blocks.append(("answers", _table_block(rows, [0.34, 0.66], [tr("Question"), tr("Answer")], title, rtl,
                                                   [rtl, rtl], 8.0, 6.0)))

    for item in model.get("items") or ():
        rows = list(item.get("answers") or ())
        if item.get("note"):
            rows.append((tr("Note"), item["note"]))
        _add(item.get("path_label") or item.get("label") or "", rows + _notes(item.get("photos") or ()))
    _add(tr("Appendix: Extra photos"), _notes(model.get("extra_photos") or ()))
    return _flow(blocks) if blocks else []


def _draw_photo_grid_page(painter, pen, model, heading, photos, page_no, total_pages, rtl=True):
    """Draw up to 6 photos (2 columns × 3 rows) on an A4 page, decoding one image at a time."""
    x0, w = MARGIN, A4_W - 2 * MARGIN
    accent = _model_accent(model)
    y = _draw_header_banner(pen, model, heading, model.get("title") or "", rtl=rtl)
    avail_h = A4_H - MARGIN - 8 - y
    gap_x = 4.0
    gap_y = 4.0
    cell_w = (w - gap_x) / PHOTOS_PER_ROW
    cell_h = (avail_h - gap_y * (PHOTOS_PER_COL - 1)) / PHOTOS_PER_COL
    img_h = cell_h * 0.64
    cap_h = cell_h - img_h
    align = "right" if rtl else "left"

    for idx, ph in enumerate(photos[:PHOTOS_PER_PAGE]):
        r_idx = idx // PHOTOS_PER_ROW
        c_idx = idx % PHOTOS_PER_ROW
        if rtl:
            cx = x0 + w - (c_idx + 1) * cell_w - c_idx * gap_x
        else:
            cx = x0 + c_idx * (cell_w + gap_x)
        cy = y + r_idx * (cell_h + gap_y)

        pen.box(cx, cy, cell_w, cell_h, fill=QColor("white"), color=GRID, width=0.3)
        img_box_x = cx + 1.5
        img_box_y = cy + 1.5
        img_box_w = cell_w - 3.0
        img_box_h = img_h - 2.0

        img, _err = decode_report_image(ph.get("photo_path") or "", MAX_IMAGE_LONG_SIDE)
        if img is not None and not img.isNull():
            pen.box(img_box_x, img_box_y, img_box_w, img_box_h, fill=QColor("#f4f6f8"), color=GRID, width=0.2)
            target = pen.r(img_box_x + 0.4, img_box_y + 0.4, img_box_w - 0.8, img_box_h - 0.8)
            scaled = img.scaled(int(target.width()), int(target.height()),
                                Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation)
            ox = target.x() + (target.width() - scaled.width()) / 2.0
            oy = target.y() + (target.height() - scaled.height()) / 2.0
            painter.drawImage(QPointF(ox, oy), scaled)
            del scaled
            del img
        else:
            # Undecodable image (HEIC, etc.): framed placeholder with file name
            pen.box(img_box_x, img_box_y, img_box_w, img_box_h, fill=LIGHT, color=accent, width=0.35)
            pen.line(img_box_x, img_box_y, img_box_x + img_box_w, img_box_y + img_box_h, color=GRID, width=0.2)
            pen.line(img_box_x + img_box_w, img_box_y, img_box_x, img_box_y + img_box_h, color=GRID, width=0.2)
            fname = ph.get("file_name") or os.path.basename(ph.get("photo_path") or "") or ph.get("id") or "image"
            pen.box(img_box_x + 4, img_box_y + img_box_h / 2 - 7, img_box_w - 8, 14,
                    fill=QColor("white"), color=accent, width=0.25)
            pen.text(img_box_x + 5, img_box_y + img_box_h / 2 - 6, img_box_w - 10, 6,
                     tr("Image preview unavailable"), 7.5, True, "center", accent, rtl=rtl)
            pen.text(img_box_x + 5, img_box_y + img_box_h / 2, img_box_w - 10, 6,
                     _lri(fname), 7.2, False, "center", INK, rtl=False)

        if ph.get("preview"):
            badge_w = 24.0
            bx = (img_box_x + 1.5) if rtl else (img_box_x + img_box_w - badge_w - 1.5)
            pen.box(bx, img_box_y + 1.5, badge_w, 5.2, fill=WARN_BG, color=WARN_INK, width=0.25)
            pen.text(bx + 0.5, img_box_y + 1.5, badge_w - 1.0, 5.2, tr("Preview"), 6.8, True, "center", WARN_INK, rtl=rtl)

        # Caption area below image
        cap_y = cy + img_h + 0.5
        pen.line(cx, cap_y - 0.5, cx + cell_w, cap_y - 0.5, color=LIGHT, width=0.2)
        path_title = ph.get("path_label") or ""
        if ph.get("preview"):
            path_title = f"{path_title} ({tr('Preview')})"
        pen.text(cx + 2, cap_y, cell_w - 4, 5.2, path_title, 7.8, True, align, accent, rtl=rtl)

        line_y = cap_y + 5.2
        time_coords = " · ".join(x for x in (_lri(ph["local_time"]) if ph.get("local_time") else "",
                                             ph.get("coords_text") or "") if x)
        if time_coords:
            pen.text(cx + 2, line_y, cell_w - 4, 4.6, time_coords, 6.8, False, align, MUTED, rtl=rtl)
            line_y += 4.6

        if ph.get("avg_caption"):
            avg_color = WARN_INK if ph.get("avg_ok") is False else MUTED
            avg_h = 6.0 if len(ph["avg_caption"]) > 56 else 4.2
            pen.text(cx + 2, line_y, cell_w - 4, avg_h, ph["avg_caption"], 6.4, False, align, avg_color, rtl=rtl)
            line_y += avg_h

        if ph.get("step_caption"):
            st_h = 6.0 if len(ph["step_caption"]) > 56 else 4.2
            pen.text(cx + 2, line_y, cell_w - 4, st_h, ph["step_caption"], 6.4, False, align, WARN_INK, rtl=rtl)
            line_y += st_h

        for cap_key in ("dir_caption", "quality_caption"):
            cap_txt = ph.get(cap_key)
            if not cap_txt:
                continue
            cap_h = _caption_h(cap_txt)
            # a cell has a fixed size: a line that no longer fits is left out here (the Excel log still has it)
            if line_y + cap_h <= cy + cell_h - 1.0:
                pen.text(cx + 2, line_y, cell_w - 4, cap_h, cap_txt, 6.4, False, align, MUTED, rtl=rtl)
                line_y += cap_h

        details = []
        if ph.get("answers_text"):
            details.append(ph["answers_text"])
        if ph.get("note"):
            details.append(f"{tr('Note')}: {ph['note']}")
        if details:
            # what the cell has no room for ends in "…"; the item data pages hold all of it
            step = _line_h(6.9)
            fit = max(1, int((cy + cell_h - 0.8 - line_y) / step))
            lines = _wrap("\n".join(details), cell_w - 4, 6.9, False, rtl)
            shown = list(lines[:fit])
            if len(lines) > fit:
                shown[-1] = (shown[-1][0].rstrip() + " …", shown[-1][1])
            for text, direction in shown:
                side = {"right": "left", "left": "right"}[align] if direction else align
                pen.text(cx + 2, line_y - 0.5, cell_w - 4, step + 1.0, text, 6.9, False, side, INK, rtl=direction,
                         wrap=False)
                line_y += step

    _draw_footer(pen, page_no, total_pages, rtl=rtl)


def _draw_signatures_page(painter, pen, model, page_no, total_pages, rtl=True):
    x0, w = MARGIN, A4_W - 2 * MARGIN
    accent = _model_accent(model)
    y = _draw_header_banner(pen, model, tr("Signatures and approval"), model.get("title") or "", rtl=rtl)
    align = "right" if rtl else "left"

    # Brief summary box before signature boxes
    pen.box(x0, y, w, 24, fill=LIGHT, color=accent, width=0.35)
    surveyors_txt = "، ".join(model["surveyors"]) if (rtl and model.get("surveyors")) else (
        ", ".join(model.get("surveyors") or ()) or "—"
    )
    office_disp = model.get("office") or _brand_name(model) or ""
    pen.text(x0 + 3, y + 2, w - 6, 6,
             f"{tr('Job title:')} {model.get('title') or '—'}  ·  {tr('Job ID')}: {_lri(model.get('job_id') or '—')}",
             9.5, True, align, INK, rtl=rtl)
    pen.text(x0 + 3, y + 9, w - 6, 6,
             f"{tr('Template:')} {model.get('template_title') or '—'}  ·  "
             f"{tr('Completion')}: {_lri(str(model.get('percent', 0)) + '%')}  ·  "
             f"{tr('Total photos: {n}').format(n=_lri(model['stats']['total_photos']))}",
             8.5, False, align, INK, rtl=rtl)
    pen.text(x0 + 3, y + 16, w - 6, 6,
             f"{tr('Field member')}: {surveyors_txt}  ·  {tr('Office')}: {office_disp or '—'}",
             8.5, False, align, MUTED, rtl=rtl)
    y += 32

    # Three signature / stamp boxes: Surveyor, Reviewer, Office stamp
    gap = 4.0
    box_w = (w - 2 * gap) / 3.0
    box_h = 65.0
    today_str = _lri(dt.date.today().isoformat())
    boxes = [
        (tr("Field member"), surveyors_txt),
        (tr("Reviewer"), ""),
        (tr("Office stamp"), office_disp),
    ]
    for idx, (role_title, person_name) in enumerate(boxes):
        bx = (x0 + w - (idx + 1) * box_w - idx * gap) if rtl else (x0 + idx * (box_w + gap))
        pen.box(bx, y, box_w, box_h, color=accent, width=0.35)
        pen.box(bx, y, box_w, 8.0, fill=LIGHT, color=accent, width=0.3)
        pen.text(bx + 2, y + 1, box_w - 4, 6, role_title, 9.5, True, "center", accent, rtl=rtl)
        if idx < 2:
            pen.text(bx + 3, y + 12, box_w - 6, 6, f"{tr('Name')}: {person_name}", 8.5, False, align, INK, rtl=rtl)
            pen.text(bx + 3, y + 26, box_w - 6, 6, f"{tr('Signature')}: ........................", 8.5, False, align, INK, rtl=rtl)
            pen.text(bx + 3, y + 40, box_w - 6, 6, f"{tr('Date')}: {today_str}", 8.5, False, align, INK, rtl=rtl)
        else:
            if person_name:
                pen.text(bx + 3, y + 12, box_w - 6, 6, person_name, 8.5, True, "center", INK, rtl=rtl)
            pen.text(bx + 3, y + 32, box_w - 6, 8, tr("Office stamp"), 9.0, False, "center", GRID, rtl=rtl)

    _draw_footer(pen, page_no, total_pages, rtl=rtl)


def plan_report_pages(model, map_image=None):
    """Return an ordered list of page descriptors `[{"kind": ..., ...}]` for `model`."""
    rtl = i18n.is_rtl()
    cover, *more = _build_cover_pages(model, rtl)
    pages = [{"kind": "cover", "blocks": cover}]
    pages.extend({"kind": "cover_more", "blocks": blk} for blk in more)
    pages.append({"kind": "map", "map_image": map_image})
    for blk in _build_stats_pages(model, rtl):
        pages.append({"kind": "stats", "blocks": blk})
    pages.extend({"kind": "answers", "blocks": blk} for blk in _build_answer_pages(model, rtl))

    for sec in model.get("sections") or ():
        sec_photos = sec.get("photos") or []
        for i in range(0, len(sec_photos), PHOTOS_PER_PAGE):
            chunk = sec_photos[i:i + PHOTOS_PER_PAGE]
            pages.append({
                "kind": "photos",
                "section": sec["label"],
                "heading": f"{tr('Section')}: {sec['label']}",
                "photos": chunk,
            })

    extra_photos = model.get("extra_photos") or []
    for i in range(0, len(extra_photos), PHOTOS_PER_PAGE):
        chunk = extra_photos[i:i + PHOTOS_PER_PAGE]
        pages.append({
            "kind": "appendix",
            "section": tr("Appendix: Extra photos"),
            "heading": tr("Appendix: Extra photos"),
            "photos": chunk,
        })

    pages.append({"kind": "signatures"})
    return pages


def draw_report_page(painter, dpmm, model, page_spec, page_no=1, total_pages=1, rtl=None):
    """Draw a single planned page using QPainter (shared between QPdfWriter and QImage PNG rendering)."""
    if rtl is None:
        rtl = i18n.is_rtl()
    pen = _Pen(painter, dpmm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    kind = page_spec["kind"]
    if kind == "cover":
        _draw_cover_page(painter, pen, model, page_no, total_pages, rtl=rtl, blocks=page_spec.get("blocks"))
    elif kind in ("cover_more", "stats", "answers"):
        heading = tr({"cover_more": "Job details", "stats": "Statistics", "answers": "Item data"}[kind])
        _draw_flow_page(pen, model, heading, page_spec.get("blocks") or (), page_no, total_pages, rtl=rtl)
    elif kind == "map":
        _draw_map_page(painter, pen, model, page_spec.get("map_image"), page_no, total_pages, rtl=rtl)
    elif kind in ("photos", "appendix"):
        _draw_photo_grid_page(painter, pen, model, page_spec.get("heading") or "",
                              page_spec.get("photos") or (), page_no, total_pages, rtl=rtl)
    elif kind == "signatures":
        _draw_signatures_page(painter, pen, model, page_no, total_pages, rtl=rtl)


def render_report_page_png(path, model, page_index=0, map_image=None, dpi=150, lang=None):
    """Render one page of the report through `draw_report_page` to a PNG image for inspection and tests."""
    prev_code = i18n._code
    if lang:
        i18n.init(lang)
    try:
        rtl = i18n.is_rtl()
        pages = plan_report_pages(model, map_image=map_image)
        idx = max(0, min(int(page_index), len(pages) - 1))
        dpmm = dpi / 25.4
        img = QImage(int(round(A4_W * dpmm)), int(round(A4_H * dpmm)), QImage.Format.Format_RGB32)
        img.setDotsPerMeterX(int(round(dpmm * 1000)))
        img.setDotsPerMeterY(int(round(dpmm * 1000)))
        img.fill(QColor("white"))
        painter = QPainter(img)
        try:
            draw_report_page(painter, dpmm, model, pages[idx], idx + 1, len(pages), rtl=rtl)
        finally:
            painter.end()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        img.save(path)
        return path
    finally:
        if lang and prev_code != lang:
            i18n.init(prev_code)


class _Cancelled(Exception):
    """The user stopped the export: the report that was there stays."""


def _write_pdf(path, model, pages, rtl, progress):
    """Draw ``pages`` into a new PDF at ``path``; OSError when it could not be written whole."""
    total = len(pages)
    writer = QPdfWriter(path)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))
    writer.setResolution(300)
    writer.setTitle(f"{tr('Capture Job Report')} — {model.get('title') or model.get('job_id') or ''}")
    writer.setCreator("Biruni GIS")

    failed = OSError(tr("{file} was not written.").format(file=os.path.basename(path)))
    painter = QPainter(writer)
    ok = painter.isActive()
    try:
        if not ok:
            raise failed
        dpmm = writer.width() / A4_W
        for i, page_spec in enumerate(pages):
            if progress is not None and progress(i, total) is False:
                raise _Cancelled
            if i > 0 and not writer.newPage():
                raise failed
            draw_report_page(painter, dpmm, model, page_spec, i + 1, total, rtl=rtl)
        if progress is not None and progress(total, total) is False:
            raise _Cancelled
    finally:
        ok = painter.end() and ok
    # a full disk says nothing: a whole PDF ends with its end mark
    with open(path, "rb") as f:
        f.seek(max(0, os.path.getsize(path) - 1024))
        if not ok or b"%%EOF" not in f.read():
            raise failed


def write_report(path, model, map_image=None, progress=None, lang=None):
    """Write the ordered capture job report to `path` as an A4 PDF and seal it with `seal_file(path, certificate=True)`.
    Returns `{"pdf": path, "pages": len(pages), "seal": sealed, "cancelled": False}`."""
    prev_code = i18n._code
    if lang:
        i18n.init(lang)
    try:
        rtl = i18n.is_rtl()
        pages = plan_report_pages(model, map_image=map_image)
        total = len(pages)
        try:
            with safe_output(path) as out:
                _write_pdf(out.tmp, model, pages, rtl, progress)
        except _Cancelled:
            return {"pdf": path, "pages": total, "seal": None, "cancelled": True}

        sealed = seal_file(path, certificate=True)
        return {"pdf": path, "pages": total, "seal": sealed, "cancelled": False}
    finally:
        if lang and prev_code != lang:
            i18n.init(prev_code)
