"""The engine's own windows (Options, Plugin Manager): texts in the user's language and without the engine's name,
a help page in the colours of the theme, and a page list wide enough to be read.

python-qgis.bat tests/test_sweep_engine_windows.py
"""
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "app", "plugins")]
from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
from qgis.PyQt.QtCore import QTranslator, Qt  # noqa: E402
from qgis.PyQt.QtGui import QStandardItem, QStandardItemModel  # noqa: E402
from qgis.PyQt.QtWidgets import QDialog, QSplitter, QTextBrowser, QTreeView, QVBoxLayout, QWidget  # noqa: E402

from biruni import engine_pages, window_skin  # noqa: E402

FOLDER = os.path.join(ROOT, "app", "plugins", "biruni", "resources", "engine_texts")
ARABIC = re.compile("[\u0600-\u06ff]")
fails = []


def check(name, ok, got=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  {got!r:.200}"))
    if not ok:
        fails.append(name)


def translator(lang):
    t = QTranslator()
    assert t.load(os.path.join(FOLDER, lang + ".qm"))
    return t


# ---- Arabic: no text of one window stays English while the same text has an Arabic translation
data = json.load(open(os.path.join(FOLDER, "ar.json"), encoding="utf-8"))
english = [(c, k) for c, rows in data.items() if c for k, v in rows.items()
           if k in data[""] and ARABIC.search(data[""][k]) and not ARABIC.search(v) and v != "Biruni"]
check("ar: no window keeps the English of a translated text", not english, (len(english), english[:2]))
ar = translator("ar")
help_key = next(k for k in data[""] if k.startswith("<h3>All Plugins"))
for context, source in (("QgsPluginManager", help_key), ("QgsOptions", "QGIS restart required"),
                        ("QgsOptionsBase", "Font <i>(QGIS restart required)</i>")):
    got = ar.translate(context, source.encode("utf-8"))
    check(f"ar: {context} {source[:30]!r} is Arabic", bool(ARABIC.search(got)), got)

# ---- the engine's own file, as the installer patches it (the Plugin Manager builds its page before the plugin loads)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import engine_catalogue  # noqa: E402

kept = os.path.join(engine_catalogue.KEPT, "qgis_ar.qm")
if not os.path.exists(kept):
    kept = os.path.join(QgsApplication.i18nPath(), "qgis_ar.qm")
with open(kept, "rb") as f:
    merged = engine_catalogue.merge(f.read(), data)
whole = QTranslator()
assert whole.loadFromData(merged)
got = whole.translate("QgsPluginManager", help_key.encode("utf-8"))
check("ar: the patched engine file has the Plugin Manager's page in Arabic", bool(ARABIC.search(got)), got)

# ---- every language: the two options of the engine's own project do not name it
for path in glob.glob(os.path.join(FOLDER, "*.json")):
    lang = os.path.basename(path)[:-5]
    t = translator(lang)
    got = [t.translate("QgsOptionsBase", s) for s in ("Show QGIS news feed on welcome page",
                                                      "Check QGIS version at startup")]
    check(f"{lang}: the news and version options do not say QGIS", all(g and "QGIS" not in g for g in got), got)

# ---- the Plugin Manager's help: no dark blocks on a light window
window = QDialog()
view = QTextBrowser(window)
view.setObjectName("wvDetails")
QVBoxLayout(window).addWidget(view)
view.setHtml('<p style="background-color:#2d2d2d;"><span style="color:#ffffff; background-color:#2d2d2d;">help</span>'
             '<span style="color:#ff0000;">red</span></p>')
light = {"base": "#ffffff", "text": "#102030", "mid": "#cccccc"}
window_skin.dress(window, light)
html = view.toHtml().lower()
check("plugin help: no block of the dark palette is left", "#2d2d2d" not in html, html[-400:])
check("plugin help: the words take the theme's colour", "#102030" in html and "#ffffff" not in html, html[-400:])
check("plugin help: a warning colour stays", "#ff0000" in html)

# ---- the page list of Options is as wide as its longest name, once
window = QWidget()
split = QSplitter(window)
split.setObjectName("mOptionsSplitter")
split.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
box, rest = QWidget(), QWidget()
tree = QTreeView(box)
tree.setObjectName("mOptionsTreeView")
tree.header().hide()
QVBoxLayout(box).addWidget(tree)
split.addWidget(box)
split.addWidget(rest)
model = QStandardItemModel()
model.appendRow(QStandardItem("أنظمة الإحداثيات والتحويلات بينها " * 2))
tree.setModel(model)
QVBoxLayout(window).addWidget(split)
window.resize(1100, 500)
window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
window.show()
app.processEvents()
split.setSizes([150, 946])
app.processEvents()
widen = getattr(engine_pages, "widen_list", None)
if widen:
    widen(window)
app.processEvents()
need = tree.sizeHintForColumn(0)
check("options: the page list shows its names whole", tree.viewport().width() >= min(need, 1100 * 2 // 5),
      (tree.viewport().width(), need))
split.setSizes([150, 946])
if widen:
    widen(window)
app.processEvents()
check("options: a width the user chose afterwards stays", split.sizes()[0] < 200, split.sizes())

print("ALL PASS" if not fails else f"{len(fails)} FAILED")
sys.stdout.flush()
os._exit(1 if fails else 0)
