r"""Office outputs of the camera direction and the picture quality (package P4): the archive rows, the Excel log and the
capture report.

Covers:
 1. The new texts have all six translations (in i18n/*.json once merged, else in scripts/i18n_pending/outputs.json), the
    placeholders survive, and every English source text is really used by the code.
 2. Checking: a record's direction and quality values are checked, whatever wrote the record (bounds, finite numbers, a
    word that is one of ours); a hostile value is left out, never shown; a photo without them gives nothing.
 3. The direction caption: true or magnetic (no declination), the three methods, the lag, signs held in one isolated run
    (so right-to-left text cannot split them); English and Arabic samples.
 4. The quality caption: the words come from photo_quality.label (a fake here, and once the module as it is); "" shows
    nothing; "kept by the surveyor".
 5. The report model: a photo without the fields is as it was (same keys, no new caption line); with them it has the
    fields and the caption lines.
 6. The Excel log: a photo sheet without the fields has the same 13 columns as before; with them the columns come last, in
    order, after the step columns; a text cell never starts a formula; mixed rows leave blanks.
 7. The PDF fingerprint: a photo without the fields hashes exactly as before; each field changes it.
 8. A whole archive build (records without the fields as today, then with them, in English and Arabic).

Run:  engine\bin\python-qgis.bat tests\test_capture_outputs.py
"""
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

SETTINGS_DIR = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = SETTINGS_DIR
from openpyxl import load_workbook  # noqa: E402
from qgis.core import QgsApplication  # noqa: E402

qapp = QgsApplication([], False)
qapp.initQgis()

from biruni import i18n  # noqa: E402
from biruni.field_photos import archive as arch  # noqa: E402
from biruni.field_photos import archive_xlsx as ax  # noqa: E402
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_report as cr  # noqa: E402
from biruni.field_photos import capture_templates as ct  # noqa: E402
from biruni.field_photos import photo_quality as pqm  # noqa: E402
from biruni.field_photos import server as fs  # noqa: E402
from biruni.seal import core as seal_core  # noqa: E402

FAILS = []
LRI, PDI = "\u2066", "\u2069"


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def plain(s):
    """A caption with its isolate marks taken out, to read it."""
    return s.replace(LRI, "").replace(PDI, "")


i18n.init("en_US")
LANGS = ("ar", "es", "fa", "fr", "pt_BR", "tr")
NEW_TEXTS = [
    "Direction {d} true ({a}), {method}, read when the shutter button was pressed",
    "Direction {d} magnetic ({a}), {method}, read when the shutter button was pressed",
    "camera axis", "top of phone", "upper edge of the picture", "{s} s before the picture",
    "Quality at capture: {q}", "kept by the surveyor",
    "True direction (°)", "Direction method", "Direction accuracy (°)", "Declination (°)", "Magnetic direction (°)",
    "Direction read before the picture (s)", "Quality", "Sharpness",
]
ident = lambda s: s  # noqa: E731


def load_tables():
    """{lang: {english: translation}}: the merged i18n files first, the pending file for what is not merged yet."""
    out = {}
    pend = {}
    pf = os.path.join(ROOT, "scripts", "i18n_pending", "outputs.json")
    if os.path.isfile(pf):
        with open(pf, encoding="utf-8") as f:
            pend = json.load(f)
    for lang in LANGS:
        with open(os.path.join(ROOT, "app", "plugins", "biruni", "i18n", lang + ".json"), encoding="utf-8") as f:
            merged = json.load(f)
        out[lang] = {k: merged.get(k) or (pend.get(lang) or {}).get(k) for k in NEW_TEXTS}
    return out


