"""QGIS styling -> CIM (ArcGIS Pro Cartographic Information Model): the inverse of cim.py.

Symbols (simple/hatch/marker/gradient fills, solid and dashed strokes with
offsets, simple/font/picture markers, markers along lines and inside
polygons), renderers (single symbol, categorized -> unique values, graduated
-> class breaks), labels (field or expression -> Arcade, font, size, colour,
halo, scale range, rule-based -> one label class per rule with a SQL where
clause), raster colourizers and coordinate systems.

Every function returns plain JSON-ready dicts and records what it had to
approximate with warn() - never an exception for a style it does not know."""
import base64
import json
import re

from qgis.core import (Qgis, QgsExpression,QgsExpressionNodeBinaryOperator,
                       QgsExpressionNodeColumnRef, QgsExpressionNodeCondition, QgsExpressionNodeFunction,
                       QgsExpressionNodeInOperator, QgsExpressionNodeLiteral, QgsExpressionNodeUnaryOperator,
                       QgsMarkerSymbol, QgsRenderContext, QgsRuleBasedLabeling, QgsSingleBandGrayRenderer,
                       QgsVectorLayerSimpleLabeling)
from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice, QMetaType, QSize, Qt
from qgis.PyQt.QtGui import QColor

from ..i18n import tr

MM_TO_PT = 72 / 25.4


# ---- units and colours --------------------------------------------------------
def to_pt(value, unit=None):
    """A QGIS size in its render unit -> points (what CIM symbols use)."""
    v = float(value or 0)
    if unit in (None, Qgis.RenderUnit.Millimeters):
        return round(v * MM_TO_PT, 4)
    if unit == Qgis.RenderUnit.Points:
        return round(v, 4)
    if unit == Qgis.RenderUnit.Pixels:
        return round(v * 0.75, 4)
    if unit == Qgis.RenderUnit.Inches:
        return round(v * 72, 4)
    return round(v * MM_TO_PT, 4)  # map units / percent: no page equivalent, keep the number


def cim_color(c, opacity=1.0):
    """QColor -> CIMRGBColor (alpha 0-255 -> 0-100)."""
    q = QColor(c) if not isinstance(c, QColor) else c
    a = q.alpha() * max(0.0, min(1.0, opacity)) * 100 / 255
    return {"type": "CIMRGBColor", "values": [q.red(), q.green(), q.blue(), round(a, 2)]}


def ref(symbol):
    return {"type": "CIMSymbolReference", "symbol": symbol}


def spatial_reference(crs):
    """QgsCoordinateReferenceSystem -> CIM spatialReference (wkid when it has one, else ESRI WKT)."""
    if crs is None or not crs.isValid():
        return None
    auth, _, code = crs.authid().partition(":")
    if auth in ("EPSG", "ESRI") and code.isdigit():
        return {"wkid": int(code), "latestWkid": int(code)}
    wkt = crs.toWkt(Qgis.CrsWktVariant.Wkt1Esri)
    return {"wkt": wkt} if wkt else None


def _has(flags, flag):
    try:
        return bool(flags & flag)
    except TypeError:
        return int(getattr(flags, "value", flags)) & int(getattr(flag, "value", flag)) != 0


# ---- expressions: QGIS -> Arcade --------------------------------------------
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ARCADE_FUNCS = {"upper": "Upper", "lower": "Lower", "title": "Proper", "round": "Round", "abs": "Abs",
                 "sqrt": "Sqrt", "floor": "Floor", "ceil": "Ceil", "to_string": "Text", "to_real": "Number",
                 "left": "Left", "right": "Right", "trim": "Trim", "length": "Count"}
_TEXT_FUNCS = {"upper", "lower", "title", "trim", "left", "right", "to_string"}
_BIN = {"boOr": "||", "boAnd": "&&", "boEQ": "==", "boNE": "!=", "boLE": "<=", "boGE": ">=", "boLT": "<",
        "boGT": ">", "boPlus": "+", "boMinus": "-", "boMul": "*", "boDiv": "/", "boMod": "%", "boConcat": "+",
        "boIs": "==", "boIsNot": "!="}
_PREC = {"||": 1, "&&": 2, "==": 3, "!=": 3, "<": 4, ">": 4, "<=": 4, ">=": 4, "+": 5, "-": 5, "*": 6, "/": 6,
         "%": 6}
_ATOM = 8


class _Untranslatable(Exception):
    pass


def arcade_field(name):
    return f"$feature.{name}" if _IDENT.match(name or "") else "$feature[%s]" % json.dumps(name, ensure_ascii=False)


def _wrap(code, prec, parent, right=False):
    """Brackets where Arcade would otherwise group the operand differently."""
    if prec < parent or (prec == parent and right) or (parent in (3, 4) and prec in (3, 4)):
        return f"({code})"
    return code


class _A:
    """One translated node. ``nulls``: (is null, is not null) tests for "QGIS gives NULL here" - Arcade would
    give 0 or empty text instead, so they are written out. ``maybe``: the code itself can give null."""

    def __init__(self, code, prec=_ATOM, nulls=(), kind=None, maybe=False, blank=False, if_null=None):
        self.code, self.prec, self.nulls, self.kind, self.maybe = code, prec, list(nulls), kind, maybe
        self.blank = blank      # an empty field already gives empty text: no test needed around a whole label
        self.if_null = if_null  # what a comparison answers in Arcade for an empty field (None: not known)

    def strict(self):
        """The NULL tests a parent that passes NULL on must repeat."""
        out = list(self.nulls)
        if self.maybe:
            c = _wrap(self.code, self.prec, 4)
            out.append((f"{c} == null", f"{c} != null"))
        return out

    def sealed(self):
        """The same value as one piece of code that gives null where QGIS gives NULL."""
        if not self.nulls:
            return self
        tests = [t for t, _ in self.nulls]
        if "true" in tests:
            return _A("null", kind=self.kind, maybe=True)
        return _A(f"IIf({' || '.join(tests)}, null, {self.code})", kind=self.kind, maybe=True)


def _union(*lists):
    out = []
    for items in lists:
        out += [x for x in items if x not in out]
    return out


def _number(text):
    try:
        float(text)
        return True
    except ValueError:
        return False


