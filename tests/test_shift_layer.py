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
    check(set(styles) == {"rec", "gap"} and styles["gap"] != styles["rec"], f"gaps are drawn dashed ({styles})")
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
finally:
    QgsProject.instance().clear()
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED", flush=True)
qgs.exitQgis()
sys.exit(1 if FAILS else 0)