work = tempfile.mkdtemp(prefix="biruni_outputs_")
orig_label = pqm.label
try:
    # ---- 1. texts -------------------------------------------------------------------------------------------------
    tables = load_tables()
    missing = [(lang, k) for lang in LANGS for k in NEW_TEXTS if not tables[lang].get(k)]
    check(not missing, f"every new text has all six translations {missing[:3]}")
    bad_ph = [(lang, k) for lang in LANGS for k in NEW_TEXTS if tables[lang].get(k)
              and sorted(re.findall(r"\{\w+\}", k)) != sorted(re.findall(r"\{\w+\}", tables[lang][k]))]
    check(not bad_ph, f"the placeholders survive translation {bad_ph[:3]}")
    emoji = [(lang, k) for lang in LANGS for k in NEW_TEXTS
             if re.search("[\U0001F000-\U0001FFFF\u2600-\u27BF]", tables[lang].get(k) or "")]
    check(not emoji, "no emoji in any translation")
    check(not any(re.search(r"[A-Za-z]{3,}", tables["ar"][k].replace("{method}", "")) for k in NEW_TEXTS),
          "the Arabic texts are Arabic (no Latin words left in them)")
    check(tables["ar"]["True direction (°)"] == "الاتجاه الحقيقي (°)"
          and tables["ar"]["{s} s before the picture"] == "قبل الصورة بـ {s}\u00a0ث", "the Arabic column title and lag text")
    src = ""
    for fn in ("archive.py", "archive_xlsx.py", "capture_report.py"):
        with open(os.path.join(ROOT, "app", "plugins", "biruni", "field_photos", fn), encoding="utf-8") as f:
            src += f.read()
    unused = [k for k in NEW_TEXTS if k not in ("Quality",) and ('"%s"' % k not in src and "'%s'" % k not in src)]
    check(not unused, f"every new English source text is used by the code {unused}")

    # ---- 2. checking ----------------------------------------------------------------------------------------------
    good = {"az_mag": 120.4, "az_decl": 4.1, "az_true": 124.5, "az_method": "camera", "az_acc": 8.0, "az_lag": 12,
            "az_tilt": 3, "az_model": "WMM2025"}
    f = ax.dir_quality_fields(good)
    check(f == {"az_mag": 120.4, "az_decl": 4.1, "az_true": 124.5, "az_method": "camera", "az_acc": 8.0, "az_lag": 12},
          f"a good record's direction fields are taken as they are ({f})")
    check(ax.dir_quality_fields({"id": "x", "lat": 1.0, "note": "n"}) == {} and ax.dir_quality_fields(None) == {}
          and ax.direction_of({"id": "x"}) is None and ax.direction_of("text") is None,
          "a photo without the fields gives nothing")
    hostile = {"az_mag": float("nan"), "az_true": 361, "az_decl": "4", "az_method": "=cmd|' /C calc'!A0", "az_acc": True,
               "az_lag": -1, "pq_r": ["blur"], "pq_s": float("inf"), "pq_kept": "yes", "pq": "x"}
    check(ax.dir_quality_fields(hostile) == {} and ax.direction_of(hostile) is None and ax.quality_of(hostile, ident) is None,
          "NaN, over-bound, text, flag, list and unknown-method values are all dropped")
    check(ax.dir_quality_fields({"az_true": 10, "az_method": "sideways", "pq_r": "x" * 40})
          == {"az_true": 10.0}, "an unknown method word and an over-long verdict code are dropped")
    check(ax.dir_quality_fields({"az_mag": 10, "pq": {"r": "blur", "a": "k"}}).get("pq_kept") is True
          and "pq_kept" not in ax.dir_quality_fields({"az_mag": 10, "pq": {"r": "blur"}}),
          "the record's pq.a == 'k' means the surveyor kept the picture")
    check(ax.dir_quality_fields({"az_mag": float("nan"), "az_true": 5}, {"az_mag": 7, "az_true": 9}) == {"az_true": 5.0, "az_mag": 7.0},
          "a missing or bad field is filled from the fallback, a good one is not replaced")

    # ---- 3. the direction caption ---------------------------------------------------------------------------------
    cam = {"az_mag": 120.4, "az_decl": 4.1, "az_true": 124.5, "az_method": "camera", "az_acc": 8.0, "az_lag": 14}
    s1 = cr._format_dir_caption(cam, ident)
    check(plain(s1) == "Direction 125° true (±8°), camera axis, read when the shutter button was pressed (14 s before the picture)"
          or plain(s1) == "Direction 124° true (±8°), camera axis, read when the shutter button was pressed (14 s before the picture)",
          f"the true camera direction with the lag: {plain(s1)}")
    check(f"{LRI}124°{PDI}" in s1 or f"{LRI}125°{PDI}" in s1, "the degree sign stays in one isolated run with its number")
    check(f"{LRI}±8°{PDI}" in s1 and f"{LRI}14{PDI}" in s1, "the plus-minus sign and the lag number stay with their units")
    mag = {"az_mag": 359.7, "az_method": "top", "az_acc": 12.4}
    s2 = plain(cr._format_dir_caption(mag, ident))
    check(s2 == "Direction 0° magnetic (±12°), top of phone, read when the shutter button was pressed",
          f"no declination: the direction is called magnetic, 359.7 wraps to 0, no lag text ({s2})")
    s3 = plain(cr._format_dir_caption({"az_true": 10, "az_method": "edge", "az_acc": 20, "az_lag": 0}, ident))
    check(s3 == "Direction 10° true (±20°), upper edge of the picture, read when the shutter button was pressed",
          f"the upper-edge method, lag 0 adds nothing ({s3})")
    check(cr._format_dir_caption({"az_true": 10, "az_acc": 20}, ident) == "", "a direction with no known method has no caption")
    check(cr._format_dir_caption({"id": "p"}, ident) == "" and cr._format_dir_caption({"az_true": 400, "az_method": "top"}, ident) == "",
          "no caption for a photo without a direction or with a bad one")
    check("±—°" in cr._format_dir_caption({"az_true": 10, "az_method": "top"}, ident), "no accuracy figure: a dash, never a made-up number")
    ar_tr = lambda s: tables["ar"].get(s) or s  # noqa: E731
    a1 = cr._format_dir_caption(cam, ar_tr)
    check(plain(a1) == "الاتجاه الحقيقي 125° (±8°)، وفق محور الكاميرا، قُرئ لحظة الضغط على زر التصوير (قبل الصورة بـ 14\u00a0ث)"
          or plain(a1) == "الاتجاه الحقيقي 124° (±8°)، وفق محور الكاميرا، قُرئ لحظة الضغط على زر التصوير (قبل الصورة بـ 14\u00a0ث)",
          f"the Arabic caption: {plain(a1)}")
    check(a1.count(LRI) == 3 and a1.count(PDI) == 3, "each number with its sign and unit is one isolated run in the Arabic caption")
    a2 = plain(cr._format_dir_caption(mag, ar_tr))
    print("SAMPLE dir en :", plain(s1), flush=True)
    print("SAMPLE dir ar :", plain(a1), flush=True)
    print("SAMPLE dir en magnetic:", s2, flush=True)
    print("SAMPLE dir ar magnetic:", a2, flush=True)

    # ---- 4. the quality caption -----------------------------------------------------------------------------------
    WORDS = {"ok": "sharp", "blur": "blurred", "soft": "slightly blurred", "cov": "lens covered", "dark": "too dark"}
    FAKE = lambda code, tr: tr(WORDS[code]) if code in WORDS else ""  # noqa: E731
    pqm.label = FAKE
    q1 = cr._format_quality_caption({"pq_r": "blur", "pq_s": 0.031}, ident)
    check(q1 == "Quality at capture: blurred", f"the quality caption ({q1})")
    q2 = cr._format_quality_caption({"pq_r": "cov", "pq": {"r": "cov", "a": "k"}}, ident)
    check(q2 == "Quality at capture: lens covered (kept by the surveyor)", f"a kept picture says so ({q2})")
    check(cr._format_quality_caption({"pq_r": "nonsense"}, ident) == "" and cr._format_quality_caption({"pq_r": ["ok"]}, ident) == ""
          and cr._format_quality_caption({"pq_s": 0.5}, ident) == "" and cr._format_quality_caption({"id": "p"}, ident) == "",
          "an unknown code, a bad code, a sharpness alone and no field all show nothing")
    q3 = cr._format_quality_caption({"pq_r": "blur"}, ar_tr)
    print("SAMPLE quality en:", q1, flush=True)
    print("SAMPLE quality en kept:", q2, flush=True)
    print("SAMPLE quality ar (fake label, English word):", q3, flush=True)
    pqm.label = orig_label
    real_word = orig_label("blur", ident)
    if real_word == "":
        check(cr._format_quality_caption({"pq_r": "blur", "pq_s": 0.03}, ident) == ""
              and ax.quality_of({"pq_r": "ok", "pq_s": 0.3}, ident) is None,
              "with the label stub as it is (returns ''), nothing is shown about quality")
    else:
        check(cr._format_quality_caption({"pq_r": "blur"}, ident) == "Quality at capture: " + real_word,
              "with the real photo_quality.label the words come from it")

    # ---- 5. the report model --------------------------------------------------------------------------------------
    pqm.label = FAKE
    schema = cap.clean_schema({"id": "t1", "rev": 1, "title": "T", "job": [{"name": "job_no", "label": "Job number", "type": "text"}],
                               "nodes": [{"id": "site", "label": "Site", "req": True, "photos": [1, 5], "q": []}]})
    job = cap.new_job(schema, data={"job_no": "S-1"}, title="Outputs", job_id="JOUT0001")
    JPEG = b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF\x00" + os.urandom(1500) + b"\xff\xd9"
    paths = {}
    for n in ("ra", "rb", "rc"):
        paths[n] = os.path.join(work, n + ".jpg")
        with open(paths[n], "wb") as fh:
            fh.write(JPEG)

    def rec(n, **kw):
        r = {"id": "photo-id-" + n, "photo": paths[n], "lat": 24.7, "lon": 46.7, "acc": 4.0, "taken": "2026-12-18T10:15:00+03:00",
             "surveyor": "Sami", "cap": {"j": job["id"], "k": ":site", "pl": "Site", "ch": []}}
        r.update(kw)
        return r

    st = cap.merge_states([{"v": 1, "job": job["id"], "dev": "d1", "by": "Sami", "rev": 2, "t": 2000, "s": job["s"], "inst": {}, "ans": {},
                            "note": {}, "ph": {":site": ["photo-id-ra", "photo-id-rb", "photo-id-rc"]}, "skip": {}, "closed": 2000}], schema)
    recs_plain = [rec("ra"), rec("rb"), rec("rc")]
    recs_new = [rec("ra", az_mag=120.4, az_decl=4.1, az_true=124.5, az_method="camera", az_acc=8.0, az_lag=14, pq_r="blur", pq_s=0.031),
                rec("rb", az_mag=10.0, az_method="top", az_acc=15.0, pq_r="cov", pq={"v": 1, "r": "cov", "a": "k"}),
                rec("rc")]
    m_plain = cr.report_model(job, st, recs_plain, folder=work)
    m_new = cr.report_model(job, st, recs_new, folder=work)
    TODAY_KEYS = {"id", "k", "section", "path_label", "taken", "local_time", "lat", "lon", "acc", "coords_text", "avg_n", "avg_sd",
                  "avg_best", "avg_dur", "avg_raw", "avg_m", "avg_ok", "avg_caption", "step_caption", "pos_src", "est_r", "note",
                  "answers", "answers_text", "preview", "extra", "photo_path", "file_name", "surveyor", "caption_lines", "caption"}
    check(all(set(p) == TODAY_KEYS for p in m_plain["photos"]), "report model: a photo without the fields has exactly today's keys")
    check(all("Direction" not in p["caption"] and "Quality" not in p["caption"] for p in m_plain["photos"]),
          "report model: no direction or quality line in a photo's caption without the fields")
    by = {p["id"]: p for p in m_new["photos"]}
    pa, pb, pc = by["photo-id-ra"], by["photo-id-rb"], by["photo-id-rc"]
    check(set(pc) == TODAY_KEYS, "report model: the photo without fields in the same job is unchanged")
    check(pa["az_true"] == 124.5 and pa["az_method"] == "camera" and pa["az_lag"] == 14 and pa["pq_r"] == "blur" and pa["pq_s"] == 0.031,
          "report model: the photo has the fields")
    check(plain(pa["dir_caption"]).startswith("Direction ") and "(14 s before the picture)" in plain(pa["dir_caption"])
          and pa["quality_caption"] == "Quality at capture: blurred"
          and pa["dir_caption"] in pa["caption_lines"] and pa["quality_caption"] in pa["caption_lines"]
          and pa["caption"].endswith(pa["quality_caption"]), "report model: both captions are in the photo's caption lines")
    check(pb["pq_kept"] is True and pb["quality_caption"].endswith("(kept by the surveyor)")
          and plain(pb["dir_caption"]).startswith("Direction 10° magnetic (±15°), top of phone"),
          "report model: a kept picture and a magnetic direction")
    # the PDF itself, in English and in Arabic, must draw with the new lines without a fault
    for code in ("en_US", "ar"):
        i18n.init(code)
        pdf = os.path.join(work, f"report_{code}.pdf")
        cr.write_report(pdf, cr.report_model(job, st, recs_new, folder=work), map_image=None)
        check(os.path.isfile(pdf) and os.path.getsize(pdf) > 2000, f"the PDF report with the new caption lines is written ({code})")
        if os.environ.get("OUT_SHOTS") and os.path.isfile(pdf):      # a folder: keep the reports for a person to look at
            shutil.copy(pdf, os.path.join(os.environ["OUT_SHOTS"], f"report_{code}.pdf"))
    i18n.init("en_US")

    # ---- 6. the Excel log -----------------------------------------------------------------------------------------
    def photo_sheet(rows, name):
        path = os.path.join(work, name)
        ax.write_job_xlsx(path, job, m_plain, rows, rtl=False)
        wb = load_workbook(path)
        return path, wb[wb.sheetnames[2]]

    def values(ws):
        return [[c.value for c in r] for r in ws.iter_rows()]

    base = [{"archive_name": "ra.jpg", "path_label": "Site", "lat": 24.7, "lon": 46.7, "acc": 4.0, "time": "t", "orig_sha": "a"},
            {"archive_name": "rb.jpg", "path_label": "Site", "lat": 24.71, "lon": 46.71, "acc": 3.0, "time": "t", "orig_sha": "b"}]
    H13 = ["Archive file", "Path", "Latitude", "Longitude", "Accuracy (m)", "Time", "Note", "Answers", "Original SHA-256",
           "Averaged readings", "Spread (m)", "Best accuracy (m)", "Averaging duration (s)"]
    _p, ws0 = photo_sheet(base, "x_plain.xlsx")
    v0 = values(ws0)
    check(v0[0] == H13 and all(len(r) == 13 for r in v0), "Excel: rows without the fields keep today's 13 columns")
    check(v0[1][:5] == ["ra.jpg", "Site", 24.7, 46.7, 4.0] and v0[1][8] == "a",
          "Excel: the first row's values are as before")
    check(ws0.auto_filter.ref == "A1:M3", f"Excel: the filter covers the 13 columns ({ws0.auto_filter.ref})")

    d_rows = [dict(base[0], az_mag=120.4, az_decl=4.1, az_true=124.5, az_method="camera", az_acc=8.0, az_lag=14),
              dict(base[1])]
    _p, ws1 = photo_sheet(d_rows, "x_dir.xlsx")
    v1 = values(ws1)
    check(v1[0][:13] == H13 and v1[0][13:] == ["True direction (°)", "Direction method", "Direction accuracy (°)", "Declination (°)",
                                              "Magnetic direction (°)", "Direction read before the picture (s)"],
          f"Excel: six direction columns come last ({v1[0][13:]})")
    check(v1[1][13:] == [124.5, "camera axis", 8.0, 4.1, 120.4, 14], f"Excel: the direction values ({v1[1][13:]})")
    check(all(x in (None, "") for x in v1[2][13:]) and len(v1[2]) == 19, "Excel: a photo without a direction has empty cells")
    check(isinstance(ws1.cell(row=2, column=14).value, float) and ws1.cell(row=2, column=14).data_type == "n",
          "Excel: the true direction is a number")
    check(ws1.auto_filter.ref == "A1:S3", f"Excel: the filter covers every column ({ws1.auto_filter.ref})")

    mag_only = [dict(base[0], az_mag=359.96, az_method="top", az_acc=12.0)]
    _p, ws2 = photo_sheet(mag_only, "x_mag.xlsx")
    v2 = values(ws2)
    check(v2[1][13] is None and v2[1][14] == "top of phone" and v2[1][17] == 0.0 and v2[1][16] is None,
          f"Excel: without a declination the true direction is empty and the magnetic one is filled ({v2[1][13:]})")

    pqm.label = FAKE
    q_rows = [dict(base[0], pq_r="blur", pq_s=0.0314159), dict(base[1], pq_r="cov", pq_kept=True, pq_s=0.004)]
    _p, ws3 = photo_sheet(q_rows, "x_q.xlsx")
    v3 = values(ws3)
    check(v3[0][13:] == ["Quality", "Sharpness"] and v3[1][13:] == ["blurred", 0.031]
          and v3[2][13:] == ["lens covered (kept by the surveyor)", 0.004],
          f"Excel: the quality columns, the kept note, sharpness to three decimals ({v3[1][13:]} {v3[2][13:]})")

    both = [dict(base[0], pos_src="steps", est_r=4.0, az_true=10.0, az_method="camera", az_acc=9.0, pq_r="ok", pq_s=0.4),
            dict(base[1], az_true=200.0, az_method="edge", az_acc=30.0)]
    _p, ws4 = photo_sheet(both, "x_both.xlsx")
    v4 = values(ws4)
    check(v4[0][13:15] == ["Position source", "Estimated error radius (m)"] and v4[0][15] == "True direction (°)"
          and v4[0][-2:] == ["Quality", "Sharpness"] and len(v4[0]) == 23,
          f"Excel: step columns first, then direction, then quality ({len(v4[0])} columns)")
    check(v4[1][13:15] == ["Steps (estimated)", 4.0] and v4[1][15] == 10.0 and v4[1][16] == "camera axis" and v4[1][-2:] == ["sharp", 0.4],
          "Excel: the values line up in the combined sheet")
    check(v4[2][13:15] in (["", ""], [None, None]) and v4[2][15] == 200.0 and v4[2][16] == "upper edge of the picture"
          and v4[2][-2:] in (["", None], [None, None]), "Excel: the other photo has no step or quality values and its own direction")

    # a hostile text never becomes a formula: the verdict word is the only free text; an unknown method is dropped
    pqm.label = lambda code, tr: "=HYPERLINK(\"http://x\",\"y\")" if code == "ok" else ""
    evil = [dict(base[0], pq_r="ok", pq_s=0.4, az_true=5.0, az_method="=cmd|' /C calc'!A0", az_acc=9.0),
            dict(base[1], pq_r="ok", pq_s=0.4, az_true=5.0, az_method="top", az_acc=9.0)]
    pth, ws5 = photo_sheet(evil, "x_evil.xlsx")
    c = ws5.cell(row=2, column=len(values(ws5)[0]) - 1)
    check(c.data_type == "s" and c.quotePrefix and str(c.value).startswith("="), "Excel: a verdict word that looks like a formula is a text cell")
    with zipfile.ZipFile(pth) as z:
        xml = "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.startswith("xl/worksheets/"))
    check("<f>" not in xml and "<f " not in xml, "Excel: no formula node anywhere in the workbook")
    check(ws5.cell(row=2, column=15).value in (None, ""), "Excel: an unknown method word is not written")
    pqm.label = orig_label

    # ---- 7. the PDF fingerprint -----------------------------------------------------------------------------------
    fp_a, fp_b = os.path.join(work, "fa.jpg"), os.path.join(work, "fb.jpg")
    with open(fp_a, "wb") as fh:
        fh.write(b"JPEGDATA-1")
    with open(fp_b, "wb") as fh:
        fh.write(b"JPEGDATA-2")

    def fph(i, path, **kw):
        d = {"id": i, "photo_path": path, "k": ":site", "section": "S", "path_label": "Site", "taken": "2026-12-18T10:00:00+03:00",
             "lat": 24.7, "lon": 46.7, "acc": 3.5, "note": "n", "answers": [], "preview": False, "extra": False, "surveyor": "Sami"}
        d.update(kw)
        return d

    fjob = {"id": "J1", "title": "T", "data": {"job_no": "A-1"}, "st": "open"}

    def fp(**extra_on_p2):
        mdl = {"photos": [fph("p1", fp_a), fph("p2", fp_b, avg_n=5, avg_sd=1.2, **extra_on_p2)], "extra_photos": [fph("p3", fp_a, extra=True)]}
        return arch._report_basis_fingerprint(fjob, {"job": "J1", "rev": 1}, mdl)

    BASELINE = "62aeb586c12661d1262af6cdd588bb7d5bb27485e6e442455941679196d5340a"   # computed by the code before this package
    check(fp() == BASELINE, "fingerprint: photos without the fields hash exactly as before this package")
    fields_changing = {"az_true": 10.0, "az_mag": 11.0, "az_method": "top", "az_acc": 9.0, "az_decl": 1.2, "az_lag": 3, "pq_r": "blur",
                       "pq_s": 0.2, "pq_kept": True}
    hashes = {k: fp(**{k: v}) for k, v in fields_changing.items()}
    check(all(h != BASELINE for h in hashes.values()) and len(set(hashes.values())) == len(hashes),
          "fingerprint: each direction and quality field changes it, each in its own way")
    check(fp(az_true=10.0) == fp(az_true=10.0) and fp(az_true=None) == BASELINE, "fingerprint: stable, and an unset field adds nothing")

    # ---- 8. a whole archive build ---------------------------------------------------------------------------------
    seal_core.set_office("Biruni test office")
    photo_folder = os.path.join(work, "photos")
    store = fs.PhotoStore(photo_folder)
    jstore = store.jobs
    tpl = ct.building_template()
    job1 = jstore.create(tpl, data={"job_no": "OUT-1", "client": "Client", "ref_no": "1", "district": "D"}, title="Outputs job",
                         loc=[46.6852, 24.6951], to="Sami", job_id="JOUT0001")
    for i, (pid, slot, pl) in enumerate((("ph-fac-01", ":front", "Facades > Front"), ("ph-ent-01", ":entrance", "Entrance")), 1):
        raw = b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF\x00" + (b"%d" % i) * 800 + b"\xff\xd9"
        store.save({"id": pid, "lat": 24.6951 + i * 1e-4, "lon": 46.6852 + i * 1e-4, "acc": 2.4, "t": 1_766_000_000_000 + i * 60_000,
                    "surveyor": "Sami", "by": "Sami", "device_id": "dev_x", "note": "n%d" % i,
                    "cap": {"j": job1["id"], "k": slot, "pl": pl, "ch": []}}, raw, ssha=hashlib.sha256(b"s" + raw).hexdigest())
    jstore.take_state(job1["id"], "dev_x", {"v": 1, "job": job1["id"], "dev": "dev_x", "by": "Sami", "rev": 3, "t": 1_766_000_000_000,
                                            "s": job1["s"], "inst": {}, "ans": {}, "note": {},
                                            "ph": {":front": ["ph-fac-01"], ":entrance": ["ph-ent-01"]}, "skip": {}, "closed": None},
                      item_id="js-out-1")
    recs0 = fs.read_log(photo_folder)
    check(len(recs0) == 2, f"the archive test has its two records ({len(recs0)})")
    NEW_KEYS = {"az_mag", "az_decl", "az_true", "az_method", "az_acc", "az_lag", "pq_r", "pq_s", "pq_kept"}

    res0 = arch.build_job_archive(jstore, job1["id"], records=recs0, ledger=store.ledger)
    check(len(res0["photos"]) == 2 and not any(set(p) & NEW_KEYS for p in res0["photos"]),
          "archive: photos without the fields have no new keys in their rows")
    wb0 = load_workbook(res0["xlsx_path"])
    h0 = [c.value for c in wb0[wb0.sheetnames[2]][1]]
    check(h0 == H13, f"archive: the Excel photo sheet has today's 13 columns ({len(h0)})")
    pdf_sha0 = hashlib.sha256(open(res0["pdf_path"], "rb").read()).hexdigest()
    basis0 = open(res0["pdf_path"] + arch.BASIS_EXT, encoding="utf-8").read()

    pqm.label = FAKE
    recs1 = []
    for r in recs0:
        if r["id"] == "ph-fac-01":
            r = dict(r, az_mag=120.4, az_decl=4.1, az_true=124.5, az_method="camera", az_acc=8.0, az_lag=14, az_tilt=3,
                     az_model="WMM2025", pq_r="blur", pq_s=0.031)
        recs1.append(r)
    for code in ("en_US", "ar"):
        i18n.init(code)
        res1 = arch.build_job_archive(jstore, job1["id"], records=recs1, ledger=store.ledger)
        rows = {p["id"]: p for p in res1["photos"]}
        check(NEW_KEYS - {"pq_kept"} <= set(rows["ph-fac-01"]) and not (set(rows["ph-ent-01"]) & NEW_KEYS),
              f"archive ({code}): the photo with the fields has them, the other photo has none")
        wb1 = load_workbook(res1["xlsx_path"])
        ws = wb1[wb1.sheetnames[2]]
        hdr = [c.value for c in ws[1]]
        check(len(hdr) == 21 and hdr[:13] == [i18n.tr(h) for h in H13], f"archive ({code}): 8 columns come after the 13 ({len(hdr)})")
        check(hdr[13] == i18n.tr("True direction (°)") or hdr[13] == "True direction (°)", f"archive ({code}): the direction block starts at column 14")
        if code == "en_US":
            check(open(res1["pdf_path"] + arch.BASIS_EXT, encoding="utf-8").read() != basis0
                  and hashlib.sha256(open(res1["pdf_path"], "rb").read()).hexdigest() != pdf_sha0,
                  "archive: the PDF report is rebuilt because a photo has new fields")
            pdf_sha1 = hashlib.sha256(open(res1["pdf_path"], "rb").read()).hexdigest()
        else:
            check(hashlib.sha256(open(res1["pdf_path"], "rb").read()).hexdigest() == pdf_sha1,
                  "archive: the same fields give the same PDF basis, so a rebuild keeps the sealed report")
    i18n.init("en_US")
finally:
    pqm.label = orig_label
    shutil.rmtree(work, ignore_errors=True)
    qapp.exitQgis()

print("ALL PASS" if not FAILS else "%d FAILED" % len(FAILS), flush=True)
os._exit(1 if FAILS else 0)