class _Arcade:
    """A QGIS expression tree -> Arcade with QGIS's own grouping and NULL rules. ``exact`` turns False where
    the two can still show something different."""

    def __init__(self, fields=None):
        self.fields = fields or {}
        self.exact = True

    def value(self, node):
        a = self.node(node)
        if a.kind == "bool":
            self.exact = False  # QGIS shows 1 and 0, Arcade true and false
        return a

    def truth(self, node, want=True):
        """Code that is true exactly when the condition is TRUE in QGIS (FALSE when want is False)."""
        if isinstance(node, QgsExpressionNodeBinaryOperator) and node.op().name in ("boAnd", "boOr"):
            op = "&&" if (node.op().name == "boAnd") == want else "||"
            left, right = self.truth(node.opLeft(), want), self.truth(node.opRight(), want)
            return _A(f"{_wrap(left.code, left.prec, _PREC[op])} {op} "
                      f"{_wrap(right.code, right.prec, _PREC[op], True)}", _PREC[op])
        if isinstance(node, QgsExpressionNodeUnaryOperator) and node.op().name == "uoNot":
            return self.truth(node.operand(), not want)
        if isinstance(node, QgsExpressionNodeLiteral) and isinstance(node.value(), bool):
            return _A("true" if node.value() == want else "false")
        a = self.node(node)
        tests = a.strict()
        if any(t == "true" for t, _ in tests):
            return _A("false")
        code, prec = a.code, a.prec
        if a.kind != "bool":
            if a.kind == "text":
                self.exact = False
            code, prec = f"Boolean({code})", _ATOM
        if not want:
            code, prec = f"!({code})", 7
        # "$feature.code > 2" is already false for an empty field: no need to test it first
        if not tests or a.if_null is not None and a.if_null != want:
            return _A(code, prec, kind="bool")
        parts = [n for _, n in tests] + [_wrap(code, prec, 2, True)]
        return _A(" && ".join(parts), 2, kind="bool")

    def compared(self, left_node, left, right_node, right):
        """= and < between text and a number: QGIS converts, Arcade does not always."""
        if left.kind and right.kind and left.kind != right.kind and "bool" not in (left.kind, right.kind):
            self.exact = False
        for node, other in ((left_node, right), (right_node, left)):
            v = node.value() if isinstance(node, QgsExpressionNodeLiteral) else None
            if isinstance(v, str) and _number(v) and other.kind is None:
                self.exact = False

    @staticmethod
    def if_null(name, left_node, right_node):
        """"field <op> literal" when the field is empty: == never matches, < and > read it as 0."""
        for column, other, flip in ((left_node, right_node, False), (right_node, left_node, True)):
            if not isinstance(column, QgsExpressionNodeColumnRef) or not isinstance(other, QgsExpressionNodeLiteral):
                continue
            v = other.value()
            if name in ("boEQ", "boNE") and isinstance(v, (str, int, float)):
                return name == "boNE"
            if isinstance(v, (int, float)):
                a, b = (v, 0) if flip else (0, v)
                return {"boLT": a < b, "boGT": a > b, "boLE": a <= b, "boGE": a >= b}.get(name)
        return None

    def node(self, node):
        if isinstance(node, QgsExpressionNodeColumnRef):
            f = arcade_field(node.name())
            return _A(f, nulls=[(f"{f} == null", f"{f} != null")], kind=self.fields.get(node.name()), blank=True)
        if isinstance(node, QgsExpressionNodeLiteral):
            v = node.value()
            if v is None or (hasattr(v, "isNull") and v.isNull()):
                return _A("null", nulls=[("true", "false")])
            if isinstance(v, bool):
                return _A("true" if v else "false")
            if isinstance(v, (int, float)):
                return _A(repr(v), 7 if v < 0 else _ATOM, kind="num")
            return _A(json.dumps(str(v), ensure_ascii=False), kind="text")
        if isinstance(node, QgsExpressionNodeBinaryOperator):
            return self.binary(node)
        if isinstance(node, QgsExpressionNodeUnaryOperator):
            if node.op().name == "uoNot":
                return self.either(node)
            a = self.value(node.operand())
            if a.strict():
                self.exact = False  # QGIS gives 0 for minus an empty field, nothing for minus an empty result
            code = f"({a.code})" if a.prec < 7 or a.code.startswith("-") else a.code
            return _A(f"-{code}", 7, a.strict(), "num")
        if isinstance(node, QgsExpressionNodeFunction):
            return self.function(node)
        if isinstance(node, QgsExpressionNodeCondition):
            pairs = [(wt.whenExp(), wt.thenExp()) for wt in node.conditions()]
            return self.choose("When", pairs, node.elseExp())
        if isinstance(node, QgsExpressionNodeInOperator):
            return self.in_list(node)
        raise _Untranslatable(type(node).__name__)

    def either(self, node):
        """AND / OR / NOT used as a value: true, false or null."""
        yes, no = self.truth(node), self.truth(node, False)
        return _A(f"When({yes.code}, true, {no.code}, false, null)", kind="bool", maybe=True)

    def binary(self, node):
        name = node.op().name
        if name in ("boAnd", "boOr"):
            return self.either(node)
        if name == "boConcat":
            parts, nulls = [], []
            for n in self.chain(node):
                a = self.value(n)
                if isinstance(n, QgsExpressionNodeLiteral) and a.kind == "text":
                    parts.append(a.code)
                    continue
                if a.kind == "date":
                    self.exact = False
                nulls = _union(nulls, a.strict())
                parts.append(f"Text({a.code})")
            return _A(" + ".join(parts), 5, nulls, "text")
        if name not in _BIN and name not in ("boPow", "boIntDiv"):
            raise _Untranslatable(name)
        left, right = self.value(node.opLeft()), self.value(node.opRight())
        if name in ("boIs", "boIsNot"):
            a, b = left.sealed(), right.sealed()
            op = _BIN[name]
            return _A(f"{_wrap(a.code, a.prec, 3)} {op} {_wrap(b.code, b.prec, 3, True)}", 3, kind="bool")
        nulls = _union(left.strict(), right.strict())
        if name == "boIntDiv" and nulls:
            self.exact = False  # QGIS divides an empty field as 0 here, unlike everywhere else
        if name == "boPow":
            return _A(f"Pow({left.code}, {right.code})", nulls=nulls, kind="num")
        if name in ("boDiv", "boMod", "boIntDiv"):
            v = node.opRight().value() if isinstance(node.opRight(), QgsExpressionNodeLiteral) else None
            if not (isinstance(v, (int, float)) and v):
                c = _wrap(right.code, right.prec, 4)  # by zero: NULL in QGIS, infinity in Arcade
                nulls.append((f"{c} == 0", f"{c} != 0"))
        op = "/" if name == "boIntDiv" else _BIN[name]
        prec = _PREC[op]
        code = f"{_wrap(left.code, left.prec, prec)} {op} {_wrap(right.code, right.prec, prec, True)}"
        if name == "boIntDiv":
            return _A(f"Floor({code})", nulls=nulls, kind="num")
        if prec in (3, 4):
            self.compared(node.opLeft(), left, node.opRight(), right)
            return _A(code, prec, nulls, "bool", if_null=self.if_null(name, node.opLeft(), node.opRight()))
        kind = "num"
        if name != "boPlus" and "text" in (left.kind, right.kind):
            self.exact = False  # text in a sum: QGIS and Arcade do not read it the same way
        if name == "boPlus":
            kinds = {left.kind, right.kind}
            if kinds == {"text", "num"}:
                self.exact = False  # QGIS adds "3" + 4, Arcade joins them
            kind = "text" if "text" in kinds else "num" if kinds == {"num"} else None
        return _A(code, prec, nulls, kind)

    def chain(self, node):
        if isinstance(node, QgsExpressionNodeBinaryOperator) and node.op().name == "boConcat":
            return self.chain(node.opLeft()) + self.chain(node.opRight())
        return [node]

    def choose(self, func, pairs, other):
        parts, kinds = [], set()
        for when, then in pairs:
            v = self.value(then).sealed()
            parts += [self.truth(when).code, v.code]
            kinds.add(v.kind)
        last = self.value(other).sealed() if other is not None else _A("null", maybe=True)
        parts.append(last.code)
        if other is not None:
            kinds.add(last.kind)
        return _A(f"{func}({', '.join(parts)})", kind=kinds.pop() if len(kinds) == 1 else None, maybe=True)

    def in_list(self, node):
        left = self.value(node.node())
        tests = []
        for n in node.list().list():
            item = self.value(n)
            if item.strict():
                self.exact = False  # a NULL in the list changes the answer in QGIS only
            self.compared(node.node(), left, n, item)
            item = item.sealed()
            tests.append(f"{_wrap(left.code, left.prec, 3)} == {_wrap(item.code, item.prec, 3, True)}")
        code, prec = " || ".join(tests) or "false", 1 if len(tests) > 1 else 3
        if node.isNotIn():
            code, prec = f"!({code})", 7
        return _A(code, prec, left.strict(), "bool")

    def function(self, node):
        fn = QgsExpression.Functions()[node.fnIndex()].name().lower()
        nodes = node.args().list() if node.args() else []
        if fn == "if" and len(nodes) == 3:
            return self.choose("IIf", [(nodes[0], nodes[1])], nodes[2])
        args = [self.value(n) for n in nodes]
        if fn == "concat":  # NULL counts as empty text here, as in Text()
            parts = [a.code if isinstance(n, QgsExpressionNodeLiteral) and a.kind == "text"
                     else f"Text({a.sealed().code})" for n, a in zip(nodes, args)]
            return _A(" + ".join(parts) or '""', 5 if len(parts) > 1 else _ATOM, kind="text")
        if fn == "coalesce" and args:
            parts = []
            for a in args[:-1]:
                tests = a.strict()
                if not tests:
                    parts += ["true", a.code]
                    continue
                parts += [" && ".join(n for _, n in tests), a.code]
            last = args[-1].sealed()
            kinds = {a.kind for a in args}
            kind = kinds.pop() if len(kinds) == 1 else None
            if not parts:
                return last
            return _A(f"When({', '.join(parts + [last.code])})", kind=kind, maybe=True)
        nulls = _union(*[a.strict() for a in args])
        codes = [a.code for a in args]
        if fn == "to_int" and args:  # QGIS rounds to the nearest whole number
            return _A(f"Round(Number({codes[0]}))", nulls=nulls, kind="num")
        if fn == "title":
            self.exact = False  # QGIS leaves a one-letter word in small letters, Proper() does not
        if fn not in _ARCADE_FUNCS:
            raise _Untranslatable(fn)
        return _A(f"{_ARCADE_FUNCS[fn]}({', '.join(codes)})", nulls=nulls,
                  kind="text" if fn in _TEXT_FUNCS else "num",
                  blank=fn in _TEXT_FUNCS and len(args) == 1 and args[0].blank)


