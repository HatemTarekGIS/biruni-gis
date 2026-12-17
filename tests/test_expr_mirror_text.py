r"""The text side of the Arabic expression editor: line breaks, positions, differences, colours, error marks.

Run:  engine\bin\python-qgis.bat tests\test_expr_mirror_text.py
"""
import os
import random
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.stdout.reconfigure(encoding="utf-8")

from qgis.core import QgsApplication, QgsExpression  # noqa: E402
from qgis.PyQt.QtGui import QTextDocument  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
from biruni.expr_mirror import text as T  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


ALPHABET = list("abcXYZ019 _\'\"()+-*/,.@") + [
    "\n", "\r\n", "\t", "\u00a0", "\u200c", "\u200e", "\U0001F600",
    "ع", "ر", "ب", "ي", "\u064b", "\ufdf2"]
# one string in ten gets one of these: a lone CR, a mixed line break, U+2028, U+2029, NUL
FORBIDDEN = ["\r", "\u2028", "\u2029", "\x00", "\n", "\r\n"]
rng = random.Random(1217)


def rand_text(top=40):
    t = "".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, top)))
    if t and rng.random() < 0.1:
        i = rng.randint(0, len(t))
        t = t[:i] + rng.choice(FORBIDDEN) + t[i:]
    return t


# --- line breaks and the round trip -----------------------------------------------------------------------------------
doc = QTextDocument()
tested = bad = refused = 0
for _ in range(10000):
    t = rand_text()
    tested += 1
    if not T.can_mirror(t):
        refused += 1
        continue
    d, eol = T.to_doc(t)
    doc.setPlainText(d)                     # the real Qt document, not a model of it
    if T.from_doc(doc.toRawText(), eol) != t:
        bad += 1
check(bad == 0, f"10,000 random strings through a real QTextDocument come back identical (bad {bad}, "
                f"refused {refused} of {tested})")
# the strings that are allowed must be plentiful, or the test above proves nothing
check(0 < refused < tested * 0.3, f"most random strings are allowed ({tested - refused}), some are not ({refused})")

crlf = "concat(\"اسم\",\u00a0'x')\r\n\u200e +\t1\r\n"
check(T.can_mirror(crlf) and T.from_doc(T.to_doc(crlf)[0].replace("\n", T.PARA), T.to_doc(crlf)[1]) == crlf,
      "CRLF text with NBSP, LRM and tab is byte-identical after the trip")
check(T.to_doc(crlf)[1] == "\r\n" and "\r" not in T.to_doc(crlf)[0],
      "the box gets single line breaks, the engine's kind is kept")
check(T.to_doc("a\nb")[1] == "\n" and T.to_doc("no break")[1] == "\n", "LF text and text without a break use LF")
for label, t in (("a lone CR", "a\rb"), ("CR at the end", "a\r"), ("LF then CRLF", "a\nb\r\nc"),
                 ("CRLF then LF", "a\r\nb\nc"), ("U+2028", "a\u2028b"), ("U+2029", "a\u2029b"), ("NUL", "a\x00b"),
                 ("a lone surrogate", "a\ud800b")):
    check(not T.can_mirror(t), f"not mirrored: {label}")
check(T.can_mirror("x" * 200000) and not T.can_mirror("x" * 200001), "200,000 characters are the limit")
check(T.can_mirror("") and T.can_mirror("\n") and T.can_mirror("\r\n\r\n"), "empty and break-only texts are allowed")

# --- Arabic detection -------------------------------------------------------------------------------------------------
check(T.has_rtl("عربي") and T.has_rtl("a ب b") and T.has_rtl("\ufdf2") and T.has_rtl("\ufe8d"),
      "Arabic letters are found")
check(T.has_rtl("\u05d0") and T.has_rtl("\u0750") and T.has_rtl("\u08a0"),
      "Hebrew and the Arabic supplements are found")
check(not T.has_rtl("upper(\"name\") + 1 \u200e \U0001F600") and not T.has_rtl(""), "Latin text, LRM and emoji are not")
check(not T.has_rtl("\u058f") and not T.has_rtl("\u0900") and not T.has_rtl("\ufb1c") and not T.has_rtl("\ufefd"),
      "the characters just outside the ranges are not")

# --- code points and UTF-16 -------------------------------------------------------------------------------------------
s = "a\U0001F600ب\U0001F600c"
check([T.u16_index(s, i) for i in range(len(s) + 1)] == [0, 1, 3, 4, 6, 7], "u16_index counts an emoji as two")
check([T.cp_index(s, i) for i in range(8)] == [0, 1, 1, 2, 3, 3, 4, 5], "cp_index: half an emoji is the emoji")
check(T.u16_index(s, 99) == 7 and T.u16_index(s, -3) == 0 and T.cp_index(s, 99) == 5,
      "positions beyond the text are cut")
