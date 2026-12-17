"""Writes the table of the ArcGIS Pro names into the draft page docs/site_drafts/from-arcgis-pro.html.

The pairs come from learn/dictionary.py TERMS, the same list that the search box and the Learn panel use. A pair
whose target is not a button of the catalogue or a Processing tool of this engine is left out and counted. Where
the tool is comes from the ribbon (built here with a recording stand-in), the toolbox categories or the tool's
own group.

Run:  engine\\bin\\python-qgis.bat scripts\\build_pro_sheet.py [page.html]
"""
import html
import os
import re
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
PAGE = os.path.join(ROOT, "docs", "site_drafts", "from-arcgis-pro.html")

# A pair that the dictionary note alone would make look closer than it is: (English, Arabic) added to its note.
EXTRA = {
    "Build Parcel Fabric": ("Biruni has no parcel fabric: this builds plain plot polygons.",
                            "لا يوجد في Biruni نموذج Parcel Fabric؛ تبني هذه الأداة مضلعات قطع عادية."),
    "Divide (Parcel Fabric)": ("Biruni has no parcel fabric: this divides a plain polygon into plots.",
                               "لا يوجد في Biruni نموذج Parcel Fabric؛ تقسّم هذه الأداة مضلعًا عاديًا إلى قطع."),
}
# Search words of the dictionary that are not names of commands or tools in ArcGIS Pro: good for the search box, wrong
# in a table that says "in ArcGIS Pro".
NOT_PRO = {
    "Add Join (multiple fields)", "Bill Of Quantities", "Catasto CXF", "Check Attributes", "Curved Labels (Arabic)",
    "Field Rules", "Field To Finish", "Fuzzy Join", "Georeference (move/rotate/scale)", "Georeference (PDF)",
    "GNSS Metadata", "Label Leader Lines", "Layout Templates", "Legal Description", "Localization",
    "Map Series Index", "Metes And Bounds", "Netcad NCZ", "Package Parcel", "Panorama SXF", "Parcel Search",
    "Project Tool (layers don't line up)", "Raster To Polyline (plan)", "Save Selection", "Scale Factor",
    "Select Previous", "Share For Review", "SIGEF / Catastro GML / SIMA", "Site Calibration",
    "Spatial Definition Query", "Street Index", "TIN To LandXML", "Update Data Sources",
}
LABELS_EN = {"en": dict(tool="Toolbox", all="Toolbox, all tools", menu="menu", search="Search box"),
             "ar": dict(tool="صندوق الأدوات", all="صندوق الأدوات، كل الأدوات", menu="قائمة", search="مربع البحث")}
HEAD = {"en": ("ArcGIS Pro", "Biruni GIS", "Where", "Note"),
        "ar": ("ArcGIS Pro", "Biruni GIS", "المكان", "ملاحظة")}


def start_engine():
    from qgis.core import QgsApplication
    app = QgsApplication([], False)
    app.initQgis()
    sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
    from processing.core.Processing import Processing
    Processing.initialize()
    from biruni.algorithms import BiruniProvider
    provider = BiruniProvider()      # a Python reference, or its virtual methods die with the wrapper
    QgsApplication.processingRegistry().addProvider(provider)
    return app, provider


class _Group:
    def __init__(self, found, tab, title):
        self.found, self.tab, self.title = found, tab, title

    def large(self, *ids):
        for cid in ids:
            self.found.setdefault(cid, []).append((self.tab, self.title))

    smalls = large

    def custom(self, *_):
        pass


class _Ribbon:
    """What BiruniPlugin.build_ribbon needs of the real ribbon, writing down where each button is put."""

    def __init__(self):
        self.found, self.tabs = {}, {}

    def add_tab(self, key, title):
        self.tabs[key] = title
        return key

    def group(self, tab, title):
        return _Group(self.found, self.tabs.get(tab, tab), title)

    def clear_page(self, *_):
        pass

    def refresh_theme(self):
        pass


class _NoPlugin:
    def build_plugins_tab(self, _r):
        pass


def ribbon_places():
    from biruni.plugin import BiruniPlugin
    r = _Ribbon()
    BiruniPlugin.build_ribbon(_NoPlugin(), r)
    return r.found


def toolbox_category(target):
    from biruni.toolbox_catalog import CATEGORIES
    for _key, title, _icon, entries in CATEGORIES:
        if target in entries or "cmd:" + target in entries:
            return title
    return None


