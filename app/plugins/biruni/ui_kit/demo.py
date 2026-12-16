"""A sheet that holds one of every kit widget, built from the real widgets, for pictures and for a quick look.
Not imported by the program. ``build_sheet(plugin)`` returns a QWidget; ``testing.grab`` writes it as a PNG."""
from qgis.core import QgsGeometry, QgsPointXY
from qgis.PyQt.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)

from .. import i18n
from . import pictures
from . import tokens as tk
from .banner import Banner
from .cards import CardGrid
from .chips import Chip, Segmented
from .count import CountBar
from .dock import GAP, MARGIN, KitHeader
from .flow import FlowLayout
from .qss import kit_qss
from .section import Section
from .sentence import Sentence, Slot
from .states import StateStack

TEXT = {
    "en": {
        "location": "Location", "sentence": "Select from {target} those that {relation} {reference}",
        "target": "Streets", "relation": "intersect", "reference": "Parcels",
        "rel": [("rel_intersect", "Intersect", "Share at least one point"), ("rel_inside", "Inside", "Fall inside the reference"),
                ("rel_contain", "Contain", "Contain the reference"), ("rel_touch", "Touch", "Meet only at the border"),
                ("rel_near", "Near", "Within a distance of the reference"), ("rel_apart", "Apart", "Do not intersect it")],
        "style": [("style_single", "One symbol", "Every feature looks the same"), ("style_type", "By type", "A colour for each value"),
                  ("style_color", "Colour", "Darker for larger numbers"), ("style_size", "Size", "Bigger for larger numbers"),
                  ("style_heat", "Heat map", "Where points are dense"), ("style_cluster", "Clusters", "Nearby points are grouped")],
        "raster": [("raster_gray", "Grey", "One band in shades of grey"), ("raster_color", "Colours", "Colours by value"),
                   ("raster_shade", "Hillshade", "Light and shadow on the relief"), ("raster_rgb", "True colours", "Three bands as red, green, blue")],
        "blocked": "For point layers", "suggested": "Suggested for this layer",
        "chips": ["Colour by “density”", "Colour by “use”, 7 types", "Size by “area”"],
        "removable": ["Data: 2 conditions", "Location: Streets"],
        "seg": [("new", "New", ""), ("add", "Add", ""), ("remove", "Remove", ""), ("common", "Keep common", "")],
        "warn": "The reference layer is too large. Select part of it first.",
        "info": "This layer has a detailed style. Choosing a card replaces it; a copy is kept so you can return to it.",
        "danger": "The count could not be completed: the layer is not valid.", "success": "The style was applied to 3 layers.",
        "replace": "Replace", "again": "Try again", "select": "Select", "save": "Save as a layer",
        "empty": ("Add a vector layer first", "Open a file or choose one from the Browser.", "Add data"),
        "loading": "Reading the values…", "error": "The service did not answer", "colours": "Colours", "input": "Search the values…",
        "header": ("Parcels", "Polygons · 3,402 features"), "states": "States", "pictures": "Pictures", "shapes": "One geometry",
        "chooser": ["Streets", "Parcels", "Buildings"],
    },
    "ar": {
        "location": "الموقع", "sentence": "حدِّد من {target} العناصر التي {relation} {reference}",
        "target": "الشوارع", "relation": "تتقاطع مع", "reference": "القطع",
        "rel": [("rel_intersect", "تتقاطع", "تشترك في نقطة واحدة على الأقل"), ("rel_inside", "داخل", "تقع داخل المرجع"),
                ("rel_contain", "تحتوي", "تحتوي على المرجع"), ("rel_touch", "تلامس", "تلتقي عند الحدود فقط"),
                ("rel_near", "قريبة", "على مسافة محددة من المرجع"), ("rel_apart", "منفصلة", "لا تتقاطع معه")],
        "style": [("style_single", "رمز واحد", "كل العناصر بشكل واحد"), ("style_type", "حسب النوع", "لون لكل قيمة"),
                  ("style_color", "اللون", "أغمق للأرقام الأكبر"), ("style_size", "الحجم", "أكبر للأرقام الأكبر"),
                  ("style_heat", "خريطة حرارية", "حيث تتكاثف النقاط"), ("style_cluster", "تجميع", "تُجمَّع النقاط المتقاربة")],
        "raster": [("raster_gray", "رمادي", "نطاق واحد بدرجات الرمادي"), ("raster_color", "ألوان", "ألوان حسب القيمة"),
                   ("raster_shade", "تظليل", "ضوء وظل على التضاريس"), ("raster_rgb", "ألوان حقيقية", "ثلاثة نطاقات أحمر وأخضر وأزرق")],
        "blocked": "لطبقات النقاط", "suggested": "مقترح لهذه الطبقة",
        "chips": ["تلوين حسب «الكثافة»", "تلوين حسب «الاستخدام» (7 أنواع)", "الحجم حسب «المساحة»"],
        "removable": ["البيانات: 2 شروط", "الموقع: الشوارع"],
        "seg": [("new", "جديد", ""), ("add", "إضافة", ""), ("remove", "إزالة", ""), ("common", "المشترك", "")],
        "warn": "طبقة المرجع كبيرة جدًا. حدِّد جزءًا منها أولًا.",
        "info": "لهذه الطبقة تنسيق مفصّل. اختيار بطاقة يستبدله، وتُحفظ نسخة منه للرجوع إليها.",
        "danger": "تعذّر إكمال العد: الطبقة غير صالحة.", "success": "طُبّق التنسيق على 3 طبقات.",
        "replace": "استبدال", "again": "إعادة المحاولة", "select": "تحديد", "save": "حفظ كطبقة",
        "empty": ("أضف طبقة متجهية أولًا", "افتح ملفًا أو اختر واحدًا من المتصفح.", "إضافة بيانات"),
        "loading": "جارٍ قراءة القيم…", "error": "لم تُجب الخدمة", "colours": "الألوان", "input": "ابحث في القيم…",
        "header": ("القطع", "مضلعات · 3,402 عنصر"), "states": "الحالات", "pictures": "الصور", "shapes": "شكل واحد",
        "chooser": ["الشوارع", "القطع", "المباني"],
    },
}


