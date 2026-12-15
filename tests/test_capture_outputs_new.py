r"""Desktop outputs tests for GPS averaging, barcode rendering, and Excel formula-injection guard (Task 07).

Covers:
  - PDF caption line and "Position quality" table appear ONLY when photos have averaging;
  - "(not completed)" appears when `avg_ok` is False;
  - Spread is labeled as repeatability ("spread" / "Spread (m)"), never "accuracy";
  - Photos sheet appends 4 averaging columns after SHA, populated when averaged and empty when absent;
  - Formula-injection guard: `=HYPERLINK("x")`, `+1`, `@SUM(A1)`, `-2+3`, `\t=1+1`, `\r=1+1` in answers,
    notes, barcodes, titles, and the global archive index are stored as text (`data_type == "s"`,
    `quotePrefix is True`, no `<f>` formula nodes in sheet XML);
  - Numeric field value `-5` (and negative coordinates) stay numeric (`data_type == "n"`);
  - Barcode answer round-trips into PDF text (wrapped in LRI/PDI U+2066..U+2069 in model) and Excel plain text;
  - Arabic RTL report rendering with averaging + barcodes does not crash and seals cleanly.

Run:  engine\bin\python-qgis.bat tests\test_capture_outputs_new.py
"""
import os
import re
import shutil
import sys
import tempfile
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

import pypdf  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
from qgis.core import QgsApplication, QgsSettings  # noqa: E402
from qgis.PyQt.QtCore import QPointF  # noqa: E402
from qgis.PyQt.QtGui import QColor, QImage, QLinearGradient, QPainter  # noqa: E402

SETTINGS_DIR = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = SETTINGS_DIR
app = QgsApplication([], True)
app.initQgis()

from biruni import i18n  # noqa: E402
from biruni.field_photos import archive as arch  # noqa: E402
from biruni.field_photos import archive_xlsx as ax  # noqa: E402
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_report as cr  # noqa: E402
from biruni.field_photos import server as fs  # noqa: E402
from biruni.seal import core as seal_core  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def make_jpeg_bytes(c1="#1f4e79", c2="#2cc5b4", label="T"):
    img = QImage(320, 240, QImage.Format.Format_RGB32)
    p = QPainter(img)
    g = QLinearGradient(QPointF(0, 0), QPointF(320, 240))
    g.setColorAt(0.0, QColor(c1))
    g.setColorAt(1.0, QColor(c2))
    p.fillRect(0, 0, 320, 240, g)
    p.end()
    tmp = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
    tmp.close()
    try:
        img.save(tmp.name, "JPG", 85)
        with open(tmp.name, "rb") as rf:
            return rf.read()
    finally:
        try:
            os.remove(tmp.name)
        except OSError:
            pass


def extract_pdf_text(pdf_path):
    reader = pypdf.PdfReader(pdf_path)
    raw = "\n".join((pg.extract_text() or "") for pg in reader.pages)
    return re.sub(r"\s+", " ", raw).strip()


def xlsx_has_formula_tags(xlsx_path):
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        for name in zf.namelist():
            if name.startswith("xl/worksheets/") and name.endswith(".xml"):
                xml = zf.read(name).decode("utf-8", errors="replace")
                if "<f>" in xml or "<f " in xml:
                    return True
    return False


def make_test_schema():
    return cap.clean_schema({
        "id": "asset_audit",
        "rev": 1,
        "title": "Asset Audit",
        "job": [
            {"name": "job_no", "label": "Job number", "type": "text"},
            {"name": "client", "label": "Client", "type": "text"},
            {"name": "job_tag", "label": "Job QR", "type": "barcode"},
        ],
        "nodes": [
            {
                "id": "site",
                "label": "Site",
                "req": True,
                "photos": [1, 5],
                "q": [
                    {"name": "asset_code", "label": "Asset tag", "type": "barcode"},
                    {"name": "temp_c", "label": "Temperature", "type": "integer", "min": -50, "max": 80},
                    {"name": "formula_eq", "label": "Formula EQ", "type": "text"},
                    {"name": "formula_plus", "label": "Formula PLUS", "type": "text"},
                    {"name": "formula_at", "label": "Formula AT", "type": "text"},
                    {"name": "formula_minus", "label": "Formula MINUS", "type": "text"},
                ],
            },
            {
                "id": "corner",
                "label": "Corner marker",
                "req": True,
                "photos": [1, 5],
                "q": [
                    {"name": "marker_qr", "label": "Marker QR", "type": "barcode"},
                    {"name": "offset_m", "label": "Offset (m)", "type": "number", "min": -100, "max": 100},
                ],
            },
        ],
    })


