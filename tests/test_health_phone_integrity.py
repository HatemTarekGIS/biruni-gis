r"""Task 08: office side of phone safety, sequence integrity, layer columns, and office phone options.

Covers:
- seq gaps per device (and incremental caching when new photos append)
- backwards counter / storage reset reported as warn (not bad), while out-of-order delivery is not flagged
- photos without seq (older phone pages) ignored
- mem / bd / orph / no-export-over-3d health rows + Presence persistence of new hs keys
- layer columns avg_best_m and avg_dur_s added to existing GeoPackages and populated by add_records
- PhotoServer.set_options called on start and whenever gps averaging or external maps option changes

Run:  engine\bin\python-qgis.bat tests\test_health_phone_integrity.py
"""
import json
import os
import shutil
import socket
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from qgis.core import (  # noqa: E402
    Qgis,
    QgsApplication,
    QgsField,
    QgsFields,
    QgsProject,
    QgsSettings,
    QgsVectorFileWriter,
    QgsVectorLayer,
)

work = tempfile.mkdtemp(prefix="biruni_t08_integrity_")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.path.join(work, "qgs_cfg")
app = QgsApplication([], True)
app.initQgis()

from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow  # noqa: E402

from biruni.field_photos import bundle, dock as fd, handover, server  # noqa: E402
from biruni.field_photos.presence import Presence  # noqa: E402
from biruni.health import Ctx, checks, run  # noqa: E402

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    server.PHOTO_PORT = _s.getsockname()[1]

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def row_by_id(rows, rid):
    return next((r for r in rows if r["id"] == rid), None)


