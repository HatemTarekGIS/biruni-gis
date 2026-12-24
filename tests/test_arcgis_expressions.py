"""Label expressions between QGIS and Arcade must show the same text, or be reported as not exact.

The Arcade side is run by the small interpreter below, written from Esri's "Type casting" and "Operators" pages:
null is empty text or 0, == never converts types, + joins when either side is text, && || ! need true/false,
a division by zero is not null. Every expression reported exact must give what QGIS gives, on every row.

Run:  engine\\bin\\python-qgis.bat tests\\test_arcgis_expressions.py
"""
import json
import math
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (NULL, QgsApplication, QgsExpression, QgsExpressionContext, QgsFeature, QgsField,  # noqa: E402
                       QgsFields)
from qgis.PyQt.QtCore import QMetaType  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from biruni.arcgis.cim import translate_expression  # noqa: E402
from biruni.arcgis.cim_write import to_arcade, to_sql  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


# ---- the interpreter -------------------------------------------------------
_TOKEN = re.compile(r'\s*(\$feature\.\w+|"(?:[^"\\]|\\.)*"|\d+\.?\d*(?:e-?\d+)?|[A-Za-z]+|==|!=|<=|>=|&&|\|\||.)')
_LEVELS = (("||",), ("&&",), ("==", "!="), ("<", ">", "<=", ">="), ("+", "-"), ("*", "/", "%"))


def num(v):
    if v is None:
        return 0
    if isinstance(v, str):
        try:
            return float(v) if v.strip() else 0
        except ValueError:
            return math.nan
    return float(v)


