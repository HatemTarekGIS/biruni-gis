r"""The leftovers of the identity overhaul, without the whole program: the pages of HTML and the logs of the engine's
windows take Biruni's colours (and follow a change of theme), the map canvases of the coordinate-system chooser and the
georeferencer are not white in the dark, a processing tool's window has room around its form, a print layout has a dark
desk, Biruni's own windows redraw themselves on a change of theme, the engine's slow windows give a waiting cursor, and
the Vault wraps its empty states and chips in a narrow dock and says everything of a row in its tip.

Run:  engine\bin\python-qgis.bat tests\test_leftovers.py
"""
import os
import sys
import tempfile
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

from qgis.core import QgsApplication, QgsSettings  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtGui import QAction, QColor, QFont  # noqa: E402
from qgis.PyQt.QtWidgets import (QApplication, QDialog, QGraphicsView, QMainWindow, QTextBrowser, QTreeView,  # noqa: E402
                                 QVBoxLayout, QWidget)

from biruni import i18n, theme, window_look, window_skin  # noqa: E402
from biruni.theme import TOKENS  # noqa: E402

i18n.init("ar")
app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
app.setFont(QFont("Segoe UI", 9))
bad = []


def check(name, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + name, extra)
    if not ok:
        bad.append(name)


def pump(n=5):
    for _ in range(n):
        app.processEvents()


DARK, LIGHT = TOKENS["dark"], TOKENS["light"]


def colours(view):
    """Every foreground colour in a text view (lower case, as #rrggbb)."""
    out, block = set(), view.document().begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            out.add(it.fragment().charFormat().foreground().color().name().lower())
            it += 1
        block = block.next()
    return out


# ---- the colours of a page of HTML --------------------------------------------------------------------------------
html = window_skin.recolour('<span style="color:#000000">a</span><span style="color:#589632">b</span>', DARK,
                            window_skin.PAGE_INKS)
check("the engine's black and green become the text and the brass of the dark theme",
      DARK["text"].lower() in html.lower() and DARK["brass"].lower() in html.lower() and "589632" not in html)
back = window_skin.recolour(html, LIGHT, window_skin.PAGE_INKS)
check("and a change of theme turns them into the light ones", LIGHT["text"].lower() in back.lower()
      and LIGHT["brass"].lower() in back.lower() and DARK["text"].lower() not in back.lower())

page = QTextBrowser()
page.setObjectName("teMetadataViewer")
page.setHtml('<body bgcolor="#ffffff"><h1 style="color:#589632">Layer</h1>'
             '<p style="color:#000000">Name <a href="x" style="color:#729fcf">path</a></p></body>')
check("the information page was white", "bgcolor=\"#ffffff\"" in page.toHtml())
check("it is changed in the dark", window_skin.ink_info(page, DARK))
now = page.toHtml().lower()
check("with the dark paper and no green", DARK["base"].lower() in now and "589632" not in now, now[now.find("<body"):][:120])
check("a second pass changes nothing", not window_skin.ink_info(page, DARK))
check("a change to light brings the light paper", window_skin.ink_info(page, LIGHT)
      and "bgcolor=\"#ffffff\"" in page.toHtml() and LIGHT["brass"].lower() in page.toHtml().lower())

# ---- the log of a processing tool ----------------------------------------------------------------------------------
log = QTextBrowser()
log.setObjectName("txtLog")
for text in ('plain line', '<span style="color:#777777">debug</span>', '<span style="color:#b85a20">warning</span>',
             '<span style="color:#ff0000">error</span>'):
    log.append(text)
end = window_skin.ink_log(log, DARK, 0)
seen = colours(log)
check("the engine's red, brown and grey are gone from the log", not seen & {"#ff0000", "#b85a20", "#777777"}, str(seen))
check("and the danger, warning and dim colours of the dark theme are there",
      {DARK["danger"].lower(), DARK["warning"].lower(), DARK["text_dim"].lower()} <= seen, str(seen))
