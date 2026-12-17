r"""The Arabic expression editor: the engine's editor stays the owner of the text, the box in front only shows it right.

Run:  engine\bin\python-qgis.bat tests\test_expr_mirror.py      BIRUNI_EXPR_SHOTS=<folder> keeps pictures
"""
import os
import random
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication, QgsExpression, QgsExpressionContext, QgsExpressionContextScope  # noqa: E402
from qgis.core import QgsSettings, QgsVectorLayer  # noqa: E402
from qgis.gui import QgsExpressionBuilderDialog, QgsExpressionBuilderWidget  # noqa: E402
from qgis.PyQt.QtCore import QCoreApplication, QEvent, Qt  # noqa: E402
from qgis.PyQt.QtTest import QTest  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication, QWidget  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
QCoreApplication.setOrganizationName("biruni-tests")
QCoreApplication.setApplicationName("expr-mirror")
from qgis.PyQt.Qsci import QsciScintilla  # noqa: E402

from biruni.expr_mirror import hook, marks  # noqa: E402
from biruni.expr_mirror import link as lk  # noqa: E402
from biruni.expr_mirror import text as tx  # noqa: E402

QgsSettings().remove(lk.MODE)
SHOTS = os.environ.get("BIRUNI_EXPR_SHOTS", "")
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def wait(ms=60):
    QTest.qWait(ms)


layer = QgsVectorLayer("Point?field=id:integer&field=اسم_الشارع:string&field=name:string", "l", "memory")
ctx = QgsExpressionContext()
scope = QgsExpressionContextScope("s")
scope.setVariable("layer_note", "x")
ctx.appendScope(scope)
watch = hook.Watcher(QsciScintilla)
watch.install()
keep = []


def open_dialog(text):
    d = QgsExpressionBuilderDialog(layer, text, None, "generic", ctx)
    keep.append(d)
    d.resize(900, 560)
    d.show()
    d.activateWindow()
    b = d.expressionBuilder()
    sci = next(s for s in b.findChildren(QsciScintilla) if s.metaObject().className() == "QgsCodeEditorExpression")
    wait()
    if not sci.property(hook.DONE):
        watch.look_in(d)              # offscreen windows do not always get the focus
        wait()
    link = next(k for k in watch.links if k.sci is sci)
    return d, b, sci, link


def same(link):
    return link.sci.text() == link.edit.plain().replace("\n", link.eol)


# ---- the shape of the engine's widget ----------------------------------------------------------------------------------
AR = "CASE\r\nWHEN \"type\" = 'طريق رئيسي' THEN 'شارع ' || \"name\"\r\nELSE 'غير\u00a0معروف'\r\nEND"
d, b, sci, link = open_dialog(AR)
check(link.container.objectName() == "mExpressionEditorContainer" and link.wrapper.parentWidget() is link.container,
      "the engine's widget is built as expected")
check(link.edit is not None and not link.wrapper.isVisible() and link.edit.isVisible(), "Arabic text: the box is out")
check(b.expressionText() == AR and d.expressionText() == AR, "an expression that is only looked at stays byte for byte")
check(link.edit.plain() == AR.replace("\r\n", "\n"), "the box holds the same text")
check(sci.focusProxy() is link.edit, "the engine's focus lands on the box")

# ---- random edits on both sides ------------------------------------------------------------------------------------------
rnd = random.Random(7)
ALPHA = list("abc12'\"|() ,\n\t") + list("شارعسم") + ["\u00a0", "\u200c", "😀", "'شارع' || \"اسم\"", "''", "/*", "*/", "--"]
bad = 0
for i in range(1000):
    plain = link.edit.plain()
    n16 = tx.u16_index(plain, len(plain))
    a, c = sorted((tx.u16_index(plain, rnd.randint(0, len(plain))), tx.u16_index(plain, rnd.randint(0, len(plain)))))
    c = min(c, a + 6) if plain[tx.cp_index(plain, min(c, a + 6)):][:1] != "" else c
    c = tx.u16_index(plain, tx.cp_index(plain, c))
    new = rnd.choice(ALPHA)
    want = plain[:tx.cp_index(plain, a)] + new + plain[tx.cp_index(plain, c):]
    if rnd.random() < 0.5:
        link.edit.select(a, c)
        link.edit.textCursor().insertText(new)
    else:
        sci.setSelection(*link._to_line(plain, a), *link._to_line(plain, c))
        if sci.hasSelectedText():
            sci.replaceSelectedText(new)
        else:
            sci.insertAt(new, *link._to_line(plain, a))
        QApplication.processEvents()
        QApplication.processEvents()
    if link.edit is None or link.edit.plain() != want or not same(link):
        bad += 1
        if bad < 4:
            print("   ", i, repr(new), repr(want[-60:]), repr(link.edit and link.edit.plain()[-60:]))
        if link.edit is None:
            break
    if len(want) > 400:
        link.edit.selectAll()
        link.edit.textCursor().insertText("'شارع' || \"اسم\"")