ok = True
for _ in range(2000):
    t = rand_text(30)
    for i in range(len(t) + 1):
        ok = ok and T.cp_index(t, T.u16_index(t, i)) == i
    flat = t.replace("\r", "").replace("\n", " ")
    doc.setPlainText(flat)
    ok = ok and doc.characterCount() - 1 == T.u16_index(flat, len(flat))
check(ok, "cp to UTF-16 to cp is the identity, and the length agrees with Qt's own count (2,000 strings)")

# --- differences ------------------------------------------------------------------------------------------------------
check(T.diff("abc", "abc") == (3, 0, ""), "no difference")
check(T.diff("abcdef", "abXef") == (2, 2, "X"), "a changed middle")
check(T.diff("", "abc") == (0, 0, "abc") and T.diff("abc", "") == (0, 3, ""), "all inserted, all removed")
check(T.diff("aaa", "aaaa")[1:] == (0, "a") and T.diff("aaaa", "aaa")[1:] == (1, ""), "repeated letters do not overlap")
check(T.diff("a\U0001F600b", "a\U0001F601b") == (1, 1, "\U0001F601"), "an emoji is one character")
ok = True
for _ in range(3000):
    a, b = rand_text(25), rand_text(25)
    if rng.random() < 0.5:
        i = rng.randint(0, len(a))
        b = a[:i] + rand_text(4) + a[rng.randint(i, len(a)):]
    st, rem, ins = T.diff(a, b)
    ok = ok and 0 <= st <= len(a) and st + rem <= len(a) and a[:st] + ins + a[st + rem:] == b
check(ok, "applying the difference gives the new text (3,000 pairs)")

# --- colours ----------------------------------------------------------------------------------------------------------
def kinds(line, state=T.NORMAL):
    toks, st = T.tokens(line, state)
    return [(line[a:b], k) for a, b, k in toks], st


check(kinds("upper(\"اسم\") || 'عربي' + 12.5e3") == (
    [("upper", T.FUNCTION), ('"اسم"', T.FIELD), ("'عربي'", T.STRING), ("12.5e3", T.NUMBER)], T.NORMAL),
    "function, quoted field, string, number")
check(kinds("@layer_name = @map_scale") == ([("@layer_name", T.VARIABLE), ("@map_scale", T.VARIABLE)], T.NORMAL),
      "variables")
check(kinds("CASE WHEN a IN (1,2) THEN NULL ELSE true END")[0] ==
      [("CASE", T.KEYWORD), ("WHEN", T.KEYWORD), ("IN", T.KEYWORD), ("1", T.NUMBER), ("2", T.NUMBER),
       ("THEN", T.KEYWORD), ("NULL", T.KEYWORD), ("ELSE", T.KEYWORD), ("true", T.KEYWORD), ("END", T.KEYWORD)],
      "keywords, and a keyword before a bracket stays a keyword")
check(kinds("1 + 2 -- note 'x'") == ([("1", T.NUMBER), ("2", T.NUMBER), ("-- note 'x'", T.COMMENT)], T.NORMAL),
      "a line comment runs to the end")
check(kinds("1 - -2 - 3")[0] == [("1", T.NUMBER), ("2", T.NUMBER), ("3", T.NUMBER)], "a single minus is no comment")
check(kinds("a /* b */ c(1)") == ([("/*", T.COMMENT), (" b */", T.COMMENT), ("c", T.FUNCTION), ("1", T.NUMBER)],
                                   T.NORMAL), "a block comment on one line")
check(kinds("x /* open")[1] == T.IN_COMMENT and kinds(" still open", T.IN_COMMENT) == ([(" still open", T.COMMENT)],
                                                                                    T.IN_COMMENT)
      and kinds("end */ upper(1)", T.IN_COMMENT)[1] == T.NORMAL
      and kinds("end */ upper(1)", T.IN_COMMENT)[0][0] == ("end */", T.COMMENT), "a block comment runs over lines")
check(kinds("'it\\'s' + 'a''b'")[0] == [("'it\\'s'", T.STRING), ("'a'", T.STRING), ("'b'", T.STRING)],
      "a backslash keeps the quote inside the string")