def _wkb():
    """One polygon, one line, one point as WKB bytes, for shape_thumb."""
    poly = QgsGeometry.fromPolygonXY([[QgsPointXY(0, 0), QgsPointXY(8, 1), QgsPointXY(10, 6), QgsPointXY(4, 9),
                                       QgsPointXY(-1, 5), QgsPointXY(0, 0)]])
    line = QgsGeometry.fromPolylineXY([QgsPointXY(0, 0), QgsPointXY(3, 4), QgsPointXY(7, 3), QgsPointXY(10, 8)])
    point = QgsGeometry.fromPointXY(QgsPointXY(1, 1))
    return [bytes(g.asWkb()) for g in (poly, line, point)]


def _column(width):
    col = QWidget()
    col.setObjectName("KitSheetColumn")
    col.setFixedWidth(width)
    lay = QVBoxLayout(col)
    lay.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
    lay.setSpacing(GAP)
    return col, lay


def _row(*widgets, stretch=None):
    row = QHBoxLayout()
    row.setSpacing(GAP)
    for w in widgets:
        row.addWidget(w)
    if stretch:
        row.addStretch(1)
    return row


def build_sheet(plugin, lang=None, width=372):
    """Three columns the width of a dock: Select (location), Style (cards, chips), and the rest."""
    s = TEXT["ar" if (lang or i18n.lang()) == "ar" else "en"]
    t = tk.tokens(plugin)
    sheet = QWidget()
    sheet.setObjectName("KitSheet")
    sheet.setStyleSheet(kit_qss(t, "KitSheet") + f"#KitSheet {{ background: {t['border']}; }}"
                        f"#KitSheetColumn {{ background: {t['window']}; }}")
    outer = QHBoxLayout(sheet)
    outer.setContentsMargins(GAP, GAP, GAP, GAP)
    outer.setSpacing(GAP)

    # ---- column 1: Select, location --------------------------------------------------------------------
    c1, l1 = _column(width)
    target, relation, reference = Slot(s["target"]), Slot(s["relation"]), Slot(s["reference"])
    for slot in (target, reference):
        slot.set_items([(x, x) for x in s["chooser"]], s["chooser"][0] if slot is target else s["chooser"][1])
    l1.addWidget(Section(s["location"]))
    l1.addWidget(Sentence(s["sentence"], {"target": target, "relation": relation, "reference": reference}))
    rel = CardGrid()
    rel.set_cards([(k, k, title, hint) for k, title, hint in s["rel"]])
    rel.set_current("rel_intersect")
    l1.addWidget(rel)
    l1.addWidget(Banner("warning", s["warn"]))
    seg = Segmented()
    seg.set_items(s["seg"])
    seg.set_current("add")
    l1.addWidget(seg)
    chips = FlowLayout()
    chips_host = QWidget()
    chips_host.setLayout(chips)
    for text in s["removable"]:
        chips.addWidget(Chip(text, removable=True))
    l1.addWidget(chips_host)
    count = CountBar()
    count.set_result(128, 3402)
    l1.addWidget(count)
    c1b = CountBar()
    c1b.set_result(5000, 1_000_000, partial=True)
    l1.addWidget(c1b)
    c1c = CountBar()
    c1c.set_counting()
    l1.addWidget(c1c)
    btn = QPushButton(s["select"])
    btn.setObjectName("Primary")
    save = QPushButton(s["save"])
    save.setObjectName("Secondary")
    off = QPushButton(s["save"])
    off.setObjectName("Secondary")
    off.setEnabled(False)
    l1.addLayout(_row(btn, save, off, stretch=True))
    l1.addStretch(1)
    outer.addWidget(c1)

    # ---- column 2: Style --------------------------------------------------------------------------------
    c2, l2 = _column(width)
    head = KitHeader()
    head.set_glyph("palette", t)
    head.set_text(*s["header"])
    l2.addWidget(head)
    l2.addWidget(Section(s["suggested"]))
    flow_host = QWidget()
    flow = FlowLayout(flow_host)
    flow.setContentsMargins(0, 0, 0, 0)
    for i, text in enumerate(s["chips"]):
        chip = Chip(text, checkable=True)
        chip.setChecked(i == 0)
        flow.addWidget(chip)
    dis = Chip(s["chips"][2])
    dis.setEnabled(False)
    flow.addWidget(dis)
    l2.addWidget(flow_host)
    style = CardGrid()
    style.set_cards([(k, k, title, hint, s["blocked"] if k in ("style_heat", "style_cluster") else "")
                     for k, title, hint in s["style"]])
    style.set_current("style_type")
    l2.addWidget(style)
    ras = CardGrid()
    ras.set_cards([(k, k, title, hint) for k, title, hint in s["raster"]])
    ras.set_current("raster_color")
    l2.addWidget(ras)
    l2.addWidget(Banner("info", s["info"], s["replace"]))
    l2.addWidget(Banner("danger", s["danger"], s["again"]))
    l2.addWidget(Banner("success", s["success"]))
    field = QLineEdit()
    field.setPlaceholderText(s["input"])
    l2.addWidget(field)
    l2.addStretch(1)
    outer.addWidget(c2)

    # ---- column 3: states, pictures, shapes -------------------------------------------------------------
    c3, l3 = _column(width)
    l3.addWidget(Section(s["states"]))
    stacks = []
    for kind in ("empty", "loading", "error"):
        st = StateStack()
        st.setFixedHeight(190 if kind == "empty" else 150)
        if kind == "empty":
            st.show_empty("map", s["empty"][0], s["empty"][1], s["empty"][2])
        elif kind == "loading":
            st.show_loading(s["loading"])
        else:
            st.show_error(s["error"])
        frame = QFrame()
        frame.setObjectName("Card")
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.addWidget(st)
        l3.addWidget(frame)
        stacks.append(st)
    l3.addWidget(Section(s["pictures"]))
    names = pictures.NAMES
    big = QWidget()
    gl = FlowLayout(big, equal=True)
    gl.setContentsMargins(0, 0, 0, 0)
    for n in names:
        lab = QLabel()
        lab.setPixmap(pictures.picture(n, t, (80, 54), sheet.devicePixelRatioF(), sheet.isRightToLeft()))
        gl.addWidget(lab)
    l3.addWidget(big)
    l3.addWidget(Section(s["shapes"]))
    shapes = QHBoxLayout()
    for wkb in _wkb():
        lab = QLabel()
        lab.setPixmap(pictures.shape_thumb(wkb, t, 64, sheet.devicePixelRatioF()))
        shapes.addWidget(lab)
    shapes.addStretch(1)
    l3.addLayout(shapes)
    l3.addStretch(1)
    outer.addWidget(c3)
    sheet.states = stacks
    sheet.resize(sheet.sizeHint())
    return sheet