def resolve(lang):
    """([row], unresolved count) in this language ("en" or "ar"); a row is (pro, biruni, where, note)."""
    from qgis.core import QgsApplication
    from qgis.PyQt.QtCore import QCoreApplication, QTranslator

    from biruni import i18n
    from biruni.commands import CATALOG
    from biruni.learn.dictionary import TERMS
    from biruni.toolbox_catalog import LABELS

    ar = lang == "ar"
    i18n.init("ar" if ar else "en_US")
    translator = None
    if ar:
        translator = QTranslator()
        translator.load(os.path.join(QgsApplication.i18nPath(), "qgis_ar.qm"))
        QCoreApplication.installTranslator(translator)
        better = QTranslator()         # Biruni's corrections of the engine's names: the last one installed wins
        better.load(os.path.join(ROOT, "app", "plugins", "biruni", "resources", "engine_texts", "ar.qm"))
        QCoreApplication.installTranslator(better)
    tr, words = i18n.tr, LABELS_EN[lang]
    places = ribbon_places()
    parents = {}
    for cid, cmd in CATALOG.items():
        if isinstance(cmd.menu, list):
            for child in cmd.menu:
                if cid in places:
                    parents.setdefault(child, cid)
    registry = QgsApplication.processingRegistry()

    def ribbon_text(cid):
        if cid in places:
            tab, group = places[cid][0]
            return (f"تبويب «{tr(tab)}»، مجموعة «{tr(group)}»" if ar else f"{tab} tab, {group} group"), True
        if cid in parents and parents[cid] in places:
            tab, group = places[parents[cid]][0]
            menu = tr(CATALOG[parents[cid]].label).replace("\n", " ")
            return (f"تبويب «{tr(tab)}»، مجموعة «{tr(group)}»، {words['menu']} «{menu}»" if ar
                    else f"{tab} tab, {group} group, {menu} menu"), True
        return words["search"], False

    rows, unresolved = [], 0
    for pro, target, note in TERMS:
        if pro in NOT_PRO:
            continue
        if target in CATALOG:
            name = tr(CATALOG[target].label).replace("\n", " ")
            where, _ = ribbon_text(target)
        else:
            alg = registry.algorithmById(target)
            if alg is None:
                unresolved += 1
                continue
            name = tr(LABELS[target]) if target in LABELS else alg.displayName()
            category = toolbox_category(target)
            if category:
                where = f"{words['tool']}: «{tr(category)}»" if ar else f"{words['tool']}: {category}"
            else:
                where = f"{words['all']}: «{alg.group()}»" if ar else f"{words['all']}: {alg.group()}"
        text = tr(note) if note else ""
        extra = EXTRA.get(pro)
        if extra:
            text = (text + " " if text else "") + extra[1 if ar else 0]
        rows.append((pro, name, where, text))
    if translator is not None:
        QCoreApplication.removeTranslator(better)
        QCoreApplication.removeTranslator(translator)
    i18n.init("en_US")
    rows.sort(key=lambda r: r[0].casefold())     # stable: a name with two tools keeps the dictionary's order
    return rows, unresolved


def _cell(text, lang, latin_ok=True):
    """A cell's text; Latin names inside an Arabic cell are isolated so that the brackets stay in place."""
    text = html.escape(text, quote=False)
    if lang == "ar" and latin_ok and re.search(r"[A-Za-z]", text) and not re.search(r"[؀-ۿ]", text):
        return f'<span class="ltr">{text}</span>'
    return text


def table_html(rows, lang):
    head = HEAD[lang]
    out = ['<div class="tbl-wrap"><table class="plain terms">', "<thead><tr>"
           + "".join(f'<th scope="col">{h}</th>' for h in head) + "</tr></thead>", "<tbody>"]
    for pro, name, where, note in rows:
        out.append(f'<tr><th scope="row"><span class="ltr">{html.escape(pro, quote=False)}</span></th>'
                   f'<td data-h="{head[1]}">{_cell(name, lang)}</td><td data-h="{head[2]}">{_cell(where, lang)}</td>'
                   f'<td data-h="{head[3]}">{_cell(note, lang)}</td></tr>')
    out.append("</tbody></table></div>")
    return "\n".join(out)


BLOCK = re.compile(r"(<!-- TERMS:BEGIN -->)(.*?)(<!-- TERMS:END -->)", re.S)


def apply(page, tables):
    """The page with each TERMS block replaced by the table of the language of the section it sits in."""
    def put(m):
        langs = re.findall(r'<section lang="(en|ar)"', page[:m.start()])
        return m.group(1) + "\n" + tables[langs[-1]] + "\n" + m.group(3)
    return BLOCK.sub(put, page)


def main(argv):
    path = argv[1] if len(argv) > 1 else PAGE
    keep = start_engine()      # the application and the provider must stay alive
    tables, counts = {}, {}
    for lang in ("en", "ar"):
        rows, unresolved = resolve(lang)
        tables[lang], counts[lang] = table_html(rows, lang), (len(rows), unresolved)
    with open(path, encoding="utf-8", newline="") as f:
        page = f.read()
    new = apply(page, tables)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(new)
    del keep
    print(f"{counts['en'][0]} rows, {counts['en'][1]} left out (target not found); written to {path}")


if __name__ == "__main__":
    main(sys.argv)
