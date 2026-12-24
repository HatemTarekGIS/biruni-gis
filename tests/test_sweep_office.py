r"""Sweep of review 12-24, part 1: Light Sync, the raster of a map service, the emergency sheet, the ModelBuilder
import and its report, the health rows and the phone on the GPS port (L10-06 to L10-16).

Run:  engine\bin\python-qgis.bat tests\test_sweep_office.py
"""
import os
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-sweep-office-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsColorRampShader, QgsCoordinateReferenceSystem, QgsProject,  # noqa: E402
                       QgsRasterLayer, QgsRasterShader, QgsSingleBandPseudoColorRenderer)
from qgis.PyQt.QtGui import QColor  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def case(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check(False, f"{fn.__name__}: {type(e).__name__}: {e}")


work = tempfile.mkdtemp(prefix="biruni كنس ")


# ---- Light Sync ---------------------------------------------------------------------------------------------------
def light_speed_change():
    from biruni.lightsync import frames

    data = os.urandom(30_000)
    slow, fast = frames.Sender(data, 380), frames.Sender(data, 1600)
    rx = frames.Receiver()
    for i in range(20):
        rx.feed(slow.frame(i))
    for i in range(200):          # the sender changed its speed: only the new transfer is on the screen now
        if rx.feed(fast.frame(i)):
            break
    check(rx.result == data, "a changed speed makes the receiver start again")
    a, b = frames.Sender(os.urandom(50_000), 1000), frames.Sender(os.urandom(50_000), 1000)
    rx = frames.Receiver()
    for i in range(200):          # two screens in view, turn by turn: the first transfer is kept
        rx.feed(a.frame(i))
        rx.feed(b.frame(i))
        if rx.result is not None:
            break
    check(rx.result == a.data, "a second screen in view does not take the receiver away")


def light_sealed_header():
    import hashlib
    import json
    import struct
    import zlib

    from biruni.lightsync import files
    from biruni.secure import crypto

    content = b"owner list " * 500
    packed = files.pack("salaries 2026.xlsx", content, "correct horse")
    check(b"salaries" not in packed and hashlib.sha256(content).hexdigest().encode() not in packed
          and str(len(content)).encode() not in packed, "a sealed transfer shows no name, size or checksum")
    check(files.sealed(packed) and files.unpack(packed, "correct horse") == ("salaries 2026.xlsx", content),
          "and still opens with its passphrase")
    for bad in (None, "wrong"):
        try:
            files.unpack(packed, bad)
            check(False, "a sealed file needs its passphrase")
        except files.FileError as e:
            check(str(e) == "passphrase", f"a sealed file needs its passphrase ({bad})")
    # a file sealed by Biruni 0.6.5 (BLF2: the header in clear, tied to the body) still opens
    kdf = crypto.new_kdf()
    head = json.dumps({"name": "old.txt", "size": 3, "sha256": hashlib.sha256(b"old").hexdigest(), "kdf": kdf},
                      sort_keys=True, separators=(",", ":")).encode()
    prefix = b"BLF2" + struct.pack(">I", len(head)) + head
    old = prefix + crypto.seal(crypto.derive("pw", kdf), b"old", prefix, compress=True)
    check(files.unpack(old, "pw") == ("old.txt", b"old"), "a BLF2 file of an older version opens")
    plain = files.pack("a.txt", b"x" * 100)
    check(plain[:4] == b"BLF1" and zlib is not None and files.unpack(plain) == ("a.txt", b"x" * 100),
          "a file without a passphrase keeps the old format")


def light_big_file_size():
    from biruni.lightsync import frames, ui

    p = os.path.join(work, "big.bin")
    with open(p, "wb") as f:
        f.truncate(20 * 2**20)
    said, asked = [], []

    class Dlg:
        def __init__(self, parent):
            from types import SimpleNamespace

            self.path = SimpleNamespace(text=lambda: p)
            self.seal = SimpleNamespace(isChecked=lambda: True)

    old = ui.SendFileDialog, ui.run_dialog, ui.QMessageBox.warning, ui._Passphrase
    ui.SendFileDialog, ui.run_dialog = Dlg, lambda d: ui.QDialog.DialogCode.Accepted
    ui.QMessageBox.warning = staticmethod(lambda *a: said.append(a[2]))
    ui._Passphrase = lambda *a, **k: asked.append(1)
    try:
        from types import SimpleNamespace

        ui.send_file_ui(SimpleNamespace(iface=SimpleNamespace(mainWindow=lambda: None)))
    finally:
        ui.SendFileDialog, ui.run_dialog, ui.QMessageBox.warning, ui._Passphrase = old
    check(not asked and len(said) == 1 and "20.00" in said[0],
          f"a file too large is refused with its real size, before a passphrase is asked: {said}")
    check(frames.MAX_PAYLOAD == 8 * 2**20, "the limit is unchanged")


# ---- the raster of a map service ------------------------------------------------------------------------------------
def _colours(layer):
    """Every opaque pixel colour of the deepest tiles of ``layer`` published as a map-service raster."""
    import sqlite3

    import numpy as np
    from osgeo import gdal

    from biruni.mapservice import core
    from biruni.share import pmtiles as pm

    got = {}
    real = pm.write

    def keep(path, tiles, **kw):
        got.update(tiles)
        return real(path, tiles, **kw)

    pm.write = keep
    tmp = tempfile.mkdtemp(dir=work)
    try:
        core._raster(layer, os.path.join(tmp, "r.pmtiles"), tmp)
    finally:
        pm.write = real
    assert got and sqlite3 is not None
    zmax = max(k[0] for k in got)
    cols = []
    for k, data in got.items():
        if k[0] != zmax:
            continue
        gdal.FileFromMemBuffer("/vsimem/sweep_tile.png", data)
        ds = gdal.Open("/vsimem/sweep_tile.png")
        a = ds.ReadAsArray()
        ds = None
        gdal.Unlink("/vsimem/sweep_tile.png")
        if a.ndim == 2:
            a = a[None]
        alpha = a[-1] if a.shape[0] in (2, 4) else np.full(a.shape[1:], 255)
        rgb = a[:3] if a.shape[0] >= 3 else np.repeat(a[:1], 3, axis=0)
        cols.append(rgb[:, alpha == 255].T)
    return np.concatenate(cols)


def _raster(name, crs, gt, data, gtype):
    from osgeo import gdal, osr

    p = os.path.join(work, name)
    ds = gdal.GetDriverByName("GTiff").Create(p, data.shape[1], data.shape[0], 1, gtype)
    ds.SetGeoTransform(gt)
    if crs:
        sr = osr.SpatialReference()
        sr.ImportFromEPSG(crs)
        ds.SetProjection(sr.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(data)
    ds = None
    lyr = QgsRasterLayer(p, "dem", "gdal")
    assert lyr.isValid()
    return lyr


def _ramp(lyr, lo, hi):
    fn = QgsColorRampShader(lo, hi)
    fn.setColorRampType(QgsColorRampShader.Type.Interpolated)
    fn.setColorRampItemList([QgsColorRampShader.ColorRampItem(lo, QColor(0, 0, 255)),
                             QgsColorRampShader.ColorRampItem(hi, QColor(255, 0, 0))])
    sh = QgsRasterShader()
    sh.setRasterShaderFunction(fn)
    lyr.setRenderer(QgsSingleBandPseudoColorRenderer(lyr.dataProvider(), 1, sh))


def service_raster_style():
    import numpy as np
    from osgeo import gdal

    data = np.tile(np.linspace(-20, 1500, 120, dtype="float32"), (120, 1))
    lyr = _raster("dem.tif", 32638, (500000, 10, 0, 2701200, 0, -10), data, gdal.GDT_Float32)
    _ramp(lyr, -20, 1500)
    c = _colours(lyr)
    white = float((c.min(axis=1) >= 250).mean())
    check(white < 0.05, f"a DEM is not published as white ({white:.0%} white)")
    check(((c[:, 2] > 180) & (c[:, 0] < 80)).any() and ((c[:, 0] > 180) & (c[:, 2] < 80)).any()
          and (np.abs(c[:, 1].astype(int)) < 40).mean() > 0.9, "the colour ramp of the layer is what is published")


def service_raster_assigned_crs():
    """A CRS the user gave the layer in its properties is the one the tiles are placed with."""
    import numpy as np
    from osgeo import gdal

    data = np.full((60, 60), 100, dtype="uint8")
    lyr = _raster("nocrs.tif", None, (500000, 10, 0, 2700600, 0, -10), data, gdal.GDT_Byte)
    lyr.setCrs(QgsCoordinateReferenceSystem("EPSG:32638"))
    from biruni.mapservice import core

    tmp = tempfile.mkdtemp(dir=work)
    got = core._raster(lyr, os.path.join(tmp, "r.pmtiles"), tmp)
    b = got["bounds"]
    check(44 < b[0] < 46 and 24 < b[1] < 25 and 0 < b[2] - b[0] < 0.1, f"placed by the layer's CRS: {b}")
    from biruni.share import pmtiles as pm

    rd = pm.Reader(os.path.join(tmp, "r.pmtiles"))
    hdr = rd.header if not callable(rd.header) else rd.header()
    check(hdr["max_zoom"] >= 13, f"with tiles at the raster's own detail (z {hdr['max_zoom']})")


# ---- the emergency sheet --------------------------------------------------------------------------------------------
def runbook_direction():
    from biruni.health import runbook
    from biruni.survey import report_pdf

    seen = []
    real = report_pdf._Pen.text

    def spy(self, x, y, w, h, s, size=9.0, bold=False, align="right", color=report_pdf.INK, rtl=True, wrap=True):
        seen.append((x, str(s), align, rtl))

    report_pdf._Pen.text = spy
    model = {"org": "Office", "made": "2026-12-24", "pc": "PC", "backup_where": "safe", "backup_holder": "A",
             "holders": ["B"], "drive_owner": "C", "cf_owner": "D", "domain_owner": "E", "steps": ["1. one", "2. two"]}
    old = runbook.is_rtl if hasattr(runbook, "is_rtl") else None
    try:
        from qgis.PyQt.QtGui import QImage, QPainter

        for rtl in (False, True):
            seen.clear()
            runbook.is_rtl = lambda rtl=rtl: rtl
            img = QImage(900, 1273, QImage.Format.Format_RGB32)
            p = QPainter(img)
            runbook.draw_runbook(p, model, 900 / 210)
            p.end()
            step = next(t for t in seen if t[1] == "1. one")
            item = next(t for t in seen if t[1] == "Who holds the key backup" or t[1] == "A")
            label = next(t for t in seen if t[1] == "Google Drive")
            value = next(t for t in seen if t[1] == "C")
            check(step[3] is rtl and step[2] == ("right" if rtl else "left") and item[3] is rtl,
                  f"the text of the sheet runs {'right to left' if rtl else 'left to right'}")
            check((label[0] > value[0]) is rtl, "and the first column is on the side the language starts from")
    finally:
        report_pdf._Pen.text = real
        if old is not None:
            runbook.is_rtl = old


# ---- ModelBuilder import and reports ----------------------------------------------------------------------------------
def models_keep_hand_fixes():
    from qgis.core import QgsProcessingModelAlgorithm, QgsProcessingModelParameter, QgsProcessingParameterString

    from biruni.migrate import modelbuilder as mb

    def conv(name, title="Flow", extra=None):
        m = QgsProcessingModelAlgorithm(title, "Imported", "")
        m.setVariables({mb.MARKER: os.path.join(work, "box.atbx")})
        for p in ["a"] + ([extra] if extra else []):
            m.addModelParameter(QgsProcessingParameterString(p, p), QgsProcessingModelParameter(p))
        c = mb.Conversion(toolbox=os.path.join(work, "box.atbx"), model=name, title=title)
        c.algorithm = m
        return c

    d = tempfile.mkdtemp(dir=work)
    first = mb.save_model(conv("Flow1"), d)
    second = mb.save_model(conv("Flow2"), d)
    check(first != second and len([n for n in os.listdir(d) if n.endswith(".model3")]) == 2,
          "two models with one title are two files")
    check(mb.save_model(conv("Flow1"), d) == first and not [n for n in os.listdir(d) if n.endswith(".bak")],
          "an unchanged model is imported again over itself, nothing to keep")
    mine = QgsProcessingModelAlgorithm()
    assert mine.fromFile(first)
    mine.addModelParameter(QgsProcessingParameterString("my_fix", "my_fix"), QgsProcessingModelParameter("my_fix"))
    assert mine.toFile(first)
    again = conv("Flow1")
    check(mb.save_model(again, d) == first, "the new import takes the model's place")
    kept = [n for n in os.listdir(d) if n.endswith(".bak")]
    back = QgsProcessingModelAlgorithm()
    check(len(kept) == 1 and back.fromFile(os.path.join(d, kept[0]))
          and back.parameterDefinition("my_fix") is not None, f"and the file with the hand fixes is kept: {kept}")
    check(any(kept[0] in w for w in again.warnings), "the report says where it is")


def reports_that_cannot_be_written():
    from biruni.migrate import dialog, report

    said = []
    old = dialog.QMessageBox.warning, report.write_excel, report.write_html
    dialog.QMessageBox.warning = staticmethod(lambda *a: said.append(a[2]))

    def busy(*_a):
        raise PermissionError(13, "in use", "x")

    report.write_excel = report.write_html = busy
    try:
        class D:
            _write_report = dialog.MigrateDialog._write_report
            result = object()

            def _ask_path(self, *a):
                return os.path.join(work, "r.out")

        for fn in (dialog.MigrateDialog.export_excel, dialog.MigrateDialog.export_html):
            check(fn(D()) is None, "a report that is open elsewhere is not reported as saved")
        check(len(said) == 2, f"the user is told in words: {said}")
    finally:
        dialog.QMessageBox.warning, report.write_excel, report.write_html = old


def model_that_cannot_be_saved():
    from biruni.migrate import modelbuilder as mb

    class Box:
        title = "b"
        models = ["one"]

    def one(info, path, group=None):
        c = mb.Conversion(toolbox=path, model=info, title=info)
        c.algorithm = object()
        return c

    def cannot(conv, folder):
        raise PermissionError(13, "denied", folder)

    old = mb.read_toolbox, mb.convert_model, mb.save_model
    mb.read_toolbox, mb.convert_model, mb.save_model = (lambda p: Box()), one, cannot
    try:
        convs = mb.convert_toolbox("x.atbx", folder=work)
        check(convs[0].error and not convs[0].file, f"a model that was not saved is reported: {convs[0].error}")
    finally:
        mb.read_toolbox, mb.convert_model, mb.save_model = old


# ---- health rows ------------------------------------------------------------------------------------------------------
def health_group_in_words():
    from biruni.health import checks

    def boom(_ctx):
        raise ValueError("x")

    boom.check_group = "Keys and copies"
    old = list(checks._CHECKS), checks.tr
    checks._CHECKS[:] = [(1, boom)]
    checks.tr = lambda s: "«" + s + "»"
    try:
        rows = checks.run(None)
        check(rows[0]["group"] == "«Keys and copies»", f"the group of a failed check is translated: {rows[0]['group']}")
    finally:
        checks._CHECKS[:], checks.tr = old[0], old[1]


def health_same_second_burst():
    from biruni.health import checks

    got = checks._analyze_device_seqs({"a": (0, 100.0, 5), "c": (1, 101.0, 7), "b": (2, 101.0, 6)})
    check(got["reset"] is None and got["gap_count"] == 0, f"a same-second burst out of order is no reset: {got}")
    got = checks._analyze_device_seqs({"a": (0, 100.0, 50), "b": (1, 200.0, 1)})
    check(got["reset"] == (50, 1), "a counter that really went back is still found")


# ---- the phone on the GPS port ----------------------------------------------------------------------------------------
def gps_phone_reconnects():
    import time

    from qgis.PyQt.QtNetwork import QHostAddress, QTcpServer, QTcpSocket

    from biruni.gps import source as gs

    src = gs.NmeaSource()
    src._server = QTcpServer()
    assert src._server.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), 0)
    src._server.newConnection.connect(src._accept)
    port = src._server.serverPort()

    def pump(cond, secs=3.0):
        t = time.time()
        while time.time() - t < secs and not cond():
            app.processEvents()
            time.sleep(0.01)
        return cond()

    a, b = QTcpSocket(), QTcpSocket()
    a.connectToHost("127.0.0.1", port)
    pump(lambda: len(src._clients) == 1)
    src._clients[0].heard -= 60                  # nothing from it for a minute
    b.connectToHost("127.0.0.1", port)          # the same phone again; the old socket was never closed
    pump(lambda: a.state() == QTcpSocket.SocketState.UnconnectedState, 1.5)
    before = src.bytes
    b.write(b"$GPGGA,120000,2400.0,N,04500.0,E,1,08,1.0,600.0,M,0.0,M,,*00\r\n")
    check(pump(lambda: src.bytes > before) and len(src._clients) == 1
          and b.state() == QTcpSocket.SocketState.ConnectedState,
          "a phone that comes back takes its own old place")
    src._server.close()


for fn in (light_speed_change, light_sealed_header, light_big_file_size, service_raster_style,
           service_raster_assigned_crs, runbook_direction, models_keep_hand_fixes, reports_that_cannot_be_written,
           model_that_cannot_be_saved, health_group_in_words, health_same_second_burst, gps_phone_reconnects):
    print(f"== {fn.__name__}", flush=True)
    QgsProject.instance().removeAllMapLayers()
    case(fn)

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED: " + "; ".join(failures)))
app.exitQgis()
sys.exit(1 if failures else 0)