def text(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def boolean(v):
    assert isinstance(v, bool), f"&& || ! need true or false, not {v!r}"
    return v


def equal(a, b):
    kind = lambda v: "n" if isinstance(v, (int, float)) and not isinstance(v, bool) else type(v).__name__  # noqa: E731
    return kind(a) == kind(b) and a == b


def binary(op, a, b):
    if op == "==":
        return equal(a, b)
    if op == "!=":
        return not equal(a, b)
    if op in ("<", ">", "<=", ">="):
        if not (isinstance(a, str) and isinstance(b, str)):
            a, b = num(a), num(b)
        return {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
    if op == "+" and (isinstance(a, str) or isinstance(b, str)):
        return text(a) + text(b)
    a, b = num(a), num(b)
    if op in "/%" and b == 0:
        return math.inf
    return {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b, "/": lambda: a / b,
            "%": lambda: math.fmod(a, b)}[op]()


def away(x, places=0):
    """Round half away from zero (negative halves are not settled by Esri's page: kept out of the data)."""
    m = 10 ** int(places)
    return math.copysign(math.floor(abs(x) * m + 0.5), x) / m


FUNCS = {"Text": text, "Number": num, "Floor": lambda x: math.floor(num(x)), "Ceil": lambda x: math.ceil(num(x)),
         "Round": lambda x, p=0: away(num(x), p), "Abs": lambda x: abs(num(x)),
         "Upper": lambda x: text(x).upper(), "Lower": lambda x: text(x).lower(),
         "Proper": lambda x: text(x).title(), "Trim": lambda x: text(x).strip(),
         "Left": lambda x, n: text(x)[:int(num(n))], "Right": lambda x, n: text(x)[-int(num(n)):] if num(n) else "",
         "Count": lambda x: len(text(x)), "Sqrt": lambda x: math.sqrt(num(x)),
         "Pow": lambda a, b: num(a) ** num(b), "Boolean": lambda x: x == "true" if isinstance(x, str) else bool(num(x))}


def arcade(code, row):
    """Parse to a tree of lambdas (so that IIf, When, && and || only run what they need)."""
    toks = [t for t in _TOKEN.findall(code) if t.strip()]
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else None

    def take(want=None):
        t = toks[pos[0]]
        assert want is None or t == want, f"expected {want} at {t} in {code}"
        pos[0] += 1
        return t

    def level(n):
        if n == len(_LEVELS):
            return unary()
        left = level(n + 1)
        while peek() in _LEVELS[n]:
            op, right = take(), level(n + 1)
            if op == "||":
                left = (lambda x, y: lambda: boolean(x()) or boolean(y()))(left, right)
            elif op == "&&":
                left = (lambda x, y: lambda: boolean(x()) and boolean(y()))(left, right)
            else:
                left = (lambda o, x, y: lambda: binary(o, x(), y()))(op, left, right)
        return left

    def unary():
        if peek() == "!":
            take()
            inner = unary()
            return lambda: not boolean(inner())
        if peek() == "-":
            take()
            inner = unary()
            return lambda: -num(inner())
        t = take()
        if t == "(":
            inner = level(0)
            take(")")
            return inner
        if t.startswith("$feature."):
            return lambda: row[t[9:]]
        if t[0] == '"':
            return lambda: json.loads(t)
        if t[0].isdigit():
            return lambda: float(t)
        if t in ("null", "true", "false"):
            return lambda: {"null": None, "true": True, "false": False}[t]
        take("(")
        args = []
        while peek() != ")":
            args.append(level(0))
            if peek() == ",":
                take()
        take(")")
        if t == "IIf":
            return lambda: args[1]() if boolean(args[0]()) else args[2]()
        if t == "When":
            def when():
                for i in range(0, len(args) - 1, 2):
                    if boolean(args[i]()):
                        return args[i + 1]()
                return args[-1]()
            return when
        return lambda: FUNCS[t](*[a() for a in args])

    tree = level(0)
    assert pos[0] == len(toks), f"not read to the end: {code}"
    return tree()


# ---- QGIS side -------------------------------------------------------------
fields = QgsFields()
for name, kind in (("a", QMetaType.Type.Int), ("b", QMetaType.Type.Int), ("c", QMetaType.Type.Int),
                   ("s", QMetaType.Type.QString), ("t", QMetaType.Type.QString)):
    fields.append(QgsField(name, kind))
KINDS = {"a": "num", "b": "num", "c": "num", "s": "text", "t": "text"}


def qgis(expr, row):
    f = QgsFeature(fields)
    f.setAttributes([row[k] for k in "abcst"])
    ctx = QgsExpressionContext()
    ctx.setFeature(f)
    ctx.setFields(fields)
    e = QgsExpression(expr)
    v = e.evaluate(ctx)
    return None if v is None or v == NULL or e.hasEvalError() else v  # an error draws nothing


def shown(v):
    if v is None:
        return ""  # nothing is drawn, as for empty text
    if isinstance(v, float):
        return f"{v + 0:.9g}"  # -0 is shown as 0
    return text(v)


rng = random.Random(1224)
ROWS = [{"a": 7, "b": 3, "c": 2, "s": "x", "t": "yz"}, {"a": 0, "b": 0, "c": 0, "s": "", "t": ""},
        {"a": None, "b": None, "c": None, "s": None, "t": None}]
for _ in range(30):
    ROWS.append({"a": rng.choice([None, 0, 1, 5, -4]), "b": rng.choice([None, 0, 2, 3]),
                 "c": rng.choice([None, 1, 4]), "s": rng.choice([None, "", "x", "ab"]),
                 "t": rng.choice([None, "x", "مخطط"])})


def number(d):
    if d <= 0:
        return rng.choice(['"a"', '"b"', '"c"', "2", "3", "0"])
    n = d - 1
    return rng.choice([
        lambda: f"{number(n)} {rng.choice(['+', '-', '*', '/', '%', '//'])} {number(n)}",
        lambda: f"({number(n)} {rng.choice('+-*')} {number(n)}) {rng.choice('*/-')} {number(n)}",
        lambda: f"{number(n)} - ({number(n)} - {number(n)})", lambda: f"-({number(n)})",
        lambda: f"coalesce({number(n)}, {number(n)})", lambda: f"abs({number(n)})",
        lambda: f"if({condition(n)}, {number(n)}, {number(n)})",
        lambda: f"CASE WHEN {condition(n)} THEN {number(n)} END", lambda: number(0)])()


def string(d):
    if d <= 0:
        return rng.choice(['"s"', '"t"', "' - '", "'x'"])
    n = d - 1
    return rng.choice([
        lambda: f"{string(n)} || {string(n)}", lambda: f"{string(n)} || {number(n)}",
        lambda: f"({number(n)}) || {string(n)}", lambda: f"concat({string(n)}, {number(n)})",
        lambda: f"upper({string(n)})", lambda: f"coalesce({string(n)}, {string(n)})",
        lambda: f"if({condition(n)}, {string(n)}, {string(n)})", lambda: f"to_string({number(n)})",
        lambda: f"left({string(n)}, 1)", lambda: string(0)])()


def condition(d):
    if d <= 0:
        return rng.choice(['"a" > 1', '"b" = 0', '"s" = \'x\'', '"c" IS NULL', '"t" IS NOT NULL', "true"])
    n = d - 1
    return rng.choice([
        lambda: f"{condition(n)} AND {condition(n)}", lambda: f"{condition(n)} OR {condition(n)}",
        lambda: f"({condition(n)} OR {condition(n)}) AND {condition(n)}", lambda: f"NOT ({condition(n)})",
        lambda: f"{number(n)} {rng.choice(['<', '>=', '=', '<>'])} {number(n)}",
        lambda: f"{number(n)} IN (1, 5)", lambda: f"{number(n)} NOT IN (0, 2)",
        lambda: f"{string(n)} IN ('x', 'ab')", lambda: condition(0)])()


def compare(expr):
    """-> None when the two agree on every row (or it is reported as not exact), else a description."""
    code, exact = to_arcade(expr, True, KINDS)
    if not exact:
        return None
    for row in ROWS:
        want = qgis(expr, row)
        try:
            got = arcade(code, row)
        except Exception as ex:  # noqa: BLE001
            return f"{expr}  ->  {code}  : {ex} on {row}"
        if shown(want) != shown(got):
            return f"{expr}  ->  {code}  : QGIS {want!r}, Arcade {got!r} on {row}"
    return None


# ---- the cases of the review -----------------------------------------------
for expr in ('("a"+"b")*2', '"a"-("b"-"c")', 
             "if((\"a\" > 1 or \"b\" > 1) and \"c\" > 1, 'y', 'n')", '"s" || "t"', '"a" || "b"', '"a" / "b"',
             "to_int(\"a\" / 2.0)", '"a" * 2', "if(NOT \"a\" > 1, 'y', 'n')", "CASE WHEN \"a\" > 1 THEN 'y' END",
             "concat(\"s\", \"a\")", '"a" % "b"', "coalesce(\"s\", \"t\", '-')"):
    bad = compare(expr)
    code, exact = to_arcade(expr, True, KINDS)
    check(exact and bad is None, f"same in Arcade: {expr}" if not bad else bad)

bad, total, exact_count = [], 0, 0
for make in (number, string):
    for _ in range(700):
        expr = make(rng.choice([1, 2, 3]))
        total += 1
        exact_count += to_arcade(expr, True, KINDS)[1]
        r = compare(expr)
        if r:
            bad.append(r)
check(not bad, f"{total} generated expressions, {exact_count} reported exact: {len(bad)} differ")
for line in bad[:8]:
    print("    " + line)
check(exact_count > total * 0.5, "most of them are reported exact")

for expr in ('-"a"', '"a" // 3', 'title("s")'):
    check(not to_arcade(expr, True, KINDS)[1], f"QGIS answers this its own way, not reported exact: {expr}")
check(not to_arcade('"a" > 1', True, KINDS)[1], "true/false as a label is not reported exact (QGIS shows 1/0)")
check(not to_arcade('"s" + "a"', True, KINDS)[1], "text + number is not reported exact")
check(not to_arcade('"a" = \'3\'', True, KINDS)[1], "number compared with text is not reported exact")

# ---- filters written as SQL ------------------------------------------------
for expr in ('"s" ILIKE \'a%\'', '"s" ~ \'^a\'', "$area > 100", "@project_title = 'x'", '"a" / 2 > 1', '"a" ^ 2 > 1',
             "CASE WHEN \"a\" > 1 THEN 1 END = 1"):
    check(not to_sql(expr)[1], f"not reported as plain SQL: {expr}")
for expr in ('"a" > 1 AND "s" = \'x\'', "upper(\"s\") LIKE 'A%' OR \"a\" IN (1, 2)", '"t" IS NOT NULL'):
    check(to_sql(expr)[1], f"plain SQL: {expr}")


# ---- ArcGIS -> Biruni ------------------------------------------------------
def arc_to_qgis(src, engine="Arcade"):
    got, is_expr, exact = translate_expression(src, engine)
    return got, exact


src = '$feature.s + " (" + $feature.t + ")"'
got, exact = arc_to_qgis(src)
rows_bad = [r for r in ROWS if shown(qgis(got, r)) != shown(arcade(src, r))]
check(exact and not rows_bad, f"an empty field does not blank the whole Arcade label: {got}")
got, exact = arc_to_qgis('$feature.a + $feature.b + " m"')
rows_bad = [r for r in ROWS if r["a"] is not None and r["b"] is not None
            and shown(qgis(got, r)) != shown(arcade('$feature.a + $feature.b + " m"', r))]
check(exact and not rows_bad, f"numbers are added before the text is joined: {got}")
got, exact = arc_to_qgis('IIf($feature.a == null, "-", $feature.s)')
check(exact and shown(qgis(got, ROWS[2])) == "-", f"== null is a NULL test: {got}")
for src in ("Count($feature.s)", "Max($feature.a, $feature.b)", "$feature.a * PI", 'DefaultValue($feature.s, "-")'):
    check(not arc_to_qgis(src)[1], f"an unknown name is not reported exact: {src}")

# and back again: what Biruni writes, Biruni reads with the same meaning
for expr in ('"s" || \' (\' || "t" || \')\'', 'concat("s", \' \', "a")', '"a" * 2', '("a" + "b") * 2'):
    back, exact = arc_to_qgis(to_arcade(expr, True, KINDS)[0])
    if back in KINDS:
        back = f'"{back}"'
    diff = [r for r in ROWS if shown(qgis(back, r)) != shown(qgis(expr, r))]
    check(exact and not diff, f"round trip {expr} -> {back}")

print("FAILED: %d" % len(failures) if failures else "ALL PASS")
sys.exit(1 if failures else 0)