work = tempfile.mkdtemp(prefix="biruni_outputs_new_")

try:
    i18n.init("en_US")
    seal_core.set_office("Biruni Survey Office")
    schema = make_test_schema()
    jpg_bytes = make_jpeg_bytes()

    # =========================================================================
    # 1. PDF without averaging: no caption line, no Position quality table
    # =========================================================================
    noavg_dir = os.path.join(work, "noavg")
    os.makedirs(noavg_dir, exist_ok=True)
    p_plain = os.path.join(noavg_dir, "ph-plain.jpg")
    with open(p_plain, "wb") as f:
        f.write(jpg_bytes)

    job_noavg = cap.new_job(
        schema,
        data={"job_no": "AUD-001", "client": "Acme", "job_tag": "JOB-QR-77"},
        title="Plain Site",
        job_id="JAUD0001",
    )
    rec_plain = [{
        "id": "ph-plain",
        "photo": p_plain,
        "lat": 24.7100,
        "lon": 46.6800,
        "acc": 3.5,
        "taken": "2026-12-13T10:00:00+03:00",
        "surveyor": "Sami",
        "cap": {"j": job_noavg["id"], "k": ":site", "pl": "Site", "ch": []},
    }]
    st_noavg = cap.merge_states([{
        "v": 1, "job": job_noavg["id"], "dev": "dev1", "by": "Sami", "rev": 1, "t": 1000, "s": job_noavg["s"],
        "inst": {},
        "ans": {":site": {"asset_code": ["TAG-PLAIN-01", 1000], "temp_c": [-5, 1000]}},
        "note": {}, "ph": {":site": ["ph-plain"]}, "skip": {}, "closed": 1000,
    }], schema)
    model_noavg = cr.report_model(job_noavg, st_noavg, rec_plain, folder=noavg_dir)
    planned_noavg = cr.plan_report_pages(model_noavg)
    stats_blocks_noavg = [kind for p in planned_noavg if p["kind"] == "stats" for kind, _ in p["blocks"]]

    check(
        model_noavg["photos"][0]["avg_caption"] == ""
        and "Averaged:" not in model_noavg["photos"][0]["caption"],
        "no averaging: photo caption omits averaging line",
    )
    check(
        model_noavg["stats"]["position_quality_rows"] == []
        and "position_quality" not in stats_blocks_noavg,
        "no averaging: Position quality section is omitted from model and planned pages",
    )
    pdf_noavg = os.path.join(noavg_dir, "noavg.pdf")
    cr.write_report(pdf_noavg, model_noavg, lang="en_US")
    txt_noavg = extract_pdf_text(pdf_noavg)
    check(
        "Position quality" not in txt_noavg and "Averaged:" not in txt_noavg,
        "no averaging: PDF text contains neither 'Position quality' nor 'Averaged:'",
    )

    # =========================================================================
    # 2. PDF with averaging (completed + not completed) & barcode LRI round-trip
    # =========================================================================
    avg_dir = os.path.join(work, "avg")
    os.makedirs(avg_dir, exist_ok=True)
    p1 = os.path.join(avg_dir, "ph-avg1.jpg")
    p2 = os.path.join(avg_dir, "ph-avg2.jpg")
    p3 = os.path.join(avg_dir, "ph-single.jpg")
    for fp in (p1, p2, p3):
        with open(fp, "wb") as f:
            f.write(jpg_bytes)

    job_avg = cap.new_job(
        schema,
        data={"job_no": "AUD-002", "client": "Beta Survey", "job_tag": "JOB-QR-9001"},
        title="Averaged Site",
        job_id="JAUD0002",
    )
    recs_avg = [
        {
            "id": "ph-avg1",
            "photo": p1,
            "lat": 24.712345,
            "lon": 46.681234,
            "acc": 1.8,
            "taken": "2026-12-13T10:15:00+03:00",
            "surveyor": "Sami",
            "avg_n": 12,
            "avg_sd": 0.6,
            "avg_best": 1.8,
            "avg_dur": 20,
            "avg_raw": 14,
            "avg_m": "a",
            "avg_ok": True,
            "cap": {"j": job_avg["id"], "k": ":site", "pl": "Site", "ch": []},
        },
        {
            "id": "ph-avg2",
            "photo": p2,
            "lat": -33.868820,
            "lon": 151.209290,
            "acc": 4.2,
            "taken": "2026-12-13T10:20:00+03:00",
            "surveyor": "Sami",
            "avg_n": 4,
            "avg_sd": 2.3,
            "avg_best": 4.2,
            "avg_dur": 7.5,
            "avg_raw": 5,
            "avg_m": "r",
            "avg_ok": False,
            "cap": {"j": job_avg["id"], "k": ":corner", "pl": "Corner marker", "ch": []},
        },
        {
            "id": "ph-single",
            "photo": p3,
            "lat": 24.713000,
            "lon": 46.682000,
            "acc": 5.0,
            "taken": "2026-12-13T10:25:00+03:00",
            "surveyor": "Sami",
            "cap": {"j": job_avg["id"], "k": ":corner", "pl": "Corner marker", "ch": []},
        },
    ]
    st_avg = cap.merge_states([{
        "v": 1, "job": job_avg["id"], "dev": "dev1", "by": "Sami", "rev": 2, "t": 2000, "s": job_avg["s"],
        "inst": {},
        "ans": {
            ":site": {
                "asset_code": ["BC-2026-XZ99", 2000],
                "temp_c": [-5, 2000],
            },
            ":corner": {
                "marker_qr": ["CRN-404-ALPHA", 2000],
                "offset_m": [-12.5, 2000],
            },
        },
        "note": {},
        "ph": {":site": ["ph-avg1"], ":corner": ["ph-avg2", "ph-single"]},
        "skip": {},
        "closed": 2000,
    }], schema)

    model_avg = cr.report_model(job_avg, st_avg, recs_avg, folder=avg_dir)
    ph_by_id = {p["id"]: p for p in model_avg["photos"]}

    check(
        ph_by_id["ph-avg1"]["avg_caption"] == "Averaged: 12 readings, spread ±0.6 m, best ±1.8 m, 20 s"
        and "(not completed)" not in ph_by_id["ph-avg1"]["avg_caption"],
        f"completed avg caption matches format: {ph_by_id['ph-avg1']['avg_caption']!r}",
    )
    check(
        ph_by_id["ph-avg2"]["avg_caption"] == "Averaged: 4 readings, spread ±2.3 m, best ±4.2 m, 7.5 s (not completed)",
        f"incomplete avg caption includes '(not completed)': {ph_by_id['ph-avg2']['avg_caption']!r}",
    )
    check(
        ph_by_id["ph-single"]["avg_caption"] == "",
        "non-averaged photo in mixed job has no averaging caption",
    )

    pq_rows = model_avg["stats"]["position_quality_rows"]
    check(
        len(pq_rows) == 2
        and pq_rows[0]["photo_id"] == "ph-avg1" and pq_rows[0]["mode"] == "Automatic (phone still)" and pq_rows[0]["completed"] is True
        and pq_rows[1]["photo_id"] == "ph-avg2" and pq_rows[1]["mode"] == "Required before the photo" and pq_rows[1]["completed"] is False,
        f"Position quality table includes only the 2 averaged photos with modes and completed flags: {pq_rows}",
    )

    # Barcode answers wrapped in LRI/PDI (U+2066..U+2069) in report model
    site_ans = dict(ph_by_id["ph-avg1"]["answers"])
    job_qr_q = next(q for q in model_avg["job_questions"] if q["name"] == "job_tag")
    check(
        site_ans.get("Asset tag") == f"{cr.LRI}BC-2026-XZ99{cr.PDI}"
        and job_qr_q["value"] == f"{cr.LRI}JOB-QR-9001{cr.PDI}",
        "barcode answers are isolated with LRI/PDI (U+2066..U+2069) in report_model",
    )

    pdf_avg = os.path.join(avg_dir, "avg_en.pdf")
    cr.write_report(pdf_avg, model_avg, lang="en_US")
    txt_avg = extract_pdf_text(pdf_avg)
    check(
        "Position quality" in txt_avg
        and "Spread (m)" in txt_avg
        and "Automatic (phone still)" in txt_avg
        and "Required before the photo" in txt_avg,
        "PDF text includes Position quality table with Spread (m) and modes",
    )
    check(
        "Averaged:" in txt_avg and "(not completed)" in txt_avg,
        "PDF text includes averaging caption and '(not completed)'",
    )
    check(
        "BC-2026-XZ99" in txt_avg and "CRN-404-ALPHA" in txt_avg and "JOB-QR-9001" in txt_avg,
        "barcode answers round-trip into generated PDF text",
    )

    # =========================================================================
    # 3. Full archive build: 4 Excel columns, formula-injection guard,
    #    numeric -5 preserved, barcode plain text in Excel & archive index
    # =========================================================================
    photo_folder = os.path.join(work, "store_photos")
    store = fs.PhotoStore(photo_folder)
    jstore = store.jobs

    evil_job = jstore.create(
        schema,
        data={
            "job_no": "=JOB-003",
            "client": "+Client Corp",
            "job_tag": "@JOB-QR-55",
        },
        title="-2+3 Evil Title",
        loc=[46.68, 24.71],
        to="=Surveyor",
        job_id="JSEC0001",
    )

    # Save 2 photos: one averaged, one NOT averaged
    store.save(
        {
            "id": "ph-sec-avg",
            "lat": -33.8688,
            "lon": 151.2093,
            "acc": 1.9,
            "t": 1765610000000,
            "surveyor": "=Surveyor",
            "by": "=Surveyor",
            "device_id": "dev_sec",
            "note": "=HYPERLINK(\"http://evil.invalid\")",
            "avg_n": 10,
            "avg_sd": 0.7,
            "avg_best": 1.9,
            "avg_dur": 20,
            "avg_m": "m",
            "avg_ok": True,
            "cap": {"j": evil_job["id"], "k": ":site", "pl": "Site", "ch": []},
        },
        jpg_bytes,
    )
    store.save(
        {
            "id": "ph-sec-plain",
            "lat": 24.7105,
            "lon": 46.6805,
            "acc": 4.5,
            "t": 1765610060000,
            "surveyor": "+Another",
            "by": "+Another",
            "device_id": "dev_sec",
            "note": "\t=1+1",
            "cap": {"j": evil_job["id"], "k": ":corner", "pl": "Corner marker", "ch": []},
        },
        make_jpeg_bytes("#2b580c", "#639a67", "P2"),
    )

    st_evil = {
        "v": 1, "job": evil_job["id"], "dev": "dev_sec", "by": "=Surveyor", "rev": 1, "t": 3000, "s": evil_job["s"],
        "inst": {},
        "ans": {
            ":site": {
                "asset_code": ["=HYPERLINK(\"x\")", 3000],
                "temp_c": [-5, 3000],
                "formula_eq": ["=HYPERLINK(\"x\")", 3000],
                "formula_plus": ["+1", 3000],
                "formula_at": ["@SUM(A1)", 3000],
                "formula_minus": ["-2+3", 3000],
            },
            ":corner": {
                "marker_qr": ["QR-PLAIN-2026", 3000],
                "offset_m": [-5, 3000],
            },
        },
        "note": {
            ":site": ["\r=CMD()", 3000],
        },
        "ph": {":site": ["ph-sec-avg"], ":corner": ["ph-sec-plain"]},
        "skip": {},
        "closed": 3000,
    }
    jstore.take_state(evil_job["id"], "dev_sec", st_evil, item_id="js1-sec")

    res = arch.build_job_archive(jstore, evil_job["id"], ledger=store.ledger)
    xlsx_path = res["xlsx_path"]
    index_path = res["index_path"]

    check(
        not xlsx_has_formula_tags(xlsx_path),
        "job workbook XML contains zero <f> formula nodes",
    )
    check(
        not xlsx_has_formula_tags(index_path),
        "global archive index XML contains zero <f> formula nodes",
    )

    wb = load_workbook(xlsx_path, data_only=False)

    # Sheet 1: Job data — formula triggers in job_no, client, title, surveyor, job_tag
    ws_job = wb[wb.sheetnames[0]]
    job_cells = {
        ws_job.cell(row=r, column=1).value: ws_job.cell(row=r, column=2)
        for r in range(2, ws_job.max_row + 1)
    }
    check(
        job_cells["Job number"].data_type == "s" and job_cells["Job number"].quotePrefix is True
        and job_cells["Client / owner"].data_type == "s" and job_cells["Client / owner"].quotePrefix is True
        and job_cells["Job title:"].data_type == "s" and job_cells["Job title:"].quotePrefix is True
        and job_cells["Job QR"].data_type == "s" and job_cells["Job QR"].quotePrefix is True
        and cr.LRI not in str(job_cells["Job QR"].value),
        "job data sheet guards formula triggers as text with quotePrefix and strips LRI/PDI from barcode",
    )

    # Sheet 2: Items — check all 4 formula-injection payloads + barcode plain text + numeric -5
    ws_items = wb[wb.sheetnames[1]]
    item_hdrs = [ws_items.cell(row=1, column=c).value for c in range(1, ws_items.max_column + 1)]
    col_of = {h: idx + 1 for idx, h in enumerate(item_hdrs)}

    # Row 2 = Site, Row 3 = Corner marker
    site_row = 2
    corner_row = 3
    for hdr, expected in (
        ("Asset tag", '=HYPERLINK("x")'),
        ("Formula EQ", '=HYPERLINK("x")'),
        ("Formula PLUS", "+1"),
        ("Formula AT", "@SUM(A1)"),
        ("Formula MINUS", "-2+3"),
    ):
        cell = ws_items.cell(row=site_row, column=col_of[hdr])
        check(
            cell.data_type == "s" and cell.quotePrefix is True and cell.value == expected,
            f"Items sheet guards {hdr}={expected!r} as text (data_type={cell.data_type}, quotePrefix={cell.quotePrefix})",
        )

    # Numeric -5 stays numeric (data_type == 'n')
    c_temp = ws_items.cell(row=site_row, column=col_of["Temperature"])
    c_offset = ws_items.cell(row=corner_row, column=col_of["Offset (m)"])
    check(
        c_temp.data_type == "n" and c_temp.value == -5 and c_temp.quotePrefix is False,
        f"numeric integer field -5 stays numeric (data_type={c_temp.data_type}, value={c_temp.value!r})",
    )
    check(
        c_offset.data_type == "n" and c_offset.value == -5 and c_offset.quotePrefix is False,
        f"numeric float field -5 stays numeric (data_type={c_offset.data_type}, value={c_offset.value!r})",
    )

    # Plain barcode in Items sheet (no LRI/PDI)
    c_qr = ws_items.cell(row=corner_row, column=col_of["Marker QR"])
    check(
        c_qr.data_type == "s" and c_qr.value == "QR-PLAIN-2026"
        and cr.LRI not in c_qr.value and cr.PDI not in c_qr.value,
        f"barcode answer round-trips as plain text in Excel Items sheet ({c_qr.value!r})",
    )

    # Sheet 3: Photos — 4 new columns after SHA (cols 10..13), populated vs empty, negative lat stays numeric, note guarded
    ws_photos = wb[wb.sheetnames[2]]
    photo_hdrs = [ws_photos.cell(row=1, column=c).value for c in range(1, ws_photos.max_column + 1)]
    check(
        photo_hdrs[8:] == [
            "Original SHA-256",
            "Averaged readings",
            "Spread (m)",
            "Best accuracy (m)",
            "Averaging duration (s)",
        ],
        f"Photos sheet appends 4 averaging columns after SHA: {photo_hdrs[8:]}",
    )

    # Row 2 = averaged photo (ph-sec-avg), Row 3 = non-averaged photo (ph-sec-plain)
    avg_vals = [ws_photos.cell(row=2, column=c).value for c in (10, 11, 12, 13)]
    plain_vals = [ws_photos.cell(row=3, column=c).value for c in (10, 11, 12, 13)]
    check(
        avg_vals == [10, 0.7, 1.9, 20],
        f"Photos sheet writes averaging values for averaged photo: {avg_vals}",
    )
    check(
        plain_vals == [None, None, None, None],
        f"Photos sheet leaves 4 averaging columns empty when not averaged: {plain_vals}",
    )

    c_lat = ws_photos.cell(row=2, column=3)
    c_note1 = ws_photos.cell(row=2, column=7)
    c_note2 = ws_photos.cell(row=3, column=7)
    c_ans2 = ws_photos.cell(row=3, column=8)
    check(
        c_lat.data_type == "n" and abs(c_lat.value - (-33.8688)) < 1e-6,
        f"negative latitude stays numeric in Photos sheet ({c_lat.value!r})",
    )
    check(
        c_note1.data_type == "s" and c_note1.quotePrefix is True
        and c_note2.data_type == "s" and c_note2.quotePrefix is True,
        "formula-trigger notes (including leading tab/CR) are guarded in Photos sheet",
    )
    check(
        "QR-PLAIN-2026" in (c_ans2.value or "")
        and cr.LRI not in (c_ans2.value or "") and cr.PDI not in (c_ans2.value or ""),
        f"barcode answer appears as plain text in Photos sheet Answers column ({c_ans2.value!r})",
    )

    # Sheet 4: Stats — negative sum (-5) stays numeric
    ws_stats = wb[wb.sheetnames[3]]
    neg_sums = [
        ws_stats.cell(row=r, column=3)
        for r in range(2, ws_stats.max_row + 1)
        if ws_stats.cell(row=r, column=1).value == "Sums and averages"
    ]
    check(
        len(neg_sums) >= 2 and all(c.data_type == "n" and c.value == -5 for c in neg_sums),
        "Stats sheet preserves numeric -5 sums as numbers",
    )
    wb.close()

    # Global archive index: formula triggers guarded and round-trip cleanly via read_global_index
    wb_idx = load_workbook(index_path, data_only=False)
    ws_idx = wb_idx.active
    for col_i, label in ((1, "code"), (2, "title"), (3, "client"), (7, "surveyors")):
        ic = ws_idx.cell(row=2, column=col_i)
        check(
            ic.data_type == "s" and ic.quotePrefix is True,
            f"global archive index guards {label}={ic.value!r} as text (data_type={ic.data_type}, qp={ic.quotePrefix})",
        )
    wb_idx.close()

    idx_rows = ax.read_global_index(index_path)
    check(
        len(idx_rows) == 1
        and idx_rows[0]["code"] == "=JOB-003"
        and idx_rows[0]["title"] == "-2+3 Evil Title"
        and idx_rows[0]["client"] == "+Client Corp",
        f"read_global_index round-trips guarded values losslessly: {idx_rows}",
    )

    # Direct write_job_xlsx test for tab and CR triggers in Answers
    direct_xlsx = os.path.join(work, "direct_ctrl.xlsx")
    ax.write_job_xlsx(
        direct_xlsx,
        job_avg,
        model_avg,
        [{
            "archive_name": "p1.jpg",
            "path_label": "Site",
            "lat": -10.5,
            "lon": -20.5,
            "acc": 2.0,
            "time": "2026-12-13 10:00:00",
            "note": "\t+cmd",
            "answers": "\r@SUM(A1)",
            "orig_sha": "abc",
        }],
    )
    wb_d = load_workbook(direct_xlsx, data_only=False)
    ws_dp = wb_d[wb_d.sheetnames[2]]
    check(
        ws_dp.cell(2, 7).data_type == "s" and ws_dp.cell(2, 7).quotePrefix is True
        and ws_dp.cell(2, 8).data_type == "s" and ws_dp.cell(2, 8).quotePrefix is True
        and ws_dp.cell(2, 3).data_type == "n" and ws_dp.cell(2, 4).data_type == "n",
        "tab and CR trigger strings guarded while negative coordinates remain numeric",
    )
    wb_d.close()

    # =========================================================================
    # 4. Arabic RTL report rendering with averaging + barcode does not crash
    # =========================================================================
    i18n.init("ar")
    model_ar = cr.report_model(job_avg, st_avg, recs_avg, folder=avg_dir)
    pdf_ar = os.path.join(avg_dir, "avg_ar.pdf")
    res_ar = cr.write_report(pdf_ar, model_ar, lang="ar")
    png_ar_stats = os.path.join(avg_dir, "avg_ar_stats.png")
    png_ar_photos = os.path.join(avg_dir, "avg_ar_photos.png")
    planned_ar = cr.plan_report_pages(model_ar)
    stats_idx = next(i for i, p in enumerate(planned_ar) if p["kind"] == "stats")
    photos_idx = next(i for i, p in enumerate(planned_ar) if p["kind"] == "photos")
    cr.render_report_page_png(png_ar_stats, model_ar, page_index=stats_idx, lang="ar")
    cr.render_report_page_png(png_ar_photos, model_ar, page_index=photos_idx, lang="ar")

    check(
        os.path.isfile(pdf_ar) and os.path.getsize(pdf_ar) > 5000
        and res_ar["pages"] >= 4
        and seal_core.check_file(pdf_ar)[0] == seal_core.UNCHANGED
        and os.path.isfile(png_ar_stats) and os.path.isfile(png_ar_photos),
        f"Arabic RTL report with averaging and barcodes renders and seals cleanly ({res_ar['pages']} pages)",
    )
    txt_ar = extract_pdf_text(pdf_ar)
    check(
        "BC-2026-XZ99" in txt_ar and "CRN-404-ALPHA" in txt_ar,
        "Arabic RTL PDF preserves barcode text intact",
    )

finally:
    i18n.init("en_US")
    QgsSettings().remove(arch.ARCHIVE_SETTING_KEY)
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(SETTINGS_DIR, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
app.exitQgis()
sys.exit(1 if failures else 0)
