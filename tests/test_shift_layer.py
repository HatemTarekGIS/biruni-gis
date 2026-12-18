"""The shift line layer: recorded parts solid, gaps dashed and labelled, a device-day redrawn as a whole,
photo anchors read from the photos layer, and the retention setting."""
import datetime as dt
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(1, os.path.join(ROOT, "app", "python"))
sys.path.insert(2, os.path.dirname(os.path.abspath(__file__)))

from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsWkbTypes  # noqa: E402

qgs = QgsApplication([], False)
qgs.initQgis()

from biruni.field_photos import dock, shift_tracks  # noqa: E402
from biruni.field_photos.shift_layer import SHIFT_LAYER, photo_anchors, redraw, shift_layer  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


DEV = "dev-aaaa-1111"
SH = "AbCd1234"
work = tempfile.mkdtemp(prefix="biruni_shift_layer_")
try:
    folder = os.path.join(work, "photos")
    os.makedirs(folder)
    st = shift_tracks.TrackStore(folder)
    t0 = int(dt.datetime(2026, 12, 13, 8, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)
    for i in range(4):
        st.add_pos({"id": DEV, "lat": 30 + i * 1e-4, "lon": 31.0, "t": t0 + i * 5000, "sh": SH, "src": "web"})
    for i in range(4):
        st.add_pos({"id": DEV, "lat": 30.01 + i * 1e-4, "lon": 31.0, "t": t0 + 600_000 + i * 5000, "sh": SH, "src": "web"})
    st.add_gap({"id": DEV, "t": t0 + 600_000, "dur": 580_000, "why": "hidden", "sh": SH})
    day = "2026-12-13"

    gpkg = os.path.join(folder, dock.GPKG)
    lyr = shift_layer(gpkg, dock._gpkg_layer)
    check(lyr.isValid() and QgsWkbTypes.geometryType(lyr.wkbType()) == QgsWkbTypes.GeometryType.LineGeometry,
          "a line layer is made in the GeoPackage")
    check(QgsProject.instance().mapLayer(lyr.id()) is not None and lyr.renderer().type() == "categorizedSymbol",
          "it is on the map, styled by kind")
    cat_list = lyr.renderer().categories()
    styles = {c.value(): int(c.symbol().symbolLayer(0).penStyle().value) for c in cat_list}
    check(set(styles) == {"rec", "gap", "walk"} and styles["gap"] != styles["rec"], f"gaps are drawn dashed ({styles})")
    check(lyr.labelsEnabled(), "gaps are labelled")

    # photos layer with an anchor inside the gap
    photos, _ = dock._gpkg_layer(gpkg, dock.LAYER, dock.FIELDS, "photos")
    f = QgsFeature(photos.fields())
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(31.0, 30.005)))
    f["photo_id"] = "p1"
    f["device_id"] = DEV
    f["taken"] = dt.datetime.fromtimestamp((t0 + 300_000) / 1000, dt.timezone.utc).isoformat()
    f["accuracy_m"] = 6.0
    f["fix_age_s"] = 2.0
    g = QgsFeature(photos.fields())
    g.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(31.0, 30.5)))
    g["photo_id"] = "p2"
    g["device_id"] = "someone-else-1"
    g["taken"] = f["taken"]
    photos.dataProvider().addFeatures([f, g])
    anchors = photo_anchors(photos, DEV, day)
    check(len(anchors) == 1 and abs(anchors[0]["lat"] - 30.005) < 1e-9, f"the phone's own photo is an anchor ({anchors})")

    n = redraw(lyr, st, DEV, day, "Ziad", anchors)
    feats = sorted(lyr.getFeatures(), key=lambda x: x["start"])
    kinds = [x["kind"] for x in feats]
    check(n == 3 and kinds == ["rec", "gap", "rec"], f"recorded, gap, recorded ({kinds})")
    gap = feats[1]
    check(gap["why"] == "hidden" and gap["photos"] == 1 and abs(gap["minutes"] - 9.8) < 0.2
          and len(gap.geometry().asPolyline()) == 3, "the gap passes through the photo and knows its length in minutes")
    check(feats[0]["name"] == "Ziad" and feats[0]["day"] == day and feats[0]["shift"] == SH, "attributes are filled")

    # a redraw replaces, never duplicates; another device's day is left alone
    st.add_pos({"id": "dev-bbbb-2222", "lat": 29, "lon": 30, "t": t0, "sh": "Other123"})
    st.add_pos({"id": "dev-bbbb-2222", "lat": 29.0001, "lon": 30, "t": t0 + 5000, "sh": "Other123"})
    redraw(lyr, st, "dev-bbbb-2222", day)
    st.add_pos({"id": DEV, "lat": 30.0104, "lon": 31.0, "t": t0 + 620_000, "sh": SH})
    redraw(lyr, st, DEV, day, "Ziad", anchors)
    mine = [x for x in lyr.getFeatures() if x["device"] == DEV]
    other = [x for x in lyr.getFeatures() if x["device"] == "dev-bbbb-2222"]
    check(len(mine) == 3 and len(other) == 1, f"a redraw replaces the device's day only ({len(mine)}, {len(other)})")

    # retention
    check(shift_tracks.keep_days(folder) == 30, "retention defaults to 30 days")
    shift_tracks.set_keep_days(folder, 7)
    check(shift_tracks.keep_days(folder) == 7, "retention is saved")
    check(shift_tracks.set_keep_days(folder, 0) == 1 and shift_tracks.set_keep_days(folder, 99999) == 3650,
          "retention is kept within 1..3650 days")
    check(SHIFT_LAYER == "field_team_shift", "layer name")

    # ---- walk parts: dashed like an estimate, one legend entry, measured parts stay solid ----
    import json  # noqa: E402

    import walk_testkit as wk  # noqa: E402
    from biruni.field_photos.server import clean_track  # noqa: E402
    from biruni.field_photos.shift_layer import KIND_EXPR, WALK_COLOR, ensure_walk_style  # noqa: E402

    penstyle = lambda cat: cat.symbol().symbolLayer(0).penStyle()      # noqa: E731
    cats = {c.value(): c for c in lyr.renderer().categories()}
    check(cats["walk"].label() == "Filled in by steps (estimated)" or cats["walk"].label(), "the walk category has its legend label")
    wl = cats["walk"].symbol().symbolLayer(0)
    check(penstyle(cats["rec"]).name == "SolidLine" and not cats["rec"].symbol().symbolLayer(0).useCustomDashPattern()
          and wl.useCustomDashPattern() and len(wl.customDashVector()) >= 2 and penstyle(cats["gap"]).name == "DashLine",
          f"measured parts solid, walk parts dashed in their own way ({wl.customDashVector()})")
    check(cats["walk"].symbol().color().name().lower() == WALK_COLOR.lower() and cats["walk"].symbol().color() == cats["rec"].symbol().color(),
          "walk parts are the same colour family as the measured line")
    check(lyr.renderer().classAttribute() == KIND_EXPR, "walk and walk_open share one legend entry")

    WD, WS_ = "dev-walk-0001", "WalkSh01"
    WT = int(dt.datetime(2026, 12, 14, 9, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)
    WA, WB = [24.7, 46.7, 5.0], [24.7 + 1.72e-4, 46.7 + 1.588e-4, 6.0]
    st.add_pos({"id": WD, "lat": WA[0], "lon": WA[1], "acc": 5, "t": WT, "sh": WS_, "src": "app"})
    st.add_pos({"id": WD, "lat": WB[0], "lon": WB[1], "acc": 6, "t": WT + 60_000, "sh": WS_, "src": "app"})
    st.add_pos({"id": WD, "lat": WB[0] + 2e-4, "lon": WB[1] + 2e-4, "acc": 6, "t": WT + 120_000, "sh": WS_, "src": "app"})
    ch = wk.chunk(WD, WS_, 0, 0, 1, wk.straight_steps(36, 50), WT + 60_000, a=WA, b=WB)
    st.add_walk(clean_track(ch))
    wday = "2026-12-14"
    n = redraw(lyr, st, WD, wday, "Hala")
    wf_ = sorted(lyr.getFeatures(), key=lambda x: x["start"])
    wf_ = [x for x in wf_ if x["device"] == WD]
    check(n == 2 and [x["kind"] for x in wf_] == ["walk", "rec"], f"a walk day draws a walk part and a measured part ({[x['kind'] for x in wf_]})")
    check(len(wf_[0].geometry().asPolyline()) == 2 and wf_[0]["length_m"] > 20 and wf_[0]["why"] in (None, ""),
          "the walk part is the adjusted step path (a straight stretch is a line between its two ends), with its length")
    from qgis.core import NULL as _NULL  # noqa: E402

    ln = wf_[0].geometry().asPolyline()
    check(abs(ln[0].y() - WA[0]) < 2e-4 and abs(ln[-1].y() - WB[0]) < 2e-4, "the line runs between the two fixes")
    check("radius_m" in [f.name() for f in lyr.fields()] and wf_[0]["radius_m"] in (None, _NULL) and lyr.fields().field("radius_m").displayName() == "Error radius (m)",
          f"the layer has the error radius column, labelled, and two fixes give no radius so it stays empty ({wf_[0]['radius_m']})")
    # a run with six fixes: the column carries the printed radius, the stretch is still a walk part
    RD = "dev-walk-0002"
    pts_r = [[24.7 + 2.2e-4 * j, 46.7, 5.0] for j in range(6)]
    wrun = wk.walk_run(RD, WS_, 0, [(wk.straight_steps(36, 90), pts_r[j], pts_r[j + 1]) for j in range(5)], WT)
    for p_ in wrun["positions"]:
        st.add_pos(p_)
    for c_ in wrun["chunks"]:
        st.add_walk(clean_track(c_))
    redraw(lyr, st, RD, wday, "Hala")
    rf = [x for x in lyr.getFeatures() if x["device"] == RD and x["kind"] == "walk"]
    check(len(rf) >= 1 and all(x["radius_m"] not in (None, _NULL) and 0 < x["radius_m"] < 100 for x in rf),
          f"six fixes: every walk part carries its error radius ({[x['radius_m'] for x in rf][:3]})")
    # a layer made before the walk traverse gets the category once, and its other categories are left alone
    old_lyr, _ = dock._gpkg_layer(os.path.join(folder, "old_style.gpkg"), SHIFT_LAYER, shift_layer.__globals__["SHIFT_FIELDS"], "old",
                                  wkb=shift_layer.__globals__["Qgis"].WkbType.LineString)
    from qgis.core import QgsCategorizedSymbolRenderer, QgsLineSymbol, QgsRendererCategory  # noqa: E402
    old_lyr.setRenderer(QgsCategorizedSymbolRenderer("kind", [
        QgsRendererCategory("rec", QgsLineSymbol.createSimple({"color": "#112233", "width": "1.4"}), "Recorded"),
        QgsRendererCategory("gap", QgsLineSymbol.createSimple({"color": "#E8A33D"}), "Reconstructed (gap)")]))
    check(ensure_walk_style(old_lyr) and not ensure_walk_style(old_lyr), "an older layer gets the walk category once")
    oc = {c.value(): c for c in old_lyr.renderer().categories()}
    check(set(oc) == {"rec", "gap", "walk"} and oc["rec"].symbol().color().name() == "#112233", "the user's own colours stay")
    custom = QgsCategorizedSymbolRenderer("some_other_field", [])
    old_lyr.setRenderer(custom)
    check(not ensure_walk_style(old_lyr), "a layer restyled by something else is not touched")

    # ---- the walk-placed photo is never an anchor ----
    from qgis.core import QgsField  # noqa: E402
    from qgis.PyQt.QtCore import QMetaType  # noqa: E402
    photos.dataProvider().addAttributes([QgsField("pos_source", QMetaType.Type.QString)])
    photos.updateFields()
    sp = QgsFeature(photos.fields())
    sp.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(31.0, 30.006)))
    sp["photo_id"] = "p3"
    sp["device_id"] = DEV
    sp["taken"] = dt.datetime.fromtimestamp((t0 + 310_000) / 1000, dt.timezone.utc).isoformat()
    sp["accuracy_m"] = 6.0
    sp["fix_age_s"] = 2.0
    sp["pos_source"] = "steps"
    photos.dataProvider().addFeatures([sp])
    check(len(photo_anchors(photos, DEV, day)) == 1, "a photo placed by steps is not an anchor for a gap")

    # ---- pictures (light and dark) when a folder is given ----
    if len(sys.argv) > 1:
        from qgis.core import QgsMapSettings, QgsMapRendererParallelJob, QgsCoordinateReferenceSystem, QgsRectangle  # noqa: E402
        from qgis.PyQt.QtCore import QSize, Qt  # noqa: E402
        from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402

        out = sys.argv[1]
        os.makedirs(out, exist_ok=True)
        # a longer walked line with a gap and measured parts, for the picture
        PD, PS = "dev-pic-0001", "PicSh001"
        PT = int(dt.datetime(2026, 12, 15, 9, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)
        sim = wk.run_policy_items("drift", "mixed", 3)
        lo = wk.walk_sim.LAT0, wk.walk_sim.LON0
        pst = shift_tracks.TrackStore(os.path.join(work, "pic"))
        for it in sim["items"]:
            w = wk.to_wire(it, PD, PS, wall0=PT)
            c = clean_track(w)
            if c is None:
                continue
            {"pos": pst.add_pos, "walk": pst.add_walk, "still": pst.add_still}[("walk" if c.get("k") == "walk" else "still" if c.get("k") == "still" else "pos")](c)
        pgp = os.path.join(work, "pic.gpkg")
        play = shift_layer(pgp, dock._gpkg_layer)
        redraw(play, pst, PD, "2026-12-15", "Hala")
        ext = play.extent()
        ext.scale(1.15)
        legend_rows = [(c.symbol().clone(), c.label()) for c in play.renderer().categories()]
        for theme, bg, fg in (("light", "#FFFFFF", "#1B2430"), ("dark", "#151B24", "#E6EAF0")):
            ms = QgsMapSettings()
            ms.setLayers([play])
            ms.setExtent(ext)
            ms.setOutputSize(QSize(900, 620))
            ms.setBackgroundColor(QColor(bg))
            ms.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
            job = QgsMapRendererParallelJob(ms)
            job.start()
            job.waitForFinished()
            img = job.renderedImage().convertToFormat(QImage.Format.Format_ARGB32)
            pt = QPainter(img)
            pt.setRenderHint(QPainter.RenderHint.Antialiasing)
            pt.fillRect(10, 10, 330, 28 + 26 * len(legend_rows), QColor(bg))
            pt.setPen(QColor(fg))
            pt.setFont(QFont("Segoe UI", 10))
            pt.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            y = 24
            for sym, label in legend_rows:
                pix = sym.asImage(QSize(46, 14)) if hasattr(sym, "asImage") else None
                pt.drawImage(18, y - 11, pix) if pix is not None else None
                pt.drawText(72, y - 14, 260, 24, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), label)
                y += 26
            pt.end()
            img.save(os.path.join(out, f"shift_walk_{theme}.png"))
        print("pictures written to", out)
finally:
    QgsProject.instance().clear()
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED", flush=True)
qgs.exitQgis()
sys.exit(1 if FAILS else 0)