check("it says where it ended", end == log.document().characterCount())
log.append('<span style="color:#ff0000">error 2</span>')
end2 = window_skin.ink_log(log, DARK, end)
check("a new line is changed from there on", "#ff0000" not in colours(log) and end2 == log.document().characterCount())
window_skin.ink_log(log, LIGHT, 0)
check("a change of theme puts the colours of the other one",
      LIGHT["danger"].lower() in colours(log) and DARK["danger"].lower() not in colours(log), str(colours(log)))

# ---- canvases, the form of a processing tool, the desk of a layout --------------------------------------------------
win = QDialog()
lay = QVBoxLayout(win)
preview, other = QgsMapCanvas(), QgsMapCanvas()
preview.setObjectName("mAreaCanvas")
other.setObjectName("mMapCanvas")
form = QWidget()
form.setObjectName("QgsProcessingDialogBase")
fl = QVBoxLayout(form)
fl.setContentsMargins(0, 0, 0, 0)
tool_log = QTextBrowser()
tool_log.setObjectName("txtLog")
tool_log.append('<span style="color:#ff0000">boom</span>')
fl.addWidget(tool_log)
for w in (preview, other, form):
    lay.addWidget(w)
watched = []
window_skin.dress(win, DARK, watched.append)
check("the preview canvas is dark", preview.canvasColor() == QColor(DARK["base"]), preview.canvasColor().name())
check("the main canvas of a project is not touched", other.canvasColor() == QColor("#ffffff"))
check("the form of a processing tool has room around it",
      (fl.contentsMargins().left(), fl.contentsMargins().top(), fl.spacing()) == (14, 12, 8))
check("its log is readable and is watched", DARK["danger"].lower() in colours(tool_log) and watched == [tool_log])
window_skin.dress(win, LIGHT, watched.append)
check("the canvas follows the theme back", preview.canvasColor() == QColor(LIGHT["base"]))

desk = QGraphicsView()
window_skin.desk(desk, DARK)
check("the desk of a layout is dark in a dark theme", desk.backgroundBrush().color() == QColor(DARK["base"]))
window_skin.desk(desk, LIGHT)
check("and grey in a light one", desk.backgroundBrush().color() == QColor(LIGHT["mid"]))

# ---- Biruni's own windows redraw on a change of theme ------------------------------------------------------------
calls = []


class Mine(QDialog):
    def refresh_theme(self):
        calls.append(self)


Mine.__module__ = "biruni.fake"
mine, foreign = Mine(), QDialog()
check("only a dialog of ours with refresh_theme is asked", window_skin.restyle_biruni([mine, foreign, QWidget()]) == 1
      and calls == [mine])

# ---- the waiting cursor of the slow windows -----------------------------------------------------------------------
mw = QMainWindow()
action = QAction(mw)
action.setObjectName("mActionStyleManager")
manager = theme.ThemeManager(mw)
manager.set_mode("dark")
undo = window_look.install(SimpleNamespace(iface=SimpleNamespace(mainWindow=lambda: mw), theme=manager))
look = undo.__self__
check("no waiting cursor before", QApplication.overrideCursor() is None)
action.trigger()
check("the style manager's action gives a waiting cursor",
      QApplication.overrideCursor() is not None and QApplication.overrideCursor().shape() == Qt.CursorShape.WaitCursor)
action.trigger()
for _ in range(window_look.BUSY_CALM):
    look.busy_tick()
check("it ends when the program has been quiet for a moment", QApplication.overrideCursor() is None and not look.busy_on)
action.trigger()
look.busy_last -= 5                         # long gaps: the program was busy, the cursor stays
look.busy_tick()
check("and stays while it was not quiet", QApplication.overrideCursor() is not None and look.busy_on)
look.busy_since -= window_look.BUSY_LIMIT + 1
look.busy_tick()
check("but never longer than the limit", QApplication.overrideCursor() is None)
action.trigger()
undo()
check("unloading gives the cursor back", QApplication.overrideCursor() is None)

# ---- the lists of the locked-safe windows and the About window -------------------------------------------------------
from biruni.branding import AboutDialog  # noqa: E402
from biruni.secure.dialogs import LockDatabaseWizard  # noqa: E402
from biruni.secure.widgets import GLYPH  # noqa: E402

