"""The text side of the Arabic expression editor (pure Python, no widgets, no QGIS).

The engine's editor counts positions in code points and the parser reports columns in UTF-8 bytes, while a Qt text
box counts UTF-16 units and keeps its own line breaks. Everything that moves text or positions between the two
lives here, so that it can be tested on many thousands of strings without a window.

Positions inside this module are code points (Python str indexes) unless a name says u16 or byte.
"""
import re

RTL_RANGES = ((0x0590, 0x08FF), (0xFB1D, 0xFDFF), (0xFE70, 0xFEFC))
MAX_CHARS = 200_000
PARA = "\u2029"          # what QTextDocument.toRawText() puts between two paragraphs
_NEVER = ("\u2028", "\u2029", "\x00")

NORMAL, IN_COMMENT, IN_STRING, IN_FIELD = 0, 1, 2, 3      # line states, usable as QSyntaxHighlighter block states
STRING, FIELD, NUMBER, COMMENT, VARIABLE, KEYWORD, FUNCTION = (
    "string", "field", "number", "comment", "variable", "keyword", "function")
KEYWORDS = frozenset("and or not in is like ilike case when then else end null true false div".split())

_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(r"(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_VARIABLE = re.compile(r"@\w+")
_OPEN = re.compile(r"\s*\(")


def has_rtl(text):
    for ch in text:
        o = ord(ch)
        if o >= 0x0590 and any(a <= o <= b for a, b in RTL_RANGES):
            return True
    return False


def _eol_of(text):
    """The one kind of line break the text uses ("\\n" when it has none); None when it mixes kinds or has a lone CR."""
    crlf = text.count("\r\n")
    rest = text.replace("\r\n", "")
    if "\r" in rest:
        return None
    if crlf and "\n" in rest:
        return None
    return "\r\n" if crlf else "\n"


def to_doc(text):
    """(text for the Qt box, the line break to give back). Breaks in the box are always a single "\\n"."""
    eol = _eol_of(text) or "\n"
    return text.replace(eol, "\n"), eol


def from_doc(raw, eol="\n"):
    """The engine's text from `QTextDocument.toRawText()`: paragraphs are joined with the remembered line break."""
    return raw.replace(PARA, eol)


def can_mirror(text):
    """May this text go to the Qt box and come back unchanged? When not, the engine's own editor stays."""
    if len(text) > MAX_CHARS or any(c in text for c in _NEVER) or _eol_of(text) is None:
        return False
    if any("\ud800" <= ch <= "\udfff" for ch in text):          # a lone surrogate cannot go to the engine as UTF-8
        return False
    doc, eol = to_doc(text)
    return from_doc(doc.replace("\n", PARA), eol) == text


def u16_index(text, cp):
    """UTF-16 position of the code point at index `cp` (an emoji counts 2 before it)."""
    cp = max(0, min(cp, len(text)))
    return cp + sum(1 for ch in text[:cp] if ord(ch) > 0xFFFF)


def cp_index(text, u16):
    """Code point index of the UTF-16 position `u16`; a position between the two halves of one emoji gives the emoji."""
    pos = 0
    for i, ch in enumerate(text):
        step = 2 if ord(ch) > 0xFFFF else 1
        if u16 < pos + step:
            return i
        pos += step
    return len(text)


def diff(a, b):
    """(start, removed, inserted): replacing `removed` code points of `a` at `start` by `inserted` gives `b`."""
    n = min(len(a), len(b))
    start = 0
    while start < n and a[start] == b[start]:
        start += 1
    end = 0
    while end < n - start and a[len(a) - 1 - end] == b[len(b) - 1 - end]:
        end += 1
    return start, len(a) - start - end, b[start:len(b) - end]


def tokens(line, state=NORMAL):
    """Colour the pieces of one line: ([(start, end, kind)], state for the next line).

    `state` is what the previous line left open (a block comment, a string or a quoted field that runs on).
    """
    out, i, n = [], 0, len(line)
    while i < n:
        if state == IN_COMMENT:
            j = line.find("*/", i)
            end = n if j < 0 else j + 2
            out.append((i, end, COMMENT))
            state, i = (IN_COMMENT if j < 0 else NORMAL), end
            continue
        if state in (IN_STRING, IN_FIELD):
            q = "'" if state == IN_STRING else '"'
            j = i
            while j < n and line[j] != q:
                j += 2 if line[j] == "\\" else 1
            if j < n:
                state, end = NORMAL, j + 1
            else:
                end = n
            out.append((i, end, STRING if q == "'" else FIELD))
            i = end
            continue
        ch = line[i]
        if ch == "-" and line.startswith("--", i):
            out.append((i, n, COMMENT))
            break
        if ch == "/" and line.startswith("/*", i):
            state = IN_COMMENT
            out.append((i, i + 2, COMMENT))
            i += 2
        elif ch in "'\"":
            state = IN_STRING if ch == "'" else IN_FIELD
            start = i
            i += 1
            j = i
            while j < n and line[j] != ch:
                j += 2 if line[j] == "\\" else 1
            if j < n:
                state, i = NORMAL, j + 1
            else:
                i = n
            out.append((start, i, STRING if ch == "'" else FIELD))
        elif ch == "@":
            m = _VARIABLE.match(line, i)
            end = m.end() if m else i + 1
            if m:
                out.append((i, end, VARIABLE))
            i = end
        elif ch.isdigit() or (ch == "." and line[i + 1:i + 2].isdigit()):
            m = _NUMBER.match(line, i)
            out.append((i, m.end(), NUMBER))
            i = m.end()
        elif ch.isascii() and (ch.isalpha() or ch == "_"):
            m = _WORD.match(line, i)
            word = m.group()
            if word.lower() in KEYWORDS:
                out.append((i, m.end(), KEYWORD))
            elif _OPEN.match(line, m.end()):
                out.append((i, m.end(), FUNCTION))
            i = m.end()
        else:
            i += 1
    return out, state


def error_ranges(text, parser_errors):
    """UTF-16 ranges (start, end) of `text` for the parser's errors, cut to the line where each starts.

    The parser (`QgsExpression.parserErrors()`) counts lines and columns from 1, columns in UTF-8 bytes, and the
    last column is the first one after the error. Each error needs `firstLine firstColumn lastLine lastColumn`,
    as attributes or as a tuple in that order. Give the text as the Qt box holds it (lines split by "\\n").
    """
    lines = text.split("\n")
    starts, pos = [], 0
    for ln in lines:
        starts.append(pos)
        pos += u16_index(ln, len(ln)) + 1
    out = []
    for err in parser_errors:
        if isinstance(err, (tuple, list)):
            l1, c1, l2, c2 = err
        else:
            l1, c1, l2, c2 = err.firstLine, err.firstColumn, err.lastLine, err.lastColumn
        row = min(max(l1, 1), len(lines)) - 1
        line = lines[row].rstrip("\r")
        raw = line.encode("utf-8")
        a = len(raw[:max(c1 - 1, 0)].decode("utf-8", "ignore"))
        b = len(raw[:max(c2 - 1, 0)].decode("utf-8", "ignore")) if l2 == l1 else len(line)
        a, b = min(a, len(line)), min(b, len(line))
        if b <= a:                                  # an error at the very end still gets one character to mark
            if a < len(line):
                b = a + 1
            else:
                a = len(line) - 1
        if b <= a or a < 0:
            continue
        rng = (starts[row] + u16_index(line, a), starts[row] + u16_index(line, b))
        if rng not in out:
            out.append(rng)
    return out