check(kinds("'line one")[1] == T.IN_STRING and kinds("two' + 1", T.IN_STRING) == (
    [("two'", T.STRING), ("1", T.NUMBER)], T.NORMAL), "a string runs over lines")
check(kinds("\"a")[1] == T.IN_FIELD and kinds("b\" + 1", T.IN_FIELD)[1] == T.NORMAL, "a quoted field runs over lines")
check(kinds("'-- not a comment' + \"/* nor this */\"")[0] == [("'-- not a comment'", T.STRING),
                                                              ("\"/* nor this */\"", T.FIELD)],
      "comment marks inside strings are text")
check(kinds("اسم_حقل + 1")[0] == [("1", T.NUMBER)], "Arabic text outside quotes gets no colour of its own")
check(kinds("")[0] == [] and kinds("@")[0] == [] and kinds(".")[0] == [], "empty, a bare @ and a bare dot")
ok = True
for _ in range(3000):
    line = rand_text(40).replace("\n", " ")
    st = rng.choice([T.NORMAL, T.IN_COMMENT, T.IN_STRING, T.IN_FIELD])
    toks, nst = T.tokens(line, st)
    last = 0
    for a, b, k in toks:
        ok = ok and last <= a < b <= len(line)
        last = b
    ok = ok and nst in (T.NORMAL, T.IN_COMMENT, T.IN_STRING, T.IN_FIELD)
check(ok, "on random lines the pieces are in order, inside the line and never overlap (3,000 lines)")

# --- error marks, against the engine's own parser ------------------------------------------------------------------
def marks(expr):
    e = QgsExpression(expr)
    return e.hasParserError(), T.error_ranges(expr, e.parserErrors())


has, r = marks("'عربي' +")
check(has and r == [(7, 8)], f"'عربي' + : one mark, on the plus at the end {r}")
check(marks("1 +") == (True, [(2, 3)]), "1 + : the plus")
check(marks("1 + )")[1] == [(4, 5)], "unexpected bracket")
check(marks("1 + 2")[1] == [] and marks("")[1] == [], "no error, no mark")
check(marks("\"عربي\" + ")[1] == [(8, 9)], "a quoted Arabic field before the error (the space at the end)")
check(marks("1 +\n\n 2 ) x")[1] == [(7, 8)], "error on the third line, absolute position")
check(marks("'\U0001f600' + )")[1] == [(7, 8)], "an emoji before the error counts two")
check(marks("1 + 2 ?")[1] == [(6, 7)], "an unknown character")
for expr in ("'عربي' +", "1 +", "'\U0001f600' + )", "\"عربي\" + ", "upper(", "a\nb\nعربي ) c", "'ب' ) + 1"):
    e = QgsExpression(expr)
    r = T.error_ranges(expr, e.parserErrors())
    n16 = T.u16_index(expr, len(expr))
    check(all(0 <= a < b <= n16 for a, b in r), f"marks lie inside the text: {expr!r} {r}")
check(T.error_ranges("abc", [(5, 99, 5, 100)]) == [(2, 3)] and T.error_ranges("abc", [(1, 1, 1, 1)]) == [(0, 1)]
      and T.error_ranges("", [(1, 1, 1, 2)]) == [], "columns past the line and empty ranges are cut and widened")
check(T.error_ranges("ab\ncd", [(1, 2, 2, 2)]) == [(1, 2)], "a mark does not run over the end of its line")
check(T.error_ranges("a\r\nb", [(1, 1, 1, 2), (1, 1, 1, 2)]) == [(0, 1)], "CR is no part of the line, same marks once")
check(T.error_ranges("ab", [(1, 1, 1, 2)]) == T.error_ranges("ab", [type("E", (), dict(
    firstLine=1, firstColumn=1, lastLine=1, lastColumn=2))()]), "tuple or object")

# --- cost -------------------------------------------------------------------------------------------------------------
big = ("concat(\"اسم\", ' - ', 'شارع') + 1\n") * 6000
t0 = time.perf_counter()
ok = T.can_mirror(big)
d, e = T.to_doc(big)
back = T.from_doc(d.replace("\n", T.PARA), e)
ms = (time.perf_counter() - t0) * 1000
check(ok and back == big and ms < 100, f"a 200,000 character text goes through the checks in {ms:.1f} ms (< 100)")
t0 = time.perf_counter()
T.diff(big, big[:100000] + "x" + big[100000:])
ms = (time.perf_counter() - t0) * 1000
check(ms < 100, f"diff of two 200,000 character texts in {ms:.1f} ms (< 100)")

print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED")
sys.exit(1 if failures else 0)
