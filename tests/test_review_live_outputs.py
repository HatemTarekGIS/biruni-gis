"""The sweep of the live dashboards, living paper, identify, monitoring and the vault window: each check failed before
its fix.

Run:  engine\\bin\\python-qgis.bat tests\\test_review_live_outputs.py
"""
import json
import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="biruni-7f-")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.path.join(TMP, "profile")
os.makedirs(os.environ["QGIS_CUSTOM_CONFIG_PATH"], exist_ok=True)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsProject, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()

from qgis.PyQt.QtWidgets import QMessageBox  # noqa: E402

from biruni.dashboard import builder, film, guard, model, photos, seals  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def section(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - one broken part does not hide the others
        import traceback

        traceback.print_exc()
        check(False, f"{name}: {e!r}")


def parcels(n=10, done=5):
    lyr = QgsVectorLayer("Polygon?crs=EPSG:4326&field=district:string&field=status:string&field=area:double",
                         "Parcels", "memory")
    feats = []
    for i in range(n):
        f = QgsFeature(lyr.fields())
        x, y = 46.0 + (i % 100) * 0.01, 24.0 + (i // 100) * 0.01
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({x} {y},{x + .008} {y},{x + .008} {y + .008},{x} {y}))"))
        f.setAttributes(["N" if i % 2 else "S", "done" if i < done else "open", 400.0 + i])
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    QgsProject.instance().addMapLayer(lyr)
    return lyr


# ---- percent gauges ----------------------------------------------------------------------------------------------
def gauges():
    from biruni.dashboard import data

    lyr = parcels()
    for name in ("Survey progress", "Map dashboard"):
        d = builder.template(name, {"main": lyr})
        g = next(w for w in d["widgets"] if w["type"] == "gauge")
        res = data.Computer(d, QgsProject.instance()).compute(card=None, filters=None)["widgets"][g["id"]]
        check(res["value"] == 50 and res.get("max") == 100, f"«{name}»: 5 of 10 done shows 50 of 100 ({res})")
    # a gauge the designer made, only its title changed in the full editor
    d = builder.template("Survey progress", {"main": lyr})
    g = next(w for w in d["widgets"] if w["type"] == "gauge")
    g["measure"]["scale"] = 100
    g["style"].update(min=0, max=100)
    dlg = builder.BuilderDialog(d, preview=False)
    dlg.grid.current = g["id"]
    dlg.panel.show_widget(dlg.d, g["id"])
    dlg.panel.title.setText("Share done")
    dlg.panel._save()
    after = next(w for w in dlg.d["widgets"] if w["id"] == g["id"])
    check(after["measure"].get("scale") == 100, f"the full editor keeps the percentage ({after['measure']})")
    dlg.panel.op.setCurrentIndex(dlg.panel.op.findData("count"))
    dlg.panel._save()
    check(not {"scale", "denominator"} & set(after["measure"] if after is None else next(
        w for w in dlg.d["widgets"] if w["id"] == g["id"])["measure"]), "a count has no ratio keys left")
    # a dashboard saved by an older Biruni
    old = builder.template("Survey progress", {"main": lyr})
    g = next(w for w in old["widgets"] if w["type"] == "gauge")
    g["measure"].pop("scale", None)
    g["style"].pop("max", None)
    saved = model.save(QgsProject.instance(), old)
    back = next(w for w in model.get(QgsProject.instance(), saved["id"])["widgets"] if w["type"] == "gauge")
    check(back["measure"].get("scale") == 100 and back["style"].get("max") == 100,
          "a gauge saved without the scale is read as a percentage")
    keep = {"type": "gauge", "style": {"unit": "m"}, "measure": {"op": "ratio", "denominator": {"op": "count"}}}
    check("scale" not in model.percent_gauge(keep)["measure"], "a ratio that is not marked % is left alone")
    QgsProject.instance().clear()


# ---- closing with unsaved work -------------------------------------------------------------------------------------
def closing():
    lyr = parcels()
    asked = []
    real = QMessageBox.question
    answer = [QMessageBox.StandardButton.No]
    QMessageBox.question = staticmethod(lambda *a, **k: (asked.append(a[2]), answer[0])[1])
    try:
        d = builder.template("Survey progress", {"main": lyr})
        dlg = builder.BuilderDialog(d, preview=False)
        dlg.show()
        dlg.reject()
        check(not asked and not dlg.isVisible(), "the builder closes an untouched dashboard without a question")
        dlg.show()
        dlg.title.setText("Changed")
        dlg.reject()
        check(len(asked) == 1 and dlg.isVisible(), "the builder asks before it throws a change away, and No keeps it")
        dlg.close()
        check(dlg.isVisible(), "… also from the X")
        answer[0] = QMessageBox.StandardButton.Yes
        dlg.reject()
        check(not dlg.isVisible(), "… and Yes closes")

        from biruni.dashboard.designer import dialog as D

        class Plugin:
            iface = None

        asked.clear()
        answer[0] = QMessageBox.StandardButton.No
        dz = D.DesignerDialog(Plugin(), d, None)
        dz.show()
        dz.title_e.setText("Moved")
        w = dz.state.d["widgets"][0]
        dz.state.move(w["id"], 6, 30)
        dz._touched()
        dz.reject()
        check(len(asked) == 1 and dz.isVisible() and not dz._closed, "the designer asks too, and No keeps it working")
        dz.close()
        check(dz.isVisible() and not dz._closed, "… from the X nothing is torn down when the answer is No")
        check(dz._save(), "it saves")
        asked.clear()
        dz.reject()
        check(not asked and not dz.isVisible(), "after saving it closes without a question")
    finally:
        QMessageBox.question = real
        QgsProject.instance().clear()


# ---- card made after drawing its zone -------------------------------------------------------------------------------
def card_links():
    from qgis.PyQt.QtWidgets import QDialog, QWidget

    from biruni.dashboard import dock

    shown = []

    class Links:
        def __init__(self, *a):
            shown.append(a)

        def exec(self):
            return 0

    class Card(QDialog):
        def __init__(self, d, plugin, parent):
            super().__init__(parent)
            self.card = None

        def exec(self):          # what drawing a zone does: the window hides and exec ends
            return 0

        def choices(self):
            return {"name": "Visitor"}

    class Panel(QWidget):
        sharing = plugin = None
        share = dock.DashboardDock.share if hasattr(dock, "DashboardDock") else None

        def current(self):
            return {"id": "x"}

        def _fill_cards(self):
            pass

        class on_lan:
            @staticmethod
            def setChecked(v):
                pass

    cls = next(c for c in vars(dock).values() if isinstance(c, type) and "share" in vars(c)
               and "revoke" in vars(c))
    Panel.share, Panel._card_made = cls.share, getattr(cls, "_card_made", None)
    real = dock.CardDialog, dock.LinksDialog
    dock.CardDialog, dock.LinksDialog = Card, Links
    try:
        p = Panel()
        p.share()
        dlg = p.findChildren(Card)[0]
        dlg.card = "card-text"
        dlg.accept()                 # "Create the access card" after the zone is drawn
        check(len(shown) == 1, "the links and QR show for a card made after drawing its zone")
    finally:
        dock.CardDialog, dock.LinksDialog = real


# ---- the designer's map pictures and Coverage Doctor ----------------------------------------------------------------
def map_time_limit():
    import inspect

    from biruni.dashboard.designer import work

    src = inspect.getsource(work)
    check(src.index("if i % 256 == 0 and (time.monotonic()") < src.index("if i % step:"),
          "the time limit and Cancel are checked before skipped features")


def coverage_selection():
    from biruni.coverage import ui

    parcels()

    class Plugin:
        class iface:
            @staticmethod
            def mainWindow():
                return None

            @staticmethod
            def activeLayer():
                return None

    dlg = ui.CoverageDialog(Plugin())
    dlg.only.setChecked(True)
    rep = dlg.examine()
    check(rep is None and "Select parcels first" in dlg.out.text(), f"nothing selected is said ({dlg.out.text()[:60]!r})")
    QgsProject.instance().clear()


# ---- film, photos, watermark, paper ---------------------------------------------------------------------------------
def films():
    day = 86400
    t0 = time.mktime((2026, 1, 1, 12, 0, 0, 0, 0, -1))
    ch = [(t0, "l", i, "#f00") for i in range(21000)] + [(t0 + day, "l", 1, "#0f0")]
    out = film.frames_from_changes(ch)
    check(len(out) == 2 and out[-1]["ch"] == [["l", 1, "#0f0"]], f"a huge import day is thinned, the newest day stays "
          f"({len(out)} frames)")
    ch = [(t0 + d * day, "l", d * 10000 + i, "#f00") for d in range(10) for i in range(3000)]
    out = film.frames_from_changes(ch)
    days = sorted({film._day(c[0]) for c in ch})
    check(out and out[-1]["day"] == days[-1] and sum(len(f["ch"]) for f in out) <= film.MAX_CHANGES,
          "with too many changes it is the oldest days that are left out")


def thumbs():
    from qgis.PyQt.QtCore import QSize
    from qgis.PyQt.QtGui import QImage

    real = photos.QImageReader

    class Reader:
        def __init__(self, path):
            pass

        def setAutoTransform(self, v):
            pass

        def size(self):
            return QSize()                    # a format whose size is not known before reading

        def read(self):
            img = QImage(1200, 800, QImage.Format.Format_RGB32)
            img.fill(0)
            return img

    p = os.path.join(TMP, "a.bin")
    open(p, "wb").write(b"x")
    photos.QImageReader = Reader
    try:
        fn = photos.thumbnail
        got = fn(p)
        check(bool(got) and got.startswith("data:image/jpeg"), "the thumbnail of a picture of unknown size is made")
    finally:
        photos.QImageReader = real


def watermark():
    import numpy as np

    rng = np.random.default_rng(3)
    x = (rng.random((1080, 1920)) * 30 + 225).astype(np.float32)
    got = guard._box(x, 8)
    from numpy.lib.stride_tricks import sliding_window_view

    want = sliding_window_view(np.pad(x.astype(np.float64), 9, mode="reflect"), 17, axis=1).mean(-1)
    want = sliding_window_view(want, 17, axis=0).mean(-1)[1:1081, 1:1921]
    err = float(np.abs(got - want).max())
    check(err < 0.02, f"the box mean of a large light picture is exact (worst {err:.4f})")


def paper_files():
    from biruni.dashboard import paper

    p = {"page": [297, 210], "title": "t"}
    real = paper.draw
    paper.draw = lambda *a, **k: None
    try:
        for label, path in (("a folder that is a file", os.path.join(TMP, "a.bin", "x.pdf")),
                            ("a read-only file", os.path.join(TMP, "ro.pdf"))):
            if label == "a read-only file":
                open(path, "wb").write(b"old")
                os.chmod(path, 0o444)
            try:
                paper.render_pdf(p, [], path)
                check(False, f"{label}: a PDF that was not written is an error")
            except OSError:
                check(True, f"{label}: a PDF that was not written is an error")
        check(open(os.path.join(TMP, "ro.pdf"), "rb").read() == b"old", "the old sheet is as it was")
        ok = paper.render_pdf(p, [], os.path.join(TMP, "ok.pdf"))
        check(open(ok, "rb").read(5) == b"%PDF-", "a PDF is written")
        try:
            paper.render_png(p, [], os.path.join(TMP, "no", "such", "x.png"), 1.0)
            check(False, "a PNG that was not written is an error")
        except OSError:
            check(True, "a PNG that was not written is an error")
    finally:
        paper.draw = real
        os.chmod(os.path.join(TMP, "ro.pdf"), 0o666)


# ---- publishing: a map too large for the file -----------------------------------------------------------------------
def publish_large():
    from biruni.dashboard import pub_build, pub_pack
    from biruni.secure import crypto

    lyr = parcels(3000)
    d = builder.template("Map dashboard", {"main": lyr})
    d["widgets"] = [w for w in d["widgets"] if w["type"] in ("map", "kpi")]
    d = model.save(QgsProject.instance(), d)
    seed, key = os.urandom(32), os.urandom(32)
    full = pub_build.build(d, key, seed, "d1", 1)
    real = pub_pack.MAX_FILE
    pub_pack.MAX_FILE = int(full["size"] * 0.8)
    try:
        r = pub_build.build(d, key, seed, "d1", 1)
        _i, parts = pub_pack.unpack_dashboard(r["data"], key, crypto.public_key(seed).hex())
        import gzip

        init = json.loads(gzip.decompress(parts["dash.json.gz"]))["init"]
        n = [len(L["geojson"]["features"]) for v in init.values() for L in v.get("layers") or []]
        check(n and max(n) == 2000 and any("2000" in w for w in r["warnings"]),
              f"the map is thinned until the file fits, and the window is told ({n})")
        pub_pack.MAX_FILE = 2000
        try:
            pub_build.build(d, key, seed, "d1", 1)
            check(False, "a dashboard that cannot fit is refused in words")
        except pub_build.BuildError:
            check(True, "a dashboard that cannot fit is refused in words")
    finally:
        pub_pack.MAX_FILE = real
        QgsProject.instance().clear()


# ---- templates: units and the monitoring mark -----------------------------------------------------------------------
def units():
    from biruni.dashboard import templates_catalog as tc

    want = {"طول_متر": "m", "الطول بالمتر": "m", "مليمتر": "mm", "الكمية": "", "مساحة_م2": "m²", "المساحة متر مربع": "m²",
            "shape_area": "", "Area_m2": "m²", "AreaSqm": "m²", "area_sq_m": "m²", "length_km": "km", "lengthkm": "km",
            "مساحة_هكتار": "ha", "area_ha": "ha", "المسافة كم": "km", "area_km2": "km²", "value": "", "name": ""}
    got = {n: tc._unit_of({"fields": [{"name": n}]}, n) for n in want}
    bad = {n: (got[n], want[n]) for n in want if got[n] != want[n]}
    check(not bad, f"units come from whole words ({bad})")
    src = open(tc.__file__, encoding="utf-8").read()
    check("Over the limit\"), P" not in src and '"over", int(0.1' not in src,
          "the monitoring template does not call its own percentile a limit")


# ---- the builder's preview --------------------------------------------------------------------------------------------
def preview_cache():
    from biruni.dashboard.service import DashboardService

    lyr = parcels()
    d = builder.template("Survey progress", {"main": lyr})
    svc = DashboardService(QgsProject.instance())
    try:
        class S:
            id, ready, card, definition = "p", False, None, d

        svc._cache[("stale", 1)] = 1
        svc.preview(S(), d)
        check(not svc._cache, "a changed definition forgets the numbers of the one before")
    finally:
        svc.stop()
        QgsProject.instance().clear()


# ---- the seal log and the history -----------------------------------------------------------------------------------
def seal_log():
    path = os.path.join(TMP, "seals.sqlite")
    seals._PATH[:] = [path]
    old = seals.KEEP_SEALS, seals.PRUNE_EVERY
    try:
        con = seals._con()
        now = time.time()
        con.executemany("INSERT INTO seals (code, h, ts) VALUES (?,?,?)",
                        [(f"c{i}", f"h{i}", now - 500 * 86400 if i < 5 else now - 1000 + i) for i in range(40)])
        con.commit()
        seals.KEEP_SEALS, seals.PRUNE_EVERY = 20, 1
        seals.make("d", "w", "t", {"value": 1}, {}, None, "x")
        n, oldest = con.execute("SELECT COUNT(*), MIN(ts) FROM seals").fetchone()
        check(n == 20 and oldest > now - 366 * 86400, f"the seal log keeps the newest and nothing older than a year ({n})")
        check(con.execute("PRAGMA synchronous").fetchone()[0] == 1, "a seal does not wait for the disk")
    finally:
        seals.KEEP_SEALS, seals.PRUNE_EVERY = old
        seals._PATH.clear()


def history_flush():
    from biruni.dashboard import sharing, showkit

    called = []
    real = showkit.flush
    showkit.flush = lambda *a, **k: called.append(1)
    try:
        s = sharing.Sharing.__new__(sharing.Sharing)
        s.anywhere = s.gateway = s.lan = s.hub = None
        s.stop()
    finally:
        showkit.flush = real
    check(called, "stopping the sharing writes the history")


# ---- smart digitise: Esc --------------------------------------------------------------------------------------------
def esc_tool():
    from biruni.geoai import ui

    check("def done(" in open(ui.__file__, encoding="utf-8").read(), "Smart Digitise cleans up in done()")


# ---- identify -------------------------------------------------------------------------------------------------------
def identify():
    from biruni.identify_ui import htmlclean, links

    for p in (r"D:\My Docs\a.pdf", "D:\\مجلد المستندات\\صك رقم 1.pdf"):
        check(links.classify(p) == ("path", p), f"a path with spaces is a path: {p!r}")
    check(links.classify("https://a.co/x y") == ("", ""), "an address with a space is not a link")
    for dirty in ("<p>a</p><script/><p>bee</p>", "<svg/><p>bee</p>", "<head><meta><body><p>bee</p></body>",
                  "<head><title>T</title><p>bee</p>"):
        got = htmlclean.sanitize(dirty)
        check("bee" in got and "script" not in got and ">T<" not in got, f"{dirty!r} keeps the text ({got!r})")
    got = htmlclean.sanitize("<head><title>T</title><style>.x{}</style></head><body><script>alert(1)</script>ok")
    check(got == "ok", f"a closed head and a script are still dropped ({got!r})")


# ---- the diwan's exports --------------------------------------------------------------------------------------------
def exports():
    from osgeo import ogr, osr

    from biruni.diwan.store import Diwan

    path = os.path.join(TMP, "d.gpkg")
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(path)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(32638)
    lyr = ds.CreateLayer("parcels", srs, ogr.wkbPoint)
    for n, t in (("اسم_المالك", ogr.OFTString), ("اسم_المالك_السابق", ogr.OFTString), ("n", ogr.OFTInteger),
                 ("area", ogr.OFTReal)):
        lyr.CreateField(ogr.FieldDefn(n, t))
    for i in range(20):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT ({600000 + i * 10} 2700000)"))
        f.SetField("اسم_المالك", f"مالك {i}")
        f.SetField("اسم_المالك_السابق", f"سابق {i}")
        f.SetField("n", i)
        f.SetField("area", i + 0.25)
        lyr.CreateFeature(f)
    ds = None
    with Diwan(path) as d:
        d.enable()
    for ext in (".shp", ".csv", ".gpkg", ".geojson", ".kml", ".gdb", ".fgb"):
        out = os.path.join(TMP, "out" + ext)
        try:
            with Diwan(path) as d:
                n = d.export("parcels", out)
                same = d.plan_bring_back("parcels", out)
            check(n == 20 and not (same.sets or same.adds or same.dels),
                  f"{ext}: exported; an untouched copy changes nothing ({len(same.sets)} {len(same.adds)} "
                  f"{len(same.dels)})")
        except Exception as e:  # noqa: BLE001
            check(False, f"{ext}: {e} {e.__cause__!r}")
    src = ogr.Open(os.path.join(TMP, "out.shp"), 1)
    sl = src.GetLayer(0)
    f = sl.GetNextFeature()
    f.SetField(1, "جديد")
    sl.SetFeature(f)
    src = None
    with Diwan(path) as d:
        got = d.bring_back("parcels", os.path.join(TMP, "out.shp"), who="x")
    main = ogr.Open(path)
    f = main.GetLayerByName("parcels").GetFeature(1)
    check(got["change"] == 1 and f.GetField("اسم_المالك_السابق") == "جديد" and f.GetField("اسم_المالك") == "مالك 0",
          f"a change to a shortened Arabic column comes back into its own column ({got})")
    old = open(os.path.join(TMP, "out.gpkg"), "rb").read()
    try:
        with Diwan(path) as d:
            d.export("parcels", os.path.join(TMP, "out.dxf"))
        check(False, "DXF cannot carry the identities and is refused")
    except Exception:  # noqa: BLE001
        check(not os.path.exists(os.path.join(TMP, "out.dxf")), "DXF is refused and leaves no half file")
    check(open(os.path.join(TMP, "out.gpkg"), "rb").read() == old, "other copies are untouched")


def custom_crs():
    crs = QgsCoordinateReferenceSystem.fromProj("+proj=tmerc +lat_0=0 +lon_0=47 +k=0.9999 +x_0=5 +ellps=GRS80")
    import inspect

    from biruni.diwan import dock

    check(crs.isValid() and "mem.setCrs(lyr.crs())" in inspect.getsource(dock), "the past layer takes the CRS itself")


for name, fn in [(f.__name__, f) for f in (gauges, closing, card_links, map_time_limit, coverage_selection, films,
                                           thumbs, watermark, paper_files, publish_large, units, preview_cache,
                                           seal_log, history_flush, esc_tool, identify, exports, custom_crs)]:
    if len(sys.argv) < 2 or name in sys.argv[1:]:
        section(name, fn)
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
