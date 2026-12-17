r"""The draft pages of the site (docs/site_drafts): proofs of every claim, banned words, the two languages in step,
the CSP, and the table that scripts/build_pro_sheet.py writes.

Run:  engine\bin\python-qgis.bat tests\test_site_drafts.py
"""
import glob
import json
import os
import re
import sys
from html.parser import HTMLParser

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
DRAFTS = os.path.join(ROOT, "docs", "site_drafts")
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.stdout.reconfigure(encoding="utf-8")

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], False)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider  # noqa: E402

provider = BiruniProvider()  # a Python reference, or its virtual methods die with the wrapper
QgsApplication.processingRegistry().addProvider(provider)
import build_pro_sheet  # noqa: E402
from biruni.arcpy_compat.registry import COVERAGE  # noqa: E402
from biruni.secure import csp  # noqa: E402

failures = []
REQUIRED = ["free", "from-arcgis-pro", "limits"]      # pro-levels and arabic wait for the Esri links and the demo pictures
BANNED = {
    "title deeds": re.compile(r"\bdeeds?\b|صك"),
    "ECW": re.compile(r"ECW"),
    "AI assistant": re.compile(r"AI assistant|مساعد ذكي"),
    "a price": re.compile(r"[$€£]\s?\d|\d\s?(USD|دولار|ريال|جنيه)"),
    "an em dash": re.compile("—"),
}


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8-sig", newline="") as f:
        return f.read()


def flat(text):
    return re.sub(r"\s+", " ", text)


class Page(HTMLParser):
    """Counts and collects what the rules below look at; `lang` is the language of the section we are in."""

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.lang = None
        self.count = {"en": {"h2": 0, "tr": 0, "li": 0}, "ar": {"h2": 0, "tr": 0, "li": 0}}
        self.claims = {"en": [], "ar": []}
        self.unmarked = []          # p and li of the body without data-claim
        self.bad_attrs, self.scripts_src, self.images = [], [], []
        self.counts_printed = {}    # data-count name -> text
        self.status = None
        self._count_name = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for k in a:
            if k == "style" or re.match(r"on\w+$", k):
                self.bad_attrs.append(f"{tag} {k}")
        if tag == "script" and "src" in a:
            self.scripts_src.append(a["src"])
        if tag == "img":
            self.images.append(a.get("src", ""))
        if tag == "meta" and a.get("name") == "biruni-draft":
            self.status = a.get("content")
        if tag == "section" and a.get("lang") in ("en", "ar"):
            self.lang = a["lang"]
        if self.lang is None:
            return
        if tag in self.count[self.lang]:
            self.count[self.lang][tag] += 1
        if tag in ("p", "li"):
            if "data-claim" in a:
                self.claims[self.lang].append(a["data-claim"].split())
            else:
                self.unmarked.append(tag)
        if "data-count" in a:
            self._count_name = a["data-count"]

    def handle_endtag(self, tag):
        if tag == "section":
            self.lang = None

    def handle_data(self, data):
        if self._count_name:
            self.counts_printed.setdefault(self._count_name, set()).add(data.strip())
            self._count_name = None


# --- the pages ----------------------------------------------------------------------------------------------------------
pages = {os.path.splitext(os.path.basename(p))[0]: p for p in sorted(glob.glob(os.path.join(DRAFTS, "*.html")))}
check(all(n in pages for n in REQUIRED), f"pages present: {sorted(pages)} (of 5; pro-levels and arabic are not written yet)")
html = {n: read(os.path.relpath(p, ROOT)) for n, p in pages.items()}
parsed = {n: Page(h) for n, h in html.items()}

for name, text in html.items():
    hits = [k for k, rx in BANNED.items() if rx.search(text)]
    check(not hits, f"{name}: banned words and marks, 0 hits {hits}")

# --- proofs ----------------------------------------------------------------------------------------------------------------
with open(os.path.join(DRAFTS, "claims.json"), encoding="utf-8") as f:
    CLAIMS = json.load(f)["claims"]
with open(os.path.join(DRAFTS, "sources.json"), encoding="utf-8") as f:
    SOURCES = {s["id"]: s for s in json.load(f)["sources"]}
COUNTS = {"arcpy-supported": sum(1 for v in COVERAGE.values() if v[0] == "supported"),
          "arcpy-partial": sum(1 for v in COVERAGE.values() if v[0] == "partial")}