check(bad == 0, f"1,000 changes in the box or in the engine: {bad} differ")

# ---- marks ------------------------------------------------------------------------------------------------------------------
T = "concat('شارع', ' - ', \"اسم\") || 'it''s' || 'عربي''آخر'"
link.edit.selectAll()
link.edit.textCursor().insertText(T)
raw = link.edit._raw()
check(raw.count(marks.MARK) == 2 and marks.MARK not in sci.text() and sci.text() == T,
      f"marks are in the box only ({raw.count(marks.MARK)})")
link.edit.selectAll()
link.edit.copy()
check(QApplication.clipboard().text() == T, "a copy has no marks")
link.edit.select(0, 0)
stops = []
for _ in range(len(T) + 5):
    stops.append(link.edit.span()[1])
    QTest.keyClick(link.edit, Qt.Key.Key_Right)
check(stops[:len(T) + 1] == list(range(len(T) + 1)), "the arrow key never stands still")
link.edit.select(len("concat('شارع'"), len("concat('شارع'"))
QTest.keyClick(link.edit, Qt.Key.Key_Backspace)
check(sci.text() == T.replace("'شارع'", "'شارع", 1), "Backspace takes the quote, not the mark")
QTest.keyClick(link.edit, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
check(sci.text() == T, f"undo brings it back: {sci.text()!r}")
link.edit.redo()
check(sci.text() == T.replace("'شارع'", "'شارع", 1), "redo works after undo")
link.edit.undo()

# ---- the engine's own buttons ------------------------------------------------------------------------------------------------
pos = tx.u16_index(T, T.index("||"))
link.edit.select(pos, pos)
b.expressionTree().expressionItemDoubleClicked.emit("upper(")
wait()
now = link.edit.plain()
check("upper(" in now and now.index("upper(") in (T.index("||"), T.index("||") + 1) and same(link),
      f"a function from the list lands at the cursor: {now!r}")
check(link.edit.span()[1] >= now.index("upper(") + 6, "the cursor goes behind it")
link.edit.undo()
check(link.edit.plain() == T and sci.text() == T, "one undo takes it back")
link.edit.selectAll()
link.edit.textCursor().insertText("'عربي' +")
wait(250)
sel = link.edit.extraSelections()
check(len(sel) == 1 and not b.isExpressionValid(), "one mark under the mistake")
link.edit.selectAll()
link.edit.textCursor().insertText("'عربي' || 'x'")
wait(250)
check(not link.edit.extraSelections() and b.isExpressionValid(), "no mark when it is right")

# ---- names while typing ----------------------------------------------------------------------------------------------------------
def offer(word):
    link.edit.selectAll()
    QTest.keyClick(link.edit, Qt.Key.Key_Delete)
    link.edit.textCursor().insertText(word)
    link.edit._offer(1)
    c = link.edit.completer
    return [c.completionModel().index(i, 0).data() for i in range(c.completionCount())]


check("upper" in offer("upp"), "offers functions")
QTest.keyClick(link.edit, Qt.Key.Key_Tab)
check(sci.text() == "upper", "Tab takes the offer")
check(offer("اسم") == ["اسم_الشارع"], "offers Arabic fields")
QTest.keyClick(link.edit, Qt.Key.Key_Return)
check(sci.text() == '"اسم_الشارع"', f"and quotes them: {sci.text()!r}")
check("@layer_note" in offer("@lay"), "offers variables")
QTest.keyClick(link.edit, Qt.Key.Key_Escape)
check(d.isVisible() and not link.edit.completer.popup().isVisible(), "Esc closes the list only")
link.edit.selectAll()
link.edit.textCursor().insertText("a")
QTest.keyClick(link.edit, Qt.Key.Key_Tab)
check(sci.text() == "a\t", "Tab writes a tab as in the engine's editor")

# ---- switching and faults ----------------------------------------------------------------------------------------------------------
link.edit.selectAll()
link.edit.textCursor().insertText(T)
link.button.click()
check(link.edit is None and link.wrapper.isVisible() and sci.text() == T, "back to the standard editor with the text")
sci.setText(T + " || 'ب'")
wait()
check(link.edit is None, "it stays back when the person chose so")
link.button.click()
check(link.edit is not None and link.edit.plain().endswith("'ب'"), "and out again")
old = link.edit.plain
link.edit.plain = lambda: 1 / 0
link.edit.textCursor().insertText("z")
wait()
check(link.edit is None and link.wrapper.isVisible() and not link.row.isVisible() and "شارع" in sci.text(),
      "a fault brings the engine's editor back")

d2, b2, sci2, l2 = open_dialog('"id" > 5')
check(l2.edit is None and l2.wrapper.isVisible(), "an expression without Arabic keeps the engine's editor")
sci2.setText('"id" > 5 OR "name" = \'م')
sci2.setCursorPosition(0, 23)
wait()
check(l2.edit is not None and l2.edit.span()[1] == 23, f"it changes with the first Arabic letter: {l2.edit and l2.edit.span()}")
before = l2.edit.colours.formats[tx.STRING].foreground().color().name()
watch.restyle()
check(l2.edit.plain() == sci2.text() and before, "a new theme leaves the text alone")

d3, b3, sci3, l3 = open_dialog("'ب'\r || 1")
check(l3.edit is None, "a text that cannot come back unchanged stays in the engine's editor")
big = "'ب' || concat(" + ", ".join(["\"id\""] * 5000) + ")"
t0 = time.perf_counter()
d4, b4, sci4, l4 = open_dialog(big)
check(l4.edit is not None and same(l4), f"{len(big)} characters open")
t0 = time.perf_counter()
for _ in range(10):
    l4.edit.textCursor().insertText("1")
check((time.perf_counter() - t0) / 10 < 0.15, f"a key in {len(big)} characters: {(time.perf_counter() - t0) * 100:.0f} ms")
small = "'ب' || concat(" + ", ".join(["\"id\""] * 300) + ")"
l4.edit.selectAll()
l4.edit.textCursor().insertText(small)
t0 = time.perf_counter()
for _ in range(20):
    l4.edit.textCursor().insertText("1")
check((time.perf_counter() - t0) / 20 < 0.03, f"a key in {len(small)} characters: {(time.perf_counter() - t0) * 50:.1f} ms")
w = QWidget()
t0 = time.perf_counter()
for _ in range(10000):
    watch._focus(None, None)
check((time.perf_counter() - t0) / 10000 < 5e-5, "the watcher costs nothing")

QgsSettings().setValue(lk.MODE, "off")
d5, b5, sci5, l5 = open_dialog("'ب'")
check(l5.edit is None and l5.row.isVisible(), "switched off in the settings: only the button")
QgsSettings().remove(lk.MODE)

if SHOTS:
    from qgis.gui import QgsCodeEditor  # noqa: F401
    S = ("CASE\nWHEN \"type\" = 'طريق رئيسي' THEN 'شارع ' || \"name\"\nWHEN \"name\" LIKE '%مياه%' THEN 'محطة مياه رقم '"
         " || \"id\" || ' (شمال)'\nELSE 'غير معروف'\nEND\n|| concat(\"الاسم\", ' - ', 'شارع', \"الحي\")\n|| 'الاسم: ' || \"name_ar\"")
    d6, b6, sci6, l6 = open_dialog(S)
    wait(300)
    d6.grab().save(os.path.join(SHOTS, "expr_box.png"))

watch.uninstall()
wait()
check(l2.sci.focusProxy() is None and l2.wrapper.isVisible() and "م" in sci2.text(), "without Biruni the dialog is as it was")
for x in keep:
    x.hide()
QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
print("FAILED" if failures else "ALL OK", len(failures))
sys.stdout.flush()
os._exit(1 if failures else 0)