def to_arcade(text, is_expression=True, fields=None):
    """A QGIS label field / expression -> (Arcade expression, exact). fields: {name: "num"|"text"|"date"}."""
    text = (text or "").strip()
    if not text:
        return None, True
    if not is_expression:
        return arcade_field(text), True
    e = QgsExpression(text)
    if e.hasParserError() or e.rootNode() is None:
        return None, False
    if isinstance(e.rootNode(), QgsExpressionNodeColumnRef):
        return arcade_field(e.rootNode().name()), True
    tr_ = _Arcade(fields)
    try:
        a = tr_.value(e.rootNode())
        out = a.code if a.blank else a.sealed().code
    except _Untranslatable:
        cols = sorted(e.referencedColumns())
        return (arcade_field(cols[0]) if cols else None), False
    return out, tr_.exact


_SQL_OPS = {"boOr", "boAnd", "boEQ", "boNE", "boLE", "boGE", "boLT", "boGT", "boLike", "boNotLike", "boIs",
            "boIsNot", "boPlus", "boMinus", "boMul"}


def _plain_sql(node):
    """Only what means the same in the SQL of ArcGIS: fields, numbers, text and the common operators."""
    if isinstance(node, QgsExpressionNodeColumnRef):
        return True
    if isinstance(node, QgsExpressionNodeLiteral):
        return not isinstance(node.value(), bool)
    if isinstance(node, QgsExpressionNodeBinaryOperator):
        return node.op().name in _SQL_OPS and _plain_sql(node.opLeft()) and _plain_sql(node.opRight())
    if isinstance(node, QgsExpressionNodeUnaryOperator):
        return _plain_sql(node.operand())
    if isinstance(node, QgsExpressionNodeInOperator):
        return _plain_sql(node.node()) and all(_plain_sql(n) for n in node.list().list())
    if isinstance(node, QgsExpressionNodeFunction):
        name = QgsExpression.Functions()[node.fnIndex()].name().lower()
        return name in ("upper", "lower") and all(_plain_sql(n) for n in node.args().list())
    return False


