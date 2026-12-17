r"""Package A, the look of the vehicles: the type and colour store (and a hostile file), the seven SVG icons, the layer's
renderer and fields, the render itself (course, colour, type, zoomed out), 5,000 vehicles in time, the panel part (set a
type and colour, it survives a restart, the table chip, the dialog), volatile layers, and pictures.

Run:  engine\bin\python-qgis.bat tests\test_fleet_look.py [folder for pictures]
"""
import json
import os
import re
import shutil
import statistics
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

from fleet_a_harness import (DEVS, FakeFP, QgsRectangle, check, differs, eight, finish, make_plugin, painted, render, settle,
                             vehicle_view)

from qgis.core import QgsApplication, QgsProject, QgsProperty, QgsSymbolLayer  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402

from biruni import i18n  # noqa: E402
from biruni.field_photos.shift_tracks import TrackStore  # noqa: E402
from biruni.fleet import appearance as AP  # noqa: E402
from biruni.fleet import dock as D  # noqa: E402
from biruni.fleet import layer as L  # noqa: E402
from biruni.fleet import model as M  # noqa: E402
from biruni.fleet import vehicle_types as VT  # noqa: E402

import biruni  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else None
print("plugin from", biruni.__file__, flush=True)
work = tempfile.mkdtemp(prefix="biruni_fleet_look_")
try:
    # ---- the store
    p = os.path.join(work, "veh.json")
    m = {"dev-aaaa-0001": {"type": "truck", "color": "#d62728"}, "dev-aaaa-0002": {"type": "", "color": "#1F77B4"},
         "dev-aaaa-0003": {"type": "bus", "color": ""}}
    saved = AP.save_vehicles(m, p)
    check(saved["dev-aaaa-0001"] == {"type": "truck", "color": "#D62728"}, "the colour is kept upper-case")
    check(AP.load_vehicles(p) == saved and len(saved) == 3, "store round trip")
    check(not [f for f in os.listdir(work) if f.endswith(".tmp")], "no temporary file is left")
    check(AP.save_vehicles({"dev-aaaa-0001": {"type": "", "color": ""}}, p) == {}, "an entry that says nothing is not kept")
    check(AP.load_vehicles(os.path.join(work, "none.json")) == {}, "a missing file is an empty map")
    check(os.path.dirname(AP.store_path()).endswith("biruni") and AP.store_path().endswith("fleet_vehicles.json"), "the default place is the biruni settings folder")

    def write(raw, name="h.json"):
        q = os.path.join(work, name)
        with open(q, "wb") as f:
            f.write(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
        return q

    check(AP.load_vehicles(write(b"x" * (5 * 1024 * 1024))) == {}, "a 5 MB file is not read")
    check(AP.load_vehicles(write('{"v":1,"veh":{"' + "a" * 100 + '":{"type":"car"},"short":{"type":"car"},"dev aaaa 01":{"type":"car"},'
                                 '"dev-aaaa-0009":{"type":"=cmd|\' /c calc\'!A1","color":"#12345G"},'
                                 '"dev-aaaa-0010":{"type":"truck","color":"=HYPERLINK(\\"x\\")"},'
                                 '"dev-aaaa-0011":{"type":"car","color":"#abcdef"},"dev-aaaa-0012":5,"dev-aaaa-0013":{"color":"#fff"}}}')) ==
          {"dev-aaaa-0010": {"type": "truck", "color": ""}, "dev-aaaa-0011": {"type": "car", "color": "#ABCDEF"}},
          "bad ids, unknown types, colours that are not #RRGGBB and non-objects are dropped; the rest stays")
    big = {"v": 1, "veh": {f"veh-{i:06d}": {"type": "car", "color": "#112233"} for i in range(6000)}}
    got = AP.load_vehicles(write(json.dumps(big)))
    check(len(got) == AP.MAX_ENTRIES, f"6,000 entries are capped at {AP.MAX_ENTRIES} ({len(got)})")
    check(len(AP.save_vehicles({k: v for k, v in big["veh"].items()}, os.path.join(work, "cap.json"))) == AP.MAX_ENTRIES, "saving is capped too")
    check(all(AP.load_vehicles(write(r)) == {} for r in ("[1,2]", "null", "{", b"\xff\xfe\x00", '{"veh": []}', "[" * 5000, '{"veh":"x"}')),
          "garbage, a list, bad UTF-8 and deep nesting give an empty map and no error")

    # ---- the icons
    icon_dir = L.ICON_DIR
    names = list(VT.TYPES) + ["generic"]
    check(sorted(f[:-4] for f in os.listdir(icon_dir) if f.endswith(".svg")) == sorted(names), "seven icons: six types and a generic one")
    sheets = {}
    for n in names:
        path = os.path.join(icon_dir, n + ".svg")
        raw = open(path, encoding="utf-8").read()
        try:
            ET.fromstring(raw)
            parsed = True
        except ET.ParseError:
            parsed = False
        bad = re.search(r"<script|<foreignObject|href=|onload|onclick|javascript:|<image|<style|@import|url\(", raw, re.I)
        check(parsed and "param(fill)" in raw and "param(outline)" in raw and not bad and len(raw.encode()) < 4096,
              f"{n}.svg parses, has param(fill) and param(outline), nothing active, {len(raw.encode())} bytes")
        cache = QgsApplication.svgCache()
        imgs = []
        for col in ("#D62728", "#2CA02C"):
            res = cache.svgAsImage(path.replace("\\", "/"), 40, QColor(col), QColor("#FFFFFF"), 1.0, 1.0)
            imgs.append(res[0] if isinstance(res, tuple) else res)
        opaque = sum(1 for y in range(40) for x in range(40) if imgs[0].pixelColor(x, y).alpha() > 0)
        check(opaque > 150 and differs(imgs[0], imgs[1]), f"{n}.svg renders ({opaque} px) and the fill parameter changes it")
        sheets[n] = imgs[0]
    check(L.icon_path("") .endswith("generic.svg") and L.icon_path("car").endswith("car.svg") and L.icon_path("../../x").endswith("generic.svg"),
          "icon_path: unset and unknown types give the generic icon, never a path from outside")

    # ---- the renderer and the fields
    r = L._renderer()
    kids = r.rootRule().children()
    check(len(kids) == len(VT.TYPES) + 2, f"a rule per type, one for the rest and one for the zoomed-out dots ({len(kids)})")
    check([k.filterExpression() for k in kids[:6]] == [f'"vtype" = \'{t}\'' for t in VT.TYPES] and "NOT IN" in kids[6].filterExpression(),
          "the filters are plain comparisons on the vtype field")
    check(kids[0].isScaleOK(50_000) and not kids[0].isScaleOK(500_000) and kids[7].isScaleOK(500_000) and not kids[7].isScaleOK(50_000),
          "icons at 1:50,000, dots at 1:500,000")
    sym = kids[0].symbol()
    svg, badge = sym.symbolLayer(0), sym.symbolLayer(1)
    for lyr_, prop, field in ((svg, QgsSymbolLayer.Property.FillColor, "fill"), (svg, QgsSymbolLayer.Property.Angle, "cog"),
                              (badge, QgsSymbolLayer.Property.FillColor, "badge")):
        dd = lyr_.dataDefinedProperties().property(prop)
        check(dd.propertyType() == QgsProperty.Type.FieldBasedProperty and dd.field() == field,
              f"{type(lyr_).__name__}: {field} is a plain field property, not an expression")
    check(not sym.dataDefinedAngle().isActive(), "the course turns the icon only, so the badge stays at its corner")
    dots = kids[7].symbol().symbolLayer(0)
    check(all(dots.dataDefinedProperties().property(pr).propertyType() == QgsProperty.Type.FieldBasedProperty
              for pr in (QgsSymbolLayer.Property.FillColor, QgsSymbolLayer.Property.StrokeColor)), "the dots read colour and status stroke from fields")

    vl = L.VehicleLayer()
    lyr = vl.ensure()
    check([f.name() for f in lyr.fields()] == ["dev", "name", "status", "src", "cog", "vtype", "fill", "badge"], "the fields: vtype, fill, badge added")
    views = [vehicle_view(1, vtype="truck", color="#D62728", cog=90.0), vehicle_view(2, status="silent", color="#2CA02C", vtype="car"),
             vehicle_view(3, source="predicted", color="#2CA02C", vtype="car"), vehicle_view(4, status="parked", cog=None, vtype="bogus", color=""),
             vehicle_view(5, status="stopped", cog=None, vtype="")]
    for i, v in enumerate(views):
        v["lon"] += i * 0.001
    vl.update(views)
    fe = {f["dev"]: f for f in lyr.getFeatures()}
    check(fe["veh-000001"]["fill"] == "214,39,40,255" and fe["veh-000001"]["badge"] == "30,158,90,255" and fe["veh-000001"]["vtype"] == "truck",
          f"fill and badge are plain text ({fe['veh-000001']['fill']}, {fe['veh-000001']['badge']})")
    check(fe["veh-000002"]["fill"].endswith(",140") and fe["veh-000002"]["badge"] == "138,143,152,255", "silent: about 55 % and a grey badge")
    check(fe["veh-000003"]["fill"].endswith(",115"), "predicted: about 45 %")
    check(fe["veh-000004"]["vtype"] == "" and fe["veh-000004"]["fill"] == L.color_text(VT.default_color("veh-000004"), 255),
          "an unknown type is not kept; no colour set: the vehicle's default colour")
    vl.update([dict(views[0], cog=None, status="parked")] + views[1:])
    fe = {f["dev"]: f for f in lyr.getFeatures()}
    check(fe["veh-000001"]["cog"] == 90.0 and fe["veh-000001"]["status"] == "parked", "a stopped vehicle keeps the course it last moved with")
    check(vl.update([dict(views[0], cog=None, status="parked")] + views[1:]) == 0, "the same views again change nothing")
    vl.update([dict(views[0], cog=None, status="parked", vtype="bus")] + views[1:])
    check({f["dev"]: f for f in lyr.getFeatures()}["veh-000001"]["vtype"] == "bus", "a new type changes the feature")
    vl.update([dict(views[0], cog=None, status="parked", vtype="bus", color="#9467BD")] + views[1:])
    check({f["dev"]: f for f in lyr.getFeatures()}["veh-000001"]["fill"].startswith("148,103,189"), "a new colour changes the feature")
    vl.remove()

    # ---- what is drawn
    ext = QgsRectangle(31.1990, 29.9992, 31.2010, 30.0008)
    one = L.VehicleLayer()
    one.ensure()

    def pic(**kw):
        one.update([vehicle_view(1, **kw)])
        img, scale = render([one.live()], ext, (400, 300))
        return img

    base = pic(cog=0.0, vtype="car")
    check(painted(base) > 100, f"a vehicle is drawn ({painted(base)} px)")
    check(differs(base, pic(cog=90.0, vtype="car")), "the course turns the icon (0 and 90 degrees differ)")
    check(differs(base, pic(cog=0.0, vtype="car", color="#D62728")), "two colours differ")
    check(differs(base, pic(cog=0.0, vtype="truck")), "a truck is not a car")
    check(differs(base, pic(cog=0.0, vtype="car", status="parked")), "the badge follows the status")
    check(differs(base, pic(cog=0.0, vtype="car", source="predicted")), "a predicted place is paler")
    far, sc = render([one.live()], QgsRectangle(30.0, 29.0, 32.4, 31.0), (400, 300))
    check(sc > L.DOT_SCALE and painted(far) > 4, f"zoomed out ({sc:,.0f}) the vehicle is still there, as a dot ({painted(far)} px)")
    one.remove()

    # ---- 5,000 vehicles in time
    bigl = L.VehicleLayer()
    bigviews = [vehicle_view(i, lon=31.0 + (i % 100) * 0.003, lat=30.0 + (i // 100) * 0.003, vtype=VT.TYPES[i % 6], cog=float(i % 360),
                             color=VT.PALETTE[i % 16], status=("moving", "stopped", "parked", "silent")[i % 4]) for i in range(5000)]
    t0 = time.perf_counter()
    bigl.update(bigviews)
    t_first = (time.perf_counter() - t0) * 1000
    check(bigl.live().featureCount() == 5000, f"5,000 vehicles on the layer (first fill {t_first:.0f} ms)")
    moved = [dict(v, lon=v["lon"] + 0.0001, cog=(v["cog"] + 10) % 360) for v in bigviews]
    ts = []
    for k in range(5):
        moved = [dict(v, lon=v["lon"] + 0.0001, cog=(v["cog"] + 10) % 360) for v in moved]
        t0 = time.perf_counter()
        bigl.update(moved)
        ts.append((time.perf_counter() - t0) * 1000)
    t0 = time.perf_counter()
    n_idle = bigl.update(moved)
    t_idle = (time.perf_counter() - t0) * 1000
    print(f"INFO 5000 vehicles: first {t_first:.0f} ms, all moved median {statistics.median(ts):.0f} ms, idle {t_idle:.1f} ms", flush=True)
    check(n_idle == 0 and t_idle < 100 and statistics.median(ts) < 1500, f"5,000 update in time: all moved {statistics.median(ts):.0f} ms, nothing changed {t_idle:.1f} ms")
    img, _s = render([bigl.live()], QgsRectangle(31.0, 30.0, 31.3, 30.3), (600, 400))
    check(painted(img) > 1000, "5,000 vehicles render")
    bigl.remove()

    # ---- the panel part
    plugin = make_plugin()
    iface = plugin.iface
    folder = os.path.join(work, "photos")
    os.makedirs(folder)
    store = TrackStore(folder)
    now = time.time() * 1000
    pre = M.FleetModel(folder)
    eight(pre, now, store=store)
    fp = FakeFP(folder, {dv: nm for dv, nm in DEVS})
    if os.path.exists(AP.store_path()):
        os.remove(AP.store_path())
    d = D.FleetDock(plugin)
    d._fp = lambda: fp
    plugin.theme.on_change(d.refresh_theme)
    iface.mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
    d.resize(520, 800)
    d.show()
    settle()
    d.attach(folder)
    settle()
    d.refresh()
    check(d.rows.rowCount() == 8 and d.layer.live().featureCount() == 8, "eight vehicles on the table and the layer")
    v0 = d.rows.views[0]
    check(v0["vtype"] == "" and VT.COLOR_RE.match(v0["color"]) and v0["color"] == VT.default_color(v0["dev"]), "views carry vtype and color (default colour first)")
    ic = d.rows.data(d.rows.index(0, 0), Qt.ItemDataRole.DecorationRole)
    check(ic is not None and not ic.isNull(), "column 0 has a chip")
    check(d.rows.data(d.rows.index(0, 1), Qt.ItemDataRole.DecorationRole) is not None and d.rows.columnCount() == 6, "the other columns are as before")
    check(d.look.look_btn.text() == "النوع واللون" and d.look.trail_box.text() == "إظهار المسارات", "the button and the trail box are in Arabic")
    check(d.table.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu, "the table has a context menu")
    dev1 = "dev-aaaa-0001"
    check(d.look.set_look([dev1], "truck", "#D62728"), "type and colour are set")
    f1 = {f["dev"]: f for f in d.layer.live().getFeatures()}[dev1]
    check(f1["vtype"] == "truck" and f1["fill"].startswith("214,39,40"), "the layer's feature changed at once")
    check(next(v for v in d.rows.views if v["dev"] == dev1)["vtype"] == "truck", "the table's row too")
    chip_before = d.rows.data(d.rows.index(0, 0), Qt.ItemDataRole.DecorationRole)
    check(AP.load_vehicles()[dev1] == {"type": "truck", "color": "#D62728"}, "it is on disk")
    # several, "apply to all shown"
    shown = d.visible_devs()
    d.look.set_look(shown, "pickup", "#2CA02C")
    check(all(v["vtype"] == "pickup" and v["color"] == "#2CA02C" for v in d.rows.views), "all vehicles shown can be set together")
    d.look.set_look(shown, "", "")
    check(AP.load_vehicles() == {}, "setting nothing removes the entries")
    d.look.set_look([dev1, "x"], "bus", "#9467BD")
    check(list(AP.load_vehicles()) == [dev1], "an invalid id is ignored")
    d.shutdown()
    d.deleteLater()
    settle(0.1)
    # restart: a new panel reads the file
    d = D.FleetDock(plugin)
    d._fp = lambda: fp
    plugin.theme.on_change(d.refresh_theme)
    iface.mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
    d.show()
    settle()
    d.attach(folder)
    d.refresh()
    f1 = {f["dev"]: f for f in d.layer.live().getFeatures()}[dev1]
    check(f1["vtype"] == "bus" and f1["fill"].startswith("148,103,189"), "after a restart the type and colour are still there")

    # the dialog
    tokens = plugin.theme.tokens()
    dlg = AP.LookDialog(tokens, "المركبة: شاحنة 12", "truck", "#2CA02C", "#1F77B4", 8)
    check(dlg.type.count() == 7 and dlg.type.currentData() == "truck" and len(dlg.swatches) == 16, "the dialog: seven types, sixteen colours")
    check(dlg.swatches["#2CA02C"].isChecked() and dlg.values() == ("truck", "#2CA02C", False), "the current type and colour are marked")
    dlg.swatches["#D62728"].click()
    dlg.type.setCurrentIndex(dlg.type.findData("bus"))
    dlg.all_shown.setChecked(True)
    check(dlg.values() == ("bus", "#D62728", True) and not dlg.swatches["#2CA02C"].isChecked(), "choosing changes the values")
    dlg.auto.click()
    check(dlg.values()[1] == "" and not any(b.isChecked() for b in dlg.group.buttons()), "the automatic colour clears the choice")
    dlg2 = AP.LookDialog(tokens, "x", "", "#123456", "#1F77B4", 1)
    check(dlg2.custom_btn.isVisible() or not dlg2.isVisible(), "a colour outside the palette gets a swatch of its own")
    check(dlg2.values()[1] == "#123456" and dlg2.custom_btn.isChecked() and not dlg2.all_shown.isVisibleTo(dlg2), "...and one vehicle: no 'apply to all' box")

    # volatile and the project
    prj = QgsProject.instance()
    d.refresh()
    tl = d.look.trails.live()
    vlive = d.layer.live()
    check(tl is not None and tl.customProperty("biruni/volatile") is True and vlive.customProperty("biruni/volatile") is True, "both layers are volatile")
    order = [n.layer().name() for n in prj.layerTreeRoot().findLayers()]
    check(order == [vlive.name(), tl.name()], f"the trails go under the vehicles ({order})")
    check(prj.isDirty() is False, "the project is clean")
    path = os.path.join(work, "p.qgz")
    prj.setFileName(path)
    check(prj.write(), "the project is saved")
    import zipfile  # noqa: E402

    with zipfile.ZipFile(path) as z:
        xml = z.read([n for n in z.namelist() if n.endswith(".qgs")][0]).decode("utf-8")
    check(not re.search(r'<layer-tree-layer[^>]*id="(' + re.escape(vlive.id()) + "|" + re.escape(tl.id()) + ')', xml), "neither layer has a place in the saved layer tree")
    prj.setFileName("")
    prj.setDirty(False)

    # ---- pictures
    if shots:
        os.makedirs(shots, exist_ok=True)
        iface.canvas.setDestinationCrs(vlive.crs())
        for mode, bg in (("light", "#F3F1EC"), ("dark", "#1B2229")):
            d.look.set_look([x for x, _n in DEVS[:3]], "", "")
            for dev, t, c in (("dev-aaaa-0001", "truck", "#D62728"), ("dev-aaaa-0002", "car", "#2CA02C"), ("dev-aaaa-0003", "heavy", "#FF7F0E"),
                              ("dev-aaaa-0004", "pickup", "#9467BD"), ("dev-aaaa-0005", "bus", "#0B3C5D"), ("dev-aaaa-0006", "motorcycle", "#C2185B"),
                              ("dev-aaaa-0007", "car", "#17BECF"), ("dev-aaaa-0008", "", "")):
                d.look.set_look([dev], t, c)
            d.look._force = True
            d.refresh()
            plugin.theme.set_mode(mode)
            settle(0.2)
            e = d.layer.live().extent().buffered(0.004)
            img, sc = render([d.layer.live(), d.look.trails.live()], e, (1400, 700), bg=bg)
            img.save(os.path.join(shots, f"map_{mode}.png"))
            e = QgsRectangle(31.2150, 30.0420, 31.2520, 30.0640)
            img, sc = render([d.layer.live(), d.look.trails.live()], e, (1400, 700), bg=bg, dpi=96)
            img.save(os.path.join(shots, f"map_close_{mode}.png"))
            d.select("dev-aaaa-0001")
            d.setFloating(True)
            d.resize(520, 800)
            d.show()
            settle(0.4)
            d.widget().grab().save(os.path.join(shots, f"panel_ar_{mode}.png"))
            dd = AP.LookDialog(plugin.theme.tokens(), i18n.tr("Vehicle: {name}").format(name="شاحنة 12 - محمد"), "truck", "#D62728",
                               "#1F77B4", 8)
            dd.show()
            settle(0.1)
            dd.grab().save(os.path.join(shots, f"dialog_ar_{mode}.png"))
            dd.close()
        plugin.theme.set_mode("light")
        # the seven icons, three statuses, a predicted and a quiet one, at twice the size, on both maps
        sheet = L.VehicleLayer()
        sv = []
        kinds = list(VT.TYPES) + [""]
        stat = ("moving", "stopped", "parked", "silent")
        for r in range(4):
            for c, t in enumerate(kinds):
                sv.append(vehicle_view(r * 10 + c, dev=f"veh-{r * 10 + c:06d}", lon=31.0 + c * 0.001, lat=30.0 - r * 0.001, vtype=t,
                                       status=stat[r], cog=(0, 45, 135, 270)[r] * 1.0, color=VT.PALETTE[(c * 2 + r) % 16],
                                       source="predicted" if r == 3 else "measured", label=AP.type_text(t) if r == 0 else ""))
        sheet.update(sv)
        for mode, bg in (("light", "#F3F1EC"), ("dark", "#1B2229")):
            img, _s = render([sheet.live()], QgsRectangle(30.9993, 29.9965, 31.0073, 30.0007), (1400, 560), bg=bg, dpi=192)
            img.save(os.path.join(shots, f"icons_{mode}.png"))
        sheet.remove()
    d.shutdown()
    d.deleteLater()
finally:
    shutil.rmtree(work, ignore_errors=True)
finish()
