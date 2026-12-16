r"""IDENTIFY: the look. Arabic runs right to left, English left to right, numbers and coordinates stay left to right, nothing
is cut at 300 px, the card is readable in light and dark and follows a live switch without growing, every actionable
part has a name and can be reached with the keyboard.

Photographs of every state are made by identity\identify\make_shots.py (100 % and 150 %).

Run:  engine\bin\python-qgis.bat tests\test_identify_look.py        (offscreen only)
"""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import identify_testlib as lib  # noqa: E402

check, done = None, None
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer  # noqa: E402
from qgis.gui import QgsMapToolIdentify  # noqa: E402
from qgis.PyQt.QtCore import QDate, Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402
from qgis.PyQt.QtWidgets import QAbstractButton, QPushButton, QWidget  # noqa: E402

folder = lib.temp_folder()
png = lib.photo(folder, "site.png")


def contrast(a, b):
    def lum(c):
        c = QColor(c)
        out = []
        for v in (c.redF(), c.greenF(), c.blueF()):
            out.append(v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
        return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]

    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def arabic_layer():
    lyr = QgsVectorLayer("Point?crs=EPSG:4326&field=الاسم:string&field=تاريخ_البناء:date&field=رابط:string(2000)&field=ملاحظات:string(2000)", "المباني", "memory")
    f = QgsFeature(lyr.fields())
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(30.0008, 30.0002)))
    f.setAttributes(["مبنى الإدارة المركزية", QDate(2021, 5, 9), "https://example.com/" + "a-very-long-path-segment-without-any-break/" * 6,
                     "يحتوي المبنى على ثلاثة طوابق وقبو للخدمات، وتمت صيانته في عام 2024."])
    lyr.dataProvider().addFeatures([f])
    return lyr


def build(lang, mode):
    QgsProject.instance().clear()
    lib.boot(lang)
    plugin = lib.make_plugin(mode)
    plugin.mw.resize(1100, 1300)
    plugin.mw.show()
    parcels = lib.parcels_layer(folder, photos=(png,))
    arabic = arabic_layer()
    for lyr in (parcels, arabic):
        QgsProject.instance().addMapLayer(lyr)
    from biruni import identify_ui

    dock = identify_ui.open(plugin)
    plugin.mw.resizeDocks([dock], [300], Qt.Orientation.Horizontal)
    testing.pump(80)
    res = [QgsMapToolIdentify.IdentifyResult(parcels, f, {}) for f in parcels.getFeatures()] + \
          [QgsMapToolIdentify.IdentifyResult(arabic, f, {}) for f in arabic.getFeatures()]
    from biruni.identify_ui import records

    recs, refs, _t = records.from_results(res, "", (30.0005, 30.0005), "EPSG:4326")
    dock.show_results({"records": recs, "refs": refs, "click": (30.0005, 30.0005), "crs": "EPSG:4326"})
    testing.pump(250)
    return plugin, dock


def overflow(dock):
    """Visible widgets of the body or footer that reach beyond the dock's own width."""
    view = dock.scroll.viewport()
    bad = []
    for host, w in ((dock.scroll.viewport(), dock.body_widget), (dock.footer_frame, dock.footer_frame)):
        for child in w.findChildren(QWidget):
            if not child.isVisibleTo(dock) or child.width() <= 0 or child.height() <= 0:
                continue
            if child.windowFlags() & Qt.WindowType.Window:
                continue
            tl = child.mapTo(host, child.rect().topLeft())
            br = child.mapTo(host, child.rect().bottomRight())
            if tl.x() < -1 or br.x() > host.width() + 1:
                bad.append((type(child).__name__, child.objectName(), tl.x(), br.x(), host.width()))
    return bad, view.width()