def code_files(scope, exclude):
    out = []
    for folder, dirs, names in os.walk(os.path.join(ROOT, scope)):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for n in names:
            full = os.path.join(folder, n)
            rel = os.path.relpath(full, ROOT).replace(os.sep, "/")
            if n.endswith(".py") and not any(rel.startswith(x) for x in exclude):
                out.append(full)
    return out


def verify(check_):
    """(ok, text) for one check of a claim."""
    kind = check_["kind"]
    if kind == "file":
        ok = flat(check_["text"]) in flat(read(check_["path"]))
        return ok, f"{check_['path']} holds {check_['text'][:50]!r}"
    if kind == "code":
        ok = check_["symbol"] in read(check_["path"])
        tp = os.path.join(ROOT, check_["test"])
        ok = ok and os.path.isfile(tp) and check_["test_has"] in read(check_["test"])
        return ok, f"{check_['path']} has {check_['symbol'][:40]!r}; {check_['test']} has {check_['test_has'][:30]!r}"
    if kind == "absent":
        rx = re.compile(check_["pattern"], re.IGNORECASE)
        hits = []
        for p in code_files(check_["scope"], check_.get("exclude", [])):
            with open(p, encoding="utf-8", errors="replace") as f:
                hits += [f"{os.path.relpath(p, ROOT)}:{n}" for n, line in enumerate(f, 1) if rx.search(line)]
        return not hits, f"no match of /{check_['pattern'][:40]}/ in {check_['scope']} {hits[:3]}"
    if kind == "count":
        return check_["name"] in COUNTS, f"count {check_['name']} = {COUNTS.get(check_['name'])}"
    if kind == "source":
        srcs = [SOURCES.get(i) for i in check_["ids"]]
        ok = all(s and s["verified"] and s["checked"] and 0 < len(s["quote"].split()) <= 25 for s in srcs)
        return ok, f"sources {check_['ids']}"
    if kind in ("owner", "pending"):
        return True, kind
    return False, f"unknown kind {kind}"


bad_claims = [(cid, why) for cid, c in CLAIMS.items() for ck in c["checks"] for ok, why in [verify(ck)] if not ok]
check(not bad_claims, f"every claim has its proof: {len(CLAIMS)} claims, {len(bad_claims)} without {bad_claims[:3]}")
used = {c for p in parsed.values() for lang in ("en", "ar") for ids in p.claims[lang] for c in ids}
check(used <= set(CLAIMS), f"every data-claim of the pages is in claims.json {sorted(used - set(CLAIMS))}")
print("     claims no page uses:", sorted(set(CLAIMS) - used))
for name, p in parsed.items():
    check(not p.unmarked, f"{name}: every p and li carries data-claim ({len(p.unmarked)} do not)")
    check(sorted(map(sorted, p.claims["en"])) == sorted(map(sorted, p.claims["ar"])),
          f"{name}: both languages make the same claims")
none = sum(ids == ["none"] for p in parsed.values() for ids in p.claims["en"])
print(f"     sentences marked 'none' (no fact to prove): {none}")

# --- pending and owner statements -----------------------------------------------------------------------------------------
for name, p in parsed.items():
    ids = {c for lang in ("en", "ar") for lst in p.claims[lang] for c in lst}
    pending = sorted(c for c in ids if any(ck["kind"] == "pending" for ck in CLAIMS[c]["checks"]))
    owner = sorted(c for c in ids if any(ck["kind"] == "owner" for ck in CLAIMS[c]["checks"]))
    print(f"     {name}: status {p.status}, PENDING {pending}, owner statements {owner}")
    check(p.status in ("pending", "ready"), f"{name}: marked pending or ready")
    check(not (p.status == "ready" and pending), f"{name}: a page marked ready has no PENDING claim")

# --- the two languages --------------------------------------------------------------------------------------------------------
for name, p in parsed.items():
    check(p.count["en"] == p.count["ar"], f"{name}: en and ar have equal h2, tr and li {p.count['en']} {p.count['ar']}")
    check(not p.bad_attrs and not p.scripts_src and not [i for i in p.images if re.match(r"(https?:)?//", i)],
          f"{name}: no style= or on...= attribute, no script src, no external image {p.bad_attrs}")
    for key, value in COUNTS.items():
        shown = p.counts_printed.get(key)
        if shown is not None:
            check(shown == {str(value)}, f"{name}: the number printed for {key} is {value} {shown}")
    try:
        csp.add_csp(html[name], img=("'self'",))
        ok = True
    except Exception as e:  # noqa: BLE001
        ok = False
        print("     ", e)
    check(ok, f"{name}: csp.add_csp(img 'self') accepts the page")