def to_sql(expr):
    """A QGIS filter expression -> SQL where clause for ArcGIS (exact when it is plain SQL)."""
    text = (expr or "").strip()
    if not text:
        return "", True
    e = QgsExpression(text)
    if e.hasParserError():
        return text, False  # provider SQL QGIS cannot parse (e.g. native OGR SQL): keep as written
    return text, e.rootNode() is not None and _plain_sql(e.rootNode())


# ---- symbol layers ---------------------------------------------------------
_CAP = {Qt.PenCapStyle.FlatCap: "Butt", Qt.PenCapStyle.SquareCap: "Square", Qt.PenCapStyle.RoundCap: "Round"}
_JOIN = {Qt.PenJoinStyle.MiterJoin: "Miter", Qt.PenJoinStyle.BevelJoin: "Bevel", Qt.PenJoinStyle.RoundJoin: "Round",
         Qt.PenJoinStyle.SvgMiterJoin: "Miter"}
_PEN_DASH = {Qt.PenStyle.DashLine: [4, 2], Qt.PenStyle.DotLine: [1, 2], Qt.PenStyle.DashDotLine: [4, 2, 1, 2],
             Qt.PenStyle.DashDotDotLine: [4, 2, 1, 2, 1, 2]}
_BRUSH_HATCH = {Qt.BrushStyle.HorPattern: [0], Qt.BrushStyle.VerPattern: [90], Qt.BrushStyle.CrossPattern: [0, 90],
                Qt.BrushStyle.BDiagPattern: [45], Qt.BrushStyle.FDiagPattern: [135],
                Qt.BrushStyle.DiagCrossPattern: [45, 135]}


def _stroke(color, width_pt, opacity=1.0, cap="Round", join="Round", dashes=None, offset=0.0):
    d = {"type": "CIMSolidStroke", "enable": True, "capStyle": cap, "joinStyle": join, "lineStyle3D": "Strip",
         "miterLimit": 10, "width": round(width_pt, 4), "color": cim_color(color, opacity)}
    effects = []
    if dashes:
        effects.append({"type": "CIMGeometricEffectDashes", "dashTemplate": [round(x, 4) for x in dashes],
                        "lineDashEnding": "NoConstraint"})
    if offset:
        effects.append({"type": "CIMGeometricEffectOffset", "method": "Square", "offset": round(offset, 4),
                        "option": "Fast"})
    if effects:
        d["effects"] = effects
    return d


def _solid_fill(color, opacity=1.0):
    return {"type": "CIMSolidFill", "enable": True, "color": cim_color(color, opacity)}


def _poly(layers):
    return {"type": "CIMPolygonSymbol", "symbolLayers": layers, "angleAlignment": "Map"}


def _pen_dashes(style, width_pt):
    tpl = _PEN_DASH.get(style)
    return [x * max(width_pt, 1.0) for x in tpl] if tpl else None


# marker shapes as the reader recognises them (cim.Converter._vector_marker)
def _regular(n, r=5.0, start=90.0, inner=None):
    import math

    pts = []
    for i in range(n * (2 if inner else 1)):
        rad = inner if inner and i % 2 else r
        a = math.radians(start + i * 360.0 / (n * (2 if inner else 1)))
        pts.append([round(rad * math.cos(a), 6), round(rad * math.sin(a), 6)])
    return pts + [pts[0]]


_CIRCLE = {"curveRings": [[[0, 5], {"a": [[0, 5], [0, 0], 0, 1]}]]}
_SHAPES = {
    Qgis.MarkerShape.Circle: _CIRCLE,
    Qgis.MarkerShape.Square: {"rings": [[[-5, -5], [-5, 5], [5, 5], [5, -5], [-5, -5]]]},
    Qgis.MarkerShape.Diamond: {"rings": [[[0, -5], [-5, 0], [0, 5], [5, 0], [0, -5]]]},
    Qgis.MarkerShape.Triangle: {"rings": [[[-5, -4], [0, 5], [5, -4], [-5, -4]]]},
    Qgis.MarkerShape.EquilateralTriangle: {"rings": [[[-5, -4], [0, 5], [5, -4], [-5, -4]]]},
    Qgis.MarkerShape.Pentagon: {"rings": [_regular(5)]},
    Qgis.MarkerShape.Hexagon: {"rings": [_regular(6)]},
    Qgis.MarkerShape.Star: {"rings": [_regular(5, 5, 90, 2.1)]},
    Qgis.MarkerShape.CrossFill: {"rings": [[[-1.5, 5], [1.5, 5], [1.5, 1.5], [5, 1.5], [5, -1.5], [1.5, -1.5],
                                            [1.5, -5], [-1.5, -5], [-1.5, -1.5], [-5, -1.5], [-5, 1.5], [-1.5, 1.5],
                                            [-1.5, 5]]]},
    Qgis.MarkerShape.Cross: {"paths": [[[-5, 0], [5, 0]], [[0, -5], [0, 5]]]},
    Qgis.MarkerShape.Cross2: {"paths": [[[-5, -5], [5, 5]], [[-5, 5], [5, -5]]]},
}