manager.set_mode("light")
plugin = SimpleNamespace(theme=manager, iface=SimpleNamespace(mainWindow=lambda: mw))
wizard = LockDatabaseWizard(plugin)
glyphs = [w for w in wizard.findChildren(QWidget) if w.property(GLYPH)]
check("the wizard knows which of its pictures are drawn in a theme colour", len(glyphs) >= 3, str(len(glyphs)))
check("it starts light", LIGHT["window"].lower() in wizard.styleSheet().lower())
manager.set_mode("dark")
wizard.refresh_theme()
check("and a change of theme gives it the dark style sheet", DARK["window"].lower() in wizard.styleSheet().lower()
      and LIGHT["window"].lower() not in wizard.styleSheet().lower())
header = next(w for w in glyphs if w.property(GLYPH)[2])
before = header.pixmap().toImage()
manager.set_mode("light")
wizard.refresh_theme()
check("its header picture is drawn again", header.pixmap().toImage() != before)

about = AboutDialog(plugin, None)
check("the About window starts with the light text", LIGHT["text_dim"].lower() in about.body.styleSheet().lower())
manager.set_mode("dark")
about.refresh_theme()
check("and takes the dark one", DARK["text_dim"].lower() in about.body.styleSheet().lower()
      and DARK["brass"].lower() in about.sight.styleSheet().lower())

# ---- the Vault in a narrow dock ----------------------------------------------------------------------------------
from biruni.vault.catalog import Entry  # noqa: E402
from biruni.vault.dock import TodayStrip, VaultDelegate  # noqa: E402


class Stub(QWidget):
    def __init__(self):
        super().__init__()
        self.tree = QTreeView()

    def tokens(self):
        return LIGHT


stub = Stub()
delegate = VaultDelegate(stub)
empty = Entry("empty", "e", "تخطيطات الطباعة لهذه الخريطة تظهر هنا مع صورة لصفحتها.", "layout", button="تخطيط جديد")
font = QFont("Segoe UI", 9)
narrow, wide = delegate.empty_plan(295, empty, font), delegate.empty_plan(700, empty, font)
check("an empty state puts its button under the words in a narrow dock", narrow[0] and narrow[3] > delegate.EMPTY_H,
      str(narrow))
check("and beside them in a wide one", not wide[0] and wide[3] == delegate.EMPTY_H, str(wide))
check("the words always fit their height", narrow[2] + 8 + 8 + 26 + 8 <= narrow[3])
plain = Entry("empty", "p", "Nothing here", "layout")
check("an empty state without a button never stacks", not delegate.empty_plan(295, plain, font)[0])

card = Entry("item", "c", "A long name of a layer that cannot be shown", "vector", subtitle="data.gpkg",
             path=r"D:\data\data.gpkg", facts={"count": 8, "crs": "EPSG:32636"})
card.badges = [("sealed", "good"), ("old", "warn")]
tip = delegate.tip_text(card)
check("a card's tip has its name, facts, badges and path",
      all(s in tip for s in ("A long name", "data.gpkg", "EPSG:32636", "sealed", "old", r"D:\data\data.gpkg")), tip)
check("an empty state has no tip (nothing in it is cut)", delegate.tip_text(empty) == "")

strip = TodayStrip()
strip.set_items([("a", "camera", "12 صورة جديدة"), ("b", "pencil", "3 طبقة عُدّلت"), ("c", "map-pin", "2 مشهد محفوظ جديد"),
                 ("d", "file-plus", "5 ملف جديد")], LIGHT)
strip.show()
pump()
one_row = strip.layout().heightForWidth(1200)
check("the chips of Today wrap in a narrow dock", strip.layout().heightForWidth(300) > one_row,
      f"{strip.layout().heightForWidth(300)} > {one_row}")
check("and the strip asks for less than 320 px", strip.minimumSizeHint().width() <= 320, str(strip.minimumSizeHint().width()))

QgsSettings().clear()
print("ALL PASS" if not bad else "FAILED: " + ", ".join(bad))
sys.exit(1 if bad else 0)