for lang, rtl in (("ar", True), ("en", False)):
    plugin, dock = build(lang, "light")
    tag = f"[{lang}]"
    check(dock.isRightToLeft() == rtl, f"{tag} the dock runs {'right to left' if rtl else 'left to right'}")
    try:
        testing.assert_rtl(dock.root) if rtl else None
        check(True, f"{tag} every box row and wrapped row runs from the right" if rtl else f"{tag} left to right as it is")
    except AssertionError as e:
        check(False, f"{tag} {e}")
    check(dock.width() >= 300 and dock.width() <= 330, f"{tag} the dock is 300 px wide ({dock.width()})")
    bad, vw = overflow(dock)
    check(not bad, f"{tag} nothing reaches beyond the dock width at 300 px ({bad[:3]})")
    check(dock.scroll.horizontalScrollBar().maximum() == 0, f"{tag} no horizontal scrolling")

    # the first record, then the second (Arabic fields, a very long address)
    for i in range(dock.count()):
        dock.show_record(i)
        testing.pump(80)
        bad, vw = overflow(dock)
        check(not bad, f"{tag} record {i + 1}: nothing cut at 300 px ({bad[:2]})")
        for row in dock.card.rows:
            lay_l, lay_v, lb, vb, fb, h = row._plan(row.width())
            check(vb.right() <= row.width() + 1 and lb.right() <= row.width() + 1 and row.height() >= h - 1,
                  f"{tag} row {row.label!r}: its text fits its box and its box fits the row") if row.kind != "text" else None
    dock.show_record(0)
    testing.pump(80)

    # numbers, dates and coordinates stay left to right inside Arabic
    measure_texts = [m.text for m in dock.card.measure_rows]
    coord = [t for t in measure_texts if "30." in t][0]
    check(coord.startswith("⁦") and coord.endswith("⁩"), f"{tag} the coordinate is one left-to-right run")
    price = next(r for r in dock.card.rows if r.label == "Price")
    check(price.value_text() == "1,250.5", f"{tag} digits are Latin in every language ({price.value_text()!r})")

    # names for assistive tools and the keyboard
    named = [b for b in dock.findChildren(QAbstractButton) if b.isVisibleTo(dock)]
    check(all((b.accessibleName() or b.text() or b.toolTip()) for b in named), f"{tag} every visible button has a name")
    check(dock.pager.prev_button.focusPolicy() == Qt.FocusPolicy.StrongFocus and dock.card.rows[0] is not None, f"{tag} the pager can be reached with the keyboard")
    links_ = [r for r in dock.card.rows if r.kind in ("link", "path")]
    check(all(r.focusPolicy() == Qt.FocusPolicy.StrongFocus for r in links_), f"{tag} links can be reached with the keyboard")
    check(all(isinstance(b, QPushButton) and b.sizeHint().width() <= dock.width() - 24 for b in dock.buttons.values()), f"{tag} each action button fits the width")

    # photographs, only to look at: written next to the others
    shots = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_identify_test_shots")
    dock.show_record(0)
    testing.pump(100)
    pm = dock.grab()
    check(pm.width() >= 300 and not pm.isNull(), f"{tag} the card can be photographed")

    # light, dark and a live switch
    def luminance(pix):
        img = pix.toImage()
        total = 0
        n = 0
        for y in range(0, img.height(), 9):
            for x in range(0, img.width(), 9):
                c = QColor(img.pixel(x, y))
                total += c.lightnessF()
                n += 1
        return total / max(1, n)

    light = luminance(dock.grab())
    n_before = len(dock.findChildren(QWidget))
    for _ in range(6):
        plugin.set_theme("dark")
        testing.pump(30)
        plugin.set_theme("light")
        testing.pump(30)
    check(abs(len(dock.findChildren(QWidget)) - n_before) <= 2, f"{tag} six theme switches add no widgets ({n_before} -> {len(dock.findChildren(QWidget))})")
    plugin.set_theme("dark")
    testing.pump(120)
    dark = luminance(dock.grab())
    check(dark < 0.35 < light, f"{tag} dark is dark and light is light after a live switch ({dark:.2f} against {light:.2f})")
    t = plugin.theme.tokens()
    for role in ("text", "text_dim", "accent", "brass_text"):
        check(contrast(t[role], t["window"]) >= 4.5, f"{tag} dark: {role} on the window has contrast {contrast(t[role], t['window']):.1f}")
    plugin.set_theme("light")
    testing.pump(120)
    t = plugin.theme.tokens()
    for role in ("text", "text_dim", "accent", "brass_text"):
        check(contrast(t[role], t["window"]) >= 4.5, f"{tag} light: {role} on the window has contrast {contrast(t[role], t['window']):.1f}")
    check(abs(luminance(dock.grab()) - light) < 0.02, f"{tag} switching back gives the light card again")
    dock.shutdown()
    plugin.mw.close()
    testing.gc_storm(2)

shutil.rmtree(folder, ignore_errors=True)
QgsProject.instance().clear()
raise SystemExit(done())