# --- the table of the ArcGIS Pro names -------------------------------------------------------------------------------------------
from biruni.commands import CATALOG  # noqa: E402
from biruni.learn.dictionary import TERMS  # noqa: E402

registry = QgsApplication.processingRegistry()
KEPT = [x for x in TERMS if x[0] not in build_pro_sheet.NOT_PRO]
expected = sum(1 for _n, t, _x in KEPT if t in CATALOG or registry.algorithmById(t) is not None)
tables, left = {}, {}
for lang in ("en", "ar"):
    rows, left[lang] = build_pro_sheet.resolve(lang)
    tables[lang] = build_pro_sheet.table_html(rows, lang)
    check(len(rows) == expected, f"the generated table ({lang}) has one row for each resolved pair: {len(rows)} of {len(KEPT)}")
print(f"     pairs left out because the target is not found: {left['en']}")
check(left["en"] == len(KEPT) - expected, "the left-out pairs are counted")
check(build_pro_sheet.NOT_PRO <= {x[0] for x in TERMS}, "every name left out as not a Pro command is in the dictionary")
page = html["from-arcgis-pro"]
check(build_pro_sheet.apply(page, tables) == page, "the page holds the generated table as it is now (run scripts/build_pro_sheet.py)")
check(page.count("<!-- TERMS:BEGIN -->") == 2 and page.count("<!-- TERMS:END -->") == 2, "two TERMS blocks, one for each language")
rows_en = parsed["from-arcgis-pro"].count["en"]["tr"]
check(rows_en == expected + 1, f"the page shows {rows_en - 1} rows plus the header row")

# --- proofs that need the code, not only its text ---------------------------------------------------------------------------------------
from biruni.arcgis import cim, reader  # noqa: E402
from biruni.i18n import load_strings  # noqa: E402
from biruni.learn import lessons, locator  # noqa: E402

check(locator.ArcGISNamesFilter(None).prefix() == "ag", "ArcGISNamesFilter: the search prefix is 'ag'")
check(hasattr(lessons.LearnDock, "_fill_terms"), "the Learn panel has the dictionary page (_fill_terms)")
listed = ["CIMUtilityNetworkLayer", "CIMParcelFabricLayer", "CIMNetworkDatasetLayer", "CIMMosaicLayer",
          "CIMKnowledgeGraphLayer", "CIMAnnotationLayer", "CIMDimensionLayer", "CIMOrientedImageryLayer",
          "CIMLASDatasetLayer", "CIMPointCloudLayer", "CIMSceneServiceLayer", "CIMGraphicsLayer", "CIMTopologyLayer"]
check(all(t in reader._UNSUPPORTED and "not supported" in reader._unsupported_reason(t) for t in listed),
      "the layer types of the limits page are all skipped with a reason")
check("topology layers are not supported" in reader._unsupported_reason("CIMTopologyLayer"),
      "a topology layer is skipped: topology layers are not supported")
check(cim.translate_expression("var a = $feature.name; return a;", "Arcade")[2] is False
      and cim.translate_expression("Upper($feature.name)", "Arcade")[2] is True,
      "translate_expression: a code block is not exact, a one-line expression is")
check("enterprise geodatabase (SDE)" in read("app/plugins/biruni/arcgis/reader.py"), "reader: the SDE message (enterprise geodatabase (SDE))")
check("Microsoft Access Database Engine" in read("app/plugins/biruni/arcgis/reader.py"),
      "reader: the .mdb message (Microsoft Access Database Engine)")
places = build_pro_sheet.ribbon_places()
check(places.get("add_postgis", [("", "")])[0][0] == "Data", "PostGIS is on the Data tab, as the SDE sentence says")
check(CATALOG["basemap"].label == "Basemap", "the Basemap button is called Basemap")
ar = load_strings("ar")
check(ar.get("Basemap") and "خريطة أساس" in ar["Basemap"], "the Arabic Basemap button is the one the Arabic sentence names")
check(ar.get("Readiness scan") == "فحص الجاهزية للانتقال" and ar.get("Learn") == "تعلّم" and ar.get("Help") == "مساعدة",
      "the Arabic names of the readiness scan, the Learn panel and the Help menu match the program")

print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED")
sys.exit(1 if failures else 0)