class SymbolWriter:
    """QGIS symbols, renderers and labels -> CIM dicts; collects warnings."""

    def __init__(self):
        self.warnings = []

    def warn(self, text):
        if text and text not in self.warnings:
            self.warnings.append(text)

    # -- markers --
    def _marker_layer(self, sl, opacity=1.0):
        """One QGIS marker symbol layer -> CIM marker symbol layer."""
        t = sl.layerType()
        size = to_pt(sl.size(), sl.sizeUnit()) if hasattr(sl, "size") else 6.0
        out = None
        if t == "SimpleMarker":
            shape = sl.shape()
            geom = _SHAPES.get(shape)
            if geom is None:
                self.warn(tr("some point shapes are written as circles"))
                geom = _CIRCLE
            sw = to_pt(sl.strokeWidth(), sl.strokeWidthUnit()) if sl.strokeWidth() else 0.5
            has_stroke = sl.strokeStyle() != Qt.PenStyle.NoPen
            if "paths" in geom:  # lines only: the stroke colour draws the shape
                sym = {"type": "CIMLineSymbol", "symbolLayers": [_stroke(sl.strokeColor(), sw, opacity)]}
            else:
                layers = [_stroke(sl.strokeColor(), sw, opacity)] if has_stroke else []
                layers.append(_solid_fill(sl.color(), opacity))
                sym = _poly(layers)
            out = {"type": "CIMVectorMarker", "enable": True, "anchorPointUnits": "Relative",
                   "dominantSizeAxis3D": "Y", "size": size, "billboardMode3D": "FaceNearPlane",
                   "frame": {"xmin": -5, "ymin": -5, "xmax": 5, "ymax": 5},
                   "markerGraphics": [{"type": "CIMMarkerGraphic", "geometry": geom, "symbol": sym}],
                   "scaleSymbolsProportionally": True, "respectFrame": True}
        elif t == "FontMarker":
            ch = sl.character() or "A"
            out = {"type": "CIMCharacterMarker", "enable": True, "anchorPointUnits": "Relative",
                   "dominantSizeAxis3D": "Y", "size": size, "billboardMode3D": "FaceNearPlane",
                   "characterIndex": ord(ch[0]), "fontFamilyName": sl.fontFamily() or "Arial",
                   "fontStyleName": sl.fontStyle() or "Regular", "fontType": "Unspecified", "scaleX": 1,
                   "symbol": _poly([_solid_fill(sl.color(), opacity)]), "scaleSymbolsProportionally": True,
                   "respectFrame": True}
        else:
            png = self._marker_png(sl)
            if png is None:
                return None
            if t not in ("RasterMarker", "SvgMarker"):
                self.warn(tr("some point symbols are written as pictures"))
            out = {"type": "CIMPictureMarker", "enable": True, "anchorPointUnits": "Relative",
                   "dominantSizeAxis3D": "Y", "size": size, "billboardMode3D": "FaceNearPlane",
                   "invertBackfaceTexture": True, "scaleX": 1, "textureFilter": "Picture",
                   "url": "data:image/png;base64," + png}
        if sl.angle():
            out["rotation"] = -float(sl.angle())
        off = sl.offset() if hasattr(sl, "offset") else None
        if off is not None and (off.x() or off.y()):
            out["offsetX"] = to_pt(off.x(), sl.offsetUnit())
            out["offsetY"] = -to_pt(off.y(), sl.offsetUnit())
        return out

    def _marker_png(self, sl):
        """Base64 PNG of a marker symbol layer (embedded pictures are reused as they are)."""
        path = sl.path() if hasattr(sl, "path") else ""
        if sl.layerType() == "RasterMarker" and path.startswith("base64:"):
            return path[7:]
        try:
            img = QgsMarkerSymbol([sl.clone()]).asImage(QSize(64, 64))
        except Exception:  # noqa: BLE001
            return None
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        return base64.b64encode(bytes(ba)).decode()

    def _placement(self, ml):
        """Placement of the markers of a QGIS marker line."""
        pl = ml.placements()
        if _has(pl, Qgis.MarkerLinePlacement.Interval):
            return {"type": "CIMMarkerPlacementAlongLineSameSize", "angleToLine": bool(ml.rotateSymbols()),
                    "placementTemplate": [to_pt(ml.interval(), ml.intervalUnit()) or 10]}
        first, last = _has(pl, Qgis.MarkerLinePlacement.FirstVertex), _has(pl, Qgis.MarkerLinePlacement.LastVertex)
        if first or last:
            where = "Both" if first and last else "JustBegin" if first else "JustEnd"
            return {"type": "CIMMarkerPlacementAtExtremities", "angleToLine": bool(ml.rotateSymbols()),
                    "extremityPlacement": where}
        if _has(pl, Qgis.MarkerLinePlacement.CentralPoint):
            return {"type": "CIMMarkerPlacementAtRatioPositions", "angleToLine": bool(ml.rotateSymbols()),
                    "positionArray": [0.5]}
        return {"type": "CIMMarkerPlacementOnVertices", "angleToLine": bool(ml.rotateSymbols()),
                "placeOnRegularVertices": True}

    def _sub_markers(self, sub, placement, opacity):
        out = []
        for sl in reversed(list(sub.symbolLayers()) if sub else []):
            if not sl.enabled():
                continue
            m = self._marker_layer(sl, opacity * (sub.opacity() if sub else 1))
            if m is not None:
                m["markerPlacement"] = placement
                out.append(m)
        return out

    def _line_layers(self, sl, opacity):
        """A QGIS line symbol layer -> list of CIM symbol layers (top first)."""
        t = sl.layerType()
        if t == "SimpleLine":
            if sl.penStyle() == Qt.PenStyle.NoPen:
                return []
            w = to_pt(sl.width(), sl.widthUnit()) if sl.width() else 0.7
            dashes = None
            if sl.useCustomDashPattern():
                dashes = [to_pt(v, sl.customDashPatternUnit()) for v in sl.customDashVector()]
            elif sl.penStyle() != Qt.PenStyle.SolidLine:
                dashes = _pen_dashes(sl.penStyle(), w)
            off = -to_pt(sl.offset(), sl.offsetUnit()) if sl.offset() else 0.0
            return [_stroke(sl.color(), w, opacity, _CAP.get(sl.penCapStyle(), "Round"),
                            _JOIN.get(sl.penJoinStyle(), "Round"), dashes, off)]
        if t in ("MarkerLine", "HashLine"):
            if t == "HashLine":
                self.warn(tr("hashed lines are written as solid lines"))
                return [_stroke(sl.color(), 0.7, opacity)]
            return self._sub_markers(sl.subSymbol(), self._placement(sl), opacity)
        self.warn(tr("{kind} lines are written as solid lines").format(kind=t))
        return [_stroke(sl.color(), 0.7, opacity)]

    def _fill_layers(self, sl, opacity):
        t = sl.layerType()
        if t == "SimpleFill":
            out = []
            if sl.strokeStyle() != Qt.PenStyle.NoPen:
                w = to_pt(sl.strokeWidth(), sl.strokeWidthUnit()) if sl.strokeWidth() else 0.7
                out.append(_stroke(sl.strokeColor(), w, opacity, "Round", _JOIN.get(sl.penJoinStyle(), "Round"),
                                   _pen_dashes(sl.strokeStyle(), w)))
            bs = sl.brushStyle()
            if bs == Qt.BrushStyle.SolidPattern:
                out.append(_solid_fill(sl.color(), opacity))
            elif bs in _BRUSH_HATCH:
                for angle in _BRUSH_HATCH[bs]:
                    out.append({"type": "CIMHatchFill", "enable": True, "rotation": angle, "separation": 5,
                                "lineSymbol": {"type": "CIMLineSymbol",
                                               "symbolLayers": [_stroke(sl.color(), 0.5, opacity)]}})
            elif bs != Qt.BrushStyle.NoBrush:
                self.warn(tr("some fill patterns are written as solid fills"))
                out.append(_solid_fill(sl.color(), opacity))
            return out
        if t == "LinePatternFill":
            sub = sl.subSymbol()
            line = self.line_symbol(sub) if sub else {"type": "CIMLineSymbol", "symbolLayers": [
                _stroke(sl.color(), 0.5, opacity)]}
            return [{"type": "CIMHatchFill", "enable": True, "rotation": float(sl.lineAngle()),
                     "separation": to_pt(sl.distance(), sl.distanceUnit()) or 5, "lineSymbol": line}]
        if t == "PointPatternFill":
            place = {"type": "CIMMarkerPlacementInsidePolygon", "gridType": "Fixed", "clipping": "ClipAtBoundary",
                     "stepX": to_pt(sl.distanceX(), sl.distanceXUnit()) or 16,
                     "stepY": to_pt(sl.distanceY(), sl.distanceYUnit()) or 16}
            return self._sub_markers(sl.subSymbol(), place, opacity)
        if t == "CentroidFill":
            return self._sub_markers(sl.subSymbol(), {"type": "CIMMarkerPlacementPolygonCenter",
                                                      "method": "OnPolygon"}, opacity)
        if t == "GradientFill":
            self.warn(tr("gradient fills are written as two-colour gradients"))
            return [{"type": "CIMGradientFill", "enable": True, "angle": float(sl.angle()),
                     "gradientMethod": "Linear", "gradientSize": 100, "gradientSizeUnits": "Relative",
                     "gradientType": "Discrete", "interval": 100,
                     "colorRamp": {"type": "CIMLinearContinuousColorRamp",
                                   "fromColor": cim_color(sl.color(), opacity),
                                   "toColor": cim_color(sl.color2(), opacity)}}]
        if t in ("SimpleLine", "MarkerLine", "HashLine"):
            return self._line_layers(sl, opacity)
        self.warn(tr("{kind} fills are written as solid fills").format(kind=t))
        return [_solid_fill(sl.color(), opacity)]

    # -- whole symbols --
    def marker_symbol(self, sym):
        layers = []
        for sl in reversed(list(sym.symbolLayers())):
            if not sl.enabled():
                continue
            if sl.layerType() == "GeometryGenerator":
                self.warn(tr("geometry generator symbols are not written"))
                continue
            m = self._marker_layer(sl, sym.opacity())
            if m is not None:
                layers.append(m)
        d = {"type": "CIMPointSymbol", "symbolLayers": layers, "haloSize": 1, "scaleX": 1,
             "angleAlignment": "Display"}
        return d

    def line_symbol(self, sym):
        layers = []
        for sl in reversed(list(sym.symbolLayers())):
            if not sl.enabled():
                continue
            if sl.layerType() == "GeometryGenerator":
                self.warn(tr("geometry generator symbols are not written"))
                continue
            layers += self._line_layers(sl, sym.opacity())
        return {"type": "CIMLineSymbol", "symbolLayers": layers}

    def fill_symbol(self, sym):
        layers = []
        for sl in reversed(list(sym.symbolLayers())):
            if not sl.enabled():
                continue
            if sl.layerType() == "GeometryGenerator":
                self.warn(tr("geometry generator symbols are not written"))
                continue
            layers += self._fill_layers(sl, sym.opacity())
        return _poly(layers)

    def symbol(self, sym):
        """QgsSymbol -> CIMSymbolReference."""
        if sym is None:
            return None
        if sym.usesMapUnits():
            self.warn(tr("sizes in map units or metres are written as the same number of millimetres"))
        t = sym.type()
        if t == Qgis.SymbolType.Marker:
            return ref(self.marker_symbol(sym))
        if t == Qgis.SymbolType.Line:
            return ref(self.line_symbol(sym))
        return ref(self.fill_symbol(sym))

    # -- renderers --
    def _field_of(self, attr, what):
        """The field a renderer classifies on; expressions are reduced to their first field."""
        if not attr:
            return None
        e = QgsExpression(attr)
        if not e.hasParserError() and isinstance(e.rootNode(), QgsExpressionNodeColumnRef):
            return e.rootNode().name()
        if e.hasParserError() or attr.strip('"') == attr:
            return attr.strip('"')
        cols = sorted(e.referencedColumns())
        self.warn(tr("{what} by an expression is written by its first field").format(what=what))
        return cols[0] if cols else None

    def renderer(self, r):
        """QgsFeatureRenderer -> CIM renderer dict (None when nothing can be drawn)."""
        if r is None:
            return None
        t = r.type()
        if t == "singleSymbol":
            return {"type": "CIMSimpleRenderer", "patch": "Default", "symbol": self.symbol(r.symbol())}
        if t == "categorizedSymbol":
            return self._unique(r)
        if t == "graduatedSymbol":
            return self._breaks(r)
        if t in ("pointDisplacement", "pointCluster", "invertedPolygonRenderer", "mergedFeatureRenderer") \
                and r.embeddedRenderer() is not None:
            self.warn(tr("{kind} drawing is written as its inner symbology").format(kind=t))
            return self.renderer(r.embeddedRenderer())
        if t == "nullSymbol":
            self.warn(tr("layer without symbols is written with a default symbol"))
            return None
        syms = r.symbols(QgsRenderContext())
        if t == "RuleRenderer":
            self.warn(tr("rule-based symbology is written as a single symbol"))
        else:
            self.warn(tr("{kind} symbology is written as a single symbol").format(kind=t))
        return {"type": "CIMSimpleRenderer", "patch": "Default", "symbol": self.symbol(syms[0])} if syms else None

    @staticmethod
    def _value_text(v):
        if v is None or (hasattr(v, "isNull") and v.isNull()):
            return "<Null>"
        if isinstance(v, float) and v.is_integer():
            return str(int(v))
        return str(v)

    @staticmethod
    def _class_fields(attr):
        """(fields, delimiter) of a class attribute that is one field or fields joined by a fixed text."""
        def column(node):
            if isinstance(node, QgsExpressionNodeFunction) and node.args() and node.args().count() == 2 \
                    and QgsExpression.Functions()[node.fnIndex()].name() == "coalesce":
                first, other = node.args().list()
                if not (isinstance(other, QgsExpressionNodeLiteral) and other.value() == "<Null>"):
                    return None
                node = first
            return node.name() if isinstance(node, QgsExpressionNodeColumnRef) else None

        e = QgsExpression(attr or "")
        root = None if e.hasParserError() else e.rootNode()
        if isinstance(root, QgsExpressionNodeFunction) and root.args() \
                and QgsExpression.Functions()[root.fnIndex()].name() == "concat":
            args = root.args().list()
            names = [column(n) for n in args[0::2]]
            seps = {n.value() if isinstance(n, QgsExpressionNodeLiteral) else None for n in args[1::2]}
            if len(args) > 2 and len(args) % 2 and all(names) and len(seps) == 1:
                sep = seps.pop()
                if isinstance(sep, str) and sep:
                    return names, sep
            return None, None
        name = column(root) if root is not None else None
        return ([name], None) if name else (None, None)

    def _unique(self, r):
        fields, delim = self._class_fields(r.classAttribute())
        if fields is None:
            field = self._field_of(r.classAttribute(), tr("Categorized symbology"))
            fields = [field] if field else []
        elif len(fields) > 3:  # ArcGIS Pro takes three at most
            self.warn(tr("{what} by an expression is written by its first field")
                      .format(what=tr("Categorized symbology")))
            fields, delim = fields[:1], None
        classes, default = [], None
        for cat in r.categories():
            v = cat.value()
            if v is None or v == "" or (hasattr(v, "isNull") and v.isNull()) or (isinstance(v, list) and not v):
                default = cat  # QGIS's "all other values"
                continue
            values = v if isinstance(v, list) else [v]
            rows = [[self._value_text(x)] for x in values]
            if delim:
                rows = [row[0].split(delim) for row in rows]
                if any(len(row) != len(fields) for row in rows):
                    self.warn(tr("a class value holds the field separator: check it in ArcGIS Pro"))
            classes.append({"type": "CIMUniqueValueClass", "editable": True, "label": cat.label() or str(values[0]),
                            "patch": "Default", "symbol": self.symbol(cat.symbol()),
                            "values": [{"type": "CIMUniqueValue", "fieldValues": row} for row in rows],
                            "visible": bool(cat.renderState())})
        heading = ", ".join(fields)
        d = {"type": "CIMUniqueValueRenderer", "fields": fields,
             "groups": [{"type": "CIMUniqueValueGroup", "classes": classes, "heading": heading}],
             "useDefaultSymbol": default is not None, "polygonSymbolColorTarget": "Fill"}
        if delim:
            d["fieldDelimiter"] = delim
        if default is not None:
            d["defaultSymbol"] = self.symbol(default.symbol())
            d["defaultLabel"] = default.label() or "<all other values>"
            d["defaultSymbolPatch"] = "Default"
        return d

    def _breaks(self, r):
        field = self._field_of(r.classAttribute(), tr("Graduated symbology"))
        ranges = list(r.ranges())
        breaks = [{"type": "CIMClassBreak", "label": rg.label(), "patch": "Default",
                   "symbol": self.symbol(rg.symbol()), "upperBound": rg.upperValue()} for rg in ranges]
        size = getattr(r, "graduatedMethod", lambda: None)() == Qgis.GraduatedMethod.Size
        if any(not rg.renderState() for rg in ranges):
            self.warn(tr("hidden classes are shown in ArcGIS Pro"))
        return {"type": "CIMClassBreaksRenderer", "barrierWeight": "None",
                "classBreakType": "GraduatedSymbol" if size else "GraduatedColor",
                "classificationMethod": "Manual", "field": field or "", "heading": field or "",
                "minimumBreak": ranges[0].lowerValue() if ranges else 0, "breaks": breaks,
                "showInAscendingOrder": True, "polygonSymbolColorTarget": "Fill"}

    # -- labels --
    def text_symbol(self, fmt):
        """QgsTextFormat -> CIMTextSymbol."""
        font = fmt.font()
        style = font.styleName() or " ".join(s for s, on in (("Bold", font.bold()), ("Italic", font.italic())) if on)
        size = fmt.size()
        if {Qgis.RenderUnit.MapUnits, Qgis.RenderUnit.MetersInMapUnits} & {fmt.sizeUnit(), fmt.buffer().sizeUnit()}:
            self.warn(tr("sizes in map units or metres are written as the same number of millimetres"))
        if fmt.sizeUnit() != Qgis.RenderUnit.Points:
            size = to_pt(size, fmt.sizeUnit())
        d = {"type": "CIMTextSymbol", "blockProgression": "TTB", "depth3D": 1, "extrapolateBaselines": True,
             "fontEffects": "Normal", "fontEncoding": "Unicode", "fontFamilyName": font.family() or "Tahoma",
             "fontStyleName": style or "Regular", "fontType": "Unspecified", "height": round(size, 3),
             "hinting": "Default", "horizontalAlignment": "Center", "kerning": True, "letterWidth": 100,
             "ligatures": True, "lineGapType": "ExtraLeading",
             "symbol": _poly([_solid_fill(fmt.color(), fmt.opacity())]), "textCase": "Normal",
             "textDirection": "LTR", "verticalAlignment": "Center", "verticalGlyphOrientation": "Right",
             "wordSpacing": 100, "billboardMode3D": "FaceNearPlane"}
        buf = fmt.buffer()
        if buf.enabled() and buf.size() > 0:
            d["haloSize"] = round(to_pt(buf.size(), buf.sizeUnit()), 3)
            d["haloSymbol"] = _poly([_solid_fill(buf.color(), buf.opacity())])
        if fmt.background().enabled() or fmt.shadow().enabled():
            self.warn(tr("label backgrounds and shadows are not written"))
        return d

    def _label_class(self, settings, name, geom, where=None, kinds=None):
        arcade, exact = to_arcade(settings.fieldName, settings.isExpression, kinds)
        if not arcade:
            self.warn(tr("a label expression could not be written"))
            return None
        if not exact:
            self.warn(tr("a label expression could not be written exactly: it shows one field"))
        feature_type = {Qgis.GeometryType.Line: "Line", Qgis.GeometryType.Polygon: "Polygon"}.get(geom, "Point")
        lc = {"type": "CIMLabelClass", "name": name, "expressionTitle": "Custom", "expression": arcade,
              "expressionEngine": "Arcade", "featuresToLabel": "AllVisibleFeatures", "priority": -1,
              "textSymbol": ref(self.text_symbol(settings.format())), "useCodedValue": True, "visibility": True,
              "iD": -1,
              "maplexLabelPlacementProperties": {
                  "type": "CIMMaplexLabelPlacementProperties", "featureType": feature_type,
                  "pointPlacementMethod": "AroundPoint", "linePlacementMethod": "OffsetCurvedFromLine",
                  "polygonPlacementMethod": "HorizontalInPolygon", "primaryOffset": 1,
                  "primaryOffsetUnit": "Point", "canRemoveOverlappingLabel": True},
              "standardLabelPlacementProperties": {
                  "type": "CIMStandardLabelPlacementProperties", "featureType": feature_type,
                  "featureWeight": "None", "labelWeight": "High", "numLabelsOption": "OneLabelPerName",
                  "pointPlacementMethod": "AroundPoint", "rotationType": "Arithmetic",
                  "polygonPlacementMethod": "AlwaysHorizontal"}}
        if where:
            lc["whereClause"] = where
        if settings.scaleVisibility:
            lc["minimumScale"], lc["maximumScale"] = float(settings.minimumScale), float(settings.maximumScale)
        return lc

    def label_classes(self, layer):
        lab = layer.labeling()
        if lab is None:
            return []
        geom = layer.geometryType()
        kinds = {f.name(): "num" if f.isNumeric() else "date" if f.isDateOrTime() else
                 "text" if f.type() == QMetaType.Type.QString else None for f in layer.fields()}
        if isinstance(lab, QgsVectorLayerSimpleLabeling):
            lc = self._label_class(lab.settings(), "Class 1", geom, kinds=kinds)
            return [lc] if lc else []
        if isinstance(lab, QgsRuleBasedLabeling):
            out = []

            def walk(rule, filters):
                for child in rule.children():
                    if not child.active():
                        continue
                    f = filters + ([child.filterExpression()] if child.filterExpression() else [])
                    if child.settings() is not None:
                        joined = f[0] if len(f) == 1 else " AND ".join(f"({x})" for x in f)
                        where, exact = to_sql(joined) if f else ("", True)
                        if not exact:
                            self.warn(tr("a label rule filter may need checking in ArcGIS Pro"))
                        lc = self._label_class(child.settings(), child.description() or f"Class {len(out) + 1}",
                                               geom, where, kinds)
                        if lc:
                            out.append(lc)
                    walk(child, f)
                    if child.minimumScale() or child.maximumScale():
                        self.warn(tr("label rule scale ranges are not written"))

            walk(lab.rootRule(), [])
            return out
        self.warn(tr("this labelling is not written"))
        return []

    # -- rasters --
    def colorizer(self, layer):
        """QgsRasterRenderer -> CIM raster colorizer (None: let ArcGIS Pro choose)."""
        d = self._colorizer(layer)
        if d is not None and not d.get("bandIndex"):
            d.pop("bandIndex", None)  # band 1 is ArcGIS's default: Pro does not write it either
        return d

    def _colorizer(self, layer):
        r = layer.renderer()
        if r is None:
            return None
        t = r.type()
        if t == "multibandcolor":
            return {"type": "CIMRasterRGBColorizer", "redBandIndex": max(r.redBand() - 1, 0),
                    "greenBandIndex": max(r.greenBand() - 1, 0), "blueBandIndex": max(r.blueBand() - 1, 0),
                    "stretchType": "MinimumMaximum"}
        if t == "paletted":
            classes = [{"type": "CIMRasterUniqueValueClass", "values": [self._value_text(c.value)],
                        "label": c.label or self._value_text(c.value), "color": cim_color(c.color)}
                       for c in r.classes()]
            return {"type": "CIMRasterUniqueValueColorizer", "bandIndex": max(r.inputBand() - 1, 0),
                    "groups": [{"type": "CIMRasterUniqueValueGroup", "classes": classes}]}
        if t == "singlebandpseudocolor":
            fn = r.shader().rasterShaderFunction()
            items = fn.colorRampItemList()
            kind = fn.colorRampType()
            band = max(r.inputBand() - 1, 0)
            if kind == Qgis.ShaderInterpolationMethod.Discrete:
                return {"type": "CIMRasterClassifyColorizer", "bandIndex": band, "classificationMethod": "Manual",
                        "classBreaks": [{"type": "CIMRasterClassBreak", "upperBound": i.value,
                                         "label": i.label or f"{i.value:g}", "color": cim_color(i.color)}
                                        for i in items]}
            if kind == Qgis.ShaderInterpolationMethod.Exact:
                return {"type": "CIMRasterUniqueValueColorizer", "bandIndex": band,
                        "groups": [{"type": "CIMRasterUniqueValueGroup", "classes": [
                            {"type": "CIMRasterUniqueValueClass", "values": [self._value_text(i.value)],
                             "label": i.label or self._value_text(i.value), "color": cim_color(i.color)}
                            for i in items]}]}
            parts = [{"type": "CIMLinearContinuousColorRamp", "fromColor": cim_color(a.color),
                      "toColor": cim_color(b.color)} for a, b in zip(items, items[1:])]
            ramp = parts[0] if len(parts) == 1 else {"type": "CIMMultipartColorRamp", "colorRamps": parts,
                                                     "weights": [1] * len(parts)}
            if any(abs((b.value - a.value) - (items[-1].value - items[0].value) / max(len(parts), 1)) > 1e-6
                   for a, b in zip(items, items[1:])):
                self.warn(tr("unevenly spaced colour stops are spread evenly"))
            return {"type": "CIMRasterStretchColorizer", "bandIndex": band, "stretchType": "MinimumMaximum",
                    "useCustomStretchMinMax": True, "customStretchMin": r.classificationMin(),
                    "customStretchMax": r.classificationMax(), "colorRamp": ramp} if parts else None
        if t == "singlebandgray":
            ce = r.contrastEnhancement()
            d = {"type": "CIMRasterStretchColorizer", "bandIndex": max(r.inputBand() - 1, 0),
                 "stretchType": "MinimumMaximum",
                 "colorRamp": {"type": "CIMLinearContinuousColorRamp", "fromColor": cim_color(QColor("black")),
                               "toColor": cim_color(QColor("white"))}}
            if r.gradient() == QgsSingleBandGrayRenderer.Gradient.WhiteToBlack:
                ramp = d["colorRamp"]
                ramp["fromColor"], ramp["toColor"] = ramp["toColor"], ramp["fromColor"]
            if ce is not None:
                d.update(useCustomStretchMinMax=True, customStretchMin=ce.minimumValue(),
                         customStretchMax=ce.maximumValue())
            return d
        self.warn(tr("{kind} raster drawing is left to ArcGIS Pro's default").format(kind=t))
        return None