def append_log(folder, recs):
    path = os.path.join(folder, server.LOG_NAME)
    with open(path, "a", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


try:
    cert_dir = os.path.join(work, "cert")
    photos_dir = os.path.join(work, "photos")
    os.makedirs(cert_dir, exist_ok=True)
    os.makedirs(photos_dir, exist_ok=True)
    now_s = 1765000000.0
    ctx = Ctx(get_setting={}.get, cert_folder=cert_dir, photos_folder=photos_dir, now=now_s)

    # ---- 1. Presence persistence + mem / bd / orph / no-export-over-3d health rows ----------------------------------
    pres = Presence(photos_dir)
    old_4d_ms = int((now_s - 4.2 * 86400) * 1000)
    old_1d_ms = int((now_s - 1.0 * 86400) * 1000)

    pres.note_hs({
        "d": "dev_mem_bd_orph",
        "n": "Nabil",
        "q": [2, 0, 0, 0],
        "old": old_4d_ms,
        "mem": 3,
        "bd": 2,
        "orph": 4,
        "ct": 12,
        "rv": 1,
        "ex": 0,
        "t": int(now_s * 1000),
    }, now=now_s)

    # Device with >3d waiting BUT has exported (ex > 0) -> no phone_no_export row
    pres.note_hs({
        "d": "dev_exported",
        "n": "Rami",
        "q": [1, 0, 0, 0],
        "old": old_4d_ms,
        "mem": 0,
        "bd": 0,
        "orph": 0,
        "ct": 8,
        "rv": 0,
        "ex": 2,
        "t": int(now_s * 1000),
    }, now=now_s)

    # Device with ex=0 but waiting < 3d -> no phone_no_export row
    pres.note_hs({
        "d": "dev_recent",
        "n": "Huda",
        "q": [1, 0, 0, 0],
        "old": old_1d_ms,
        "mem": 0,
        "bd": 0,
        "orph": 0,
        "ex": 0,
        "t": int(now_s * 1000),
    }, now=now_s)

    pres.save(force=True)

    # Verify reload from team_seen.json keeps all 6 new hs keys
    pres2 = Presence(photos_dir)
    reloaded = {r["dev"]: r for r in pres2.rows(now_s)}
    rn = reloaded.get("dev_mem_bd_orph") or {}
    check(
        rn.get("mem") == 3
        and rn.get("bd") == 2
        and rn.get("orph") == 4
        and rn.get("ct") == 12
        and rn.get("rv") == 1
        and rn.get("ex") == 0,
        f"Presence persists mem/bd/orph/ct/rv/ex across restart ({rn})",
    )

    rows = run(ctx)
    r_mem = row_by_id(rows, "phone_mem:dev_mem_bd_orph")
    r_bd = row_by_id(rows, "phone_damaged:dev_mem_bd_orph")
    r_orph = row_by_id(rows, "phone_orphans:dev_mem_bd_orph")
    r_noex = row_by_id(rows, "phone_no_export:dev_mem_bd_orph")

    check(
        r_mem is not None
        and r_mem["level"] == "bad"
        and r_mem["text"] == "3 photos on Nabil are held in memory only",
        f"mem > 0 emits critical row with exact message ({r_mem})",
    )
    check(
        r_bd is not None and r_bd["level"] == "warn" and "2" in r_bd["text"] and "Nabil" in r_bd["text"],
        f"bd > 0 emits warn row ({r_bd})",
    )
    check(
        r_orph is not None and r_orph["level"] == "warn" and "4" in r_orph["text"] and "Nabil" in r_orph["text"],
        f"orph > 0 emits warn row ({r_orph})",
    )
    check(
        r_noex is not None and r_noex["level"] == "warn" and "Nabil" in r_noex["text"],
        f"no export ever with items waiting > 3 days emits warn row ({r_noex})",
    )
    check(
        row_by_id(rows, "phone_no_export:dev_exported") is None
        and row_by_id(rows, "phone_mem:dev_exported") is None
        and row_by_id(rows, "phone_damaged:dev_exported") is None
        and row_by_id(rows, "phone_orphans:dev_exported") is None,
        "device with ex > 0 and zero mem/bd/orph emits no integrity warning rows",
    )
    check(
        row_by_id(rows, "phone_no_export:dev_recent") is None,
        "device with ex == 0 waiting <= 3 days does not emit no-export warning",
    )

    # ---- 2. Sequence gap detector, backwards counter, and ignoring photos without seq -------------------------------
    seq_dir = os.path.join(work, "seq_photos")
    os.makedirs(seq_dir, exist_ok=True)
    seq_ctx = Ctx(get_setting={}.get, cert_folder=cert_dir, photos_folder=seq_dir, now=now_s)

    # Older phone page: photos without seq are ignored completely
    append_log(seq_dir, [
        {"id": "legacy-0001", "photo": "a.jpg", "device_id": "dev_legacy", "surveyor": "Legacy", "taken": "2026-12-13T08:00:00+00:00"},
        {"id": "legacy-0002", "photo": "b.jpg", "device_id": "dev_legacy", "surveyor": "Legacy", "taken": "2026-12-13T08:01:00+00:00"},
    ])
    rows_legacy = run(seq_ctx)
    check(
        row_by_id(rows_legacy, "phone_seq_gap:dev_legacy") is None
        and row_by_id(rows_legacy, "phone_seq_reset:dev_legacy") is None,
        "photos without seq (older phone pages) are ignored",
    )

    # Device with seq gaps (1, 2, 5, 6 -> missing 3-4)
    append_log(seq_dir, [
        {"id": "gap-0001", "photo": "1.jpg", "device_id": "dev_gap", "surveyor": "Kareem", "taken": "2026-12-13T09:00:00+00:00", "seq": 1},
        {"id": "gap-0002", "photo": "2.jpg", "device_id": "dev_gap", "surveyor": "Kareem", "taken": "2026-12-13T09:01:00+00:00", "seq": 2},
        {"id": "gap-0005", "photo": "5.jpg", "device_id": "dev_gap", "surveyor": "Kareem", "taken": "2026-12-13T09:04:00+00:00", "seq": 5},
        {"id": "gap-0006", "photo": "6.jpg", "device_id": "dev_gap", "surveyor": "Kareem", "taken": "2026-12-13T09:05:00+00:00", "seq": 6},
    ])

    # Device with backwards counter (storage reset: 1, 2, 5 then later 1, 2)
    append_log(seq_dir, [
        {"id": "rst-0001", "photo": "r1.jpg", "device_id": "dev_reset", "surveyor": "Sami", "taken": "2026-12-13T09:00:00+00:00", "seq": 1},
        {"id": "rst-0002", "photo": "r2.jpg", "device_id": "dev_reset", "surveyor": "Sami", "taken": "2026-12-13T09:01:00+00:00", "seq": 2},
        {"id": "rst-0005", "photo": "r5.jpg", "device_id": "dev_reset", "surveyor": "Sami", "taken": "2026-12-13T09:02:00+00:00", "seq": 5},
        {"id": "rst-0006", "photo": "r6.jpg", "device_id": "dev_reset", "surveyor": "Sami", "taken": "2026-12-13T10:00:00+00:00", "seq": 1},
        {"id": "rst-0007", "photo": "r7.jpg", "device_id": "dev_reset", "surveyor": "Sami", "taken": "2026-12-13T10:01:00+00:00", "seq": 2},
    ])

    # Device with out-of-order network delivery (arrives 3, 1, 2 but taken timestamps are 1<2<3) -> neither gap nor reset
    append_log(seq_dir, [
        {"id": "ooo-0003", "photo": "o3.jpg", "device_id": "dev_ooo", "surveyor": "Laila", "taken": "2026-12-13T09:03:00+00:00", "seq": 3},
        {"id": "ooo-0001", "photo": "o1.jpg", "device_id": "dev_ooo", "surveyor": "Laila", "taken": "2026-12-13T09:01:00+00:00", "seq": 1},
        {"id": "ooo-0002", "photo": "o2.jpg", "device_id": "dev_ooo", "surveyor": "Laila", "taken": "2026-12-13T09:02:00+00:00", "seq": 2},
    ])

    rows_seq = run(seq_ctx)
    r_gap = row_by_id(rows_seq, "phone_seq_gap:dev_gap")
    r_gap_rst = row_by_id(rows_seq, "phone_seq_reset:dev_gap")
    check(
        r_gap is not None
        and r_gap["level"] == "warn"
        and r_gap["text"].startswith("2 photos from Kareem have not arrived (numbers 3-4)")
        and r_gap_rst is None,
        f"seq gap detected with exact message ({r_gap})",
    )

    r_rst = row_by_id(rows_seq, "phone_seq_reset:dev_reset")
    check(
        r_rst is not None and r_rst["level"] == "warn" and "Sami" in r_rst["text"],
        f"backwards counter reported as warning (not bad/error) ({r_rst})",
    )
    check(
        row_by_id(rows_seq, "phone_seq_gap:dev_ooo") is None
        and row_by_id(rows_seq, "phone_seq_reset:dev_ooo") is None,
        "out-of-order delivery sorted by taken time produces no false gap or reset",
    )

    # Incremental append: missing photos 3 and 4 arrive later -> cache updates and gap clears
    append_log(seq_dir, [
        {"id": "gap-0003", "photo": "3.jpg", "device_id": "dev_gap", "surveyor": "Kareem", "taken": "2026-12-13T09:02:00+00:00", "seq": 3},
    ])
    rows_seq2 = run(seq_ctx)
    r_gap2 = row_by_id(rows_seq2, "phone_seq_gap:dev_gap")
    check(
        r_gap2 is not None and r_gap2["text"].startswith("1 photos from Kareem have not arrived (numbers 4-4)"),
        f"incremental cache updates gap after seq 3 arrives ({r_gap2})",
    )
    append_log(seq_dir, [
        {"id": "gap-0004", "photo": "4.jpg", "device_id": "dev_gap", "surveyor": "Kareem", "taken": "2026-12-13T09:03:00+00:00", "seq": 4},
    ])
    rows_seq3 = run(seq_ctx)
    check(
        row_by_id(rows_seq3, "phone_seq_gap:dev_gap") is None,
        "gap clears completely once seq 4 arrives",
    )

    # ---- 3. Layer columns avg_best_m and avg_dur_s (including upgrading an existing GeoPackage) ---------------------
    field_names = [n for n, _t in fd.FIELDS]
    check(
        "avg_best_m" in field_names and "avg_dur_s" in field_names
        and field_names.index("avg_dur_s") == field_names.index("avg_best_m") + 1
        and field_names.index("avg_best_m") > field_names.index("job_item"),   # appended (location quality follows)
        f"dock.FIELDS appends avg_best_m and avg_dur_s ({field_names[-4:]})",
    )

    # Create an OLD GeoPackage missing avg_best_m and avg_dur_s, then add a record with avg_best and avg_dur
    old_gpkg = os.path.join(work, "legacy_field_photos.gpkg")
    old_fields = QgsFields()
    for n, t in fd.FIELDS:
        if n in ("avg_best_m", "avg_dur_s"):
            continue
        old_fields.append(QgsField(n, t))
    w_opts = QgsVectorFileWriter.SaveVectorOptions()
    w_opts.driverName = "GPKG"
    w_opts.layerName = fd.LAYER
    w = QgsVectorFileWriter.create(
        old_gpkg, old_fields, Qgis.WkbType.Point, fd.WGS84, QgsProject.instance().transformContext(), w_opts
    )
    del w
    lyr = QgsVectorLayer(f"{old_gpkg}|layername={fd.LAYER}", "Legacy", "ogr")
    check(
        lyr.isValid() and lyr.fields().indexOf("avg_best_m") < 0 and lyr.fields().indexOf("avg_dur_s") < 0,
        "pre-existing GeoPackage starts without avg_best_m and avg_dur_s",
    )

    added = fd.add_records(lyr, [{
        "id": "avg-photo-0001",
        "photo": os.path.join(work, "p1.jpg"),
        "taken": "2026-12-13T10:00:00+00:00",
        "lat": 30.0444,
        "lon": 31.2357,
        "acc": 3.5,
        "avg_n": 10,
        "avg_sd": 0.8,
        "avg_best": 1.6,
        "avg_dur": 19.4,
        "surveyor": "Nabil",
        "device_id": "dev_1",
    }])
    check(
        len(added) == 1
        and lyr.fields().indexOf("avg_best_m") >= 0
        and lyr.fields().indexOf("avg_dur_s") >= 0,
        "add_records adds missing avg_best_m and avg_dur_s columns to existing GeoPackage",
    )
    # Reopen from disk to verify persistence in the GeoPackage
    lyr_reopened = QgsVectorLayer(f"{old_gpkg}|layername={fd.LAYER}", "Reopened", "ogr")
    feats = list(lyr_reopened.getFeatures())
    check(
        len(feats) == 1
        and abs(float(feats[0]["avg_best_m"]) - 1.6) < 1e-6
        and abs(float(feats[0]["avg_dur_s"]) - 19.4) < 1e-6,
        f"avg_best_m and avg_dur_s are populated and persisted in GeoPackage ({feats[0]['avg_best_m'] if feats else None}, {feats[0]['avg_dur_s'] if feats else None})",
    )
    del lyr_reopened
    del lyr

    # ---- 4. Office options in FieldPhotosDock -> PhotoServer.set_options --------------------------------------------
    class _Bar:
        def pushWarning(self, *a):
            pass

        def pushSuccess(self, *a):
            pass

        def createMessage(self, title, text):
            from qgis.PyQt.QtWidgets import QHBoxLayout, QWidget

            w = QWidget()
            QHBoxLayout(w)
            w.text = text
            return w

        def pushWidget(self, *a):
            pass

    class _Iface:
        def __init__(self):
            self.mw = QMainWindow()
            self.canvas = QgsMapCanvas(self.mw)
            self.mw.setCentralWidget(self.canvas)

        def mainWindow(self):
            return self.mw

        def mapCanvas(self):
            return self.canvas

        def messageBar(self):
            return _Bar()

    class _Theme:
        def tokens(self):
            return {k: "#888888" for k in ("text", "text_dim", "accent", "panel", "border", "accent_text",
                                           "accent_hover", "mid", "icon")}

    class _Activity:
        def log(self, *a):
            pass

    class _Plugin:
        def __init__(self):
            self.iface = _Iface()
            self.theme = _Theme()
            self.activity = _Activity()
            self.toolbox = None

    dock_photos = os.path.join(work, "dock_photos")
    QgsSettings().setValue(fd.KEY + "folder", dock_photos)
    QgsSettings().setValue(fd.KEY + "mode", "local")
    QgsSettings().remove(fd.KEY + "gps-avg")
    QgsSettings().remove(fd.KEY + "nav-maps")

    plugin = _Plugin()
    d = fd.FieldPhotosDock(plugin)
    check(
        d.gps_avg_box.currentData() == "opt" and d.nav_maps_box.isChecked() is True,
        f"default phone options are gps.avg='opt' and nav=True (got {d.phone_options()})",
    )

    d.start()
    check(d.server is not None, "dock started server for set_options test")
    if d.server is not None:
        check(
            getattr(d.server, "_options", None) == {"nav": True, "gps": {"avg": "opt", "n": 10, "t": 20}},
            f"start() calls set_options with defaults ({getattr(d.server, '_options', None)})",
        )

        # Spy on set_options calls when controls change
        calls = []
        orig_set_options = d.server.set_options

        def _spy_set_options(opts):
            calls.append(opts)
            return orig_set_options(opts)

        d.server.set_options = _spy_set_options

        d.gps_avg_box.setCurrentIndex(d.gps_avg_box.findData("auto"))
        check(
            len(calls) == 1
            and calls[-1] == {"gps": {"avg": "auto", "n": 10, "t": 20}, "nav": True}
            and QgsSettings().value(fd.KEY + "gps-avg") == "auto",
            f"changing gps_avg_box to 'auto' calls set_options and saves to QgsSettings ({calls[-1] if calls else None})",
        )

        d.nav_maps_box.setChecked(False)
        check(
            len(calls) == 2
            and calls[-1] == {"gps": {"avg": "auto", "n": 10, "t": 20}, "nav": False}
            and QgsSettings().value(fd.KEY + "nav-maps", True, type=bool) is False,
            f"unchecking nav_maps_box calls set_options with nav=False and saves to QgsSettings ({calls[-1] if calls else None})",
        )

        d.gps_avg_box.setCurrentIndex(d.gps_avg_box.findData("req"))
        check(
            len(calls) == 3
            and calls[-1] == {"gps": {"avg": "req", "n": 10, "t": 20}, "nav": False}
            and json.loads(d.server.guide).get("opt") == {"nav": False, "gps": {"avg": "req", "n": 10, "t": 20}},
            f"changing gps_avg_box to 'req' updates guide.opt ({json.loads(d.server.guide).get('opt')})",
        )

        # Verify new dock instance restores persisted settings from QgsSettings
        d2 = fd.FieldPhotosDock(plugin)
        check(
            d2.gps_avg_box.currentData() == "req" and d2.nav_maps_box.isChecked() is False,
            f"new dock restores gps-avg='req' and nav-maps=False from QgsSettings ({d2.phone_options()})",
        )
        d2.close()

        # Also check mixed bundle import through FieldPhotosDock.import_bundle_files
        jpg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
        good_blob = handover.seal(
            d.server.handover.public,
            {"id": "dock-bfx-good01", "lat": 30.04, "lon": 31.23, "acc": 4.0, "t": int(now_s * 1000)},
            jpg,
        )
        other_hk = handover.HandoverKey(os.path.join(work, "other_cert"))
        other_blob = handover.seal(
            other_hk.public,
            {"id": "dock-bfx-other1", "lat": 30.05, "lon": 31.24, "acc": 4.0, "t": int(now_s * 1000)},
            jpg,
        )
        bfx_path = os.path.join(work, "mixed_dock.bfx")
        with open(bfx_path, "wb") as f:
            f.write(bundle.pack_one([("dock-bfx-good01", good_blob, 0), ("dock-bfx-other1", other_blob, 0)]))
        imp = d.import_bundle_files([bfx_path])
        check(
            imp["total"] == 2 and imp["imported"] == 1 and imp["unseal_failed"] == 1 and len(imp["refused"]) == 1,
            f"dock.import_bundle_files reports imported=1 and unseal_failed=1 for mixed bundle ({imp})",
        )

    d.stop()
    d.close()

finally:
    QgsProject.instance().clear()
    shutil.rmtree(work, ignore_errors=True)

app.exitQgis()
print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
